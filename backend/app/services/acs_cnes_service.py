"""Resolução do ACS (Agente Comunitário de Saúde) usando o cadastro do CNES.

O e-SUS PEC é a fonte prioritária dos cadastros, mas o vínculo do ACS com a
equipe/microárea pode vir desatualizado (família que mudou de território, visita
antiga de outra equipe etc.). O CNES, agora importado pelo sistema, traz a
lotação vigente do profissional na equipe. Este serviço usa esse vínculo como
autoridade para validar/definir o ACS do paciente:

1. Se o ACS atual pertence à equipe CNES do paciente, é preservado.
2. Se não pertence, usa o ACS da microárea (quando o PEC informar) desde que
   ele também pertença à equipe.
3. Caso contrário, usa um ACS vinculado à equipe CNES (ou, sem vínculo de
   equipe, um ACS lotado na unidade do paciente).

Sem dados do CNES para a equipe/unidade, devolve ``None`` e o fluxo do PEC
continua com o comportamento anterior.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from sqlmodel import Session, select

from app.models.cadastros_saude import EquipeProfissional, EquipeSaude, Medico
from app.models.tfd import Paciente


def normalizar_nome_acs(valor: str | None) -> str:
    """Normaliza nome para comparação (sem acentos, pontuação e caixa)."""
    bruto = unicodedata.normalize("NFKD", valor or "")
    sem_acentos = bruto.encode("ascii", "ignore").decode("ascii")
    limpo = re.sub(r"[^A-Za-z0-9\s]", " ", sem_acentos)
    return " ".join(limpo.split()).strip().upper()


def _eh_acs(medico: Medico, funcao: str = "") -> bool:
    """Identifica ACS pelo CBO/função, excluindo Agente de Combate a Endemias."""
    cbo = (getattr(medico, "cbo_codigo", "") or "").strip()
    texto = normalizar_nome_acs(
        " ".join(
            [
                funcao or "",
                getattr(medico, "cbo_descricao", "") or "",
                getattr(medico, "especialidade", "") or "",
            ]
        )
    )
    if "COMBATE A ENDEMIAS" in texto or re.search(r"\bACE\b", texto):
        return False
    if cbo.startswith(("515105", "322255", "352210")):
        return True
    return "AGENTE COMUNIT" in texto or "AGENTE DE SAUDE" in texto or texto.strip() == "ACS"


def _parse_ids_csv(valor: str | None) -> list[int]:
    ids: list[int] = []
    for parte in str(valor or "").replace("[", "").replace("]", "").split(","):
        p = parte.strip()
        if p.isdigit():
            uid = int(p)
            if uid > 0 and uid not in ids:
                ids.append(uid)
    return ids


@dataclass
class MapaAcsCnes:
    """ACS por INE da equipe e por unidade de saúde."""

    por_ine: dict[str, list[str]] = field(default_factory=dict)
    por_unidade: dict[int, list[str]] = field(default_factory=dict)

    @property
    def vazio(self) -> bool:
        return not self.por_ine and not self.por_unidade


def _adicionar(destino: dict, chave, nome: str) -> None:
    if not chave:
        return
    nome_limpo = " ".join((nome or "").split()).strip()
    if not nome_limpo:
        return
    atual = destino.setdefault(chave, [])
    if nome_limpo not in atual:
        atual.append(nome_limpo)


def carregar_mapa_acs_cnes(db: Session) -> MapaAcsCnes:
    """Monta o mapa de ACS a partir de ``equipes_saude``/``equipes_profissionais``.

    Inclui também ACS que tenham CBO de agente comunitário e unidades vinculadas
    em ``medicos.unidades_ids``, cobrindo bases em que o vínculo de equipe ainda
    não foi importado.
    """
    mapa = MapaAcsCnes()
    equipes = {
        int(eq.id): eq
        for eq in db.exec(select(EquipeSaude)).all()
        if eq.id is not None
    }
    medicos = {
        int(m.id): m
        for m in db.exec(select(Medico)).all()
        if m.id is not None
    }

    for ep in db.exec(select(EquipeProfissional)).all():
        med = medicos.get(int(ep.medico_id))
        eq = equipes.get(int(ep.equipe_id))
        if not med or not eq:
            continue
        # O flag ``medicos.ativo`` vem do CNES e pode estar defasado (ex.: ACS
        # ativo no PEC marcado como inativo localmente). O vínculo com a equipe
        # continua válido para resolver o ACS; só a equipe inativa é ignorada.
        if not bool(getattr(eq, "ativo", True)):
            continue
        if not _eh_acs(med, ep.funcao or ""):
            continue
        ine = (eq.ine or "").strip()
        if ine:
            _adicionar(mapa.por_ine, ine, med.nome)
            if ine.isdigit():
                _adicionar(mapa.por_ine, ine.zfill(10), med.nome)
        if eq.unidade_saude_id:
            _adicionar(mapa.por_unidade, int(eq.unidade_saude_id), med.nome)

    # Fallback para ACS sem vínculo de equipe importado, mas lotado em unidades.
    for med in medicos.values():
        if not _eh_acs(med):
            continue
        for uid in _parse_ids_csv(getattr(med, "unidades_ids", "")):
            _adicionar(mapa.por_unidade, uid, med.nome)

    for lista in list(mapa.por_ine.values()) + list(mapa.por_unidade.values()):
        lista.sort(key=normalizar_nome_acs)
    return mapa


def resolver_acs_cnes(
    mapa: MapaAcsCnes | None,
    *,
    ine: str | None = None,
    unidade_id: int | None = None,
    acs_atual: str | None = None,
    acs_microarea: str | None = None,
) -> str | None:
    """Escolhe o ACS válido para a equipe/unidade do paciente.

    Retorna ``None`` quando o CNES não tem ACS para a equipe/unidade (para que o
    chamador use a cadeia do PEC) e ``""`` quando tem ACS, mas nenhum ACS vindo
    do PEC pertence a ela (para que o chamador preserve o ACS atual em vez de
    sortear um responsável).
    """
    if mapa is None or mapa.vazio:
        return None

    candidatos_ine: list[str] = []
    ine_txt = (ine or "").strip()
    if ine_txt:
        candidatos_ine = mapa.por_ine.get(ine_txt) or []
        if not candidatos_ine and ine_txt.isdigit():
            candidatos_ine = mapa.por_ine.get(ine_txt.zfill(10)) or []

    candidatos_unidade: list[str] = []
    if unidade_id:
        candidatos_unidade = mapa.por_unidade.get(int(unidade_id)) or []

    # A unidade atual do paciente é a barreira mais forte contra ACS de outro
    # PSF. Só usa o INE quando a unidade não tem ACS conhecido no CNES.
    if candidatos_unidade:
        candidatos = candidatos_unidade
    elif candidatos_ine:
        candidatos = candidatos_ine
    else:
        return None

    alvo = normalizar_nome_acs(acs_atual)
    if alvo:
        for nome in candidatos:
            if normalizar_nome_acs(nome) == alvo:
                return nome

    alvo_micro = normalizar_nome_acs(acs_microarea)
    if alvo_micro:
        for nome in candidatos:
            if normalizar_nome_acs(nome) == alvo_micro:
                return nome

    # Havia ACS no PEC, mas ele não pertence à equipe/unidade do CNES.
    # Com um único ACS na equipe/unidade não há ambiguidade: assume ele.
    # Com vários, devolve "" para o chamador preservar o ACS atual em vez de
    # sortear o primeiro da lista (origem de agentes errados em massa).
    if len(candidatos) == 1:
        return candidatos[0]
    return ""


def reconciliar_acs_pacientes_cnes(db: Session) -> int:
    """Corrige o ``acs_nome`` de pacientes já cadastrados usando o CNES.

    Percorre apenas pacientes com equipe ou unidade definida. Não faz commit;
    o chamador controla a transação. Retorna quantos registros foram alterados.
    """
    mapa = carregar_mapa_acs_cnes(db)
    if mapa.vazio:
        return 0

    atualizados = 0
    for paciente in db.exec(select(Paciente)).all():
        ine = (getattr(paciente, "equipe_ine", "") or "").strip()
        uid = getattr(paciente, "unidade_saude_id", None)
        if not ine and not uid:
            continue
        novo = resolver_acs_cnes(
            mapa,
            ine=ine,
            unidade_id=uid,
            acs_atual=getattr(paciente, "acs_nome", ""),
        )
        if novo and novo != (getattr(paciente, "acs_nome", "") or ""):
            paciente.acs_nome = novo[:150]
            db.add(paciente)
            atualizados += 1
    return atualizados
