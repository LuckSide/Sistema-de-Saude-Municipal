"""Restrições de lançamento por categoria profissional (CBO).

Regras de negócio da regulação municipal:

- Médicos (CBO 225xxx) e ginecologistas/obstetras (225250) podem lançar
  qualquer procedimento na fila do TFD, incluindo Ultrassom Obstétrico e
  Ultrassom Morfológico.
- Enfermeiros (CBO 2235xx) podem lançar procedimentos na fila do TFD, mas
  NÃO podem solicitar Ultrassom Obstétrico nem Ultrassom Morfológico.

A validação é aplicada no backend (fonte da verdade) e replicada no
frontend via o perfil retornado em ``/api/me``. Nenhuma tabela nova é
necessária: o CBO vem do cadastro de ``Medico`` vinculado à conta.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException
from sqlmodel import Session, select

from app.models.cadastros_saude import Medico
from app.models.tfd import TipoFila
from app.models.user import User

# CBOs que identificam enfermagem (família 2235). Inclui o CBO genérico.
PREFIXOS_CBO_ENFERMEIRO = ("2235",)
# CBOs médicos (família 225x).
PREFIXOS_CBO_MEDICO = ("225",)

# Códigos SIGTAP de ultrassonografia obstétrica (inclui Doppler obstétrico).
CODIGOS_ULTRASSOM_OBSTETRICO = frozenset(
    {
        "0205010059",  # ULTRASSONOGRAFIA DOPPLER DE FLUXO OBSTETRICO
        "0205020143",  # ULTRASSONOGRAFIA OBSTETRICA
        "0205020151",  # ULTRASSONOGRAFIA OBSTETRICA C/ DOPPLER COLORIDO E PULSADO
    }
)


def _sem_acentos(texto: str) -> str:
    import unicodedata

    base = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in base if not unicodedata.combining(c))


def _normalizar(texto: str) -> str:
    return _sem_acentos(texto or "").lower()


def normalizar_cbo(cbo: str | None) -> str:
    return "".join(c for c in (cbo or "") if c.isdigit())


def cbo_e_enfermeiro(cbo: str | None) -> bool:
    limpo = normalizar_cbo(cbo)
    return bool(limpo) and limpo.startswith(PREFIXOS_CBO_ENFERMEIRO)


def cbo_e_medico(cbo: str | None) -> bool:
    limpo = normalizar_cbo(cbo)
    return bool(limpo) and limpo.startswith(PREFIXOS_CBO_MEDICO)


def procedimento_e_ultrassom_obstetrico_morfologico(
    exame: str | None,
    codigo_procedimento: str | None = None,
    tipo_fila: str | None = None,
) -> bool:
    """Detecta Ultrassom Obstétrico / Morfológico por código ou descrição."""
    cod = "".join(c for c in (codigo_procedimento or "") if c.isdigit())
    if cod in CODIGOS_ULTRASSOM_OBSTETRICO:
        return True

    texto = _normalizar(f"{exame or ''} {tipo_fila or ''}")
    if not texto.strip():
        return False

    tem_ultrassom = any(
        termo in texto
        for termo in (
            "ultrassom",
            "ultrassonografia",
            "ultra-som",
            "ecografia",
            "usg",
            "doppler",
        )
    )
    if not tem_ultrassom:
        return False

    return any(
        termo in texto
        for termo in (
            "obstetric",
            "obstetríc",
            "morfológic",
            "morfologic",
            "gestacional",
            "gestac",
        )
    ) and "nao obstetric" not in texto and "não obstétrica" not in texto


def _cbos_da_fila(fila: TipoFila | None) -> list[str]:
    if fila is None:
        return []
    from app.services.sigtap_hierarquia import parse_cbos_lista

    return [normalizar_cbo(c) for c in parse_cbos_lista(fila.cbos_permitidos) if normalizar_cbo(c)]


def _cbo_liberado_na_lista(cbo_profissional: str | None, cbos_permitidos: list[str]) -> bool:
    alvo = normalizar_cbo(cbo_profissional)
    if not alvo:
        return False
    for permitido in cbos_permitidos:
        if alvo == permitido:
            return True
        # Permite liberar uma família (ex.: "2235") para todos os CBOs dela.
        if len(permitido) >= 4 and alvo.startswith(permitido):
            return True
    return False


def _filas_por_nome(db: Session, tipo_fila: str | None) -> list[TipoFila]:
    nome = _normalizar((tipo_fila or "").strip())
    if not nome:
        return []
    filas: list[TipoFila] = []
    for tf in db.exec(select(TipoFila)).all():
        candidatos = [tf.nome, tf.codigo, *((tf.sinonimos or "").split(","))]
        if any(_normalizar(c or "").strip() == nome for c in candidatos):
            filas.append(tf)
    return filas


def cbo_liberado_na_fila(
    db: Session,
    cbo: str | None,
    *,
    tipo_fila: str | None = None,
    fila_id: int | None = None,
) -> bool:
    """True quando o CBO do profissional está explicitamente liberado no tipo de fila.

    A lista ``cbos_permitidos`` do tipo de serviço vale tanto para quem executa
    quanto para quem requisita/lança o procedimento na fila. Ao liberar um CBO
    nessa configuração, a trava padrão da enfermagem para ultrassom
    obstétrico/morfológico deixa de bloquear aquele CBO naquela fila.
    """
    if not normalizar_cbo(cbo):
        return False
    filas: list[TipoFila] = []
    if fila_id is not None:
        try:
            tf_id = db.get(TipoFila, int(fila_id))
        except Exception:
            tf_id = None
        if tf_id is not None:
            filas.append(tf_id)
    filas.extend(_filas_por_nome(db, tipo_fila))
    vistos: set[int] = set()
    for fila in filas:
        chave = int(fila.id) if fila.id is not None else id(fila)
        if chave in vistos:
            continue
        vistos.add(chave)
        if _cbo_liberado_na_lista(cbo, _cbos_da_fila(fila)):
            return True
    return False


@dataclass(frozen=True)
class PerfilProfissional:
    cbo: str
    conselho: str
    nome: str
    e_enfermeiro: bool
    e_medico: bool
    restringe_ultrassom: bool

    def to_dict(self) -> dict:
        return {
            "cbo": self.cbo,
            "conselho": self.conselho,
            "nome": self.nome,
            "e_enfermeiro": self.e_enfermeiro,
            "e_medico": self.e_medico,
            "restringe_ultrassom": self.restringe_ultrassom,
        }


def _perfil_de_medico(med: Medico) -> PerfilProfissional:
    cbo = normalizar_cbo(getattr(med, "cbo_codigo", ""))
    conselho = (getattr(med, "conselho_tipo", "") or "").upper()
    e_enfermeiro = cbo_e_enfermeiro(cbo) or conselho == "COREN"
    e_medico = cbo_e_medico(cbo) or conselho in ("CRM", "CRO", "CREFITO", "CRP", "CRESS", "CRN", "CRFa") and not e_enfermeiro
    return PerfilProfissional(
        cbo=cbo,
        conselho=conselho,
        nome=getattr(med, "nome", "") or "",
        e_enfermeiro=e_enfermeiro,
        e_medico=e_medico,
        restringe_ultrassom=e_enfermeiro,
    )


def perfil_usuario(db: Session, ator: User | None) -> PerfilProfissional | None:
    """Resolve o perfil profissional a partir do médico vinculado à conta."""
    if ator is None:
        return None
    mid = getattr(ator, "medico_id", None)
    if not mid:
        return None
    try:
        med = db.get(Medico, int(mid))
    except Exception:
        med = None
    if not med:
        return None
    return _perfil_de_medico(med)


def resolver_cbo_lancamento(
    db: Session,
    ator: User | None,
    medico_id: int | None = None,
) -> PerfilProfissional | None:
    """Escolhe o perfil mais restritivo entre o usuário e o profissional escolhido.

    A trava por enfermagem é aplicada tanto ao operador logado quanto ao
    médico selecionado no lançamento, evitando burla por troca de médico.
    """
    candidatos: list[PerfilProfissional] = []
    perfil_ator = perfil_usuario(db, ator)
    if perfil_ator is not None:
        candidatos.append(perfil_ator)
    if medico_id:
        try:
            med = db.get(Medico, int(medico_id))
        except Exception:
            med = None
        if med is not None:
            candidatos.append(_perfil_de_medico(med))
    if not candidatos:
        return None
    for perfil in candidatos:
        if perfil.restringe_ultrassom:
            return perfil
    return candidatos[0]


def validar_lancamento_tfd_por_cbo(
    db: Session,
    ator: User | None,
    *,
    exame: str | None = None,
    codigo_procedimento: str | None = None,
    tipo_fila: str | None = None,
    fila_id: int | None = None,
    medico_id: int | None = None,
) -> None:
    """Bloqueia ultrassom obstétrico/morfológico para enfermagem (HTTP 403).

    Superusuário é isento (papel administrativo). Sem CBO cadastrado, mantém o
    comportamento legado liberando o lançamento. Se o CBO da enfermagem estiver
    explicitamente liberado nas regras do tipo de fila (``cbos_permitidos``),
    o lançamento/requisição naquela fila é permitido.
    """
    if ator is not None and bool(getattr(ator, "is_superuser", False)):
        return
    if not procedimento_e_ultrassom_obstetrico_morfologico(
        exame, codigo_procedimento, tipo_fila
    ):
        return
    perfil = resolver_cbo_lancamento(db, ator, medico_id)
    if perfil is not None and perfil.restringe_ultrassom:
        if cbo_liberado_na_fila(
            db, perfil.cbo, tipo_fila=tipo_fila, fila_id=fila_id
        ):
            return
        raise HTTPException(
            403,
            "Procedimento restrito: Ultrassom Obstétrico e Ultrassom Morfológico "
            "só podem ser solicitados por médico (incluindo ginecologista/obstetra). "
            "Enfermagem deve encaminhar o pedido ao profissional médico da unidade.",
        )
