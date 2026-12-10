import { useMemo } from "react";
import { CalendarPlus, CheckCircle2, Clock, TriangleAlert, UserCheck, X } from "lucide-react";
import type { AgendamentoProfissional, DisponibilidadeDia } from "../services/api";

export type VisaoCalendario = "mes" | "semana" | "dia";

const NOMES_DIA = ["SEG", "TER", "QUA", "QUI", "SEX", "SÁB", "DOM"];

const COR_STATUS: Record<string, string> = {
  agendado: "bg-blue-100 text-blue-800 border-blue-200",
  recepcionado: "bg-teal/15 text-teal border-teal/30",
  realizado: "bg-emerald-100 text-emerald-800 border-emerald-300",
  faltou: "bg-amber-100 text-amber-800 border-amber-300",
  cancelado: "bg-red-100 text-red-700 border-red-200",
};

const ROTULO_STATUS: Record<string, string> = {
  agendado: "Agendado",
  recepcionado: "Recepcionado",
  realizado: "Realizado",
  faltou: "Faltou",
  cancelado: "Cancelado",
};

export function hojeISO(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function somaDias(iso: string, n: number): string {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function fmtCurta(d: string): string {
  return `${d.slice(8, 10)}/${d.slice(5, 7)}`;
}

interface AgendaProfissionalCalendarioProps {
  visao: VisaoCalendario;
  qtdDias: number;
  dia: string;
  diasVisiveis: string[];
  agendamentos: AgendamentoProfissional[];
  onSelecionarDia: (iso: string) => void;
  onAgendarNoDia: (iso: string) => void;
  onSelecionarAgendamento: (a: AgendamentoProfissional) => void;
  onRecepcionar: (a: AgendamentoProfissional) => void;
  onCancelar: (a: AgendamentoProfissional) => void;
  disponibilidade?: Record<string, DisponibilidadeDia>;
  processandoId?: number | null;
}

export default function AgendaProfissionalCalendario({
  visao,
  qtdDias,
  dia,
  diasVisiveis,
  agendamentos,
  onSelecionarDia,
  onAgendarNoDia,
  onSelecionarAgendamento,
  onRecepcionar,
  onCancelar,
  disponibilidade,
  processandoId,
}: AgendaProfissionalCalendarioProps) {
  const porDia = useMemo(() => {
    const mapa = new Map<string, AgendamentoProfissional[]>();
    for (const a of agendamentos) {
      const d = (a.data || "").slice(0, 10);
      if (!d) continue;
      const arr = mapa.get(d);
      if (arr) arr.push(a);
      else mapa.set(d, [a]);
    }
    for (const arr of mapa.values()) {
      arr.sort((x, y) => (x.hora || "").localeCompare(y.hora || ""));
    }
    return mapa;
  }, [agendamentos]);

  if (visao === "mes") {
    return (
      <section className="overflow-x-auto pb-2">
        <div className="mb-1.5 grid min-w-[700px] grid-cols-7 gap-1.5">
          {NOMES_DIA.map((s) => (
            <p
              key={s}
              className="py-1 text-center font-display text-[11px] font-bold uppercase tracking-wide text-sus-900/60"
            >
              {s}
            </p>
          ))}
        </div>
        <div className="grid min-w-[700px] grid-cols-7 gap-1.5">
          {diasVisiveis.map((d) => {
            const itens = porDia.get(d) ?? [];
            const disp = disponibilidade?.[d];
            const qtdAgendados = itens.filter((e) => e.status === "agendado").length;
            const qtdRecepcionados = itens.filter(
              (e) => e.status === "recepcionado" || Boolean(e.producao_id),
            ).length;
            const qtdOutros = itens.filter(
              (e) => e.status === "faltou" || e.status === "cancelado",
            ).length;
            const ehHoje = d === hojeISO();
            const foraMes = d.slice(0, 7) !== dia.slice(0, 7);
            const selecionado = d === dia;
            const bloqueado = Boolean(disp?.feriado || disp?.bloqueado);

            return (
              <div
                key={d}
                className={`group min-h-[112px] rounded-xl border p-2 text-left transition flex flex-col justify-between ${
                  selecionado
                    ? "border-sus-900 ring-2 ring-sus-900/20 bg-sus-900/[0.02]"
                    : ehHoje
                    ? "border-teal bg-teal/5"
                    : "border-sus-900/10 bg-white hover:border-sus-900/25"
                } ${foraMes ? "opacity-45" : ""}`}
              >
                <div className="flex items-center justify-between w-full mb-1.5">
                  <button
                    type="button"
                    onClick={() => onSelecionarDia(d)}
                    className={`font-display text-xs font-extrabold hover:underline ${
                      ehHoje ? "text-teal" : "text-sus-950"
                    }`}
                  >
                    {d.slice(8, 10)}
                  </button>
                  <div className="flex items-center gap-1">
                    {bloqueado && (
                      <span
                        className="rounded bg-amber-100 px-1 py-0.5 text-[9px] font-bold text-amber-800"
                        title={disp?.feriado ? "Feriado" : "Dia bloqueado"}
                      >
                        <TriangleAlert className="h-2.5 w-2.5" />
                      </span>
                    )}
                    {disp && (
                      <span
                        className="rounded-full bg-teal/10 px-1.5 py-0.5 text-[9px] font-bold text-teal"
                        title="Vagas ocupadas / totais"
                      >
                        {disp.vagas_ocupadas}/{disp.vagas_totais}
                      </span>
                    )}
                    {itens.length > 0 && (
                      <span className="rounded-full bg-sus-900/10 px-1.5 py-0.5 text-[9px] font-bold text-sus-900">
                        {itens.length}
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => onAgendarNoDia(d)}
                      title={`Agendar em ${fmtCurta(d)}`}
                      className="rounded-md p-1 text-teal opacity-70 hover:bg-teal/15 hover:opacity-100 transition"
                    >
                      <CalendarPlus className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                {itens.length > 0 ? (
                  <button
                    type="button"
                    onClick={() => onSelecionarDia(d)}
                    className="space-y-1 w-full text-left"
                  >
                    {qtdAgendados > 0 && (
                      <div className="flex items-center justify-between rounded-md bg-blue-50 px-1.5 py-0.5 text-[10px] font-semibold text-blue-800">
                        <span>Agendados</span>
                        <span className="font-bold">{qtdAgendados}</span>
                      </div>
                    )}
                    {qtdRecepcionados > 0 && (
                      <div className="flex items-center justify-between rounded-md bg-teal/10 px-1.5 py-0.5 text-[10px] font-semibold text-teal">
                        <span>BPA / Atend.</span>
                        <span className="font-bold">{qtdRecepcionados}</span>
                      </div>
                    )}
                    {qtdOutros > 0 && (
                      <div className="flex items-center justify-between rounded-md bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                        <span>Falta/Canc.</span>
                        <span className="font-bold">{qtdOutros}</span>
                      </div>
                    )}
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => onAgendarNoDia(d)}
                    className="text-left text-[10px] text-ink/35 hover:text-teal transition"
                  >
                    + Agendar
                  </button>
                )}

                {disp && (
                  <p className="mt-1 text-right text-[9px] font-semibold text-ink/50">
                    {disp.vagas_ocupadas}/{disp.vagas_totais} vagas
                  </p>
                )}
              </div>
            );
          })}
        </div>
      </section>
    );
  }

  return (
    <section
      className={`grid gap-2.5 ${
        visao === "dia" || qtdDias === 1
          ? "grid-cols-1 max-w-2xl mx-auto"
          : qtdDias === 3
          ? "grid-cols-1 md:grid-cols-3"
          : qtdDias === 5
          ? "grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5"
          : "grid-cols-1 sm:grid-cols-2 md:grid-cols-4 lg:grid-cols-7"
      }`}
    >
      {diasVisiveis.map((d) => {
        const itens = porDia.get(d) ?? [];
        const disp = disponibilidade?.[d];
        const bloqueado = Boolean(disp?.feriado || disp?.bloqueado);
        const di = (new Date(`${d}T12:00:00`).getDay() + 6) % 7;
        const ehHoje = d === hojeISO();
        const selecionado = d === dia;

        return (
          <div
            key={d}
            className={`flex flex-col rounded-2xl border p-2.5 transition ${
              bloqueado
                ? "border-amber-200 bg-amber-50/50"
                : selecionado && visao === "semana"
                ? "border-sus-900 ring-2 ring-sus-900/20 bg-sus-900/[0.02] shadow-sm"
                : ehHoje
                ? "border-teal/60 bg-teal/5 hover:border-teal"
                : "border-sus-900/10 bg-white hover:border-sus-900/25"
            }`}
          >
            {/* Topo do dia */}
            <div className="mb-2 flex items-center justify-between gap-1.5 border-b border-sus-900/10 pb-1.5">
              <button
                type="button"
                onClick={() => onSelecionarDia(d)}
                className="min-w-0 text-left hover:opacity-80"
              >
                <span
                  className={`block text-[10px] font-bold uppercase tracking-wider leading-none ${
                    selecionado
                      ? "text-sus-900 font-extrabold"
                      : ehHoje
                      ? "text-teal-700"
                      : "text-ink/60"
                  }`}
                >
                  {NOMES_DIA[di]}
                </span>
                <span className="font-display text-sm font-extrabold text-sus-950 leading-tight">
                  {d.slice(8, 10)}/{d.slice(5, 7)}
                </span>
              </button>
              <div className="flex flex-wrap items-center justify-end gap-1">
                {ehHoje && (
                  <span className="rounded-full bg-teal/15 px-1.5 py-0.5 text-[9px] font-bold text-teal uppercase">
                    Hoje
                  </span>
                )}
                {bloqueado && (
                  <span
                    className="inline-flex items-center gap-0.5 rounded-full bg-amber-100 px-1.5 py-0.5 text-[9px] font-bold text-amber-800"
                    title={disp?.feriado ? "Feriado" : "Dia bloqueado"}
                  >
                    <TriangleAlert className="h-2.5 w-2.5" /> {disp?.feriado ? "Feriado" : "Bloqueado"}
                  </span>
                )}
                {disp && (
                  <span
                    className="rounded-full bg-teal/10 px-1.5 py-0.5 text-[9px] font-bold text-teal"
                    title="Vagas ocupadas / totais"
                  >
                    {disp.vagas_ocupadas}/{disp.vagas_totais}
                  </span>
                )}
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                    selecionado
                      ? "bg-sus-900 text-white"
                      : itens.length > 0
                      ? ehHoje
                        ? "bg-teal text-white"
                        : "bg-sus-900/10 text-sus-900"
                      : "bg-sand text-ink/40"
                  }`}
                >
                  {itens.length}
                </span>
                <button
                  type="button"
                  onClick={() => onAgendarNoDia(d)}
                  title={`Agendar paciente em ${fmtCurta(d)}`}
                  className="rounded-lg p-1 text-teal hover:bg-teal/15 transition"
                >
                  <CalendarPlus className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {/* Cards de Pacientes */}
            <div className="flex-1 space-y-2">
              {itens.map((a) => {
                const temBpa = Boolean(a.producao_id);
                const processando = processandoId === a.id;
                return (
                  <div
                    key={a.id}
                    role="button"
                    tabIndex={0}
                    onClick={() => onSelecionarAgendamento(a)}
                    onKeyDown={(e) => {
                      if (e.target !== e.currentTarget) return;
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelecionarAgendamento(a);
                      }
                    }}
                    className="group block w-full cursor-pointer rounded-xl border border-sus-900/15 bg-white p-2.5 text-left transition-all hover:border-teal hover:shadow-md focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal"
                  >
                    <div className="flex items-start justify-between gap-1.5">
                      <p className="flex items-center gap-1.5 min-w-0 text-xs font-bold text-sus-950">
                        <span className="shrink-0 font-mono text-xs font-bold text-sus-900">
                          {a.hora || "--:--"}
                        </span>
                        <span className="truncate font-bold group-hover:text-teal transition">
                          {a.paciente_nome}
                        </span>
                      </p>
                      {!temBpa && a.status === "agendado" && a.procedimento_codigo ? (
                        <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-teal/10 px-1.5 py-0.5 text-[9px] font-bold text-teal">
                          <Clock className="h-2.5 w-2.5" /> Pronto p/ BPA
                        </span>
                      ) : null}
                    </div>

                    <p
                      className="mt-1 truncate text-[11px] font-semibold text-ink/75"
                      title={a.procedimento_nome || a.procedimento_codigo}
                    >
                      {a.procedimento_codigo ? (
                        <>
                          <span className="font-mono text-sus-900">{a.procedimento_codigo}</span>
                          {a.procedimento_nome ? ` · ${a.procedimento_nome}` : ""}
                        </>
                      ) : (
                        "Procedimento não definido"
                      )}
                    </p>

                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-bold leading-none ${
                          COR_STATUS[a.status] ?? "bg-sus-900/10 text-sus-900 border-sus-900/15"
                        }`}
                      >
                        {ROTULO_STATUS[a.status] ?? a.status}
                      </span>
                      <span className="min-w-0 flex-1 truncate text-[10px] font-medium text-ink/60">
                        {a.medico_nome || "Profissional"}
                      </span>
                    </div>

                    {a.status === "agendado" && (
                      <div className="mt-2 flex flex-wrap items-center justify-end gap-1 border-t border-sus-900/10 pt-1.5">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            if (!processando) onRecepcionar(a);
                          }}
                          disabled={processando || temBpa}
                          title={temBpa ? "Atendimento já lançado no BPA" : "Recepcionar atendimento"}
                          aria-label={`Recepcionar ${a.paciente_nome}`}
                          className="inline-flex min-h-[28px] items-center gap-1 rounded-lg bg-teal/10 px-2 py-1 text-[10px] font-bold text-teal transition hover:bg-teal/20 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <UserCheck className="h-3.5 w-3.5" />
                          {processando ? "Processando…" : "Recepcionar"}
                        </button>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onCancelar(a);
                          }}
                          title="Cancelar atendimento"
                          aria-label={`Cancelar atendimento de ${a.paciente_nome}`}
                          className="inline-flex min-h-[28px] items-center gap-1 rounded-lg px-2 py-1 text-[10px] font-bold text-red-600 transition hover:bg-red-50"
                        >
                          <X className="h-3.5 w-3.5" /> Cancelar
                        </button>
                      </div>
                    )}

                    {temBpa && (
                      <p className="mt-1.5 inline-flex items-center gap-1 rounded bg-emerald-50 px-1.5 py-0.5 text-[9px] font-bold text-emerald-800">
                        <CheckCircle2 className="h-2.5 w-2.5" /> Recepcionado · Na Produção BPA
                      </p>
                    )}
                  </div>
                );
              })}

              {itens.length === 0 && (
                <button
                  type="button"
                  onClick={() => onAgendarNoDia(d)}
                  className="grid w-full place-items-center rounded-xl border border-dashed border-sus-900/15 py-6 text-center text-[11px] font-medium text-ink/40 hover:border-teal hover:text-teal transition"
                >
                  + Agendar neste dia
                </button>
              )}
            </div>
          </div>
        );
      })}
    </section>
  );
}
