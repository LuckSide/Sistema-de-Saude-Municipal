"""Serviço de Armazenamento Seguro e Vinculação ao Prontuário de Laudos Laboratoriais.

Subagente 3: Segurança de Storage e Prontuário Clínico.
Implementa:
- Armazenamento de arquivos binários de PDF em diretório isolado do servidor;
- Verificação de integridade via hash SHA-256;
- Vinculação formal e auditável ao Prontuário Unificado (PEC) do Cidadão;
- Proteção de acesso: downloads permitidos apenas via endpoint autenticado com controle RBAC/RLS.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import HTTPException
from sqlmodel import Session, func, select

from app.models.lab_fase6 import LabResultadoArquivo, SolicitacaoMestre
from app.models.tfd import Paciente, PacienteHistorico

logger = logging.getLogger("laudo_storage")

# Diretório base protegido para armazenamento de laudos
STORAGE_BASE_DIR = Path(__file__).resolve().parent.parent.parent / "storage" / "laudos"


def _garantir_diretorio(ano_mes: str) -> Path:
    """Garante que o diretório seguro do ano/mês exista no disco."""
    diretorio = STORAGE_BASE_DIR / ano_mes
    diretorio.mkdir(parents=True, exist_ok=True)
    return diretorio


def salvar_arquivo_laudo(
    db: Session,
    solicitacao_id: int,
    paciente_id: int,
    laboratorio_id: int,
    nome_original: str,
    conteudo_bytes: bytes,
    usuario_nome: str,
    arquivos_originais: list[dict] | None = None,
) -> LabResultadoArquivo:
    """Armazena o binário do laudo no disco protegido e cria o registro na tabela.

    Quando o laboratório envia mais de um PDF, ``conteudo_bytes`` é o documento
    já unificado e ``arquivos_originais`` registra os nomes/tamanhos/hashes de
    cada arquivo recebido para rastreabilidade.
    """
    if not conteudo_bytes:
        raise HTTPException(status_code=400, detail="O arquivo de laudo enviado está vazio.")

    # Validação mínima de cabeçalho PDF (%PDF-)
    if not conteudo_bytes.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=400,
            detail="Arquivo inválido. O documento deve ser um arquivo PDF válido com cabeçalho padrão.",
        )

    tamanho = len(conteudo_bytes)
    sha256 = hashlib.sha256(conteudo_bytes).hexdigest()

    hoje = datetime.utcnow()
    comp_pasta = hoje.strftime("%Y-%m")
    pasta_destino = _garantir_diretorio(comp_pasta)

    # Nome seguro do arquivo: laudo_SL{solic_id}_{sha256[:12]}.pdf
    nome_sistema = f"laudo_SL_{solicitacao_id:06d}_{sha256[:12]}.pdf"
    caminho_completo = pasta_destino / nome_sistema

    try:
        with open(caminho_completo, "wb") as f:
            f.write(conteudo_bytes)
        logger.info(
            "Arquivo de laudo salvo com sucesso em %s (%d bytes, sha256=%s).",
            caminho_completo,
            tamanho,
            sha256[:12],
        )
    except Exception as e:
        logger.error("Erro ao gravar binário do laudo em disco: %s", e)
        raise HTTPException(status_code=500, detail="Falha ao gravar arquivo no storage do servidor.")

    # Registra no banco de dados
    obj_arquivo = LabResultadoArquivo(
        solicitacao_id=solicitacao_id,
        paciente_id=paciente_id,
        laboratorio_id=laboratorio_id,
        nome_arquivo_original=nome_original[:250],
        nome_arquivo_sistema=nome_sistema,
        caminho_storage=str(caminho_completo),
        sha256_hash=sha256,
        tamanho_bytes=tamanho,
        mime_type="application/pdf",
        texto_extraido=None,
        arquivos_originais_json=json.dumps(arquivos_originais or [], ensure_ascii=False),
        enviado_por=usuario_nome or "Recepção do Laboratório",
        enviado_em=hoje,
        ativo=True,
        status_compressao="PENDENTE",
        sha256_arquivo_atual=sha256,
        tamanho_original_bytes=tamanho,
    )
    db.add(obj_arquivo)
    db.commit()
    db.refresh(obj_arquivo)
    return obj_arquivo


def obter_caminho_arquivo_laudo(arquivo: LabResultadoArquivo) -> Optional[Path]:
    """Retorna o caminho do arquivo no sistema de arquivos se existente e contido no storage."""
    if not arquivo or not arquivo.caminho_storage:
        return None
    base = STORAGE_BASE_DIR.resolve()
    p = Path(arquivo.caminho_storage).resolve()
    if not p.is_relative_to(base):
        logger.warning("Tentativa de acesso fora do storage de laudos: %s", p)
        return None
    if p.exists() and p.is_file():
        return p
    return None


_RE_DATA_EMISSAO_LAUDO = re.compile(
    r"(?:EMISSAO|IMPRESSAO|IMPRESSO\s+EM|EMITIDO\s+EM|LIBERADO\s+EM)"
    r"\s*:\s*\d{2}[/\-.]\d{2}[/\-.]\d{4}(?:\s+\d{2}:\d{2}(?::\d{2})?)?"
)


def normalizar_texto_laudo(texto: str | None) -> str:
    """Normaliza o texto do laudo para comparar conteúdo clínico entre PDFs.

    Remove acentos, caixa, espaços e datas de emissão/impressão — o laboratório
    pode reimprimir o mesmo resultado mudando apenas a data de emissão. A data
    de coleta e os valores dos exames permanecem para diferenciar pedidos
    legítimos do mesmo paciente.
    """
    if not texto:
        return ""
    sem_acento = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(ch for ch in sem_acento if not unicodedata.combining(ch))
    maiusculo = sem_acento.upper()
    sem_emissao = _RE_DATA_EMISSAO_LAUDO.sub(" ", maiusculo)
    return re.sub(r"\s+", "", sem_emissao)


def assinatura_texto_laudo(texto: str | None) -> str:
    """Impressão digital do conteúdo textual do laudo (vazia se ilegível)."""
    normalizado = normalizar_texto_laudo(texto)
    if len(normalizado) < 12:
        return ""
    return hashlib.sha256(normalizado.encode("utf-8")).hexdigest()


def _hashes_registrados_arquivo(arquivo: LabResultadoArquivo) -> set[str]:
    hashes: set[str] = set()
    if arquivo.sha256_hash:
        hashes.add(arquivo.sha256_hash.strip().lower())
    try:
        originais = json.loads(arquivo.arquivos_originais_json or "[]")
    except Exception:
        originais = []
    for item in originais if isinstance(originais, list) else []:
        if isinstance(item, dict):
            sha = str(item.get("sha256") or "").strip().lower()
            if sha:
                hashes.add(sha)
    return hashes


def buscar_laudo_duplicado(
    db: Session,
    *,
    paciente_id: int,
    solicitacao_id: int,
    hashes_novos: set[str],
    texto_extraido: str | None,
) -> tuple[LabResultadoArquivo, SolicitacaoMestre, str] | None:
    """Localiza resultado já anexado a outra solicitação ativa do mesmo paciente.

    Considera:
    - hash SHA-256 do PDF unificado ou de qualquer PDF original enviado;
    - assinatura do texto clínico normalizado (pega reimpressões em que só a
      data de emissão mudou).
    Reenvios/retificações na MESMA solicitação e arquivos de pedidos cancelados
    não são considerados duplicidade.
    """
    hashes_busca = {h.strip().lower() for h in hashes_novos if h and h.strip()}
    assinatura_nova = assinatura_texto_laudo(texto_extraido)
    existentes = db.exec(
        select(LabResultadoArquivo, SolicitacaoMestre)
        .join(SolicitacaoMestre, LabResultadoArquivo.solicitacao_id == SolicitacaoMestre.id)
        .where(
            LabResultadoArquivo.paciente_id == paciente_id,
            LabResultadoArquivo.ativo == True,  # noqa: E712
            LabResultadoArquivo.solicitacao_id != solicitacao_id,
            func.lower(func.trim(SolicitacaoMestre.status)) != "cancelado",
        )
        .order_by(LabResultadoArquivo.id.desc())
    ).all()
    for arquivo, mestre in existentes:
        if hashes_busca and (_hashes_registrados_arquivo(arquivo) & hashes_busca):
            return arquivo, mestre, "arquivo_identico"
        if assinatura_nova and assinatura_texto_laudo(arquivo.texto_extraido) == assinatura_nova:
            return arquivo, mestre, "resultado_identico"
    return None


def obter_arquivo_laudo_disponivel(
    db: Session,
    solicitacao_id: int,
    arquivo_id_preferido: int | None = None,
) -> tuple[LabResultadoArquivo | None, Path | None]:
    """Escolhe o laudo ativo cujo binário realmente existe no storage.

    O pedido pode ter mais de um PDF (reenvios e retificações). Se o arquivo
    preferido ou o mais recente sumiu do disco, tenta os demais registros ativos
    antes de considerar o laudo indisponível. Evita que um reenvio válido fique
    invisível só porque ``laudo_arquivo_id`` aponta para uma versão perdida.
    """
    candidatos: list[LabResultadoArquivo] = []
    vistos: set[int] = set()

    if arquivo_id_preferido:
        preferido = db.get(LabResultadoArquivo, arquivo_id_preferido)
        if preferido and preferido.id not in vistos:
            candidatos.append(preferido)
            vistos.add(preferido.id or 0)

    ativos = db.exec(
        select(LabResultadoArquivo)
        .where(
            LabResultadoArquivo.solicitacao_id == solicitacao_id,
            LabResultadoArquivo.ativo == True,  # noqa: E712
        )
        .order_by(LabResultadoArquivo.id.desc())
    ).all()
    for arquivo in ativos:
        if arquivo.id in vistos:
            continue
        candidatos.append(arquivo)
        vistos.add(arquivo.id or 0)

    for arquivo in candidatos:
        caminho = obter_caminho_arquivo_laudo(arquivo)
        if caminho:
            return arquivo, caminho

    return (candidatos[0] if candidatos else None), None


def vincular_laudo_prontuario(
    db: Session,
    solicitacao: SolicitacaoMestre,
    paciente: Paciente,
    arquivo: LabResultadoArquivo,
    usuario_nome: str,
) -> None:
    """Homologa a conclusão dos exames e anexa o laudo permanentemente ao Prontuário do Paciente."""
    agora = datetime.utcnow()

    # Atualiza a SolicitacaoMestre
    # `resultado_em` fixa a data de conclusão (recepção + laudo conferido) para
    # o faturamento: pedidos pendentes de meses anteriores entram na
    # competência em que forem efetivamente concluídos. Reenvios/retificações
    # na mesma solicitação preservam a data original.
    if not getattr(solicitacao, "resultado_em", None):
        if solicitacao.status == "realizado" and solicitacao.laudo_arquivo_id:
            arquivo_anterior = db.get(LabResultadoArquivo, solicitacao.laudo_arquivo_id)
            if arquivo_anterior and arquivo_anterior.enviado_em:
                solicitacao.resultado_em = arquivo_anterior.enviado_em
            else:
                solicitacao.resultado_em = agora
        else:
            solicitacao.resultado_em = agora
    solicitacao.status = "realizado"
    solicitacao.status_auditoria = "conferido_aprovado"
    solicitacao.laudo_arquivo_id = arquivo.id
    db.add(solicitacao)

    # Injeta registro formal de histórico no prontuário do paciente (integrado com base do PEC)
    from app.services.geradores import gerar_prontuario_aleatorio, gerar_protocolo_lab_aleatorio
    prontuario_cod = (getattr(paciente, "codigo_prontuario", "") or "").strip()
    if not prontuario_cod:
        prontuario_cod = gerar_prontuario_aleatorio(db=db)
        paciente.codigo_prontuario = prontuario_cod
        db.add(paciente)

    cod_solic = (getattr(solicitacao, "codigo_solicitacao", "") or "").strip()
    if not cod_solic:
        cod_solic = gerar_protocolo_lab_aleatorio(getattr(solicitacao, "data_agendada", None), db=db)
        solicitacao.codigo_solicitacao = cod_solic
        db.add(solicitacao)

    evento_historico = PacienteHistorico(
        paciente_id=paciente.id or 0,
        tipo_evento="LAUDO_EXAME_REALIZADO",
        motivo="Resultado de Exames Laboratoriais Homologado",
        descricao=(
            f"Laudo laboratorial concluído e homologado para a solicitação {cod_solic}. "
            f"Arquivo anexado ao prontuário: {arquivo.nome_arquivo_original} (SHA256: {arquivo.sha256_hash[:8]})."
        ),
        origem="laboratorio_laudo",
        exames_baixados_qtd=1,
        exames_baixados_ids=cod_solic,
        registrado_por=(usuario_nome or "Sistema de Conferência Laboratorial")[:120],
        registrado_em=agora,
    )
    db.add(evento_historico)
    db.commit()
    db.refresh(solicitacao)

    # RNDS: enfileira o REL automaticamente quando a automação está habilitada.
    # Falhas de integração nunca revertem a homologação do laudo.
    try:
        from app.services.rnds_service import enfileirar_resultado_laboratorial

        if solicitacao.id:
            enfileirar_resultado_laboratorial(
                db, solicitacao.id, usuario=usuario_nome or "sistema"
            )
    except Exception:
        pass

    logger.info(
        "Solicitação %s marcada como realizada e vinculada ao prontuário %s do paciente #%d.",
        cod_solic,
        prontuario_cod,
        paciente.id,
    )
