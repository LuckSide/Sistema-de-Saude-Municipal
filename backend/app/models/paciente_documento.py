"""Modelo de Documentos de Pacientes (Anexos PDF vinculados ao prontuário PEC)."""

from datetime import date, datetime

from sqlalchemy import Column, Date, DateTime
from sqlmodel import Field, SQLModel

TIPOS_DOCUMENTO_VALIDOS: dict[str, str] = {
    "MAMOGRAFIA": "Mamografia",
    "PEDIDO_RAIO_X": "Pedido de Raio-X",
    "RESULTADO_RAIO_X": "Resultado de Raio-X",
    "RESULTADO_EXAME": "Resultado de Exame",
    "TOMOGRAFIA": "Tomografia",
    "RESSONANCIA": "Ressonância",
    "ULTRASSOM": "Ultrassom",
    "OUTROS": "Outros",
}


class PacienteDocumento(SQLModel, table=True):
    """Armazenamento seguro de documentos PDF vinculados ao paciente unificado (PEC)."""

    __tablename__ = "paciente_documentos"

    id: int | None = Field(default=None, primary_key=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)

    # MAMOGRAFIA | PEDIDO_RAIO_X | RESULTADO_RAIO_X | RESULTADO_EXAME
    # TOMOGRAFIA | RESSONANCIA | ULTRASSOM | OUTROS
    tipo_documento: str = Field(default="OUTROS", max_length=40, index=True)
    titulo: str = Field(default="", max_length=200)
    descricao: str = Field(default="", max_length=500)

    # Lançamento que agrupa vários PDFs com o mesmo título (ex.: "Raio X Abdome").
    # Documentos antigos ficam sem grupo e cada um aparece como lançamento próprio.
    grupo_id: str | None = Field(default=None, max_length=40, index=True)

    nome_arquivo_original: str = Field(default="", max_length=255)
    nome_arquivo_sistema: str = Field(default="", max_length=255)
    caminho_storage: str = Field(default="", max_length=500)
    sha256_hash: str = Field(default="", max_length=64, index=True)
    tamanho_bytes: int = Field(default=0)
    mime_type: str = Field(default="application/pdf", max_length=100)

    data_documento: date | None = Field(default=None, sa_column=Column(Date, index=True))
    criado_por_id: int | None = Field(default=None, foreign_key="usuarios.id", index=True)
    criado_por_nome: str = Field(default="", max_length=120)
    origem: str = Field(default="upload_manual", max_length=50, index=True)
    ativo: bool = Field(default=True, index=True)

    # --- Compressão/otimização interna de documentos ---
    # Perfil definido automaticamente pelo conteúdo: PRESERVAR (exames de
    # imagem/diagnóstico, somente operações sem perda) ou DOCUMENTO
    # (digitalizações de papel, admite compactação controlada).
    perfil_compressao: str = Field(default="PRESERVAR", max_length=20, index=True)
    classificacao_confianca: float = Field(default=0.0)
    classificacao_motivo: str = Field(default="", max_length=255)
    classificador_versao: str = Field(default="", max_length=20)

    status_compressao: str = Field(default="PENDENTE", max_length=20, index=True)
    compressao_run_id: int | None = Field(default=None, index=True)
    compressao_iniciada_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), default=None)
    )
    compressao_tentativas: int = Field(default=0)
    compressao_duracao_ms: int = Field(default=0)
    compressao_versao: str = Field(default="", max_length=20)
    compressao_motivo: str = Field(default="", max_length=255)
    compressao_erro: str = Field(default="", max_length=1000)
    comprimido_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), default=None)
    )

    # Identidade imutável do arquivo originalmente enviado (deduplicação).
    # sha256_hash mantém esse papel histórico; o hash do arquivo atualmente
    # armazenado (que pode ter sido otimizado) fica em sha256_arquivo_atual.
    sha256_arquivo_atual: str = Field(default="", max_length=64)
    tamanho_original_bytes: int = Field(default=0)

    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), index=True),
    )
    updated_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False), default=None),
    )
