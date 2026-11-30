import { useMemo, useState } from "react";
import { Check, Search, X } from "lucide-react";
import { cn } from "./ui/primitives";
import type { Medico } from "../services/api";

function textoBusca(m: Medico): string {
  return [
    m.nome,
    m.crm,
    m.conselho_tipo,
    m.conselho_uf,
    m.especialidade,
    m.especialidades,
    m.cbo_codigo,
    m.cbo_descricao,
    m.cpf,
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

/**
 * Seleção múltipla de médicos com busca digitável em tempo real
 * (nome, CRM, especialidade, CBO e CPF), sem rolar uma lista longa.
 */
export default function BuscaMultiplaMedicos({
  medicos,
  selecionados,
  onChange,
  disabled = false,
}: {
  medicos: Medico[];
  selecionados: number[];
  onChange: (ids: number[]) => void;
  disabled?: boolean;
}) {
  const [busca, setBusca] = useState("");

  const ativos = useMemo(() => medicos.filter((m) => m.ativo), [medicos]);
  const selecionadosSet = useMemo(() => new Set(selecionados), [selecionados]);

  const filtrados = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    if (!termo) return ativos;
    return ativos.filter((m) => textoBusca(m).includes(termo));
  }, [ativos, busca]);

  const escolhidos = useMemo(
    () => medicos.filter((m) => selecionadosSet.has(m.id)),
    [medicos, selecionadosSet]
  );

  function alternar(id: number) {
    if (disabled) return;
    if (selecionadosSet.has(id)) {
      onChange(selecionados.filter((x) => x !== id));
    } else {
      onChange([...selecionados, id]);
    }
  }

  return (
    <div className="space-y-2">
      <div className="relative">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/45" />
        <input
          type="search"
          value={busca}
          disabled={disabled}
          onChange={(e) => setBusca(e.target.value)}
          placeholder="Buscar médico por nome, CRM ou especialidade…"
          className={cn(
            "h-11 w-full rounded-xl border border-sus-900/15 bg-white pl-9 pr-9 text-sm text-ink outline-none transition",
            "placeholder:text-ink/55 focus:border-sus-700 focus-visible:ring-2 focus-visible:ring-sus-700/20",
            disabled && "cursor-not-allowed bg-sand/30 opacity-60"
          )}
        />
        {busca && !disabled && (
          <button
            type="button"
            onClick={() => setBusca("")}
            className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-ink/45 hover:bg-sand hover:text-ink"
            aria-label="Limpar busca de médicos"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>

      {escolhidos.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {escolhidos.map((m) => (
            <span
              key={m.id}
              className="inline-flex items-center gap-1 rounded-full border border-teal/25 bg-teal/10 px-2.5 py-1 text-[11px] font-semibold text-sus-950"
            >
              {m.nome}
              {m.crm ? <span className="font-normal text-ink/55">· {m.crm}</span> : null}
              {!disabled && (
                <button
                  type="button"
                  onClick={() => alternar(m.id)}
                  className="rounded-full p-0.5 text-sus-900/60 hover:bg-teal/20 hover:text-sus-950"
                  aria-label={`Remover ${m.nome}`}
                >
                  <X className="h-3 w-3" />
                </button>
              )}
            </span>
          ))}
          {!disabled && (
            <button
              type="button"
              onClick={() => onChange([])}
              className="rounded-full px-2 py-1 text-[11px] font-semibold text-ink/55 hover:bg-sand hover:text-ink"
            >
              Limpar seleção
            </button>
          )}
        </div>
      )}

      <div className="max-h-52 overflow-y-auto rounded-xl border border-sus-900/10 bg-white">
        {filtrados.length === 0 ? (
          <p className="px-3 py-6 text-center text-xs text-ink/50">
            Nenhum médico encontrado para “{busca}”.
          </p>
        ) : (
          <ul className="divide-y divide-sus-900/5">
            {filtrados.map((m) => {
              const marcado = selecionadosSet.has(m.id);
              return (
                <li key={m.id}>
                  <button
                    type="button"
                    onClick={() => alternar(m.id)}
                    disabled={disabled}
                    aria-pressed={marcado}
                    className={cn(
                      "flex w-full items-start gap-2.5 px-3 py-2.5 text-left transition",
                      marcado ? "bg-teal/5" : "hover:bg-sand/60",
                      disabled && "cursor-not-allowed opacity-60"
                    )}
                  >
                    <span
                      className={cn(
                        "mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded border",
                        marcado
                          ? "border-teal bg-teal text-white"
                          : "border-sus-900/25 bg-white text-transparent"
                      )}
                    >
                      <Check className="h-3 w-3" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-semibold text-sus-950">
                        {m.nome}
                      </span>
                      <span className="block truncate text-[11px] text-ink/55">
                        {[m.crm ? `CRM ${m.crm}` : "", m.especialidade || m.cbo_descricao]
                          .filter(Boolean)
                          .join(" · ") || "Sem CRM/especialidade informados"}
                      </span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
      <p className="text-[11px] text-ink/55">
        {selecionados.length} médico(s) autorizado(s). A busca considera nome, CRM e especialidade.
      </p>
    </div>
  );
}
