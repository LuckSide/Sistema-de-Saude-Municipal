import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  EyeOff,
  ListPlus,
  RotateCcw,
  Search,
  Trash2,
} from "lucide-react";
import {
  tfdExamesObrigatorios,
  tfdMarcarExameObrigatorio,
  tfdRemoverExameObrigatorio,
  tfdVincularExameObrigatorio,
  msgErro,
  type CandidatoObrigatorio,
  type ExameObrigatorioItem,
  type ExameObrigatorioStatus,
  type ExamesObrigatorios as ResumoObrigatorios,
} from "../../services/api";
import { normalizarBusca } from "../../utils/busca";

/** Rótulo do status do pedido complementar na sua própria fila. */
export function rotuloStatusPedidoObrigatorio(status?: string): string {
  switch ((status || "").trim().toLowerCase()) {
    case "aguardando":
      return "Na fila de espera";
    case "agendado":
      return "Agendado";
    case "recepcionado":
      return "Recepcionado";
    case "realizado":
      return "Realizado (aguardando resultado)";
    case "cancelado":
      return "Cancelado";
    default:
      return status || "—";
  }
}

const ROTULO_EFETIVO: Record<ExameObrigatorioStatus, string> = {
  pendente: "Pendente — falta concluir",
  realizado: "Realizado",
  ignorado: "Ignorado (dispensado)",
};

function chipEfetivo(ef: ExameObrigatorioStatus) {
  if (ef === "realizado")
    return "inline-flex items-center gap-1 rounded-full bg-emerald-100 border border-emerald-300 px-2 py-0.5 text-[11px] font-bold text-emerald-900";
  if (ef === "ignorado")
    return "inline-flex items-center gap-1 rounded-full bg-slate-100 border border-slate-300 px-2 py-0.5 text-[11px] font-bold text-slate-700";
  return "inline-flex items-center gap-1 rounded-full bg-amber-100 border border-amber-300 px-2 py-0.5 text-[11px] font-bold text-amber-950";
}

function nomeLimpoLocal(exame: string): string {
  const s = (exame || "").trim();
  const m = s.match(/^[0-9.\-]{4,}\s*-\s*(.+)$/);
  return (m ? m[1] : s).trim() || s;
}

function fmtData(s?: string | null): string {
  if (!s) return "—";
  const base = s.slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(base)) return base;
  return base.split("-").reverse().join("/");
}

type Props = {
  /** Pedido principal (o que está sendo editado/detalhado). */
  exameId: number;
  /** Chamado após vincular/marcar/remover, p/ a tela-mãe recarregar a fila. */
  onAlterou?: () => void;
  /** Título da seção (a tela de edição numera as seções). */
  titulo?: string;
};

/**
 * Seção "Exames complementares obrigatórios" de um pedido da fila:
 * lista os complementares já vinculados (com marcação realizado/ignorado),
 * permite vincular outros pedidos do mesmo paciente que estão nas filas
 * ou aguardando resultado, e avisa quando o agendamento está travado.
 */
export default function ExamesObrigatorios({ exameId, onAlterou, titulo }: Props) {
  const [dados, setDados] = useState<ResumoObrigatorios | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState("");
  const [busca, setBusca] = useState("");
  const [ocupado, setOcupado] = useState<string | null>(null);
  const [obsEdit, setObsEdit] = useState<Record<number, string>>({});

  async function carregar() {
    setCarregando(true);
    try {
      const r = await tfdExamesObrigatorios(exameId);
      setDados(r);
      setErro("");
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao carregar exames obrigatórios."));
    } finally {
      setCarregando(false);
    }
  }

  useEffect(() => {
    void carregar();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exameId]);

  const candidatosFiltrados = useMemo(() => {
    const lista = dados?.candidatos ?? [];
    const q = normalizarBusca(busca.trim());
    if (!q) return lista;
    return lista.filter((c) =>
      normalizarBusca(`${c.exame} ${c.numero_pedido || ""} ${c.tipo_fila || ""} ${c.especialidade || ""} ${c.codigo_procedimento || ""}`.toLowerCase()).includes(q)
    );
  }, [dados, busca]);

  async function aplicar(
    chave: string,
    acao: () => Promise<ResumoObrigatorios>
  ) {
    setOcupado(chave);
    setErro("");
    try {
      const r = await acao();
      setDados(r);
      setObsEdit({});
      onAlterou?.();
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao atualizar exame obrigatório."));
    } finally {
      setOcupado(null);
    }
  }

  const vincular = (c: CandidatoObrigatorio) =>
    aplicar(`add-${c.id}`, () => tfdVincularExameObrigatorio(exameId, c.id));

  const marcar = (item: ExameObrigatorioItem, status: ExameObrigatorioStatus) =>
    aplicar(`item-${item.id}`, () =>
      tfdMarcarExameObrigatorio(exameId, item.id, { status, observacao: obsEdit[item.id] ?? item.observacao ?? null })
    );

  const remover = (item: ExameObrigatorioItem) =>
    aplicar(`rm-${item.id}`, () => tfdRemoverExameObrigatorio(exameId, item.id));

  if (carregando && !dados) {
    return (
      <section className="rounded-2xl border border-sus-900/10 p-4">
        <p className="flex items-center gap-2 text-sm text-ink/60">
          <span className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-teal border-t-transparent" />
          Carregando exames complementares obrigatórios…
        </p>
      </section>
    );
  }

  const pendentes = dados?.obrigatorios_pendentes ?? 0;
  const podeAgendar = dados?.pode_agendar ?? true;

  return (
    <section className="rounded-2xl border border-sus-900/10 p-4">
      <div className="mb-3 flex flex-wrap items-center gap-2 border-b border-sus-900/10 pb-2.5">
        <ClipboardCheck className="h-4 w-4 text-teal" />
        <h4 className="font-display text-sm font-bold text-sus-950">
          {titulo || "Exames complementares obrigatórios"}
        </h4>
        {dados && dados.obrigatorios_total > 0 && (
          <span className="text-[11px] font-semibold text-ink/50">
            {dados.obrigatorios_realizados + dados.obrigatorios_ignorados} de{" "}
            {dados.obrigatorios_total} concluído(s)
          </span>
        )}
      </div>

      <p className="text-xs text-ink/60">
        Vincule outros pedidos deste paciente (na fila ou aguardando resultado)
        que precisam ser concluídos antes desta consulta/exame poder ser
        agendado. Enquanto algum estiver pendente, o agendamento fica travado.
      </p>

      {erro && (
        <p className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-800">
          {erro}
        </p>
      )}

      {/* Itens já vinculados */}
      {dados && dados.itens.length > 0 ? (
        <ul className="mt-3 space-y-2">
          {dados.itens.map((it) => {
            const ocupadoItem = ocupado === `item-${it.id}` || ocupado === `rm-${it.id}`;
            return (
              <li
                key={it.id}
                className="rounded-xl border border-sus-900/10 bg-white p-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-sm font-bold text-sus-950">
                      {nomeLimpoLocal(it.exame)}
                      {it.numero_pedido ? (
                        <span className="ml-2 rounded bg-sus-900/10 px-1.5 py-0.5 font-mono text-[11px] font-bold text-sus-900">
                          {it.numero_pedido}
                        </span>
                      ) : null}
                    </p>
                    <p className="mt-0.5 text-[11px] text-ink/60">
                      Pedido: {rotuloStatusPedidoObrigatorio(it.status_pedido)}
                      {it.data_agendada ? ` · agendado p/ ${fmtData(it.data_agendada)}` : ""}
                      {it.tipo_fila ? ` · ${it.tipo_fila}` : ""}
                    </p>
                  </div>
                  <span className={chipEfetivo(it.status_efetivo)}>
                    {it.status_efetivo === "pendente" ? (
                      <AlertTriangle className="h-3 w-3" />
                    ) : (
                      <CheckCircle2 className="h-3 w-3" />
                    )}
                    {ROTULO_EFETIVO[it.status_efetivo]}
                  </span>
                </div>

                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    value={obsEdit[it.id] ?? it.observacao ?? ""}
                    onChange={(e) => setObsEdit((m) => ({ ...m, [it.id]: e.target.value }))}
                    onBlur={() => {
                      const v = obsEdit[it.id];
                      if (v !== undefined && v !== (it.observacao || "")) void marcar(it, it.status_item);
                    }}
                    maxLength={500}
                    placeholder="Observação (ex.: laudo já anexado, exame feito fora da rede)…"
                    className="min-w-[220px] flex-1 rounded-lg border border-sus-900/15 bg-white px-2.5 py-1.5 text-xs outline-none focus:border-teal"
                  />
                  {it.status_item !== "realizado" && (
                    <button
                      type="button"
                      disabled={ocupadoItem}
                      onClick={() => void marcar(it, "realizado")}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1.5 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" /> Marcar realizado
                    </button>
                  )}
                  {it.status_item !== "ignorado" && (
                    <button
                      type="button"
                      disabled={ocupadoItem}
                      onClick={() => void marcar(it, "ignorado")}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                    >
                      <EyeOff className="h-3.5 w-3.5" /> Ignorar
                    </button>
                  )}
                  {it.status_item !== "pendente" && (
                    <button
                      type="button"
                      disabled={ocupadoItem}
                      onClick={() => void marcar(it, "pendente")}
                      className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-xs font-bold text-amber-900 hover:bg-amber-100 disabled:opacity-50"
                    >
                      <RotateCcw className="h-3.5 w-3.5" /> Voltar a pendente
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={ocupadoItem}
                    onClick={() => void remover(it)}
                    title="Desvincular (não exclui o pedido complementar)"
                    className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-white px-2.5 py-1.5 text-xs font-bold text-red-700 hover:bg-red-50 disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" /> Remover
                  </button>
                </div>
                {(it.atualizado_por || it.criado_por) && (
                  <p className="mt-1.5 text-[10px] text-ink/45">
                    {it.atualizado_em
                      ? `Última marcação por ${it.atualizado_por} em ${fmtData(it.atualizado_em)}`
                      : `Adicionado por ${it.criado_por}`}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="mt-3 rounded-xl bg-sand/50 px-3 py-2 text-xs text-ink/60">
          Nenhum exame complementar vinculado. Este pedido pode ser agendado
          normalmente — vincule abaixo apenas se a consulta depender de outro
          exame/pedido do paciente.
        </p>
      )}

      {/* Aviso de trava / liberação */}
      {dados && dados.obrigatorios_total > 0 && (
        podeAgendar ? (
          <p className="mt-3 flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-900">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
            Todos os exames obrigatórios foram concluídos ou ignorados — este
            pedido já pode ser agendado.
          </p>
        ) : (
          <p className="mt-3 flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-950">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
            {pendentes} exame(s) complementar(es) obrigatório(s) ainda não
            concluído(s) — o agendamento deste pedido está bloqueado até
            marcar como realizado ou ignorar.
          </p>
        )
      )}

      {/* Candidatos: outros pedidos do paciente */}
      <div className="mt-4 border-t border-sus-900/10 pt-3">
        <p className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-sus-900/70">
          <ListPlus className="h-4 w-4 text-teal" />
          Outros pedidos deste paciente
        </p>
        <div className="relative mt-2">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/40" />
          <input
            type="text"
            value={busca}
            onChange={(e) => setBusca(e.target.value)}
            placeholder="Filtrar por nome do exame, nº do pedido, tipo de fila…"
            className="h-10 w-full rounded-xl border border-sus-900/15 bg-white pl-9 pr-3 text-sm outline-none focus:border-teal"
          />
        </div>
        {dados && dados.candidatos.length === 0 ? (
          <p className="mt-2 text-xs text-ink/55">
            Nenhum outro pedido deste paciente está na fila ou aguardando
            resultado no momento.
          </p>
        ) : (
          <ul className="mt-2 max-h-64 space-y-1.5 overflow-y-auto pr-1">
            {candidatosFiltrados.map((c) => (
              <li
                key={c.id}
                className="flex items-center justify-between gap-2 rounded-xl border border-sus-900/10 bg-white px-3 py-2"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-sus-950">
                    {nomeLimpoLocal(c.exame)}
                    {c.numero_pedido ? (
                      <span className="ml-2 rounded bg-sus-900/10 px-1.5 py-0.5 font-mono text-[11px] font-bold text-sus-900">
                        {c.numero_pedido}
                      </span>
                    ) : null}
                  </p>
                  <p className="text-[11px] text-ink/60">
                    {rotuloStatusPedidoObrigatorio(c.status)}
                    {c.data_pedido ? ` · pedido ${fmtData(c.data_pedido)}` : ""}
                    {c.tipo_fila ? ` · ${c.tipo_fila}` : ""}
                    {c.especialidade ? ` · ${c.especialidade}` : ""}
                  </p>
                </div>
                {c.ja_adicionado || c.obrigatorio_item_id ? (
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-sus-900/10 px-2.5 py-1.5 text-xs font-bold text-sus-900">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Adicionado
                  </span>
                ) : (
                  <button
                    type="button"
                    disabled={ocupado === `add-${c.id}`}
                    onClick={() => void vincular(c)}
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-teal px-2.5 py-1.5 text-xs font-bold text-white hover:brightness-110 disabled:opacity-50"
                  >
                    <ListPlus className="h-3.5 w-3.5" />
                    {ocupado === `add-${c.id}` ? "Adicionando…" : "Adicionar"}
                  </button>
                )}
              </li>
            ))}
            {candidatosFiltrados.length === 0 && dados && dados.candidatos.length > 0 && (
              <li className="px-1 py-2 text-xs text-ink/55">
                Nenhum pedido corresponde à busca.
              </li>
            )}
          </ul>
        )}
      </div>
    </section>
  );
}
