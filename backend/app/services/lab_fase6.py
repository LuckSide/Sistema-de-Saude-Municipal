import json
import re
import urllib.parse
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import or_
from sqlmodel import Session, func, select

from app.core.datas import hoje_local
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    STATUS_AUDIT,
    FilaPsf,
    ItemSolic,
    Laboratorio,
    LabFeriadoBloqueio,
    LabLoteItem,
    LabPedidoAjuste,
    LabResultadoArquivo,
    LabTipoMarcacaoDireta,
    LabVagaFila,
    SolicitacaoMestre,
    VagaLab,
)
from app.models.tfd import Paciente
from app.services.geradores import gerar_prontuario_aleatorio, gerar_protocolo_lab_aleatorio
from app.services.lab_preparo import determinar_preparo, obter_preparo_exame
from app.services.lab_vagas_fila_service import (
    avaliar_dia,
    contar_agendados_fila,
    feriados_do_mes,
    obter_vaga_fila,
    ocupar_vaga_fila,
)

LABS_PADRAO = ["Municipal", "Santa Casa", "Terceirizado"]

# Limite físico da coluna lab_solic_mestre.observacao_laboratorio (VARCHAR(500)
# no Postgres). Anexar sem teto fazia o commit falhar com "value too long"
# (HTTP 500 genérico) em pedidos antigos com histórico extenso — ex.: #148749
# ao reconferir o laudo. O SQLite dos testes não impõe o limite, o Postgres impõe.
OBSERVACAO_LABORATORIO_LIMITE = 500


def anexar_observacao_laboratorio(mestre: SolicitacaoMestre, novo: str) -> None:
    """Anexa um registro ao histórico do pedido respeitando o limite da coluna.

    Ao exceder o limite, preserva o trecho mais recente (onde ficam os
    registros novos) em vez do início do histórico.
    """
    atual = getattr(mestre, "observacao_laboratorio", "") or ""
    combinado = f"{atual} | {novo}" if atual else novo
    if len(combinado) > OBSERVACAO_LABORATORIO_LIMITE:
        combinado = combinado[-OBSERVACAO_LABORATORIO_LIMITE:].lstrip(" |")
    mestre.observacao_laboratorio = combinado


_RE_CANCELADO_POR = re.compile(r"\[Cancelado por [^:\]]+:\s*([^\]]*)\]")


def limpar_observacoes_fila(obs: str | None) -> str:
    """Remove os segmentos técnicos gravados junto às observações da fila.

    A criação do pedido grava em ``observacoes`` o bloco estruturado
    ``Exames: <nomes> | SIGTAP_IDS:[...]`` (não é texto do usuário — os exames
    já são exibidos na lista própria do pedido). Exibir esse bloco cru em
    "Observações"/"Motivo do cancelamento" repetia a lista de exames e cortava
    a observação real. Aqui só se limpa a EXIBIÇÃO; o banco não é alterado
    (o bloco continua sendo a fonte dos nomes em registros legados).
    Segmentos ``[Cancelado por ...]`` também saem: eles são o motivo do
    cancelamento, exibido no campo próprio.
    """
    if not obs:
        return ""
    mantidos: list[str] = []
    for trecho in str(obs).split("|"):
        t = trecho.strip()
        if not t:
            continue
        low = t.lower()
        if low.startswith("exames:") or low.startswith("sigtap_ids:"):
            continue
        if low.startswith("[cancelado por"):
            continue
        mantidos.append(t)
    return " | ".join(mantidos)


def extrair_motivo_cancelamento(obs: str | None) -> str:
    """Motivo de cancelamento registrado dentro do texto de observações.

    Prefere o trecho ``[Cancelado por <nome>: <motivo>]``; sem ele, usa o
    texto já limpo dos segmentos técnicos (ex.: baixa de inelegíveis, que
    anexa o motivo ao fim das observações). Sem motivo registrado, "" —
    nenhum campo é exibido.
    """
    if not obs:
        return ""
    achado = _RE_CANCELADO_POR.search(str(obs))
    if achado and achado.group(1).strip():
        return achado.group(1).strip()
    return limpar_observacoes_fila(obs)


def seed_laboratorios(db: Session) -> int:
    total = db.exec(select(func.count(Laboratorio.id))).one() or 0
    if total:
        return 0
    for nome in LABS_PADRAO:
        db.add(Laboratorio(nome=nome, ativo=True))
    db.commit()
    return len(LABS_PADRAO)


def get_lab_or_404(db: Session, laboratorio_id: int) -> Laboratorio:
    lab = db.get(Laboratorio, laboratorio_id)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado")
    if not lab.ativo:
        raise HTTPException(400, "Laboratório inativo")
    return lab


def obter_feriado_bloqueante(
    db: Session, data_ref: date, laboratorio_id: int | None = None
) -> LabFeriadoBloqueio | None:
    """Retorna o feriado/bloqueio que impede agendamento na data/laboratório.

    Considera bloqueios globais e os específicos do laboratório informado.
    """
    condicoes = [
        LabFeriadoBloqueio.data == data_ref,
        LabFeriadoBloqueio.bloquear_agendamento == True,  # noqa: E712
    ]
    if laboratorio_id:
        condicoes.append(
            or_(
                LabFeriadoBloqueio.laboratorio_id == None,  # noqa: E711
                LabFeriadoBloqueio.laboratorio_id == laboratorio_id,
            )
        )
    else:
        condicoes.append(LabFeriadoBloqueio.laboratorio_id == None)  # noqa: E711
    return db.exec(
        select(LabFeriadoBloqueio)
        .where(*condicoes)
        .order_by(LabFeriadoBloqueio.id)
    ).first()


def validar_data_sem_feriado_bloqueante(
    db: Session, data_ref: date, laboratorio_id: int | None = None
) -> None:
    """Rejeita agendamentos em datas de feriado/bloqueio com mensagem clara."""
    feriado = obter_feriado_bloqueante(db, data_ref, laboratorio_id)
    if feriado is None:
        return
    descricao = (feriado.descricao or "Feriado/Bloqueio").strip()
    raise HTTPException(
        422,
        f"A data {data_ref.strftime('%d/%m/%Y')} está bloqueada para agendamento: "
        f"{descricao}. Selecione outra data.",
    )


# ---------------------------------------------------------------------------
# Cotas diretas por tipo de marcação (mesmo dia/laboratório)
#
# A linha de VagaLab guarda todas as cotas diretas do dia em JSON:
#   {"<tipo_id>": {"totais": N, "ocupadas": M}, "": {"totais":..,"ocupadas":..}}
# A chave "" é a cota legada sem tipo específico. Cada tipo de marcação
# direta consome somente a própria cota — nunca a de outro tipo. Os campos
# agregados (vagas_diretas_totais/ocupadas, vagas_totais/ocupadas) são a
# soma das entradas para compatibilidade com telas/relatórios existentes.
# Sem JSON (cadastros anteriores), a cota é derivada dos agregados legados.
# ---------------------------------------------------------------------------
def cotas_diretas_por_tipo(vaga: VagaLab) -> dict[str, dict[str, int]]:
    bruto = (getattr(vaga, "vagas_diretas_por_tipo_json", "") or "").strip()
    cotas: dict[str, dict[str, int]] = {}
    if bruto and bruto != "{}":
        try:
            dados = json.loads(bruto)
        except (ValueError, TypeError):
            dados = {}
        if isinstance(dados, dict):
            for chave, valor in dados.items():
                if not isinstance(valor, dict):
                    continue
                totais = max(0, int(valor.get("totais") or 0))
                ocupadas = max(0, min(int(valor.get("ocupadas") or 0), totais))
                cotas[str(chave)] = {"totais": totais, "ocupadas": ocupadas}
            if cotas:
                return cotas
    # Legado: deriva a partir dos agregados e do tipo único da linha.
    totais = int(vaga.vagas_diretas_totais or 0)
    ocupadas = int(vaga.vagas_diretas_ocupadas or 0)
    if totais > 0 or ocupadas > 0 or vaga.tipo_marcacao_direta_id:
        chave = str(vaga.tipo_marcacao_direta_id or "")
        cotas[chave] = {
            "totais": max(totais, ocupadas),
            "ocupadas": ocupadas,
        }
    return cotas


def aplicar_cotas_diretas(vaga: VagaLab, cotas: dict[str, dict[str, int]]) -> None:
    """Grava as cotas por tipo e recalcula os agregados da linha do dia."""
    limpas: dict[str, dict[str, int]] = {}
    for chave, valor in cotas.items():
        totais = max(0, int(valor.get("totais") or 0))
        ocupadas = max(0, min(int(valor.get("ocupadas") or 0), totais)) if totais else 0
        if totais <= 0 and ocupadas <= 0:
            continue
        limpas[str(chave)] = {"totais": totais, "ocupadas": ocupadas}
    vaga.vagas_diretas_por_tipo_json = json.dumps(limpas)
    vaga.vagas_diretas_totais = sum(c["totais"] for c in limpas.values())
    vaga.vagas_diretas_ocupadas = sum(c["ocupadas"] for c in limpas.values())
    # A linha passa a ter separação direta x fila: total é a soma das cotas.
    vaga.vagas_totais = vaga.vagas_diretas_totais + int(vaga.vagas_fila_totais or 0)
    vaga.vagas_ocupadas = vaga.vagas_diretas_ocupadas + int(
        vaga.vagas_fila_ocupadas or 0
    )


def chave_cota_direta(
    vaga: VagaLab, tipo_marcacao_id: int | None
) -> str | None:
    """Chave da cota que um lançamento direto pode consumir (None = nenhuma).

    - Lançamento com tipo: usa a cota do próprio tipo; recai na cota legada
      sem tipo apenas quando o dia ainda não tem nenhuma cota tipada.
    - Lançamento sem tipo: usa somente a cota legada sem tipo.
    """
    cotas = cotas_diretas_por_tipo(vaga)
    if tipo_marcacao_id:
        chave = str(int(tipo_marcacao_id))
        if chave in cotas:
            return chave
        if "" in cotas and not any(k for k in cotas):
            return ""
        return None
    return "" if "" in cotas else None


def livres_cota_direta(vaga: VagaLab, tipo_marcacao_id: int | None) -> int:
    chave = chave_cota_direta(vaga, tipo_marcacao_id)
    if chave is None:
        return 0
    cota = cotas_diretas_por_tipo(vaga)[chave]
    return max(0, cota["totais"] - cota["ocupadas"])


def nomes_tipos_cotas(db: Session, vaga: VagaLab) -> list[str]:
    nomes: list[str] = []
    for chave in cotas_diretas_por_tipo(vaga):
        if not chave:
            nomes.append("sem tipo específico")
            continue
        tipo = db.get(LabTipoMarcacaoDireta, int(chave))
        nomes.append(getattr(tipo, "nome", None) or f"#{chave}")
    return nomes


def vaga_encerrada(vaga: VagaLab | None, hoje: date | None = None) -> bool:
    """True quando a vaga pertence a um dia passado e não aceita mais marcações.

    A cota do dia é encerrada automaticamente na virada da data: marcações
    diretas só podem ser feitas para hoje ou datas futuras. A verificação é
    derivada da data (sem depender de rotina agendada/reinício do serviço).
    """
    if vaga is None or vaga.data is None:
        return False
    return vaga.data < (hoje or hoje_local())


def _livres_por_tipo(
    vaga: VagaLab,
    origem: str,
    tipo_marcacao_id: int | None = None,
    cotas: dict[str, dict[str, int]] | None = None,
) -> int:
    """Livres na cota solicitada ('direta' ou 'fila').

    Na direta, a reserva é por tipo de marcação: o lançamento só enxerga a
    própria cota (ou a legada sem tipo, quando ainda não há cotas tipadas).
    """
    if vaga_encerrada(vaga):
        return 0
    if origem == "direta" and cotas is not None:
        chave = chave_cota_direta(vaga, tipo_marcacao_id)
        if chave is None:
            return 0
        cota = cotas[chave]
        return max(0, cota["totais"] - cota["ocupadas"])
    tem_separacao = (vaga.vagas_diretas_totais or 0) + (vaga.vagas_fila_totais or 0) > 0
    if not tem_separacao:
        return max(0, int(vaga.vagas_totais or 0) - int(vaga.vagas_ocupadas or 0))
    if origem == "direta":
        # Sem cotas por tipo deriváveis, mantém o agregado como fallback.
        if not cotas_diretas_por_tipo(vaga):
            return max(
                0,
                int(vaga.vagas_diretas_totais or 0)
                - int(vaga.vagas_diretas_ocupadas or 0),
            )
        return livres_cota_direta(vaga, tipo_marcacao_id)
    return max(
        0, int(vaga.vagas_fila_totais or 0) - int(vaga.vagas_fila_ocupadas or 0)
    )


def vaga_livre(
    db: Session,
    laboratorio_id: int,
    data: date,
    origem: str = "fila",
    tipo_marcacao_id: int | None = None,
) -> VagaLab:
    if data < hoje_local():
        raise HTTPException(
            400,
            "Dia passado: as vagas de laboratório foram encerradas. "
            "Escolha hoje ou uma data futura.",
        )
    vaga = db.exec(
        select(VagaLab).where(
            VagaLab.laboratorio_id == laboratorio_id, VagaLab.data == data
        )
    ).first()
    if not vaga:
        raise HTTPException(400, "Sem vaga cadastrada p/ laboratório+data")
    if vaga_encerrada(vaga):
        raise HTTPException(
            400,
            "Dia passado: as vagas de laboratório foram encerradas. "
            "Escolha hoje ou uma data futura.",
        )
    if _livres_por_tipo(vaga, origem, tipo_marcacao_id) <= 0:
        if origem == "direta" and cotas_diretas_por_tipo(vaga):
            tipo_nome = ""
            if tipo_marcacao_id:
                tipo_obj = db.get(LabTipoMarcacaoDireta, int(tipo_marcacao_id))
                tipo_nome = getattr(tipo_obj, "nome", None) or f"#{tipo_marcacao_id}"
            abertas = ", ".join(nomes_tipos_cotas(db, vaga)) or "nenhum tipo"
            alvo = f" para o tipo '{tipo_nome}'" if tipo_nome else ""
            raise HTTPException(
                400,
                f"Sem vaga livre de agendamento direto{alvo} p/ laboratório+data. "
                f"Vagas diretas abertas hoje: {abertas}. Abra vagas para este tipo "
                "em Vagas e agenda > Liberar mês ou na edição do dia.",
            )
        rotulo = "agendamento direto" if origem == "direta" else "fila de rotina"
        raise HTTPException(400, f"Sem vaga livre de {rotulo} p/ laboratório+data")
    return vaga


def garantir_vaga_fila(
    db: Session,
    laboratorio_id: int,
    data: date,
    quantidade: int = 1,
    tipo_fila_id: int | None = None,
) -> VagaLab | None:
    """Abre/amplia automaticamente a cota de fila para a marcação.

    A abertura manual de vagas é exclusiva do agendamento direto. Quando um
    pedido da fila de espera é marcado (individual ou em lote), esta rotina
    cria a vaga do dia ou amplia a cota de fila na mesma transação, com lock
    pessimista, e devolve a vaga para que ``ocupar_vaga`` a preencha.

    Quando existe cota própria da fila em ``LabVagaFila`` para
    ``laboratorio + data + tipo_fila_id``, ela é a fonte de verdade: o dia é
    validado (fim de semana, feriado/bloqueio, funcionamento do laboratório e
    data passada) e a capacidade é conferida. Nesse caso devolve ``None`` para
    o chamador consumir a cota com ``ocupar_vaga_fila``. Sem cota própria da
    fila, o caminho legado em ``VagaLab`` é preservado.
    """
    if data < hoje_local():
        raise HTTPException(
            400,
            "Dia passado: as vagas de laboratório foram encerradas. "
            "Escolha hoje ou uma data futura.",
        )
    if tipo_fila_id:
        vaga_fila = obter_vaga_fila(
            db, laboratorio_id, data, int(tipo_fila_id), lock=True
        )
        if vaga_fila is not None:
            laboratorio = db.get(Laboratorio, laboratorio_id)
            feriados = feriados_do_mes(db, data, data, laboratorio_id)
            avaliacao = avaliar_dia(
                db, laboratorio, data, feriados_por_dia=feriados
            )
            if not avaliacao["valido"]:
                raise HTTPException(
                    400,
                    f"Data indisponível para a fila de exames em "
                    f"{data.strftime('%d/%m/%Y')}: {avaliacao['motivo_bloqueio']}",
                )
            quantidade = max(1, int(quantidade or 1))
            ocupadas = max(
                int(vaga_fila.vagas_ocupadas or 0),
                contar_agendados_fila(db, laboratorio_id, data, int(tipo_fila_id)),
            )
            disponiveis = max(0, int(vaga_fila.vagas_totais or 0) - ocupadas)
            if disponiveis < quantidade:
                raise HTTPException(
                    400,
                    f"Sem vaga livre da fila em {data.strftime('%d/%m/%Y')} "
                    f"para este laboratório (disponíveis: {disponiveis}, "
                    f"solicitadas: {quantidade}).",
                )
            return None

    quantidade = max(1, int(quantidade or 1))
    vaga = db.exec(
        select(VagaLab)
        .where(
            VagaLab.laboratorio_id == laboratorio_id,
            VagaLab.data == data,
        )
        .with_for_update()
    ).first()

    if vaga is None:
        try:
            with db.begin_nested():
                vaga = VagaLab(
                    laboratorio_id=laboratorio_id,
                    data=data,
                    vagas_totais=quantidade,
                    vagas_ocupadas=0,
                    vagas_diretas_totais=0,
                    vagas_fila_totais=quantidade,
                )
                db.add(vaga)
                db.flush()
            return vaga
        except Exception:
            # Corrida com outro lançamento: a unique (laboratório, data) garante
            # que apenas uma vaga exista; reaproveita a criada pelo concorrente.
            vaga = db.exec(
                select(VagaLab)
                .where(
                    VagaLab.laboratorio_id == laboratorio_id,
                    VagaLab.data == data,
                )
                .with_for_update()
            ).first()
            if vaga is None:
                raise
            return vaga

    tem_separacao = (
        (vaga.vagas_diretas_totais or 0) + (vaga.vagas_fila_totais or 0)
    ) > 0
    if not tem_separacao:
        # Vaga legada (cota compartilhada): preserva o comportamento antigo,
        # ampliando o total apenas se realmente faltar capacidade.
        livres = max(
            0, int(vaga.vagas_totais or 0) - int(vaga.vagas_ocupadas or 0)
        )
        if livres < quantidade:
            vaga.vagas_totais = int(vaga.vagas_totais or 0) + (quantidade - livres)
            db.add(vaga)
            db.flush()
        return vaga

    livres_fila = max(
        0,
        int(vaga.vagas_fila_totais or 0) - int(vaga.vagas_fila_ocupadas or 0),
    )
    if livres_fila < quantidade:
        vaga.vagas_fila_totais = int(vaga.vagas_fila_ocupadas or 0) + quantidade
        vaga.vagas_totais = int(vaga.vagas_diretas_totais or 0) + int(
            vaga.vagas_fila_totais or 0
        )
        db.add(vaga)
        db.flush()
    return vaga


def ocupar_vaga(
    db: Session,
    vaga_id: int,
    origem: str = "fila",
    tipo_marcacao_id: int | None = None,
) -> VagaLab:
    """Abate 1 vaga com proteção contra concorrência.

    A cota é separada por origem (agendamento direto x fila de rotina) e, na
    direta, também por tipo de marcação: abate somente a cota do tipo do
    lançamento. O agregado `vagas_ocupadas` é mantido em sincronia.
    """
    from sqlalchemy import text

    vaga = db.get(VagaLab, vaga_id)
    if not vaga:
        raise HTTPException(400, "Vaga removida durante agendamento")
    if vaga_encerrada(vaga):
        raise HTTPException(
            400,
            "Dia passado: as vagas de laboratório foram encerradas. "
            "Escolha hoje ou uma data futura.",
        )
    cotas = cotas_diretas_por_tipo(vaga)
    if origem == "direta" and cotas:
        # Lock pessimista serializa lançamentos concorrentes do mesmo dia.
        vaga = db.exec(
            select(VagaLab).where(VagaLab.id == vaga_id).with_for_update()
        ).first()
        if not vaga:
            raise HTTPException(400, "Vaga removida durante agendamento")
        cotas = cotas_diretas_por_tipo(vaga)
        chave = chave_cota_direta(vaga, tipo_marcacao_id)
        if chave is None or cotas[chave]["ocupadas"] >= cotas[chave]["totais"]:
            abertas = ", ".join(nomes_tipos_cotas(db, vaga)) or "nenhum tipo"
            raise HTTPException(
                400,
                "Sem vaga livre de agendamento direto para este tipo de marcação "
                f"p/ laboratório+data. Vagas diretas abertas hoje: {abertas}.",
            )
        cotas[chave]["ocupadas"] += 1
        aplicar_cotas_diretas(vaga, cotas)
        db.add(vaga)
        db.flush()
        db.refresh(vaga)
        return vaga

    tem_separacao = (vaga.vagas_diretas_totais or 0) + (vaga.vagas_fila_totais or 0) > 0
    if not tem_separacao:
        # Cota legada sem separação: continua compartilhada (compatibilidade),
        # até que o gestor a edite e defina as cotas direta/fila.
        res = db.exec(
            text(
                "UPDATE lab_vagas SET vagas_ocupadas = vagas_ocupadas + 1 "
                "WHERE id = :vid AND vagas_ocupadas < vagas_totais"
            ).bindparams(vid=vaga_id)
        )
        rowcount = getattr(res, "rowcount", 1)
        if rowcount == 0:
            raise HTTPException(400, "Sem vaga livre p/ laboratório+data")
        db.refresh(vaga)
        return vaga

    if origem == "direta":
        res = db.exec(
            text(
                "UPDATE lab_vagas SET vagas_diretas_ocupadas = vagas_diretas_ocupadas + 1, "
                "vagas_ocupadas = vagas_ocupadas + 1 "
                "WHERE id = :vid AND vagas_diretas_ocupadas < vagas_diretas_totais"
            ).bindparams(vid=vaga_id)
        )
    else:
        res = db.exec(
            text(
                "UPDATE lab_vagas SET vagas_fila_ocupadas = vagas_fila_ocupadas + 1, "
                "vagas_ocupadas = vagas_ocupadas + 1 "
                "WHERE id = :vid AND vagas_fila_ocupadas < vagas_fila_totais"
            ).bindparams(vid=vaga_id)
        )
    rowcount = getattr(res, "rowcount", 1)
    if rowcount == 0:
        rotulo = "agendamento direto" if origem == "direta" else "fila de rotina"
        raise HTTPException(400, f"Sem vaga livre de {rotulo} p/ laboratório+data")
    db.refresh(vaga)
    return vaga


def liberar_vaga(
    db: Session,
    laboratorio_id: int,
    data: date,
    origem: str = "fila",
    tipo_marcacao_id: int | None = None,
) -> VagaLab | None:
    """Devolve 1 vaga à cota da origem (e do tipo, na direta), sem negativar.

    Usada por cancelamento, transferência e reativação/desativação. Quando
    o dia tem cotas diretas por tipo, baixa somente a ocupada do tipo do
    pedido; sem a vaga do dia, não faz nada.
    """
    vaga = db.exec(
        select(VagaLab)
        .where(VagaLab.laboratorio_id == laboratorio_id, VagaLab.data == data)
        .with_for_update()
    ).first()
    if not vaga:
        return None
    if origem == "direta":
        cotas = cotas_diretas_por_tipo(vaga)
        if cotas:
            chave = chave_cota_direta(vaga, tipo_marcacao_id)
            if chave is not None:
                if cotas[chave]["ocupadas"] > 0:
                    cotas[chave]["ocupadas"] -= 1
                aplicar_cotas_diretas(vaga, cotas)
                db.add(vaga)
                db.flush()
                return vaga
            # Tipo sem cota registrada (ex.: pedido antigo): baixa do agregado.
        if (vaga.vagas_diretas_ocupadas or 0) > 0:
            vaga.vagas_diretas_ocupadas -= 1
        if (vaga.vagas_ocupadas or 0) > 0:
            vaga.vagas_ocupadas -= 1
        db.add(vaga)
        db.flush()
        return vaga
    if (vaga.vagas_fila_ocupadas or 0) > 0:
        vaga.vagas_fila_ocupadas -= 1
    if (vaga.vagas_ocupadas or 0) > 0:
        vaga.vagas_ocupadas -= 1
    db.add(vaga)
    db.flush()
    return vaga


def criar_solicitacao_mestre(
    db: Session,
    paciente_id: int,
    data_agendada: date,
    laboratorio_id: int,
    sigtap_ids: list[int] | None = None,
    origem_fila_id: int | None = None,
    agendado_por: str = "",
    itens: dict[int, int] | list[dict] | None = None,
    medico_id: int | None = None,
    medico_solicitante: str = "",
    medico_cbo_codigo: str = "",
    medico_cbo_descricao: str = "",
    unidade_saude_id: int | None = None,
    unidade_psf: str = "",
    justificativa: str = "",
    hora_agendada: str = "07:00",
    tipo_marcacao_direta_id: int | None = None,
    usuario_admin: bool = False,
) -> SolicitacaoMestre:
    """Cria mestre + itens com quantidade em transação única.

    Política linhas repetidas: mesmo sigtap soma quantidades em linha
    única (ex. [{id:5,qtd:1},{id:5,qtd:2}] vira 1 linha qtd 3, máx 99).

    Para marcação direta com tipo configurado, valida o teto mensal e a
    matriz de laboratórios antes de gravar, usando lock pessimista no tipo.
    """
    paciente = db.get(Paciente, paciente_id)
    if not paciente:
        raise HTTPException(404, "Paciente não encontrado")
    if origem_fila_id is None:
        # Marcação direta = lançamento de pedido novo: paciente em óbito /
        # mudança de município / inativo é bloqueado com o motivo cadastral.
        # (Agendamento de pedido já na fila segue o fluxo de inelegíveis.)
        from app.services.permissoes import validar_paciente_para_lancamento

        validar_paciente_para_lancamento(paciente)
    get_lab_or_404(db, laboratorio_id)
    validar_data_sem_feriado_bloqueante(db, data_agendada, laboratorio_id)

    totais: dict[int, int] = {}
    for sid in sigtap_ids or []:
        totais[sid] = totais.get(sid, 0) + 1
    if isinstance(itens, dict):
        for sid, qtd in itens.items():
            totais[int(sid)] = totais.get(int(sid), 0) + int(qtd)
    elif isinstance(itens, list):
        for row in itens:
            sid = int(row.get("sigtap_id"))
            qtd = int(row.get("quantidade", 1))
            totais[sid] = totais.get(sid, 0) + qtd
    if not totais:
        raise HTTPException(400, "Informe ao menos 1 sigtap_id")
    for sid, qtd in totais.items():
        if qtd < 1 or qtd > 99:
            raise HTTPException(400, f"Quantidade inválida p/ sigtap {sid}: {qtd} (1..99)")
    for sid in totais:
        if not db.get(SigtapProcedimento, sid):
            raise HTTPException(404, f"SIGTAP {sid} não encontrado")

    fila = None
    if origem_fila_id:
        fila = db.exec(
            select(FilaPsf).where(FilaPsf.id == origem_fila_id).with_for_update()
        ).first()
        if not fila:
            raise HTTPException(404, "Origem fila não encontrada")
        if fila.status != "na_fila":
            raise HTTPException(400, "Fila já agendada/cancelada")

    # Marcação individual originada da fila de exames de sangue também respeita
    # a verba mensal. Se a fila tem teto próprio em ``LabOrcamentoFila``, o
    # saldo é isolado por tipo de fila; caso contrário, aplica o teto legado
    # compartilhado da competência.
    if origem_fila_id:
        from app.models.lab_fase6 import LabOrcamentoMensal
        from app.services.lab_lote_service import consumo_orcamento_competencia
        from app.services.lab_orcamento_fila_service import (
            saldo_disponivel_fila,
            validar_saldo_fila,
        )
        from app.services.marcacao_direta_service import valor_estimado_itens

        competencia = data_agendada.strftime("%Y-%m")
        tipo_fila_budget = getattr(fila, "fila_id", None)
        saldo_fila = (
            saldo_disponivel_fila(
                db, competencia, int(tipo_fila_budget), lock=True
            )
            if tipo_fila_budget
            else None
        )
        if saldo_fila is not None:
            valor_estimado_fila = valor_estimado_itens(
                db, laboratorio_id, data_agendada, totais
            )
            validar_saldo_fila(
                db, competencia, int(tipo_fila_budget), valor_estimado_fila
            )
        else:
            orc = db.exec(
                select(LabOrcamentoMensal)
                .where(LabOrcamentoMensal.competencia == competencia)
                .with_for_update()
            ).first()
            if orc:
                valor_estimado_fila = valor_estimado_itens(
                    db, laboratorio_id, data_agendada, totais
                )
                consumido = consumo_orcamento_competencia(db, competencia)
                saldo = round(float(orc.teto_mensal) - consumido, 2)
                if float(valor_estimado_fila) > saldo + 0.01:
                    raise HTTPException(
                        400,
                        f"Verba mensal de exames de sangue insuficiente para {competencia}. "
                        f"Saldo disponível: R$ {max(0.0, saldo):,.2f}; "
                        f"valor deste pedido: R$ {float(valor_estimado_fila):,.2f}. "
                        "Ajuste a verba na tela de Orçamento e Liberação de Exames de Sangue.",
                    )

    origem_vaga = "fila" if origem_fila_id else "direta"
    if origem_fila_id:
        # Fila de espera: abre/amplia automaticamente a cota de fila, ou usa a
        # cota própria do dia/tipo de fila quando existir.
        vaga = garantir_vaga_fila(
            db,
            laboratorio_id,
            data_agendada,
            1,
            tipo_fila_id=getattr(fila, "fila_id", None),
        )
    else:
        # Direta: a vaga é conferida na cota do próprio tipo de marcação —
        # um tipo nunca consome a cota liberada para outro tipo no mesmo dia.
        vaga = vaga_livre(
            db,
            laboratorio_id,
            data_agendada,
            origem=origem_vaga,
            tipo_marcacao_id=tipo_marcacao_direta_id,
        )

    # Verba de marcação direta: bloqueia antes de criar qualquer registro.
    # Fila/lote não consome verba direta, mas também valida a lista de exames
    # autorizada para a fila de origem.
    tipo_marcacao_id = None if origem_fila_id else tipo_marcacao_direta_id
    from app.services.marcacao_direta_service import (
        validar_exames_autorizados_tipo_lancamento,
    )

    validar_exames_autorizados_tipo_lancamento(
        db,
        list(totais.keys()),
        tipo_marcacao_id=tipo_marcacao_id,
        tipo_fila_id=getattr(fila, "fila_id", None) if fila else None,
        tipo_fila_nome=(
            (getattr(fila, "tipo_fila", "") or getattr(fila, "especialidade", ""))
            if fila
            else None
        ),
    )
    if tipo_marcacao_id:
        from app.services.marcacao_direta_service import (
            obter_tipo,
            valor_estimado_itens,
            validar_lancamento_direto,
        )

        tipo_marcacao = obter_tipo(db, tipo_marcacao_id)
        if not tipo_marcacao.ativo:
            raise HTTPException(400, "Tipo de marcação direta inativo.")
        valor_estimado = valor_estimado_itens(
            db, laboratorio_id, data_agendada, totais
        )
        validar_lancamento_direto(
            db,
            tipo_marcacao_id=tipo_marcacao_id,
            laboratorio_id=laboratorio_id,
            data_agendada=data_agendada,
            valor_novo=valor_estimado,
            usuario_nome=agendado_por,
            usuario_admin=usuario_admin,
        )

    # Transação única
    try:
        import secrets as _secrets

        cod_solic = (getattr(fila, "codigo_solicitacao", "") or "").strip() if fila else ""
        if not cod_solic:
            cod_solic = gerar_protocolo_lab_aleatorio(data_agendada=data_agendada, db=db)
        # Pedido originado da fila: o código nasce/reaproveita na FilaPsf e é o
        # MESMO no mestre. Nunca criar um segundo número no agendamento.
        if fila is not None and (fila.codigo_solicitacao or "").strip() != cod_solic:
            fila.codigo_solicitacao = cod_solic
            db.add(fila)
        pub_tok = (getattr(fila, "public_token", "") or "").strip() if fila else ""
        if not pub_tok:
            pub_tok = _secrets.token_urlsafe(24)
        lab_obj = get_lab_or_404(db, laboratorio_id)
        # Preserva PSF/unidade e ACS do cadastro vigente (e-SUS/PEC) quando o
        # chamador não informou explicitamente a unidade.
        unidade_saude_id = (
            unidade_saude_id
            if unidade_saude_id is not None
            else getattr(paciente, "unidade_saude_id", None)
        )
        unidade_psf = (
            (unidade_psf or "").strip()
            or (getattr(paciente, "unidade_nome", "") or "").strip()
            or "Secretaria de Saúde"
        )
        acs_nome = (getattr(paciente, "acs_nome", "") or "").strip()
        # Propaga o CBO snapshot da fila de origem quando não informado pelo chamador.
        cbo_cod_mestre = (medico_cbo_codigo or "").strip()
        cbo_desc_mestre = (medico_cbo_descricao or "").strip()
        if fila is not None:
            cbo_cod_mestre = cbo_cod_mestre or (getattr(fila, "medico_cbo_codigo", "") or "")
            cbo_desc_mestre = cbo_desc_mestre or (getattr(fila, "medico_cbo_descricao", "") or "")
        mestre = SolicitacaoMestre(
            codigo_solicitacao=cod_solic,
            public_token=pub_tok,
            paciente_id=paciente_id,
            data_agendada=data_agendada,
            hora_agendada=hora_agendada or "07:00",
            laboratorio_id=laboratorio_id,
            laboratorio_nome_snapshot=lab_obj.nome,
            laboratorio_responsavel_snapshot=getattr(lab_obj, "responsavel_tecnico", "") or "",
            laboratorio_horario_snapshot=getattr(lab_obj, "horario_funcionamento", "") or "",
            laboratorio_cnpj_snapshot=getattr(lab_obj, "cnpj", "") or "",
            laboratorio_cnes_snapshot=getattr(lab_obj, "cnes", "") or "",
            laboratorio_telefone_snapshot=getattr(lab_obj, "telefone", "") or "",
            laboratorio_endereco_snapshot=getattr(lab_obj, "endereco", "") or "",
            status="agendado",
            agendado_por=agendado_por,
            origem_fila_id=origem_fila_id,
            status_auditoria="pendente_conferencia",
            medico_id=medico_id,
            medico_solicitante=medico_solicitante,
            medico_cbo_codigo=cbo_cod_mestre[:10],
            medico_cbo_descricao=cbo_desc_mestre[:120],
            unidade_saude_id=unidade_saude_id,
            unidade_psf=unidade_psf,
            acs_nome=acs_nome,
            justificativa=justificativa,
            tipo_marcacao_direta_id=tipo_marcacao_id,
        )
        db.add(mestre)
        db.flush()
        from app.services.lab_contratos_service import resolver_preco_procedimento

        for sid, qtd in sorted(totais.items()):
            proc = db.get(SigtapProcedimento, sid)
            v_un, origem_preco, contrato_id = resolver_preco_procedimento(
                db, laboratorio_id, sid, data_agendada, proc_padrao=proc
            )
            db.add(
                ItemSolic(
                    solicitacao_id=mestre.id,
                    sigtap_id=sid,
                    quantidade=qtd,
                    valor_unitario_aplicado=v_un,
                    origem_preco=origem_preco,
                    contrato_id=contrato_id,
                )
            )
        db.flush()
        if vaga is not None:
            ocupar_vaga(
                db, vaga.id, origem=origem_vaga, tipo_marcacao_id=tipo_marcacao_id
            )
        elif fila is not None:
            # Cota própria da fila no dia: abate e valida o limite no mesmo
            # UPDATE atômico, mantendo o comportamento transacional.
            ocupar_vaga_fila(
                db,
                laboratorio_id,
                data_agendada,
                getattr(fila, "fila_id", None),
                1,
            )
        if fila:
            fila.status = "agendado"
            if hasattr(fila, "solicitacao_mestre_id"):
                fila.solicitacao_mestre_id = mestre.id
            db.add(fila)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(400, "Falha interna ao agendar. Verifique os dados fornecidos e tente novamente.")
    db.refresh(mestre)
    if tipo_marcacao_id:
        # Ticket idempotente quando o consumo alcança o teto do mês.
        try:
            from app.services.marcacao_direta_service import (
                alertar_se_limite_atingido,
                competencia_de,
            )

            alertar_se_limite_atingido(
                db,
                tipo_marcacao_id=tipo_marcacao_id,
                laboratorio_id=laboratorio_id,
                competencia=competencia_de(data_agendada),
            )
        except Exception:
            db.rollback()
    return mestre


def enriquecer_mestre(db: Session, m: SolicitacaoMestre) -> dict:
    pac = db.get(Paciente, m.paciente_id)
    lab = db.get(Laboratorio, m.laboratorio_id)
    itens = list(
        db.exec(
            select(ItemSolic).where(ItemSolic.solicitacao_id == m.id)
        ).all()
    )
    itens_out = []
    for it in itens:
        proc = db.get(SigtapProcedimento, it.sigtap_id)
        desc = proc.descricao if proc else "?"
        p_info = obter_preparo_exame(desc)
        itens_out.append(
            {
                "id": it.id,
                "solicitacao_id": it.solicitacao_id,
                "sigtap_id": it.sigtap_id,
                "quantidade": it.quantidade or 1,
                "status_auditoria": it.status_auditoria,
                "observacao": it.observacao,
                "procedimento_codigo": proc.codigo if proc else "?",
                "procedimento_descricao": desc,
                "preparo_especifico": p_info.get("badge", ""),
                "loinc_codigo": getattr(proc, "loinc_codigo", "") or "",
                "gal_codigo": getattr(proc, "gal_codigo", "") or "",
                "resultado_tipo": it.resultado_tipo or "",
                "resultado_quantidade": it.resultado_quantidade,
                "resultado_unidade": it.resultado_unidade or "",
                "resultado_qualitativo_sistema": it.resultado_qualitativo_sistema or "",
                "resultado_qualitativo_codigo": it.resultado_qualitativo_codigo or "",
                "interpretacao_sistema": it.interpretacao_sistema or "",
                "interpretacao_codigo": it.interpretacao_codigo or "",
                "metodo_analise": it.metodo_analise or "",
                "faixa_referencia": it.faixa_referencia or "",
                "tipo_amostra_sistema": it.tipo_amostra_sistema or "",
                "tipo_amostra_codigo": it.tipo_amostra_codigo or "",
                "patogeno_codigo": it.patogeno_codigo or "",
            }
        )
    nomes_procs = [it["procedimento_descricao"] for it in itens_out]
    jejum, prep, _ = determinar_preparo(nomes_procs)
    tipo_marcacao_nome = ""
    if getattr(m, "tipo_marcacao_direta_id", None):
        from app.models.lab_fase6 import LabTipoMarcacaoDireta

        tp = db.get(LabTipoMarcacaoDireta, m.tipo_marcacao_direta_id)
        tipo_marcacao_nome = tp.nome if tp else ""
    valor_total = round(
        sum(
            float((it.valor_unitario_aplicado or 0.0)) * int(it.quantidade or 1)
            for it in itens
        ),
        2,
    )
    numero_pedido = (getattr(m, "codigo_solicitacao", "") or "").strip()
    return {
        "id": m.id,
        "codigo_solicitacao": numero_pedido,
        "numero_pedido": numero_pedido,
        "paciente_id": m.paciente_id,
        "paciente_nome": pac.nome if pac else "?",
        "paciente_cpf": getattr(pac, "cpf", "") or "",
        "paciente_cns": getattr(pac, "cns", "") or "",
        "paciente_prontuario": getattr(pac, "codigo_prontuario", "") or (gerar_prontuario_aleatorio(pac_id=pac.id) if pac and pac.id else ""),
        "paciente_nascimento": pac.data_nascimento.isoformat() if pac and getattr(pac, "data_nascimento", None) else "",
        "paciente_telefone": getattr(pac, "telefone", "") or "",
        "data_agendada": m.data_agendada,
        "hora_agendada": getattr(m, "hora_agendada", "07:00") or "07:00",
        "laboratorio_id": m.laboratorio_id,
        "laboratorio_nome": getattr(m, "laboratorio_nome_snapshot", "") or (lab.nome if lab else "?"),
        "laboratorio_responsavel": getattr(m, "laboratorio_responsavel_snapshot", "") or (getattr(lab, "responsavel_tecnico", "") if lab else ""),
        "laboratorio_horario": getattr(m, "laboratorio_horario_snapshot", "") or (getattr(lab, "horario_funcionamento", "") if lab else ""),
        "status": m.status,
        "agendado_por": m.agendado_por,
        "agendado_por_nome": m.agendado_por or "Sistema",
        "criado_por_nome": m.agendado_por or "Sistema",
        "origem_fila_id": m.origem_fila_id,
        "status_auditoria": m.status_auditoria,
        "observacao_laboratorio": m.observacao_laboratorio,
        "motivo_cancelamento": (
            extrair_motivo_cancelamento(m.observacao_laboratorio)
            if (m.status or "").strip().lower() == "cancelado"
            else ""
        ),
        "medico_id": getattr(m, "medico_id", None),
        "medico_solicitante": getattr(m, "medico_solicitante", ""),
        "medico_cbo_codigo": getattr(m, "medico_cbo_codigo", "") or "",
        "medico_cbo_descricao": getattr(m, "medico_cbo_descricao", "") or "",
        "unidade_saude_id": getattr(m, "unidade_saude_id", None),
        "unidade_psf": getattr(m, "unidade_psf", ""),
        "justificativa": getattr(m, "justificativa", ""),
        "tipo_marcacao_direta_id": getattr(m, "tipo_marcacao_direta_id", None),
        "tipo_marcacao_nome": tipo_marcacao_nome,
        "valor_total": valor_total,
        "coletado_em": getattr(m, "coletado_em", None),
        "coletado_por": getattr(m, "coletado_por", "") or "",
        "laudo_arquivo_id": getattr(m, "laudo_arquivo_id", None),
        "tem_laudo": bool(getattr(m, "laudo_arquivo_id", None)),
        "cid_suspeita_codigo": getattr(m, "cid_suspeita_codigo", "") or "",
        "cid_suspeita_descricao": getattr(m, "cid_suspeita_descricao", "") or "",
        "resultado_em": getattr(m, "resultado_em", None),
        "preparo_instrucoes": prep,
        "itens": itens_out,
        "alteracoes_laboratorio": _alteracoes_laboratorio_do_pedido(db, [m.id]).get(m.id, []),
    }


def enriquecer_mestre_lote(db: Session, mestres: list[SolicitacaoMestre]) -> list[dict]:
    """Enriquece múltiplas solicitações mestre em lote único sem queries N+1."""
    if not mestres:
        return []

    pac_ids = {m.paciente_id for m in mestres if m.paciente_id}
    lab_ids = {m.laboratorio_id for m in mestres if m.laboratorio_id}
    mestre_ids = [m.id for m in mestres if m.id]

    pacs = {p.id: p for p in db.exec(select(Paciente).where(Paciente.id.in_(pac_ids))).all()} if pac_ids else {}
    labs = {l.id: l for l in db.exec(select(Laboratorio).where(Laboratorio.id.in_(lab_ids))).all()} if lab_ids else {}

    todos_itens = list(db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id.in_(mestre_ids))).all()) if mestre_ids else []
    itens_by_solic: dict[int, list[ItemSolic]] = {}
    proc_ids = set()
    for it in todos_itens:
        itens_by_solic.setdefault(it.solicitacao_id, []).append(it)
        if it.sigtap_id:
            proc_ids.add(it.sigtap_id)

    procs = {pr.id: pr for pr in db.exec(select(SigtapProcedimento).where(SigtapProcedimento.id.in_(proc_ids))).all()} if proc_ids else {}

    from app.models.lab_fase6 import LabTipoMarcacaoDireta

    tipo_ids = {m.tipo_marcacao_direta_id for m in mestres if getattr(m, "tipo_marcacao_direta_id", None)}
    tipos_map = (
        {
            int(t.id): t.nome
            for t in db.exec(
                select(LabTipoMarcacaoDireta).where(
                    LabTipoMarcacaoDireta.id.in_(tipo_ids)
                )
            ).all()
        }
        if tipo_ids
        else {}
    )

    alteracoes_por_pedido = _alteracoes_laboratorio_do_pedido(db, list(mestre_ids))

    out = []
    for m in mestres:
        pac = pacs.get(m.paciente_id)
        lab = labs.get(m.laboratorio_id)
        itens_m = itens_by_solic.get(m.id, [])
        itens_out = [
            {
                "id": it.id,
                "solicitacao_id": it.solicitacao_id,
                "sigtap_id": it.sigtap_id,
                "quantidade": it.quantidade or 1,
                "status_auditoria": it.status_auditoria,
                "observacao": it.observacao,
                "procedimento_codigo": procs.get(it.sigtap_id).codigo if procs.get(it.sigtap_id) else "?",
                "procedimento_descricao": procs.get(it.sigtap_id).descricao if procs.get(it.sigtap_id) else "?",
                "preparo_especifico": obter_preparo_exame(procs.get(it.sigtap_id).descricao)["badge"] if procs.get(it.sigtap_id) else "",
                "loinc_codigo": getattr(procs.get(it.sigtap_id), "loinc_codigo", "") or "",
                "gal_codigo": getattr(procs.get(it.sigtap_id), "gal_codigo", "") or "",
                "resultado_tipo": it.resultado_tipo or "",
                "resultado_quantidade": it.resultado_quantidade,
                "resultado_unidade": it.resultado_unidade or "",
                "resultado_qualitativo_sistema": it.resultado_qualitativo_sistema or "",
                "resultado_qualitativo_codigo": it.resultado_qualitativo_codigo or "",
                "interpretacao_sistema": it.interpretacao_sistema or "",
                "interpretacao_codigo": it.interpretacao_codigo or "",
                "metodo_analise": it.metodo_analise or "",
                "faixa_referencia": it.faixa_referencia or "",
                "tipo_amostra_sistema": it.tipo_amostra_sistema or "",
                "tipo_amostra_codigo": it.tipo_amostra_codigo or "",
                "patogeno_codigo": it.patogeno_codigo or "",
            }
            for it in itens_m
        ]
        nomes_procs = [it["procedimento_descricao"] for it in itens_out]
        _, prep, _ = determinar_preparo(nomes_procs)
        numero_pedido = (getattr(m, "codigo_solicitacao", "") or "").strip()
        out.append({
            "id": m.id,
            "codigo_solicitacao": numero_pedido,
            "numero_pedido": numero_pedido,
            "paciente_id": m.paciente_id,
            "paciente_nome": pac.nome if pac else "?",
            "paciente_cpf": getattr(pac, "cpf", "") or "",
            "paciente_cns": getattr(pac, "cns", "") or "",
            "paciente_prontuario": getattr(pac, "codigo_prontuario", "") or (gerar_prontuario_aleatorio(pac_id=pac.id) if pac and pac.id else ""),
            "paciente_nascimento": pac.data_nascimento.isoformat() if pac and getattr(pac, "data_nascimento", None) else "",
            "paciente_telefone": getattr(pac, "telefone", "") or "",
            "data_agendada": m.data_agendada,
            "hora_agendada": getattr(m, "hora_agendada", "07:00") or "07:00",
            "laboratorio_id": m.laboratorio_id,
            "laboratorio_nome": lab.nome if lab else "?",
            "status": m.status,
            "agendado_por": m.agendado_por,
            "agendado_por_nome": m.agendado_por or "Sistema",
            "criado_por_nome": m.agendado_por or "Sistema",
            "origem_fila_id": m.origem_fila_id,
            "status_auditoria": m.status_auditoria,
            "observacao_laboratorio": m.observacao_laboratorio,
            "motivo_cancelamento": (
                extrair_motivo_cancelamento(m.observacao_laboratorio)
                if (m.status or "").strip().lower() == "cancelado"
                else ""
            ),
            "medico_id": getattr(m, "medico_id", None),
            "medico_solicitante": getattr(m, "medico_solicitante", ""),
            "medico_cbo_codigo": getattr(m, "medico_cbo_codigo", "") or "",
            "medico_cbo_descricao": getattr(m, "medico_cbo_descricao", "") or "",
            "unidade_saude_id": getattr(m, "unidade_saude_id", None),
            "unidade_psf": getattr(m, "unidade_psf", ""),
            "justificativa": getattr(m, "justificativa", ""),
            "tipo_marcacao_direta_id": getattr(m, "tipo_marcacao_direta_id", None),
            "tipo_marcacao_nome": tipos_map.get(int(m.tipo_marcacao_direta_id or 0), ""),
            "valor_total": round(
                sum(
                    float(it.valor_unitario_aplicado or 0.0) * int(it.quantidade or 1)
                    for it in itens_m
                ),
                2,
            ),
            "coletado_em": getattr(m, "coletado_em", None),
            "coletado_por": getattr(m, "coletado_por", "") or "",
            "laudo_arquivo_id": getattr(m, "laudo_arquivo_id", None),
            "tem_laudo": bool(getattr(m, "laudo_arquivo_id", None)),
            "cid_suspeita_codigo": getattr(m, "cid_suspeita_codigo", "") or "",
            "cid_suspeita_descricao": getattr(m, "cid_suspeita_descricao", "") or "",
            "resultado_em": getattr(m, "resultado_em", None),
            "preparo_instrucoes": prep,
            "itens": itens_out,
            "alteracoes_laboratorio": alteracoes_por_pedido.get(m.id, []),
        })
    return out


def auditar_mestre(
    db: Session,
    mestre_id: int,
    status_auditoria: str,
    observacao: str,
    itens: list[dict],
) -> SolicitacaoMestre:
    if status_auditoria not in STATUS_AUDIT:
        raise HTTPException(400, "status_auditoria inválido")
    m = db.get(SolicitacaoMestre, mestre_id)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada")
    # Valida itens antes de mutar (evita sessão suja em erro parcial)
    validados: list[tuple] = []
    for row in itens or []:
        it = db.get(ItemSolic, row["item_id"])
        if not it or it.solicitacao_id != mestre_id:
            raise HTTPException(404, f"Item {row['item_id']} não encontrado")
        if row["status"] not in STATUS_AUDIT:
            raise HTTPException(400, "status item inválido")
        validados.append((it, row["status"], row.get("obs") or ""))
    try:
        m.status_auditoria = status_auditoria
        m.observacao_laboratorio = observacao or ""
        db.add(m)
        for it, st, obs_txt in validados:
            it.status_auditoria = st
            it.observacao = obs_txt
            db.add(it)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(400, "Falha interna ao auditar o pedido. Verifique os dados fornecidos e tente novamente.")
    db.refresh(m)
    return m


def _nome_exibicao_usuario(db: Session, valor: str) -> str:
    """Converte um login antigo no nome do usuário; mantém o texto se não achar.

    Pedidos antigos gravaram ``user.username`` em ``agendado_por``. O comprovante
    deve mostrar a pessoa (ex.: "Eliane Alves"), não o login (``eliane.alves``).
    """
    texto = (valor or "").strip()
    if not texto:
        return ""
    try:
        from app.models.user import User

        u = db.exec(select(User).where(User.username == texto)).first()
        if u and (getattr(u, "nome", "") or "").strip():
            return u.nome.strip()
    except Exception:
        pass
    return texto


def gerar_comprovante_agendamento(db: Session, mestre_id: int) -> dict:
    """Gera dados formatados e enriquecidos para o Comprovante Oficial de Exame."""
    m = db.get(SolicitacaoMestre, mestre_id)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada")
    dados = enriquecer_mestre(db, m)
    nomes_procs = [it["procedimento_descricao"] for it in dados["itens"]]
    jejum, prep, orient = determinar_preparo(nomes_procs)
    pac = db.get(Paciente, m.paciente_id)
    lab = db.get(Laboratorio, m.laboratorio_id)
    protocolo = (getattr(m, "codigo_solicitacao", "") or getattr(m, "protocolo", "") or "").strip()
    if not protocolo and getattr(m, "origem_fila_id", None):
        # Comprovante de pedido oriundo da fila: herda o código oficial da
        # FilaPsf de origem, sem gerar um segundo número.
        fila_origem = db.get(FilaPsf, m.origem_fila_id)
        if fila_origem is not None:
            protocolo = (getattr(fila_origem, "codigo_solicitacao", "") or "").strip()
            if protocolo:
                m.codigo_solicitacao = protocolo
                db.add(m)
                db.commit()
    if not protocolo:
        protocolo = gerar_protocolo_lab_aleatorio(m.data_agendada, db=db)
        m.codigo_solicitacao = protocolo
        db.add(m)
        db.commit()
    prontuario = (getattr(pac, "codigo_prontuario", "") or "").strip()
    if not prontuario and pac and pac.id:
        prontuario = gerar_prontuario_aleatorio(db=db)
        pac.codigo_prontuario = prontuario
        db.add(pac)
        db.commit()
    pub_tok = (getattr(m, "public_token", "") or "").strip()
    if not pub_tok:
        import secrets as _secrets
        pub_tok = _secrets.token_urlsafe(24)
        m.public_token = pub_tok
        db.add(m)
        db.commit()
    acompanhar_path = f"/acompanhar/{urllib.parse.quote(pub_tok)}"
    qr_url = acompanhar_path

    from app.services.whatsapp import buscar_transporte_vinculado

    status_norm = (getattr(m, "status", "") or "").strip().lower()
    eh_cancelado = status_norm in {"cancelado", "cancelada", "desistiu", "recusado"}
    eh_realizado = status_norm in {"realizado", "realizada", "coletado", "concluido", "concluida"}

    transporte_info = None if eh_cancelado else buscar_transporte_vinculado(db, m.paciente_id, m.data_agendada)
    itens_out = (
        [{**it, "preparo_especifico": ""} for it in dados["itens"]]
        if (eh_cancelado or eh_realizado)
        else dados["itens"]
    )
    d_ped = getattr(m, "data_solicitacao", None) or (m.created_at.date() if getattr(m, "created_at", None) else None)
    tipo_comp = "cancelado" if eh_cancelado else ("realizado" if eh_realizado else "agendamento")

    nasc_obj = (getattr(pac, "nascimento", None) or getattr(pac, "data_nascimento", None)) if pac else None
    return {
        "id": m.id,
        "tipo_comprovante": tipo_comp,
        "origem_modulo": "laboratorio",
        "protocolo": protocolo,
        "codigo_curto": protocolo,
        "codigo_solicitacao": protocolo,
        "numero_pedido": protocolo,
        "public_token": pub_tok,
        "acompanhar_path": acompanhar_path,
        "qr_code_url": qr_url,
        "paciente_id": m.paciente_id,
        "paciente_nome": pac.nome if pac else "?",
        "paciente_cpf": getattr(pac, "cpf", "") or "",
        "paciente_cns": getattr(pac, "cns", "") or "",
        "paciente_prontuario": prontuario,
        "paciente_nascimento": nasc_obj.isoformat() if nasc_obj else "",
        "data_agendada": "" if eh_cancelado else m.data_agendada.isoformat(),
        "hora_agendada": "" if eh_cancelado else (getattr(m, "hora_agendada", "07:00") or "07:00"),
        "data_pedido": d_ped.isoformat() if d_ped else "",
        "data_solicitacao": d_ped.isoformat() if d_ped else "",
        "laboratorio_id": 0 if eh_cancelado else m.laboratorio_id,
        "laboratorio_nome": "" if eh_cancelado else (getattr(m, "laboratorio_nome_snapshot", "") or (lab.nome if lab else "?")),
        "laboratorio_responsavel": "" if eh_cancelado else (getattr(m, "laboratorio_responsavel_snapshot", "") or (getattr(lab, "responsavel_tecnico", "") if lab else "")),
        "laboratorio_horario": "" if eh_cancelado else (getattr(m, "laboratorio_horario_snapshot", "") or (getattr(lab, "horario_funcionamento", "") if lab else "")),
        "unidade_psf": getattr(m, "unidade_psf", "") or "Secretaria de Saúde",
        "medico_solicitante": getattr(m, "medico_solicitante", "") or "Médico da Unidade",
        "fila_nome": getattr(m, "tipo_servico", "") or "Exames de Sangue",
        "justificativa": getattr(m, "justificativa", "") or "",
        "instrucoes_transporte": "" if eh_cancelado else (getattr(m, "instrucoes_transporte", "") or ""),
        "transporte": transporte_info,
        "status": m.status,
        "status_auditoria": m.status_auditoria,
        "motivo_cancelamento": (
            (
                extrair_motivo_cancelamento(getattr(m, "observacao_laboratorio", ""))
                or extrair_motivo_cancelamento(getattr(m, "observacoes", ""))
            )
            if eh_cancelado
            else ""
        ),
        "itens": itens_out,
        "jejum_horas": "" if (eh_cancelado or eh_realizado) else jejum,
        "preparo_instrucoes": [] if (eh_cancelado or eh_realizado) else prep,
        "orientacoes_gerais": [] if (eh_cancelado or eh_realizado) else orient,
        "emitido_em": datetime.utcnow().strftime("%d/%m/%Y %H:%M"),
        "agendado_por": _nome_exibicao_usuario(db, m.agendado_por) or "Não informado",
        "exige_preparo": not (eh_cancelado or eh_realizado),
    }


def gerar_codigo_fila_psf_unico(
    db: Session,
    data_ref: date | None = None,
    usados: set[str] | None = None,
) -> str:
    """Gera código de solicitação aleatório único entre lab_fila_psf e lab_solic_mestre."""
    local_usados = usados if usados is not None else set()
    for _ in range(40):
        cod = gerar_protocolo_lab_aleatorio(data_agendada=data_ref, db=db, usados=local_usados)
        existe_fila = db.exec(
            select(FilaPsf.id).where(FilaPsf.codigo_solicitacao == cod)
        ).first()
        if not existe_fila:
            return cod
        local_usados.add(cod)
    return gerar_protocolo_lab_aleatorio(data_agendada=data_ref, db=db, usados=local_usados)


def backfill_codigos_fila_psf(db_or_conn) -> int:
    """Preenche codigo_solicitacao em registros legados de lab_fila_psf de forma idempotente."""
    from sqlalchemy import text

    is_session = isinstance(db_or_conn, Session)
    pendentes = list(
        db_or_conn.execute(
            text(
                "SELECT id, data_pedido, data_solicitacao FROM lab_fila_psf "
                "WHERE codigo_solicitacao IS NULL OR TRIM(codigo_solicitacao) = ''"
            )
        ).fetchall()
    )
    if not pendentes:
        return 0

    usados: set[str] = set()
    for tabela in ("lab_fila_psf", "lab_solic_mestre"):
        try:
            rows = db_or_conn.execute(
                text(
                    f"SELECT codigo_solicitacao FROM {tabela} "
                    "WHERE codigo_solicitacao IS NOT NULL AND TRIM(codigo_solicitacao) != ''"
                )
            ).fetchall()
            for (c,) in rows:
                if c:
                    usados.add(str(c).strip())
        except Exception:
            pass

    atualizados = 0
    for fid, d_ped, d_sol in pendentes:
        dt_ref: date | None = None
        for cand in (d_ped, d_sol):
            if isinstance(cand, date):
                dt_ref = cand
                break
            if isinstance(cand, str) and cand.strip():
                try:
                    dt_ref = date.fromisoformat(cand.strip()[:10])
                    break
                except ValueError:
                    pass
        cod = gerar_protocolo_lab_aleatorio(data_agendada=dt_ref or hoje_local(), db=None, usados=usados)
        res = db_or_conn.execute(
            text(
                "UPDATE lab_fila_psf SET codigo_solicitacao = :cod "
                "WHERE id = :fid AND (codigo_solicitacao IS NULL OR TRIM(codigo_solicitacao) = '')"
            ).bindparams(cod=cod, fid=int(fid))
        )
        atualizados += getattr(res, "rowcount", 1) or 0

    if is_session:
        db_or_conn.commit()
    return atualizados


def gerar_comprovante_fila_psf(db: Session, fila_id: int) -> dict:
    """Gera o comprovante de inclusão na fila de espera de exames de sangue (não agendado)."""
    fila = db.get(FilaPsf, fila_id)
    if not fila:
        raise HTTPException(404, "Pedido na fila não encontrado")
    pac = db.get(Paciente, fila.paciente_id)

    protocolo = (getattr(fila, "codigo_solicitacao", "") or "").strip()
    if not protocolo:
        # Herda o código oficial da solicitação mestre vinculada, se existir;
        # apenas gera quando o pedido realmente ainda não tem identificador.
        mestre_vinculado = db.exec(
            select(SolicitacaoMestre)
            .where(
                SolicitacaoMestre.origem_fila_id == fila.id,
                SolicitacaoMestre.codigo_solicitacao != "",
            )
            .order_by(SolicitacaoMestre.id)
        ).first()
        if mestre_vinculado and (mestre_vinculado.codigo_solicitacao or "").strip():
            protocolo = mestre_vinculado.codigo_solicitacao
        else:
            protocolo = gerar_codigo_fila_psf_unico(db, fila.data_pedido or fila.data_solicitacao)
        fila.codigo_solicitacao = protocolo
        db.add(fila)
        db.commit()
        db.refresh(fila)

    prontuario = (getattr(pac, "codigo_prontuario", "") or "").strip()
    if not prontuario and pac and pac.id:
        prontuario = gerar_prontuario_aleatorio(db=db)
        pac.codigo_prontuario = prontuario
        db.add(pac)
        db.commit()

    # Extrair SIGTAP IDs preservando ordem e somando quantidades
    raw_ids: list[int] = []
    raw_json = getattr(fila, "sigtap_ids_json", None) or ""
    if raw_json and raw_json.strip() not in ("", "[]"):
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                raw_ids = [int(x) for x in parsed if str(x).isdigit()]
        except Exception:
            raw_ids = []
    if not raw_ids and fila.observacoes and "SIGTAP_IDS:" in fila.observacoes:
        try:
            trecho = fila.observacoes.split("SIGTAP_IDS:")[1].split("|")[0].strip()
            parsed = json.loads(trecho)
            if isinstance(parsed, list):
                raw_ids = [int(x) for x in parsed if str(x).isdigit()]
        except Exception:
            raw_ids = []

    qtd_por_sid: dict[int, int] = {}
    for sid in raw_ids:
        qtd_por_sid[sid] = qtd_por_sid.get(sid, 0) + 1

    procs_map: dict[int, SigtapProcedimento] = {}
    if qtd_por_sid:
        procs = db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.id.in_(list(qtd_por_sid.keys())))
        ).all()
        procs_map = {p.id: p for p in procs if p.id is not None}

    itens_out: list[dict] = []
    for sid, qtd in qtd_por_sid.items():
        proc = procs_map.get(sid)
        itens_out.append(
            {
                "id": sid,
                "solicitacao_id": fila.id,
                "sigtap_id": sid,
                "quantidade": qtd,
                "status_auditoria": fila.status or "na_fila",
                "observacao": "",
                "procedimento_codigo": proc.codigo if proc else "",
                "procedimento_descricao": proc.descricao if proc else "Exame SIGTAP sem cadastro",
                "preparo_especifico": "",
            }
        )

    if not itens_out and fila.observacoes and "Exames:" in fila.observacoes:
        try:
            nomes_str = fila.observacoes.split("Exames:")[1].split("|")[0].strip()
            for idx, nome in enumerate([n.strip() for n in nomes_str.split(",") if n.strip()], start=1):
                itens_out.append(
                    {
                        "id": idx,
                        "solicitacao_id": fila.id,
                        "sigtap_id": 0,
                        "quantidade": 1,
                        "status_auditoria": fila.status or "na_fila",
                        "observacao": "",
                        "procedimento_codigo": "",
                        "procedimento_descricao": nome,
                        "preparo_especifico": "",
                    }
                )
        except Exception:
            pass

    d_ped_obj = fila.data_pedido or fila.data_solicitacao
    d_ped_str = d_ped_obj.isoformat() if d_ped_obj else ""
    d_sol_str = fila.data_solicitacao.isoformat() if fila.data_solicitacao else d_ped_str
    nasc_obj = (getattr(pac, "nascimento", None) or getattr(pac, "data_nascimento", None)) if pac else None

    status_norm = (getattr(fila, "status", "") or "na_fila").strip().lower()
    eh_cancelado = status_norm in {"cancelado", "cancelada", "desistiu", "recusado"}
    tipo_comp = "cancelado" if eh_cancelado else "inclusao_fila"

    pub_tok = (getattr(fila, "public_token", "") or "").strip()
    if not pub_tok:
        import secrets as _secrets
        pub_tok = _secrets.token_urlsafe(24)
        fila.public_token = pub_tok
        db.add(fila)
        db.commit()
    acompanhar_path = f"/acompanhar/{urllib.parse.quote(pub_tok)}"
    qr_url = acompanhar_path

    return {
        "id": fila.id,
        "tipo_comprovante": tipo_comp,
        "origem_modulo": "laboratorio",
        "protocolo": protocolo,
        "codigo_curto": protocolo,
        "codigo_solicitacao": protocolo,
        "numero_pedido": protocolo,
        "public_token": pub_tok,
        "acompanhar_path": acompanhar_path,
        "qr_code_url": qr_url,
        "paciente_id": fila.paciente_id,
        "paciente_nome": pac.nome if pac else "?",
        "paciente_cpf": getattr(pac, "cpf", "") or "",
        "paciente_cns": getattr(pac, "cns", "") or "",
        "paciente_prontuario": prontuario,
        "paciente_nascimento": nasc_obj.isoformat() if nasc_obj else "",
        "data_agendada": "",
        "hora_agendada": "",
        "data_pedido": d_ped_str,
        "data_solicitacao": d_sol_str,
        "laboratorio_id": 0,
        "laboratorio_nome": "" if eh_cancelado else "A definir no agendamento / Fila Municipal",
        "unidade_psf": getattr(fila, "unidade_psf", "") or "Secretaria de Saúde",
        "medico_solicitante": getattr(fila, "medico_solicitante", "") or "Médico da Unidade",
        "fila_nome": getattr(fila, "tipo_fila", "") or getattr(fila, "especialidade", "") or "Fila de Exames de Sangue",
        "tipo_fila": getattr(fila, "tipo_fila", "") or "",
        "especialidade": getattr(fila, "especialidade", "") or "",
        "prioridade": getattr(fila, "prioridade", "rotina") or "rotina",
        "justificativa": getattr(fila, "justificativa", "") or "",
        "motivo_cancelamento": (
            (
                (getattr(fila, "motivo_cancelamento", "") or "")
                or extrair_motivo_cancelamento(getattr(fila, "observacoes", ""))
            )
            if eh_cancelado
            else ""
        ),
        "instrucoes_transporte": "",
        "transporte": None,
        "status": fila.status or "na_fila",
        "status_auditoria": fila.status or "na_fila",
        "itens": itens_out,
        "jejum_horas": "",
        "preparo_instrucoes": [],
        "orientacoes_gerais": [] if eh_cancelado else [
            "Este comprovante confirma a inclusão do pedido na Fila Municipal de Espera de Exames de Sangue.",
            "Aguarde o agendamento em lote realizado pela Secretaria Municipal de Saúde conforme disponibilidade de vagas.",
            "Quando o exame for agendado, você receberá a confirmação com data, horário, laboratório e instruções de preparo/jejum.",
            f"Guarde o número do pedido ({protocolo}) para acompanhamento junto à sua Unidade de Saúde (PSF).",
        ],
        "emitido_em": datetime.utcnow().strftime("%d/%m/%Y %H:%M"),
        "agendado_por": _nome_exibicao_usuario(db, getattr(fila, "criado_por", "")) or "Unidade de Saúde",
        "exige_preparo": False,
    }


def agendar_lote_fila(
    db: Session,
    fila_ids: list[int],
    laboratorio_id: int,
    data_agendada: date,
    hora_agendada: str,
    sigtap_ids: list[int],
    agendado_por: str,
    instrucoes_transporte: str = "",
) -> list[SolicitacaoMestre]:
    """Marcação mensal em lote da fila do PSF para laboratórios conveniados."""
    validar_data_sem_feriado_bloqueante(db, data_agendada, laboratorio_id)
    if not sigtap_ids:
        sigtap_ids = list(db.exec(select(SigtapProcedimento.id).limit(2)).all())

    # Reserva, em uma única operação com lock, a cota de fila necessária para
    # todo o lote. Cada criação abaixo continua atômica e abastece a vaga.
    # Quando alguma fila do lote tem cota própria por data em ``LabVagaFila``,
    # a reserva agregada legada é dispensada: cada ``criar_solicitacao_mestre``
    # consome a cota da sua própria fila.
    filas_validas = [
        f
        for f in db.exec(
            select(FilaPsf).where(
                FilaPsf.id.in_(fila_ids),
                FilaPsf.status == "na_fila",
            )
        ).all()
        if f.id is not None
    ]
    validas = [int(f.id) for f in filas_validas]
    if validas:
        fila_tipos = {
            int(f.fila_id) for f in filas_validas if getattr(f, "fila_id", None)
        }
        tem_cota_por_fila = False
        if fila_tipos:
            tem_cota_por_fila = (
                db.exec(
                    select(LabVagaFila.id)
                    .where(
                        LabVagaFila.laboratorio_id == laboratorio_id,
                        LabVagaFila.data == data_agendada,
                        LabVagaFila.tipo_fila_id.in_(fila_tipos),
                    )
                    .limit(1)
                ).first()
                is not None
            )
        if not tem_cota_por_fila:
            garantir_vaga_fila(db, laboratorio_id, data_agendada, len(validas))

    agendados: list[SolicitacaoMestre] = []
    for fid in fila_ids:
        fila = db.get(FilaPsf, fid)
        if not fila or fila.status != "na_fila":
            continue
        ids_exames = sigtap_ids
        parsed_ids: list[int] = []
        if getattr(fila, "sigtap_ids_json", None):
            try:
                import json
                parsed = json.loads(fila.sigtap_ids_json)
                if isinstance(parsed, list) and parsed:
                    parsed_ids = [int(x) for x in parsed if str(x).isdigit()]
            except Exception:
                parsed_ids = []
        if not parsed_ids and fila.observacoes and "SIGTAP_IDS:" in fila.observacoes:
            try:
                import json
                trecho = fila.observacoes.split("SIGTAP_IDS:")[1].split("|")[0].strip()
                parsed = json.loads(trecho)
                if isinstance(parsed, list) and parsed:
                    parsed_ids = [int(x) for x in parsed if str(x).isdigit()]
            except Exception:
                parsed_ids = []
        if parsed_ids:
            ids_exames = parsed_ids
        try:
            m = criar_solicitacao_mestre(
                db,
                paciente_id=fila.paciente_id,
                data_agendada=data_agendada,
                hora_agendada=hora_agendada or "07:00",
                laboratorio_id=laboratorio_id,
                sigtap_ids=ids_exames,
                origem_fila_id=fila.id,
                agendado_por=agendado_por,
                medico_solicitante=fila.medico_solicitante,
                unidade_psf=fila.unidade_psf,
                justificativa=fila.justificativa or "Agendamento mensal em lote da fila PSF",
            )
            if instrucoes_transporte:
                m.instrucoes_transporte = instrucoes_transporte
                db.add(m)
                db.commit()
                db.refresh(m)
            agendados.append(m)
        except HTTPException:
            # Se esgotar vagas no dia, interrompe e comita o que deu
            break
    return agendados


def recepcionar_coleta(db: Session, mestre_id: int, user_nome: str) -> SolicitacaoMestre:
    """Laboratório marca a recepção e coleta do paciente."""
    m = db.get(SolicitacaoMestre, mestre_id)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada")
    if m.status == "cancelado":
        raise HTTPException(400, "Exame cancelado não pode ser recepcionado")
    # Recepção nunca gera código novo: apenas herda/sincroniza o número do
    # pedido já criado na fila de origem (ou mantém o da marcação direta).
    if getattr(m, "origem_fila_id", None):
        fila_origem = db.get(FilaPsf, m.origem_fila_id)
        if fila_origem is not None:
            cod_fila = (getattr(fila_origem, "codigo_solicitacao", "") or "").strip()
            cod_mestre = (getattr(m, "codigo_solicitacao", "") or "").strip()
            if not cod_mestre and cod_fila:
                m.codigo_solicitacao = cod_fila
                db.add(m)
            elif cod_mestre and not cod_fila:
                fila_origem.codigo_solicitacao = cod_mestre
                db.add(fila_origem)
    m.status = "coletado"
    m.coletado_em = datetime.utcnow()
    m.coletado_por = user_nome
    if m.status_auditoria == "pendente_conferencia":
        m.status_auditoria = "aprovado"
    db.add(m)
    # Atualiza também status dos itens
    itens = list(db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == m.id)).all())
    for it in itens:
        if it.status_auditoria == "pendente_conferencia":
            it.status_auditoria = "aprovado"
            db.add(it)
    db.commit()
    db.refresh(m)
    return m


def _texto_codigo_sigtap(valor) -> str:
    return "".join(ch for ch in str(valor or "") if ch.isdigit())


def snapshot_itens_pedido(db: Session, solicitacao_id: int) -> list[dict]:
    """Fotografia dos exames atuais do pedido, usada no antes/depois do ajuste."""
    itens = list(
        db.exec(
            select(ItemSolic)
            .where(ItemSolic.solicitacao_id == solicitacao_id)
            .order_by(ItemSolic.id)
        ).all()
    )
    out: list[dict] = []
    for it in itens:
        proc = db.get(SigtapProcedimento, it.sigtap_id)
        out.append(
            {
                "item_id": it.id,
                "sigtap_id": it.sigtap_id,
                "codigo": (proc.codigo if proc else "") or "",
                "descricao": (proc.descricao if proc else "") or "",
                "quantidade": int(it.quantidade or 1),
            }
        )
    return out


def parse_payload_ajuste(raw: str | None) -> dict:
    """Lê o JSON do pedido de ajuste aceitando o formato antigo (lista) e o novo.

    Formato novo:
    {"versao": 2, "alteracoes": [...], "antes": [...], "depois": [...], "informativos": [...]}
    Formato antigo (já gravado em produção): lista de itens propostos, sem
    alteração estruturada. Nesse caso não há antes/depois persistidos.
    """
    try:
        dados = json.loads(raw or "[]")
    except (TypeError, ValueError):
        dados = []
    if isinstance(dados, dict):
        def _lista(chave: str) -> list:
            valor = dados.get(chave)
            return valor if isinstance(valor, list) else []

        return {
            "alteracoes": _lista("alteracoes"),
            "antes": _lista("antes"),
            "depois": _lista("depois"),
            "informativos": _lista("informativos"),
        }
    if isinstance(dados, list):
        return {"alteracoes": [], "antes": [], "depois": [], "informativos": dados}
    return {"alteracoes": [], "antes": [], "depois": [], "informativos": []}


def _resolver_sigtap_id(db: Session, bruto: dict) -> int:
    """Resolve o SIGTAP pelo id interno ou pelo código oficial informado."""
    sid = bruto.get("sigtap_id")
    if sid not in (None, ""):
        try:
            sid_int = int(sid)
        except (TypeError, ValueError):
            sid_int = 0
        if sid_int and db.get(SigtapProcedimento, sid_int):
            return sid_int
        raise HTTPException(400, f"Procedimento SIGTAP #{sid} não encontrado.")
    codigo = _texto_codigo_sigtap(bruto.get("codigo"))
    if not codigo:
        raise HTTPException(400, "Informe o código SIGTAP do exame para incluir no ajuste.")
    proc = db.exec(
        select(SigtapProcedimento).where(SigtapProcedimento.codigo == codigo)
    ).first()
    if not proc:
        raise HTTPException(400, f"Procedimento SIGTAP {codigo} não encontrado no catálogo.")
    return int(proc.id)


def _mesma_composicao(a: list[dict], b: list[dict]) -> bool:
    def _mapa(lista: list[dict]) -> dict[int, int]:
        out: dict[int, int] = {}
        for item in lista:
            try:
                out[int(item.get("sigtap_id"))] = int(item.get("quantidade") or 1)
            except (TypeError, ValueError):
                continue
        return out

    return _mapa(a) == _mapa(b)


def montar_alteracoes_ajuste(
    db: Session, solicitacao_id: int, itens_propostos: list[dict] | None
) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Normaliza as alterações pedidas pelo laboratório e calcula antes/depois.

    Retorna (alteracoes, antes, depois, informativos). Entradas sem `acao`
    continuam sendo apenas informativas (compatível com pedidos antigos).
    """
    antes = snapshot_itens_pedido(db, solicitacao_id)
    por_sid = {int(item["sigtap_id"]): dict(item) for item in antes}
    alteracoes: list[dict] = []
    informativos: list[dict] = []

    for bruto in itens_propostos or []:
        if not isinstance(bruto, dict):
            continue
        acao = str(bruto.get("acao") or "").strip().lower()
        if acao not in ("adicionar", "incluir", "remover", "alterar", "quantidade"):
            informativos.append(bruto)
            continue

        sid = _resolver_sigtap_id(db, bruto)
        proc = db.get(SigtapProcedimento, sid)
        try:
            qtd = int(bruto.get("quantidade") or 1)
        except (TypeError, ValueError):
            qtd = 1
        if qtd < 1 or qtd > 99:
            raise HTTPException(400, "Quantidade inválida no pedido de ajuste (use de 1 a 99).")

        if acao in ("adicionar", "incluir"):
            if sid in por_sid:
                raise HTTPException(
                    400,
                    f"O exame {proc.codigo if proc else sid} já faz parte do pedido; "
                    "use a alteração de quantidade.",
                )
            por_sid[sid] = {
                "sigtap_id": sid,
                "codigo": proc.codigo if proc else "",
                "descricao": proc.descricao if proc else "",
                "quantidade": qtd,
            }
            alteracoes.append(
                {
                    "acao": "adicionar",
                    "sigtap_id": sid,
                    "codigo": proc.codigo if proc else "",
                    "descricao": proc.descricao if proc else "",
                    "quantidade": qtd,
                }
            )
        elif acao == "remover":
            if sid not in por_sid:
                raise HTTPException(
                    400,
                    f"O exame {proc.codigo if proc else sid} não faz parte deste pedido.",
                )
            por_sid.pop(sid)
            alteracoes.append(
                {
                    "acao": "remover",
                    "sigtap_id": sid,
                    "codigo": proc.codigo if proc else "",
                    "descricao": proc.descricao if proc else "",
                    "quantidade": 0,
                }
            )
        else:  # alterar / quantidade
            if sid not in por_sid:
                raise HTTPException(
                    400,
                    f"O exame {proc.codigo if proc else sid} não faz parte deste pedido.",
                )
            anterior = int(por_sid[sid].get("quantidade") or 1)
            por_sid[sid]["quantidade"] = qtd
            alteracoes.append(
                {
                    "acao": "alterar",
                    "sigtap_id": sid,
                    "codigo": proc.codigo if proc else "",
                    "descricao": proc.descricao if proc else "",
                    "quantidade": qtd,
                    "quantidade_anterior": anterior,
                }
            )

    depois = list(por_sid.values())
    if alteracoes and not depois:
        raise HTTPException(
            400,
            "O pedido não pode ficar sem exames. Mantenha ao menos um procedimento.",
        )
    return alteracoes, antes, depois, informativos


def _normalizar_itens_finais_ajuste(
    db: Session, itens_finais: list[dict] | None
) -> dict[int, int]:
    """Valida a lista final editada pela Secretaria (SIGTAP + quantidade)."""
    total: dict[int, int] = {}
    for bruto in itens_finais or []:
        if not isinstance(bruto, dict):
            raise HTTPException(400, "Item inválido na lista final de exames do ajuste.")
        sid = _resolver_sigtap_id(db, bruto)
        try:
            qtd = int(bruto.get("quantidade") or 1)
        except (TypeError, ValueError):
            qtd = 1
        if qtd < 1 or qtd > 99:
            raise HTTPException(
                400, "Quantidade inválida na lista final do ajuste (use de 1 a 99)."
            )
        total[sid] = qtd
    if not total:
        raise HTTPException(
            400, "O ajuste não pode deixar o pedido sem exames. Mantenha ao menos um."
        )
    return total


def _montar_payload_ajuste_editado(
    db: Session,
    antes: list[dict],
    itens_finais: list[dict] | None,
    informativos: list[dict],
) -> dict:
    """Recalcula antes/depois quando a Secretaria edita a lista final.

    A lista enviada é absoluta (o pedido como deve ficar), então as ações são
    deduzidas comparando com o snapshot atual do pedido.
    """
    finais = _normalizar_itens_finais_ajuste(db, itens_finais)
    antes_por_sid = {int(item["sigtap_id"]): item for item in antes}
    depois: list[dict] = []
    alteracoes: list[dict] = []

    for sid, qtd in finais.items():
        proc = db.get(SigtapProcedimento, sid)
        base = {
            "sigtap_id": sid,
            "codigo": (proc.codigo if proc else "") or "",
            "descricao": (proc.descricao if proc else "") or "",
            "quantidade": qtd,
        }
        depois.append(base)
        anterior = antes_por_sid.get(sid)
        if not anterior:
            alteracoes.append({"acao": "adicionar", **base})
        else:
            qtd_anterior = int(anterior.get("quantidade") or 1)
            if qtd_anterior != qtd:
                alteracoes.append(
                    {
                        "acao": "alterar",
                        **base,
                        "quantidade_anterior": qtd_anterior,
                    }
                )

    for sid, anterior in antes_por_sid.items():
        if sid in finais:
            continue
        alteracoes.append(
            {
                "acao": "remover",
                "sigtap_id": sid,
                "codigo": anterior.get("codigo", ""),
                "descricao": anterior.get("descricao", ""),
                "quantidade": 0,
            }
        )

    return {
        "versao": 2,
        "alteracoes": alteracoes,
        "antes": [dict(item) for item in antes],
        "depois": depois,
        "informativos": informativos,
    }


def _resumo_alteracoes_lab(alteracoes: list[dict]) -> str:
    """Resumo curto e legível das alterações feitas pelo laboratório."""
    partes: list[str] = []
    for alt in alteracoes or []:
        acao = str(alt.get("acao") or "").strip().lower()
        rotulo = f"{alt.get('codigo') or ''} {alt.get('descricao') or ''}".strip()
        if acao == "remover":
            partes.append(f"removeu {rotulo}".strip())
        elif acao == "adicionar":
            partes.append(f"incluiu {rotulo} (x{alt.get('quantidade') or 1})".strip())
        elif acao == "alterar":
            partes.append(
                f"quantidade de {rotulo}: {alt.get('quantidade_anterior')}→{alt.get('quantidade')}".strip()
            )
        elif acao == "trocar_paciente":
            partes.append(
                str(alt.get("descricao") or "paciente alterado").strip()
            )
    return "; ".join(partes)


def _serializar_alteracao_lab(ajuste: LabPedidoAjuste) -> dict:
    payload = parse_payload_ajuste(ajuste.itens_propostos)
    return {
        "id": ajuste.id,
        "tipo_ajuste": ajuste.tipo_ajuste,
        "justificativa": ajuste.justificativa,
        "solicitado_por": ajuste.solicitado_por,
        "status": ajuste.status,
        "created_at": ajuste.created_at.isoformat() if ajuste.created_at else None,
        "alteracoes": payload["alteracoes"],
        "antes": payload["antes"],
        "depois": payload["depois"],
    }


def _alteracoes_laboratorio_do_pedido(
    db: Session, solicitacao_ids: list[int]
) -> dict[int, list[dict]]:
    """Alterações aplicadas pelo laboratório (diretas ou aprovadas), por pedido.

    É o histórico visível no pedido: o que o laboratório mudou, quando, quem
    fez e com qual justificativa — sem depender da Secretaria autorizar.
    """
    if not solicitacao_ids:
        return {}
    rows = list(
        db.exec(
            select(LabPedidoAjuste)
            .where(
                LabPedidoAjuste.solicitacao_id.in_(solicitacao_ids),
                LabPedidoAjuste.status.in_(["aplicado", "aprovado"]),
            )
            .order_by(LabPedidoAjuste.created_at, LabPedidoAjuste.id)
        ).all()
    )
    agrupado: dict[int, list[dict]] = {}
    for ajuste in rows:
        if not parse_payload_ajuste(ajuste.itens_propostos)["alteracoes"]:
            continue
        agrupado.setdefault(int(ajuste.solicitacao_id), []).append(
            _serializar_alteracao_lab(ajuste)
        )
    return agrupado


def pedir_ajuste_laboratorio(
    db: Session,
    mestre_id: int,
    laboratorio_id: int,
    tipo_ajuste: str,
    justificativa: str,
    itens_propostos: list[dict],
    solicitado_por: str,
) -> LabPedidoAjuste:
    """Laboratório altera os exames do pedido diretamente, com justificativa.

    Alterações concretas de exames (`acao`: adicionar/remover/alterar) são
    aplicadas na hora, na mesma transação, e ficam registradas no próprio
    pedido (antes/depois em `LabPedidoAjuste` com status "aplicado" +
    observação legível) — sem aguardar autorização da Secretaria.
    Pedidos apenas informativos (sem alteração de exames, ex.: divergência
    cadastral) continuam indo para análise da Secretaria ("pendente"),
    assim como os ajustes legados já submetidos.
    """
    m = db.get(SolicitacaoMestre, mestre_id)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada")
    if m.status in ("cancelado", "realizado"):
        raise HTTPException(
            400,
            "Este pedido não permite mais ajustes (cancelado ou já concluído com laudo).",
        )

    alteracoes, antes, depois, informativos = montar_alteracoes_ajuste(
        db, mestre_id, itens_propostos
    )

    payload = {
        "versao": 2,
        "alteracoes": alteracoes,
        "antes": antes,
        "depois": depois,
        "informativos": informativos,
    }
    aplicado_direto = bool(alteracoes)
    ajuste = LabPedidoAjuste(
        solicitacao_id=mestre_id,
        laboratorio_id=laboratorio_id,
        tipo_ajuste=tipo_ajuste,
        justificativa=justificativa,
        itens_propostos=json.dumps(payload, ensure_ascii=False),
        status="aplicado" if aplicado_direto else "pendente",
        solicitado_por=solicitado_por,
        created_at=datetime.utcnow(),
    )
    db.add(ajuste)
    db.flush()

    if aplicado_direto:
        itens_novos: dict[int, int] = {}
        for item in depois:
            try:
                itens_novos[int(item.get("sigtap_id"))] = int(item.get("quantidade") or 1)
            except (TypeError, ValueError):
                continue
        if not itens_novos:
            db.rollback()
            raise HTTPException(400, "O ajuste não contém exames válidos para aplicar.")
        try:
            # justificativa="" preserva a justificativa clínica do pedido:
            # o motivo da alteração do laboratório vai no registro do ajuste.
            editar_pedido_exames(
                db,
                solicitacao_id=mestre_id,
                itens_novos=itens_novos,
                justificativa="",
                usuario_nome=solicitado_por,
                commit=False,
                # É uma correção sobre pedido já existente: as listas de exames
                # e laboratórios permitidos valem para novos lançamentos e não
                # podem bloquear o acerto do que foi realmente realizado.
                ignorar_travas_lancamento=True,
            )
        except HTTPException:
            db.rollback()
            raise
        except Exception:
            db.rollback()
            raise HTTPException(
                500, "Falha ao aplicar a alteração do laboratório no pedido."
            )
        ts = datetime.now().strftime("%d/%m/%Y %H:%M")
        obs = (
            f"[Alteração do laboratório aplicada em {ts} por {solicitado_por}]: "
            f"{justificativa} | {_resumo_alteracoes_lab(alteracoes)}"
        )
    else:
        m.status_auditoria = "aguardando_autorizacao_sec"
        obs = f"[Pedido de Ajuste]: {justificativa}"

    anexar_observacao_laboratorio(m, obs)
    db.add(m)
    db.commit()
    db.refresh(ajuste)

    if aplicado_direto and m.tipo_marcacao_direta_id and not m.origem_fila_id:
        try:
            from app.services.marcacao_direta_service import (
                alertar_se_limite_atingido,
                competencia_de,
            )

            alertar_se_limite_atingido(
                db,
                tipo_marcacao_id=m.tipo_marcacao_direta_id,
                laboratorio_id=m.laboratorio_id,
                competencia=competencia_de(m.data_agendada),
            )
        except Exception:
            db.rollback()
    return ajuste


def analisar_pedido_ajuste(
    db: Session,
    ajuste_id: int,
    aprovado: bool,
    resposta: str,
    user_nome: str,
    itens_finais: list[dict] | None = None,
) -> LabPedidoAjuste:
    """Secretaria analisa, autoriza ou rejeita o pedido de ajuste do laboratório.

    Ao aprovar um pedido com alterações de exames, as inclusões/remoções são
    aplicadas ao pedido na mesma transação, com preço e limites revalidados.

    A Secretaria pode enviar ``itens_finais`` com a lista de exames que o
    pedido deve ter depois da análise. Nesse caso a lista substitui o "depois"
    proposto pelo laboratório e a diferença é recalculada sobre o pedido atual.
    """
    ajuste = db.get(LabPedidoAjuste, ajuste_id)
    if not ajuste:
        raise HTTPException(404, "Pedido de ajuste não encontrado")
    if ajuste.status != "pendente":
        raise HTTPException(400, "Pedido de ajuste já finalizado")
    m = db.get(SolicitacaoMestre, ajuste.solicitacao_id)
    payload = parse_payload_ajuste(ajuste.itens_propostos)

    aplicou_alteracao = False
    if aprovado and m:
        if itens_finais is not None:
            antes_atual = snapshot_itens_pedido(db, m.id)
            payload = _montar_payload_ajuste_editado(
                db, antes_atual, itens_finais, payload["informativos"]
            )
            ajuste.itens_propostos = json.dumps(payload, ensure_ascii=False)
        elif payload["alteracoes"]:
            atual = snapshot_itens_pedido(db, m.id)
            if not _mesma_composicao(atual, payload["antes"]):
                raise HTTPException(
                    409,
                    "O pedido foi alterado depois que o laboratório enviou este ajuste. "
                    "Rejeite o pedido e solicite um novo ajuste para evitar aplicar uma "
                    "mudança sobre exames diferentes.",
                )

        alteracoes = payload["alteracoes"]
        if alteracoes:
            itens_novos: dict[int, int] = {}
            for item in payload["depois"]:
                try:
                    itens_novos[int(item.get("sigtap_id"))] = int(
                        item.get("quantidade") or 1
                    )
                except (TypeError, ValueError):
                    continue
            if not itens_novos:
                raise HTTPException(
                    400, "O ajuste não contém exames válidos para aplicar."
                )
            try:
                editar_pedido_exames(
                    db,
                    solicitacao_id=m.id,
                    itens_novos=itens_novos,
                    justificativa=(
                        f"Ajuste #{ajuste.id} aprovado pela Secretaria: "
                        f"{resposta or 'sem parecer'}"
                    ),
                    usuario_nome=user_nome,
                    commit=False,
                    ignorar_travas_lancamento=True,
                )
            except HTTPException:
                db.rollback()
                raise
            except Exception:
                db.rollback()
                raise HTTPException(
                    500, "Falha ao aplicar as alterações do ajuste no pedido."
                )
            aplicou_alteracao = True

    ajuste.status = "aprovado" if aprovado else "rejeitado"
    ajuste.resposta_secretaria = resposta
    ajuste.analisado_por = user_nome
    ajuste.analisado_em = datetime.utcnow()
    db.add(ajuste)
    if m:
        rotulo = "Ajuste Aprovado" if aprovado else "Ajuste Rejeitado"
        obs = f"[{rotulo}]: {resposta}"
        anexar_observacao_laboratorio(m, obs)
        if aprovado:
            m.status_auditoria = "aprovado"
        else:
            m.status_auditoria = "divergente"
        db.add(m)
    db.commit()
    db.refresh(ajuste)

    if aplicou_alteracao and m and m.tipo_marcacao_direta_id and not m.origem_fila_id:
        try:
            from app.services.marcacao_direta_service import (
                alertar_se_limite_atingido,
                competencia_de,
            )

            alertar_se_limite_atingido(
                db,
                tipo_marcacao_id=m.tipo_marcacao_direta_id,
                laboratorio_id=m.laboratorio_id,
                competencia=competencia_de(m.data_agendada),
            )
        except Exception:
            db.rollback()
    return ajuste


def consolidar_bpa_laboratorial(db: Session, competencia: str) -> dict:
    """Consolida produção de exames realizados/coletados na competência para o BPA."""
    # Competência no formato AAAA-MM
    ano, mes = map(int, competencia.split("-"))
    from calendar import monthrange
    _, ndays = monthrange(ano, mes)
    de = date(ano, mes, 1)
    ate = date(ano, mes, ndays)

    mestres = list(
        db.exec(
            select(SolicitacaoMestre)
            .where(
                SolicitacaoMestre.status.in_(["coletado", "realizado"]),
                SolicitacaoMestre.data_agendada >= de,
                SolicitacaoMestre.data_agendada <= ate,
            )
        ).all()
    )
    mestre_ids = [m.id for m in mestres if m.id]
    paciente_ids = {m.paciente_id for m in mestres if m.paciente_id}

    itens_agrupados: dict[int, dict] = {}
    if mestre_ids:
        itens = list(
            db.exec(
                select(ItemSolic).where(ItemSolic.solicitacao_id.in_(mestre_ids))
            ).all()
        )
        for it in itens:
            if it.status_auditoria == "removido_laboratorio":
                continue
            proc = db.get(SigtapProcedimento, it.sigtap_id)
            if not proc:
                continue
            if it.sigtap_id not in itens_agrupados:
                itens_agrupados[it.sigtap_id] = {
                    "codigo": proc.codigo,
                    "descricao": proc.descricao,
                    "instrumento": getattr(proc, "instrumento", "BPA-C") or "BPA-C",
                    "quantidade": 0,
                    "valor_unitario": float(getattr(proc, "valor_combinado", 0.0) or getattr(proc, "valor_sa", 0.0) or getattr(proc, "vl_sa", 0.0) or getattr(proc, "valor_ambulatorial", 0.0) or 0.0),
                    "pacientes": set(),
                }
            itens_agrupados[it.sigtap_id]["quantidade"] += (it.quantidade or 1)
            solic = next((m for m in mestres if m.id == it.solicitacao_id), None)
            if solic:
                itens_agrupados[it.sigtap_id]["pacientes"].add(solic.paciente_id)

    lista_itens = []
    total_procs = 0
    total_valor = 0.0
    for sid, data in sorted(itens_agrupados.items(), key=lambda x: x[1]["codigo"]):
        qtd = data["quantidade"]
        v_un = data["valor_unitario"]
        v_tot = round(qtd * v_un, 2)
        total_procs += qtd
        total_valor += v_tot
        lista_itens.append({
            "codigo": data["codigo"],
            "descricao": data["descricao"],
            "instrumento": data["instrumento"],
            "quantidade": qtd,
            "valor_unitario": v_un,
            "valor_total": v_tot,
            "total_pacientes": len(data["pacientes"]),
        })

    return {
        "competencia": competencia,
        "total_procedimentos": len(lista_itens),
        "total_exames": total_procs,
        "total_pacientes": len(paciente_ids),
        "valor_total": round(total_valor, 2),
        "itens": lista_itens,
    }


def remover_item_solicitacao(
    db: Session,
    solicitacao_id: int,
    item_id: int,
    justificativa: str,
    usuario_nome: str = "Laboratório",
) -> dict:
    """Permite ao laboratório remover um exame específico do pedido com justificativa técnica.

    Exemplo: Paciente não trouxe frasco/amostra, ou não conseguiu colher material.
    O exame é removido do pedido para que não gere glosa/inconsistência no laudo e não seja faturado.
    """
    mestre = db.get(SolicitacaoMestre, solicitacao_id)
    if not mestre:
        raise HTTPException(404, "Solicitação de exames não encontrada.")
    if mestre.status == "cancelado":
        raise HTTPException(400, "Não é permitido alterar uma solicitação já cancelada.")
    if mestre.status == "realizado":
        raise HTTPException(400, "A solicitação já foi finalizada com laudo homologado.")

    item = db.get(ItemSolic, item_id)
    if not item or item.solicitacao_id != solicitacao_id:
        raise HTTPException(404, "Procedimento/exame não encontrado nesta solicitação.")

    itens_atuais = list(
        db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == solicitacao_id)).all()
    )
    if len(itens_atuais) <= 1:
        raise HTTPException(
            400,
            "Este é o único exame do pedido e não pode ser removido. "
            "Para cancelar o atendimento, cancele o pedido inteiro.",
        )

    proc = db.get(SigtapProcedimento, item.sigtap_id)
    proc_desc = f"{proc.codigo} · {proc.descricao}" if proc else f"SIGTAP #{item.sigtap_id}"
    antes = snapshot_itens_pedido(db, solicitacao_id)

    # Registra no log de auditoria e observações do pedido
    ts = datetime.now().strftime("%d/%m/%Y %H:%M")
    obs_registro = (
        f"[Exame {proc_desc} removido por {usuario_nome} em {ts}. "
        f"Justificativa: {justificativa.strip()}]"
    )
    anexar_observacao_laboratorio(mestre, obs_registro)

    # Exclui o item para não ser faturado nem cobrado na leitura do laudo
    db.delete(item)
    db.flush()
    depois = snapshot_itens_pedido(db, solicitacao_id)

    # Histórico estruturado da alteração no próprio pedido (antes/depois +
    # motivo), visível na tela do pedido sem depender de autorização.
    payload = {
        "versao": 2,
        "alteracoes": [
            {
                "acao": "remover",
                "sigtap_id": item.sigtap_id,
                "codigo": proc.codigo if proc else "",
                "descricao": proc.descricao if proc else "",
                "quantidade": 0,
            }
        ],
        "antes": antes,
        "depois": depois,
        "informativos": [],
    }
    db.add(
        LabPedidoAjuste(
            solicitacao_id=solicitacao_id,
            laboratorio_id=mestre.laboratorio_id,
            tipo_ajuste="remocao_direta",
            justificativa=justificativa.strip(),
            itens_propostos=json.dumps(payload, ensure_ascii=False),
            status="aplicado",
            solicitado_por=usuario_nome,
            created_at=datetime.utcnow(),
        )
    )
    db.add(mestre)
    db.commit()
    db.refresh(mestre)
    return enriquecer_mestre(db, mestre)


def editar_pedido_exames(
    db: Session,
    solicitacao_id: int,
    itens_novos: dict[int, int],  # {sigtap_id: quantidade}
    medico_id: int | None = None,
    medico_nome: str = "",
    unidade_id: int | None = None,
    unidade_nome: str = "",
    justificativa: str = "",
    hora_agendada: str = "",
    usuario_nome: str = "Operador",
    commit: bool = True,
    usuario_admin: bool = False,
    ignorar_travas_lancamento: bool = False,
) -> dict:
    """Permite à regulação/operador editar os exames e dados de um pedido agendado.

    ``ignorar_travas_lancamento`` é usado em correções de pedidos que já
    existem (ajuste do laboratório, aprovação da Secretaria e auditoria do
    laudo): as restrições de exames/laboratório por tipo de marcação direta
    valem para o lançamento, não para corrigir o que já foi realizado.
    """
    mestre = db.get(SolicitacaoMestre, solicitacao_id)
    if not mestre:
        raise HTTPException(404, "Solicitação de exames não encontrada.")
    if mestre.status in ("cancelado", "realizado"):
        raise HTTPException(400, f"Não é possível editar uma solicitação com status '{mestre.status}'.")

    if not itens_novos:
        raise HTTPException(400, "O pedido deve conter ao menos 1 procedimento/exame.")

    # Valida procedimentos informados
    for sid, qtd in itens_novos.items():
        if qtd < 1 or qtd > 99:
            raise HTTPException(400, f"Quantidade inválida para o exame #{sid}: {qtd}")
        if not db.get(SigtapProcedimento, sid):
            raise HTTPException(404, f"Procedimento SIGTAP #{sid} não encontrado.")

    # Itens existentes na base (leitura antes de qualquer mutação).
    itens_atuais = db.exec(
        select(ItemSolic).where(ItemSolic.solicitacao_id == solicitacao_id)
    ).all()
    mapa_atuais = {it.sigtap_id: it for it in itens_atuais}

    from app.services.lab_contratos_service import resolver_preco_procedimento

    # Revalida a verba direta considerando o novo conteúdo do pedido.
    # Precisa ocorrer antes de mutar o mestre: em caso de bloqueio o serviço
    # persiste o ticket e comita somente o alerta (sem alterações parciais).
    alertar_se_limite_atingido = None
    competencia_edicao = ""
    if (
        not ignorar_travas_lancamento
        and getattr(mestre, "tipo_marcacao_direta_id", None)
        and not mestre.origem_fila_id
    ):
        from app.services.marcacao_direta_service import (
            alertar_se_limite_atingido as _alertar_se_limite_atingido,
            competencia_de,
            dec,
            validar_exames_autorizados_tipo_lancamento,
            validar_lancamento_direto,
        )

        validar_exames_autorizados_tipo_lancamento(
            db,
            list(itens_novos.keys()),
            tipo_marcacao_id=mestre.tipo_marcacao_direta_id,
        )

        alertar_se_limite_atingido = _alertar_se_limite_atingido
        valor_novo_pedido = dec(0)
        for sid, qtd in itens_novos.items():
            item_existente = mapa_atuais.get(sid)
            if item_existente is not None:
                valor_novo_pedido += dec(item_existente.valor_unitario_aplicado) * int(qtd)
            else:
                proc_novo = db.get(SigtapProcedimento, sid)
                v_un_novo, _, _ = resolver_preco_procedimento(
                    db, mestre.laboratorio_id, sid, mestre.data_agendada, proc_padrao=proc_novo
                )
                valor_novo_pedido += dec(v_un_novo) * int(qtd)
        validar_lancamento_direto(
            db,
            tipo_marcacao_id=mestre.tipo_marcacao_direta_id,
            laboratorio_id=mestre.laboratorio_id,
            data_agendada=mestre.data_agendada,
            valor_novo=valor_novo_pedido,
            usuario_nome=usuario_nome,
            excluir_solicitacao_id=mestre.id,
            usuario_admin=usuario_admin,
        )
        competencia_edicao = competencia_de(mestre.data_agendada)

    # Atualiza dados cadastrais se informados
    if medico_id is not None:
        mestre.medico_id = medico_id
    if medico_nome:
        mestre.medico_solicitante = medico_nome
    if unidade_id is not None:
        mestre.unidade_saude_id = unidade_id
    if unidade_nome:
        mestre.unidade_psf = unidade_nome
    if justificativa:
        mestre.justificativa = justificativa
    if hora_agendada:
        mestre.hora_agendada = hora_agendada

    # Remove itens que saíram
    for sid, it in mapa_atuais.items():
        if sid not in itens_novos:
            db.delete(it)

    # Atualiza ou adiciona itens
    for sid, qtd in itens_novos.items():
        if sid in mapa_atuais:
            it = mapa_atuais[sid]
            it.quantidade = qtd
            db.add(it)
        else:
            proc = db.get(SigtapProcedimento, sid)
            v_un, origem, cid = resolver_preco_procedimento(
                db, mestre.laboratorio_id, sid, mestre.data_agendada, proc_padrao=proc
            )
            novo_item = ItemSolic(
                solicitacao_id=mestre.id,
                sigtap_id=sid,
                quantidade=qtd,
                valor_unitario_aplicado=v_un,
                origem_preco=origem,
                contrato_id=cid,
            )
            db.add(novo_item)

    ts = datetime.now().strftime("%d/%m/%Y %H:%M")
    obs_registro = f"[Pedido editado por {usuario_nome} em {ts}: {len(itens_novos)} exames]"
    anexar_observacao_laboratorio(mestre, obs_registro)

    db.add(mestre)
    if not commit:
        # O chamador conduz a transação (ex.: aprovação de ajuste com o
        # status do pedido de ajuste no mesmo commit).
        return mestre
    db.commit()
    db.refresh(mestre)
    if alertar_se_limite_atingido is not None and mestre.tipo_marcacao_direta_id:
        try:
            alertar_se_limite_atingido(
                db,
                tipo_marcacao_id=mestre.tipo_marcacao_direta_id,
                laboratorio_id=mestre.laboratorio_id,
                competencia=competencia_edicao,
            )
        except Exception:
            db.rollback()
    return enriquecer_mestre(db, mestre)


def _resolver_ajustes_pendentes_auditoria(
    db: Session, solicitacao_id: int, usuario_nome: str, resposta: str
) -> None:
    """Encerra ajustes pendentes do laboratório quando a auditoria já resolveu o pedido."""
    pendentes = list(
        db.exec(
            select(LabPedidoAjuste).where(
                LabPedidoAjuste.solicitacao_id == solicitacao_id,
                LabPedidoAjuste.status == "pendente",
            )
        ).all()
    )
    for p in pendentes:
        p.status = "aprovado"
        p.resposta_secretaria = (resposta or "")[:1000]
        p.analisado_por = (usuario_nome or "Auditor da Secretaria")[:120]
        p.analisado_em = datetime.utcnow()
        db.add(p)


def alterar_exames_auditoria_laudo(
    db: Session,
    solicitacao_id: int,
    itens_finais: list[dict],
    justificativa: str = "",
    usuario_nome: str = "Auditor da Secretaria",
) -> dict:
    """Permite ao auditor da Secretaria incluir/remover exames do pedido.

    A lista enviada é a composição final do pedido. A alteração é aplicada na
    hora (recalculando preço dos exames novos), sem as travas de lançamento
    direto, e registrada em ``LabPedidoAjuste`` (antes/depois + motivo) para
    aparecer no histórico do pedido. Exames removidos deixam de existir em
    ``ItemSolic`` e não entram no faturamento; os incluídos passam a ser itens
    autorizados do pedido.
    """
    m = db.get(SolicitacaoMestre, solicitacao_id)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada.")
    if m.status in ("cancelado", "realizado"):
        raise HTTPException(
            400,
            f"Não é possível alterar exames de um pedido com status '{m.status}'.",
        )
    if not itens_finais:
        raise HTTPException(400, "Informe a lista final de exames do pedido.")

    # Valida códigos/quantidades e exige ao menos uma mudança real.
    mapa_final = _normalizar_itens_finais_ajuste(db, itens_finais)
    antes = snapshot_itens_pedido(db, solicitacao_id)
    payload = _montar_payload_ajuste_editado(db, antes, itens_finais, [])
    if not payload["alteracoes"]:
        raise HTTPException(400, "Nenhuma alteração nos exames do pedido foi informada.")

    motivo = (justificativa or "").strip() or "Ajuste de exames na auditoria do laudo"
    try:
        mestre = editar_pedido_exames(
            db,
            solicitacao_id=solicitacao_id,
            itens_novos=mapa_final,
            justificativa="",
            usuario_nome=usuario_nome,
            commit=False,
            ignorar_travas_lancamento=True,
        )
        db.flush()
        payload["depois"] = snapshot_itens_pedido(db, solicitacao_id)
        ajuste = LabPedidoAjuste(
            solicitacao_id=solicitacao_id,
            laboratorio_id=m.laboratorio_id,
            tipo_ajuste="ajuste_auditoria",
            justificativa=motivo[:1000],
            itens_propostos=json.dumps(payload, ensure_ascii=False),
            status="aplicado",
            solicitado_por=(usuario_nome or "Auditor da Secretaria")[:120],
            created_at=datetime.utcnow(),
        )
        db.add(ajuste)
        _resolver_ajustes_pendentes_auditoria(
            db,
            solicitacao_id,
            usuario_nome,
            "Pedido resolvido pela edição de exames na auditoria do laudo.",
        )
        ts = datetime.now().strftime("%d/%m/%Y %H:%M")
        resumo = _resumo_alteracoes_lab(payload["alteracoes"])
        anexar_observacao_laboratorio(
            mestre,
            f"[Auditoria do laudo: exames alterados por {usuario_nome} em {ts}]: "
            f"{resumo}. Motivo: {motivo}",
        )
        db.add(mestre)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(
            500, "Falha ao alterar os exames do pedido na auditoria do laudo."
        )

    db.refresh(mestre)
    db.refresh(ajuste)
    return {
        "ok": True,
        "ajuste_id": ajuste.id,
        "mensagem": (
            "Exames do pedido atualizados pela auditoria: "
            f"{resumo}. A alteração ficou registrada no histórico do pedido."
        ),
        "itens": payload["depois"],
        "alteracoes": payload["alteracoes"],
        "resumo": resumo,
    }


def alterar_paciente_auditoria_laudo(
    db: Session,
    solicitacao_id: int,
    paciente_id: int,
    justificativa: str = "",
    usuario_nome: str = "Auditor da Secretaria",
) -> dict:
    """Troca o paciente vinculado ao pedido na tela de auditoria do laudo.

    Mantém consistentes os arquivos de laudo e o item de lote (quando houver),
    registra antes/depois no histórico do pedido e permite reconferir o PDF
    contra o cadastro correto.
    """
    m = db.get(SolicitacaoMestre, solicitacao_id)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada.")
    if m.status in ("cancelado", "realizado"):
        raise HTTPException(
            400,
            f"Não é possível trocar o paciente de um pedido com status '{m.status}'.",
        )
    novo = db.get(Paciente, paciente_id)
    if not novo:
        raise HTTPException(404, "Paciente informado não encontrado.")
    if int(m.paciente_id) == int(novo.id):
        raise HTTPException(400, "O paciente informado já é o paciente deste pedido.")

    anterior = db.get(Paciente, m.paciente_id)

    def _snap(p: Paciente | None) -> dict:
        if not p:
            return {"id": None, "nome": "", "cpf": "", "cns": "", "prontuario": ""}
        return {
            "id": p.id,
            "nome": p.nome or "",
            "cpf": getattr(p, "cpf", "") or "",
            "cns": getattr(p, "cns", "") or "",
            "prontuario": getattr(p, "codigo_prontuario", "") or "",
        }

    snap_ant = _snap(anterior)
    snap_novo = _snap(novo)
    motivo = (justificativa or "").strip() or "Correção do paciente que realizou o exame"

    try:
        m.paciente_id = int(novo.id)
        db.add(m)

        for arq in db.exec(
            select(LabResultadoArquivo).where(
                LabResultadoArquivo.solicitacao_id == solicitacao_id
            )
        ).all():
            arq.paciente_id = int(novo.id)
            db.add(arq)

        for li in db.exec(
            select(LabLoteItem).where(
                LabLoteItem.solicitacao_mestre_id == solicitacao_id
            )
        ).all():
            li.paciente_id = int(novo.id)
            li.paciente_nome = snap_novo["nome"][:150]
            li.paciente_cpf = snap_novo["cpf"][:20]
            li.paciente_prontuario = snap_novo["prontuario"][:30]
            db.add(li)

        if m.origem_fila_id:
            fila = db.get(FilaPsf, m.origem_fila_id)
            if fila and anterior and int(fila.paciente_id) == int(anterior.id):
                fila.paciente_id = int(novo.id)
                db.add(fila)

        itens_atuais = snapshot_itens_pedido(db, solicitacao_id)
        payload = {
            "versao": 2,
            "alteracoes": [
                {
                    "acao": "trocar_paciente",
                    "descricao": (
                        f"Paciente alterado de {snap_ant['nome'] or '—'} "
                        f"para {snap_novo['nome'] or '—'}"
                    ),
                    "paciente_anterior": snap_ant,
                    "paciente_novo": snap_novo,
                }
            ],
            "antes": itens_atuais,
            "depois": itens_atuais,
            "informativos": [],
        }
        ajuste = LabPedidoAjuste(
            solicitacao_id=solicitacao_id,
            laboratorio_id=m.laboratorio_id,
            tipo_ajuste="troca_paciente",
            justificativa=motivo[:1000],
            itens_propostos=json.dumps(payload, ensure_ascii=False),
            status="aplicado",
            solicitado_por=(usuario_nome or "Auditor da Secretaria")[:120],
            created_at=datetime.utcnow(),
        )
        db.add(ajuste)
        _resolver_ajustes_pendentes_auditoria(
            db,
            solicitacao_id,
            usuario_nome,
            "Pedido resolvido pela troca de paciente na auditoria do laudo.",
        )
        ts = datetime.now().strftime("%d/%m/%Y %H:%M")
        anexar_observacao_laboratorio(
            m,
            f"[Auditoria do laudo: paciente alterado por {usuario_nome} em {ts}]: "
            f"{snap_ant['nome'] or '—'} -> {snap_novo['nome'] or '—'}. Motivo: {motivo}",
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(
            500, "Falha ao alterar o paciente do pedido na auditoria do laudo."
        )

    db.refresh(m)
    db.refresh(ajuste)
    return {
        "ok": True,
        "ajuste_id": ajuste.id,
        "mensagem": (
            f"Paciente do pedido alterado para {snap_novo['nome']}. "
            "A alteração ficou registrada no histórico do pedido."
        ),
        "paciente_id": novo.id,
        "paciente_nome": snap_novo["nome"],
        "paciente_cpf": snap_novo["cpf"],
        "paciente_cns": snap_novo["cns"],
        "paciente_prontuario": snap_novo["prontuario"],
    }
