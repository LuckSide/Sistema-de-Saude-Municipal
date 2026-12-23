import { useEffect, useState } from "react";
import { Bell, X } from "lucide-react";
import { useNotificacoes } from "../../hooks/useNotificacoes";
import { useAuth } from "../../hooks/useAuth";

/**
 * Aviso discreto ao entrar no sistema quando há notificações novas.
 * Aponta para o sino (abre o mesmo painel), pode ser fechado e não bloqueia a
 * navegação. Fechar dispensa o aviso pelo resto da sessão do navegador.
 */
export default function AvisoNotificacoes() {
  const { user } = useAuth();
  const { resumo, abrirPainel } = useNotificacoes();
  const [visivel, setVisivel] = useState(false);

  const chave = user?.id ? `guape:notif:aviso:${user.id}` : "";

  useEffect(() => {
    if (!user || !chave) {
      setVisivel(false);
      return;
    }
    if (resumo.nao_lidas <= 0) {
      setVisivel(false);
      return;
    }
    let dispensado = false;
    try {
      dispensado = sessionStorage.getItem(chave) === "1";
    } catch {
      dispensado = false;
    }
    setVisivel(!dispensado);
  }, [user?.id, chave, resumo.nao_lidas]);

  // Some sozinho depois de um tempo, sem gravar a dispensa: o aviso é só um
  // lembrete e o sino continua indicando as pendências.
  useEffect(() => {
    if (!visivel) return;
    const t = window.setTimeout(() => setVisivel(false), 20_000);
    return () => window.clearTimeout(t);
  }, [visivel]);

  function dispensar() {
    setVisivel(false);
    try {
      if (chave) sessionStorage.setItem(chave, "1");
    } catch {
      /* armazenamento indisponível: apenas esconde nesta tela */
    }
  }

  if (!visivel || resumo.nao_lidas <= 0) return null;

  return (
    <div className="fixed bottom-20 right-4 z-40 w-[min(92vw,320px)] print:hidden">
      <div className="rise flex items-start gap-2.5 rounded-2xl border border-sus-900/10 bg-white p-3 shadow-xl ring-1 ring-sus-950/5">
        <span className="relative mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-xl bg-teal/10 text-teal">
          <Bell className="h-4 w-4" />
          <span className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full bg-red-500 ring-2 ring-white" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-xs font-bold text-sus-950">
            {resumo.nao_lidas === 1
              ? "Você tem 1 notificação nova"
              : `Você tem ${resumo.nao_lidas} notificações novas`}
          </p>
          <p className="mt-0.5 text-[11px] leading-snug text-ink/65">
            Avisos de laudos, ajustes, chamados e mensagens da administração.
          </p>
          <button
            type="button"
            onClick={() => {
              abrirPainel();
              dispensar();
            }}
            className="mt-2 inline-flex items-center gap-1 rounded-lg bg-teal px-2.5 py-1 text-[11px] font-bold text-sus-950 transition hover:brightness-110"
          >
            <Bell className="h-3 w-3" />
            Abrir notificações
          </button>
        </div>
        <button
          type="button"
          onClick={dispensar}
          aria-label="Fechar aviso de notificações"
          className="rounded-lg p-1 text-ink/40 transition hover:bg-sand hover:text-ink/70"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}
