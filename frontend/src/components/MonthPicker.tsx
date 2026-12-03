import { useEffect, useRef, useState } from "react";
import { CalendarDays, ChevronLeft, ChevronRight, X } from "lucide-react";
import { cn } from "./ui/primitives";

const MESES = [
  "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
  "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
];

function currentLocalMonth(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export function shiftMonth(month: string, delta: number): string {
  const ref = month && /^\d{4}-\d{2}$/.test(month) ? month : currentLocalMonth();
  const [y, m] = ref.split("-").map(Number);
  if (!y || !m) return ref;
  const d = new Date(y, m - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export function mesLabel(month: string, placeholder = "Selecionar mês"): string {
  if (!month) return placeholder;
  const [y, m] = month.split("-").map(Number);
  if (!y || !m || !MESES[m - 1]) return month;
  return `${MESES[m - 1]} ${y}`;
}

export interface MonthPickerProps {
  value: string;
  onChange: (month: string) => void;
  size?: "sm" | "md";
  align?: "left" | "right";
  allowClear?: boolean;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
}

export default function MonthPicker({
  value,
  onChange,
  size = "md",
  align = "left",
  allowClear = false,
  placeholder = "Selecionar mês",
  disabled = false,
  className,
}: MonthPickerProps) {
  const [aberto, setAberto] = useState(false);
  const [anoVisao, setAnoVisao] = useState(() => Number(value.split("-")[0]) || new Date().getFullYear());
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setAnoVisao(Number(value.split("-")[0]) || new Date().getFullYear());
  }, [value]);

  useEffect(() => {
    if (!aberto) return;
    function fora(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setAberto(false);
    }
    function esc(e: KeyboardEvent) {
      if (e.key === "Escape") setAberto(false);
    }
    document.addEventListener("mousedown", fora);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", fora);
      document.removeEventListener("keydown", esc);
    };
  }, [aberto]);

  function escolher(mes: number) {
    onChange(`${anoVisao}-${String(mes).padStart(2, "0")}`);
    setAberto(false);
  }

  const [anoAtual, mesAtual] = (value || "").split("-").map(Number);
  const compact = size === "sm";
  const navBtn = cn(
    "flex items-center justify-center rounded-lg text-sus-950 transition hover:bg-sand active:scale-95 disabled:cursor-not-allowed disabled:opacity-40",
    compact ? "h-7 w-7" : "h-8 w-8"
  );

  return (
    <div ref={ref} className={cn("relative", className)}>
      <div
        className={cn(
          "flex items-center justify-between rounded-xl border border-sus-900/15 bg-white shadow-xs",
          compact ? "h-9 px-1" : "h-11 px-1.5"
        )}
      >
        <button
          type="button"
          disabled={disabled}
          onClick={() => onChange(shiftMonth(value, -1))}
          className={navBtn}
          title="Mês anterior"
          aria-label="Mês anterior"
        >
          <ChevronLeft className="h-4 w-4" />
        </button>
        <button
          type="button"
          disabled={disabled}
          onClick={() => setAberto((a) => !a)}
          className={cn(
            "flex items-center gap-1.5 rounded-lg font-display font-bold transition hover:bg-sand disabled:cursor-not-allowed disabled:opacity-50",
            compact ? "h-7 px-2 text-xs" : "h-8 px-2.5 text-sm",
            value ? "text-sus-950" : "text-ink/50"
          )}
          title="Escolher mês e ano"
          aria-expanded={aberto}
        >
          <CalendarDays className={cn("text-teal shrink-0", compact ? "h-3.5 w-3.5" : "h-4 w-4")} />
          <span className="whitespace-nowrap">{mesLabel(value, placeholder)}</span>
        </button>
        <div className="flex items-center">
          {allowClear && value && !disabled && (
            <button
              type="button"
              onClick={() => {
                onChange("");
                setAberto(false);
              }}
              className={cn(navBtn, "text-ink/45 hover:text-rose-600")}
              title="Limpar filtro de mês"
              aria-label="Limpar filtro de mês"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
          <button
            type="button"
            disabled={disabled}
            onClick={() => onChange(shiftMonth(value, 1))}
            className={navBtn}
            title="Próximo mês"
            aria-label="Próximo mês"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      </div>

      {aberto && (
        <div
          className={cn(
            "rise absolute top-full z-40 mt-2 min-w-[264px] rounded-2xl border border-sus-900/10 bg-white p-4 shadow-xl",
            align === "right" ? "right-0" : "left-0"
          )}
        >
          <div className="mb-3 flex items-center justify-between">
            <button
              type="button"
              onClick={() => setAnoVisao((a) => a - 1)}
              className={navBtn}
              title="Ano anterior"
              aria-label="Ano anterior"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <p className="font-display text-sm font-bold text-sus-950">{anoVisao}</p>
            <button
              type="button"
              onClick={() => setAnoVisao((a) => a + 1)}
              className={navBtn}
              title="Próximo ano"
              aria-label="Próximo ano"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
          <div className="grid grid-cols-3 gap-1.5">
            {MESES.map((nome, i) => {
              const ativo = anoVisao === anoAtual && i + 1 === mesAtual;
              return (
                <button
                  key={nome}
                  type="button"
                  onClick={() => escolher(i + 1)}
                  className={cn(
                    "rounded-xl px-2 py-2 font-body text-xs font-semibold transition active:scale-95",
                    ativo
                      ? "bg-sus-900 text-white shadow-card"
                      : "bg-white text-sus-950 hover:bg-sand"
                  )}
                >
                  {nome.slice(0, 3)}
                </button>
              );
            })}
          </div>
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              onClick={() => {
                onChange(currentLocalMonth());
                setAberto(false);
              }}
              className="flex-1 rounded-xl border border-sus-900/10 bg-white px-3 py-2 font-body text-xs font-bold text-sus-950 transition hover:bg-sand active:scale-[.99]"
            >
              Mês atual
            </button>
            {allowClear && value && (
              <button
                type="button"
                onClick={() => {
                  onChange("");
                  setAberto(false);
                }}
                className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 font-body text-xs font-bold text-rose-700 transition hover:bg-rose-100 active:scale-[.99]"
              >
                Limpar
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
