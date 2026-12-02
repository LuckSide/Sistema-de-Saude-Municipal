import { useMemo } from "react";
import { CalendarPlus, CheckCircle2, Clock } from "lucide-react";
import type { AgendamentoProfissional } from "../services/api";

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

interface AgendaProfissionalCalendarioProps {
  visao: VisaoCalendario;
  qtdDias: number;
  dia: string;
  diasVisiveis: string[];
  agendamentos: AgendamentoProfissional[];
  onSelecionarDia: (iso: string) => void;
  onAgendarNoDia: (iso: string) => void;
  onSelecionarAgendamento: (a: AgendamentoProfissional) => void;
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
                    {itens.length > 0 && (
                      <span className="rounded-full bg-sus-900/10 px-1.5 py-0.5 text-[9px] font-bold text-sus-900">
                        {itens.length}
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => onAgendarNoDia(d)}
                      title={`Agendar em ${d.split("-").reverse().join("/")}`}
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
        const di = (new Date(`${d}T12:00:00`).getDay() + 6) % 7;
        const ehHoje = d === hojeISO();
        const selecionado = d === dia;

        return (
          <div
            key={d}
            className={`flex flex-col rounded-2xl border p-2.5 transition ${
              selecionado && visao === "semana"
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
              <div className="flex items-center gap-1">
                {ehHoje && (
                  <span className="rounded-full bg-teal/15 px-1.5 py-0.5 text-[9px] font-bold text-teal uppercase">
                    Hoje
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
                  title={`Agendar paciente em ${d.split("-").reverse().join("/")}`}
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
                return (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => onSelecionarAgendamento(a)}
                    className="group block w-full rounded-xl border border-sus-900/15 bg-white p-2.5 text-left transition-all hover:border-teal hover:shadow-md"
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
                      {temBpa ? (
                        <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-emerald-100 px-1.5 py-0.5 text-[9px] font-bold text-emerald-800">
                          <CheckCircle2 className="h-2.5 w-2.5" /> BPA #{a.producao_id}
                        </span>
                      ) : a.status === "agendado" && a.procedimento_codigo ? (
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
                  </button>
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
