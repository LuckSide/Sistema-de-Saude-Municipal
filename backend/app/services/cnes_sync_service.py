"""Motor de deduplicação, match seguro e upsert idempotente do CNES.

Responsável por consolidar unidades de saúde, profissionais, vínculos de lotação,
serviços especializados e equipes (INE) oriundos de conectores CNES (API DATASUS,
XML/ZIP oficial ou importação manual), garantindo:
- Proteção contra concorrência via PostgreSQL advisory lock (`LOCK_CNES_SYNC`).
- Proteção LGPD: jamais sobrescreve CNS/CPF locais válidos com valores vazios ou
  mascarados (`***`, `XXX`, `00000000000`, `999999999999999`).
- Preservação integral de IDs primários e vínculos locais (`User.medico_id`, filas,
  agendamentos e viagens TFD).
- Suporte a simulação (`dry_run=True`) com `flush()` + `rollback()` sem alterar
  `IntegrationSettings`.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlmodel import Session, select

from app.core.validators import UFS, so_digitos, valida_cns, valida_cpf
from app.db.advisory import advisory_lock
from app.models.cadastros_saude import (
    EquipeProfissional,
    EquipeSaude,
    Medico,
    UnidadeMedico,
    UnidadeSaude,
    UnidadeServicoEspecializado,
)
from app.models.integracoes import IntegrationSettings
from app.models.settings import SystemSettings

LOCK_CNES_SYNC = 847291997


class CnesSyncEmAndamentoError(HTTPException):
    """Exceção lançada quando já há uma sincronização do CNES em execução."""

    def __init__(
        self,
        detail: str = (
            "Já existe uma sincronização ou importação do CNES em andamento. "
            "Aguarde a conclusão."
        ),
    ) -> None:
        super().__init__(status_code=409, detail=detail)


# ---------------------------------------------------------------------------
# Normalização e proteção LGPD
# ---------------------------------------------------------------------------


def normalizar_cnes(cnes: str | None) -> str:
    """Normaliza código CNES para 7 dígitos com zeros à esquerda, ou '' se inválido."""
    d = so_digitos(cnes)
    if 1 <= len(d) <= 7 and int(d) > 0:
        return d.zfill(7)
    return ""


def normalizar_nome_cnes(texto: str | None) -> str:
    """Remove acentos e pontuação, colapsa espaços e converte para maiúsculas."""
    bruto = unicodedata.normalize("NFKD", (texto or ""))
    sem_acentos = bruto.encode("ascii", "ignore").decode("ascii")
    limpo = re.sub(r"[^A-Za-z0-9\s]", " ", sem_acentos)
    return " ".join(limpo.split()).strip().upper()


def eh_mascarado_ou_vazio(
    valor: str | None,
    tamanho_esperado: int | None = None,
) -> bool:
    """Retorna True se o valor estiver vazio, mascarado (LGPD) ou com tamanho inválido."""
    if valor is None:
        return True
    txt = str(valor).strip()
    if not txt:
        return True

    upper = txt.upper()
    if "*" in upper:
        return True
    # Detecta mascaramento com 'X' (ex: 'XXX', '123XXX456', 'XXX.123.456-XX')
    if re.search(r"X{2,}|(?<=[\d.\-/])X|X(?=[\d.\-/])", upper) or upper == "X":
        return True

    digitos = so_digitos(txt)
    if not digitos:
        return True
    if len(set(digitos)) == 1:
        return True
    if tamanho_esperado is not None and len(digitos) != tamanho_esperado:
        return True
    return False


def cns_valido_nao_mascarado(cns: str | None) -> str:
    """Retorna os 15 dígitos do CNS se for válido e não mascarado; senão ''."""
    if eh_mascarado_ou_vazio(cns, 15):
        return ""
    digitos = so_digitos(cns)
    ok, _ = valida_cns(digitos)
    return digitos if ok else ""


def cpf_valido_nao_mascarado(cpf: str | None) -> str:
    """Retorna os 11 dígitos do CPF se for válido e não mascarado; senão ''."""
    if eh_mascarado_ou_vazio(cpf, 11):
        return ""
    digitos = so_digitos(cpf)
    if digitos == "00000000000":
        return ""
    ok, _ = valida_cpf(digitos)
    return digitos if ok else ""


def normalizar_chave_conselho(
    conselho_tipo: str | None,
    conselho_uf: str | None,
    crm: str | None,
) -> tuple[str, str, str]:
    """Extrai e normaliza a chave do conselho profissional ``(tipo, uf, numero)``."""
    crm_txt = (crm or "").strip().upper()
    tipo = re.sub(r"[^A-Z]", "", (conselho_tipo or "").strip().upper())[:20]
    uf = re.sub(r"[^A-Z]", "", (conselho_uf or "").strip().upper())
    if uf not in UFS:
        uf = ""

    if crm_txt:
        tokens_alpha = re.findall(r"[A-Z]{2,10}", crm_txt)
        for tok in tokens_alpha:
            if tok in UFS:
                if not uf:
                    uf = tok
            elif not tipo:
                tipo = tok[:20]

    if not tipo:
        tipo = "CRM"

    numero = so_digitos(crm_txt)
    if numero and int(numero) == 0:
        numero = ""

    return (tipo, uf, numero)


# ---------------------------------------------------------------------------
# Helpers internos de saneamento e comparação
# ---------------------------------------------------------------------------


def _texto_limpo(valor: Any, max_len: int | None = None) -> str:
    """Converte valor em string aparada, ignorando valores mascarados com '*'/'XXX'."""
    if valor is None:
        return ""
    txt = " ".join(str(valor).split()).strip()
    if not txt:
        return ""
    upper = txt.upper()
    if "*" in upper or re.search(r"(?:^|[\s.\-/])X{2,}(?:$|[\s.\-/])", upper):
        return ""
    if max_len is not None:
        return txt[:max_len]
    return txt


def _parse_unidades_ids(val: str | None) -> list[int]:
    if not val:
        return []
    out: list[int] = []
    seen: set[int] = set()
    for part in str(val).replace("[", "").replace("]", "").split(","):
        p = part.strip()
        if p.isdigit():
            uid = int(p)
            if uid > 0 and uid not in seen:
                seen.add(uid)
                out.append(uid)
    return out


def _mesclar_especialidades(atual: str | None, novas: list[str]) -> str:
    """Acrescenta novas especialidades ao CSV existente sem duplicar (case-insensitive)."""
    itens: list[str] = []
    vistos: set[str] = set()
    for parte in (atual or "").split(","):
        p = " ".join(parte.split()).strip()
        chave = normalizar_nome_cnes(p)
        if p and chave and chave not in vistos:
            vistos.add(chave)
            itens.append(p)
    for nova in novas:
        p = " ".join((nova or "").split()).strip()
        chave = normalizar_nome_cnes(p)
        if p and chave and chave not in vistos:
            vistos.add(chave)
            itens.append(p)

    resultado = ""
    for item in itens:
        candidato = f"{resultado}, {item}" if resultado else item
        if len(candidato) > 500:
            break
        resultado = candidato
    return resultado


def _to_int_nonneg(valor: Any) -> int | None:
    if valor is None or valor == "":
        return None
    try:
        num = int(float(str(valor).strip()))
        return num if num >= 0 else None
    except (ValueError, TypeError):
        return None


def _resolver_ibge_padrao(db: Session, codigo_ibge: str) -> str:
    limpo = so_digitos(codigo_ibge)[:10]
    if limpo:
        return limpo
    sys_cfg = db.exec(select(SystemSettings).where(SystemSettings.id == 1)).first()
    if sys_cfg and sys_cfg.codigo_ibge:
        return so_digitos(sys_cfg.codigo_ibge)[:10]
    return "312810"


def _normalizar_ine(ine: Any) -> str:
    d = so_digitos(str(ine) if ine is not None else "")
    if 1 <= len(d) <= 10 and int(d) > 0:
        return d.zfill(10)
    return ""


# ---------------------------------------------------------------------------
# Deduplicação intra-payload
# ---------------------------------------------------------------------------


def _consolidar_unidades_payload(
    unidades_raw: list[dict[str, Any]],
    avisos: list[str],
) -> list[dict[str, Any]]:
    consolidados: list[dict[str, Any]] = []
    por_cnes: dict[str, dict[str, Any]] = {}
    por_nome: dict[str, dict[str, Any]] = {}

    for item in unidades_raw:
        if not isinstance(item, dict):
            continue
        cnes_norm = normalizar_cnes(item.get("cnes"))
        nome_norm = normalizar_nome_cnes(item.get("nome"))
        if not cnes_norm and not nome_norm:
            avisos.append("Unidade ignorada por não possuir CNES válido nem nome.")
            continue

        alvo: dict[str, Any] | None = None
        if cnes_norm:
            alvo = por_cnes.get(cnes_norm)
            if alvo is None and nome_norm:
                cand = por_nome.get(nome_norm)
                if cand is not None and not normalizar_cnes(cand.get("cnes")):
                    alvo = cand
        elif nome_norm:
            alvo = por_nome.get(nome_norm)

        if alvo is None:
            registro = dict(item)
            if cnes_norm:
                registro["cnes"] = cnes_norm
            consolidados.append(registro)
            if cnes_norm:
                por_cnes[cnes_norm] = registro
            if nome_norm:
                por_nome.setdefault(nome_norm, registro)
        else:
            if cnes_norm and not normalizar_cnes(alvo.get("cnes")):
                alvo["cnes"] = cnes_norm
                por_cnes[cnes_norm] = alvo
            for k, v in item.items():
                if k == "cnes":
                    continue
                if k == "responsavel_tecnico_cns":
                    if cns_valido_nao_mascarado(v) and not cns_valido_nao_mascarado(alvo.get(k)):
                        alvo[k] = v
                elif k == "ativo":
                    if v is not None and alvo.get("ativo") is None:
                        alvo["ativo"] = v
                elif _texto_limpo(v) and not _texto_limpo(alvo.get(k)):
                    alvo[k] = v

    return consolidados


def _consolidar_profissionais_payload(
    profs_raw: list[dict[str, Any]],
    avisos: list[str],
) -> list[dict[str, Any]]:
    consolidados: list[dict[str, Any]] = []
    por_cns: dict[str, dict[str, Any]] = {}
    por_cpf: dict[str, dict[str, Any]] = {}
    por_conselho: dict[tuple[str, str, str], dict[str, Any]] = {}
    por_nome: dict[str, list[dict[str, Any]]] = {}

    def _tem_conflito(alvo: dict[str, Any], cns_in: str, cpf_in: str) -> bool:
        cns_alvo = cns_valido_nao_mascarado(alvo.get("cns"))
        cpf_alvo = cpf_valido_nao_mascarado(alvo.get("cpf"))
        if cns_in and cns_alvo and cns_in != cns_alvo:
            return True
        if cpf_in and cpf_alvo and cpf_in != cpf_alvo:
            return True
        return False

    for item in profs_raw:
        if not isinstance(item, dict):
            continue
        cns_in = cns_valido_nao_mascarado(item.get("cns"))
        cpf_in = cpf_valido_nao_mascarado(item.get("cpf"))
        c_tipo, c_uf, c_num = normalizar_chave_conselho(
            item.get("conselho_tipo"),
            item.get("conselho_uf"),
            item.get("crm"),
        )
        nome_norm = normalizar_nome_cnes(item.get("nome"))

        if not (cns_in or cpf_in or (c_num and c_uf) or nome_norm):
            avisos.append("Profissional ignorado por não possuir identificador nem nome.")
            continue

        alvo: dict[str, Any] | None = None
        if cns_in:
            alvo = por_cns.get(cns_in)
        if alvo is None and cpf_in:
            alvo = por_cpf.get(cpf_in)
        if alvo is None and c_num and c_uf:
            cand = por_conselho.get((c_tipo, c_uf, c_num))
            if cand is not None and not _tem_conflito(cand, cns_in, cpf_in):
                alvo = cand
        if alvo is None and nome_norm:
            for cand in por_nome.get(nome_norm, []):
                if not _tem_conflito(cand, cns_in, cpf_in):
                    alvo = cand
                    break

        cnes_u = normalizar_cnes(item.get("cnes_unidade"))
        esp_item = _texto_limpo(item.get("especialidade"), 120)
        cbo_desc_item = _texto_limpo(item.get("cbo_descricao"), 120)
        cbo_cod_item = _texto_limpo(item.get("cbo_codigo"), 10)

        if alvo is None:
            reg = dict(item)
            reg["_cnes_unidades"] = [cnes_u] if cnes_u else []
            reg["_especialidades"] = [x for x in (esp_item, cbo_desc_item) if x]
            consolidados.append(reg)
            if cns_in:
                por_cns[cns_in] = reg
            if cpf_in:
                por_cpf[cpf_in] = reg
            if c_num and c_uf:
                por_conselho[(c_tipo, c_uf, c_num)] = reg
            if nome_norm:
                por_nome.setdefault(nome_norm, []).append(reg)
        else:
            if cnes_u and cnes_u not in alvo["_cnes_unidades"]:
                alvo["_cnes_unidades"].append(cnes_u)
            for txt in (esp_item, cbo_desc_item):
                if txt and txt not in alvo["_especialidades"]:
                    alvo["_especialidades"].append(txt)

            if cns_in and not cns_valido_nao_mascarado(alvo.get("cns")):
                alvo["cns"] = cns_in
                por_cns[cns_in] = alvo
            if cpf_in and not cpf_valido_nao_mascarado(alvo.get("cpf")):
                alvo["cpf"] = cpf_in
                por_cpf[cpf_in] = alvo
            if c_num and c_uf and not normalizar_chave_conselho(
                alvo.get("conselho_tipo"), alvo.get("conselho_uf"), alvo.get("crm")
            )[2]:
                alvo["conselho_tipo"] = c_tipo
                alvo["conselho_uf"] = c_uf
                alvo["crm"] = _texto_limpo(item.get("crm"), 40) or c_num
                por_conselho[(c_tipo, c_uf, c_num)] = alvo

            # Se o primeiro registro tinha CBO 7823 e o novo traz CBO assistencial, prioriza o assistencial
            cbo_atual = _texto_limpo(alvo.get("cbo_codigo"), 10)
            if cbo_atual.startswith("7823") and cbo_cod_item and not cbo_cod_item.startswith("7823"):
                alvo["cbo_codigo"] = cbo_cod_item
                if cbo_desc_item:
                    alvo["cbo_descricao"] = cbo_desc_item

            for campo in (
                "nome",
                "cbo_codigo",
                "cbo_descricao",
                "especialidade",
                "vinculo",
                "telefone",
                "email",
            ):
                if _texto_limpo(item.get(campo)) and not _texto_limpo(alvo.get(campo)):
                    alvo[campo] = item.get(campo)

            for chs_campo in ("chs_total", "chs_ambulatorial", "chs_hospitalar", "chs_outros"):
                v_new = _to_int_nonneg(item.get(chs_campo))
                v_cur = _to_int_nonneg(alvo.get(chs_campo))
                if v_new is not None and (v_cur is None or v_new > v_cur):
                    alvo[chs_campo] = v_new

            if item.get("ativo") is not None and alvo.get("ativo") is None:
                alvo["ativo"] = item.get("ativo")

    return consolidados


# ---------------------------------------------------------------------------
# Upsert de Unidades, Profissionais, Serviços e Equipes
# ---------------------------------------------------------------------------


def _upsert_unidades(
    db: Session,
    unidades_payload: list[dict[str, Any]],
    codigo_ibge_padrao: str,
    avisos: list[str],
) -> tuple[dict[str, UnidadeSaude], dict[int, UnidadeSaude], dict[str, int]]:
    todas = list(db.exec(select(UnidadeSaude)).all())
    por_cnes: dict[str, UnidadeSaude] = {}
    por_nome_sem_cnes: dict[str, UnidadeSaude] = {}
    por_nome_all: dict[str, UnidadeSaude] = {}
    por_id: dict[int, UnidadeSaude] = {}

    for u in todas:
        if u.id is not None:
            por_id[int(u.id)] = u
        cnes_u = normalizar_cnes(u.cnes)
        nome_u = normalizar_nome_cnes(u.nome)
        if cnes_u:
            por_cnes.setdefault(cnes_u, u)
        elif nome_u:
            por_nome_sem_cnes.setdefault(nome_u, u)
        if nome_u:
            por_nome_all.setdefault(nome_u, u)

    criadas = 0
    atualizadas = 0
    inalteradas = 0

    for item in _consolidar_unidades_payload(unidades_payload, avisos):
        cnes_in = normalizar_cnes(item.get("cnes"))
        nome_in = _texto_limpo(item.get("nome"), 150)
        nome_norm = normalizar_nome_cnes(nome_in)

        u_match: UnidadeSaude | None = None
        if cnes_in:
            u_match = por_cnes.get(cnes_in)
            if u_match is None and nome_norm:
                u_match = por_nome_sem_cnes.get(nome_norm)
        elif nome_norm:
            u_match = por_nome_all.get(nome_norm)

        tipo_est = _texto_limpo(item.get("tipo_estabelecimento"), 50)
        ibge_raw = so_digitos(str(item.get("codigo_ibge") or ""))
        ibge_in = ibge_raw[:10] if len(ibge_raw) in (6, 7) else ""
        cnpj_raw = str(item.get("cnpj") or "")
        cnpj_d = so_digitos(cnpj_raw)
        cnpj_in = cnpj_d if (not eh_mascarado_ou_vazio(cnpj_raw, 14) and len(cnpj_d) == 14) else ""
        rt_nome = _texto_limpo(item.get("responsavel_tecnico_nome"), 150)
        rt_cns = cns_valido_nao_mascarado(item.get("responsavel_tecnico_cns"))
        rt_cons = _texto_limpo(item.get("responsavel_tecnico_conselho"), 50)
        endereco = _texto_limpo(item.get("endereco"), 200)
        numero = _texto_limpo(item.get("numero"), 20)
        bairro = _texto_limpo(item.get("bairro"), 100)
        municipio = _texto_limpo(item.get("municipio"), 100)
        cep_raw = str(item.get("cep") or "")
        cep_d = so_digitos(cep_raw)
        cep_in = cep_d[:10] if (not eh_mascarado_ou_vazio(cep_raw, 8) and len(cep_d) == 8) else ""
        tel_raw = _texto_limpo(item.get("telefone"), 30)
        tel_in = tel_raw if (tel_raw and not eh_mascarado_ou_vazio(tel_raw)) else ""

        if u_match is not None:
            alterado = False
            if cnes_in and normalizar_cnes(u_match.cnes) != cnes_in and not normalizar_cnes(u_match.cnes):
                u_match.cnes = cnes_in
                alterado = True
                por_cnes[cnes_in] = u_match
                if nome_norm and por_nome_sem_cnes.get(nome_norm) is u_match:
                    por_nome_sem_cnes.pop(nome_norm, None)
            elif cnes_in and u_match.cnes != cnes_in and normalizar_cnes(u_match.cnes) == cnes_in:
                u_match.cnes = cnes_in
                alterado = True

            if nome_in and not _texto_limpo(u_match.nome):
                u_match.nome = nome_in
                alterado = True

            atualizacoes_simples = (
                ("tipo_estabelecimento", tipo_est),
                ("codigo_ibge", ibge_in),
                ("cnpj", cnpj_in),
                ("responsavel_tecnico_nome", rt_nome),
                ("responsavel_tecnico_cns", rt_cns),
                ("responsavel_tecnico_conselho", rt_cons),
                ("endereco", endereco),
                ("numero", numero),
                ("bairro", bairro),
                ("municipio", municipio),
                ("cep", cep_in),
                ("telefone", tel_in),
            )
            for campo, novo_val in atualizacoes_simples:
                if novo_val and getattr(u_match, campo) != novo_val:
                    setattr(u_match, campo, novo_val)
                    alterado = True

            if "ativo" in item and item["ativo"] is not None:
                ativo_in = bool(item["ativo"])
                if bool(u_match.ativo) != ativo_in:
                    u_match.ativo = ativo_in
                    alterado = True

            if alterado:
                db.add(u_match)
                atualizadas += 1
            else:
                inalteradas += 1
        else:
            nova = UnidadeSaude(
                nome=nome_in or f"Unidade {cnes_in}",
                cnes=cnes_in,
                tipo_estabelecimento=tipo_est or "02",
                codigo_ibge=ibge_in or codigo_ibge_padrao,
                cnpj=cnpj_in,
                responsavel_tecnico_nome=rt_nome,
                responsavel_tecnico_cns=rt_cns,
                responsavel_tecnico_conselho=rt_cons,
                endereco=endereco,
                numero=numero,
                bairro=bairro,
                municipio=municipio,
                cep=cep_in,
                telefone=tel_in,
                ativo=bool(item["ativo"]) if ("ativo" in item and item["ativo"] is not None) else True,
            )
            db.add(nova)
            db.flush()
            if nova.id is not None:
                por_id[int(nova.id)] = nova
            if cnes_in:
                por_cnes[cnes_in] = nova
            elif nome_norm:
                por_nome_sem_cnes[nome_norm] = nova
            if nome_norm:
                por_nome_all.setdefault(nome_norm, nova)
            criadas += 1

    contadores = {
        "unidades_criadas": criadas,
        "unidades_atualizadas": atualizadas,
        "unidades_inalteradas": inalteradas,
    }
    return por_cnes, por_id, contadores


class _IndiceProfissionais:
    """Índice em memória para match seguro e deduplicação de `Medico`."""

    def __init__(self, medicos: list[Medico]) -> None:
        self.por_cns: dict[str, Medico] = {}
        self.por_cpf: dict[str, Medico] = {}
        self.por_conselho: dict[tuple[str, str, str], Medico] = {}
        self.por_nome: dict[str, list[Medico]] = {}
        for m in medicos:
            self.indexar(m)

    def indexar(self, m: Medico) -> None:
        cns_m = cns_valido_nao_mascarado(m.cns)
        if cns_m:
            self.por_cns.setdefault(cns_m, m)
        cpf_m = cpf_valido_nao_mascarado(m.cpf)
        if cpf_m:
            self.por_cpf.setdefault(cpf_m, m)
        c_tipo, c_uf, c_num = normalizar_chave_conselho(m.conselho_tipo, m.conselho_uf, m.crm)
        if c_num and c_uf:
            self.por_conselho.setdefault((c_tipo, c_uf, c_num), m)
        nome_m = normalizar_nome_cnes(m.nome)
        if nome_m:
            lista = self.por_nome.setdefault(nome_m, [])
            if m not in lista:
                lista.append(m)

    @staticmethod
    def tem_conflito_identificador(m: Medico, cns_in: str, cpf_in: str) -> bool:
        cns_m = cns_valido_nao_mascarado(m.cns)
        cpf_m = cpf_valido_nao_mascarado(m.cpf)
        if cns_in and cns_m and cns_in != cns_m:
            return True
        if cpf_in and cpf_m and cpf_in != cpf_m:
            return True
        return False

    def buscar(
        self,
        *,
        cns_in: str = "",
        cpf_in: str = "",
        conselho_chave: tuple[str, str, str] = ("CRM", "", ""),
        nome_norm: str = "",
    ) -> Medico | None:
        if cns_in and cns_in in self.por_cns:
            return self.por_cns[cns_in]
        if cpf_in and cpf_in in self.por_cpf:
            return self.por_cpf[cpf_in]
        c_tipo, c_uf, c_num = conselho_chave
        if c_num and c_uf:
            cand = self.por_conselho.get((c_tipo, c_uf, c_num))
            if cand is not None and not self.tem_conflito_identificador(cand, cns_in, cpf_in):
                return cand
        if nome_norm:
            for cand in self.por_nome.get(nome_norm, []):
                if not self.tem_conflito_identificador(cand, cns_in, cpf_in):
                    return cand
        return None


def _formatar_crm(c_tipo: str, c_uf: str, c_num: str, crm_bruto: str) -> str:
    if c_uf and c_num:
        return f"{c_tipo}/{c_uf} {c_num}"[:40]
    if crm_bruto:
        return crm_bruto[:40]
    return c_num[:40]


def _upsert_profissionais(
    db: Session,
    profs_payload: list[dict[str, Any]],
    unidades_por_cnes: dict[str, UnidadeSaude],
    avisos: list[str],
) -> tuple[_IndiceProfissionais, dict[str, int]]:
    medicos_existentes = list(db.exec(select(Medico)).all())
    indice = _IndiceProfissionais(medicos_existentes)

    vinculos_map: dict[tuple[int, int], UnidadeMedico] = {
        (int(v.unidade_saude_id), int(v.medico_id)): v
        for v in db.exec(select(UnidadeMedico)).all()
    }

    criados = 0
    atualizados = 0
    inalterados = 0

    for item in _consolidar_profissionais_payload(profs_payload, avisos):
        cns_in = cns_valido_nao_mascarado(item.get("cns"))
        cpf_in = cpf_valido_nao_mascarado(item.get("cpf"))
        cons_chave = normalizar_chave_conselho(
            item.get("conselho_tipo"),
            item.get("conselho_uf"),
            item.get("crm"),
        )
        c_tipo, c_uf, c_num = cons_chave
        nome_in = _texto_limpo(item.get("nome"), 150)
        nome_norm = normalizar_nome_cnes(nome_in)
        cbo_codigo = _texto_limpo(item.get("cbo_codigo"), 10)

        m_match = indice.buscar(
            cns_in=cns_in,
            cpf_in=cpf_in,
            conselho_chave=cons_chave,
            nome_norm=nome_norm,
        )

        if m_match is None and cbo_codigo.startswith("7823"):
            avisos.append(
                f"Profissional '{nome_in or cns_in or cpf_in}' (CBO {cbo_codigo}) "
                "ignorado por referir-se a motorista (CBO 7823)."
            )
            continue

        cbo_desc = _texto_limpo(item.get("cbo_descricao"), 120)
        especialidade = _texto_limpo(item.get("especialidade"), 120)
        vinculo = _texto_limpo(item.get("vinculo"), 50)
        tel_raw = _texto_limpo(item.get("telefone"), 30)
        tel_in = tel_raw if (tel_raw and not eh_mascarado_ou_vazio(tel_raw)) else ""
        email_raw = _texto_limpo(item.get("email"), 120)
        email_in = email_raw.lower() if (email_raw and "@" in email_raw) else ""
        crm_bruto = _texto_limpo(item.get("crm"), 40)

        chs_amb = _to_int_nonneg(item.get("chs_ambulatorial"))
        chs_hosp = _to_int_nonneg(item.get("chs_hospitalar"))
        chs_outros = _to_int_nonneg(item.get("chs_outros"))
        chs_total = _to_int_nonneg(item.get("chs_total"))
        if (chs_total is None or chs_total == 0) and any(
            x and x > 0 for x in (chs_amb, chs_hosp, chs_outros)
        ):
            chs_total = (chs_amb or 0) + (chs_hosp or 0) + (chs_outros or 0)

        uids_resolver: list[int] = []
        for cnes_u in item.get("_cnes_unidades", []):
            u = unidades_por_cnes.get(cnes_u)
            if u is not None and u.id is not None:
                uid = int(u.id)
                if uid not in uids_resolver:
                    uids_resolver.append(uid)
            else:
                avisos.append(
                    f"CNES '{cnes_u}' não encontrado para vincular o profissional "
                    f"'{nome_in or cns_in or cpf_in}'."
                )

        extras_esp = list(item.get("_especialidades") or [])
        if especialidade and especialidade not in extras_esp:
            extras_esp.insert(0, especialidade)
        if cbo_desc and cbo_desc not in extras_esp:
            extras_esp.append(cbo_desc)

        if m_match is not None:
            alterado = False
            if cns_in and not cns_valido_nao_mascarado(m_match.cns):
                m_match.cns = cns_in
                alterado = True
            if cpf_in and not cpf_valido_nao_mascarado(m_match.cpf):
                m_match.cpf = cpf_in
                alterado = True

            if nome_in and not _texto_limpo(m_match.nome):
                m_match.nome = nome_in
                alterado = True

            if cbo_codigo and not cbo_codigo.startswith("7823") and m_match.cbo_codigo != cbo_codigo:
                m_match.cbo_codigo = cbo_codigo
                alterado = True
            if cbo_desc and m_match.cbo_descricao != cbo_desc:
                m_match.cbo_descricao = cbo_desc
                alterado = True
            if especialidade and m_match.especialidade != especialidade:
                m_match.especialidade = especialidade
                alterado = True

            esps_novas = _mesclar_especialidades(
                m_match.especialidades,
                [x for x in ([m_match.especialidade] + extras_esp) if x],
            )
            if esps_novas and esps_novas != (m_match.especialidades or ""):
                m_match.especialidades = esps_novas
                alterado = True

            if vinculo and m_match.vinculo != vinculo:
                m_match.vinculo = vinculo
                alterado = True

            for campo_chs, val_chs in (
                ("chs_total", chs_total),
                ("chs_ambulatorial", chs_amb),
                ("chs_hospitalar", chs_hosp),
                ("chs_outros", chs_outros),
            ):
                if val_chs is not None and (val_chs > 0 or getattr(m_match, campo_chs, 0) == 0):
                    if getattr(m_match, campo_chs) != val_chs:
                        setattr(m_match, campo_chs, val_chs)
                        alterado = True

            if c_num:
                cons_atual = normalizar_chave_conselho(
                    m_match.conselho_tipo, m_match.conselho_uf, m_match.crm
                )
                if not cons_atual[2] or cons_atual[2] != c_num or not _texto_limpo(m_match.crm):
                    m_match.conselho_tipo = c_tipo
                    if c_uf:
                        m_match.conselho_uf = c_uf
                    m_match.crm = _formatar_crm(
                        c_tipo, c_uf or m_match.conselho_uf, c_num, crm_bruto
                    )
                    alterado = True
                else:
                    if not m_match.conselho_tipo and c_tipo:
                        m_match.conselho_tipo = c_tipo
                        alterado = True
                    if not m_match.conselho_uf and c_uf:
                        m_match.conselho_uf = c_uf
                        alterado = True

            if tel_in and m_match.telefone != tel_in:
                m_match.telefone = tel_in
                alterado = True
            if email_in and m_match.email != email_in:
                m_match.email = email_in
                alterado = True
            if "ativo" in item and item["ativo"] is not None:
                ativo_in = bool(item["ativo"])
                if bool(m_match.ativo) != ativo_in:
                    m_match.ativo = ativo_in
                    alterado = True

            if m_match.id is not None and uids_resolver:
                ids_atuais = _parse_unidades_ids(m_match.unidades_ids)
                ids_set = set(ids_atuais)
                mudou_csv = False
                for uid in uids_resolver:
                    chave_v = (uid, int(m_match.id))
                    vinc = vinculos_map.get(chave_v)
                    if vinc is None:
                        vinc = UnidadeMedico(
                            unidade_saude_id=uid,
                            medico_id=int(m_match.id),
                            ativo=True,
                        )
                        db.add(vinc)
                        vinculos_map[chave_v] = vinc
                        alterado = True
                    elif not vinc.ativo:
                        vinc.ativo = True
                        db.add(vinc)
                        alterado = True
                    if uid not in ids_set:
                        ids_atuais.append(uid)
                        ids_set.add(uid)
                        mudou_csv = True
                if mudou_csv:
                    novo_csv = ",".join(map(str, ids_atuais))[:500]
                    if m_match.unidades_ids != novo_csv:
                        m_match.unidades_ids = novo_csv
                        alterado = True

            indice.indexar(m_match)
            if alterado:
                db.add(m_match)
                atualizados += 1
            else:
                inalterados += 1
        else:
            uf_final = c_uf or "MG"
            crm_final = _formatar_crm(c_tipo, uf_final, c_num, crm_bruto) if (c_num or crm_bruto) else ""
            esps_csv = _mesclar_especialidades("", extras_esp)
            novo_m = Medico(
                nome=nome_in or f"Profissional {cns_in or cpf_in or c_num}",
                cpf=cpf_in,
                cns=cns_in,
                crm=crm_final,
                conselho_tipo=c_tipo or "CRM",
                conselho_uf=uf_final,
                cbo_codigo=cbo_codigo,
                cbo_descricao=cbo_desc,
                especialidade=especialidade or cbo_desc,
                especialidades=esps_csv,
                vinculo=vinculo or "ESTATUTARIO",
                chs_total=chs_total if chs_total is not None else 40,
                chs_ambulatorial=chs_amb if chs_amb is not None else (chs_total if chs_total is not None else 40),
                chs_hospitalar=chs_hosp if chs_hosp is not None else 0,
                chs_outros=chs_outros if chs_outros is not None else 0,
                telefone=tel_in,
                email=email_in,
                unidades_ids=",".join(map(str, uids_resolver))[:500],
                ativo=bool(item["ativo"]) if ("ativo" in item and item["ativo"] is not None) else True,
            )
            db.add(novo_m)
            db.flush()
            if novo_m.id is not None:
                for uid in uids_resolver:
                    chave_v = (uid, int(novo_m.id))
                    if chave_v not in vinculos_map:
                        vinc = UnidadeMedico(
                            unidade_saude_id=uid,
                            medico_id=int(novo_m.id),
                            ativo=True,
                        )
                        db.add(vinc)
                        vinculos_map[chave_v] = vinc
            indice.indexar(novo_m)
            criados += 1

    contadores = {
        "profissionais_criados": criados,
        "profissionais_atualizados": atualizados,
        "profissionais_inalterados": inalterados,
    }
    return indice, contadores


def _resolver_unidade_id(
    item: dict[str, Any],
    unidades_por_cnes: dict[str, UnidadeSaude],
    unidades_por_id: dict[int, UnidadeSaude],
) -> int | None:
    uid_raw = item.get("unidade_saude_id")
    if isinstance(uid_raw, int) and uid_raw in unidades_por_id:
        return uid_raw
    cnes_u = normalizar_cnes(item.get("cnes_unidade"))
    if cnes_u and cnes_u in unidades_por_cnes:
        u = unidades_por_cnes[cnes_u]
        if u.id is not None:
            return int(u.id)
    return None


def _upsert_servicos(
    db: Session,
    servicos_payload: list[dict[str, Any]],
    unidades_por_cnes: dict[str, UnidadeSaude],
    unidades_por_id: dict[int, UnidadeSaude],
    avisos: list[str],
) -> int:
    existentes: dict[tuple[int, str, str], UnidadeServicoEspecializado] = {}
    for s in db.exec(select(UnidadeServicoEspecializado)).all():
        chave = (
            int(s.unidade_saude_id),
            (s.servico_codigo or "").strip()[:10],
            (s.classificacao_codigo or "").strip()[:10],
        )
        existentes.setdefault(chave, s)

    sincronizados = 0
    chaves_processadas: set[tuple[int, str, str]] = set()

    for item in servicos_payload:
        if not isinstance(item, dict):
            continue
        uid = _resolver_unidade_id(item, unidades_por_cnes, unidades_por_id)
        if uid is None:
            avisos.append(
                f"Serviço '{item.get('servico_codigo', '')}' ignorado: unidade "
                f"(CNES '{item.get('cnes_unidade', '')}') não encontrada."
            )
            continue

        srv_cod = str(item.get("servico_codigo") or "").strip()[:10]
        cls_cod = str(item.get("classificacao_codigo") or "").strip()[:10]
        if not srv_cod:
            avisos.append("Serviço especializado ignorado por estar sem código de serviço.")
            continue

        chave = (uid, srv_cod, cls_cod)
        srv_desc = _texto_limpo(item.get("servico_descricao"), 150)
        cls_desc = _texto_limpo(item.get("classificacao_descricao"), 150)
        carac = _texto_limpo(item.get("caracteristica"), 20).upper()
        cnes_terc = normalizar_cnes(item.get("cnes_terceiro"))

        obj = existentes.get(chave)
        if obj is not None:
            alterado = False
            if srv_desc and obj.servico_descricao != srv_desc:
                obj.servico_descricao = srv_desc
                alterado = True
            if cls_desc and obj.classificacao_descricao != cls_desc:
                obj.classificacao_descricao = cls_desc
                alterado = True
            if carac and obj.caracteristica != carac:
                obj.caracteristica = carac
                alterado = True
            if cnes_terc and obj.cnes_terceiro != cnes_terc:
                obj.cnes_terceiro = cnes_terc
                alterado = True
            if "ativo" in item and item["ativo"] is not None:
                ativo_in = bool(item["ativo"])
                if bool(obj.ativo) != ativo_in:
                    obj.ativo = ativo_in
                    alterado = True
            if alterado:
                db.add(obj)
        else:
            obj = UnidadeServicoEspecializado(
                unidade_saude_id=uid,
                servico_codigo=srv_cod,
                servico_descricao=srv_desc,
                classificacao_codigo=cls_cod,
                classificacao_descricao=cls_desc,
                caracteristica=carac or "PROPRIO",
                cnes_terceiro=cnes_terc,
                ativo=bool(item["ativo"]) if ("ativo" in item and item["ativo"] is not None) else True,
            )
            db.add(obj)
            existentes[chave] = obj

        if chave not in chaves_processadas:
            chaves_processadas.add(chave)
            sincronizados += 1

    return sincronizados


def _upsert_equipes(
    db: Session,
    equipes_payload: list[dict[str, Any]],
    unidades_por_cnes: dict[str, UnidadeSaude],
    unidades_por_id: dict[int, UnidadeSaude],
    indice_profs: _IndiceProfissionais,
    avisos: list[str],
) -> int:
    equipes_por_ine: dict[str, EquipeSaude] = {}
    for eq in db.exec(select(EquipeSaude)).all():
        ine_k = _normalizar_ine(eq.ine) or (eq.ine or "").strip()
        if ine_k:
            equipes_por_ine.setdefault(ine_k, eq)

    eq_profs_map: dict[tuple[int, int], EquipeProfissional] = {
        (int(ep.equipe_id), int(ep.medico_id)): ep
        for ep in db.exec(select(EquipeProfissional)).all()
    }

    ines_sincronizados: set[str] = set()

    for item in equipes_payload:
        if not isinstance(item, dict):
            continue
        ine_norm = _normalizar_ine(item.get("ine"))
        if not ine_norm:
            avisos.append(
                f"Equipe '{item.get('nome_equipe', '')}' ignorada por INE inválido ('{item.get('ine', '')}')."
            )
            continue

        uid = _resolver_unidade_id(item, unidades_por_cnes, unidades_por_id)
        nome_eq = _texto_limpo(item.get("nome_equipe"), 150)
        tipo_eq = _texto_limpo(item.get("tipo_equipe"), 100)
        area_eq = _texto_limpo(item.get("area"), 50)

        eq = equipes_por_ine.get(ine_norm)
        if eq is not None:
            alterado = False
            if uid is not None and eq.unidade_saude_id != uid:
                eq.unidade_saude_id = uid
                alterado = True
            if nome_eq and eq.nome_equipe != nome_eq:
                eq.nome_equipe = nome_eq
                alterado = True
            if tipo_eq and eq.tipo_equipe != tipo_eq:
                eq.tipo_equipe = tipo_eq
                alterado = True
            if area_eq and eq.area != area_eq:
                eq.area = area_eq
                alterado = True
            if "ativo" in item and item["ativo"] is not None:
                ativo_in = bool(item["ativo"])
                if bool(eq.ativo) != ativo_in:
                    eq.ativo = ativo_in
                    alterado = True
            if alterado:
                db.add(eq)
                db.flush()
        else:
            if uid is None:
                avisos.append(
                    f"Equipe INE {ine_norm} ignorada: unidade "
                    f"(CNES '{item.get('cnes_unidade', '')}') não encontrada."
                )
                continue
            eq = EquipeSaude(
                unidade_saude_id=uid,
                ine=ine_norm,
                nome_equipe=nome_eq or f"Equipe {ine_norm}",
                tipo_equipe=tipo_eq or "70 - Equipe de Saúde da Família (eSF)",
                area=area_eq,
                ativo=bool(item["ativo"]) if ("ativo" in item and item["ativo"] is not None) else True,
            )
            db.add(eq)
            db.flush()
            equipes_por_ine[ine_norm] = eq

        ines_sincronizados.add(ine_norm)

        profs_eq = item.get("profissionais")
        if isinstance(profs_eq, list) and eq.id is not None:
            for ep_in in profs_eq:
                if not isinstance(ep_in, dict):
                    continue
                cns_ep = cns_valido_nao_mascarado(ep_in.get("cns"))
                cpf_ep = cpf_valido_nao_mascarado(ep_in.get("cpf"))
                nome_ep = normalizar_nome_cnes(ep_in.get("nome"))
                med = indice_profs.buscar(cns_in=cns_ep, cpf_in=cpf_ep, nome_norm=nome_ep)
                if med is None or med.id is None:
                    avisos.append(
                        f"Profissional '{ep_in.get('nome', cns_ep or cpf_ep)}' não localizado "
                        f"para vincular à equipe INE {ine_norm}."
                    )
                    continue
                funcao_ep = _texto_limpo(ep_in.get("funcao"), 100)
                chs_ep = _to_int_nonneg(ep_in.get("chs"))
                chave_ep = (int(eq.id), int(med.id))
                ep_obj = eq_profs_map.get(chave_ep)
                if ep_obj is not None:
                    alt_ep = False
                    if funcao_ep and ep_obj.funcao != funcao_ep:
                        ep_obj.funcao = funcao_ep
                        alt_ep = True
                    if chs_ep is not None and chs_ep > 0 and ep_obj.chs != chs_ep:
                        ep_obj.chs = chs_ep
                        alt_ep = True
                    if alt_ep:
                        db.add(ep_obj)
                else:
                    ep_obj = EquipeProfissional(
                        equipe_id=int(eq.id),
                        medico_id=int(med.id),
                        funcao=funcao_ep or "MÉDICO",
                        chs=chs_ep if (chs_ep is not None and chs_ep > 0) else 40,
                    )
                    db.add(ep_obj)
                    eq_profs_map[chave_ep] = ep_obj

    return len(ines_sincronizados)


# ---------------------------------------------------------------------------
# Interface pública principal e auditoria de status
# ---------------------------------------------------------------------------


def _obter_ou_criar_integration_settings(db: Session) -> IntegrationSettings:
    cfg = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
    if cfg is None:
        cfg = IntegrationSettings(id=1)
        db.add(cfg)
    return cfg


def executar_upsert_cnes(
    db: Session,
    payload: dict[str, Any],
    *,
    origem: str = "manual",
    codigo_ibge: str = "",
    dry_run: bool = False,
    commit: bool = True,
) -> dict[str, Any]:
    """Executa o upsert seguro e idempotente de dados do CNES sob advisory lock."""
    bind = db.get_bind()
    target_engine = getattr(bind, "engine", bind)

    with advisory_lock(target_engine, LOCK_CNES_SYNC) as adquirido:
        if not adquirido:
            raise CnesSyncEmAndamentoError()

        try:
            avisos_raw = payload.get("avisos") if isinstance(payload, dict) else None
            avisos: list[str] = [str(a) for a in (avisos_raw or []) if str(a).strip()]
            ibge_efetivo = _resolver_ibge_padrao(db, codigo_ibge)

            unidades_raw = list((payload or {}).get("unidades") or [])
            profs_raw = list((payload or {}).get("profissionais") or [])
            servicos_raw = list((payload or {}).get("servicos") or [])
            equipes_raw = list((payload or {}).get("equipes") or [])

            unidades_por_cnes, unidades_por_id, cont_u = _upsert_unidades(
                db, unidades_raw, ibge_efetivo, avisos
            )
            indice_profs, cont_p = _upsert_profissionais(
                db, profs_raw, unidades_por_cnes, avisos
            )
            servicos_sinc = _upsert_servicos(
                db, servicos_raw, unidades_por_cnes, unidades_por_id, avisos
            )
            equipes_sinc = _upsert_equipes(
                db, equipes_raw, unidades_por_cnes, unidades_por_id, indice_profs, avisos
            )

            agora = datetime.utcnow()
            resumo: dict[str, Any] = {
                **cont_u,
                **cont_p,
                "servicos_sincronizados": servicos_sinc,
                "equipes_ine_sincronizadas": equipes_sinc,
                "avisos": avisos,
                "dry_run": bool(dry_run),
                "origem": (origem or "manual")[:30],
                "codigo_ibge": ibge_efetivo[:10],
                "executado_em": agora.isoformat(),
            }

            if dry_run:
                db.flush()
                db.rollback()
                return resumo

            # Usa o vínculo profissional x equipe/unidade recém-importado para
            # revalidar o ACS dos pacientes já cadastrados. Corrige nomes de ACS
            # de outra equipe sem afetar o restante do cadastro do paciente.
            acs_reconciliados = 0
            try:
                from app.services.acs_cnes_service import (
                    reconciliar_acs_pacientes_cnes,
                )

                acs_reconciliados = reconciliar_acs_pacientes_cnes(db)
            except Exception as exc_acs:
                avisos.append(f"Aviso ao reconciliar ACS pelo CNES: {exc_acs}")
            resumo["acs_reconciliados"] = acs_reconciliados

            cfg = _obter_ou_criar_integration_settings(db)
            cfg.cnes_sync_ultima_execucao = agora
            cfg.cnes_sync_origem = (origem or "manual")[:30]
            cfg.cnes_sync_ultimo_status = "SUCESSO"
            cfg.cnes_sync_codigo_ibge = ibge_efetivo[:10]
            cfg.cnes_sync_ultimo_erro = ""
            cfg.cnes_sync_ultimo_resumo_json = json.dumps(resumo, ensure_ascii=False)
            db.add(cfg)

            if commit:
                db.commit()
            else:
                db.flush()

            return resumo
        except Exception:
            db.rollback()
            raise


def obter_status_cnes(db: Session) -> dict[str, Any]:
    """Retorna o status e o último resumo persistido da sincronização do CNES."""
    cfg = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
    sys_cfg = db.exec(select(SystemSettings).where(SystemSettings.id == 1)).first()
    resumo: dict[str, Any] | None = None
    if cfg and cfg.cnes_sync_ultimo_resumo_json:
        try:
            parsed = json.loads(cfg.cnes_sync_ultimo_resumo_json)
            if isinstance(parsed, dict) and parsed:
                resumo = parsed
        except Exception:
            resumo = None

    codigo_ibge_sys = so_digitos(getattr(sys_cfg, "codigo_ibge", "") or "")[:10] if sys_cfg else ""
    codigo_ibge = codigo_ibge_sys or ((cfg.cnes_sync_codigo_ibge if cfg else "") or "") or "312810"

    return {
        "ultima_execucao": (
            cfg.cnes_sync_ultima_execucao.isoformat()
            if cfg and cfg.cnes_sync_ultima_execucao
            else None
        ),
        "origem": (cfg.cnes_sync_origem if cfg else "") or "",
        "ultimo_status": (cfg.cnes_sync_ultimo_status if cfg else "") or "",
        "codigo_ibge": codigo_ibge,
        "cidade": (getattr(sys_cfg, "cidade", "") or "") if sys_cfg else "",
        "uf": (getattr(sys_cfg, "uf", "") or "") if sys_cfg else "",
        "ultimo_resumo": resumo,
        "ultimo_erro": (cfg.cnes_sync_ultimo_erro if cfg else "") or "",
    }


def registrar_erro_cnes(
    db: Session,
    origem: str,
    codigo_ibge: str,
    erro: str,
) -> None:
    """Registra falha da sincronização do CNES em `IntegrationSettings`."""
    try:
        db.rollback()
    except Exception:
        pass
    cfg = _obter_ou_criar_integration_settings(db)
    cfg.cnes_sync_ultima_execucao = datetime.utcnow()
    cfg.cnes_sync_origem = (origem or "manual")[:30]
    cfg.cnes_sync_ultimo_status = "ERRO"
    cfg.cnes_sync_codigo_ibge = (codigo_ibge or "")[:10]
    cfg.cnes_sync_ultimo_erro = (erro or "")[:500]
    db.add(cfg)
    db.commit()
