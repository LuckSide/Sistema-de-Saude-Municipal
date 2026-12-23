"""Rótulos em linguagem natural p/ trilha de auditoria (tela + exportação)."""

ACTION_LABELS = {
    # Exportações e Pesquisas
    "EXPORT_EXCEL": "Exportação de relatório (Excel)",
    "SEARCH": "Pesquisa / Consulta de dados",
    "AUDIT_ROTATION": "Rotação e arquivamento de logs",
    # Autenticação e Usuários
    "AUTH_CREATE": "Login / Autenticação de sessão",
    "USER_CREATE": "Criação de usuário / permissão",
    "USER_UPDATE": "Atualização de usuário",
    "USER_DELETE": "Exclusão de conta de usuário",
    "USER_PASSWORD": "Alteração de senha",
    # Pacientes
    "PATIENT_CREATE": "Cadastro de paciente",
    "PATIENT_UPDATE": "Atualização de cadastro",
    "PATIENT_DELETE": "Exclusão de paciente",
    # Exames e Fila de Espera
    "EXAM_CREATE": "Inclusão na fila de exames",
    "EXAM_UPDATE": "Atualização de exame/agendamento",
    "EXAM_CANCEL": "Cancelamento de exame/agendamento",
    "EXAM_REACTIVATE": "Reativação do pedido na fila",
    "EXAM_DELETE": "Cancelamento de exame",
    "EXAM_REMOVE": "Remoção da fila de espera",
    "EXAM_REMOVE_AUTO": "Baixa automática na fila de espera",
    "EXAM_TOKEN": "Regeneração de link do exame",
    # Transporte e Viagens
    "TRIP_CREATE": "Agendamento de viagem",
    "TRIP_UPDATE": "Atualização de viagem",
    "TRIP_DELETE": "Cancelamento de viagem",
    "PASSENGER_CREATE": "Alocação de passageiro",
    "PASSENGER_DELETE": "Desalocação de passageiro",
    "DESTINATION_CREATE": "Cadastro de destino",
    "DESTINATION_UPDATE": "Atualização de destino",
    "DESTINATION_DELETE": "Remoção de destino",
    "VEHICLE_CREATE": "Cadastro de veículo",
    "VEHICLE_UPDATE": "Atualização de veículo",
    "VEHICLE_DELETE": "Inativação de veículo",
    "TRIPQUEUE_CREATE": "Entrada na fila de viagem",
    "TRIPQUEUE_UPDATE": "Atualização da fila de viagem",
    "TRIPQUEUE_DELETE": "Remoção da fila de viagem",
    # Médicos e Unidades
    "DOCTOR_CREATE": "Cadastro de médico",
    "DOCTOR_UPDATE": "Atualização de médico",
    "DOCTOR_DELETE": "Inativação de médico",
    "MEDICOS_CREATE": "Cadastro de médico",
    "MEDICOS_UPDATE": "Atualização de médico",
    "UNIT_CREATE": "Cadastro de unidade de saúde",
    "UNIT_UPDATE": "Atualização de unidade de saúde",
    "UNIT_DELETE": "Inativação de unidade de saúde",
    "UNIDADES_SAUDE_CREATE": "Cadastro de unidade de saúde",
    "UNIDADES_SAUDE_UPDATE": "Atualização de unidade de saúde",
    # Catálogo e SIGTAP
    "CATALOG_CREATE": "Cadastro em catálogo",
    "CATALOG_UPDATE": "Atualização de catálogo",
    "CATALOG_DELETE": "Remoção de catálogo",
    "SIGTAP_CREATE": "Importação SIGTAP",
    "SIGTAP_UPDATE": "Atualização SIGTAP",
    # Faturamento e Laboratório
    "BILLING_CREATE": "Lançamento de fatura",
    "BILLING_UPDATE": "Atualização de fatura",
    "BILLING_DELETE": "Remoção de fatura",
    "REQUEST_CREATE": "Solicitação laboratorial",
    "REQUEST_UPDATE": "Atualização laboratorial",
    "REQUEST_DELETE": "Remoção de solicitação lab",
    "SLOT_CREATE": "Abertura de vaga em agenda",
    "SLOT_UPDATE": "Alteração de vaga em agenda",
    "SLOT_DELETE": "Remoção de vaga em agenda",
    # APAC
    "APAC_CREATE": "Solicitação de APAC",
    "APAC_UPDATE": "Atualização de APAC",
    "APAC_AUTHORIZE": "Autorização de APAC",
    "APAC_REJECT": "Indeferimento de APAC",
    "APAC_RETURN": "Devolução de APAC",
    "APAC_LOT": "Geração de remessa APAC-Mag",
    # Configurações e Backup
    "SETTINGS_UPDATE": "Atualização de configurações",
    "INTEGRATION_CREATE": "Configuração de integração",
    "INTEGRATION_UPDATE": "Atualização de integração",
    "INTEGRATION_IMPORT": "Sincronização / Importação de dados",
    "SYSTEM_UPDATE": "Atualização do sistema",
    "BACKUP_EXPORT": "Geração de backup criptografado",
    "BACKUP_RESTORE": "Restauração de dados do sistema",
    "DASHBOARD_UPDATE": "Preferências do painel",
    # Gerenciamento de Dados (Unificação e Limpeza em Massa)
    "DATA_UNIFY_PACIENTE": "Unificação de Paciente Duplicado",
    "DATA_UNIFY_MEDICO": "Unificação de Médico Duplicado",
    "DATA_UNIFY_UNIDADE": "Unificação de Unidade de Saúde Duplicada",
    "DATA_UNIFY_LABORATORIO": "Unificação de Laboratório Duplicado",
    "DATA_UNIFY_PRESTADOR": "Unificação de Prestador Duplicado",
    "DATA_RESOLVE_INCONSISTENCY": "Correção de Inconsistência de Dados",
    "DATA_RESOLVE_BATCH": "Correção em Lote de Inconsistências",
    "DATA_MASS_CLEANUP": "Limpeza em Massa de Dados",
    "DATA_UNIFY_PATIENT": "Unificação de Paciente Duplicado",
    "DATA_UNIFY_DOCTOR": "Unificação de Médico Duplicado",
    "DATA_UNIFY_UNIT": "Unificação de Unidade de Saúde Duplicada",
    "DATA_UNIFY_LAB": "Unificação de Laboratório Duplicado",
    "DATA_MASS_CLEANUP_QUEUE": "Limpeza em Massa de Fila",
    "DATA_MASS_CLEANUP_ORPHANS": "Limpeza em Massa de Registros Órfãos",
}

ENTITY_LABELS = {
    "PATIENT": "Paciente",
    "USER": "Usuário do sistema",
    "EXAM": "Fila de exames",
    "TRIP": "Viagem / Transporte",
    "PASSENGER": "Passageiro",
    "DESTINATION": "Destino",
    "VEHICLE": "Veículo / Frota",
    "DOCTOR": "Médico / Profissional",
    "MEDICOS": "Médico / Profissional",
    "UNIT": "Unidade de Saúde (PSF)",
    "UNIDADES_SAUDE": "Unidade de Saúde (PSF)",
    "TRIPQUEUE": "Fila de Viagem",
    "CATALOG": "Catálogo de Procedimentos",
    "SIGTAP": "Tabela SIGTAP",
    "BILLING": "Faturamento TFD",
    "REQUEST": "Solicitação Laboratorial",
    "QUEUE": "Fila do PSF",
    "SLOT": "Vaga na Agenda",
    "LAB": "Laboratório",
    "APAC": "APAC Alta Complexidade",
    "SETTINGS": "Configurações",
    "INTEGRATION": "Integração / e-SUS PEC",
    "SYSTEM": "Sistema",
    "DASHBOARD": "Painel Principal",
    "AUDIT": "Auditoria",
    "DATA_MANAGEMENT": "Gerenciamento de Dados",
    "PACIENTES": "Pacientes",
    "EXAMES": "Fila de Exames",
    "VIAGENS": "Viagens",
}

FIELD_LABELS = {
    "data_agendada": "Data Agendada",
    "data_pedido": "Data do Pedido",
    "data_viagem": "Data da Viagem",
    "data_consulta": "Data da Consulta",
    "data_retorno": "Data de Retorno",
    "data_solicitacao": "Data da Solicitação",
    "data_nascimento": "Data de Nascimento",
    "nascimento": "Data de Nascimento",
    "hora_agendada": "Hora Agendada",
    "hora_saida": "Hora de Saída",
    "hora_retorno": "Hora de Retorno",
    "hora_consulta": "Horário da Consulta",
    "prioridade": "Prioridade",
    "justificativa_prioridade": "Justificativa da Prioridade",
    "status": "Situação",
    "destino": "Destino",
    "unidade": "Unidade",
    "unidade_nome": "Unidade de Atendimento",
    "motorista": "Motorista",
    "departamento": "Departamento",
    "veiculo_id": "Veículo",
    "paciente_id": "Paciente",
    "exame": "Exame",
    "especialidade": "Especialidade",
    "nome_especialidade": "Especialidade (CBO)",
    "tipo_fila": "Tipo de Fila",
    "codigo_procedimento": "Código do Procedimento",
    "codigo_especialidade": "CBO",
    "observacoes": "Observações",
    "motivo_remocao": "Motivo da Remoção",
    "tratamento": "Tratamento",
    "acompanhante": "Acompanhante",
    "presente": "Presente",
    "placa": "Placa",
    "modelo": "Modelo",
    "capacidade": "Capacidade",
    "tipo": "Tipo",
    "nome": "Nome",
    "cpf": "CPF",
    "cns": "CNS",
    "cnes": "CNES",
    "crm": "CRM",
    "telefone": "Telefone",
    "email": "E-mail",
    "endereco": "Endereço",
    "bairro": "Bairro",
    "cep": "CEP",
    "municipio": "Município",
    "area": "Área",
    "telas": "Telas",
    "acoes": "Ações",
    "is_active": "Ativo",
    "is_superuser": "Superuser",
    "medico_id": "Médico Vinculado",
    "permite_retroativo": "Lançamentos Retroativos",
    "km_inicial": "Km Inicial",
    "km_final": "Km Final",
    "adiantamento": "Adiantamento (R$)",
    "finalidade": "Finalidade",
    "competencia": "Competência",
    "quantidade": "Quantidade",
    "valor": "Valor (R$)",
    "codigo": "Código",
    "descricao": "Descrição",
    "complexidade": "Complexidade",
    "instrumento": "Instrumento",
    "codigo_curto": "Código Curto",
    "justificativa": "Justificativa clínica",
    "numero_pedido": "Número do pedido",
    "cid_codigo": "CID-10",
    "cid_descricao": "Descrição do CID",
    "unidade_saude_id": "Unidade de saúde",
    "medico_nome": "Profissional",
    "recebido": "Pedido físico recebido",
}

VALOR_LABELS = {
    "rotina": "Eletivo",
    "urgente": "Priorizado",
    "aguardando": "Aguardando",
    "agendado": "Agendado",
    "realizado": "Realizado",
    "cancelado": "Cancelado",
    "alocado": "Alocado",
}


def rotulo_acao(action: str) -> str:
    return ACTION_LABELS.get((action or "").upper(), (action or "").replace("_", " ").title())


def rotulo_entidade(entity: str) -> str:
    return ENTITY_LABELS.get((entity or "").upper(), (entity or "").replace("_", " ").title())


def rotulo_campo(campo: str) -> str:
    if campo in FIELD_LABELS:
        return FIELD_LABELS[campo]
    return (campo or "").replace("_", " ").strip().capitalize()


def fmt_valor(v) -> str:
    if v is None or v == "":
        return "—"
    if isinstance(v, bool):
        return "Sim" if v else "Não"
    s = str(v).strip()
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    if s.lower() in VALOR_LABELS:
        return VALOR_LABELS[s.lower()]
    return s


def parse_details(raw: str) -> dict:
    import json

    try:
        d = json.loads(raw or "null")
        return d if isinstance(d, dict) else {}
    except Exception:
        return {"texto": raw or ""}


def nome_exame_limpo(txt: str) -> str:
    """Remove o código duplicado do procedimento para leitura leiga.

    Ex.: ``0205020097 · 0205020097 - ULTRASSONOGRAFIA MAMARIA BILATERAL``
    vira ``ULTRASSONOGRAFIA MAMARIA BILATERAL``.
    """
    import re

    s = (txt or "").strip()
    if " · " in s:
        partes = [p.strip() for p in s.split(" · ") if p.strip()]
        if partes:
            s = partes[-1]
    s = re.sub(r"^\d{6,}[\d.\-]*\s*-\s*", "", s).strip()
    return s


# Ordem e rótulos dos campos mostrados no resumo da linha do tempo.
_CHAVES_RESUMO = (
    ("paciente_nome", "Cidadão"),
    ("exame", "Procedimento"),
    ("tipo_fila", "Tipo de fila"),
    ("nome_especialidade", "Especialidade"),
    ("especialidade", "Especialidade"),
    ("medico_nome", "Profissional requisitante"),
    ("unidade_nome", "Unidade"),
    ("prioridade", "Prioridade"),
    ("justificativa", "Justificativa clínica"),
    ("numero_pedido", "Número do pedido"),
    ("status", "Situação"),
    ("data_pedido", "Data do pedido"),
    ("data_agendada", "Data agendada"),
    ("hora_agendada", "Hora agendada"),
    ("cid_codigo", "CID-10"),
    ("observacoes", "Observações"),
    ("motivo_remocao", "Motivo"),
)

_CHAVES_TECNICAS = {
    "status",
    "device",
    "body",
    "antes",
    "mudancas",
    "removido",
    "evento",
    "paciente_id",
    "id",
}


def resumo_details(raw: str, action: str = "") -> str:
    """Traduz o JSON técnico da auditoria em uma frase simples para a tela.

    Evita despejar ``{"status": 201, "body": {...}}`` na linha do tempo:
    mostra o que realmente aconteceu (incluído, agendado, cancelado) e quais
    campos mudaram, com os rótulos em português.
    """
    d = parse_details(raw)
    if not d:
        return ""
    if set(d) == {"texto"}:
        return str(d.get("texto") or "")[:600]

    act = (action or "").upper()
    corpo = d.get("body") if isinstance(d.get("body"), dict) else {}
    mudancas = d.get("mudancas") if isinstance(d.get("mudancas"), list) else []
    partes: list[str] = []

    # Cancelamento, remoção e baixa: motivo e situação em destaque.
    if act in ("EXAM_CANCEL", "EXAM_DELETE", "EXAM_REMOVE", "EXAM_REMOVE_AUTO"):
        exame = nome_exame_limpo(str(d.get("exame") or corpo.get("exame") or ""))
        if exame:
            partes.append(f"Procedimento: {exame}")
        motivo = str(d.get("motivo") or d.get("motivo_remocao") or "").strip()
        if motivo:
            partes.append(f"Motivo: {motivo}")
        situacao = str(d.get("situacao") or "").strip()
        if situacao:
            partes.append(f"Situação do cadastro: {VALOR_LABELS.get(situacao.lower(), situacao)}")
        anterior = str(d.get("status_anterior") or "").strip()
        if anterior:
            partes.append(f"Situação anterior: {fmt_valor(anterior)}")
        if partes:
            return " · ".join(partes)

    # Edição: lista apenas o que mudou.
    itens: list[str] = []
    for m in mudancas:
        if not isinstance(m, dict):
            continue
        campo = str(m.get("campo") or "")
        de = fmt_valor(m.get("de"))
        para = fmt_valor(m.get("para"))
        if de == para:
            continue
        rot = rotulo_campo(campo)
        # IDs internos não dizem nada ao usuário: informa que o vínculo mudou.
        if campo.endswith("_id"):
            itens.append(f"{rot}: alterado")
        else:
            itens.append(f"{rot}: {de} → {para}")
    if itens:
        return "Alterações: " + "; ".join(itens)

    # Inclusão (ou edição sem histórico de mudanças): principais dados.
    vistos: set[str] = set()
    for chave, rotulo in _CHAVES_RESUMO:
        if chave not in corpo or rotulo in vistos:
            continue
        bruto = corpo.get(chave)
        if isinstance(bruto, (dict, list)):
            continue
        valor = fmt_valor(bruto)
        if valor in ("", "—"):
            continue
        if chave == "exame":
            valor = nome_exame_limpo(valor)
        partes.append(f"{rotulo}: {valor}")
        vistos.add(rotulo)

    if partes:
        return " · ".join(partes)

    # Corpo com campos fora da lista principal (ex.: pedido físico recebido).
    for k, v in corpo.items():
        if k in _CHAVES_TECNICAS or k.endswith("_id") or isinstance(v, (dict, list)):
            continue
        valor = fmt_valor(v)
        if valor in ("", "—"):
            continue
        partes.append(f"{rotulo_campo(k)}: {valor}")
    if partes:
        return " · ".join(partes)

    # Último recurso: campos simples do topo, sem termos técnicos.
    for k, v in d.items():
        if k in _CHAVES_TECNICAS or isinstance(v, (dict, list)):
            continue
        valor = fmt_valor(v)
        if valor in ("", "—"):
            continue
        partes.append(f"{rotulo_campo(k)}: {valor}")
    return " · ".join(partes)[:600]
