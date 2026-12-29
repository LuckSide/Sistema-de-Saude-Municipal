import { useMemo, useState } from "react";
import { Check, Lock, Search, X } from "lucide-react";
import { cn } from "./ui/primitives";
import { normalizarBusca } from "../utils/busca";

export type ItemBuscaMultipla = {
  id: number;
  titulo: string;
  subtitulo?: string;
  /** Texto curto exibido no chip do selecionado (padrão: subtítulo). */
  subtituloChip?: string;
  /** Texto extra considerado na busca (além de título e subtítulo). */
  busca?: string;
};

function textoBusca(item: ItemBuscaMultipla): string {
  return normalizarBusca([item.titulo, item.subtitulo, item.busca].filter(Boolean).join(" "));
}

/**
 * Seleção múltipla genérica com busca digitável em tempo real, sem rolar uma
 * lista longa. Usada para médicos autorizados e tipos de marcação direta.
 *
 * `fixos` são ids sempre selecionados e não removíveis (ex.: médico padrão
 * da unidade); aparecem como chips travados e não alternam na lista.
 */
export default function BuscaMultipla({
  itens,
  selecionados,
  onChange,
  disponiveis,
  disabled = false,
  placeholder = "Buscar…",
  contagemLabel = "item(ns) selecionado(s)",
  fixos = [],
  vazioTexto = "Nenhum item encontrado",
  dicaBusca = "",
  fixoTitulo = "Item fixo (não removível)",
}: {
  itens: ItemBuscaMultipla[];
  selecionados: number[];
  onChange: (ids: number[]) => void;
  /** Subconjunto exibido na lista de busca (padrão: todos os itens). */
  disponiveis?: ItemBuscaMultipla[];
  disabled?: boolean;
  placeholder?: string;
  contagemLabel?: string;
  fixos?: number[];
  vazioTexto?: string;
  dicaBusca?: string;
  fixoTitulo?: string;
}) {
  const [busca, setBusca] = useState("");

  const listaDisponivel = useMemo(() => disponiveis ?? itens, [disponiveis, itens]);
  const selecionadosSet = useMemo(() => new Set(selecionados), [selecionados]);
  const fixosSet = useMemo(() => new Set(fixos), [fixos]);

  // Seleção efetiva: sempre inclui os fixos, sem duplicatas.
  const efetivosSet = useMemo(
    () => new Set([...selecionados, ...fixos]),
    [selecionados, fixos]
  );

  const filtrados = useMemo(() => {
    const termo = normalizarBusca(busca);
    if (!termo) return listaDisponivel;
    return listaDisponivel.filter((item) => textoBusca(item).includes(termo));
  }, [listaDisponivel, busca]);

  const escolhidos = useMemo(
    () => itens.filter((item) => efetivosSet.has(item.id)),
    [itens, efetivosSet]
  );

  const temRemovivel = useMemo(
    () => Array.from(efetivosSet).some((id) => !fixosSet.has(id)),
    [efetivosSet, fixosSet]
  );

  function alternar(id: number) {
    if (disabled) return;
    if (fixosSet.has(id)) return; // fixos nunca são removidos/alternados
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
          placeholder={placeholder}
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
            aria-label="Limpar busca"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>

      {escolhidos.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {escolhidos.map((item) => {
            const fixo = fixosSet.has(item.id);
            return (
              <span
                key={item.id}
                className="inline-flex max-w-full items-center gap-1 rounded-full border border-teal/25 bg-teal/10 px-2.5 py-1 text-left text-[11px] font-semibold text-sus-950"
              >
                {item.titulo}
                {item.subtituloChip ? (
                  <span className="font-normal text-ink/55">· {item.subtituloChip}</span>
                ) : null}
                {fixo && (
                  <span
                    className="text-sus-900/60"
                    title={fixoTitulo}
                    aria-label={fixoTitulo}
                  >
                    <Lock className="h-3 w-3" />
                  </span>
                )}
                {!disabled && !fixo && (
                  <button
                    type="button"
                    onClick={() => alternar(item.id)}
                    className="rounded-full p-0.5 text-sus-900/60 hover:bg-teal/20 hover:text-sus-950"
                    aria-label={`Remover ${item.titulo}`}
                  >
                    <X className="h-3 w-3" />
                  </button>
                )}
              </span>
            );
          })}
          {!disabled && temRemovivel && (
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
            {vazioTexto}
            {busca ? ` para “${busca}”` : ""}.
          </p>
        ) : (
          <ul className="divide-y divide-sus-900/5">
            {filtrados.map((item) => {
              const marcado = efetivosSet.has(item.id);
              const fixo = fixosSet.has(item.id);
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    onClick={() => alternar(item.id)}
                    disabled={disabled}
                    aria-pressed={marcado}
                    aria-disabled={fixo || undefined}
                    className={cn(
                      "flex w-full items-start gap-2.5 px-3 py-2.5 text-left transition",
                      marcado ? "bg-teal/5" : "hover:bg-sand/60",
                      fixo && "cursor-default",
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
                      <span
                        className="block whitespace-normal break-words text-sm font-semibold text-sus-950"
                        title={item.titulo}
                      >
                        {item.titulo}
                      </span>
                      <span className="block whitespace-normal break-words text-[11px] text-ink/55">
                        {item.subtitulo || "—"}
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
        {efetivosSet.size} {contagemLabel}.{dicaBusca ? ` ${dicaBusca}` : ""}
      </p>
    </div>
  );
}
