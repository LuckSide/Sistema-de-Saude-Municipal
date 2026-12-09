"""Unifica códigos duplicados do catálogo TFD e consolida variantes locais.

Regras de segurança:
- Nunca apaga lançamentos/exames: referências por ID são redirecionadas para o
  código canônico e duplicatas são apenas desativadas (``ativo=False``).
- Só consolida linhas de ``tfd_procedimentos`` com o MESMO código e o MESMO tipo
  de fila. Códigos iguais em filas diferentes continuam existindo.
- Exames que existem na SIGTAP têm preferência; códigos locais (99...) sem
  correspondência oficial permanecem locais.
- Casos ambíguos (mesmo nome com códigos oficiais diferentes) NÃO são alterados
  automaticamente; saem no relatório para conferência manual.

Uso:
    python scripts/unificar_catalogo_tfd.py            # simulação
    python scripts/unificar_catalogo_tfd.py --apply    # grava
"""

from __future__ import annotations

import argparse
import unicodedata
from collections import defaultdict

from sqlalchemy import inspect, text
from sqlmodel import Session, select

from app.db.session import engine
from app.models.lab_exames import SigtapProcedimento
from app.models.tfd import ProcedimentoCatalogo

CA153_LOCAL = "9999900275"
CA125_OFICIAL = "0202031217"
DDIMERO_LEGADO = "9999900271"
DDIMERO_CANONICO = "9999999383"


def normalizar(valor: str | None) -> str:
    texto = unicodedata.normalize("NFKD", valor or "")
    texto = texto.encode("ascii", "ignore").decode("ascii").upper()
    return " ".join(texto.replace("-", " ").replace("/", " ").split())


def nome_sem_prefixo_codigo(nome: str | None, codigo: str | None) -> str:
    nome_norm = normalizar(nome)
    codigo_norm = normalizar(codigo)
    if codigo_norm and nome_norm.startswith(codigo_norm + " "):
        return nome_norm[len(codigo_norm) + 1 :]
    return nome_norm


def grupo_tem_nomes_conflitantes(linhas: list[ProcedimentoCatalogo], codigo: str) -> bool:
    """Detecta mesmo código/fila com descrições materialmente diferentes.

    Ex.: 0205020186 (USG transvaginal) também cadastrado como "US OBSTETRICA".
    Nesses casos não dá para escolher uma linha sem revisão humana.
    """
    import difflib

    nomes = [nome_sem_prefixo_codigo(r.nome, codigo) for r in linhas]
    for i, nome_a in enumerate(nomes):
        for nome_b in nomes[i + 1 :]:
            if not nome_a or not nome_b:
                continue
            if nome_a in nome_b or nome_b in nome_a:
                continue
            if len(nome_a.split()) < 2 or len(nome_b.split()) < 2:
                continue
            if difflib.SequenceMatcher(None, nome_a, nome_b).ratio() < 0.60:
                return True
    return False


def referencias_sigtap(db: Session) -> list[tuple[str, str]]:
    """Colunas com FK para sigtap_procedimentos.id (tabela, coluna)."""
    insp = inspect(engine)
    refs: list[tuple[str, str]] = []
    for tabela in insp.get_table_names():
        for fk in insp.get_foreign_keys(tabela):
            if fk.get("referred_table") != "sigtap_procedimentos":
                continue
            cols = fk.get("constrained_columns") or []
            if len(cols) == 1:
                refs.append((tabela, cols[0]))
    return refs


def score_canonico(row: ProcedimentoCatalogo, codigo: str) -> tuple:
    """Escolhe a melhor linha para permanecer ativa dentro de (código, fila)."""
    nome = (row.nome or "").strip()
    nome_norm = normalizar(nome)
    sem_prefixo_codigo = 0 if nome_norm.startswith(normalizar(codigo)) else 1
    # Nome específico é melhor que apenas "ULTRASSONOGRAFIA", por exemplo.
    especificidade = len(nome_norm.split())
    completude = sum(
        bool(v)
        for v in (
            row.fila_id,
            row.codigo_especialidade,
            row.nome_especialidade,
            row.codigo_curto,
        )
    )
    return (sem_prefixo_codigo, especificidade, len(nome_norm), completude, -(row.id or 0))


def enriquecer(canonico: ProcedimentoCatalogo, duplicata: ProcedimentoCatalogo) -> None:
    """Copia metadados úteis da duplicata sem sobrescrever o que já existe."""
    for campo in ("fila_id", "codigo_especialidade", "nome_especialidade", "codigo_curto"):
        if not getattr(canonico, campo) and getattr(duplicata, campo):
            setattr(canonico, campo, getattr(duplicata, campo))
    if not canonico.sem_codigo_especifico and duplicata.sem_codigo_especifico:
        canonico.sem_codigo_especifico = True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="grava as alterações")
    args = parser.parse_args()
    aplicar = bool(args.apply)

    with Session(engine) as db:
        ativos_antes = len(
            db.exec(select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.ativo == True)).all()  # noqa: E712
        )
        print(f"Catálogo TFD ativo antes: {ativos_antes}")
        print(f"Modo: {'APLICAR' if aplicar else 'SIMULAÇÃO (nada será gravado)'}")

        # ------------------------------------------------------------------
        # 1. CA 15-3: remover a linha rotulada CA 15-3 que usa o código de CA 125.
        # ------------------------------------------------------------------
        ca153_erradas = [
            r
            for r in db.exec(
                select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.ativo == True)  # noqa: E712
            ).all()
            if (r.codigo or "").strip() == CA125_OFICIAL
            and "CA 15 3" in normalizar(r.nome)
        ]
        for row in ca153_erradas:
            row.ativo = False
            db.add(row)
            print(
                f"[CA15-3] desativar id={row.id} codigo={row.codigo} nome={row.nome!r} "
                f"(codigo {CA125_OFICIAL} e CA 125, nao CA 15-3)"
            )
        if not ca153_erradas:
            print("[CA15-3] nenhuma linha divergente ativa (já corrigido)")

        # ------------------------------------------------------------------
        # 1b. USG obstétrica: código 0205020186 é USG transvaginal. A linha
        #     "US OBSTETRICA" com esse código é rótulo errado; o exame correto
        #     já existe em 0205020143 e não há lançamentos com o rótulo errado.
        # ------------------------------------------------------------------
        usg_obstetrica_errada = [
            r
            for r in db.exec(
                select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.ativo == True)  # noqa: E712
            ).all()
            if (r.codigo or "").strip() == "0205020186"
            and normalizar(r.nome) == "US OBSTETRICA"
        ]
        for row in usg_obstetrica_errada:
            row.ativo = False
            db.add(row)
            print(
                f"[USG] desativar id={row.id} codigo=0205020186 nome='US OBSTETRICA' "
                "(o correto é 0205020143, já ativo)"
            )
        if not usg_obstetrica_errada:
            print("[USG] nenhuma linha 'US OBSTETRICA' com 0205020186 (já corrigido)")

        # ------------------------------------------------------------------
        # 2. D-Dímero: unificar o legado 9999900271 no canônico 9999999383.
        # ------------------------------------------------------------------
        legado = db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.codigo == DDIMERO_LEGADO)
        ).first()
        canonico = db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.codigo == DDIMERO_CANONICO)
        ).first()

        if legado and canonico:
            refs = referencias_sigtap(db)
            total_refs = 0
            for tabela, coluna in refs:
                n = db.execute(
                    text(f"UPDATE {tabela} SET {coluna} = :canonico WHERE {coluna} = :legado"),
                    {"canonico": canonico.id, "legado": legado.id},
                ).rowcount
                if n:
                    total_refs += int(n)
                    print(f"[D-DIMERO] {tabela}.{coluna}: {n} referência(s) redirecionada(s)")

            # Linhas do catálogo TFD que usam o código legado.
            for row in db.exec(
                select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.codigo == DDIMERO_LEGADO)
            ).all():
                row.codigo = DDIMERO_CANONICO
                if "D DIMERO" in normalizar(row.nome):
                    row.nome = "D-DÍMERO"
                row.sem_codigo_especifico = True
                row.codigo_faturamento_sigtap = ""
                db.add(row)
                print(f"[D-DIMERO] catálogo id={row.id}: {DDIMERO_LEGADO} -> {DDIMERO_CANONICO}")

            # Nenhuma referência pode sobrar no código legado.
            restantes = {
                (tabela, coluna): db.execute(
                    text(f"SELECT COUNT(*) FROM {tabela} WHERE {coluna} = :legado"),
                    {"legado": legado.id},
                ).scalar()
                for tabela, coluna in refs
            }
            restantes = {k: v for k, v in restantes.items() if v}
            if restantes:
                raise RuntimeError(f"Abortado: ainda há referências ao D-Dímero legado: {restantes}")

            db.delete(legado)
            print(
                f"[D-DIMERO] remover procedimento legado id={legado.id} codigo={DDIMERO_LEGADO} "
                f"(referências redirecionadas: {total_refs})"
            )
        elif legado and not canonico:
            print("[D-DIMERO] canônico ausente; nada alterado")
        else:
            print("[D-DIMERO] já unificado ou legado ausente")

        # ------------------------------------------------------------------
        # 3. Preferir código oficial quando o MESMO exame existe na SIGTAP.
        #    Só promove com descrição exata, um único código oficial e zero
        #    lançamentos com o código local. Caso contrário vai para revisão.
        # ------------------------------------------------------------------
        oficiais_por_nome: dict[str, list[str]] = defaultdict(list)
        for proc in db.exec(select(SigtapProcedimento)).all():
            codigo = (proc.codigo or "").strip()
            if codigo and not codigo.startswith("99"):
                oficiais_por_nome[normalizar(proc.descricao)].append(codigo)

        promovidos = 0
        for row in db.exec(
            select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.ativo == True)  # noqa: E712
        ).all():
            codigo_local = (row.codigo or "").strip()
            if not codigo_local.startswith("99"):
                continue
            candidatos = sorted(
                {
                    c
                    for c in oficiais_por_nome.get(
                        nome_sem_prefixo_codigo(row.nome, codigo_local), []
                    )
                    if not c.startswith("99")
                }
            )
            if len(candidatos) != 1:
                continue
            codigo_oficial = candidatos[0]
            n_exames = db.execute(
                text("SELECT COUNT(*) FROM tfd_exames_fila WHERE codigo_procedimento = :c"),
                {"c": codigo_local},
            ).scalar()
            n_faturamento = db.execute(
                text("SELECT COUNT(*) FROM tfd_faturamento WHERE codigo_sigtap = :c"),
                {"c": codigo_local},
            ).scalar()
            if n_exames or n_faturamento:
                print(
                    f"[REVISAO] {codigo_local} -> {codigo_oficial}: existem "
                    f"{n_exames} exame(s) e {n_faturamento} faturamento(s) com o código local; "
                    "não promovido automaticamente"
                )
                continue

            existente = db.exec(
                select(ProcedimentoCatalogo).where(
                    ProcedimentoCatalogo.codigo == codigo_oficial,
                    ProcedimentoCatalogo.tipo_fila == row.tipo_fila,
                    ProcedimentoCatalogo.ativo == True,  # noqa: E712
                )
            ).first()
            if existente:
                row.ativo = False
                db.add(row)
                print(
                    f"[SIGTAP] desativar local id={row.id} {codigo_local} ({row.nome!r}) "
                    f"em favor do oficial já ativo id={existente.id} {codigo_oficial}"
                )
            else:
                row.codigo = codigo_oficial
                row.sem_codigo_especifico = False
                row.codigo_faturamento_sigtap = ""
                db.add(row)
                print(
                    f"[SIGTAP] promover id={row.id} {codigo_local} -> {codigo_oficial} "
                    f"({row.nome!r})"
                )
            promovidos += 1
        print(f"[SIGTAP] códigos locais promovidos/desativados em favor do oficial: {promovidos}")

        # ------------------------------------------------------------------
        # 4. Deduplicação segura do catálogo TFD por (código, tipo de fila).
        # ------------------------------------------------------------------
        ativos = db.exec(
            select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.ativo == True)  # noqa: E712
        ).all()
        grupos: dict[tuple[str, str], list[ProcedimentoCatalogo]] = defaultdict(list)
        for row in ativos:
            grupos[((row.codigo or "").strip(), (row.tipo_fila or "").strip().upper())].append(row)

        grupos_duplicados = {k: v for k, v in grupos.items() if len(v) > 1}
        desativadas = 0
        revisao_manual = 0
        for (codigo, tipo_fila), linhas in sorted(grupos_duplicados.items()):
            if grupo_tem_nomes_conflitantes(linhas, codigo):
                revisao_manual += 1
                print(
                    f"[REVISAO] {codigo} / {tipo_fila}: descrições divergentes; "
                    f"não unificar automaticamente -> {[(r.id, r.nome) for r in linhas]}"
                )
                continue
            linhas.sort(key=lambda r: score_canonico(r, codigo), reverse=True)
            canonica = linhas[0]
            for duplicata in linhas[1:]:
                enriquecer(canonica, duplicata)
                duplicata.ativo = False
                db.add(duplicata)
                desativadas += 1
                print(
                    f"[DEDUP] {codigo} / {tipo_fila}: desativar id={duplicata.id} "
                    f"({duplicata.nome!r}); manter id={canonica.id} ({canonica.nome!r})"
                )
            db.add(canonica)

        print(f"[DEDUP] grupos duplicados: {len(grupos_duplicados)} | linhas desativadas: {desativadas}")
        print(f"[DEDUP] grupos mantidos para revisão manual: {revisao_manual}")

        if aplicar:
            db.commit()
            print("Alterações gravadas.")
        else:
            db.rollback()
            print("Simulação concluída; nada foi gravado. Use --apply para aplicar.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
