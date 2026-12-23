import { Bell } from "lucide-react";
import { useNotificacoes } from "../../hooks/useNotificacoes";

/** Sino do sistema com indicador vermelho quando há notificações não lidas. */
export default function SinoNotificacoes({ compacto = false }: { compacto?: boolean }) {
  const { resumo, abrirPainel, painelAberto } = useNotificacoes();
  const naoLidas = resumo.nao_lidas;

  return (
    <button
      type="button"
      onClick={abrirPainel}
      aria-label={
        naoLidas > 0
          ? `Notificações: ${naoLidas} não lida(s)`
          : "Notificações"
      }
      aria-haspopup="dialog"
      aria-expanded={painelAberto}
      title={naoLidas > 0 ? `${naoLidas} notificação(ões) não lida(s)` : "Notificações"}
      className={
        compacto
          ? "relative grid h-9 w-9 place-items-center rounded-lg text-white/70 transition hover:bg-white/10 hover:text-white"
          : "relative flex min-h-[36px] items-center justify-center rounded-lg bg-white/10 px-2 py-1.5 text-white/85 transition hover:bg-white/15 hover:text-white"
      }
    >
      <Bell className="h-4 w-4 shrink-0" />
      {naoLidas > 0 && (
        <span
          className="absolute -right-0.5 -top-0.5 grid min-h-[16px] min-w-[16px] place-items-center rounded-full bg-red-500 px-1 text-[9px] font-bold leading-none text-white ring-2 ring-sus-950"
          aria-hidden
        >
          {naoLidas > 99 ? "99+" : naoLidas}
        </span>
      )}
    </button>
  );
}
