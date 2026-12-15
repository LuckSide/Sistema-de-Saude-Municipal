"""Grupos de pacientes para lançamentos coletivos de produção (BPA-C).

O grupo é um cadastro reutilizável: a equipe monta uma vez a lista de
participantes (por exemplo, o grupo de hipertensos da UBS) e, a cada
atendimento coletivo, seleciona o grupo no lançamento. A produção é
gravada por paciente, com a idade de cada um, e o BPA-C consolida as
linhas na exportação oficial.
"""

from datetime import date, datetime
import re

from fastapi import HTTPException
from sqlmodel import Session, select

from app.models.producao_ambulatorial import (
    ProducaoAmbulatorial,
    ProducaoGrupo,
    ProducaoGrupoPaciente,
)
from app.models.tfd import Paciente
from app.models.user import User
from app.schemas.producao_ambulatorial import (
    ProducaoAmbulatorialCreate,
    ProducaoGrupoCreate,
    ProducaoGrupoLancamentoIn,
    ProducaoGrupoPacienteOut,
    ProducaoGrupoUpdate,
)
from app.services.producao_service import (
    calcular_idade_em_anos,
    validar_e_preparar_dados_producao,
)

IBGE_GUAPE = "312810"


def _somente_digitos(valor: str | None) -> str:
    return re.sub(r"\D", "", valor or "")


def _municipio_ibge(paciente: Paciente) -> str:
    municipio = (paciente.municipio or "").strip()
    if re.fullmatch(r"\d{6,7}", municipio):
        return municipio
    return IBGE_GUAPE


def _paciente_out(paciente: Paciente, referencia: date | None = None) -> ProducaoGrupoPacienteOut:
    return ProducaoGrupoPacienteOut(
        paciente_id=int(paciente.id or 0),
        nome=paciente.nome or "",
        cpf=_somente_digitos(paciente.cpf)[:11],
        cns=_somente_digitos(paciente.cns)[:15],
        nascimento=paciente.nascimento,
        sexo=paciente.sexo or "",
        idade=(
            calcular_idade_em_anos(paciente.nascimento, referencia or date.today())
            if paciente.nascimento
            else None
        ),
    )


def _buscar_pacientes(db: Session, paciente_ids: list[int]) -> list[Paciente]:
    ids = list(dict.fromkeys(int(pid) for pid in paciente_ids if pid))
    if not ids:
        return []
    pacientes = list(
        db.exec(select(Paciente).where(Paciente.id.in_(ids))).all()
    )
    encontrados = {int(p.id) for p in pacientes if p.id}
    faltantes = [pid for pid in ids if pid not in encontrados]
    if faltantes:
        raise HTTPException(
            status_code=422,
            detail=f"Paciente(s) não encontrado(s) no cadastro: {', '.join(map(str, faltantes))}.",
        )
    inativos = [p.nome for p in pacientes if (p.situacao_cadastral or "ativo") != "ativo"]
    if inativos:
        raise HTTPException(
            status_code=422,
            detail=(
                "Remova do grupo os pacientes que não estão ativos: "
                + ", ".join(inativos)
                + "."
            ),
        )
    return pacientes


def _membros_do_grupo(db: Session, grupo_id: int) -> list[Paciente]:
    return list(
        db.exec(
            select(Paciente)
            .join(
                ProducaoGrupoPaciente,
                ProducaoGrupoPaciente.paciente_id == Paciente.id,
            )
            .where(ProducaoGrupoPaciente.grupo_id == grupo_id)
            .order_by(Paciente.nome)
        ).all()
    )


def _serializar_grupo(db: Session, grupo: ProducaoGrupo) -> dict:
    membros = _membros_do_grupo(db, int(grupo.id or 0))
    return {
        "id": int(grupo.id or 0),
        "nome": grupo.nome,
        "descricao": grupo.descricao or "",
        "ativo": bool(grupo.ativo),
        "total_pacientes": len(membros),
        "pacientes": [_paciente_out(p).model_dump() for p in membros],
    }


def listar_grupos(db: Session, incluir_inativos: bool = False) -> list[dict]:
    stmt = select(ProducaoGrupo).order_by(ProducaoGrupo.nome)
    if not incluir_inativos:
        stmt = stmt.where(ProducaoGrupo.ativo == True)  # noqa: E712
    return [_serializar_grupo(db, grupo) for grupo in db.exec(stmt).all()]


def criar_grupo(db: Session, dados: ProducaoGrupoCreate, usuario: User | None = None) -> dict:
    nome = (dados.nome or "").strip()
    if not nome:
        raise HTTPException(status_code=422, detail="Informe um nome para o grupo.")

    pacientes = _buscar_pacientes(db, dados.paciente_ids)
    grupo = ProducaoGrupo(
        nome=nome,
        descricao=(dados.descricao or "").strip(),
        ativo=True,
        usuario_id=usuario.id if usuario else None,
    )
    try:
        db.add(grupo)
        db.flush()
        for paciente in pacientes:
            db.add(
                ProducaoGrupoPaciente(
                    grupo_id=int(grupo.id or 0),
                    paciente_id=int(paciente.id or 0),
                )
            )
        db.commit()
        db.refresh(grupo)
    except Exception:
        db.rollback()
        raise

    return _serializar_grupo(db, grupo)


def atualizar_grupo(
    db: Session,
    grupo_id: int,
    dados: ProducaoGrupoUpdate,
    usuario: User | None = None,
) -> dict:
    grupo = db.get(ProducaoGrupo, grupo_id)
    if not grupo:
        raise HTTPException(status_code=404, detail="Grupo de pacientes não encontrado.")

    if dados.nome is not None:
        nome = dados.nome.strip()
        if not nome:
            raise HTTPException(status_code=422, detail="Informe um nome para o grupo.")
        grupo.nome = nome
    if dados.descricao is not None:
        grupo.descricao = dados.descricao.strip()
    if dados.ativo is not None:
        grupo.ativo = dados.ativo

    try:
        if dados.paciente_ids is not None:
            pacientes = _buscar_pacientes(db, dados.paciente_ids)
            # Remove os vínculos antigos antes de regravar a lista.
            for vinculo in db.exec(
                select(ProducaoGrupoPaciente).where(
                    ProducaoGrupoPaciente.grupo_id == grupo_id
                )
            ).all():
                db.delete(vinculo)
            db.flush()
            for paciente in pacientes:
                db.add(
                    ProducaoGrupoPaciente(
                        grupo_id=grupo_id,
                        paciente_id=int(paciente.id or 0),
                    )
                )
        grupo.atualizado_em = datetime.utcnow()
        db.add(grupo)
        db.commit()
        db.refresh(grupo)
    except Exception:
        db.rollback()
        raise

    return _serializar_grupo(db, grupo)


def excluir_grupo(db: Session, grupo_id: int) -> None:
    grupo = db.get(ProducaoGrupo, grupo_id)
    if not grupo:
        raise HTTPException(status_code=404, detail="Grupo de pacientes não encontrado.")
    try:
        for vinculo in db.exec(
            select(ProducaoGrupoPaciente).where(
                ProducaoGrupoPaciente.grupo_id == grupo_id
            )
        ).all():
            db.delete(vinculo)
        db.delete(grupo)
        db.commit()
    except Exception:
        db.rollback()
        raise


def criar_producao_grupo(
    db: Session,
    dados: ProducaoGrupoLancamentoIn,
    usuario: User | None = None,
) -> list[ProducaoAmbulatorial]:
    """Grava uma produção BPA-C para cada participante do grupo.

    A operação é atômica: se um participante falhar na validação do
    SIGTAP/SIA, nenhum registro do grupo é persistido.
    """
    grupo = db.get(ProducaoGrupo, dados.grupo_id)
    if not grupo or not grupo.ativo:
        raise HTTPException(status_code=404, detail="Grupo de pacientes não encontrado ou inativo.")

    membros = _membros_do_grupo(db, int(grupo.id or 0))
    if not membros:
        raise HTTPException(
            status_code=422,
            detail="O grupo selecionado não possui pacientes. Edite o grupo e adicione participantes.",
        )

    base = dados.model_dump(exclude={"grupo_id"})
    data_atendimento = base.get("data_atendimento") or date.today()
    registros: list[ProducaoAmbulatorial] = []

    try:
        for paciente in membros:
            if (paciente.situacao_cadastral or "ativo") != "ativo":
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Paciente '{paciente.nome}' não está ativo. "
                        "Remova-o do grupo antes de lançar a produção."
                    ),
                )

            idade = (
                calcular_idade_em_anos(paciente.nascimento, data_atendimento)
                if paciente.nascimento
                else None
            )
            payload = {
                **base,
                "paciente_id": paciente.id,
                "paciente_nome": paciente.nome or "",
                "paciente_cpf": _somente_digitos(paciente.cpf)[:11],
                "paciente_cns": _somente_digitos(paciente.cns)[:15],
                "paciente_sexo": paciente.sexo or "",
                "paciente_data_nascimento": paciente.nascimento,
                "paciente_municipio_ibge": _municipio_ibge(paciente),
                "paciente_raca_cor": "99",
                "paciente_etnia": "",
                "paciente_nacionalidade": "010",
                "carater_atendimento": "01",
                "paciente_cep": _somente_digitos(paciente.cep)[:8],
                "paciente_logradouro": paciente.endereco or "",
                "paciente_numero": paciente.endereco_numero or "",
                "paciente_complemento": paciente.complemento or "",
                "paciente_bairro": paciente.bairro or "",
                "paciente_telefone": _somente_digitos(paciente.telefone)[:15],
                "paciente_situacao_rua": "N",
                "paciente_sem_cpf": "N" if _somente_digitos(paciente.cpf) else "S",
                "idade_paciente_informada": idade,
                "origem": "LANCAMENTO_GRUPO",
            }

            try:
                preparado = validar_e_preparar_dados_producao(
                    db,
                    ProducaoAmbulatorialCreate(**payload),
                    usuario_atual=usuario,
                )
            except HTTPException as exc:
                raise HTTPException(
                    status_code=exc.status_code,
                    detail=f"Paciente '{paciente.nome}': {exc.detail}",
                ) from exc

            if preparado["instrumento_registro"] != "BPA-C":
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Paciente '{paciente.nome}': o lançamento por grupo é exclusivo "
                        "de procedimentos BPA-C (consolidados). Para BPA-I, use o "
                        "Lote de Pacientes."
                    ),
                )

            registro = ProducaoAmbulatorial(**preparado)
            registro.criado_em = datetime.utcnow()
            db.add(registro)
            registros.append(registro)

        db.commit()
        for registro in registros:
            db.refresh(registro)
        return registros
    except Exception:
        db.rollback()
        raise
