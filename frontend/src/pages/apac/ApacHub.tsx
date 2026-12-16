import { useEffect, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { FileCheck, ReceiptText, Stethoscope } from "lucide-react";
import { useAuth } from "../../hooks/useAuth";
import ApacSolicitacao from "./ApacSolicitacao";
import ApacRegulacao from "./ApacRegulacao";
import ApacFaturamento from "./ApacFaturamento";

/**
 * Tela única de APAC / APAC-Mag.
 *
 * As três áreas (Laudos e Solicitações, Regulação e Autorização e
 * Faturamento APAC-Mag) vivem em uma só tela, com seletor no topo.
 * As permissões continuam as mesmas de antes (uma por área): só aparecem
 * as abas liberadas para o usuário, e o backend segue validando cada
 * endpoint. Rotas antigas (/apac/solicitacoes etc.) redirecionam para
 * /apac?aba=... em App.tsx.
 */
const ABAS = [
  {
    id: "solicitacoes",
    rotulo: "Laudos e Solicitações",
    tela: "apac_solicitacao",
    icone: FileCheck,
    componente: <ApacSolicitacao />,
  },
  {
    id: "regulacao",
    rotulo: "Regulação e Autorização",
    tela: "apac_regulacao",
    icone: Stethoscope,
    componente: <ApacRegulacao />,
  },
  {
    id: "faturamento",
    rotulo: "Faturamento APAC-Mag",
    tela: "apac_faturamento",
    icone: ReceiptText,
    componente: <ApacFaturamento />,
  },
] as const;

type AbaId = (typeof ABAS)[number]["id"];

export default function ApacHub() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();

  const abasLiberadas = useMemo(() => ABAS.filter((a) => can(a.tela)), [can]);

  const abaParam = params.get("aba") as AbaId | null;
  const abaAtiva =
    abasLiberadas.find((a) => a.id === abaParam) ?? abasLiberadas[0] ?? null;

  useEffect(() => {
    if (abaAtiva && abaParam !== abaAtiva.id) {
      const novo = new URLSearchParams(params);
      novo.set("aba", abaAtiva.id);
      setParams(novo, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [abaAtiva?.id]);

  if (!abaAtiva) {
    return (
      <div className="rounded-2xl border border-sus-900/10 bg-white p-8 text-center text-sm text-ink/70">
        Nenhuma área da APAC liberada para o seu usuário. Solicite acesso ao administrador
        (Laudos e Solicitações, Regulação ou Faturamento APAC-Mag).
      </div>
    );
  }

  return (
    <div className="w-full space-y-4">
      {/* Seletor superior: única entrada de menu para APAC/APAC-Mag */}
      <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-sus-900/10 bg-white p-3 shadow-xs">
        <span className="text-[11px] font-bold uppercase tracking-wide text-ink/60">
          Área APAC
        </span>
        <div className="inline-flex flex-wrap rounded-xl border border-sus-900/15 bg-sand/50 p-1">
          {abasLiberadas.map((aba) => {
            const Icone = aba.icone;
            const ativa = aba.id === abaAtiva.id;
            return (
              <button
                key={aba.id}
                type="button"
                onClick={() => {
                  const novo = new URLSearchParams(params);
                  novo.set("aba", aba.id);
                  setParams(novo, { replace: true });
                }}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                  ativa
                    ? "bg-sus-900 text-white shadow-xs"
                    : "text-sus-900 hover:bg-white"
                }`}
                aria-pressed={ativa}
              >
                <Icone className="h-3.5 w-3.5" />
                {aba.rotulo}
              </button>
            );
          })}
        </div>
        <span className="text-[11px] text-ink/50">
          APAC ainda não está em uso — tudo fica nesta tela, sem ocupar espaço no menu.
        </span>
      </div>

      {abaAtiva.componente}
    </div>
  );
}
