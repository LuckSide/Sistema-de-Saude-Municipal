import { AlertTriangle, CheckCircle2, UserMinus } from "lucide-react";

export type SituacaoPacienteValor = "ativo" | "obito" | "mudanca_municipio" | "mudanca_territorio" | "inativo";

export function normalizarSituacao(situacao?: string | null): SituacaoPacienteValor {
  const s = (situacao || "ativo").trim().toLowerCase();
  if (s === "obito" || s === "óbito") return "obito";
  if (s === "mudanca_municipio" || s === "mudança de município") return "mudanca_municipio";
  if (s === "mudanca_territorio" || s === "mudança de território") return "mudanca_territorio";
  if (s === "inativo" || s === "inativa") return "inativo";
  return "ativo";
}

export function situacaoRotulo(situacao?: string | null): string {
  const s = normalizarSituacao(situacao);
  if (s === "obito") return "Óbito";
  if (s === "mudanca_municipio") return "Mudou de município";
  if (s === "mudanca_territorio") return "Mudou de território";
  if (s === "inativo") return "Inativo";
  return "Ativo";
}

export function situacaoDescricao(
  situacao?: string | null,
  dataObito?: string | null,
  motivo?: string | null,
): string {
  const s = normalizarSituacao(situacao);
  const dataFmt = dataObito
    ? dataObito.slice(0, 10).split("-").reverse().join("/")
    : "";
  if (s === "obito") return dataFmt ? `Óbito registrado em ${dataFmt}` : "Óbito registrado";
  if (s === "mudanca_municipio") return (motivo || "").trim() || "Paciente mudou de município";
  if (s === "mudanca_territorio")
    return (motivo || "").trim() || "Saída de território da equipe registrada no PEC (pedidos mantidos)";
  if (s === "inativo") return (motivo || "").trim() || "Cadastro inativo";
  return "Cadastro ativo, apto a receber novos pedidos e agendamentos";
}

const ESTILOS: Record<SituacaoPacienteValor, { classe: string; Icone: typeof CheckCircle2 }> = {
  ativo: {
    classe: "bg-emerald-100 text-emerald-800 border border-emerald-200",
    Icone: CheckCircle2,
  },
  obito: {
    classe: "bg-red-600 text-white border border-red-700",
    Icone: AlertTriangle,
  },
  mudanca_territorio: {
    classe: "bg-sky-100 text-sky-800 border border-sky-300",
    Icone: AlertTriangle,
  },
  mudanca_municipio: {
    classe: "bg-amber-500 text-white border border-amber-600",
    Icone: AlertTriangle,
  },
  inativo: {
    classe: "bg-slate-200 text-slate-800 border border-slate-300",
    Icone: UserMinus,
  },
};

export default function SituacaoPacienteBadge({
  situacao,
  className = "",
  comIcone = true,
}: {
  situacao?: string | null;
  className?: string;
  comIcone?: boolean;
}) {
  const s = normalizarSituacao(situacao);
  const { classe, Icone } = ESTILOS[s];
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wide ${classe} ${className}`}
    >
      {comIcone && <Icone className="h-3 w-3" />}
      {situacaoRotulo(situacao)}
    </span>
  );
}
