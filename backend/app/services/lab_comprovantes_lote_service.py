"""Comprovantes estruturados em lote pós-liberação e resumo operacional por PSF.

Serviço somente-leitura: consolida os lotes de liberação (``lab_lotes_liberacao``
+ ``lab_lote_itens``) com os dados atuais do paciente, da solicitação mestre e
da fila PSF, enriquecendo os procedimentos do snapshot com o cadastro SIGTAP.

Nada aqui grava no banco. Os valores monetários são manipulados com ``Decimal``
e serializados sempre como string de duas casas decimais.
"""

from __future__ import annotations

import io
import json
import re
import unicodedata
import zipfile
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Iterable

from fastapi import HTTPException
from sqlmodel import Session, select

from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    FilaPsf,
    Laboratorio,
    LabLoteItem,
    LabLoteLiberacao,
    SolicitacaoMestre,
)
from app.models.tfd import Paciente
from app.services.lab_preparo import determinar_preparo
from app.services.comprovante_pdf_oficial import gerar_pdf_comprovante_oficial

CENTAVO = Decimal("0.01")
_PAGINA_LINHAS = 46
_LARGURA_MAX_LINHA = 100


# ==============================================================================
# HELPERS NUMÉRICOS / TEXTO
# ==============================================================================

def _dec(valor: Any, default: str = "0") -> Decimal:
    """Converte int/float/str/Decimal em Decimal sem herdar erro binário do float."""
    if valor is None or valor == "":
        return Decimal(default)
    if isinstance(valor, Decimal):
        return valor
    try:
        return Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal(default)


def money(valor: Any) -> str:
    """Serializa valor monetário como string com exatamente 2 casas."""
    try:
        return str(_dec(valor).quantize(CENTAVO, rounding=ROUND_HALF_UP))
    except InvalidOperation:
        return "0.00"


def _iso(valor: date | None) -> str:
    return valor.isoformat() if valor else ""


def endereco_completo_paciente(paciente: Paciente | None) -> str:
    """Endereço completo (logradouro, nº, complemento, bairro, município, CEP)
    para localizar/entregar o comprovante. Vazio quando o cadastro não tem endereço."""
    if paciente is None:
        return ""
    partes = []
    logradouro = (getattr(paciente, "endereco", "") or "").strip()
    numero = (getattr(paciente, "endereco_numero", "") or "").strip()
    if logradouro:
        partes.append(f"{logradouro}, {numero}" if numero else logradouro)
    elif numero:
        partes.append(f"Nº {numero}")
    complemento = (getattr(paciente, "complemento", "") or "").strip()
    if complemento:
        partes.append(complemento)
    bairro = (getattr(paciente, "bairro", "") or "").strip()
    if bairro:
        partes.append(bairro)
    municipio = (getattr(paciente, "municipio", "") or "").strip()
    cep = (getattr(paciente, "cep", "") or "").strip()
    cidade = f"{municipio} - CEP {cep}" if cep else municipio
    if cidade:
        partes.append(cidade)
    return " - ".join(partes)


def _quebrar_linha(texto: str, limite: int = _LARGURA_MAX_LINHA) -> list[str]:
    """Quebra texto longo em linhas de até ``limite`` caracteres (sem cortar)."""
    limpo = " ".join((texto or "").split())
    if not limpo:
        return []
    linhas: list[str] = []
    atual = ""
    for palavra in limpo.split(" "):
        tentativa = f"{atual} {palavra}".strip()
        if len(tentativa) <= limite:
            atual = tentativa
        else:
            if atual:
                linhas.append(atual)
            atual = palavra
    if atual:
        linhas.append(atual)
    return linhas


def _normalizar_texto(texto: str) -> str:
    """Remove acentos e caracteres de controle para nomes de arquivo."""
    base = unicodedata.normalize("NFKD", texto or "")
    return base.encode("ascii", "ignore").decode("ascii")


def slug_psf(nome: str, unidade_id: int | None = None) -> str:
    """Slug estável e seguro para pastas do ZIP."""
    limpo = _normalizar_texto(nome).lower()
    limpo = re.sub(r"[^a-z0-9]+", "-", limpo).strip("-")
    if not limpo:
        limpo = f"unidade-{unidade_id}" if unidade_id else "unidade"
    return limpo[:60].strip("-") or "unidade"


def _nome_arquivo_pessoa(texto: str, fallback: str = "paciente") -> str:
    """Nome de arquivo preservando legibilidade (sem acentos e sem separadores)."""
    limpo = _normalizar_texto(texto or "").strip()
    limpo = re.sub(r"\s+", "_", limpo)
    limpo = re.sub(r"[^A-Za-z0-9_.-]+", "_", limpo)
    limpo = re.sub(r"_+", "_", limpo).strip("._")
    return limpo or fallback


def _chave_unidade(
    unidade_id: int | None, unidade_nome: str
) -> tuple[Any, ...]:
    if unidade_id is not None:
        return ("id", int(unidade_id))
    return ("nome", (unidade_nome or "").strip().casefold())


def sigla_procedimento(descricao: str, procedimento: SigtapProcedimento | None = None) -> str:
    """Sigla curta para o procedimento.

    O cadastro SIGTAP atual não possui campo dedicado de sigla/nome reduzido;
    aproveitamos qualquer atributo equivalente quando existir e, na ausência,
    derivamos uma abreviação simples da descrição oficial.
    """
    for attr in ("nome_reduzido", "sigla", "apelido"):
        valor = getattr(procedimento, attr, None) if procedimento is not None else None
        if isinstance(valor, str) and valor.strip():
            return valor.strip()[:12].upper()

    texto = (descricao or "").strip()
    if not texto and procedimento is not None:
        texto = (procedimento.descricao or "").strip()
    palavras = [p for p in re.split(r"[^0-9A-Za-zÀ-ÿ]+", texto) if p]
    if not palavras:
        return ""
    if len(palavras) == 1:
        return palavras[0][:8].upper()
    irrelevantes = {"DE", "DA", "DO", "DAS", "DOS", "E", "PARA", "COM", "EM", "NO", "NA"}
    letras = "".join(p[0].upper() for p in palavras if p.upper() not in irrelevantes)
    return (letras or palavras[0][:6]).upper()[:8]


# ==============================================================================
# CONSOLIDAÇÃO DOS DADOS
# ==============================================================================

def _parse_exames_snapshot(raw: str | None) -> list[dict]:
    try:
        dados = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(dados, list):
        return []
    return [d for d in dados if isinstance(d, dict)]


def _datas_lote_fallback(lote: LabLoteLiberacao) -> list[str]:
    """Datas persistidas no lote (lista de ISO ou de dicts com ``data``)."""
    try:
        dados = json.loads(lote.datas_alocacao_json or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(dados, list):
        return []
    datas: set[str] = set()
    for item in dados:
        if isinstance(item, str) and item:
            datas.add(item[:10])
        elif isinstance(item, dict):
            bruto = item.get("data") or item.get("data_agendada")
            if bruto:
                datas.add(str(bruto)[:10])
    return sorted(datas)


def _carregar_contexto(
    db: Session, lote_ids: list[int]
) -> tuple[
    dict[int, LabLoteLiberacao],
    list[LabLoteItem],
    dict[int, FilaPsf],
    dict[int, SolicitacaoMestre],
    dict[int, Paciente],
    dict[int, Laboratorio],
    dict[Any, SigtapProcedimento],
]:
    lotes = db.exec(
        select(LabLoteLiberacao).where(LabLoteLiberacao.id.in_(lote_ids))
    ).all()
    lotes_map = {int(l.id): l for l in lotes if l.id is not None}

    faltantes = [i for i in lote_ids if i not in lotes_map]
    if faltantes:
        raise HTTPException(
            status_code=404,
            detail=f"Lote(s) não encontrado(s): {', '.join(str(i) for i in faltantes)}.",
        )

    itens = db.exec(
        select(LabLoteItem)
        .where(LabLoteItem.lote_id.in_(lote_ids))
        .order_by(LabLoteItem.lote_id.asc(), LabLoteItem.ordem_selecao.asc(), LabLoteItem.id.asc())
    ).all()

    fila_ids = {int(i.fila_psf_id) for i in itens}
    mestre_ids = {int(i.solicitacao_mestre_id) for i in itens}
    paciente_ids = {int(i.paciente_id) for i in itens}

    filas = (
        db.exec(select(FilaPsf).where(FilaPsf.id.in_(fila_ids))).all() if fila_ids else []
    )
    mestres = (
        db.exec(
            select(SolicitacaoMestre).where(SolicitacaoMestre.id.in_(mestre_ids))
        ).all()
        if mestre_ids
        else []
    )
    pacientes = (
        db.exec(select(Paciente).where(Paciente.id.in_(paciente_ids))).all()
        if paciente_ids
        else []
    )
    lab_ids = {int(l.laboratorio_id) for l in lotes if l.laboratorio_id}
    labs = (
        db.exec(select(Laboratorio).where(Laboratorio.id.in_(lab_ids))).all()
        if lab_ids
        else []
    )

    # Coleta os vínculos SIGTAP do snapshot para enriquecer sigla/descrição.
    sigtap_por_id: set[int] = set()
    codigos: set[str] = set()
    for item in itens:
        for exame in _parse_exames_snapshot(item.exames_snapshot_json):
            sid = exame.get("sigtap_id")
            try:
                if sid is not None:
                    sigtap_por_id.add(int(sid))
            except (TypeError, ValueError):
                pass
            codigo = str(exame.get("codigo") or exame.get("procedimento_codigo") or "").strip()
            if codigo:
                codigos.add(codigo)

    procs_por_id: dict[int, SigtapProcedimento] = {}
    procs_por_codigo: dict[str, SigtapProcedimento] = {}
    if sigtap_por_id:
        for proc in db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.id.in_(sigtap_por_id))
        ).all():
            if proc.id is not None:
                procs_por_id[int(proc.id)] = proc
            procs_por_codigo[(proc.codigo or "").strip()] = proc
    if codigos:
        for proc in db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.codigo.in_(codigos))
        ).all():
            procs_por_codigo[(proc.codigo or "").strip()] = proc

    return (
        lotes_map,
        list(itens),
        {int(f.id): f for f in filas if f.id is not None},
        {int(m.id): m for m in mestres if m.id is not None},
        {int(p.id): p for p in pacientes if p.id is not None},
        {int(l.id): l for l in labs if l.id is not None},
        {**procs_por_id, **procs_por_codigo},
    )


def _resolver_procedimento(
    exame: dict,
    procs_por_chave: dict[Any, SigtapProcedimento],
) -> SigtapProcedimento | None:
    sid = exame.get("sigtap_id")
    try:
        proc = procs_por_chave.get(int(sid)) if sid is not None else None
    except (TypeError, ValueError):
        proc = None
    if proc is None:
        codigo = str(exame.get("codigo") or exame.get("procedimento_codigo") or "").strip()
        if codigo:
            proc = procs_por_chave.get(codigo)
    return proc


def _montar_exames(
    snapshot: list[dict],
    procs_por_chave: dict[Any, SigtapProcedimento],
) -> tuple[list[dict], Decimal, int]:
    exames: list[dict] = []
    valor_total = Decimal("0")
    qtd_total = 0

    for exame in snapshot:
        proc = _resolver_procedimento(exame, procs_por_chave)
        codigo = str(
            exame.get("codigo")
            or exame.get("procedimento_codigo")
            or (proc.codigo if proc else "")
            or ""
        ).strip()
        descricao = str(
            exame.get("descricao")
            or exame.get("procedimento_descricao")
            or exame.get("nome")
            or (proc.descricao if proc else "")
            or ""
        ).strip()
        sigla = sigla_procedimento(descricao, proc)
        try:
            quantidade = max(1, int(exame.get("quantidade") or 1))
        except (TypeError, ValueError):
            quantidade = 1
        valor_unitario = _dec(
            exame.get("valor_unitario")
            if exame.get("valor_unitario") is not None
            else (proc.valor_sa if proc is not None else 0)
        )
        if exame.get("valor_total") is not None:
            total_linha = _dec(exame.get("valor_total"))
        else:
            total_linha = valor_unitario * quantidade

        sigtap_id = exame.get("sigtap_id")
        try:
            sigtap_id_int = int(sigtap_id) if sigtap_id is not None else 0
        except (TypeError, ValueError):
            sigtap_id_int = 0
        if not sigtap_id_int and proc is not None and proc.id is not None:
            sigtap_id_int = int(proc.id)

        exames.append(
            {
                "sigtap_id": sigtap_id_int,
                "codigo": codigo,
                "descricao": descricao,
                "sigla": sigla,
                "quantidade": quantidade,
                "valor_unitario": money(valor_unitario),
                "valor_total": money(total_linha),
            }
        )
        valor_total += total_linha
        qtd_total += quantidade

    return exames, valor_total, qtd_total


def _resolver_lote_ids_por_solicitacoes(
    db: Session, solicitacao_ids: Iterable[int]
) -> list[int]:
    """Resolve lotes a partir dos IDs das solicitações/pedidos recém-marcados."""
    ids: list[int] = []
    for valor in solicitacao_ids:
        try:
            ids.append(int(valor))
        except (TypeError, ValueError):
            continue
    if not ids:
        return []
    lotes = db.exec(
        select(LabLoteItem.lote_id).where(
            LabLoteItem.solicitacao_mestre_id.in_(sorted(set(ids)))
        )
    ).all()
    return sorted({int(lote_id) for lote_id in lotes if lote_id})


def montar_comprovantes_lote(
    db: Session,
    lote_ids: Iterable[int] = (),
    unidade_id: int | None = None,
    solicitacao_ids: Iterable[int] | None = None,
) -> dict:
    """Monta o payload estruturado dos comprovantes de um ou mais lotes.

    Retorna ``{"lotes": [...], "psfs": [...], "totais_gerais": {...}}``.
    Aceita ``lote_ids`` (lote/liberação) ou ``solicitacao_ids`` (IDs dos
    pedidos marcados). Sem itens, o payload é vazio mas coerente (listas vazias
    e totais zerados).
    """
    ids: list[int] = []
    for lote_id in lote_ids:
        try:
            valor = int(lote_id)
        except (TypeError, ValueError):
            continue
        if valor not in ids:
            ids.append(valor)
    if not ids and solicitacao_ids:
        ids = _resolver_lote_ids_por_solicitacoes(db, solicitacao_ids)
    if not ids:
        raise HTTPException(
            status_code=422, detail="Informe ao menos um lote_id ou solicitacao_id."
        )

    (
        lotes_map,
        itens,
        filas,
        mestres,
        pacientes,
        labs,
        procs_por_chave,
    ) = _carregar_contexto(db, ids)

    # Filtro por pedidos específicos (IDs de solicitacao_mestre). Útil para a
    # entrega imediata dos pedidos recém-marcados, sem trazer o lote inteiro.
    filtro_solicitacoes: set[int] = set()
    if solicitacao_ids:
        for valor in solicitacao_ids:
            try:
                filtro_solicitacoes.add(int(valor))
            except (TypeError, ValueError):
                continue
    if filtro_solicitacoes:
        itens = [it for it in itens if int(it.solicitacao_mestre_id) in filtro_solicitacoes]
        ids = sorted({int(it.lote_id) for it in itens})
        if not ids:
            raise HTTPException(
                status_code=404,
                detail="Nenhum pedido marcado foi encontrado nos lotes informados.",
            )

    # Acumuladores por lote e por unidade/PSF.
    lotes_acum: dict[int, dict[str, Any]] = {
        i: {"qtd_pacientes": 0, "qtd_exames": 0, "valor": Decimal("0"), "datas": set()}
        for i in ids
    }
    psfs_acum: dict[tuple[Any, ...], dict[str, Any]] = {}
    totais_por_codigo_geral: dict[str, dict[str, Any]] = {}

    for item in itens:
        lote = lotes_map[int(item.lote_id)]
        fila = filas.get(int(item.fila_psf_id))
        mestre = mestres.get(int(item.solicitacao_mestre_id))
        paciente = pacientes.get(int(item.paciente_id))

        unidade_id_pac = None
        for fonte in (
            getattr(fila, "unidade_saude_id", None),
            getattr(mestre, "unidade_saude_id", None),
            getattr(paciente, "unidade_saude_id", None),
        ):
            if fonte is not None:
                unidade_id_pac = int(fonte)
                break

        if unidade_id is not None and unidade_id_pac != int(unidade_id):
            continue

        unidade_nome = (
            (getattr(mestre, "unidade_psf", "") or "").strip()
            or (getattr(fila, "unidade_psf", "") or "").strip()
            or (getattr(paciente, "unidade_nome", "") or "").strip()
            or "Secretaria de Saúde"
        )
        chave = _chave_unidade(unidade_id_pac, unidade_nome)

        snapshot = _parse_exames_snapshot(item.exames_snapshot_json)
        exames, valor_pac, qtd_exames = _montar_exames(snapshot, procs_por_chave)
        if not exames:
            # Item legado sem snapshot: mantém o valor persistido no item.
            valor_pac = _dec(item.valor_consumido)

        paciente_nome = (
            (getattr(paciente, "nome", "") or "").strip()
            or (item.paciente_nome or "").strip()
            or "Paciente"
        )
        paciente_cpf = (
            (getattr(paciente, "cpf", "") or "").strip()
            or (item.paciente_cpf or "").strip()
        )
        paciente_cns = (getattr(paciente, "cns", "") or "").strip()
        paciente_nascimento = _iso(getattr(paciente, "nascimento", None))
        paciente_prontuario = (
            (getattr(paciente, "codigo_prontuario", "") or "").strip()
            or (item.paciente_prontuario or "").strip()
        )
        acs_nome = (getattr(paciente, "acs_nome", "") or "").strip()

        pedido = (
            (getattr(mestre, "codigo_solicitacao", "") or "").strip()
            or (getattr(fila, "codigo_solicitacao", "") or "").strip()
        )
        data_agendada = (
            getattr(mestre, "data_agendada", None)
            or getattr(fila, "data_agendada", None)
            or item.data_agendada
        )
        hora_agendada = (
            (getattr(mestre, "hora_agendada", "") or "").strip()
            or (getattr(fila, "hora_agendada", "") or "").strip()
            or "07:00"
        )
        laboratorio_nome = (
            (getattr(mestre, "laboratorio_nome_snapshot", "") or "").strip()
            or (lote.laboratorio_nome or "").strip()
            or (labs.get(int(lote.laboratorio_id)).nome if lote.laboratorio_id in labs else "")
        )
        tipo_fila = (
            (lote.tipo_fila or "").strip()
            or (getattr(fila, "tipo_fila", "") or "").strip()
        )

        _, preparo_instrucoes, _ = determinar_preparo(
            [str(exame.get("descricao") or "") for exame in exames]
        )
        paciente_out = {
            "fila_psf_id": int(item.fila_psf_id),
            "solicitacao_mestre_id": int(item.solicitacao_mestre_id),
            "pedido": pedido,
            "protocolo": pedido,
            "status": (
                (getattr(mestre, "status", "") or "").strip()
                or (getattr(fila, "status", "") or "").strip()
                or "agendado"
            ),
            "public_token": (
                (getattr(mestre, "public_token", "") or "").strip()
                or (getattr(fila, "public_token", "") or "").strip()
            ),
            "paciente_id": int(item.paciente_id),
            "paciente_nome": paciente_nome,
            "paciente_cpf": paciente_cpf,
            "paciente_cns": paciente_cns,
            "paciente_endereco": endereco_completo_paciente(paciente),
            "paciente_data_nascimento": paciente_nascimento,
            "paciente_prontuario": paciente_prontuario,
            "unidade_id": unidade_id_pac if unidade_id_pac is not None else 0,
            "unidade_nome": unidade_nome,
            "acs_nome": acs_nome,
            "medico_solicitante": (getattr(mestre, "medico_solicitante", "") or "").strip(),
            "data_pedido": _iso(getattr(fila, "data_pedido", None) or getattr(fila, "data_solicitacao", None)),
            "data_agendada": _iso(data_agendada),
            "hora_agendada": hora_agendada,
            "tipo_fila": tipo_fila,
            "prioridade": (getattr(fila, "prioridade", "") or "").strip(),
            "justificativa": (
                (getattr(fila, "justificativa", "") or "").strip()
                or (getattr(mestre, "justificativa", "") or "").strip()
            ),
            "laboratorio_nome": laboratorio_nome,
            "exames": exames,
            "itens": exames,
            "preparo_instrucoes": preparo_instrucoes,
            "qtd_exames": qtd_exames,
            "valor_total": money(valor_pac),
        }

        psf = psfs_acum.setdefault(
            chave,
            {
                "unidade_id": unidade_id_pac if unidade_id_pac is not None else 0,
                "unidade_nome": unidade_nome,
                "acs_nomes": set(),
                "qtd_pacientes": 0,
                "qtd_exames": 0,
                "valor": Decimal("0"),
                "datas": set(),
                "pacientes": [],
                "totais_codigo": {},
            },
        )
        psf["qtd_pacientes"] += 1
        psf["qtd_exames"] += qtd_exames
        psf["valor"] += valor_pac
        if acs_nome:
            psf["acs_nomes"].add(acs_nome)
        if data_agendada:
            psf["datas"].add(_iso(data_agendada))
        psf["pacientes"].append(paciente_out)

        for exame in exames:
            codigo = exame["codigo"] or str(exame["sigtap_id"])
            alvo = psf["totais_codigo"].setdefault(
                codigo,
                {
                    "codigo": exame["codigo"],
                    "descricao": exame["descricao"],
                    "sigla": exame["sigla"],
                    "quantidade": 0,
                },
            )
            alvo["quantidade"] += exame["quantidade"]

            geral = totais_por_codigo_geral.setdefault(
                codigo,
                {
                    "codigo": exame["codigo"],
                    "descricao": exame["descricao"],
                    "sigla": exame["sigla"],
                    "quantidade": 0,
                },
            )
            geral["quantidade"] += exame["quantidade"]

        lote_acum = lotes_acum[int(item.lote_id)]
        lote_acum["qtd_pacientes"] += 1
        lote_acum["qtd_exames"] += qtd_exames
        lote_acum["valor"] += valor_pac
        if data_agendada:
            lote_acum["datas"].add(_iso(data_agendada))

    psfs_out: list[dict] = []
    for psf in psfs_acum.values():
        pacientes_psf = sorted(
            psf["pacientes"],
            key=lambda p: (
                (p["paciente_nome"] or "").casefold(),
                p["data_agendada"],
                p["pedido"],
            ),
        )
        totais_codigo = sorted(
            psf["totais_codigo"].values(),
            key=lambda t: (t["codigo"] or "", t["descricao"] or ""),
        )
        psfs_out.append(
            {
                "unidade_id": psf["unidade_id"],
                "unidade_nome": psf["unidade_nome"],
                "acs_nomes": sorted(psf["acs_nomes"], key=str.casefold),
                "qtd_pacientes": psf["qtd_pacientes"],
                "qtd_exames": psf["qtd_exames"],
                "valor_consumido": money(psf["valor"]),
                "datas_coleta": sorted(psf["datas"]),
                "pacientes": pacientes_psf,
                "totais_por_codigo": totais_codigo,
            }
        )
    psfs_out.sort(key=lambda p: ((p["unidade_nome"] or "").casefold(), p["unidade_id"]))

    lotes_out: list[dict] = []
    for lote_id in ids:
        lote = lotes_map[lote_id]
        acum = lotes_acum[lote_id]
        tem_itens = acum["qtd_pacientes"] > 0
        if tem_itens:
            valor_lote = acum["valor"]
            qtd_pac = acum["qtd_pacientes"]
            # Item legado sem snapshot pode não ter contagem de exames.
            qtd_exa = acum["qtd_exames"] or int(lote.qtd_exames or 0)
            datas = acum["datas"] or set(_datas_lote_fallback(lote))
        elif unidade_id is not None:
            # Filtro por unidade sem pacientes: não reidrata totais do lote inteiro.
            valor_lote = Decimal("0")
            qtd_pac = 0
            qtd_exa = 0
            datas = set()
        else:
            valor_lote = _dec(lote.valor_consumido)
            qtd_pac = int(lote.qtd_pacientes or 0)
            qtd_exa = int(lote.qtd_exames or 0)
            datas = set(_datas_lote_fallback(lote))
        lotes_out.append(
            {
                "id": lote_id,
                "codigo_lote": lote.codigo_lote or "",
                "competencia": lote.competencia or "",
                "tipo_fila": lote.tipo_fila or "",
                "laboratorio_id": int(lote.laboratorio_id),
                "laboratorio_nome": (
                    (lote.laboratorio_nome or "").strip()
                    or (labs.get(int(lote.laboratorio_id)).nome if int(lote.laboratorio_id) in labs else "")
                ),
                "valor_consumido": money(valor_lote),
                "qtd_pacientes": qtd_pac,
                "qtd_exames": qtd_exa,
                "datas_coleta": sorted(datas),
            }
        )

    total_pacientes = sum(p["qtd_pacientes"] for p in psfs_out)
    total_exames = sum(p["qtd_exames"] for p in psfs_out)
    total_valor = sum((_dec(p["valor_consumido"]) for p in psfs_out), Decimal("0"))

    return {
        "lotes": lotes_out,
        "psfs": psfs_out,
        "totais_gerais": {
            "qtd_pacientes": total_pacientes,
            "qtd_exames": total_exames,
            "valor_consumido": money(total_valor),
        },
    }


# ==============================================================================
# PDF PURO (sem dependências externas)
# ==============================================================================

def _pdf_escape(texto: str) -> str:
    limpo = (texto or "").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    # WinAnsi/Latin-1 cobre os acentos do português; preserva o texto impresso.
    return "".join(c if 32 <= ord(c) <= 255 else "?" for c in limpo)


def _pdf_paginas(linhas: list[tuple[int, str]]) -> list[bytes]:
    """Quebra as linhas em páginas e devolve streams de conteúdo PDF."""
    paginas: list[bytes] = []
    for inicio in range(0, max(1, len(linhas)), _PAGINA_LINHAS):
        bloco = linhas[inicio : inicio + _PAGINA_LINHAS]
        comandos = ["BT", "50 800 Td"]
        for tamanho, texto in bloco:
            altura = tamanho + 4
            comandos.append(f"/F1 {tamanho} Tf")
            comandos.append(f"({_pdf_escape(texto[:_LARGURA_MAX_LINHA])}) Tj")
            comandos.append(f"0 -{altura} Td")
        comandos.append("ET")
        paginas.append("\n".join(comandos).encode("latin-1", "replace"))
    return paginas or [b"BT\n/F1 10 Tf\n50 800 Td\n( ) Tj\nET"]


def _montar_pdf(linhas: list[tuple[int, str]]) -> bytes:
    paginas = _pdf_paginas(linhas)
    total_paginas = len(paginas)
    objs: list[str | bytes] = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    kids: list[str] = []
    for indice, stream in enumerate(paginas):
        page_id = 4 + indice * 2
        content_id = page_id + 1
        kids.append(f"{page_id} 0 R")
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Contents {content_id} 0 R /Resources << /Font << /F1 3 0 R >> >> >>"
        )
        objs.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream"
        )
    objs[1] = (
        f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {total_paginas} >>"
    )

    saida = b"%PDF-1.4\n"
    offsets: list[int] = []
    for numero, obj in enumerate(objs, start=1):
        offsets.append(len(saida))
        if isinstance(obj, bytes):
            saida += f"{numero} 0 obj\n".encode("ascii") + obj + b"\nendobj\n"
        else:
            saida += f"{numero} 0 obj\n{obj}\nendobj\n".encode("latin-1", "replace")
    xref = len(saida)
    saida += b"xref\n"
    saida += f"0 {len(objs) + 1}\n".encode("ascii")
    saida += b"0000000000 65535 f \n"
    for offset in offsets:
        saida += f"{offset:010d} 00000 n \n".encode("ascii")
    saida += (
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode("ascii")
    return saida


def _linhas_comprovante(paciente: dict, lote_codigo: str = "") -> list[tuple[int, str]]:
    titulo = "MUNICÍPIO DE GUAPÉ - SECRETARIA MUNICIPAL DE SAÚDE"
    linhas: list[tuple[int, str]] = [
        (13, titulo),
        (10, "COMPROVANTE DE AGENDAMENTO DE EXAMES - LOTE LIBERADO"),
        (9, f"Lote: {lote_codigo or '—'}   Pedido: {paciente['pedido'] or '—'}"),
        (9, "-" * 100),
        (10, "DADOS DO PACIENTE"),
        (9, f"Nome: {paciente['paciente_nome']}"),
        (9, f"CPF: {paciente['paciente_cpf'] or '—'}   CNS: {paciente['paciente_cns'] or '—'}"),
        (
            9,
            f"Nascimento: {paciente['paciente_data_nascimento'] or '—'}   "
            f"Prontuário: {paciente['paciente_prontuario'] or '—'}",
        ),
        (9, f"Unidade/PSF: {paciente['unidade_nome']}   ACS: {paciente['acs_nome'] or '—'}"),
        *[
            (9, linha)
            for linha in _quebrar_linha(
                f"Endereço: {paciente.get('paciente_endereco') or 'não informado no cadastro'}"
            )
        ],
        (9, f"Laboratório: {paciente['laboratorio_nome'] or '—'}   Fila: {paciente['tipo_fila'] or '—'}"),
        (9, f"Coleta: {paciente['data_agendada'] or '—'} às {paciente['hora_agendada'] or '—'}"),
        (9, "-" * 100),
        (10, "EXAMES AUTORIZADOS (SIGTAP)"),
    ]
    exames = paciente.get("exames", [])
    for exame in exames[:22]:
        linhas.append(
            (
                9,
                f"{exame['codigo'] or exame['sigtap_id']}  [{exame['sigla']}]  "
                f"{exame['descricao']}  -  {exame['quantidade']} x "
                f"R$ {exame['valor_unitario']} = R$ {exame['valor_total']}",
            )
        )
    if len(exames) > 22:
        linhas.append((9, f"... e mais {len(exames) - 22} procedimento(s) neste pedido."))
    linhas.extend(
        [
            (9, "-" * 100),
            (
                10,
                f"TOTAL: {paciente['qtd_exames']} exame(s)  |  "
                f"Valor: R$ {paciente['valor_total']}",
            ),
            (9, "Jejum de 8 a 12 horas. Água pode ser consumida com moderação."),
            (9, ""),
            (9, "____________________________________________________"),
            (9, "Assinatura do Responsável / Secretaria Municipal de Saúde"),
        ]
    )
    return linhas


def _linhas_resumo_psf(psf: dict, lotes_codigos: list[str]) -> list[tuple[int, str]]:
    linhas: list[tuple[int, str]] = [
        (13, "MUNICÍPIO DE GUAPÉ - SECRETARIA MUNICIPAL DE SAÚDE"),
        (11, "RESUMO OPERACIONAL DE COMPROVANTES POR PSF"),
        (9, "-" * 100),
        (11, f"Unidade/PSF: {psf['unidade_nome']}"),
        (9, f"Unidade ID: {psf['unidade_id']}   Lote(s): {', '.join(lotes_codigos) or '—'}"),
        (9, f"ACS: {', '.join(psf['acs_nomes']) or '—'}"),
        (
            9,
            f"Pacientes: {psf['qtd_pacientes']}   Exames: {psf['qtd_exames']}   "
            f"Valor: R$ {psf['valor_consumido']}",
        ),
        (9, f"Datas de coleta: {', '.join(psf['datas_coleta']) or '—'}"),
        (9, "-" * 100),
        (10, "PACIENTES"),
    ]
    for paciente in psf["pacientes"]:
        linhas.append(
            (
                9,
                f"{paciente['pedido'] or '—'}  {paciente['paciente_nome']}  "
                f"({paciente['data_agendada'] or '—'} {paciente['hora_agendada'] or ''})  "
                f"{paciente['qtd_exames']} ex.  R$ {paciente['valor_total']}",
            )
        )
        for linha_end in _quebrar_linha(
            f"Endereço: {paciente.get('paciente_endereco') or 'não informado no cadastro'}",
            limite=_LARGURA_MAX_LINHA - 3,
        ):
            linhas.append((8, f"   {linha_end}"))
    linhas.extend([(9, "-" * 100), (10, "TOTAIS POR CÓDIGO SIGTAP")])
    for total in psf["totais_por_codigo"]:
        linhas.append(
            (
                8,
                f"{total['codigo'] or '—'}  [{total['sigla']}]  {total['descricao']}  "
                f"Qtd: {total['quantidade']}",
            )
        )
    return linhas


def _linhas_resumo_geral(payload: dict) -> list[tuple[int, str]]:
    linhas: list[tuple[int, str]] = [
        (13, "MUNICÍPIO DE GUAPÉ - SECRETARIA MUNICIPAL DE SAÚDE"),
        (11, "RESUMO GERAL - COMPROVANTES DE LIBERAÇÃO EM LOTE"),
        (9, "-" * 100),
        (10, "LOTES"),
    ]
    for lote in payload["lotes"]:
        linhas.append(
            (
                8,
                f"{lote['codigo_lote']}  Comp.: {lote['competencia']}  Fila: {lote['tipo_fila'] or '—'}  "
                f"Lab.: {lote['laboratorio_nome'] or '—'}",
            )
        )
        linhas.append(
            (
                8,
                f"   Pacientes: {lote['qtd_pacientes']}  Exames: {lote['qtd_exames']}  "
                f"Valor: R$ {lote['valor_consumido']}  "
                f"Datas: {', '.join(lote['datas_coleta']) or '—'}",
            )
        )
    linhas.extend([(9, "-" * 100), (10, "TOTAIS GERAIS")])
    geral = payload["totais_gerais"]
    linhas.append(
        (
            10,
            f"Pacientes: {geral['qtd_pacientes']}   Exames: {geral['qtd_exames']}   "
            f"Valor: R$ {geral['valor_consumido']}",
        )
    )
    linhas.extend([(9, "-" * 100), (10, "RESUMO POR PSF / UNIDADE")])
    for psf in payload["psfs"]:
        linhas.append(
            (
                8,
                f"{psf['unidade_nome']} (ID {psf['unidade_id']})  Pacientes: {psf['qtd_pacientes']}  "
                f"Exames: {psf['qtd_exames']}  Valor: R$ {psf['valor_consumido']}",
            )
        )
        linhas.append((8, f"   ACS: {', '.join(psf['acs_nomes']) or '—'}"))
        linhas.append((8, f"   Datas: {', '.join(psf['datas_coleta']) or '—'}"))

    totais: dict[str, dict[str, Any]] = {}
    for psf in payload["psfs"]:
        for total in psf["totais_por_codigo"]:
            chave = total["codigo"] or "—"
            alvo = totais.setdefault(
                chave,
                {
                    "codigo": total["codigo"],
                    "sigla": total["sigla"],
                    "descricao": total["descricao"],
                    "quantidade": 0,
                },
            )
            alvo["quantidade"] += total["quantidade"]
    linhas.extend([(9, "-" * 100), (10, "TOTAIS GERAIS POR CÓDIGO SIGTAP")])
    for total in sorted(totais.values(), key=lambda t: (t["codigo"] or "", t["descricao"] or "")):
        linhas.append(
            (
                8,
                f"{total['codigo'] or '—'}  [{total['sigla']}]  {total['descricao']}  "
                f"Qtd: {total['quantidade']}",
            )
        )
    return linhas


def _nome_unico(usados: set[str], base: str) -> str:
    nome = base
    contador = 2
    while nome in usados:
        nome = f"{base.rsplit('.', 1)[0]}_{contador}.pdf"
        contador += 1
    usados.add(nome)
    return nome


def gerar_pacote_zip_comprovantes_lote(
    db: Session,
    lote_ids: Iterable[int] = (),
    unidade_id: int | None = None,
    solicitacao_ids: Iterable[int] | None = None,
) -> tuple[bytes, str]:
    """Gera o ZIP com resumo geral, resumos por PSF e comprovantes por paciente."""
    payload = montar_comprovantes_lote(
        db, lote_ids, unidade_id, solicitacao_ids=solicitacao_ids
    )
    lotes_codigos = [l["codigo_lote"] for l in payload["lotes"] if l["codigo_lote"]]

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("resumo_geral.pdf", _montar_pdf(_linhas_resumo_geral(payload)))

        slugs_usados: set[str] = set()
        for psf in payload["psfs"]:
            slug = slug_psf(psf["unidade_nome"], psf["unidade_id"])
            if slug in slugs_usados:
                slug = f"{slug}-{psf['unidade_id']}"
            slugs_usados.add(slug)

            zf.writestr(
                f"por_psf/{slug}/resumo_{slug}.pdf",
                _montar_pdf(_linhas_resumo_psf(psf, lotes_codigos)),
            )

            nomes_usados: set[str] = set()
            for paciente in psf["pacientes"]:
                pedido = _nome_arquivo_pessoa(paciente["pedido"], f"pedido_{paciente['fila_psf_id']}")
                nome = _nome_arquivo_pessoa(paciente["paciente_nome"], f"paciente_{paciente['paciente_id']}")
                nome_arquivo = _nome_unico(nomes_usados, f"{pedido}_{nome}.pdf")
                dados_pdf = dict(paciente)
                dados_pdf["lote_codigo"] = lotes_codigos[0] if lotes_codigos else ""
                zf.writestr(
                    f"por_psf/{slug}/comprovantes/{nome_arquivo}",
                    gerar_pdf_comprovante_oficial(dados_pdf),
                )

    if len(lotes_codigos) == 1:
        nome_zip = f"comprovantes_lote_{lotes_codigos[0]}.zip"
    else:
        ids_txt = "_".join(str(l["id"]) for l in payload["lotes"])
        nome_zip = f"comprovantes_lote_{ids_txt}.zip"
    return buf.getvalue(), nome_zip
