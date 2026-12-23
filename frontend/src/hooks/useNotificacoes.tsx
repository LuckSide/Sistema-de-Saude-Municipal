import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useAuth } from "./useAuth";
import {
  limparNotificacoes,
  marcarNotificacaoLida,
  marcarTodasNotificacoesLidas,
  resumoNotificacoes,
  type NotificacoesResumo,
} from "../services/api";

type NotificacoesCtx = {
  /** Contadores do sino (indicador vermelho e abas). */
  resumo: NotificacoesResumo;
  carregando: boolean;
  /** Incrementa a cada ação; o painel usa para recarregar as listas. */
  versao: number;
  painelAberto: boolean;
  abrirPainel: () => void;
  fecharPainel: () => void;
  recarregar: () => Promise<void>;
  marcarLida: (id: number) => Promise<void>;
  marcarTodasLidas: () => Promise<void>;
  limparCaixa: () => Promise<void>;
  /** Pode enviar mensagens (administrador do sistema). */
  podeEnviar: boolean;
};

const Ctx = createContext<NotificacoesCtx | null>(null);

const RESUMO_VAZIO: NotificacoesResumo = { nao_lidas: 0, caixa: 0, historico: 0 };

export function NotificacoesProvider({ children }: { children: ReactNode }) {
  const { user, can } = useAuth();
  const [resumo, setResumo] = useState<NotificacoesResumo>(RESUMO_VAZIO);
  const [carregando, setCarregando] = useState(false);
  const [versao, setVersao] = useState(0);
  const [painelAberto, setPainelAberto] = useState(false);
  const ativo = useRef(true);

  const podeEnviar = !!user && (user.is_superuser || can("admin_tickets") || can("usuarios"));

  const recarregar = useCallback(async () => {
    if (!user) {
      setResumo(RESUMO_VAZIO);
      return;
    }
    try {
      const r = await resumoNotificacoes();
      if (ativo.current) setResumo(r);
    } catch {
      /* sem rede: mantém o último contador conhecido */
    }
  }, [user]);

  useEffect(() => {
    ativo.current = true;
    return () => {
      ativo.current = false;
    };
  }, []);

  // Contador inicial e atualização periódica (o sino não precisa de websocket).
  useEffect(() => {
    if (!user) {
      setResumo(RESUMO_VAZIO);
      return;
    }
    setCarregando(true);
    recarregar().finally(() => setCarregando(false));
    const timer = window.setInterval(() => void recarregar(), 60_000);
    const aoVoltar = () => {
      if (document.visibilityState === "visible") void recarregar();
    };
    document.addEventListener("visibilitychange", aoVoltar);
    window.addEventListener("focus", aoVoltar);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", aoVoltar);
      window.removeEventListener("focus", aoVoltar);
    };
  }, [user?.id, recarregar]);

  const marcarLida = useCallback(
    async (id: number) => {
      await marcarNotificacaoLida(id);
      await recarregar();
      setVersao((v) => v + 1);
    },
    [recarregar]
  );

  const marcarTodasLidas = useCallback(async () => {
    const r = await marcarTodasNotificacoesLidas();
    setResumo(r);
    setVersao((v) => v + 1);
  }, []);

  const limparCaixa = useCallback(async () => {
    const r = await limparNotificacoes();
    setResumo(r);
    setVersao((v) => v + 1);
  }, []);

  const abrirPainel = useCallback(() => {
    setPainelAberto(true);
    void recarregar();
  }, [recarregar]);

  const fecharPainel = useCallback(() => setPainelAberto(false), []);

  const valor = useMemo<NotificacoesCtx>(
    () => ({
      resumo,
      carregando,
      versao,
      painelAberto,
      abrirPainel,
      fecharPainel,
      recarregar,
      marcarLida,
      marcarTodasLidas,
      limparCaixa,
      podeEnviar,
    }),
    [
      resumo,
      carregando,
      versao,
      painelAberto,
      abrirPainel,
      fecharPainel,
      recarregar,
      marcarLida,
      marcarTodasLidas,
      limparCaixa,
      podeEnviar,
    ]
  );

  return <Ctx.Provider value={valor}>{children}</Ctx.Provider>;
}

export function useNotificacoes(): NotificacoesCtx {
  const ctx = useContext(Ctx);
  if (!ctx) {
    throw new Error("useNotificacoes deve ser usado dentro de NotificacoesProvider");
  }
  return ctx;
}
