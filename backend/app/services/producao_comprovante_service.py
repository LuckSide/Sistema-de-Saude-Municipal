"""Montagem do comprovante formal de produção ambulatorial por profissional.

O serviço é somente-leitura sobre a produção: consolida os lançamentos de um
profissional em um payload pronto para impressão, com totais exatos por
procedimento/instrumento e código verificador estável (SHA-256 do conteúdo).
A trilha de auditoria explícita é gravada ao final, sem nunca derrubar a
emissão do relatório caso a gravação falhe.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date, datetime
from typing import Any

from fastapi import HTTPException
from sqlmodel import Session, col, select

from app.models.agenda_profissional import AgendamentoProfissional
from app.models.audit import AuditLog
from app.models.cadastros_saude import EquipeSaude, Medico, UnidadeSaude
from app.models.producao_ambulatorial import ProducaoAmbulatorial
from app.models.settings import SystemSettings
from app.schemas.producao_ambulatorial import (
    ProducaoComprovanteItem,
    ProducaoComprovanteProfissional,
    ProducaoComprovanteResumo,
)
from app.services.producao_service import (
    calcular_idade_em_anos,
    normalizar_cbo,
    resolver_unidade_padrao_medico,
)

# Status que não devem constar em relatório de produção (registros anulados).
_STATUS_EXCLUIDOS = frozenset({"CANCELADO", "CANCELADA", "EXCLUIDO"})

_CNES_TAMANHO = 7
_MUNICIPIO_FALLBACK = "Guapé"
_UF_FALLBACK = "MG"
_SECRETARIA_FALLBACK = "Secretaria Municipal de Saúde"


def _normalizar_cnes(valor: str | None) -> str:
    """Mantém apenas dígitos do CNES e completa com zeros à esquerda até 7."""
    digitos = "".join(ch for ch in (valor or "") if ch.isdigit())
    if not digitos:
        return ""
    return digitos.zfill(_CNES_TAMANHO)


def _mes_range(competencia: str | None) -> tuple[str, date, date]:
    """Valida AAAAMM e retorna (competencia, primeiro_dia, último_dia)."""
    digitos = "".join(ch for ch in (competencia or "") if ch.isdigit())
    if len(digitos) != 6:
        raise HTTPException(
            status_code=422,
            detail="Competência inválida. Informe no formato AAAAMM (ex.: 202612).",
        )
    ano, mes = int(digitos[:4]), int(digitos[4:])
    if mes < 1 or mes > 12:
        raise HTTPException(
            status_code=422,
            detail="Competência inválida: o mês deve estar entre 01 e 12.",
        )
    if mes == 12:
        proximo = date(ano + 1, 1, 1)
    else:
        proximo = date(ano, mes + 1, 1)
    ultimo = date.fromordinal(proximo.toordinal() - 1)
    return digitos, date(ano, mes, 1), ultimo


def _periodo_label(tipo: str, inicio: date, fim: date) -> str:
    if tipo == "selecao":
        return "Lançamentos selecionados"
    if tipo == "dia":
        return f"Dia {inicio:%d/%m/%Y}"
    if tipo == "competencia":
        return f"Competência {inicio.month:02d}/{inicio.year}"
    return f"Período {inicio:%d/%m/%Y} a {fim:%d/%m/%Y}"


def _carregar_mapas(
    db: Session,
    rows: list[ProducaoAmbulatorial],
    unidade_principal_id: int | None,
) -> tuple[dict[int, UnidadeSaude], dict[int, tuple[str, str]]]:
    unidades_ids = {int(r.unidade_saude_id) for r in rows if r.unidade_saude_id}
    if unidade_principal_id:
        unidades_ids.add(int(unidade_principal_id))
    map_unidades: dict[int, UnidadeSaude] = {}
    if unidades_ids:
        for u in db.exec(
            select(UnidadeSaude).where(col(UnidadeSaude.id).in_(unidades_ids))
        ).all():
            map_unidades[int(u.id)] = u

    equipes_ids = {int(r.equipe_id) for r in rows if r.equipe_id}
    map_equipes: dict[int, tuple[str, str]] = {}
    if equipes_ids:
        for eq in db.exec(
            select(EquipeSaude).where(col(EquipeSaude.id).in_(equipes_ids))
        ).all():
            map_equipes[int(eq.id)] = (eq.nome_equipe or "", eq.ine or "")

    return map_unidades, map_equipes


def _carregar_horas(db: Session, rows: list[ProducaoAmbulatorial]) -> dict[int, str]:
    """Uma única consulta para mapear producao_id -> hora do agendamento."""
    producao_ids = [int(r.id) for r in rows if r.id]
    if not producao_ids:
        return {}
    mapa: dict[int, str] = {}
    stmt = (
        select(AgendamentoProfissional)
        .where(col(AgendamentoProfissional.producao_id).in_(producao_ids))
        .order_by(AgendamentoProfissional.id)
    )
    for ag in db.exec(stmt).all():
        if ag.producao_id is None:
            continue
        pid = int(ag.producao_id)
        if pid not in mapa and ag.hora:
            mapa[pid] = ag.hora
    return mapa


def _carregar_rows(
    db: Session,
    *,
    medico_id: int,
    data: date | None,
    data_inicio: date | None,
    data_fim: date | None,
    competencia: str | None,
    ids: list[int] | None,
    unidade_saude_id: int | None,
) -> tuple[list[ProducaoAmbulatorial], str, date, date]:
    """Resolve o período e devolve as linhas ordenadas cronologicamente."""
    ids_norm = sorted({int(i) for i in (ids or [])})
    if len(ids_norm) > 500:
        raise HTTPException(
            status_code=422,
            detail="No máximo 500 lançamentos podem ser selecionados por comprovante.",
        )

    comp = None
    comp_inicio: date | None = None
    comp_fim: date | None = None
    if competencia:
        comp, comp_inicio, comp_fim = _mes_range(competencia)

    if data_inicio and data_fim and data_fim < data_inicio:
        raise HTTPException(
            status_code=422,
            detail="A data final não pode ser anterior à data inicial.",
        )

    condicoes: list[Any] = [ProducaoAmbulatorial.medico_id == medico_id]
    if unidade_saude_id:
        condicoes.append(ProducaoAmbulatorial.unidade_saude_id == unidade_saude_id)

    tipo_periodo: str
    inicio: date
    fim: date

    if ids_norm:
        tipo_periodo = "selecao"
        # Carrega pelo ID sem escopo de profissional para detectar tentativa de
        # acesso a lançamento de terceiro (403), em vez de descartar em silêncio.
        rows = list(
            db.exec(
                select(ProducaoAmbulatorial).where(
                    col(ProducaoAmbulatorial.id).in_(ids_norm)
                )
            ).all()
        )
        if any(int(r.medico_id) != int(medico_id) for r in rows):
            raise HTTPException(
                status_code=403,
                detail="Acesso negado: há lançamentos selecionados de outro profissional.",
            )

        # Filtros adicionais explícitos, quando informados junto dos IDs.
        if unidade_saude_id:
            rows = [
                r for r in rows if int(r.unidade_saude_id) == int(unidade_saude_id)
            ]
        if data:
            rows = [r for r in rows if r.data_atendimento == data]
        if data_inicio:
            rows = [r for r in rows if r.data_atendimento >= data_inicio]
        if data_fim:
            rows = [r for r in rows if r.data_atendimento <= data_fim]
        if comp:
            rows = [r for r in rows if (r.competencia or "") == comp]
        rows.sort(key=lambda r: (r.data_atendimento, int(r.id)))

        if data:
            inicio = fim = data
        else:
            inicio = data_inicio or (rows[0].data_atendimento if rows else None)
            fim = data_fim or (rows[-1].data_atendimento if rows else None)
            if inicio is None and fim is None:
                if comp_inicio and comp_fim:
                    inicio, fim = comp_inicio, comp_fim
                else:
                    raise HTTPException(
                        status_code=404,
                        detail="Nenhum lançamento encontrado para os IDs informados.",
                    )
            if inicio is None:
                inicio = fim
            if fim is None:
                fim = inicio
    elif data:
        tipo_periodo = "dia"
        inicio = fim = data
        condicoes.append(ProducaoAmbulatorial.data_atendimento >= data)
        condicoes.append(ProducaoAmbulatorial.data_atendimento <= data)
        rows = list(
            db.exec(
                select(ProducaoAmbulatorial)
                .where(*condicoes)
                .order_by(
                    ProducaoAmbulatorial.data_atendimento,
                    ProducaoAmbulatorial.id,
                )
            ).all()
        )
    elif data_inicio or data_fim:
        tipo_periodo = "intervalo"
        inicio = data_inicio or data_fim  # type: ignore[assignment]
        fim = data_fim or data_inicio  # type: ignore[assignment]
        if fim < inicio:
            raise HTTPException(
                status_code=422,
                detail="A data final não pode ser anterior à data inicial.",
            )
        condicoes.append(ProducaoAmbulatorial.data_atendimento >= inicio)
        condicoes.append(ProducaoAmbulatorial.data_atendimento <= fim)
        rows = list(
            db.exec(
                select(ProducaoAmbulatorial)
                .where(*condicoes)
                .order_by(
                    ProducaoAmbulatorial.data_atendimento,
                    ProducaoAmbulatorial.id,
                )
            ).all()
        )
    elif comp and comp_inicio and comp_fim:
        tipo_periodo = "competencia"
        inicio, fim = comp_inicio, comp_fim
        condicoes.append(ProducaoAmbulatorial.data_atendimento >= inicio)
        condicoes.append(ProducaoAmbulatorial.data_atendimento <= fim)
        rows = list(
            db.exec(
                select(ProducaoAmbulatorial)
                .where(*condicoes)
                .order_by(
                    ProducaoAmbulatorial.data_atendimento,
                    ProducaoAmbulatorial.id,
                )
            ).all()
        )
    else:
        raise HTTPException(
            status_code=422,
            detail=(
                "Informe o período do comprovante: competência (AAAAMM), data, "
                "data_inicio/data_fim ou os IDs dos lançamentos."
            ),
        )

    if fim < inicio:
        raise HTTPException(
            status_code=422,
            detail="A data final não pode ser anterior à data inicial.",
        )

    rows = [
        r for r in rows if (r.status or "").strip().upper() not in _STATUS_EXCLUIDOS
    ]
    return rows, tipo_periodo, inicio, fim


def _resolver_competencia(
    rows: list[ProducaoAmbulatorial],
    *,
    fallback: str | None,
    inicio: date,
    fim: date,
) -> str:
    if inicio == fim:
        return f"{inicio.year:04d}{inicio.month:02d}"
    contagem = Counter((r.competencia or "").strip() for r in rows if (r.competencia or "").strip())
    if contagem:
        return contagem.most_common(1)[0][0]
    if fallback:
        return fallback
    return f"{inicio.year:04d}{inicio.month:02d}"


def montar_comprovante_profissional(
    db: Session,
    ator: Any,
    *,
    medico_id: int,
    competencia: str | None = None,
    data: date | None = None,
    data_inicio: date | None = None,
    data_fim: date | None = None,
    ids: list[int] | None = None,
    unidade_saude_id: int | None = None,
) -> ProducaoComprovanteProfissional:
    """Monta o payload completo do comprovante formal do profissional."""
    medico = db.get(Medico, int(medico_id))
    if not medico:
        raise HTTPException(status_code=404, detail="Profissional não encontrado.")

    rows, tipo_periodo, inicio, fim = _carregar_rows(
        db,
        medico_id=int(medico_id),
        data=data,
        data_inicio=data_inicio,
        data_fim=data_fim,
        competencia=competencia,
        ids=ids,
        unidade_saude_id=unidade_saude_id,
    )

    # Unidade primária: filtro explícito, primeiro registro cronológico ou
    # unidade padrão do profissional/usuário.
    unidade_principal_id = unidade_saude_id or (
        int(rows[0].unidade_saude_id) if rows else None
    )
    if not unidade_principal_id:
        # Sem registros, usa a unidade do próprio profissional; para gestor
        # emitindo para terceiro, não herda a unidade do gestor.
        ator_medico_id = getattr(ator, "medico_id", None)
        usuario_ref = (
            ator
            if ator_medico_id and int(ator_medico_id) == int(medico_id)
            else None
        )
        unidade_principal_id = (
            getattr(usuario_ref, "unidade_saude_id", None) if usuario_ref else None
        ) or resolver_unidade_padrao_medico(db, usuario_ref, medico)

    map_unidades, map_equipes = _carregar_mapas(db, rows, unidade_principal_id)
    unidade_principal = (
        map_unidades.get(int(unidade_principal_id)) if unidade_principal_id else None
    )

    # Equipe primária: primeiro registro cronológico com equipe vinculada.
    equipe_principal: tuple[str, str] | None = None
    for r in rows:
        if r.equipe_id and int(r.equipe_id) in map_equipes:
            equipe_principal = map_equipes[int(r.equipe_id)]
            break

    settings = db.exec(select(SystemSettings).order_by(SystemSettings.id)).first()
    municipio = (getattr(settings, "cidade", "") or "").strip() or _MUNICIPIO_FALLBACK
    uf = (getattr(settings, "uf", "") or "").strip() or _UF_FALLBACK
    secretaria = (
        (getattr(settings, "subtitulo", "") or "").strip() or _SECRETARIA_FALLBACK
    )
    brasao_url = (getattr(settings, "brasao_url", "") or "").strip()

    mapa_horas = _carregar_horas(db, rows)

    itens: list[ProducaoComprovanteItem] = []
    for sequencial, p in enumerate(rows, start=1):
        unidade_item = map_unidades.get(int(p.unidade_saude_id)) if p.unidade_saude_id else None
        equipe_item = (
            map_equipes.get(int(p.equipe_id)) if p.equipe_id else None
        )
        hora = mapa_horas.get(int(p.id)) or (
            p.criado_em.strftime("%H:%M") if p.criado_em else ""
        )
        idade = (
            calcular_idade_em_anos(p.paciente_data_nascimento, p.data_atendimento)
            if p.paciente_data_nascimento
            else None
        )
        itens.append(
            ProducaoComprovanteItem(
                sequencial=sequencial,
                producao_id=int(p.id),
                data_atendimento=p.data_atendimento,
                hora_atendimento=hora,
                procedimento_codigo=p.procedimento_codigo or "",
                procedimento_nome=p.procedimento_nome or "",
                instrumento_registro=(p.instrumento_registro or "").upper(),
                paciente_nome=p.paciente_nome or "",
                paciente_cns=p.paciente_cns or "",
                paciente_cpf=p.paciente_cpf or "",
                paciente_data_nascimento=p.paciente_data_nascimento,
                paciente_idade=idade,
                paciente_sexo=p.paciente_sexo or "",
                paciente_municipio_ibge=p.paciente_municipio_ibge or "",
                cid10=p.cid10 or "",
                carater_atendimento=p.carater_atendimento or "",
                quantidade=int(p.quantidade or 0),
                valor_unitario=float(p.valor_unitario or 0.0),
                valor_total=float(p.valor_total or 0.0),
                status=p.status or "",
                cbo_codigo=p.cbo_codigo or "",
                unidade_nome=unidade_item.nome if unidade_item else "",
                unidade_cnes=_normalizar_cnes(unidade_item.cnes if unidade_item else ""),
                equipe_ine=equipe_item[1] if equipe_item else "",
            )
        )

    # Totalização exata por (procedimento, instrumento).
    grupos: dict[tuple[str, str, str], dict[str, int]] = {}
    for p in rows:
        chave = (
            p.procedimento_codigo or "",
            p.procedimento_nome or "",
            (p.instrumento_registro or "").upper(),
        )
        grupo = grupos.setdefault(chave, {"lancamentos": 0, "quantidade": 0})
        grupo["lancamentos"] += 1
        grupo["quantidade"] += int(p.quantidade or 0)

    resumo = [
        ProducaoComprovanteResumo(
            procedimento_codigo=codigo,
            procedimento_nome=nome,
            instrumento_registro=instrumento,
            lancamentos=dados["lancamentos"],
            quantidade=dados["quantidade"],
        )
        for (codigo, nome, instrumento), dados in sorted(
            grupos.items(), key=lambda item: (item[0][0], item[0][2], item[0][1])
        )
    ]

    total_lancamentos = len(itens)
    total_procedimentos = sum(int(p.quantidade or 0) for p in rows)
    total_valor = round(sum(float(p.valor_total or 0.0) for p in rows), 2)

    competencia_final = _resolver_competencia(
        rows, fallback=competencia, inicio=inicio, fim=fim
    )
    data_referencia = inicio if inicio == fim else None
    periodo_label = _periodo_label(tipo_periodo, inicio, fim)

    emitido_em = datetime.now()
    emitido_por = (
        (getattr(ator, "nome", "") or getattr(ator, "username", "") or "Usuário")
    )[:120]

    conteudo_hash = {
        "medico_id": int(medico_id),
        "data_inicio": inicio.isoformat(),
        "data_fim": fim.isoformat(),
        "ids": [int(i.producao_id) for i in itens],
        "total_lancamentos": total_lancamentos,
        "total_procedimentos": total_procedimentos,
        "resumo": [r.model_dump() for r in resumo],
    }
    raw_hash = json.dumps(
        conteudo_hash,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    hash_verificador = hashlib.sha256(raw_hash.encode("utf-8")).hexdigest()
    codigo_verificador = f"PRD-{emitido_em:%Y%m%d}-{hash_verificador[:12].upper()}"

    # CBO efetivamente utilizado nos lançamentos (o header deve refletir o ato
    # realizado, não apenas o cadastro atual do profissional).
    cbo_contagem = Counter(
        normalizar_cbo(p.cbo_codigo)
        for p in rows
        if (p.cbo_codigo or "").strip()
    )
    cbo_principal = (
        cbo_contagem.most_common(1)[0][0]
        if cbo_contagem
        else normalizar_cbo(medico.cbo_codigo)
    )
    cbo_descricao = ""
    if cbo_principal and cbo_principal == normalizar_cbo(medico.cbo_codigo):
        cbo_descricao = medico.cbo_descricao or ""
    if cbo_principal and not cbo_descricao:
        try:
            from app.models.lab_exames import SigtapCbo

            registro_cbo = db.exec(
                select(SigtapCbo)
                .where(SigtapCbo.cbo == cbo_principal)
                .order_by(SigtapCbo.id)
            ).first()
            if registro_cbo is not None:
                cbo_descricao = registro_cbo.descricao or ""
        except Exception:
            cbo_descricao = medico.cbo_descricao or ""

    # Estabelecimento executante: um único CNES quando o período é de uma
    # unidade; caso contrário, lista as unidades efetivamente usadas.
    unidades_usadas: list[UnidadeSaude] = []
    vistos_unidades: set[int] = set()
    for p in rows:
        uid = int(p.unidade_saude_id) if p.unidade_saude_id else None
        if uid and uid not in vistos_unidades and uid in map_unidades:
            vistos_unidades.add(uid)
            unidades_usadas.append(map_unidades[uid])
    if len(unidades_usadas) == 1:
        unidade_nome_header = unidades_usadas[0].nome or (
            unidade_principal.nome if unidade_principal else ""
        )
        unidade_cnes_header = _normalizar_cnes(unidades_usadas[0].cnes)
    elif len(unidades_usadas) > 1:
        unidade_nome_header = " · ".join(u.nome for u in unidades_usadas[:3])
        if len(unidades_usadas) > 3:
            unidade_nome_header += f" (+{len(unidades_usadas) - 3})"
        unidade_cnes_header = " / ".join(
            _normalizar_cnes(u.cnes) for u in unidades_usadas[:3] if _normalizar_cnes(u.cnes)
        )
    else:
        unidade_nome_header = unidade_principal.nome if unidade_principal else ""
        unidade_cnes_header = _normalizar_cnes(
            unidade_principal.cnes if unidade_principal else ""
        )

    payload = ProducaoComprovanteProfissional(
        municipio=municipio,
        uf=uf,
        secretaria=secretaria,
        brasao_url=brasao_url,
        medico_id=int(medico_id),
        profissional_nome=medico.nome or "",
        profissional_cns=medico.cns or "",
        profissional_cbo=cbo_principal,
        profissional_cbo_descricao=cbo_descricao,
        profissional_especialidade=medico.especialidade or "",
        conselho_tipo=medico.conselho_tipo or "",
        conselho_numero=medico.crm or "",
        conselho_uf=medico.conselho_uf or "",
        unidade_nome=unidade_nome_header,
        unidade_cnes=unidade_cnes_header,
        equipe_nome=equipe_principal[0] if equipe_principal else "",
        equipe_ine=equipe_principal[1] if equipe_principal else "",
        competencia=competencia_final,
        data_inicio=inicio,
        data_fim=fim,
        data_referencia=data_referencia,
        tipo_periodo=tipo_periodo,
        periodo_label=periodo_label,
        emitido_em=emitido_em,
        emitido_por=emitido_por,
        codigo_verificador=codigo_verificador,
        hash_verificador=hash_verificador,
        itens=itens,
        resumo_procedimentos=resumo,
        total_lancamentos=total_lancamentos,
        total_procedimentos=total_procedimentos,
        total_valor=total_valor,
        observacoes="",
    )

    # Trilha de auditoria explícita (o middleware já registra o GET, mas o
    # código/hash verificador precisa ficar persistido junto ao relatório).
    try:
        db.add(
            AuditLog(
                user_id=getattr(ator, "id", None),
                user_name=emitido_por,
                action="PRODUCAO_COMPROVANTE",
                entity="PRODUCAO_AMBULATORIAL",
                entity_id=int(medico_id),
                details=json.dumps(
                    {
                        "codigo_verificador": codigo_verificador,
                        "hash_verificador": hash_verificador,
                        "periodo": periodo_label,
                        "tipo_periodo": tipo_periodo,
                        "competencia": competencia_final,
                        "data_inicio": inicio.isoformat(),
                        "data_fim": fim.isoformat(),
                        "total_lancamentos": total_lancamentos,
                        "total_procedimentos": total_procedimentos,
                        "unidade_saude_id": unidade_principal_id,
                    },
                    ensure_ascii=False,
                ),
            )
        )
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass

    return payload
