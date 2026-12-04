"""Geradores criptograficamente aleatórios de identificadores do sistema.

Garante que prontuários (`PR-XXXXXX`) e números de solicitação/pedido
(`SL-XXXXXX`) sejam SEMPRE gerados com números aleatórios
(`secrets.randbelow`) verificados contra colisões no banco, nunca de forma
procedural/sequencial a partir do `id` ou `co_seq_cidadao_pec`.

Padrão único do sistema: `SL-XXXXXX` em fila, laboratório e exames de sangue.

Fallback de esgotamento: enquanto houver números de 6 dígitos livres, o código
é `SL-######`. Quando esse espaço praticamente acaba, o sistema passa a usar
letras mantendo o MESMO tamanho (6 caracteres), por exemplo `SL-A7K2Q9`.
Assim o código nunca cresce para 7/8 dígitos.
"""

import secrets
import string
from datetime import date
from typing import Any
from sqlalchemy import or_
from sqlmodel import Session, select

# 36 símbolos (0-9 + A-Z). O primeiro caractere do sufixo alfabético é sempre
# uma letra, o que o distingue visualmente do formato numérico.
_ALFABETO_ALNUM = string.digits + string.ascii_uppercase
_ALFABETO_LETRAS = string.ascii_uppercase


def _gerar_digitos_aleatorios(digitos: int = 6) -> str:
    """Gera string numérica aleatória criptograficamente segura (ex.: 6 dígitos -> 100000..999999)."""
    minimo = 10 ** (digitos - 1)
    alcance = 9 * minimo
    return str(minimo + secrets.randbelow(alcance))


def _sufixo_numerico() -> str:
    """Sufixo de 6 dígitos (espaço de 900.000 combinações)."""
    return _gerar_digitos_aleatorios(6)


def _sufixo_alfanumerico() -> str:
    """Sufixo de 6 caracteres começando por letra (ex.: ``A7K2Q9``).

    Mantém o código no mesmo tamanho do formato numérico; só é usado quando o
    espaço numérico de 6 dígitos está esgotado (ou praticamente esgotado).
    """
    return secrets.choice(_ALFABETO_LETRAS) + "".join(
        secrets.choice(_ALFABETO_ALNUM) for _ in range(5)
    )


def _gerar_codigo_curto(prefixo: str, disponivel, *, tentativas: int = 100) -> str:
    """Gera ``prefixo + sufixo de 6 caracteres`` único.

    Primeiro tenta apenas dígitos. Se não achar um número livre em
    ``tentativas`` sorteios (o que indica espaço numérico esgotado), passa a
    usar letras sem aumentar o tamanho do código.
    """
    for _ in range(tentativas):
        cod = f"{prefixo}{_sufixo_numerico()}"
        if disponivel(cod):
            return cod
    for _ in range(tentativas):
        cod = f"{prefixo}{_sufixo_alfanumerico()}"
        if disponivel(cod):
            return cod
    # Espaço alfanumérico é gigantesco (26 * 36^5); segue tentando para nunca
    # devolver um código repetido ou maior que o padrão.
    while True:
        cod = f"{prefixo}{_sufixo_alfanumerico()}"
        if disponivel(cod):
            return cod


def gerar_prontuario_aleatorio(
    db: Session | None = None,
    pac_id: int | None = None,
    usados: set[str] | None = None,
) -> str:
    """Gera um código de prontuário aleatório único no formato `PR-XXXXXX`.

    Nunca utiliza `id`, `pac_id`, `co_seq_cidadao_pec` ou sequência incremental.
    Quando `usados` (set em memória) ou `db` são fornecidos, garante unicidade.
    """
    _ = pac_id  # mantido apenas na assinatura por compatibilidade; nunca usado na geração

    def disponivel(cod: str) -> bool:
        if usados is not None and cod in usados:
            return False
        if db is not None:
            from app.models.tfd import Paciente

            if db.exec(select(Paciente.id).where(Paciente.codigo_prontuario == cod)).first():
                return False
        return True

    cod = _gerar_codigo_curto("PR-", disponivel)
    if usados is not None:
        usados.add(cod)
    return cod


def obter_prontuario_real(
    paciente: Any = None,
    pac_id: int | None = None,
    db: Session | None = None,
) -> str:
    """Retorna o código de prontuário persistido do paciente (ou gera e persiste um aleatório se vazio)."""
    if paciente is not None:
        cod_existente = (getattr(paciente, "codigo_prontuario", "") or "").strip()
        if cod_existente:
            return cod_existente
        novo = gerar_prontuario_aleatorio(db=db)
        if db is not None and getattr(paciente, "id", None):
            try:
                paciente.codigo_prontuario = novo
                db.add(paciente)
            except Exception:
                pass
        return novo

    if pac_id and db is not None:
        from app.models.tfd import Paciente
        p = db.get(Paciente, pac_id)
        if p:
            if (p.codigo_prontuario or "").strip():
                return p.codigo_prontuario.strip()
            novo = gerar_prontuario_aleatorio(db=db)
            p.codigo_prontuario = novo
            db.add(p)
            return novo

    return gerar_prontuario_aleatorio(db=db)


def gerar_exame_curto_aleatorio(
    db: Session | None = None,
    exame_id: int | None = None,
    usados: set[str] | None = None,
) -> str:
    """Gera código curto aleatório e imutável para solicitação no formato `SL-XXXXXX`."""
    _ = exame_id  # nunca deriva sequencialmente do ID

    def disponivel(cod: str) -> bool:
        if usados is not None and cod in usados:
            return False
        if db is not None:
            from app.models.tfd import ExameFila

            if db.exec(
                select(ExameFila.id).where(
                    or_(
                        ExameFila.codigo_curto == cod,
                        ExameFila.numero_pedido == cod,
                        ExameFila.codigo_legado == cod,
                    )
                )
            ).first():
                return False
        return True

    cod = _gerar_codigo_curto("SL-", disponivel)
    if usados is not None:
        usados.add(cod)
    return cod


def gerar_numero_pedido_aleatorio(
    db: Session | None = None,
    prefixo_ano_mes: bool = False,
    usados: set[str] | None = None,
) -> str:
    """Gera um número de solicitação/pedido aleatório no padrão único `SL-XXXXXX`.

    O padrão antigo com ano/mês (`SL-AAMM-XXXXXX`) foi descontinuado para que
    fila, laboratório e exames de sangue usem o MESMO formato curto, mais fácil
    de ditar/teclar no balcão. O parâmetro ``prefixo_ano_mes`` é aceito apenas
    por compatibilidade e não altera mais o formato.
    """
    _ = prefixo_ano_mes

    def disponivel(cod: str) -> bool:
        if usados is not None and cod in usados:
            return False
        if db is not None:
            from app.models.tfd import ExameFila

            if db.exec(
                select(ExameFila.id).where(
                    or_(
                        ExameFila.numero_pedido == cod,
                        ExameFila.codigo_curto == cod,
                        ExameFila.codigo_legado == cod,
                    )
                )
            ).first():
                return False
            try:
                from app.models.lab_fase6 import FilaPsf, SolicitacaoMestre

                if db.exec(
                    select(SolicitacaoMestre.id).where(
                        SolicitacaoMestre.codigo_solicitacao == cod
                    )
                ).first() or db.exec(
                    select(FilaPsf.id).where(FilaPsf.codigo_solicitacao == cod)
                ).first():
                    return False
            except Exception:
                pass
        return True

    cod = _gerar_codigo_curto("SL-", disponivel)
    if usados is not None:
        usados.add(cod)
    return cod


def gerar_protocolo_lab_aleatorio(
    data_agendada: date | None = None,
    mestre_id: int | None = None,
    db: Session | None = None,
    usados: set[str] | None = None,
) -> str:
    """Gera protocolo/número de solicitação laboratorial compacto (`SL-XXXXXX`) alinhado às demais filas."""
    _ = data_agendada, mestre_id  # nunca deriva sequencialmente do ID

    def disponivel(cod: str) -> bool:
        if usados is not None and cod in usados:
            return False
        if db is not None:
            try:
                from app.models.lab_fase6 import FilaPsf, SolicitacaoMestre

                if db.exec(
                    select(SolicitacaoMestre.id).where(
                        SolicitacaoMestre.codigo_solicitacao == cod
                    )
                ).first():
                    return False
                if db.exec(
                    select(FilaPsf.id).where(FilaPsf.codigo_solicitacao == cod)
                ).first():
                    return False
                from app.models.tfd import ExameFila

                if db.exec(
                    select(ExameFila.id).where(
                        or_(
                            ExameFila.codigo_curto == cod,
                            ExameFila.numero_pedido == cod,
                            ExameFila.codigo_legado == cod,
                        )
                    )
                ).first():
                    return False
            except Exception:
                pass
        return True

    cod = _gerar_codigo_curto("SL-", disponivel)
    if usados is not None:
        usados.add(cod)
    return cod
