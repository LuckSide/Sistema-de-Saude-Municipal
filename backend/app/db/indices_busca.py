"""Índices de busca textual (trigram) para PostgreSQL.

Quase todas as buscas do sistema usam ``ILIKE '%termo%'`` (contém em qualquer
posição). Índices B-tree não atendem esse padrão, então o PostgreSQL faz
*seq scan* na tabela inteira a cada tecla digitada — o principal motivo de as
buscas ficarem lentas conforme a base cresce.

Com a extensão ``pg_trgm`` e índices GIN sobre uma expressão normalizada, o
banco passa a usar índice mesmo em ``%termo%``.

Detalhe importante: ``unaccent()`` de um argumento é STABLE (depende do
dicionário) e o PostgreSQL **não permite indexar função STABLE**. Por isso
criamos a função SQL ``sa_search_norm(text)`` marcada como IMMUTABLE, que é a
mesma expressão usada nas consultas (ver ``coluna_sem_acento`` em
``app/services/tfd.py``).
"""

import logging
import os

from sqlalchemy import text

logger = logging.getLogger("db.indices_busca")

_ACENTOS_DE = "ÁÀÃÂÄÉÈÊËÍÌÎÏÓÒÕÔÖÚÙÛÜÇÑÝŸáàãâäéèêëíìîïóòõôöúùûüçñýÿ"
_ACENTOS_PARA = "AAAAAEEEEIIIIOOOOOUUUUCNYYaaaaaeeeeiiiiooooouuuucnyy"

# (nome do índice, tabela, expressão indexada)
INDICES_TRGM: tuple[tuple[str, str, str], ...] = (
    # Pacientes — buscas por nome (com e sem normalização), CPF, CNS e prontuário
    ("ix_tfd_pacientes_nome_trgm", "tfd_pacientes", "nome"),
    ("ix_tfd_pacientes_nome_norm_trgm", "tfd_pacientes", "sa_search_norm(nome)"),
    ("ix_tfd_pacientes_cpf_trgm", "tfd_pacientes", "cpf"),
    ("ix_tfd_pacientes_cns_trgm", "tfd_pacientes", "cns"),
    (
        "ix_tfd_pacientes_prontuario_trgm",
        "tfd_pacientes",
        "codigo_prontuario",
    ),
    (
        "ix_tfd_pacientes_cpf_digitos_trgm",
        "tfd_pacientes",
        "replace(replace(cpf, '.', ''), '-', '')",
    ),
    # Contas de usuário
    ("ix_usuarios_username_trgm", "usuarios", "username"),
    ("ix_usuarios_nome_trgm", "usuarios", "nome"),
    # Catálogo SIGTAP (procedimentos)
    ("ix_sigtap_procedimentos_desc_trgm", "sigtap_procedimentos", "descricao"),
    (
        "ix_sigtap_procedimentos_desc_norm_trgm",
        "sigtap_procedimentos",
        "sa_search_norm(descricao)",
    ),
    ("ix_sigtap_procedimentos_codigo_trgm", "sigtap_procedimentos", "codigo"),
    # Fila laboratorial (PSF)
    ("ix_lab_fila_psf_codigo_trgm", "lab_fila_psf", "codigo_solicitacao"),
    ("ix_lab_fila_psf_unidade_trgm", "lab_fila_psf", "unidade_psf"),
    ("ix_lab_fila_psf_medico_trgm", "lab_fila_psf", "medico_solicitante"),
    ("ix_lab_fila_psf_especialidade_trgm", "lab_fila_psf", "especialidade"),
    ("ix_lab_fila_psf_tipo_fila_trgm", "lab_fila_psf", "tipo_fila"),
    (
        "ix_lab_solic_mestre_codigo_trgm",
        "lab_solic_mestre",
        "codigo_solicitacao",
    ),
    # Fila TFD — filtros por especialidade/tipo/procedimento
    ("ix_tfd_exames_especialidade_trgm", "tfd_exames_fila", "especialidade"),
    ("ix_tfd_exames_tipo_fila_trgm", "tfd_exames_fila", "tipo_fila"),
    (
        "ix_tfd_exames_nome_esp_trgm",
        "tfd_exames_fila",
        "nome_especialidade",
    ),
    ("ix_tfd_exames_unidade_nome_trgm", "tfd_exames_fila", "unidade_nome"),
    ("ix_tfd_exames_procedimento_trgm", "tfd_exames_fila", "exame"),
)

_COLUNAS_USADAS: dict[str, tuple[str, ...]] = {
    "tfd_pacientes": (
        "nome",
        "cpf",
        "cns",
        "codigo_prontuario",
    ),
    "usuarios": ("username", "nome"),
    "sigtap_procedimentos": ("descricao", "codigo"),
    "lab_fila_psf": (
        "codigo_solicitacao",
        "unidade_psf",
        "medico_solicitante",
        "especialidade",
        "tipo_fila",
    ),
    "tfd_exames_fila": (
        "especialidade",
        "tipo_fila",
        "nome_especialidade",
        "unidade_nome",
        "exame",
    ),
    "lab_solic_mestre": ("codigo_solicitacao",),
}


def _habilitado() -> bool:
    return os.getenv("DB_TRGM_INDEXES_ENABLED", "true").strip().lower() in (
        "1",
        "true",
        "yes",
        "sim",
        "on",
    )


def _criar_funcao(conn) -> None:
    """Cria a função IMMUTABLE de normalização usada pelas consultas e índices."""
    row = conn.execute(
        text(
            "SELECT n.nspname FROM pg_extension e "
            "JOIN pg_namespace n ON n.oid = e.extnamespace "
            "WHERE e.extname = 'unaccent'"
        )
    ).first()
    if row and row[0]:
        schema = row[0]
        corpo = (
            f"SELECT lower({schema}.unaccent('{schema}.unaccent'::regdictionary, "
            "coalesce($1, '')))"
        )
    else:
        corpo = (
            "SELECT lower(translate(coalesce($1, ''), "
            f"'{_ACENTOS_DE}', '{_ACENTOS_PARA}'))"
        )

    conn.execute(
        text(
            "CREATE OR REPLACE FUNCTION sa_search_norm(text) RETURNS text "
            "LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $fn$ "
            f"{corpo} "
            "$fn$"
        )
    )


def garantir_indices_busca(engine) -> None:
    """Cria (idempotente) a extensão, a função e os índices GIN de trigram.

    Usa ``CREATE INDEX CONCURRENTLY`` para não bloquear escrita/leitura
    enquanto os índices são construídos. Deve ser chamado por **um** processo
    (o startup segura um advisory lock antes).
    """
    if getattr(engine.dialect, "name", "") != "postgresql" or not _habilitado():
        return

    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            try:
                # Savepoint: se unaccent não puder ser criada, a transação não aborta.
                with conn.begin_nested():
                    conn.execute(text("CREATE EXTENSION IF NOT EXISTS unaccent"))
            except Exception as exc_ext:
                logger.info(
                    "Extensão unaccent indisponível; usando normalização por translate: %s",
                    exc_ext,
                )
            _criar_funcao(conn)

            tabelas = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = current_schema()"
                    )
                )
            }
            colunas: dict[str, set[str]] = {}
            for tabela in tabelas:
                colunas[tabela] = {
                    row[0]
                    for row in conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = current_schema() AND table_name = :t"
                        ),
                        {"t": tabela},
                    )
                }
    except Exception as exc:
        logger.warning("Não foi possível preparar índices de busca: %s", exc)
        return

    # CONCURRENTLY não pode rodar dentro de transação.
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            existentes = {
                row[0]: bool(row[1])
                for row in conn.execute(
                    text(
                        "SELECT c.relname, i.indisvalid FROM pg_index i "
                        "JOIN pg_class c ON c.oid = i.indexrelid "
                        "JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = current_schema()"
                    )
                )
            }

            for nome, tabela, expressao in INDICES_TRGM:
                if tabela not in tabelas:
                    continue
                if not all(c in colunas.get(tabela, set()) for c in _COLUNAS_USADAS[tabela]):
                    continue
                if nome in existentes and not existentes[nome]:
                    # Build anterior interrompido deixou índice inválido.
                    try:
                        conn.execute(text(f"DROP INDEX CONCURRENTLY IF EXISTS {nome}"))
                    except Exception as exc_drop:
                        logger.warning("Falha ao remover índice inválido %s: %s", nome, exc_drop)
                        continue
                elif nome in existentes:
                    continue
                try:
                    conn.execute(
                        text(
                            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {nome} "
                            f"ON {tabela} USING gin ({expressao} gin_trgm_ops)"
                        )
                    )
                    logger.info("Índice de busca criado: %s", nome)
                except Exception as exc_idx:
                    logger.warning("Falha ao criar índice %s: %s", nome, exc_idx)
    except Exception as exc:
        logger.warning("Não foi possível criar índices de busca: %s", exc)
