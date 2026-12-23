import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { definirTokenMemoria, fetchMe, login as apiLogin, type Usuario } from "../services/api";
import { acoesEfetivas, concedida, type Acao } from "../permissoes";

type AuthCtx = {
  user: Usuario | null;
  loading: boolean;
  login: (u: string, p: string) => Promise<Usuario>;
  logout: () => void;
  refreshMe: () => Promise<Usuario>;
  can: (tela: string) => boolean;
  /** Perfil Médico: tela tfd_medico explícita (exclusiva) ou superuser. */
  isMedico: boolean;
  /** Perfil de lançamento restrito (sem urgente/agendamento direto). */
  isLancamentoRestrito: boolean;
  /** Perfil Central TFD (pode escolher qualquer unidade e data). */
  isTfdCentral: boolean;
  /** Perfil PSF (restrito à sua unidade e data de hoje). */
  isPsf: boolean;
  /** Usuário PSF com trava explícita para lançar somente na(s) própria(s) unidade(s) autorizada(s). */
  isBloqueadoPsfUnidadeMedico: boolean;
  /** IDs das unidades/PSFs autorizados para o usuário quando travado por PSF. */
  unidadesPermitidasIds: number[];
  /** Usuário com trava explícita para lançar somente com médicos autorizados na conta. */
  isRestritoMedicosEspecificos: boolean;
  /** Trava de lançamentos retroativos (data < hoje), salvo flag ou superuser. */
  retroativoBloqueado: boolean;
  /** Permissão para alterar os dados de viagens em datas passadas (motorista, veículo, status). */
  podeEditarPassadas: boolean;
  /** Permissão exclusiva para alterar passageiros/excluir viagens já ocorridas. */
  podeAlterarPassageirosPassadas: boolean;
  /** Pode alterar prioridade/justificativa deste pedido (superuser ou médico envolvido). */
  podeAlterarPrioridade: (medicoIdDoPedido?: number | null) => boolean;
  precisaTrocarSenha: boolean;
};

const Ctx = createContext<AuthCtx | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Usuario | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const token = localStorage.getItem("guape:token");
    if (!token) {
      setLoading(false);
      return;
    }
    definirTokenMemoria(token);
    fetchMe()
      .then(setUser)
      .catch(() => definirTokenMemoria(null))
      .finally(() => setLoading(false));
  }, []);

  const login = useCallback(async (u: string, p: string) => {
    const { token, must_change_password } = await apiLogin(u, p);
    definirTokenMemoria(token);
    const me = await fetchMe();
    const usuario = { ...me, must_change_password: me.must_change_password || must_change_password };
    setUser(usuario);
    // Devolve o usuário para a tela de login navegar sem um /me extra.
    return usuario;
  }, []);

  const refreshMe = useCallback(async () => {
    const me = await fetchMe();
    setUser(me);
    return me;
  }, []);

  const logout = useCallback(() => {
    // O aviso de notificações deve reaparecer no próximo login deste usuário.
    try {
      for (const chave of Object.keys(sessionStorage)) {
        if (chave.startsWith("guape:notif:aviso:")) sessionStorage.removeItem(chave);
      }
    } catch {
      /* armazenamento indisponível */
    }
    definirTokenMemoria(null);
    setUser(null);
    window.location.href = "/login";
  }, []);

  const can = useCallback(
    (tela: string) => {
      if (!user) return false;
      if (user.is_superuser) return true;
      return concedida(user.telas, tela);
    },
    [user]
  );

  const precisaTrocarSenha = !!user?.must_change_password;

  const isMedico = !!user && (user.is_superuser || concedida(user.telas, "tfd_medico") || !!user.medico_id);

  const temTfdExames = !!user && concedida(user.telas, "tfd_exames");

  /** Perfil de lançamento restrito: apenas lançamento PSF, sem acesso à Fila/Regulação (tfd_exames) nem Médico. */
  const isLancamentoRestrito = !!user && !user.is_superuser && concedida(user.telas, "tfd_fila_lancamento") && !temTfdExames && !concedida(user.telas, "tfd_medico");

  /** Perfil TFD Central / Regulação: superusuário ou acesso à fila/módulo TFD (não exclusivo PSF). */
  const isTfdCentral = !!user && (user.is_superuser || (!isLancamentoRestrito && (concedida(user.telas, "tfd") || temTfdExames || concedida(user.telas, "tfd_agenda") || concedida(user.telas, "tfd_medico"))));

  /** Perfil PSF: lotado em unidade de saúde e não pertencente à central TFD. */
  const isPsf = !!user && !isTfdCentral && !!user.unidade_saude_id;

  const unidadesPermitidasIds = useMemo<number[]>(() => {
    if (!user || user.is_superuser || !user.restringir_psf_unidade_medico) return [];
    const lista = (user.unidades_autorizadas_ids ?? []).map(Number).filter((n) => n > 0);
    if (lista.length > 0) return lista;
    return user.unidade_saude_id ? [Number(user.unidade_saude_id)] : [];
  }, [user]);

  const isBloqueadoPsfUnidadeMedico =
    !!user && !user.is_superuser && !!user.restringir_psf_unidade_medico && unidadesPermitidasIds.length > 0;

  const isRestritoMedicosEspecificos = !!user && !user.is_superuser && !!user.restringir_medicos_especificos;

  const retroativoBloqueado = !!user && !user.is_superuser && user.permite_retroativo === false;

  // Dados da viagem passada (inclusive definir depois qual motorista/veículo fez
  // a viagem) bastam a permissão de lançamento retroativo. A tela exclusiva
  // continua valendo como concessão específica.
  const podeEditarPassadas = !!user && (user.is_superuser || user.permite_retroativo !== false || concedida(user.telas, "tfd_viagens_passadas"));
  // Já alterar a lista de passageiros (remover quem viajou) ou excluir a viagem
  // passada continua exigindo a tela exclusiva, além do retroativo liberado.
  const podeAlterarPassageirosPassadas = !!user && (user.is_superuser || (user.permite_retroativo !== false && concedida(user.telas, "tfd_viagens_passadas")));

  const podeAlterarPrioridade = useCallback(
    (medicoIdDoPedido?: number | null) => {
      if (!user) return false;
      if (user.is_superuser) return true;
      if (concedida(user.telas, "tfd_medico")) {
        const acoes = acoesEfetivas((user.acoes ?? {}) as Record<string, Acao[]>, "tfd_medico");
        return acoes.includes("editar");
      }
      if (!user.medico_id) return false;
      return (medicoIdDoPedido ?? null) === user.medico_id;
    },
    [user]
  );

  const value = useMemo(
    () => ({ user, loading, login, logout, refreshMe, can, isMedico, isLancamentoRestrito, isTfdCentral, isPsf, isBloqueadoPsfUnidadeMedico, unidadesPermitidasIds, isRestritoMedicosEspecificos, retroativoBloqueado, podeEditarPassadas, podeAlterarPassageirosPassadas, podeAlterarPrioridade, precisaTrocarSenha }),
    [user, loading, login, logout, refreshMe, can, isMedico, isLancamentoRestrito, isTfdCentral, isPsf, isBloqueadoPsfUnidadeMedico, unidadesPermitidasIds, isRestritoMedicosEspecificos, retroativoBloqueado, podeEditarPassadas, podeAlterarPassageirosPassadas, podeAlterarPrioridade, precisaTrocarSenha]
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthCtx {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useAuth fora do AuthProvider");
  return ctx;
}
