from datetime import datetime
from typing import Optional

from sqlalchemy import Column, DateTime, Text
from sqlmodel import Field, SQLModel


class Notificacao(SQLModel, table=True):
    """Aviso individual entregue a um usuário (sino do sistema).

    A "caixa" são as notificações ainda não arquivadas; o botão Limpar move a
    caixa inteira para o histórico (``arquivada_em``), sem apagar o conteúdo.
    """

    __tablename__ = "notificacoes"

    id: Optional[int] = Field(default=None, primary_key=True)
    usuario_id: int = Field(index=True)
    # mensagem_admin | laudo_aprovado | laudo_rejeitado | laudo_reenvio |
    # ajuste_aprovado | ajuste_rejeitado | ticket_aberto | ticket_resposta
    tipo: str = Field(default="mensagem_admin", max_length=40, index=True)
    titulo: str = Field(default="", max_length=160)
    mensagem: str = Field(
        default="", sa_column=Column(Text, nullable=False, default="")
    )
    # Dados completos exibidos no diálogo de detalhe (paciente, pedido, parecer...).
    dados_json: str = Field(
        default="{}", sa_column=Column(Text, nullable=False, default="{}")
    )
    # Rota interna para abrir o registro citado (ex.: pedido na recepção).
    link: str = Field(default="", max_length=500)
    remetente_nome: str = Field(default="", max_length=120)
    # Evita duplicar o mesmo evento quando a ação é repetida/reprocessada.
    chave_unica: str = Field(default="", max_length=160, index=True)
    lida_em: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=False), nullable=True)
    )
    arquivada_em: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=False), nullable=True, index=True)
    )
    criado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), nullable=False, index=True),
    )
