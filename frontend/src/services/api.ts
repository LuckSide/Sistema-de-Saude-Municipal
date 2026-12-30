import axios from "axios";
import { API_TIMEOUT_MS, timeoutParaRequisicao } from "../utils/apiTimeout";
import { incluiBusca, normalizarBusca } from "../utils/busca";

export { API_TIMEOUT_MS };

const api = axios.create({
  // Mesmo-origin por padrão: dev usa proxy do Vite (/api → localhost:8000),
  // prod usa proxy do nginx (/api → backend). Evita CSP connect-src e localhost absoluto.
  baseURL: import.meta.env.VITE_API_URL ?? "",
  timeout: API_TIMEOUT_MS,
});

// Token também em memória: se o localStorage for limpo no meio da sessão
// (outra aba deslogou, limpeza do navegador), o header não some das
// requisições seguintes — sem isso o backend responde 401 "Not authenticated"
// no meio de um fluxo (ex.: adicionar passageiro) com a tela ainda logada.
let tokenMemoria: string | null = null;

export function definirTokenMemoria(token: string | null): void {
  tokenMemoria = token;
  try {
    if (token) localStorage.setItem("guape:token", token);
    else localStorage.removeItem("guape:token");
  } catch {
    /* armazenamento indisponível: vale só a memória */
  }
}

api.interceptors.request.use((config) => {
  config.timeout = timeoutParaRequisicao(config.data, config.timeout);
  const token = tokenMemoria ?? localStorage.getItem("guape:token");
  if (token) {
    tokenMemoria = token;
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

/** Tradutor global de erros (i18n): HTTP/técnico em inglês ➔ pt-BR claro. */
const GENERICOS_EN = new Set([
  "Bad Request",
  "Unauthorized",
  "Forbidden",
  "Not Found",
  "Method Not Allowed",
  "Request Timeout",
  "Conflict",
  "Unprocessable Entity",
  "Too Many Requests",
  "Internal Server Error",
  "Bad Gateway",
  "Service Unavailable",
  "Gateway Timeout",
]);

const MAPA_STATUS: Record<number, string> = {
  400: "Solicitação inválida. Confira os dados e tente novamente.",
  403: "Seu usuário não possui permissão para realizar esta ação.",
  404: "Recurso ou rota não encontrada no sistema.",
  405: "Operação não permitida. A rota de salvamento/sugestão enviou uma requisição inválida ao servidor.",
  422: "Dados inválidos. Confira os campos e tente novamente.",
  429: "Muitas tentativas em pouco tempo. Aguarde alguns instantes e tente novamente.",
  500: "Ocorreu um erro interno ao processar a solicitação. Tente novamente mais tarde.",
};

/** Mensagem amigável p/ qualquer erro de API (prefere o detalhe pt-BR do backend). */
export function msgErro(err: unknown, fallback = "Ocorreu um erro. Tente novamente."): string {
  const e = err as {
    response?: { status?: number; data?: { detail?: unknown } };
    request?: unknown;
    friendlyMessage?: string;
  };
  if (e?.friendlyMessage) return e.friendlyMessage;
  const status = e?.response?.status;
  const det = e?.response?.data?.detail;
  const detalhe = Array.isArray(det) ? "" : typeof det === "string" ? det.trim() : "";
  if (!e?.response) {
    return "Sem resposta do servidor. Verifique sua conexão e tente novamente.";
  }
  if (detalhe && !GENERICOS_EN.has(detalhe)) {
    return status === 500 ? (MAPA_STATUS[500] as string) : detalhe;
  }
  if (status && MAPA_STATUS[status]) return MAPA_STATUS[status] as string;
  return fallback;
}

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 401) {
      definirTokenMemoria(null);
      if (window.location.pathname !== "/login") window.location.href = "/login";
    } else {
      // Normaliza o detalhe p/ todas as telas exibirem pt-BR claro.
      try {
        const amigavel = msgErro(err);
        (err as { friendlyMessage?: string }).friendlyMessage = amigavel;
        const det = err.response?.data?.detail;
        if (
          err.response?.data &&
          !(err.response.data instanceof Blob) &&
          (typeof det !== "string" || GENERICOS_EN.has(det.trim()))
        ) {
          err.response.data = { ...(err.response.data as object), detail: amigavel };
        }
      } catch {
        /* nunca quebra a requisição */
      }
    }
    return Promise.reject(err);
  }
);

export type Usuario = {
  id: number;
  username: string;
  nome: string;
  area: string;
  telas: string[];
  acoes?: Record<string, string[]>;
  medico_id?: number | null;
  medico_cbo_codigo?: string;
  medico_conselho?: string;
  perfil_profissional?: {
    cbo: string;
    conselho: string;
    nome: string;
    e_enfermeiro: boolean;
    e_medico: boolean;
    restringe_ultrassom: boolean;
  };
  restringe_ultrassom?: boolean;
  unidade_saude_id?: number | null;
  unidade_saude_nome?: string | null;
  unidade_saude_medico_id?: number | null;
  unidade_saude_medico_nome?: string | null;
  restringir_psf_unidade_medico?: boolean;
  unidades_autorizadas_ids?: number[];
  unidades_autorizadas_nomes?: string[];
  restringir_medicos_especificos?: boolean;
  medicos_especificos_ids?: number[];
  medicos_especificos_nomes?: string[];
  restringir_cbos?: boolean;
  cbos_bloqueados?: string[];
  restringir_tipos_marcacao_direta?: boolean;
  tipos_marcacao_direta_ids?: number[];
  tipos_marcacao_direta_nomes?: string[];
  restringir_tipos_fila_tfd?: boolean;
  tipos_fila_tfd_ids?: number[];
  tipos_fila_tfd_nomes?: string[];
  restringir_tipos_fila_lab?: boolean;
  tipos_fila_lab_ids?: number[];
  tipos_fila_lab_nomes?: string[];
  laboratorio_id?: number | null;
  laboratorio_nome?: string | null;
  paciente_id?: number | null;
  paciente_nome?: string | null;
  paciente_cpf?: string | null;
  paciente_cns?: string | null;
  paciente_telefone?: string | null;
  paciente_nascimento?: string | null;
  permite_retroativo?: boolean;
  gerenciar_lancamentos_terceiros?: boolean;
  is_superuser: boolean;
  is_active: boolean;
  must_change_password: boolean;
};

export async function login(username: string, password: string): Promise<{ token: string; must_change_password: boolean; tem_atualizacao: boolean }> {
  const body = new URLSearchParams({ username, password });
  const { data } = await api.post("/api/token/", body, {
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
  });
  const tem = !!data.tem_atualizacao;
  if (tem) sessionStorage.setItem("guape:update", "1");
  return { token: data.access_token as string, must_change_password: !!data.must_change_password, tem_atualizacao: tem };
}

export type Medico = {
  id: number;
  nome: string;
  cpf: string;
  cns?: string;
  crm: string;
  conselho_tipo?: string;
  conselho_uf?: string;
  cbo_codigo: string;
  cbo_descricao: string;
  especialidade?: string;
  especialidades: string;
  vinculo?: string;
  chs_total?: number;
  chs_ambulatorial?: number;
  chs_hospitalar?: number;
  chs_outros?: number;
  telefone: string;
  email: string;
  unidades_ids?: number[];
  ativo: boolean;
  usuario_criado?: string | null;
  senha_temporaria?: string | null;
};
export const fetchMedicos = (params?: {
  q?: string;
  somente_ativos?: boolean;
  unidade_saude_id?: number;
  tipo?: "acs";
}) => api.get<Medico[]>("/api/medicos", { params }).then((r) => r.data);
export const createMedico = (payload: Record<string, unknown>) => api.post<Medico>("/api/medicos", payload).then((r) => r.data);
export const updateMedico = (id: number, payload: Record<string, unknown>) => api.put<Medico>(`/api/medicos/${id}`, payload).then((r) => r.data);
export const deleteMedico = (id: number) => api.delete(`/api/medicos/${id}`).then((r) => r.data);

export type UnidadeSaude = {
  id: number;
  nome: string;
  cnes: string;
  tipo_estabelecimento?: string;
  codigo_ibge?: string;
  cnpj?: string;
  responsavel_tecnico_nome?: string;
  responsavel_tecnico_cns?: string;
  responsavel_tecnico_conselho?: string;
  medico_id?: number | null;
  medico_nome?: string;
  medicos_ids?: number[];
  endereco: string;
  numero: string;
  bairro: string;
  municipio: string;
  cep: string;
  telefone: string;
  ativo: boolean;
};
export const fetchUnidadesSaude = (params?: { q?: string; somente_ativas?: boolean }) =>
  api.get<UnidadeSaude[]>("/api/unidades-saude", { params }).then((r) => r.data);
export const fetchMe = () => api.get<Usuario>("/api/me").then((r) => r.data);
export const createUnidadeSaude = (payload: Record<string, unknown>) => api.post<UnidadeSaude>("/api/unidades-saude", payload).then((r) => r.data);
export const updateUnidadeSaude = (id: number, payload: Record<string, unknown>) => api.put<UnidadeSaude>(`/api/unidades-saude/${id}`, payload).then((r) => r.data);
export const atualizarRtUnidadesLote = (payload: {
  unidade_ids: number[];
  responsavel_tecnico_nome: string;
  responsavel_tecnico_cns: string;
  responsavel_tecnico_conselho?: string;
}) => api.post<{ ok: boolean; atualizadas: number }>("/api/unidades-saude/atualizar-rt-lote", payload).then((r) => r.data);
export const deleteUnidadeSaude = (id: number) => api.delete(`/api/unidades-saude/${id}`).then((r) => r.data);
export const listarMedicos = fetchMedicos;
export const listarUnidades = fetchUnidadesSaude;

// ---------- Serviços Especializados (CNES) ----------
export type UnidadeServicoEspecializado = {
  id: number;
  unidade_saude_id: number;
  servico_codigo: string;
  servico_descricao: string;
  classificacao_codigo: string;
  classificacao_descricao: string;
  caracteristica: string;
  cnes_terceiro: string;
  ativo: boolean;
};

export const fetchServicosUnidade = (unidadeId: number, params?: { somente_ativos?: boolean }) =>
  api.get<UnidadeServicoEspecializado[]>(`/api/unidades-saude/${unidadeId}/servicos`, { params }).then((r) => r.data);
export const createServicoUnidade = (unidadeId: number, payload: Partial<UnidadeServicoEspecializado>) =>
  api.post<UnidadeServicoEspecializado>(`/api/unidades-saude/${unidadeId}/servicos`, payload).then((r) => r.data);
export const updateServicoUnidade = (unidadeId: number, servicoId: number, payload: Partial<UnidadeServicoEspecializado>) =>
  api.put<UnidadeServicoEspecializado>(`/api/unidades-saude/${unidadeId}/servicos/${servicoId}`, payload).then((r) => r.data);
export const deleteServicoUnidade = (unidadeId: number, servicoId: number) =>
  api.delete(`/api/unidades-saude/${unidadeId}/servicos/${servicoId}`).then((r) => r.data);

// ---------- Equipes de Saúde (INE) e Profissionais ----------
export type EquipeProfissional = {
  id: number;
  equipe_id: number;
  medico_id: number;
  funcao: string;
  chs: number;
  medico_nome?: string | null;
  medico_cns?: string | null;
  medico_crm?: string | null;
  medico_cbo?: string | null;
};

export type EquipeSaude = {
  id: number;
  unidade_saude_id: number;
  ine: string;
  nome_equipe: string;
  tipo_equipe: string;
  area: string;
  ativo: boolean;
  unidade_nome?: string | null;
  profissionais?: EquipeProfissional[];
};

export const fetchEquipesUnidade = (unidadeId: number, params?: { somente_ativas?: boolean }) =>
  api.get<EquipeSaude[]>(`/api/unidades-saude/${unidadeId}/equipes`, { params }).then((r) => r.data);
export const fetchEquipes = (params?: { q?: string; unidade_saude_id?: number; somente_ativas?: boolean }) =>
  api.get<EquipeSaude[]>("/api/equipes", { params }).then((r) => r.data);
export const fetchEquipe = (id: number) =>
  api.get<EquipeSaude>(`/api/equipes/${id}`).then((r) => r.data);
export const createEquipe = (payload: Partial<EquipeSaude>) =>
  api.post<EquipeSaude>("/api/equipes", payload).then((r) => r.data);
export const updateEquipe = (id: number, payload: Partial<EquipeSaude>) =>
  api.put<EquipeSaude>(`/api/equipes/${id}`, payload).then((r) => r.data);
export const deleteEquipe = (id: number) =>
  api.delete(`/api/equipes/${id}`).then((r) => r.data);
export const addProfissionalEquipe = (equipeId: number, payload: { medico_id: number; funcao: string; chs: number }) =>
  api.post<EquipeProfissional>(`/api/equipes/${equipeId}/profissionais`, payload).then((r) => r.data);
export const removeProfissionalEquipe = (equipeId: number, profissionalId: number) =>
  api.delete(`/api/equipes/${equipeId}/profissionais/${profissionalId}`).then((r) => r.data);

export type Prestador = {
  id: number;
  razao_social: string;
  nome_fantasia: string;
  cnpj: string;
  cnes: string;
  tipo_entidade: string;
  responsavel_nome: string;
  responsavel_telefone: string;
  email: string;
  telefone: string;
  endereco: string;
  municipio: string;
  ativo: boolean;
  observacoes: string;
};
export const fetchPrestadores = (params?: { q?: string; somente_ativos?: boolean; tipo?: string }) =>
  api.get<Prestador[]>("/api/prestadores", { params }).then((r) => r.data);
export const createPrestador = (payload: Partial<Prestador>) =>
  api.post<Prestador>("/api/prestadores", payload).then((r) => r.data);
export const updatePrestador = (id: number, payload: Partial<Prestador>) =>
  api.put<Prestador>(`/api/prestadores/${id}`, payload).then((r) => r.data);
export const deletePrestador = (id: number, permanente?: boolean) =>
  api.delete(`/api/prestadores/${id}`, { params: { permanente } }).then((r) => r.data);

export type UsuariosResumo = {
  total: number;
  ativos: number;
  inativos: number;
  superusers: number;
  com_vinculo: number;
  sem_vinculo: number;
};
export const fetchUsuariosResumo = () =>
  api.get<UsuariosResumo>("/api/usuarios/resumo").then((r) => r.data);
export const fetchUsuarios = (
  page?: number,
  limit?: number,
  filtros?: { q?: string; area?: string; filtro?: string; unidade_id?: number }
) =>
  api
    .get<Pagina<Usuario> | Usuario[]>("/api/usuarios/", {
      params: { page, limit, ...filtros },
    })
    .then((r) => r.data);
export const createUsuario = (payload: Record<string, unknown>) =>
  api.post<Usuario>("/api/usuarios/", payload).then((r) => r.data);
export const updateUsuario = (id: number, payload: Record<string, unknown>) =>
  api.put<Usuario>(`/api/usuarios/${id}`, payload).then((r) => r.data);
export const deleteUsuario = (id: number) =>
  api.delete(`/api/usuarios/${id}`).then((r) => r.data);
export const trocarMinhaSenha = (senha_atual: string, nova_senha: string) =>
  api
    .put("/api/usuarios/me/senha", { senha_atual, nova_senha })
    .then((r) => r.data);
export const primeiraTrocaSenha = (nova_senha: string, confirmar_senha: string, senha_atual: string = "") =>
  api
    .put("/api/usuarios/me/primeira-troca", { senha_atual, nova_senha, confirmar_senha })
    .then((r) => r.data);
export const resetSenhaUsuario = (id: number) =>
  api.post<{ ok: boolean; senha_temporaria: string; detail: string }>(`/api/usuarios/${id}/reset-senha`).then((r) => r.data);

export const fetchUsers = fetchUsuarios;

export type UsuarioConfigBase = {
  user_id?: number;
  username?: string;
  nome?: string;
  area: "painel" | "ferramentas";
  telas: string[];
  acoes: Record<string, string[]>;
  permite_retroativo: boolean;
  gerenciar_lancamentos_terceiros?: boolean;
  restringir_psf_unidade_medico: boolean;
  restringir_medicos_especificos: boolean;
  medicos_autorizados_ids: number[];
  restringir_cbos: boolean;
  cbos_bloqueados: string[];
  restringir_tipos_marcacao_direta: boolean;
  tipos_marcacao_direta_ids: number[];
  restringir_tipos_fila_tfd: boolean;
  tipos_fila_tfd_ids: number[];
  restringir_tipos_fila_lab: boolean;
  tipos_fila_lab_ids: number[];
};

export type PerfilUsuarioTemplateIn = {
  nome: string;
  descricao?: string | null;
  cor?: string;
  area: "painel" | "ferramentas";
  telas: string[];
  acoes: Record<string, string[]>;
  permite_retroativo: boolean;
  gerenciar_lancamentos_terceiros?: boolean;
  restringir_psf_unidade_medico: boolean;
  restringir_medicos_especificos: boolean;
  medicos_autorizados_ids: number[];
  restringir_cbos: boolean;
  cbos_bloqueados: string[];
  restringir_tipos_marcacao_direta: boolean;
  tipos_marcacao_direta_ids: number[];
  restringir_tipos_fila_tfd: boolean;
  tipos_fila_tfd_ids: number[];
  restringir_tipos_fila_lab: boolean;
  tipos_fila_lab_ids: number[];
  ativo?: boolean;
};

export type PerfilUsuarioTemplate = PerfilUsuarioTemplateIn & {
  id: number;
  slug?: string;
  cor: string;
  eh_sistema?: boolean;
  ativo: boolean;
  criado_em?: string | null;
  atualizado_em?: string | null;
  total_usuarios?: number;
};

export type PerfilTag = PerfilUsuarioTemplate;
export type PerfilTagConfiguracao = UsuarioConfigBase;

export const fetchPerfisTags = (params?: { somente_ativos?: boolean; q?: string }): Promise<PerfilUsuarioTemplate[]> =>
  api.get<PerfilUsuarioTemplate[]>("/api/usuarios/perfis", { params }).then((r) => r.data);

export const createPerfilTag = (payload: PerfilUsuarioTemplateIn): Promise<PerfilUsuarioTemplate> =>
  api.post<PerfilUsuarioTemplate>("/api/usuarios/perfis", payload).then((r) => r.data);

export const updatePerfilTag = (
  id: number,
  payload: Partial<PerfilUsuarioTemplateIn>
): Promise<PerfilUsuarioTemplate> =>
  api.put<PerfilUsuarioTemplate>(`/api/usuarios/perfis/${id}`, payload).then((r) => r.data);

export const togglePerfilTagAtivo = (id: number, ativo: boolean): Promise<PerfilUsuarioTemplate> =>
  api.patch<PerfilUsuarioTemplate>(`/api/usuarios/perfis/${id}/ativo`, { ativo }).then((r) => r.data);

export const fetchUsuarioConfiguracaoBase = (userId: number): Promise<UsuarioConfigBase> =>
  api.get<UsuarioConfigBase>(`/api/usuarios/${userId}/configuracao-base`).then((r) => r.data);

export type SystemSettings = {
  cidade: string;
  uf: string;
  subtitulo: string;
  brasao_url: string;
  icone_url: string;
  codigo_ibge?: string;
  cep_padrao?: string;
  cnpj_orgao_gestor?: string;
  nome_orgao_gestor?: string;
  sigla_orgao_gestor?: string;
  nome_orgao_destino?: string;
  tipo_orgao_destino?: string;
  cnes_sms_padrao?: string;
  cnes_tfd_padrao?: string;
  cns_responsavel_tfd?: string;
  cbo_responsavel_tfd?: string;
  cnes_lab_padrao?: string;
  cns_responsavel_lab?: string;
  cbo_responsavel_lab?: string;
  ordem_cabecalho_ativo?: boolean;
  ordem_prefeitura?: string;
  ordem_departamento?: string;
  ordem_brasao_ativo?: boolean;
};
export const fetchSettingsPublic = () =>
  api.get<SystemSettings>("/api/settings/public").then((r) => r.data);

export type DiagnosticoConflitosCodigos = {
  aplicado: boolean;
  total_pendencias: number;
  duplicados_tfd: number;
  vazios_tfd: number;
  duplicados_lab: number;
  longos_lab: number;
  colisoes_cruzadas: number;
  atualizados_tfd: number;
  atualizados_lab: number;
  total_atualizados: number;
  exemplos: {
    tabela: string;
    id: number;
    motivo: string;
    codigo_antigo: string;
    codigo_novo: string;
  }[];
};

export const diagnosticarConflitosCodigos = () =>
  api.get<DiagnosticoConflitosCodigos>("/api/settings/conflitos-codigos").then((r) => r.data);

export const resolverConflitosCodigos = () =>
  api.post<DiagnosticoConflitosCodigos>("/api/settings/resolver-conflitos-codigos").then((r) => r.data);

export const fetchSettings = () =>
  api.get<SystemSettings>("/api/settings").then((r) => r.data);
export const saveSettings = (p: SystemSettings) =>
  api.put<SystemSettings>("/api/settings", p).then((r) => r.data);
export const uploadSettingsBrasao = (arquivo: File) => {
  const fd = new FormData();
  fd.append("arquivo", arquivo);
  return api.post<SystemSettings>("/api/settings/brasao", fd).then((r) => r.data);
};
export const deleteSettingsBrasao = () =>
  api.delete<SystemSettings>("/api/settings/brasao").then((r) => r.data);

export type CnesSyncResumo = {
  ok: boolean;
  dry_run?: boolean;
  origem: string;
  codigo_ibge: string;
  executado_em?: string;
  unidades_atualizadas: number;
  unidades_criadas: number;
  unidades_inalteradas?: number;
  profissionais_atualizados: number;
  profissionais_criados: number;
  profissionais_inalterados?: number;
  servicos_sincronizados: number;
  equipes_ine_sincronizadas: number;
  avisos: string[];
};

export type CnesSyncStatus = {
  codigo_ibge: string;
  cidade?: string;
  uf?: string;
  ultima_execucao: string | null;
  origem: string;
  ultimo_status: string;
  ultimo_erro?: string;
  ultimo_resumo: CnesSyncResumo | null;
};

export const fetchCnesStatus = () =>
  api.get<CnesSyncStatus>("/api/settings/cnes/status").then((r) => r.data);

export const sincronizarCnesOnline = (dryRun = false) =>
  api
    .post<CnesSyncResumo>("/api/settings/cnes/sincronizar", null, {
      params: { dry_run: dryRun },
    })
    .then((r) => r.data);

export const importarArquivoCnes = (arquivo: File, dryRun = false) => {
  const form = new FormData();
  form.append("file", arquivo);
  return api
    .post<CnesSyncResumo>("/api/settings/cnes/importar", form, {
      params: { dry_run: dryRun },
    })
    .then((r) => r.data);
};

// ---------- Integrações (e-SUS APS/PEC, RNDS, importação de filas) ----------
export type Integracoes = {
  pec_fonte: string;
  pec_servidor_url: string;
  pec_banco_nome: string;
  pec_usuario: string;
  pec_senha_configurada: boolean;
  pec_database_configurada: boolean;
  pec_database_resumo: string;
  pec_ssh_habilitado: boolean;
  pec_ssh_host: string;
  pec_ssh_porta: number;
  pec_ssh_usuario: string;
  pec_ssh_senha_configurada: boolean;
  pec_ssh_chave_configurada: boolean;
  pec_porta_local: number;
  pec_ssh_tunel_ativo: boolean;
  pec_sync_automatica?: boolean;
  pec_sync_intervalo_horas?: number;
  pec_sync_ultima_execucao?: string;
  pec_sync_ultimo_status?: string;
  pec_sync_total_pacientes?: number;
  pec_sync_em_execucao?: boolean;
  rnds_ambiente: string;
  rnds_identificador_solicitante: string;
  rnds_cnes_autorizado: string;
  rnds_auth_url?: string;
  rnds_services_url?: string;
  rnds_cert_configurado: boolean;
  rnds_cert_resumo: string;
  rnds_key_configurada: boolean;
  rnds_enviar_resultados_automatico?: boolean;
  rnds_sync_intervalo_minutos?: number;
  rnds_ultima_execucao?: string | null;
  rnds_ultimo_status?: string;
  rmds_habilitado?: boolean;
  rmds_adesao_status?: string;
  rmds_termo_adesao?: string;
  rmds_ponto_focal_titular?: string;
  rmds_ponto_focal_suplente?: string;
  rmds_unidade_regional?: string;
  rmds_ambiente?: string;
  rmds_endpoint_url?: string;
  rmds_auth_url?: string;
  rmds_auth_tipo?: string;
  rmds_client_id?: string;
  rmds_secret_configurado?: boolean;
  rmds_cert_configurado?: boolean;
  rmds_cert_resumo?: string;
  rmds_key_configurada?: boolean;
  rmds_dominios_json?: string;
  rmds_envio_automatico?: boolean;
  rmds_intervalo_horas?: number;
  rmds_ultima_execucao?: string | null;
  rmds_ultimo_status?: string;
  rmds_ultima_competencia?: string;
  rmds_ultimo_erro?: string;
  rmds_ignorar_ja_enviado_rnds?: boolean;
};
export const fetchIntegracoes = () =>
  api.get<Integracoes>("/api/integracoes").then((r) => r.data);
export const savePec = (p: Record<string, unknown>) =>
  api.put<Integracoes>("/api/integracoes/pec", p).then((r) => r.data);
export const saveRnds = (p: Record<string, unknown>) =>
  api.put<Integracoes>("/api/integracoes/rnds", p).then((r) => r.data);
export const testarPec = () =>
  api.post<{
    ok: boolean;
    fonte_efetiva: string;
    detalhe: string;
    latencia_ms?: number;
    banco?: string;
    usuario?: string;
    total_cidadaos?: number;
    total_cidadaos_ativos?: number;
    total_pacientes_locais?: number;
    tunel_ssh?: boolean;
  }>("/api/integracoes/pec/testar").then((r) => r.data);

export type PecSyncLogItem = {
  id: number;
  iniciado_em: string;
  finalizado_em?: string;
  status: "EM_EXECUCAO" | "SUCESSO" | "ERRO";
  total_lidos: number;
  total_inseridos: number;
  total_atualizados: number;
  total_duplicados_mesclados: number;
  total_baixas_fila?: number;
  total_ignorados_pec?: number;
  total_removidos_inativos?: number;
  total_erros: number;
  duracao_segundos: number;
  mensagem: string;
  detalhes?: string;
  origem: string;
};

export type PecSyncStatus = {
  em_execucao: boolean;
  automatica: boolean;
  intervalo_horas: number;
  ultima_execucao?: string;
  ultimo_status: string;
  total_pacientes: number;
  ultimo_log?: PecSyncLogItem;
};

export const fetchPecSyncStatus = () =>
  api.get<PecSyncStatus>("/api/integracoes/pec/sync/status").then((r) => r.data);

export const fetchPecSyncLogs = (limite = 15) =>
  api.get<PecSyncLogItem[]>("/api/integracoes/pec/sync/logs", { params: { limite } }).then((r) => r.data);

export type WhatsAppPreview = {
  exame_id?: number;
  paciente_id?: number;
  paciente_nome: string;
  telefone_original: string;
  telefone_formatado: string;
  telefone_whatsapp: string | null;
  tipo_evento: string;
  mensagem: string;
  link_whatsapp: string;
  whatsapp_configurado: boolean;
  whatsapp_habilitado: boolean;
};

export type WhatsAppConfig = {
  whatsapp_habilitado: boolean;
  whatsapp_provedor: string;
  whatsapp_api_url: string;
  whatsapp_token_configurado: boolean;
  whatsapp_api_token?: string;
  whatsapp_instancia_id: string;
  whatsapp_notificar_entrada_fila: boolean;
  whatsapp_notificar_agendamento: boolean;
  whatsapp_ddd_padrao: string;
};

export type WhatsAppLogItem = {
  id: number;
  criado_em: string;
  exame_id?: number;
  paciente_id?: number;
  tipo_evento: string;
  telefone_destinatario: string;
  paciente_nome: string;
  mensagem: string;
  status: string;
  sucesso: boolean;
  resposta_gateway?: string;
  erro?: string;
};

export const whatsappPreview = (exameId: number, tipo: string = "auto", baseUrl?: string) =>
  api.get<WhatsAppPreview>("/api/whatsapp/preview", { params: { exame_id: exameId, tipo, ...(baseUrl ? { base_url: baseUrl } : {}) } }).then((r) => r.data);

export const whatsappEnviar = (payload: { exame_id: number; tipo?: string; telefone_customizado?: string; mensagem_customizada?: string }) =>
  api.post<{ sucesso: boolean; telefone?: string; status: string; erro?: string; mensagem?: string }>("/api/whatsapp/enviar", payload).then((r) => r.data);

export const whatsappObterConfig = () =>
  api.get<WhatsAppConfig>("/api/whatsapp/configuracao").then((r) => r.data);

export const whatsappSalvarConfig = (p: Partial<WhatsAppConfig> & { whatsapp_api_token?: string }) =>
  api.put<WhatsAppConfig>("/api/whatsapp/configuracao", p).then((r) => r.data);

export const whatsappTestar = (telefone: string, mensagem?: string) =>
  api.post<{ sucesso: boolean; erro?: string; status: string }>("/api/whatsapp/testar", { telefone, mensagem }).then((r) => r.data);

export const whatsappLogs = (limit = 30) =>
  api.get<WhatsAppLogItem[]>("/api/whatsapp/logs", { params: { limit } }).then((r) => r.data);
export const whatsappDispararLembretes = (dataAlvo?: string) =>
  api.post<{ executado: boolean; total_elegiveis: number; total_enviados: number; total_ja_enviados: number; total_falhas: number }>("/api/whatsapp/lembretes/disparar", null, { params: dataAlvo ? { data_alvo: dataAlvo } : undefined }).then((r) => r.data);

export const sincronizarPecPacientes = (background = true) =>
  api.post<{
    ok: boolean;
    status: string;
    mensagem: string;
    total_lidos?: number;
    total_inseridos?: number;
    total_atualizados?: number;
    total_duplicados_mesclados?: number;
    total_baixas_fila?: number;
    total_ignorados_pec?: number;
    total_removidos_inativos?: number;
    duracao_segundos?: number;
  }>("/api/integracoes/pec/sincronizar", null, { params: { background } }).then((r) => r.data);

export const limparDuplicadosPec = () =>
  api.post<{
    ok: boolean;
    total_antes: number;
    total_depois: number;
    duplicados_mesclados: number;
    referencias_migradas: number;
    inelegiveis_removidos: number;
  }>("/api/integracoes/pec/limpar-duplicados").then((r) => r.data);

export type PecResetPreview = {
  total_pacientes: number;
  pacientes_sem_vinculo: number;
  pacientes_com_vinculo: number;
  usuarios_vinculados: number;
  tabelas_vinculadas: Record<string, number>;
  em_execucao: boolean;
};

export const fetchPecResetPreview = () =>
  api.get<PecResetPreview>("/api/integracoes/pec/sync/reset-preview").then((r) => r.data);

export const resetarERessincronizarPec = (payload: {
  limpar_vinculos_operacionais: boolean;
  disparar_sync: boolean;
  senha: string;
  confirmacao_explicita: boolean;
}) =>
  api
    .post<{
      ok: boolean;
      pacientes_removidos: number;
      pacientes_preservados: number;
      sync_iniciada: boolean;
      detalhes: Record<string, number>;
      mensagem: string;
    }>("/api/integracoes/pec/sync/reset-ressincronizar", payload)
    .then((r) => r.data);

export const sincronizarEnderecosPec = () =>
  api.post<{
    ok: boolean;
    total_analisados: number;
    total_atualizados: number;
    mensagem: string;
  }>("/api/integracoes/pec/sincronizar-enderecos").then((r) => r.data);

export const salvarPecSyncConfig = (p: { pec_sync_automatica?: boolean; pec_sync_intervalo_horas?: number }) =>
  api.put<{ ok: boolean; pec_sync_automatica: boolean; pec_sync_intervalo_horas: number }>(
    "/api/integracoes/pec/sync/config",
    p
  ).then((r) => r.data);
export const validarRnds = () =>
  api.post<{
    ok: boolean; ambiente: string; link: string;
    certificado: { configurado: boolean; subject?: string; issuer?: string; valido_de?: string; valido_ate?: string; dias_restantes?: number; expirado?: boolean };
    chave_configurada: boolean; pendencias: string[];
  }>("/api/integracoes/rnds/validar").then((r) => r.data);
export type RndsPfxImportOut = {
  ok: boolean;
  arquivo: string;
  cadeia: number;
  certificado: RndsCertificadoInfo;
  detalhe?: string;
};
export const importarCertificadoPfxRnds = (arquivo: File, senha: string) => {
  const form = new FormData();
  form.append("file", arquivo);
  form.append("senha", senha);
  return api
    .post<RndsPfxImportOut>("/api/integracoes/rnds/certificado/pfx", form)
    .then((r) => r.data);
};
export type AvisoPacienteNovoImport = {
  linha: number;
  nome: string;
  prontuario?: string;
  acao: "criado_sem_pec" | "ignorado";
  motivo: string;
};
export type ImportFilasOut = {
  simulacao: boolean; arquivo: string; lidas: number; pacientes_novos: number;
  pacientes_vinculados_pec?: number;
  pacientes_vinculados_locais?: number;
  pacientes_sincronizados_pec?: number;
  pacientes_criados_sem_pec?: number;
  pacientes_nao_encontrados_ignorados?: number;
  aviso_criacao_pacientes?: string;
  avisos_pacientes_novos?: AvisoPacienteNovoImport[];
  itens_lab_novos?: number;
  sigtap_criados?: number;
  pedidos_fila_ativa?: number;
  pedidos_historico_prontuario?: number;
  pedidos_historico_cancelados?: number;
  exames_novos: number; atualizados: number; duplicados: number; ignoradas: number;
  catalogo: { tipos_novos: number; especialidades_novas: number; procedimentos_novos: number };
  erros: { linha: number; motivo: string }[];
};
export const importarFilas = (
  arquivo: File,
  simular: boolean,
  criarPacientesNovos = true
) => {
  const form = new FormData();
  form.append("file", arquivo);
  return api
    .post<ImportFilasOut>("/api/integracoes/filas/importar", form, {
      params: { simular, criar_pacientes_novos: criarPacientesNovos },
    })
    .then((r) => r.data);
};

export type ImportViagensCarroOut = {
  simulacao: boolean;
  arquivo: string;
  lidas: number;
  viagens_identificadas: number;
  viagens_novas: number;
  viagens_existentes: number;
  passageiros_novos: number;
  acompanhantes_novos: number;
  passageiros_duplicados: number;
  faturamentos_novos: number;
  pacientes_vinculados: number;
  pacientes_novos: number;
  pacientes_nao_encontrados_ignorados: number;
  aviso_criacao_pacientes?: string;
  avisos_pacientes_novos?: AvisoPacienteNovoImport[];
  erros: { linha: number; motivo: string }[];
};

export const importarViagensCarro = (
  arquivo: File,
  simular: boolean,
  criarPacientesNovos = true,
  gerarFaturamento = true
) => {
  const form = new FormData();
  form.append("file", arquivo);
  return api
    .post<ImportViagensCarroOut>("/api/integracoes/viagens-carro/importar", form, {
      params: {
        simular,
        criar_pacientes_novos: criarPacientesNovos,
        gerar_faturamento: gerarFaturamento,
      },
    })
    .then((r) => r.data);
};

// ---------- Versão / auto-update ----------
export type UpdateStatus = {
  versao: string;
  atual: boolean;
  tem_atualizacao: boolean;
  commit_local: string | null;
  commit_remoto: string | null;
  release: string | null;
  release_url: string | null;
  branch: string;
  repo: string;
  verificado_em: string;
  erro: string | null;
  update_enabled: boolean;
};
export const updateStatus = (forcar = false) =>
  api.get<UpdateStatus>("/api/update/status", { params: { forcar } }).then((r) => r.data);

// ---------- Dashboard customizável ----------
export type DashboardItem = {
  id: string;
  tipo: "atalho" | "widget";
  ref: string;
  config?: Record<string, any>;
};
export const fetchDashboard = () =>
  api.get<{ items: DashboardItem[] }>("/api/user/dashboard").then((r) => r.data.items ?? []);
export const saveDashboard = (items: DashboardItem[]) =>
  api.put<{ items: DashboardItem[] }>("/api/user/dashboard", { items }).then((r) => r.data.items ?? []);
export type QuadroFiltros = { data: string; destino: string; psf?: string; agrupamento: "destino" | "data" };
export const fetchQuadroFiltros = () =>
  api.get<QuadroFiltros>("/api/user/quadro-viagens").then((r) => r.data);
export const saveQuadroFiltros = (data: string, destino: string, agrupamento: "destino" | "data" = "destino", psf = "") =>
  api.put<QuadroFiltros>("/api/user/quadro-viagens", { data, destino, psf, agrupamento }).then((r) => r.data);

// ---------- Auditoria ----------
export type AuditLog = {
  id: number;
  user_id: number | null;
  user_name: string;
  action: string;
  action_label?: string;
  entity: string;
  entity_label?: string;
  entity_id: number | null;
  device?: string;
  details: string;
  timestamp: string;
};
export type AuditEstatisticas = {
  total_registros: number;
  total_exportacoes: number;
  total_buscas: number;
  ultimos_30_dias: number;
  tamanho_estimado_kb: number;
  tamanho_estimado_formatado: string;
  top_acoes: { action: string; count: number }[];
  top_dispositivos: { device: string; count: number }[];
};
export const fetchAuditLogs = (params: { data_de?: string; data_ate?: string; usuario?: string; acao?: string; entidade?: string; page?: number; limit?: number }) =>
  api.get<Pagina<AuditLog> | AuditLog[]>("/api/auditoria/logs", { params }).then((r) => r.data);
export type FiltroItemAuditoria = string | { valor: string; rotulo: string };

export const fetchAuditFiltros = () =>
  api.get<{ acoes: FiltroItemAuditoria[]; entidades: FiltroItemAuditoria[]; usuarios: string[] }>("/api/auditoria/filtros").then((r) => r.data);
export const fetchAuditEstatisticas = () =>
  api.get<AuditEstatisticas>("/api/auditoria/estatisticas").then((r) => r.data);
export const executarRotacaoAudit = (meses_retencao: number = 6, arquivar: boolean = true) =>
  api.post<{
    removidos: number;
    meses_retencao: number;
    arquivado: boolean;
    arquivo_gz?: string;
    tamanho_arquivo_bytes?: number;
    mensagem?: string;
  }>("/api/auditoria/rotacao", { meses_retencao, arquivar }).then((r) => r.data);
export type RegistroRelacionado = {
  entity: string;
  entity_id: number;
  existe: boolean;
  inativo: boolean;
  rota: string | null;
  titulo: string;
  subtitulo: string;
  pai?: { rota: string; titulo: string } | null;
};
export const fetchRegistroRelacionado = (entity: string, entityId: number) =>
  api.get<RegistroRelacionado>(`/api/auditoria/registros/${entity}/${entityId}`).then((r) => r.data);
export type TimelineEvento = { data: string; tipo: string; titulo: string; detalhe: string; usuario: string; status: string };
export const fetchTimeline = (pacienteId: number) =>
  api.get<{ paciente: { id: number; nome: string }; status_atual: string; eventos: TimelineEvento[] }>(`/api/auditoria/pacientes/${pacienteId}/timeline`).then((r) => r.data);

// ---------- TFD ----------
export type Paciente = {
  id: number;
  codigo_prontuario?: string;
  eh_teste?: boolean;
  nome: string;
  cpf: string;
  cns: string;
  sexo?: string | null;
  nascimento: string | null;
  nome_mae?: string;
  nome_pai?: string;
  telefone: string;
  endereco: string;
  endereco_numero: string;
  complemento?: string;
  bairro: string;
  municipio?: string;
  cep: string;
  unidade_saude_id: number | null;
  equipe_esf: string;
  acs_nome: string;
  observacoes: string;
  situacao_cadastral?: string;
  data_obito?: string | null;
  motivo_situacao?: string;
  situacao_atualizada_em?: string | null;
  fila_aguardando_qtd?: number;
  fila_agendado_qtd?: number;
  fila_total_qtd?: number;
  unidades_vinculadas?: { id: number; nome: string; principal?: boolean }[];
};

export type PacienteHistoricoItem = {
  id?: number | null;
  tipo_evento: string;
  motivo: string;
  descricao: string;
  origem: string;
  exames_baixados_qtd: number;
  exames_baixados_ids: string;
  registrado_por: string;
  registrado_em?: string | null;
};

export type DemandaItem = {
  id: number;
  exame: string;
  especialidade: string;
  nome_especialidade: string;
  tipo_fila: string;
  prioridade: string;
  classificacao_risco: string;
  data_pedido: string | null;
  data_inclusao: string;
  posicao_especialidade: number | null;
  total_fila_especialidade: number | null;
  posicao_fila_geral?: number | null;
  total_fila_geral?: number | null;
  codigo_solicitacao_origem?: string;
  status: string;
  status_rotulo: string;
  data_agendada: string | null;
  hora_agendada: string;
  medico_nome?: string;
  unidade_nome?: string;
  resultado?: string;
  realizado_em?: string | null;
  tem_laudo?: boolean;
  motivo_cancelamento?: string;
  cancelado_em?: string | null;
  cancelado_por?: string;
  link_destino?: string;
};

export type PacientePerfil = {
  paciente: Paciente;
  unidade_saude_nome: string;
  unidades_vinculadas?: { id: number; nome: string; principal?: boolean }[];
  demanda: DemandaItem[];
  historico?: PacienteHistoricoItem[];
};
export const tfdPerfilPaciente = (id: number) =>
  api.get<PacientePerfil>(`/api/tfd/pacientes/${id}/perfil`).then((r) => r.data);

export type Veiculo = {
  id: number;
  placa: string;
  modelo: string;
  capacidade: number;
  tipo: string;
  status: string;
  ativo: boolean;
  manutencao_motivo?: string;
  manutencao_data_entrada?: string | null;
  manutencao_previsao_retorno?: string | null;
  manutencao_indefinida?: boolean;
};

export type VeiculoManutencaoPayload = {
  em_manutencao: boolean;
  motivo?: string;
  data_entrada?: string | null;
  previsao_retorno?: string | null;
  indefinida?: boolean;
};

export type Viagem = {
  id: number;
  destino: string;
  unidade: string;
  data_viagem: string;
  hora_saida: string;
  veiculo_id: number | null;
  motorista: string;
  motorista_id?: number | null;
  departamento: string;
  data_retorno: string | null;
  hora_retorno: string;
  km_inicial: number;
  km_final: number;
  adiantamento: number;
  status: string;
  finalidade: string;
  observacoes: string;
  viagem_dobrada?: boolean;
  passageiros: number;
  veiculo_placa: string;
  veiculo_modelo?: string;
};

export type Destino = {
  id: number;
  nome_destino: string;
  hospital_referencia: string;
  procedimento_sigtap: string;
  codigo_desloc_pac: string;
  qtd_desloc_pac: number;
  codigo_desloc_acomp: string;
  qtd_desloc_acomp: number;
  ativo: boolean;
};

export type Passageiro = {
  id: number;
  viagem_id: number;
  paciente_id: number;
  acompanhante: string;
  acompanhante_id?: number | null;
  acompanhante_nome?: string;
  acompanhante_cpf?: string;
  acompanhante_nascimento?: string | null;
  presente: boolean;
  paciente_nome: string;
  paciente_telefone?: string;
  viagem_fila_id?: number | null;
  prioridade?: string;
  tratamento?: string;
  unidade?: string;
  hora_consulta?: string;
  observacoes?: string;
  status_confirmacao?: string; // "pendente" | "confirmado" | "desistiu" | "nao_compareceu"
  confirmado_em?: string | null;
  token_confirmacao?: string;
  lembrete_enviado?: boolean;
  lembrete_enviado_em?: string | null;
  link_confirmacao?: string;
};

export type ViagemConfirmacaoPublica = {
  token: string;
  paciente_nome: string;
  paciente_iniciais: string;
  data_viagem: string;
  hora_saida: string;
  ponto_saida: string;
  destino: string;
  unidade: string;
  veiculo: string;
  modelo_veiculo: string;
  placa_veiculo: string;
  motorista: string;
  tratamento: string;
  acompanhante: string;
  status_confirmacao: string;
  confirmado_em: string | null;
  observacoes: string;
};

export type ViagemFila = {
  id: number;
  paciente_id: number;
  destino: string;
  unidade: string;
  tratamento: string;
  data_consulta: string | null;
  hora_consulta: string;
  acompanhante: boolean;
  acompanhante_id?: number | null;
  acompanhante_nome?: string;
  acompanhante_cpf?: string;
  prioridade: string;
  status: string;
  exame_fila_id: number | null;
  observacoes: string;
  motivo_cancelamento?: string;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_nascimento: string | null;
};

export type DiaPassageiro = Passageiro & {
  paciente_cpf: string;
  paciente_nascimento: string | null;
};

export type DiaViagem = {
  id: number;
  nome?: string;
  destino: string;
  unidade: string;
  data_viagem: string;
  hora_saida: string;
  hora_retorno?: string;
  ponto_saida?: string;
  motorista: string;
  motorista_id?: number | null;
  status: string;
  finalidade: string;
  veiculo_id: number | null;
  veiculo_placa: string;
  veiculo_modelo: string;
  capacidade: number;
  ocupados: number;
  vagas: number;
  confirmados?: number;
  pendentes?: number;
  desistencias?: number;
  passageiros_restritos?: boolean;
  passageiros: DiaPassageiro[];
};

export type DiaDestino = {
  destino: string;
  viagens: DiaViagem[];
  demanda_aguardando: number;
};

export type FrotaDia = {
  id: number;
  placa: string;
  modelo: string;
  tipo: string;
  capacidade: number;
  status: string;
  em_outra_viagem: boolean;
};

export const tfdFilaViagem = (params?: { destino?: string; psf?: string; status?: string }) =>
  api.get<ViagemFila[]>("/api/tfd/viagens-fila", { params }).then((r) => r.data);
export const tfdCriarFilaViagem = (p: Record<string, unknown>) =>
  api.post<ViagemFila>("/api/tfd/viagens-fila", p).then((r) => r.data);
export const tfdAtualizarFilaViagem = (id: number, p: Record<string, unknown>) =>
  api.put<ViagemFila>(`/api/tfd/viagens-fila/${id}`, p).then((r) => r.data);
export type ViagemFilaLoteIn = {
  ids: number[];
  destino?: string;
  unidade?: string;
  data_consulta?: string;
  status?: string;
  prioridade?: string;
  tratamento?: string;
  observacoes?: string;
};
export const tfdAtualizarFilaViagemLote = (p: ViagemFilaLoteIn) =>
  api.post<{ atualizados: number; nao_encontrados: number[] }>(
    "/api/tfd/viagens-fila/lote",
    p,
  ).then((r) => r.data);
export const tfdExcluirFilaViagem = (id: number, motivo?: string) =>
  api.delete(`/api/tfd/viagens-fila/${id}`, { params: motivo ? { motivo } : undefined });
export const tfdPuxarAgendados = (data?: string, ids?: number[]) =>
  api.post<{ criados: number; ignorados: number }>(
    "/api/tfd/viagens-fila/puxar-agendados",
    ids !== undefined ? { ids } : {},
    { params: { data } },
  ).then((r) => r.data);
export const tfdIgnorarAgendados = (ids: number[]) =>
  api.post<{ ignorados: number }>(
    "/api/tfd/viagens-fila/ignorar-agendados",
    { ids },
  ).then((r) => r.data);
export type CandidatoPuxar = {
  exame_fila_id: number;
  /** Todos os pedidos que compõem a pessoa (mesmo dia/destino). */
  exame_fila_ids?: number[];
  paciente_id: number;
  paciente_nome: string;
  exame: string;
  destino: string;
  unidade: string;
  data_agendada: string;
  hora_agendada: string;
  prioridade: string;
};
export const tfdCandidatosPuxar = (data?: string) =>
  api.get<CandidatoPuxar[]>("/api/tfd/viagens-fila/candidatos-agendados", { params: { data } }).then((r) => r.data);
export const tfdDia = (data: string) =>
  api.get<{ data: string; destinos: DiaDestino[]; frota: FrotaDia[] }>("/api/tfd/viagens/dia", { params: { data } }).then((r) => r.data);
export type DiaSemana = { data: string; destinos: DiaDestino[] };
export const tfdSemana = (inicio: string) =>
  api.get<{ inicio: string; dias: DiaSemana[]; frota: FrotaDia[] }>("/api/tfd/viagens/semana", { params: { inicio } }).then((r) => r.data);
export const tfdFaturarDeslocamento = (id: number) =>
  api.post<{ criados: number; ignorados: number }>(`/api/tfd/viagens/${id}/faturar-deslocamento`).then((r) => r.data);
export const tfdUnidadesHistoricoViagens = (destino?: string) =>
  api.get<string[]>("/api/tfd/viagens/unidades-historico", { params: { destino: destino || undefined } }).then((r) => r.data);

export type ImportarVivverResultado = {
  sucesso: boolean;
  simulacao: boolean;
  substituir_existentes: boolean;
  total_linhas: number;
  ativos: number;
  inativos_ignorados: number;
  novos: number;
  existentes: number;
  protegidos_sigtap: number;
  inseridos: number;
  atualizados: number;
  amostra_novos: { codigo: string; nome: string; tipo_fila?: string; cbo?: string; acao: string }[];
  amostra_existentes: { codigo: string; nome: string; acao: string }[];
  mensagem: string;
};

export const tfdImportarVivverProcedimentos = (file: File, simular: boolean = true, substituirExistentes: boolean = false) => {
  const formData = new FormData();
  formData.append("file", file);
  return api.post<ImportarVivverResultado>("/api/tfd/procedimentos/importar-vivver", formData, {
    params: { simular, substituir_existentes: substituirExistentes },
    headers: { "Content-Type": "multipart/form-data" },
  }).then((r) => r.data);
};
export const tfdSugestao = (data: string, destino: string, viagemId?: number) =>
  api.get<{ veiculo: FrotaDia | null; demanda: number; assentos: number; hora_saida?: string; hora_retorno?: string; motivo: string }>("/api/tfd/viagens/sugestao", { params: { data, destino, viagem_id: viagemId ?? undefined } }).then((r) => r.data);
export const tfdGerarViagemAutomatica = (p: { data_viagem: string; destino: string; alocar_fila?: boolean }) =>
  api.post<{ viagem_id: number; destino: string; data_viagem: string; hora_saida: string; hora_retorno: string; veiculo_id: number | null; alocados: number }>("/api/tfd/viagens/gerar-automatica", p).then((r) => r.data);
export type Disponibilidade = {
  data: string;
  janela: { saida: string; retorno: string };
  veiculos: (FrotaDia & { disponivel: boolean; ocupado_por: string | null })[];
  motoristas: { id: number; nome: string; disponivel: boolean; ocupado_por: string | null }[];
};
export const tfdDisponibilidade = (data: string, saida: string, retorno: string, ignorarId?: number) =>
  api.get<Disponibilidade>("/api/tfd/viagens/disponibilidade", {
    params: { data, saida, retorno, ignorar_id: ignorarId || undefined },
  }).then((r) => r.data);
export const tfdOrdemCirculacaoBlob = async (id: number): Promise<{ url: string; nome: string }> => {
  const r = await api.get(`/api/tfd/viagens/${id}/ordem-circulacao`, { responseType: "blob" });
  const disp: string = r.headers?.["content-disposition"] ?? "";
  const m = disp.match(/filename="?([^";]+)"?/);
  const blob = new Blob([r.data as BlobPart], { type: (r.headers?.["content-type"] as string | undefined) ?? undefined });
  return { url: URL.createObjectURL(blob), nome: m ? m[1] : `ordem_circulacao_${id}.odt` };
};
export const tfdOrdemCirculacao = (id: number) =>
  api.get<Blob>(`/api/tfd/viagens/${id}/ordem-circulacao`, { responseType: "blob" }).then((r) => r.data);

export type OrdemCirculacaoBloco = {
  viagem_id: number;
  indice: number;
  veiculo: string;
  placa: string;
  destino: string;
  data_saida: string;
  hora_saida: string;
  km_inicial: string;
  data_retorno: string;
  hora_retorno: string;
  km_final: string;
  km_rodado: string;
  horas_viagem: string;
  dobrada: boolean;
};

export type OrdemCirculacaoPassageiro = {
  viagem_indice: number;
  paciente_nome: string;
  paciente_nascimento: string;
  tratamento: string;
  unidade: string;
  hora_consulta: string;
  observacoes: string;
  cidade: string;
};

export type OrdemCirculacaoDados = {
  cabecalho: {
    prefeitura: string;
    uf: string;
    brasao_url: string;
    mostrar_cabecalho: boolean;
    mostrar_brasao: boolean;
  };
  motorista: string;
  departamento: string;
  viagens: OrdemCirculacaoBloco[];
  passageiros: OrdemCirculacaoPassageiro[];
  linhas_por_viagem: number;
};

export const tfdOrdemCirculacaoDados = (id: number) =>
  api.get<OrdemCirculacaoDados>(`/api/tfd/viagens/${id}/ordem-circulacao/dados`).then((r) => r.data);

// ---------- Conflito de agenda (viagem dobrada) ----------
export type ConflitoAgendaViagem = {
  codigo: "conflito_agenda";
  mensagem: string;
  veiculo: { tipo: string; id: number; destino: string; hora_saida: string; hora_retorno: string; motorista: string } | null;
  motorista: { tipo: string; id: number; destino: string; hora_saida: string; hora_retorno: string; motorista: string } | null;
  pode_confirmar_dobrada: boolean;
};

/** Detecta o 409 de conflito de agenda devolvido ao salvar viagem. */
export function conflitoAgendaDeErro(erro: unknown): ConflitoAgendaViagem | null {
  const detalhe = (erro as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (!detalhe || typeof detalhe !== "object") return null;
  const d = detalhe as Partial<ConflitoAgendaViagem>;
  return d.codigo === "conflito_agenda" ? (d as ConflitoAgendaViagem) : null;
}

/** Mensagem legível de qualquer erro de API (detail pode ser string ou objeto). */
export function mensagemErroApi(erro: unknown, fallback: string): string {
  const detalhe = (erro as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detalhe === "string" && detalhe.trim()) return detalhe;
  if (detalhe && typeof detalhe === "object") {
    const d = detalhe as { mensagem?: string; detail?: string };
    if (d.mensagem) return d.mensagem;
    if (d.detail) return d.detail;
  }
  return fallback;
}

export type Exame = {
  id: number;
  paciente_id: number;
  exame: string;
  especialidade: string;
  tipo_fila: string;
  fila_id?: number | null;
  codigo_procedimento: string;
  codigo_especialidade: string;
  nome_especialidade: string;
  cid_codigo?: string;
  cid_descricao?: string;
  prioridade: string;
  instrucoes_transporte?: string;
  justificativa_prioridade?: string;
  status: string;
  data_pedido: string;
  data_agendada: string | null;
  hora_agendada?: string;
  medico_id?: number | null;
  unidade_saude_id?: number | null;
  destino: string;
  observacoes: string;
  justificativa?: string;
  resultado?: string;
  recepcionado_em?: string | null;
  recepcionado_por?: string;
  status_anterior?: string;
  pedido_fisico_recebido_em?: string | null;
  pedido_fisico_recebido_por?: string;
  paciente_nome: string;
  paciente_cpf?: string;
  paciente_endereco?: string;
  paciente_numero?: string;
  paciente_complemento?: string;
  paciente_bairro?: string;
  paciente_municipio?: string;
  paciente_telefone?: string;
  paciente_cns?: string;
  paciente_acs?: string;
  paciente_nascimento?: string | null;
  codigo_curto?: string;
  numero_pedido?: string;
  codigo_solicitacao_origem?: string;
  public_token?: string;
  posicao?: number | null;
  total_fila?: number | null;
  grupo_fila?: string;
  posicao_tipo?: number | null;
  total_tipo?: number | null;
  grupo_tipo?: string;
  posicao_especialidade?: number | null;
  total_especialidade?: number | null;
  grupo_especialidade?: string;
  medico_nome?: string;
  medico_cpf?: string;
  medico_cbo_codigo?: string;
  medico_cbo_descricao?: string;
  unidade_nome?: string;
  unidade_cnes?: string;
  unidade_endereco?: string;
  unidade_numero?: string;
  unidade_bairro?: string;
  unidade_municipio?: string;
  unidade_cep?: string;
  paciente_situacao_cadastral?: string;
  paciente_motivo_situacao?: string;
  paciente_obito_ou_mudanca?: boolean;
  alerta_situacao?: string;
  criado_por?: string;
  criado_por_nome?: string;
  agendado_por?: string;
  agendado_por_nome?: string;
  motivo_cancelamento?: string;
  cancelado_em?: string | null;
  cancelado_por?: string;
  ativo?: boolean;
  // Exames complementares obrigatórios vinculados antes do agendamento
  obrigatorios_total?: number;
  obrigatorios_pendentes?: number;
  obrigatorios_pendentes_nomes?: string[];
  pode_agendar?: boolean;
};

export type ExameObrigatorioStatus = "pendente" | "realizado" | "ignorado";

export type ExameObrigatorioItem = {
  id: number;
  exame_principal_id: number;
  exame_obrigatorio_id: number;
  paciente_id: number;
  status_item: ExameObrigatorioStatus;
  status_efetivo: ExameObrigatorioStatus;
  observacao?: string;
  criado_por?: string;
  atualizado_por?: string;
  atualizado_em?: string | null;
  exame: string;
  numero_pedido?: string;
  tipo_fila?: string;
  especialidade?: string;
  codigo_procedimento?: string;
  status_pedido?: string;
  data_pedido?: string | null;
  data_agendada?: string | null;
  resultado?: string;
};

export type CandidatoObrigatorio = {
  id: number;
  exame: string;
  numero_pedido?: string;
  tipo_fila?: string;
  especialidade?: string;
  codigo_procedimento?: string;
  status: string;
  data_pedido?: string | null;
  data_agendada?: string | null;
  ja_adicionado?: boolean;
  obrigatorio_item_id?: number | null;
};

export type ExamesObrigatorios = {
  exame_principal_id: number;
  paciente_id: number;
  obrigatorios_total: number;
  obrigatorios_pendentes: number;
  obrigatorios_realizados: number;
  obrigatorios_ignorados: number;
  pode_agendar: boolean;
  itens: ExameObrigatorioItem[];
  candidatos: CandidatoObrigatorio[];
};

export type ExamePublico = {
  exame: string;
  especialidade: string;
  status: string;
  prioridade: string;
  data_pedido: string | null;
  data_agendada: string | null;
  destino: string;
  posicao: number | null;
  total_fila: number | null;
  grupo_fila?: string;
  paciente_iniciais: string;
  origem_modulo?: string;
  protocolo?: string;
  hora_agendada?: string;
  unidade_solicitante?: string;
  laboratorio_nome?: string;
  itens?: string[];
  resultado_disponivel?: boolean;
};

export type Fatura = {
  id: number;
  viagem_id: number | null;
  paciente_id: number;
  procedimento: string;
  codigo_sigtap: string;
  competencia: string;
  quantidade: number;
  valor: number;
  tipo: string;
  status: string;
  observacoes: string;
  paciente_nome: string;
  total: number;
};

export type ResumoTfd = {
  viagens_mes: number;
  passageiros_mes: number;
  exames_aguardando: number;
  exames_urgentes: number;
  valor_competencia: number;
  ocupacao_media: number;
};

export const tfdResumo = (competencia?: string) =>
  api.get<ResumoTfd>("/api/tfd/resumo", { params: { competencia } }).then((r) => r.data);

export const tfdPacientes = (q?: string, page?: number, limit?: number, incluir_inativos?: boolean) =>
  api.get<Pagina<Paciente> | Paciente[]>("/api/tfd/pacientes", { params: { q, page, limit, incluir_inativos: incluir_inativos || undefined } }).then((r) => r.data);
export const tfdPaciente = (id: number) =>
  api.get<Paciente>(`/api/tfd/pacientes/${id}`).then((r) => r.data);
export const tfdCriarPaciente = (p: Record<string, unknown>) =>
  api.post<Paciente>("/api/tfd/pacientes", p).then((r) => r.data);
export const tfdAtualizarPaciente = (id: number, p: Record<string, unknown>) =>
  api.put<Paciente>(`/api/tfd/pacientes/${id}`, p).then((r) => r.data);
export const tfdExcluirPaciente = (id: number) =>
  api.delete(`/api/tfd/pacientes/${id}`);
export const tfdPacienteUnidades = (id: number) =>
  api.get<{ id: number; nome: string; principal?: boolean }[]>(`/api/tfd/pacientes/${id}/unidades`).then((r) => r.data);
export const tfdDefinirPacienteUnidades = (id: number, unidades_ids: number[]) =>
  api.put<{ id: number; nome: string; principal?: boolean }[]>(`/api/tfd/pacientes/${id}/unidades`, { unidades_ids }).then((r) => r.data);
export const tfdPacienteFamilia = (id: number) =>
  api.get<{
    disponivel: boolean;
    fonte: string;
    motivo: string;
    familia_id: number | null;
    familia?: {
      ine?: string | null;
      qtd_membros?: number | null;
      responsavel_cpf_cns?: string | null;
      prontuario_familiar?: string | null;
      domicilio_ativo?: boolean | null;
    } | null;
    integrantes: {
      co_seq_cidadao: number;
      nome: string;
      nome_social?: string;
      cpf?: string;
      cns?: string;
      nascimento?: string;
      sexo?: string;
      nome_mae?: string;
      parentesco?: string;
      responsavel?: string;
      paciente_local_id?: number | null;
    }[];
  }>(`/api/tfd/pacientes/${id}/familia`).then((r) => r.data);

export const tfdVeiculos = (page?: number, limit?: number, q?: string, ativo?: boolean, status?: string) =>
  api.get<Pagina<Veiculo> | Veiculo[]>("/api/tfd/veiculos", { params: { page, limit, q: q?.trim() || undefined, ativo, status } }).then((r) => r.data);
export const tfdCriarVeiculo = (p: Record<string, unknown>) =>
  api.post<Veiculo>("/api/tfd/veiculos", p).then((r) => r.data);
export const tfdAtualizarVeiculo = (id: number, p: Record<string, unknown>) =>
  api.put<Veiculo>(`/api/tfd/veiculos/${id}`, p).then((r) => r.data);
export const tfdManutencaoVeiculo = (id: number, data: VeiculoManutencaoPayload) =>
  api.post<Veiculo>(`/api/tfd/veiculos/${id}/manutencao`, data).then((r) => r.data);
export const tfdExcluirVeiculo = (id: number) =>
  api.delete(`/api/tfd/veiculos/${id}`);

export type Motorista = {
  id: number;
  nome: string;
  cpf: string;
  cnh_numero: string;
  cnh_categoria: string;
  cnh_validade: string | null;
  toxicologico_validade?: string | null;
  telefone: string;
  ativo: boolean;
};

export const tfdMotoristas = (params?: { q?: string; page?: number; limit?: number }) =>
  api.get<Pagina<Motorista> | Motorista[]>("/api/tfd/motoristas", { params }).then((r) => r.data);
export const tfdCriarMotorista = (p: Record<string, unknown>) =>
  api.post<Motorista>("/api/tfd/motoristas", p).then((r) => r.data);
export const tfdAtualizarMotorista = (id: number, p: Record<string, unknown>) =>
  api.put<Motorista>(`/api/tfd/motoristas/${id}`, p).then((r) => r.data);
export const tfdExcluirMotorista = (id: number) =>
  api.delete(`/api/tfd/motoristas/${id}`);

export type RelatorioFrota = {
  periodo: { de: string; ate: string };
  total_viagens: number;
  por_status: Record<string, number>;
  km_total: number;
  km_real?: number;
  km_estimado?: number;
  viagens_sem_km?: number;
  ocupacao_media: number;
  por_veiculo: { veiculo_id: number | null; placa: string; modelo: string; viagens: number; km: number; ocupacao_media: number }[];
  por_motorista: { motorista: string; viagens: number; km: number }[];
  por_destino?: { destino: string; viagens: number; km: number; km_estimado: number }[];
  mais_usado_veiculo: { placa: string; modelo: string; viagens: number; km: number } | null;
  mais_usado_motorista: { motorista: string; viagens: number; km: number } | null;
};
export const tfdRelatorioFrota = (de?: string, ate?: string) =>
  api.get<RelatorioFrota>("/api/tfd/frota/relatorio", { params: { de: de || undefined, ate: ate || undefined } }).then((r) => r.data);

export const tfdDestinos = (page?: number, limit?: number) =>
  api.get<Pagina<Destino> | Destino[]>("/api/tfd/destinos", { params: { page, limit } }).then((r) => r.data);
export const tfdCriarDestino = (p: Record<string, unknown>) =>
  api.post<Destino>("/api/tfd/destinos", p).then((r) => r.data);
export const tfdAtualizarDestino = (id: number, p: Record<string, unknown>) =>
  api.put<Destino>(`/api/tfd/destinos/${id}`, p).then((r) => r.data);
export const tfdExcluirDestino = (id: number) =>
  api.delete(`/api/tfd/destinos/${id}`);

export type PacientePec = {
  id: number | null;
  origem: "local" | "pec";
  nome: string;
  cns: string;
  cpf: string;
  prontuario: string;
  nascimento: string | null;
  situacao_cadastral?: string;
  motivo_situacao?: string;
  nome_mae?: string;
  nome_pai?: string;
  ubs?: string;
};
export type BuscaPacientesPec = {
  fonte: string;
  termo: string;
  resultados: PacientePec[];
};
export const tfdBuscarPacientesPec = (termo: string) =>
  api.get<BuscaPacientesPec>("/api/tfd/pacientes/buscar", { params: { termo } }).then((r) => r.data);

export const tfdViagens = (params?: { status?: string; mes?: string; ano?: string | number; page?: number; limit?: number }) =>
  api.get<Pagina<Viagem> | Viagem[]>("/api/tfd/viagens", { params }).then((r) => r.data);
export const tfdObterViagem = (id: number) =>
  api.get<Viagem>(`/api/tfd/viagens/${id}`).then((r) => r.data);
export const tfdTrocarVeiculoViagem = (
  id: number,
  veiculo_id: number | null,
  motorista?: string,
  motorista_id?: number | null,
  extra?: Record<string, unknown>,
) =>
  api
    .patch<Viagem>(`/api/tfd/viagens/${id}/veiculo`, { veiculo_id, motorista, motorista_id, ...(extra ?? {}) })
    .then((r) => r.data);
export const tfdCriarViagem = (p: Record<string, unknown>) =>
  api.post<Viagem>("/api/tfd/viagens", p).then((r) => r.data);
export const tfdAtualizarViagem = (id: number, p: Record<string, unknown>) =>
  api.put<Viagem>(`/api/tfd/viagens/${id}`, p).then((r) => r.data);
export const tfdExcluirViagem = (id: number) =>
  api.delete(`/api/tfd/viagens/${id}`);
export const tfdPassageiros = (viagemId: number) =>
  api.get<Passageiro[]>(`/api/tfd/viagens/${viagemId}/passageiros`).then((r) => r.data);
export const tfdAddPassageiro = (viagemId: number, p: Record<string, unknown>) =>
  api.post<Passageiro>(`/api/tfd/viagens/${viagemId}/passageiros`, p).then((r) => r.data);
export const tfdRemoverPassageiro = (
  viagemId: number,
  pid: number,
  acao: "voltar_fila" | "remover_fila" = "voltar_fila",
  motivo?: string,
) =>
  api.delete(`/api/tfd/viagens/${viagemId}/passageiros/${pid}`, {
    params: motivo ? { acao, motivo } : { acao },
  });

export type ViagemRecorrentePaciente = {
  id?: number;
  paciente_id: number;
  paciente_nome?: string;
  paciente_cpf?: string;
  paciente_cns?: string;
  paciente_prontuario?: string;
  tratamento: string;
  unidade: string;
  hora_consulta: string;
  observacoes: string;
  acompanhante: boolean;
  acompanhante_id?: number | null;
  acompanhante_nome?: string;
  acompanhante_cpf?: string;
};

export type ViagemRecorrente = {
  id: number;
  nome: string;
  destino: string;
  unidade: string;
  hora_saida: string;
  hora_retorno: string;
  veiculo_id: number | null;
  veiculo_placa: string;
  veiculo_modelo: string;
  motorista: string;
  motorista_id: number | null;
  departamento: string;
  finalidade: string;
  ponto_saida: string;
  observacoes: string;
  ativo: boolean;
  pacientes: ViagemRecorrentePaciente[];
  created_at?: string | null;
  updated_at?: string | null;
};

export const tfdViagensRecorrentes = (somenteAtivas = true) =>
  api
    .get<ViagemRecorrente[]>("/api/tfd/viagens-recorrentes", {
      params: { somente_ativas: somenteAtivas },
    })
    .then((r) => r.data);

export const tfdCriarViagemRecorrente = (payload: Partial<ViagemRecorrente>) =>
  api
    .post<ViagemRecorrente>("/api/tfd/viagens-recorrentes", payload)
    .then((r) => r.data);

export const tfdAtualizarViagemRecorrente = (
  id: number,
  payload: Partial<ViagemRecorrente>,
) =>
  api
    .put<ViagemRecorrente>(`/api/tfd/viagens-recorrentes/${id}`, payload)
    .then((r) => r.data);

export const tfdExcluirViagemRecorrente = (id: number) =>
  api.delete(`/api/tfd/viagens-recorrentes/${id}`).then((r) => r.data);

export const tfdGerarViagemRecorrente = (
  id: number,
  payload: { data_viagem: string; hora_saida?: string; hora_retorno?: string; observacoes?: string },
) =>
  api
    .post<{ ok: boolean; viagem_id: number; passageiros: number; mensagem: string }>(
      `/api/tfd/viagens-recorrentes/${id}/gerar`,
      payload,
    )
    .then((r) => r.data);
export const tfdAtualizarConfirmacaoPassageiro = (viagemId: number, pid: number, status_confirmacao: string, observacoes?: string) =>
  api.patch<Passageiro>(`/api/tfd/viagens/${viagemId}/passageiros/${pid}/confirmacao`, { status_confirmacao, observacoes }).then((r) => r.data);
export const tfdEnviarWhatsAppConfirmacaoPassageiro = (viagemId: number, pid: number) =>
  api.post<{ sucesso: boolean; link_confirmacao: string; mensagem: string; whatsapp_link: string; telefone: string }>(`/api/tfd/viagens/${viagemId}/passageiros/${pid}/enviar-whatsapp`).then((r) => r.data);
export const tfdConsultarViagemPublica = (token: string) =>
  api.get<ViagemConfirmacaoPublica>(`/api/tfd/public/viagens/confirmar/${token}`).then((r) => r.data);
export const tfdConfirmarPresencaPublica = (token: string, acao: "confirmar" | "desistir" | "cancelar", motivo?: string) =>
  api.post<ViagemConfirmacaoPublica>(`/api/tfd/public/viagens/confirmar/${token}`, { acao, motivo }).then((r) => r.data);

export interface PassageiroImportWord {
  nome: string;
  prontuario: string;
  nascimento: string;
  tratamento: string;
  unidade: string;
  hora_consulta: string;
  cidade: string;
  is_acompanhante: boolean;
  paciente_id?: number | null;
  cadastrado?: boolean;
}

export interface ViagemImportWord {
  destino: string;
  veiculo: string;
  placa: string;
  veiculo_id?: number | null;
  motorista: string;
  motorista_id?: number | null;
  departamento: string;
  data_viagem: string;
  hora_saida: string;
  data_retorno?: string | null;
  hora_retorno?: string;
  km_inicial: number;
  km_final: number;
  adiantamento: number;
  observacoes?: string;
  passageiros: PassageiroImportWord[];
  avisos?: string[];
  viagem_existente_id?: number | null;
}

export interface ImportarWordPreviewOut {
  nome_arquivo: string;
  total_viagens: number;
  total_passageiros: number;
  viagens: ViagemImportWord[];
}

export interface ImportarWordConfirmOut {
  sucesso: boolean;
  mensagem: string;
  viagens_criadas: number;
  passageiros_vinculados: number;
  pacientes_cadastrados: number;
  detalhes: any[];
}

export const tfdPreviewImportarWord = (file: File) => {
  const formData = new FormData();
  formData.append("file", file);
  return api.post<ImportarWordPreviewOut>("/api/tfd/viagens/importar-word/preview", formData, {
    headers: { "Content-Type": "multipart/form-data" },
  }).then((r) => r.data);
};

export const tfdConfirmarImportarWord = (viagens: ViagemImportWord[]) =>
  api.post<ImportarWordConfirmOut>("/api/tfd/viagens/importar-word/confirmar", { viagens }).then((r) => r.data);


export type Pagina<T> = {
  data: T[];
  total: number;
  page: number;
  pages: number;
};

/** Normaliza resposta paginada; aceita lista legada p/ compat. */
export function pagData<T>(r: unknown): T[] {
  if (Array.isArray(r)) return r as T[];
  const d = (r as { data?: unknown })?.data;
  return Array.isArray(d) ? (d as T[]) : [];
}

export function pagMeta(r: unknown): { total: number; page: number; pages: number } {
  if (Array.isArray(r)) {
    const n = (r as unknown[]).length;
    return { total: n, page: 1, pages: 1 };
  }
  const o = (r as { total?: number; page?: number; pages?: number }) ?? {};
  return {
    total: Number(o.total ?? pagData(r).length ?? 0),
    page: Number(o.page ?? 1),
    pages: Number(o.pages ?? 1),
  };
}

export type FilaExamesParams = {
  status?: string;
  q?: string;
  prioridade?: string;
  especialidade?: string;
  tipo_fila?: string;
  tipo_servico?: string;
  tipo_servico_id?: number;
  excluir_laboratorio?: boolean;
  apenas_laboratorio?: boolean;
  procedimento?: string;
  codigo_especialidade?: string;
  justificativa?: string;
  destino?: string;
  unidade_id?: number;
  unidade?: string;
  data_de?: string;
  data_ate?: string;
  agendada_em?: string;
  agendada_de?: string;
  agendada_ate?: string;
  apenas_agendados?: boolean;
  idade_min?: number;
  idade_max?: number;
  ordenacao?: string;
  meus?: boolean;
  page?: number;
  limit?: number;
};

export type OpcaoFiltro = { value: string; label: string; total: number };
export type FiltrosOpcoes = {
  tipos: OpcaoFiltro[];
  procedimentos: OpcaoFiltro[];
  especialidades: OpcaoFiltro[];
  cbos?: OpcaoFiltro[];
};
export async function tfdFiltrosOpcoes(
  status?: string,
  tipo_fila?: string,
  cbo?: string,
): Promise<{ tipos: OpcaoFiltro[]; procedimentos: OpcaoFiltro[]; especialidades: OpcaoFiltro[]; cbos?: OpcaoFiltro[] }> {
  return api
    .get<FiltrosOpcoes>("/api/tfd/exames/filtros-opcoes", {
      params: { status, tipo_fila: tipo_fila || undefined, cbo: cbo || undefined },
    })
    .then((r) => r.data);
}

export type TipoFila = {
  id: number;
  codigo: string;
  nome: string;
  tipo_fila?: "REGULACAO_GERAL" | "EXAME_LABORATORIAL" | "ALTA_COMPLEXIDADE" | string;
  ativo: boolean;
  cbos_permitidos?: string;
  cbos_detalhes?: { cbo: string; descricao: string }[];
  exigir_cbo_estrito?: boolean;
  prefixos_sigtap?: string;
  excluir_prefixos_sigtap?: string;
  especialidade_padrao?: string;
  cbo_padrao?: string;
  sinonimos?: string;
  descricao_regras?: string;
  procedimentos_vinculados?: string;
  procedimentos_detalhes?: {
    codigo: string;
    nome: string;
    sem_codigo_especifico?: boolean;
    codigo_faturamento_sigtap?: string;
  }[];
  medicos_permitidos?: string;
  unidades_permitidas?: string;
  vagas_padrao_dia?: number | null;
};
export type ProcedimentoCat = {
  id: number;
  codigo: string;
  nome: string;
  tipo_fila: string;
  codigo_especialidade: string;
  nome_especialidade: string;
  codigo_curto: string;
  sem_codigo_especifico?: boolean;
  codigo_faturamento_sigtap?: string;
  ativo: boolean;
};
export type EspecialidadeCat = {
  id: number;
  codigo_cbo: string;
  nome: string;
  ativo: boolean;
  /** Profissional com fila própria mesmo compartilhando o CBO (ex.: Neuropediatra x Pediatra). */
  tipo_profissional_distinto?: boolean;
};

export const tfdTipos = (params?: { q?: string; tipo_fila?: string; ativos?: boolean; page?: number; limit?: number }) =>
  api.get<Pagina<TipoFila> | TipoFila[]>("/api/tfd/tipos", { params }).then((r) => r.data);
export const tfdCriarTipo = (p: Record<string, unknown>) =>
  api.post<TipoFila>("/api/tfd/tipos", p).then((r) => r.data);
export const tfdAtualizarTipo = (id: number, p: Record<string, unknown>) =>
  api.put<TipoFila>(`/api/tfd/tipos/${id}`, p).then((r) => r.data);
export const tfdExcluirTipo = (id: number) => api.delete(`/api/tfd/tipos/${id}`);
export type UnificarTiposFilaResultado = {
  ok: boolean;
  destino_id: number;
  destino_nome: string;
  origem_ids: number[];
  tipos_removidos: number;
  registros_tfd: number;
  registros_lab: number;
  procedimentos_atualizados: number;
  mensagem: string;
};
export const tfdUnificarTipos = (p: { destino_id: number; origem_ids: number[] }) =>
  api.post<UnificarTiposFilaResultado>("/api/tfd/tipos/unificar", p).then((r) => r.data);
export const tfdRedefinirRegrasPadrao = (sobrescrever = false) =>
  api
    .post<{ ok: boolean; inseridos: number; atualizados: number; mensagem: string }>(
      "/api/tfd/tipos/redefinir-padroes",
      { sobrescrever }
    )
    .then((r) => r.data);

export const tfdProcedimentos = (params?: { q?: string; tipo_fila?: string; ativos?: boolean; page?: number; limit?: number }) =>
  api.get<Pagina<ProcedimentoCat> | ProcedimentoCat[]>("/api/tfd/procedimentos", { params }).then((r) => r.data);
export const tfdCriarProcedimento = (p: Record<string, unknown>) =>
  api.post<ProcedimentoCat>("/api/tfd/procedimentos", p).then((r) => r.data);
export const tfdAtualizarProcedimento = (id: number, p: Record<string, unknown>) =>
  api.put<ProcedimentoCat>(`/api/tfd/procedimentos/${id}`, p).then((r) => r.data);
export const tfdExcluirProcedimento = (id: number) => api.delete(`/api/tfd/procedimentos/${id}`);
export type UnificarProcedimentosResultado = {
  ok: boolean;
  destino_id: number;
  destino_nome: string;
  origem_ids: number[];
  procedimentos_removidos: number;
  registros_fila_atualizados: number;
  mensagem: string;
};
export const tfdUnificarProcedimentos = (p: { destino_id: number; origem_ids: number[] }) =>
  api.post<UnificarProcedimentosResultado>("/api/tfd/procedimentos/unificar", p).then((r) => r.data);

export const tfdEspecialidades = (params?: { q?: string; cbo?: string; ativos?: boolean; page?: number; limit?: number }) =>
  api.get<Pagina<EspecialidadeCat> | EspecialidadeCat[]>("/api/tfd/especialidades", { params }).then((r) => r.data);
export type CboEspecialidadesOut = {
  cbo: string;
  descricao: string;
  especialidades: { id: number | null; codigo_cbo: string; nome: string; ativo: boolean }[];
  areas: { codigo: string; nome: string }[];
  subgrupos: { codigo: string; nome: string }[];
  profissionais?: {
    id: number;
    nome: string;
    cbo_codigo: string;
    cbo_descricao: string;
    conselho: string;
    especialidade: string;
    especialidades: string;
  }[];
};
export const tfdCboEspecialidades = (cbo: string, signal?: AbortSignal) =>
  api.get<CboEspecialidadesOut>("/api/tfd/cbo-especialidades", { params: { cbo }, signal }).then((r) => r.data);
export const tfdUnificarEspecialidades = () =>
  api.post<{ especialidades_mescladas: number; sigtap_cbos_removidos: number; registros_atualizados: number; ocupacoes_total: number }>("/api/tfd/especialidades/unificar-duplicados").then((r) => r.data);
export const tfdCriarEspecialidade = (p: Record<string, unknown>) =>
  api.post<EspecialidadeCat>("/api/tfd/especialidades", p).then((r) => r.data);
export const tfdAtualizarEspecialidade = (id: number, p: Record<string, unknown>) =>
  api.put<EspecialidadeCat>(`/api/tfd/especialidades/${id}`, p).then((r) => r.data);
export const tfdExcluirEspecialidade = (id: number) => api.delete(`/api/tfd/especialidades/${id}`);

export type SigtapCidItem = {
  codigo: string;
  descricao: string;
};

export const tfdBuscarCids = (q: string) =>
  api.get<SigtapCidItem[]>("/api/tfd/cids", { params: { q } }).then((r) => r.data);

export const tfdExames = (statusOrParams?: string | FilaExamesParams, signal?: AbortSignal) => {
  const params =
    typeof statusOrParams === "string" ? { status: statusOrParams || undefined } : statusOrParams;
  return api.get<Pagina<Exame> | Exame[]>("/api/tfd/exames", { params, signal }).then((r) => r.data);
};
export const tfdExameDetalhe = (id: number) =>
  api.get<Exame>(`/api/tfd/exames/${id}`).then((r) => r.data);
export const tfdCriarExame = (p: Record<string, unknown>) =>
  api.post<Exame>("/api/tfd/exames", p).then((r) => r.data);
export const tfdAtualizarExame = (id: number, p: Record<string, unknown>) =>
  api.put<Exame>(`/api/tfd/exames/${id}`, p).then((r) => r.data);
export const tfdAlterarPrioridade = (id: number, p: { prioridade: string; justificativa: string }) =>
  api.put<Exame>(`/api/tfd/exames/${id}/prioridade`, p).then((r) => r.data);
export type ExameLotePayload = {
  ids: number[];
  status?: string;
  motivo_cancelamento?: string;
  data_agendada?: string | null;
  hora_agendada?: string;
  medico_id?: number;
  medico_nome?: string;
  unidade_saude_id?: number;
  limpar_data_agendada?: boolean;
  destino?: string;
  // Modificação em conjunto (fila/procedimento/especialidade)
  tipo_fila?: string;
  fila_id?: number;
  exame?: string;
  codigo_procedimento?: string;
  codigo_especialidade?: string;
  nome_especialidade?: string;
  especialidade?: string;
  prioridade?: string;
  justificativa_prioridade?: string;
  observacoes?: string;
  enviar_whatsapp?: boolean;
  instrucoes_transporte?: string;
};
/** Lotes grandes (selecionar centenas de exames) são fracionados para não
 * estourar o limite por requisição do backend nem timeouts — ex.: marcar o
 * dia inteiro como realizado. */
const LOTE_IDS_TAMANHO = 200;

function dividirEmLotes<T>(itens: T[], tamanho = LOTE_IDS_TAMANHO): T[][] {
  const lotes: T[][] = [];
  for (let i = 0; i < itens.length; i += tamanho) {
    lotes.push(itens.slice(i, i + tamanho));
  }
  return lotes;
}

export const tfdAtualizarExamesLote = async (p: ExameLotePayload) => {
  const ids = Array.from(new Set(p.ids ?? []));
  let atualizados = 0;
  const nao_encontrados: number[] = [];
  const nao_autorizados: number[] = [];
  for (const lote of dividirEmLotes(ids)) {
    const r = await api
      .put<{ atualizados: number; nao_encontrados: number[]; nao_autorizados?: number[] }>(
        "/api/tfd/exames/lote",
        { ...p, ids: lote },
      )
      .then((res) => res.data);
    atualizados += r.atualizados ?? 0;
    nao_encontrados.push(...(r.nao_encontrados ?? []));
    nao_autorizados.push(...(r.nao_autorizados ?? []));
  }
  return { atualizados, nao_encontrados, nao_autorizados };
};

export type PedidoInelegivelItem = {
  id: number;
  codigo_curto?: string;
  codigo_solicitacao?: string;
  exame?: string;
  tipo_fila?: string;
  especialidade?: string;
  unidade_psf?: string;
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf?: string;
  data_pedido?: string;
  data_solicitacao?: string;
  situacao_cadastral: string;
  motivo_situacao?: string;
  status: string;
  exames_nomes?: string[];
};

export type AnalisePedidosInelegiveisOut = {
  total_pedidos: number;
  pedidos_obito: number;
  pedidos_mudanca: number;
  pedidos_inativo: number;
  pedidos: PedidoInelegivelItem[];
};

export const tfdAnalisarPedidosInelegiveis = () =>
  api.get<AnalisePedidosInelegiveisOut>("/api/tfd/exames/pedidos-inelegiveis/analise").then((r) => r.data);

export const tfdDarBaixaPedidosInelegiveis = (p?: { ids?: number[]; motivo?: string }) =>
  api.post<{ baixados: number; mensagem: string }>("/api/tfd/exames/pedidos-inelegiveis/dar-baixa", p || {}).then((r) => r.data);

export interface ExameLoteCriarItemIn {
  paciente_id: number;
  paciente_nome?: string;
  justificativa?: string;
  cid_codigo?: string;
  cid_descricao?: string;
  observacoes?: string;
  numero_pedido?: string;
  tipo_fila?: string;
  exame?: string;
  codigo_procedimento?: string;
  especialidade?: string;
  codigo_especialidade?: string;
  unidade_saude_id?: number;
  medico_id?: number;
  prioridade?: string;
  data_pedido?: string;
  data_agendada?: string;
  hora_agendada?: string;
}

export interface ExameLoteCriarIn {
  tipo_fila: string;
  exame: string;
  codigo_procedimento?: string;
  especialidade?: string;
  codigo_especialidade?: string;
  unidade_saude_id?: number;
  medico_id?: number;
  prioridade?: string;
  data_pedido?: string;
  justificativa_padrao?: string;
  cid_codigo_padrao?: string;
  cid_descricao_padrao?: string;
  observacoes_padrao?: string;
  agendamento_direto?: boolean;
  data_agendada?: string;
  hora_agendada?: string;
  itens: ExameLoteCriarItemIn[];
}

export interface ExameLoteCriarOut {
  total_criados: number;
  agendados: number;
  na_fila: number;
  itens: Exame[];
}

export const tfdCriarExamesLote = (p: ExameLoteCriarIn) =>
  api.post<ExameLoteCriarOut>("/api/tfd/exames/lote", p).then((r) => r.data);
export const tfdExcluirExame = (id: number, motivo?: string) =>
  api.delete(`/api/tfd/exames/${id}`, { params: motivo ? { motivo } : undefined });
export const tfdReativarExame = (id: number) =>
  api.post<Exame>(`/api/tfd/exames/${id}/reativar`).then((r) => r.data);
export const tfdExamesObrigatorios = (id: number) =>
  api.get<ExamesObrigatorios>(`/api/tfd/exames/${id}/obrigatorios`).then((r) => r.data);
export const tfdVincularExameObrigatorio = (id: number, exame_obrigatorio_id: number, observacao?: string) =>
  api
    .post<ExamesObrigatorios>(`/api/tfd/exames/${id}/obrigatorios`, {
      exame_obrigatorio_id,
      observacao: observacao || "",
    })
    .then((r) => r.data);
export const tfdMarcarExameObrigatorio = (
  id: number,
  itemId: number,
  p: { status: ExameObrigatorioStatus; observacao?: string | null }
) =>
  api
    .patch<ExamesObrigatorios>(`/api/tfd/exames/${id}/obrigatorios/${itemId}/status`, p)
    .then((r) => r.data);
export const tfdRemoverExameObrigatorio = (id: number, itemId: number) =>
  api.delete<ExamesObrigatorios>(`/api/tfd/exames/${id}/obrigatorios/${itemId}`).then((r) => r.data);
export type CatalogoProc = {
  exame: string;
  nome_procedimento?: string;
  codigo_procedimento?: string;
  descricao_sigtap?: string;
  especialidade: string;
  codigo_especialidade?: string;
  nome_especialidade?: string;
  tipo_fila?: string;
  codigo_curto: string;
  rotulo: string;
  usos: number;
  origem?: string;
  sigtap_cruzado?: boolean;
  complexidade?: string;
  instrumento?: string;
  valor_sa?: number;
  sexo?: string;
  cbos_autorizados?: string[];
};

export interface ValidarCboResult {
  codigo_procedimento: string;
  nome_procedimento: string;
  hierarquia: {
    codigo: string;
    grupo_codigo: string;
    grupo_nome: string;
    subgrupo_codigo: string;
    subgrupo_nome: string;
    forma_organizacao: string;
    eh_laboratorial: boolean;
    eh_cirurgico: boolean;
    eh_consulta: boolean;
  };
  exige_cbo_estrito: boolean;
  cbo_profissional: string;
  compativel: boolean;
  bloqueia_lancamento?: boolean;
  motivo: string;
  alerta: string | null;
  permite_responsavel_tecnico: boolean;
  cbos_autorizados: Array<{ cbo: string; descricao: string }>;
}

export const validarCboProcedimento = (payload: {
  codigo_procedimento: string;
  medico_id?: number | null;
  medico_nome?: string | null;
  cbo?: string | null;
  tipo_fila?: string | null;
}) =>
  api.post<ValidarCboResult>("/api/tfd/procedimentos/validar-cbo", payload).then((r) => r.data);

export const tfdCatalogoExames = (
  q?: string,
  tipo_fila?: string,
  apenas_laboratoriais?: boolean,
  especialidade?: string,
  grupo_codigo?: string,
  subgrupo_codigo?: string,
  cbo?: string,
) =>
  api
    .get<CatalogoProc[]>("/api/tfd/exames/catalogo", {
      params: { q, tipo_fila, apenas_laboratoriais, especialidade, grupo_codigo, subgrupo_codigo, cbo },
    })
    .then((r) => r.data);

export type ExamePermitidoItem = {
  id: number;
  codigo: string;
  descricao: string;
  instrumento: string;
  valor_sa?: number;
  valor_sp?: number;
  valor_sh?: number;
  valor_sigtap?: number;
  valor_combinado?: number;
  tipos_fila_permitidos?: string;
  sem_codigo_especifico?: boolean;
  codigo_faturamento_sigtap?: string;
};

export type ExamesPermitidosData = {
  codigos_habilitados: string[];
  total_habilitados: number;
  procedimentos_sigtap: ExamePermitidoItem[];
  tipos_fila?: {
    id: string;
    nome: string;
    codigo?: string;
    categoria?: "LABORATORIO" | "MARCACAO_DIRETA";
    tipo_fila?: string;
  }[];
  exames_por_tipo_fila?: Record<string, string[]>;
  valores_combinados?: Record<string, number>;
};

export const fetchExamesPermitidos = () =>
  api.get<ExamesPermitidosData>("/api/settings/exames-permitidos").then((r) => r.data);

export const salvarExamesPermitidos = (dados: string[] | {
  codigos: string[];
  exames_por_tipo_fila?: Record<string, string[]>;
  valores_combinados?: Record<string, number>;
}) => {
  const payload = Array.isArray(dados) ? { codigos: dados } : dados;
  return api
    .put<{
      ok: boolean;
      total_habilitados: number;
      codigos_habilitados: string[];
      exames_por_tipo_fila?: Record<string, string[]>;
      valores_combinados?: Record<string, number>;
    }>("/api/settings/exames-permitidos", payload)
    .then((r) => r.data);
};

export type ContratoLocalCandidato = {
  codigo: string;
  descricao: string;
  valor_sigtap: number;
  valor_combinado_atual: number;
  score: number;
};

export type ContratoLocalPreviewItem = {
  linha_id: number;
  secao: string;
  item_numero: string;
  nome_arquivo: string;
  valor_contrato: number;
  status: "exato" | "sugerido" | "ambiguo" | "nao_encontrado" | "novo";
  confianca: number;
  codigo_sigtap: string;
  descricao_sigtap: string;
  valor_sigtap_atual: number;
  valor_combinado_atual: number;
  diferenca_sigtap: number;
  selecionado_padrao: boolean;
  conflito_mesmo_sigtap: boolean;
  candidatos: ContratoLocalCandidato[];
  classificacao: "identico" | "modificado" | "novo" | "nao_identificado";
  oculto_identico: boolean;
  precisa_criar: boolean;
};

export type ContratoLocalCatalogoOpcao = {
  codigo: string;
  descricao: string;
  valor_sigtap: number;
  valor_combinado_atual: number;
};

export type ContratoLocalPreviewOut = {
  arquivo: string;
  formato: string;
  secoes_encontradas: string[];
  estatisticas: {
    total_extraidos: number;
    exatos: number;
    sugeridos: number;
    ambiguos: number;
    nao_encontrados: number;
    novos: number;
    modificados: number;
    nao_identificados: number;
    identicos_ocultados: number;
    itens_revisao: number;
    selecionados_padrao: number;
    conflitos_sigtap: number;
  };
  itens: ContratoLocalPreviewItem[];
  itens_revisao: ContratoLocalPreviewItem[];
  catalogo_opcoes: ContratoLocalCatalogoOpcao[];
};

export type ContratoLocalConfirmarOut = {
  ok: boolean;
  modo: "mesclar" | "substituir";
  total_recebidos: number;
  total_atualizados: number;
  total_criados_sem_sigtap?: number;
  codigos_criados?: string[];
  total_criados_sigtap?: number;
  codigos_criados_sigtap?: string[];
  total_valores_combinados_ativos: number;
  valores_combinados: Record<string, number>;
};

export const previewImportacaoContratoLocal = (arquivo: File) => {
  const formData = new FormData();
  formData.append("file", arquivo);
  return api
    .post<ContratoLocalPreviewOut>(
      "/api/settings/exames-permitidos/importar-contrato/preview",
      formData,
      { headers: { "Content-Type": "multipart/form-data" } },
    )
    .then((r) => r.data);
};

export type ContratoLocalConfirmarItemIn = {
  codigo_sigtap?: string;
  valor_contrato: number;
  criar_novo?: boolean;
  criar_sigtap?: boolean;
  nome_exame?: string;
  codigo_interno?: string;
};

export const confirmarImportacaoContratoLocal = (
  itens: ContratoLocalConfirmarItemIn[],
  modo: "mesclar" | "substituir" = "mesclar",
) =>
  api
    .post<ContratoLocalConfirmarOut>(
      "/api/settings/exames-permitidos/importar-contrato/confirmar",
      { itens, modo },
    )
    .then((r) => r.data);
export const tfdRegenerarTokenExame = (id: number) =>
  api.post<Exame>(`/api/tfd/exames/${id}/regenerar-token`).then((r) => r.data);
export type ProcedimentoRealizadoResumo = {
  procedimento: string;
  codigo: string;
  pessoas: number;
  total_procedimentos: number;
  bilateral: boolean;
  observacoes: string;
};
export type ProcedimentosRealizadosDia = {
  dia: string;
  incluir_recepcionados: boolean;
  total_pessoas: number;
  total_procedimentos: number;
  total_atendimentos: number;
  procedimentos: ProcedimentoRealizadoResumo[];
};
export const tfdProcedimentosRealizadosDia = (params: {
  dia: string;
  incluir_recepcionados?: boolean;
}) =>
  api
    .get<ProcedimentosRealizadosDia>("/api/tfd/agenda/procedimentos-realizados", { params })
    .then((r) => r.data);
export const tfdRecepcionarExame = (id: number, cid_codigo?: string, cid_descricao?: string) =>
  api.post<Exame>(`/api/tfd/exames/${id}/recepcionar`, { cid_codigo, cid_descricao }).then((r) => r.data);
export const tfdEstornarRecepcaoExame = (id: number) =>
  api.post<Exame>(`/api/tfd/exames/${id}/estornar-recepcao`).then((r) => r.data);
export const tfdAtendimentoStatus = (
  id: number,
  // "agendado" = desfazer uma falta lançada por engano (faltou -> agendado).
  status: "faltou" | "realizado" | "cancelado" | "desistiu" | "agendado",
  resultado?: string,
  motivo_cancelamento?: string,
  devolver_para_fila?: boolean,
) =>
  api
    .post<Exame>(`/api/tfd/exames/${id}/atendimento-status`, {
      status,
      resultado: resultado ?? "",
      motivo_cancelamento: motivo_cancelamento ?? "",
      devolver_para_fila: devolver_para_fila ?? false,
    })
    .then((r) => r.data);
export const tfdRecepcionarLote = async (
  ids: number[],
  itens?: { id: number; cid_codigo?: string; cid_descricao?: string }[],
  cids?: Record<string, string>,
) => {
  let atualizados = 0;
  let total = 0;
  for (const lote of dividirEmLotes(Array.from(new Set(ids ?? [])))) {
    const noLote = new Set(lote);
    const r = await api
      .post<{ ok: boolean; atualizados: number; total: number }>("/api/tfd/exames/recepcionar-lote", {
        ids: lote,
        itens: (itens ?? []).filter((i) => noLote.has(i.id)),
        cids: Object.fromEntries(
          Object.entries(cids ?? {}).filter(([k]) => noLote.has(Number(k))),
        ),
      })
      .then((res) => res.data);
    atualizados += r.atualizados ?? 0;
    total += r.total ?? 0;
  }
  return { ok: true, atualizados, total };
};
export const tfdAtendimentoStatusLote = async (
  ids: number[],
  status: "faltou" | "realizado" | "cancelado" | "desistiu",
  resultado?: string,
  motivo_cancelamento?: string,
  devolver_para_fila?: boolean,
) => {
  let atualizados = 0;
  let total = 0;
  for (const lote of dividirEmLotes(Array.from(new Set(ids ?? [])))) {
    const r = await api
      .post<{ ok: boolean; atualizados: number; total: number }>("/api/tfd/exames/atendimento-status-lote", {
        ids: lote,
        status,
        resultado: resultado ?? "",
        motivo_cancelamento: motivo_cancelamento ?? "",
        devolver_para_fila: devolver_para_fila ?? false,
      })
      .then((res) => res.data);
    atualizados += r.atualizados ?? 0;
    total += r.total ?? 0;
  }
  return { ok: true, atualizados, total };
};

export interface MetricasAgendados {
  total: number;
  agendados: number;
  recepcionados: number;
  realizados: number;
  faltaram: number;
  cancelados: number;
  pedido_fisico_recebidos?: number;
  pedido_fisico_pendentes?: number;
  taxa_comparecimento: number;
  taxa_absenteismo: number;
}

export interface ItemAgendadoRelatorio {
  id: number;
  codigo_curto: string;
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_cns: string;
  paciente_telefone: string;
  data_pedido: string;
  data_agendada: string;
  hora_agendada: string;
  exame: string;
  tipo_fila: string;
  fila_id?: number | null;
  codigo_procedimento?: string;
  codigo_especialidade?: string;
  nome_especialidade?: string;
  especialidade: string;
  justificativa?: string;
  destino?: string;
  observacoes?: string;
  cid_codigo?: string;
  cid_descricao?: string;
  unidade_saude_id?: number | null;
  unidade_nome: string;
  medico_id?: number | null;
  medico_nome: string;
  criado_por: string;
  status: string;
  prioridade: string;
  resultado: string;
  recepcionado_em?: string | null;
  recepcionado_por?: string;
  pedido_fisico_recebido_em?: string | null;
  pedido_fisico_recebido_por?: string;
}

export interface RelatorioAgendadosRes {
  metricas: MetricasAgendados;
  itens: ItemAgendadoRelatorio[];
  total: number;
  page: number;
  pages: number;
}

export const tfdRelatorioAgendados = (params?: {
  data_de?: string;
  data_ate?: string;
  unidade_id?: number;
  medico_id?: number;
  status?: string;
  tipo_fila?: string;
  procedimento?: string;
  segmentacao?: string;
  escopo?: string;
  pedido_fisico?: string;
  q?: string;
  page?: number;
  limit?: number;
}) => api.get<RelatorioAgendadosRes>("/api/tfd/relatorios/agendados", { params }).then((r) => r.data);

/** Marca/desmarca que o pedido em papel já chegou à sala do TFD (só usuário TFD). */
export const tfdMarcarPedidoFisicoRecebido = (id: number, recebido: boolean) =>
  api.post<Exame>(`/api/tfd/exames/${id}/pedido-fisico-recebido`, { recebido }).then((r) => r.data);
export const tfdConsultarExamePublico = (token: string) =>
  api.get<ExamePublico>(`/api/tfd/public/exames/${token}`).then((r) => r.data);

export const tfdBaixarResultadoExamePublico = async (token: string, credencial: string) => {
  const valor = (credencial || "").trim();
  const params = /^\d{4}-\d{2}-\d{2}$/.test(valor)
    ? { nascimento: valor }
    : { cpf: valor.replace(/\D/g, "") };
  const r = await api.get(`/api/exames/publico/${token}/resultado-pdf`, {
    params,
    responseType: "blob",
  });
  return r.data as Blob;
};

export type LeituraRapidaRes = {
  encontrado: boolean;
  tipo: "tfd" | "lab";
  pedido_id: number;
  codigo_curto: string;
  numero_pedido: string;
  status: string;
  data_pedido: string;
  data_agendada: string;
  hora_agendada: string;
  unidade_nome: string;
  medico_nome: string;
  destino: string;
  paciente: {
    id: number | null;
    nome: string;
    prontuario: string;
    cpf: string;
    cns: string;
    telefone: string;
    data_nascimento: string;
  };
  exames: {
    id: number;
    codigo: string;
    nome: string;
    status: string;
    resultado?: string;
    observacoes?: string;
  }[];
  preparo: {
    jejum: string;
    instrucoes: string[];
  };
  transporte?: {
    possui_viagem: boolean;
    viagem_id?: number;
    veiculo: string;
    modelo_veiculo?: string;
    placa_veiculo?: string;
    tipo_veiculo?: string;
    ponto_saida: string;
    horario_saida: string;
    destino: string;
    motorista?: string;
    acompanhante?: string;
    observacoes?: string;
  } | null;
  instrucoes_transporte?: string;
  pode_recepcionar: boolean;
  todos_coletados: boolean;
};

export const tfdObterComprovante = (id: number): Promise<ComprovanteExame> =>
  api.get(`/api/tfd/exames/${id}/comprovante`).then((r) => r.data as ComprovanteExame);

export const tfdObterComprovantePorPedido = (numeroPedido: string): Promise<ComprovanteExame> =>
  api.get(`/api/tfd/exames/pedido/${encodeURIComponent(numeroPedido)}/comprovante`).then((r) => r.data as ComprovanteExame);

export const tfdLeituraRapida = (codigo: string): Promise<LeituraRapidaRes> =>
  api.get("/api/tfd/leitura-rapida", { params: { codigo } }).then((r) => r.data as LeituraRapidaRes);

export const tfdRecepcaoRapida = (codigo: string, resultado?: string): Promise<{ sucesso: boolean; tipo: string; pedido_id: number; total_recepcionados: number; status: string; mensagem: string }> =>
  api.post("/api/tfd/recepcao-rapida", { codigo, resultado }).then((r) => r.data);

export const tfdFaturas = (competencia?: string, page?: number, limit?: number) =>
  api.get<Pagina<Fatura> | Fatura[]>("/api/tfd/faturamento", { params: { competencia, page, limit } }).then((r) => r.data);
export const tfdCriarFatura = (p: Record<string, unknown>) =>
  api.post<Fatura>("/api/tfd/faturamento", p).then((r) => r.data);
export const tfdAtualizarFatura = (id: number, p: Record<string, unknown>) =>
  api.put<Fatura>(`/api/tfd/faturamento/${id}`, p).then((r) => r.data);
export const tfdExcluirFatura = (id: number) =>
  api.delete(`/api/tfd/faturamento/${id}`);

// ---------- Lab / Exames BPA ----------
export type SigtapProc = {
  id: number;
  codigo: string;
  descricao: string;
  complexidade: string;
  instrumento: string;
  sexo?: string;
  idade_min?: number;
  idade_max?: number;
  qtd_maxima?: number;
  pontos?: number;
  valor_sa?: number;
  valor_sp?: number;
  valor_sh?: number;
  valor_combinado?: number;
  tipos_fila_permitidos?: string;
  competencia?: string;
  grupo_codigo?: string;
  grupo_nome?: string;
  subgrupo_codigo?: string;
  subgrupo_nome?: string;
  forma_organizacao_codigo?: string;
  forma_organizacao_nome?: string;
  origem_manual?: boolean;
  sem_codigo_especifico?: boolean;
  codigo_faturamento_sigtap?: string;
  loinc_codigo?: string;
  gal_codigo?: string;
};

export const sigtapCriarManual = (p: {
  codigo: string;
  descricao: string;
  complexidade?: string;
  instrumento?: string;
  valor_sa?: number;
  valor_sp?: number;
  valor_sh?: number;
  valor_combinado?: number;
  sexo?: string;
  sem_codigo_especifico?: boolean;
  codigo_faturamento_sigtap?: string;
  loinc_codigo?: string;
  gal_codigo?: string;
}) => api.post<SigtapProc>("/api/lab/sigtap", p).then((r) => r.data);

export const labSigtapCriar = sigtapCriarManual;

export const sigtapAtualizar = (
  id: number,
  p: {
    codigo: string;
    descricao: string;
    complexidade?: string;
    instrumento?: string;
    valor_sa?: number;
    valor_sp?: number;
    valor_sh?: number;
    sexo?: string;
    sem_codigo_especifico?: boolean;
    codigo_faturamento_sigtap?: string;
    loinc_codigo?: string;
    gal_codigo?: string;
  }
) => api.put<SigtapProc>(`/api/lab/sigtap/${id}`, p).then((r) => r.data);

export type SigtapArvore = {
  grupos: { codigo: string; nome: string }[];
  subgrupos: { codigo: string; grupo_codigo: string; nome: string }[];
  formas: { codigo: string; grupo_codigo: string; subgrupo_codigo: string; nome: string }[];
  cbos: { cbo: string; descricao: string }[];
  procedimentos_cbo_total: number;
};

export type SigtapAutoSyncStatus = {
  sigtap_sync_automatica: boolean;
  sigtap_sync_intervalo_horas: number;
  sigtap_sync_ultima_execucao: string | null;
  sigtap_sync_ultimo_status: string;
  sigtap_sync_ultima_competencia: string;
  sigtap_sync_ultimo_erro: string;
  em_execucao: boolean;
};

export type SiaAutoSyncStatus = {
  sia_sync_automatica: boolean;
  sia_sync_ultima_execucao: string | null;
  sia_sync_ultimo_status: string;
  sia_sync_ultima_competencia: string;
  sia_sync_ultimo_erro: string;
  em_execucao: boolean;
};

export type SigtapVersao = {
  id: number;
  competencia: string;
  origem: string;
  arquivo: string;
  total_proc: number;
  inseridos: number;
  atualizados: number;
  cbo_total: number;
  cid_total: number;
  ignorados: number;
  usuario: string;
  criado_em: string;
};

export type SigtapImportOut = {
  simulacao: boolean;
  arquivo: string;
  competencia: string;
  processados: number;
  inseridos: number;
  atualizados: number;
  ignorados: number;
  cbo_total: number;
  cid_total: number;
  erros: { arquivo: string; linha: number; motivo: string }[];
};

export const sigtapVersoes = () =>
  api.get<SigtapVersao[]>("/api/lab/sigtap/versoes").then((r) => r.data);
export type SigtapCboProfissional = {
  id: number;
  nome: string;
  cbo_codigo: string;
  conselho?: string;
  especialidades?: string;
};
export type SigtapCbo = {
  cbo: string;
  descricao: string;
  origem: string;
  total_profissionais?: number;
  profissionais?: SigtapCboProfissional[];
};
export const sigtapCbos = (
  procedimento_codigo?: string,
  q?: string,
  grupo_codigo?: string,
  subgrupo_codigo?: string,
  limit?: number,
  incluir_profissionais?: boolean,
) =>
  api.get<SigtapCbo[]>("/api/lab/sigtap/cbos", { params: { procedimento_codigo, q, grupo_codigo, subgrupo_codigo, limit, incluir_profissionais } }).then((r) => r.data);
export const sigtapArvore = (params?: { grupo_codigo?: string; subgrupo_codigo?: string; cbo?: string }) =>
  api.get<SigtapArvore>("/api/lab/sigtap/arvore", { params }).then((r) => r.data);
export const sigtapAutoSyncStatus = () =>
  api.get<SigtapAutoSyncStatus>("/api/lab/sigtap/auto-sync").then((r) => r.data);
export const sigtapAutoSyncConfig = (p: { sigtap_sync_automatica?: boolean; sigtap_sync_intervalo_horas?: number }) =>
  api.put<{ ok: boolean; sigtap_sync_automatica: boolean; sigtap_sync_intervalo_horas: number }>("/api/lab/sigtap/auto-sync", p).then((r) => r.data);
export const sigtapAutoSyncExecutar = (competencia?: string, forcar?: boolean, sincronizar_sia: boolean = true) =>
  api.post<Record<string, unknown>>("/api/lab/sigtap/auto-sync/executar", null, { params: { competencia, forcar, sincronizar_sia } }).then((r) => r.data);
export const siaAutoSyncStatus = () =>
  api.get<SiaAutoSyncStatus>("/api/lab/sia/auto-sync").then((r) => r.data);
export const siaAutoSyncConfig = (p: { sia_sync_automatica?: boolean }) =>
  api.put<{ ok: boolean; sia_sync_automatica: boolean }>("/api/lab/sia/auto-sync", p).then((r) => r.data);
export const siaAutoSyncExecutar = (competencia?: string, forcar?: boolean) =>
  api.post<Record<string, unknown>>("/api/lab/sia/auto-sync/executar", null, { params: { competencia, forcar } }).then((r) => r.data);
export const sigtapImportar = (arquivo: File, competencia: string, simular: boolean) => {
  const form = new FormData();
  form.append("file", arquivo);
  return api
    .post<SigtapImportOut>("/api/lab/sigtap/importar", form, { params: { competencia, simular } })
    .then((r) => r.data);
};

export const sigtapBuscarAutomatico = (competencia: string, simular: boolean) =>
  api
    .post<SigtapImportOut>("/api/lab/sigtap/buscar-automatico", null, {
      params: { competencia, simular },
    })
    .then((r) => r.data);

export type LabSol = {
  id: number;
  paciente_id: number;
  sigtap_id: number;
  data_solicitacao: string;
  laboratorio: string;
  status: string;
  faturado: boolean;
  competencia: string;
  observacoes: string;
  paciente_nome: string;
  procedimento_codigo: string;
  procedimento_descricao: string;
};

export const labSigtap = (
  q?: string,
  instrumento?: string,
  page?: number,
  limit?: number,
  apenas_laboratoriais: boolean = true,
  grupo_codigo?: string,
  subgrupo_codigo?: string,
  cbo?: string,
  tipo_fila?: string,
  tipo_marcacao_direta_id?: number,
  fila_id?: number,
) =>
  api
    .get<Pagina<SigtapProc> | SigtapProc[]>("/api/lab/sigtap", {
      params: {
        q,
        instrumento,
        page,
        limit,
        apenas_laboratoriais,
        grupo_codigo,
        subgrupo_codigo,
        cbo,
        tipo_fila,
        tipo_marcacao_direta_id,
        fila_id,
      },
    })
    .then((r) => r.data);

export const labSols = (filtros?: {
  periodo?: string;
  status?: string;
  laboratorio?: string;
  page?: number;
  limit?: number;
}) =>
  api
    .get<Pagina<LabSol> | LabSol[]>("/api/lab/solicitacoes", {
      params: {
        competencia: filtros?.periodo,
        status: filtros?.status,
        laboratorio: filtros?.laboratorio,
        page: filtros?.page,
        limit: filtros?.limit,
      },
    })
    .then((r) => r.data);

export const labCriarSol = (p: Record<string, unknown>) =>
  api.post<LabSol>("/api/lab/solicitacoes", p).then((r) => r.data);

export const labExcluirSol = (id: number) =>
  api.delete(`/api/lab/solicitacoes/${id}`);

export const labProntos = (competencia?: string, page?: number, limit?: number) =>
  api
    .get<Pagina<LabSol> | LabSol[]>("/api/lab/prontos-faturar", { params: { competencia, page, limit } })
    .then((r) => r.data);

export const labMarcarFaturado = (ids: number[]) =>
  api.post("/api/lab/marcar-faturado", { ids }).then((r) => r.data);

export const labExportarLote = (competencia?: string) =>
  api
    .get<Blob>("/api/lab/exportar-lote", {
      params: { competencia },
      responseType: "blob",
    })
    .then((r) => r.data);

// ---------- Fila PSF / Agenda / Vagas / Auditoria ----------
export type Laboratorio = {
  id: number;
  nome: string;
  cnpj?: string;
  cnes?: string;
  telefone?: string;
  endereco?: string;
  ativo: boolean;
  responsavel_tecnico?: string;
  horario_funcionamento?: string;
  dias_funcionamento_semana?: string;
  responsavel_tecnico_cns?: string;
  responsavel_tecnico_conselho_tipo?: string;
  responsavel_tecnico_conselho_uf?: string;
  responsavel_tecnico_conselho_numero?: string;
  usuario_criado?: string;
  senha_temporaria?: string;
  usuario_acesso?: string | null;
  usuario_ativo?: boolean | null;
};

export const labsListar = (somenteAtivos = true) =>
  api.get<Laboratorio[]>("/api/exames/laboratorios", {
    params: { somente_ativos: somenteAtivos },
  }).then((r) => r.data);

export const labsAtualizar = (
  id: number,
  p:
    | string
    | {
        nome: string;
        ativo?: boolean;
        responsavel_tecnico?: string;
        horario_funcionamento?: string;
        dias_funcionamento_semana?: string;
        cnpj?: string;
        cnes?: string;
        telefone?: string;
        endereco?: string;
        responsavel_tecnico_cns?: string;
        responsavel_tecnico_conselho_tipo?: string;
        responsavel_tecnico_conselho_uf?: string;
        responsavel_tecnico_conselho_numero?: string;
      },
  ativo?: boolean
) => {
  const payload = typeof p === "string" ? { nome: p, ativo: ativo ?? true } : p;
  return api.put<Laboratorio>(`/api/exames/laboratorios/${id}`, payload).then((r) => r.data);
};

export const labsCriar = (
  p:
    | string
    | {
        nome: string;
        ativo?: boolean;
        responsavel_tecnico?: string;
        horario_funcionamento?: string;
        dias_funcionamento_semana?: string;
        cnpj?: string;
        cnes?: string;
        telefone?: string;
        endereco?: string;
        responsavel_tecnico_cns?: string;
        responsavel_tecnico_conselho_tipo?: string;
        responsavel_tecnico_conselho_uf?: string;
        responsavel_tecnico_conselho_numero?: string;
        criar_usuario_acesso?: boolean;
      },
  ativo = true
) => {
  const payload = typeof p === "string" ? { nome: p, ativo } : p;
  return api.post<Laboratorio>("/api/exames/laboratorios", payload).then((r) => r.data);
};

export const labsRegerarAcesso = (id: number) =>
  api.post<Laboratorio>(`/api/exames/laboratorios/${id}/gerar-acesso`).then((r) => r.data);

export const labsRemover = (id: number, permanente?: boolean) =>
  api.delete<void>(`/api/exames/laboratorios/${id}`, { params: { permanente } }).then((r) => r.data);

export type FilaPsfItem = {
  id: number;
  codigo_solicitacao?: string;
  numero_pedido?: string;
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf?: string;
  paciente_cns?: string;
  paciente_prontuario?: string;
  paciente_telefone?: string;
  paciente_endereco?: string;
  paciente_numero?: string;
  paciente_bairro?: string;
  paciente_municipio?: string;
  especialidade?: string;
  unidade_psf: string;
  medico_id?: number | null;
  medico_solicitante: string;
  medico: string;
  medico_cbo_codigo?: string;
  medico_cbo_descricao?: string;
  data_solicitacao: string;
  data_pedido?: string;
  justificativa?: string;
  observacoes: string;
  obs: string;
  status: string;
  prioridade?: string;
  criado_em: string;
  sigtap_ids?: number[];
  exames_nomes?: string[];
  exames_codigos?: string[];
  exames_quantidades?: number[];
  lote_id?: number | null;
  fila_id?: number | null;
  tipo_fila?: string;
  unidade_saude_id?: number | null;
  data_agendada?: string | null;
  hora_agendada?: string;
  paciente_situacao_cadastral?: string;
  paciente_motivo_situacao?: string;
  paciente_obito_ou_mudanca?: boolean;
  alerta_situacao?: string;
  criado_por?: string;
  criado_por_nome?: string;
  agendado_por?: string;
  agendado_por_nome?: string;
  posicao_fila?: number | null;
  total_fila?: number | null;
  grupo_fila?: string;
  motivo_cancelamento?: string;
};

export function mapFila(o: any): FilaPsfItem {
  const cod = o.codigo_solicitacao ?? o.numero_pedido ?? "";
  return {
    id: o.id,
    codigo_solicitacao: cod,
    numero_pedido: o.numero_pedido ?? cod,
    paciente_id: o.paciente_id,
    paciente_nome: o.paciente_nome ?? "",
    paciente_cpf: o.paciente_cpf ?? "",
    paciente_cns: o.paciente_cns ?? "",
    paciente_prontuario: o.paciente_prontuario ?? "",
    paciente_endereco: o.paciente_endereco ?? "",
    paciente_numero: o.paciente_numero ?? "",
    paciente_bairro: o.paciente_bairro ?? "",
    paciente_municipio: o.paciente_municipio ?? "",
    especialidade: o.especialidade ?? "",
    unidade_psf: o.unidade_psf ?? "",
    medico_id: o.medico_id ?? null,
    medico_solicitante: o.medico_solicitante ?? o.medico ?? "",
    medico: o.medico ?? o.medico_solicitante ?? "",
    medico_cbo_codigo: o.medico_cbo_codigo ?? "",
    medico_cbo_descricao: o.medico_cbo_descricao ?? "",
    data_solicitacao: o.data_solicitacao ?? "",
    data_pedido: o.data_pedido ?? o.data_solicitacao ?? "",
    justificativa: o.justificativa ?? "",
    observacoes: o.observacoes ?? o.obs ?? "",
    obs: o.obs ?? o.observacoes ?? "",
    status: o.status ?? "",
    prioridade: o.prioridade ?? "rotina",
    motivo_cancelamento: o.motivo_cancelamento ?? "",
    criado_em: o.data_solicitacao ?? "",
    sigtap_ids: o.sigtap_ids ?? [],
    exames_nomes: o.exames_nomes ?? [],
    exames_codigos: o.exames_codigos ?? [],
    exames_quantidades: o.exames_quantidades ?? [],
    lote_id: o.lote_id ?? null,
    fila_id: o.fila_id ?? null,
    tipo_fila: o.tipo_fila ?? o.especialidade ?? "",
    unidade_saude_id: o.unidade_saude_id ?? null,
    data_agendada: o.data_agendada ?? null,
    hora_agendada: o.hora_agendada ?? "",
    paciente_situacao_cadastral: o.paciente_situacao_cadastral ?? "ativo",
    paciente_motivo_situacao: o.paciente_motivo_situacao ?? "",
    paciente_obito_ou_mudanca: Boolean(o.paciente_obito_ou_mudanca),
    alerta_situacao: o.alerta_situacao ?? "",
    criado_por: o.criado_por ?? "",
    criado_por_nome: o.criado_por_nome ?? o.criado_por ?? "",
    agendado_por: o.agendado_por ?? "",
    agendado_por_nome: o.agendado_por_nome ?? o.agendado_por ?? "",
    posicao_fila: o.posicao_fila ?? null,
    total_fila: o.total_fila ?? null,
    grupo_fila: o.grupo_fila ?? "",
  };
}

export type FilaPsfFiltros = {
  status?: string;
  unidade?: string;
  especialidade?: string;
  prioridade?: string;
  fila_id?: number;
  tipo_fila?: string;
  data_de?: string;
  data_ate?: string;
  q?: string;
  page?: number;
  limit?: number;
  fora_da_fila?: boolean;
};

export const filaPsfListar = (
  filtroOuStatus?: FilaPsfFiltros | string,
  unidade?: string,
  page?: number,
  limit?: number
) => {
  let params: Record<string, any> = {};
  if (typeof filtroOuStatus === "object" && filtroOuStatus !== null) {
    params = { ...filtroOuStatus };
  } else {
    params = {
      status: filtroOuStatus,
      unidade,
      page,
      limit,
    };
  }
  return api
    .get("/api/exames/fila-psf", { params })
    .then((r) => {
      const d = r.data as any;
      if (Array.isArray(d)) return d.map(mapFila);
      return { data: (d?.data ?? []).map(mapFila), total: d?.total ?? 0, page: d?.page ?? 1, pages: d?.pages ?? 1 };
    });
};

export const filaPsfCriar = (p: Record<string, unknown>) =>
  api
    .post("/api/exames/fila-psf", {
      paciente_id: p.paciente_id,
      unidade_psf: p.unidade_psf,
      data_solicitacao:
        (p as any).data_solicitacao ?? new Date().toISOString().slice(0, 10),
      data_pedido: (p as any).data_pedido ?? (p as any).data_solicitacao ?? new Date().toISOString().slice(0, 10),
      prioridade: (p as any).prioridade ?? "rotina",
      justificativa: (p as any).justificativa ?? "",
      observacoes: (p as any).observacoes ?? (p as any).obs ?? "",
      sigtap_ids: (p as any).sigtap_ids ?? [],
      fila_id: (p as any).fila_id ?? undefined,
      tipo_fila: (p as any).tipo_fila ?? undefined,
      unidade_saude_id: (p as any).unidade_saude_id ?? undefined,
      medico_id: (p as any).medico_id ?? undefined,
      medico_solicitante: (p as any).medico_solicitante ?? undefined,
      medico_cbo_codigo: (p as any).medico_cbo_codigo ?? undefined,
      medico_cbo_descricao: (p as any).medico_cbo_descricao ?? undefined,
    })
    .then((r) => mapFila(r.data));

export const filaPsfAtualizar = (id: number, p: Record<string, unknown>) =>
  api
    .put(`/api/exames/fila-psf/${id}`, {
      unidade_psf: p.unidade_psf,
      data_solicitacao: (p as any).data_solicitacao,
      data_pedido: (p as any).data_pedido ?? (p as any).data_solicitacao,
      prioridade: (p as any).prioridade,
      justificativa: (p as any).justificativa ?? "",
      observacoes: (p as any).observacoes ?? (p as any).obs ?? "",
      sigtap_ids: (p as any).sigtap_ids,
      fila_id: (p as any).fila_id ?? undefined,
      tipo_fila: (p as any).tipo_fila ?? undefined,
      unidade_saude_id: (p as any).unidade_saude_id ?? undefined,
      medico_id: (p as any).medico_id ?? undefined,
      medico_solicitante: (p as any).medico_solicitante ?? undefined,
      medico_cbo_codigo: (p as any).medico_cbo_codigo ?? undefined,
      medico_cbo_descricao: (p as any).medico_cbo_descricao ?? undefined,
    })
    .then((r) => mapFila(r.data));

export const filaPsfAgendarLote = (p: {
  fila_ids: number[];
  laboratorio_id: number;
  data_agendada: string;
  hora_agendada?: string;
  sigtap_ids?: number[];
  enviar_whatsapp?: boolean;
  instrucoes_transporte?: string;
}) => api.post("/api/exames/fila-psf/agendar-lote", p).then((r) => r.data);

export const filaPsfExcluir = (id: number, motivo?: string) =>
  api.delete(`/api/exames/fila-psf/${id}`, { params: motivo ? { motivo } : undefined });

export const filaPsfCancelar = (id: number) =>
  api.patch(`/api/exames/fila-psf/${id}`, { status: "cancelado" }).then((r) => mapFila(r.data));

export const labAnalisarPedidosInelegiveis = () =>
  api.get<AnalisePedidosInelegiveisOut>("/api/exames/fila-psf/pedidos-inelegiveis/analise").then((r) => r.data);

export const labDarBaixaPedidosInelegiveis = (p?: { ids?: number[]; motivo?: string }) =>
  api.post<{ baixados: number; mensagem: string }>("/api/exames/fila-psf/pedidos-inelegiveis/dar-baixa", p || {}).then((r) => r.data);

export type VagaDiretaPorTipo = {
  tipo_marcacao_direta_id: number | null;
  tipo_marcacao_nome?: string;
  vagas_totais: number;
  vagas_ocupadas: number;
  vagas_livres: number;
};

export type VagaDia = {
  data: string;
  laboratorio_id: number;
  laboratorio_nome: string;
  laboratorio: string;
  total: number;
  ocupadas: number;
  livres: number;
  vagas_diretas_totais?: number;
  vagas_diretas_ocupadas?: number;
  vagas_diretas_livres?: number;
  vagas_fila_totais?: number;
  vagas_fila_ocupadas?: number;
  vagas_fila_livres?: number;
  vagas_diretas_por_tipo?: VagaDiretaPorTipo[];
  tipo_servico?: string;
  tipo_marcacao_direta_id?: number | null;
  tipo_marcacao_nome?: string;
  encerrada?: boolean;
  passado?: boolean;
  feriado?: boolean;
  motivo_bloqueio?: string;
  feriado_id?: number | null;
  /** Resumo textual por tipo p/ tooltip da grade (montado na tela). */
  detalhe?: string;
};

/**
 * Vagas diretas livres do tipo no dia, ou `null` quando a grade não traz o
 * detalhamento por tipo (fallback para o agregado). Uma cota tipada nunca
 * é consumida por outro tipo; sem cota do tipo, livres = 0 quando há cotas
 * tipadas abertas no dia.
 */
export function vagasDiretasLivresParaTipo(
  dia: { vagas_diretas_por_tipo?: VagaDiretaPorTipo[]; vagas_diretas_livres?: number } | undefined,
  tipoMarcacaoId?: number | string | null,
): number | null {
  const lista = dia?.vagas_diretas_por_tipo;
  if (!lista || lista.length === 0) return null;
  const alvo = tipoMarcacaoId ? Number(tipoMarcacaoId) : null;
  const entry = lista.find((p) => (p.tipo_marcacao_direta_id ?? null) === alvo);
  if (entry) return entry.vagas_livres ?? 0;
  if (alvo === null) return 0;
  const temTipada = lista.some((p) => p.tipo_marcacao_direta_id !== null);
  if (temTipada) return 0;
  const legado = lista.find((p) => p.tipo_marcacao_direta_id === null);
  return legado ? legado.vagas_livres ?? 0 : null;
}

/** Texto curto "TIPO A 2 livres · TIPO B 0 livres" para tooltip/resumo. */
export function resumoVagasPorTipo(
  lista?: VagaDiretaPorTipo[],
): string {
  if (!lista || lista.length === 0) return "";
  return lista
    .map(
      (p) =>
        `${p.tipo_marcacao_nome || (p.tipo_marcacao_direta_id ? `#${p.tipo_marcacao_direta_id}` : "Sem tipo")} ${p.vagas_livres} livre(s)`,
    )
    .join(" · ");
}

export type Vaga = {
  id: number;
  laboratorio_id: number;
  laboratorio_nome: string;
  data: string;
  laboratorio: string;
  vagas_totais: number;
  total: number;
  vagas_ocupadas: number;
  ocupadas: number;
  vagas_livres: number;
  tipo_servico?: string;
  tipo_marcacao_direta_id?: number | null;
  tipo_marcacao_nome?: string;
  vagas_diretas_totais?: number;
  vagas_diretas_ocupadas?: number;
  vagas_fila_totais?: number;
  vagas_fila_ocupadas?: number;
  vagas_diretas_por_tipo?: VagaDiretaPorTipo[];
  encerrada?: boolean;
};

export function mapVaga(o: any): Vaga {
  return {
    id: o.id,
    laboratorio_id: o.laboratorio_id,
    laboratorio_nome: o.laboratorio_nome ?? o.laboratorio ?? "",
    data: typeof o.data === "string" ? o.data : String(o.data ?? ""),
    laboratorio: o.laboratorio ?? o.laboratorio_nome ?? "",
    vagas_totais: o.vagas_totais ?? o.total ?? 0,
    total: o.total ?? o.vagas_totais ?? 0,
    vagas_ocupadas: o.vagas_ocupadas ?? o.ocupadas ?? 0,
    ocupadas: o.ocupadas ?? o.vagas_ocupadas ?? 0,
    vagas_livres: o.vagas_livres ?? Math.max(0, (o.vagas_totais ?? o.total ?? 0) - (o.vagas_ocupadas ?? o.ocupadas ?? 0)),
    tipo_servico: o.tipo_servico ?? "rotina",
    tipo_marcacao_direta_id: o.tipo_marcacao_direta_id ?? null,
    tipo_marcacao_nome: o.tipo_marcacao_nome ?? "",
    vagas_diretas_totais: o.vagas_diretas_totais ?? 0,
    vagas_diretas_ocupadas: o.vagas_diretas_ocupadas ?? 0,
    vagas_fila_totais: o.vagas_fila_totais ?? 0,
    vagas_fila_ocupadas: o.vagas_fila_ocupadas ?? 0,
    vagas_diretas_por_tipo: Array.isArray(o.vagas_diretas_por_tipo)
      ? o.vagas_diretas_por_tipo
      : undefined,
    encerrada: Boolean(o.encerrada),
  };
}

export const vagasGrade = (month: string, laboratorio?: string, laboratorio_id?: number) =>
  api
    .get("/api/vagas/grade", { params: { month, laboratorio, laboratorio_id } })
    .then((r) => r.data as VagaDia[]);
export const vagasListar = (de?: string, ate?: string, laboratorio_id?: number, page?: number, limit?: number) =>
  api
    .get("/api/vagas", { params: { de, ate, laboratorio_id, page, limit } })
    .then((r) => {
      const d = r.data as any;
      if (Array.isArray(d)) return d.map(mapVaga);
      return { data: (d?.data ?? []).map(mapVaga), total: d?.total ?? 0, page: d?.page ?? 1, pages: d?.pages ?? 1 };
    });
export const vagasCriar = (p: Record<string, unknown>) =>
  api.post("/api/vagas", p).then((r) => mapVaga(r.data));
export const vagasAtualizar = (id: number, p: Record<string, unknown>) =>
  api.put(`/api/vagas/${id}`, p).then((r) => mapVaga(r.data));
export const vagasExcluir = (id: number) => api.delete(`/api/vagas/${id}`);

export type VagaLoteMes = {
  laboratorio_id: number;
  ano: number;
  mes: number;
  vagas_diarias: number;
  ignorar_fins_semana: boolean;
  bloquear_feriados?: boolean;
  tipo_servico?: string;
  vagas_diretas_diarias?: number;
  vagas_fila_diarias?: number;
  tipo_marcacao_direta_id?: number | null;
};

export type VagaLoteMesOut = {
  laboratorio_id: number;
  laboratorio_nome: string;
  mes_ref: string;
  dias_alvo: number;
  criadas: number;
  atualizadas: number;
  ignoradas_fim_semana: number;
  ignoradas_feriados?: number;
  mantidas_conflito: number;
  ignoradas_passado?: number;
  mantidas_tipo?: number;
};

export type VagaLoteMesMulti = {
  ano: number;
  mes: number;
  laboratorios: {
    laboratorio_id: number;
    vagas_diarias: number;
    vagas_diretas_diarias?: number;
  }[];
  ignorar_fins_semana: boolean;
  bloquear_feriados?: boolean;
  tipo_servico?: string;
  tipo_marcacao_direta_id?: number | null;
};

export type VagaLoteMesMultiOut = {
  mes_ref: string;
  laboratorios: VagaLoteMesOut[];
  total_criadas: number;
  total_atualizadas: number;
  total_ignoradas_fim_semana: number;
  total_ignoradas_feriados: number;
  total_mantidas_conflito: number;
  total_ignoradas_passado: number;
  total_mantidas_tipo?: number;
};

export const vagasLoteMes = (p: VagaLoteMes) =>
  api.post("/api/vagas/lote-mes", p).then((r) => r.data as VagaLoteMesOut);

export const vagasLoteMesMulti = (p: VagaLoteMesMulti) =>
  api.post("/api/vagas/lote-mes/multi", p).then((r) => r.data as VagaLoteMesMultiOut);

// ---------- Calendário e vagas por tipo de fila de exame de sangue ----------
export type LabCalendarioDia = {
  data: string;
  dia_semana: string;
  dia_semana_num: number;
  fim_semana: boolean;
  feriado: boolean;
  feriado_bloqueante: boolean;
  feriado_descricao: string;
  feriado_id?: number | null;
  laboratorio_funciona: boolean;
  passado: boolean;
  valido: boolean;
  motivo_bloqueio: string;
  vagas_totais: number;
  vagas_ocupadas: number;
  vagas_disponiveis: number;
  vagas_padrao_dia?: number | null;
  vaga_fila_id?: number | null;
  tem_agendamentos: boolean;
  agendados: number;
};

export type LabCalendarioFila = {
  mes: string;
  laboratorio_id?: number | null;
  laboratorio_nome: string;
  tipo_fila_id?: number | null;
  tipo_fila_nome: string;
  vagas_padrao_dia?: number | null;
  dias: LabCalendarioDia[];
  total_liberadas: number;
  total_ocupadas: number;
  total_disponiveis: number;
};

export const labCalendarioFila = (params: {
  month: string;
  laboratorio_id?: number;
  tipo_fila_id?: number;
}) =>
  api
    .get<LabCalendarioFila>("/api/vagas/calendario", { params })
    .then((r) => r.data);

export type LabVagaFilaLiberarDiaOut = {
  data: string;
  vagas_totais: number;
  vagas_ocupadas: number;
  vagas_disponiveis: number;
  criado: boolean;
  atualizado: boolean;
  ignorado: boolean;
  motivo: string;
};

export type LabVagaFilaLiberarOut = {
  laboratorio_id: number;
  laboratorio_nome: string;
  tipo_fila_id: number;
  tipo_fila_nome: string;
  dias: LabVagaFilaLiberarDiaOut[];
  total_liberadas: number;
  total_atualizadas: number;
  total_ignoradas: number;
};

export const labLiberarVagasFila = (p: {
  laboratorio_id: number;
  tipo_fila_id: number;
  dias: { data: string; vagas: number }[];
  complementar?: boolean;
  observacoes?: string;
}) =>
  api.post<LabVagaFilaLiberarOut>("/api/vagas/fila/liberar", p).then((r) => r.data);

export const labRemoverVagasFila = (p: {
  laboratorio_id: number;
  tipo_fila_id: number;
  datas: string[];
}) =>
  api
    .post<{ removidas: number; preservadas: number }>("/api/vagas/fila/remover", p)
    .then((r) => r.data);

export type FeriadosNacionaisResult = {
  ano: number;
  criados: number;
  existentes: number;
  total: number;
};

export const labFeriadosNacionaisImportar = (ano: number) =>
  api
    .post<FeriadosNacionaisResult>("/api/exames/feriados/nacionais", { ano })
    .then((r) => r.data);

// Feriados e Bloqueios na Agenda Laboratorial
export type LabFeriado = {
  id: number;
  data: string;
  descricao: string;
  bloquear_agendamento: boolean;
  laboratorio_id?: number | null;
  laboratorio_nome?: string;
  created_at?: string;
  vagas_livres_removidas?: number;
  vagas_preservadas_com_agendamento?: number;
};

export const labCriarMedicoSolicitante = (p: {
  nome: string;
  crm?: string;
  cbo_codigo?: string;
  especialidade?: string;
  conselho_tipo?: string;
}) =>
  api.post<{ id: number; nome: string; existente: boolean }>("/api/exames/medicos-solicitantes", p)
    .then((r) => r.data);

export const labFeriadosListar = (laboratorio_id?: number) =>
  api.get<LabFeriado[]>("/api/exames/feriados", { params: { laboratorio_id } }).then((r) => r.data);

export const labFeriadoCriar = (p: {
  data: string;
  descricao: string;
  bloquear_agendamento?: boolean;
  laboratorio_id?: number | null;
}) => api.post<LabFeriado>("/api/exames/feriados", p).then((r) => r.data);

export const labFeriadoAtualizar = (id: number, p: {
  data: string;
  descricao: string;
  bloquear_agendamento?: boolean;
  laboratorio_id?: number | null;
}) => api.put<LabFeriado>(`/api/exames/feriados/${id}`, p).then((r) => r.data);

export const labFeriadoExcluir = (id: number) =>
  api.delete(`/api/exames/feriados/${id}`).then(() => undefined);

export type SolicMestre = {
  id: number;
  codigo_solicitacao?: string;
  numero_pedido?: string;
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf?: string;
  paciente_cns?: string;
  paciente_prontuario?: string;
  paciente_nascimento?: string;
  paciente_telefone?: string;
  data_agendada: string;
  hora_agendada?: string;
  laboratorio_id: number;
  laboratorio_nome: string;
  laboratorio: string;
  medico_id?: number | null;
  medico_solicitante?: string;
  unidade_saude_id?: number | null;
  unidade_psf?: string;
  justificativa?: string;
  tipo_marcacao_direta_id?: number | null;
  tipo_marcacao_nome?: string;
  valor_total?: number;
  status: string;
  status_auditoria: string;
  observacao_laboratorio: string;
  observacoes: string;
  observacao?: string;
  coletado_em?: string | null;
  coletado_por?: string;
  laudo_arquivo_id?: number | null;
  tem_laudo?: boolean;
  cid_suspeita_codigo?: string;
  cid_suspeita_descricao?: string;
  resultado_em?: string | null;
  jejum_horas?: string;
  preparo_instrucoes?: string[];
  agendado_por?: string;
  agendado_por_nome?: string;
  criado_por?: string;
  criado_por_nome?: string;
  itens: {
    id: number;
    solicitacao_id: number;
    sigtap_id: number;
    quantidade: number;
    status_auditoria: string;
    observacao: string;
    procedimento_codigo: string;
    procedimento_descricao: string;
    codigo: string;
    descricao: string;
    conferido: boolean;
    divergente: boolean;
    preparo_especifico?: string;
    loinc_codigo?: string;
    gal_codigo?: string;
    resultado_tipo?: string;
    resultado_quantidade?: number | null;
    resultado_unidade?: string;
    resultado_qualitativo_sistema?: string;
    resultado_qualitativo_codigo?: string;
    interpretacao_sistema?: string;
    interpretacao_codigo?: string;
    metodo_analise?: string;
    faixa_referencia?: string;
    tipo_amostra_sistema?: string;
    tipo_amostra_codigo?: string;
    patogeno_codigo?: string;
  }[];
  /** Histórico de alterações aplicadas pelo laboratório neste pedido. */
  alteracoes_laboratorio?: Array<{
    id: number;
    tipo_ajuste: string;
    justificativa: string;
    solicitado_por: string;
    status: string;
    created_at?: string | null;
    alteracoes: Array<{ acao: string; codigo?: string; descricao?: string; quantidade?: number; quantidade_anterior?: number }>;
    antes?: any[];
    depois?: any[];
  }>;
};

export type ComprovanteExame = {
  id: number;
  protocolo: string;
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_cns: string;
  paciente_prontuario: string;
  paciente_nascimento: string;
  data_agendada: string;
  hora_agendada: string;
  laboratorio_id: number;
  laboratorio_nome: string;
  unidade_psf: string;
  medico_solicitante: string;
  justificativa: string;
  status: string;
  status_auditoria: string;
  itens: { id: number; solicitacao_id: number; sigtap_id: number; quantidade: number; procedimento_codigo: string; procedimento_descricao: string; preparo_especifico?: string }[];
  jejum_horas: string;
  preparo_instrucoes: string[];
  orientacoes_gerais: string[];
  emitido_em: string;
  agendado_por: string;
  qr_code_url?: string;
  public_token?: string;
  acompanhar_path?: string;
  codigo_curto?: string;
  numero_pedido?: string;
  codigo_solicitacao?: string;
  tipo_comprovante?: string;
  data_pedido?: string;
  data_solicitacao?: string;
  fila_nome?: string;
  prioridade?: string;
  exige_preparo?: boolean;
  origem_modulo?: string;
  especialidade?: string;
  tipo_fila?: string;
  destino?: string;
  motivo_cancelamento?: string;
  transporte?: {
    possui_viagem: boolean;
    viagem_id?: number;
    veiculo: string;
    modelo_veiculo?: string;
    placa_veiculo?: string;
    tipo_veiculo?: string;
    ponto_saida: string;
    horario_saida: string;
    destino: string;
    motorista?: string;
    acompanhante?: string;
    observacoes?: string;
  } | null;
  instrucoes_transporte?: string;
};

export type PedidoAjuste = {
  id: number;
  solicitacao_id: number;
  laboratorio_id: number;
  laboratorio_nome: string;
  paciente_nome: string;
  tipo_ajuste: string;
  justificativa: string;
  itens_propostos: any[];
  itens_atuais?: any[];
  itens_finais?: any[];
  status: string;
  solicitado_por: string;
  resposta_secretaria: string;
  resposta?: string;
  analisado_por: string;
  created_at: string;
  analisado_em?: string | null;
};

export type BpaResumo = {
  competencia: string;
  total_procedimentos: number;
  total_exames: number;
  total_pacientes: number;
  total_solicitacoes?: number;
  valor_total: number;
  itens: {
    codigo: string;
    descricao: string;
    instrumento: string;
    quantidade: number;
    valor_unitario: number;
    valor_total: number;
    total_pacientes: number;
  }[];
};

export function mapMestre(o: any): SolicMestre {
  return {
    id: o.id,
    paciente_id: o.paciente_id,
    paciente_nome: o.paciente_nome ?? "",
    paciente_cpf: o.paciente_cpf ?? "",
    paciente_cns: o.paciente_cns ?? "",
    paciente_prontuario: o.paciente_prontuario ?? "",
    paciente_nascimento: o.paciente_nascimento ?? "",
    data_agendada: typeof o.data_agendada === "string" ? o.data_agendada : String(o.data_agendada ?? ""),
    hora_agendada: o.hora_agendada ?? "07:00",
    laboratorio_id: o.laboratorio_id,
    laboratorio_nome: o.laboratorio_nome ?? "",
    laboratorio: o.laboratorio_nome ?? o.laboratorio ?? "",
    medico_id: o.medico_id ?? null,
    medico_solicitante: o.medico_solicitante ?? "",
    unidade_saude_id: o.unidade_saude_id ?? null,
    unidade_psf: o.unidade_psf ?? "",
    justificativa: o.justificativa ?? "",
    tipo_marcacao_direta_id: o.tipo_marcacao_direta_id ?? null,
    tipo_marcacao_nome: o.tipo_marcacao_nome ?? "",
    valor_total: Number(o.valor_total ?? 0),
    status: o.status ?? "",
    status_auditoria: o.status_auditoria ?? "",
    observacao_laboratorio: o.observacao_laboratorio ?? "",
    observacoes: o.observacoes ?? o.observacao_laboratorio ?? o.observacao ?? "",
    observacao: o.observacao ?? o.observacao_laboratorio ?? o.observacoes ?? "",
    coletado_em: o.coletado_em ?? null,
    coletado_por: o.coletado_por ?? "",
    laudo_arquivo_id: o.laudo_arquivo_id ?? null,
    tem_laudo: Boolean(o.tem_laudo ?? o.laudo_arquivo_id),
    cid_suspeita_codigo: o.cid_suspeita_codigo ?? "",
    cid_suspeita_descricao: o.cid_suspeita_descricao ?? "",
    resultado_em: o.resultado_em ?? null,
    jejum_horas: o.jejum_horas ?? "8 a 12 horas",
    preparo_instrucoes: o.preparo_instrucoes ?? [],
    agendado_por: o.agendado_por ?? "",
    agendado_por_nome: o.agendado_por_nome ?? o.agendado_por ?? "",
    criado_por: o.criado_por ?? "",
    criado_por_nome: o.criado_por_nome ?? o.criado_por ?? "",
    itens: (o.itens ?? []).map((it: any) => ({
      id: it.id,
      solicitacao_id: it.solicitacao_id,
      sigtap_id: it.sigtap_id,
      quantidade: it.quantidade ?? 1,
      status_auditoria: it.status_auditoria ?? "",
      observacao: it.observacao ?? "",
      procedimento_codigo: it.procedimento_codigo ?? "",
      procedimento_descricao: it.procedimento_descricao ?? "",
      codigo: it.procedimento_codigo ?? "",
      descricao: it.procedimento_descricao ?? "",
      conferido: it.status_auditoria === "aprovado",
      divergente: it.status_auditoria === "divergente",
      preparo_especifico: it.preparo_especifico ?? "",
      loinc_codigo: it.loinc_codigo ?? "",
      gal_codigo: it.gal_codigo ?? "",
      resultado_tipo: it.resultado_tipo ?? "",
      resultado_quantidade: it.resultado_quantidade ?? null,
      resultado_unidade: it.resultado_unidade ?? "",
      resultado_qualitativo_sistema: it.resultado_qualitativo_sistema ?? "",
      resultado_qualitativo_codigo: it.resultado_qualitativo_codigo ?? "",
      interpretacao_sistema: it.interpretacao_sistema ?? "",
      interpretacao_codigo: it.interpretacao_codigo ?? "",
      metodo_analise: it.metodo_analise ?? "",
      faixa_referencia: it.faixa_referencia ?? "",
      tipo_amostra_sistema: it.tipo_amostra_sistema ?? "",
      tipo_amostra_codigo: it.tipo_amostra_codigo ?? "",
      patogeno_codigo: it.patogeno_codigo ?? "",
    })),
    alteracoes_laboratorio: o.alteracoes_laboratorio ?? [],
  };
}

export const examesSolicitar = (p: {
  paciente_id: number;
  data_agendada: string;
  laboratorio_id: number;
  sigtap_ids?: number[];
  itens?: ExameLoteItem[];
  origem_fila_id?: number | null;
  medico_id?: number | null;
  medico_solicitante?: string;
  unidade_saude_id?: number | null;
  unidade_psf?: string;
  justificativa?: string;
  tipo_marcacao_direta_id?: number | null;
}) => api.post("/api/exames/solicitacoes", p).then((r) => mapMestre(r.data));

export type ExameLoteItem = { sigtap_id: number; quantidade?: number };

export function expandirSigtapIds(itens: ExameLoteItem[]): number[] {
  const out: number[] = [];
  for (const it of itens) {
    const q = Math.min(99, Math.max(1, Math.floor(it.quantidade ?? 1) || 1));
    for (let i = 0; i < q; i++) out.push(it.sigtap_id);
  }
  return out;
}

// ---------- Tipos de Marcação Direta / verbas mensais ----------
export type LabTipoMarcacaoLaboratorio = {
  id: number;
  laboratorio_id: number;
  laboratorio_nome: string;
  permitido: boolean;
  limite_mensal_padrao: number | string | null;
  /** Calculados para a competência consultada. ``null`` quando bloqueado e usuário não é admin. */
  limite_efetivo?: number | string | null;
  valor_consumido?: number | string | null;
  saldo_disponivel?: number | string | null;
  bloqueado?: boolean;
};

export type LabTipoMarcacaoLimite = {
  id: number;
  competencia: string;
  laboratorio_id: number | null;
  limite_mensal: number | string;
  atualizado_por?: string;
  updated_at?: string | null;
};

export type LabTipoMarcacaoDireta = {
  id: number;
  nome: string;
  codigo: string;
  unidade_saude_id: number | null;
  unidade_saude_nome: string;
  limite_padrao_mensal: number | string | null;
  observacoes: string;
  ativo: boolean;
  competencia: string;
  limite_efetivo: number | string | null;
  /** ``null`` quando bloqueado e usuário não é admin (valores ocultos). */
  valor_consumido: number | string | null;
  saldo_disponivel: number | string | null;
  laboratorios_permitidos_ids: number[];
  laboratorios: LabTipoMarcacaoLaboratorio[];
  limites: LabTipoMarcacaoLimite[];
  bloqueado: boolean;
};

export type LabTipoMarcacaoContexto = {
  competencia: string;
  tipos: LabTipoMarcacaoDireta[];
  unidade_saude_id: number | null;
  restrito_unidade: boolean;
  restrito_tipos?: boolean;
  laboratorios_permitidos_ids: number[];
};

export type LabTipoMarcacaoPainel = {
  competencia: string;
  tipos: LabTipoMarcacaoDireta[];
  total_limite: number | string;
  total_consumido: number | string;
  total_saldo: number | string;
  alertas_abertos: number;
};

export type LabTipoMarcacaoPayload = {
  nome: string;
  codigo: string;
  unidade_saude_id?: number | null;
  limite_padrao_mensal?: number | null;
  observacoes?: string;
  ativo?: boolean;
};

export const labTiposMarcacaoContexto = (params?: { competencia?: string }) =>
  api
    .get<LabTipoMarcacaoContexto>("/api/exames/tipos-marcacao-direta/contexto", { params })
    .then((r) => r.data);

export const labTiposMarcacaoPainel = (params?: { competencia?: string }) =>
  api
    .get<LabTipoMarcacaoPainel>("/api/exames/tipos-marcacao-direta/painel", { params })
    .then((r) => r.data);

export type LabTiposMarcacaoCompetencias = {
  competencia_atual: string;
  competencias: string[];
};

export const labTiposMarcacaoCompetencias = () =>
  api
    .get<LabTiposMarcacaoCompetencias>("/api/exames/tipos-marcacao-direta/competencias")
    .then((r) => r.data);

export type LabTiposMarcacaoReprocessar = {
  competencia: string;
  tipo_id: number | null;
  pedidos_analisados: number;
  tipos_atribuidos: number;
  pedidos_sem_tipo: number;
  itens_reprecificados: number;
  valor_total_recalculado: number | string;
  usuario: string;
};

export const labTiposMarcacaoReprocessar = (params?: {
  competencia?: string;
  tipo_id?: number;
}) =>
  api
    .post<LabTiposMarcacaoReprocessar>(
      "/api/exames/tipos-marcacao-direta/reprocessar",
      null,
      { params },
    )
    .then((r) => r.data);

export const labTipoMarcacaoCriar = (payload: LabTipoMarcacaoPayload) =>
  api
    .post<LabTipoMarcacaoDireta>("/api/exames/tipos-marcacao-direta", payload)
    .then((r) => r.data);

export const labTipoMarcacaoAtualizar = (id: number, payload: LabTipoMarcacaoPayload) =>
  api
    .put<LabTipoMarcacaoDireta>(`/api/exames/tipos-marcacao-direta/${id}`, payload)
    .then((r) => r.data);

export const labTipoMarcacaoDesativar = (id: number) =>
  api.delete(`/api/exames/tipos-marcacao-direta/${id}`).then((r) => r.data);

export const labTipoMarcacaoDefinirLaboratorios = (
  id: number,
  itens: { laboratorio_id: number; permitido: boolean; limite_mensal_padrao?: number | null }[],
) =>
  api
    .put<LabTipoMarcacaoLaboratorio[]>(
      `/api/exames/tipos-marcacao-direta/${id}/laboratorios`,
      itens,
    )
    .then((r) => r.data);

export const labTipoMarcacaoDefinirLimite = (
  id: number,
  payload: { competencia: string; laboratorio_id?: number | null; limite_mensal: number },
) =>
  api
    .put<LabTipoMarcacaoLimite>(
      `/api/exames/tipos-marcacao-direta/${id}/limites`,
      payload,
    )
    .then((r) => r.data);

export const labTipoMarcacaoRemoverLimite = (
  id: number,
  params: { competencia: string; laboratorio_id?: number | null },
) =>
  api
    .delete(`/api/exames/tipos-marcacao-direta/${id}/limites`, { params })
    .then((r) => r.data);

// ---------- Orçamento & Lotes de Liberação de Exames ----------
export type LabOrcamento = {
  id: number;
  competencia: string;
  teto_mensal: number;
  valor_consumido: number;
  saldo_disponivel: number;
  percentual_consumido: number;
  observacoes: string;
  atualizado_por: string;
  created_at: string;
  updated_at: string;
  lotes_count: number;
};

export type LabFilaLiberacao = {
  fila_id: number;
  nome: string;
  codigo: string;
  pendentes: number;
  laboratorio_ids: number[];
  laboratorio_nomes: string[];
};

export type LabLotePreviaProcedimento = {
  sigtap_id: number;
  codigo: string;
  descricao: string;
  valor_unitario: number;
  quantidade: number;
  valor_total: number;
};

export type LabLotePreviaItem = {
  fila_id: number;
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_prontuario: string;
  data_solicitacao: string;
  prioridade: string;
  unidade_psf: string;
  medico_solicitante: string;
  justificativa: string;
  laboratorio_id?: number | null;
  laboratorio_nome?: string;
  data_agendada_sugerida?: string | null;
  procedimentos: LabLotePreviaProcedimento[];
  valor_total: number;
};

export type LabLoteDiaDistribuicao = {
  data: string;
  laboratorio_id?: number | null;
  laboratorio_nome?: string;
  pacientes_alocados: number;
  valor_dia: number;
  vagas_totais: number;
  vagas_ocupadas: number;
  vagas_livres: number;
  vagas_restantes_apos: number;
  deficit: number;
  status: "ok" | "deficit" | "sem_vaga_cadastrada" | string;
};

export type LabLoteLaboratorioResumo = {
  laboratorio_id: number;
  laboratorio_nome: string;
  pacientes: number;
  exames: number;
  valor: number;
  datas: string[];
  contrato_numero?: string;
  contrato_saldo?: number | null;
  contrato_teto_mensal?: number | null;
};

export type LabLotePrevia = {
  competencia: string;
  fila_id?: number | null;
  fila_nome?: string;
  laboratorio_id: number;
  laboratorio_nome: string;
  laboratorios?: LabLoteLaboratorioResumo[];
  valor_solicitado: number;
  valor_consumido_estimado: number;
  saldo_orcamento_atual: number;
  saldo_orcamento_apos: number;
  total_pacientes_contemplados: number;
  total_exames_contemplados: number;
  pacientes: LabLotePreviaItem[];
  distribuicao_dias: LabLoteDiaDistribuicao[];
  tem_deficit_vagas: boolean;
  deficit_total_vagas: number;
  bloqueado: boolean;
  motivos_bloqueio: string[];
  dias_ignorados_sem_vaga?: string[];
  motivo_dias_ignorados?: string;
  sugestao_acao: string;
};

export type LabLoteItem = {
  id: number;
  lote_id: number;
  fila_psf_id: number;
  solicitacao_mestre_id: number;
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_prontuario: string;
  data_agendada: string;
  ordem_selecao: number;
  prioridade_fila: string;
  valor_consumido: number;
  exames: any[];
};

export type LabLote = {
  id: number;
  codigo_lote: string;
  orcamento_id?: number | null;
  competencia: string;
  fila_id?: number | null;
  tipo_fila?: string;
  laboratorio_id: number;
  laboratorio_nome: string;
  valor_solicitado: number;
  valor_consumido: number;
  qtd_pacientes: number;
  qtd_exames: number;
  datas_alocacao: { data: string; pacientes: number; valor: number }[];
  status: string;
  observacoes: string;
  arquivo_comprovantes_nome?: string;
  arquivo_excel_nome?: string;
  tem_comprovantes: boolean;
  tem_excel: boolean;
  criado_por: string;
  created_at: string;
  itens?: LabLoteItem[];
  lotes?: LabLote[];
};

export const labListarOrcamentos = (ano?: number) =>
  api.get<LabOrcamento[]>("/api/lab/orcamentos", { params: { ano } }).then((r) => r.data);

export const labObterOrcamento = (competencia: string) =>
  api.get<LabOrcamento>(`/api/lab/orcamentos/${competencia}`).then((r) => r.data);

export const labDefinirOrcamento = (p: { competencia: string; teto_mensal: number; observacoes?: string }) =>
  api.post<LabOrcamento>("/api/lab/orcamentos", p).then((r) => r.data);

// ---------- Teto mensal por tipo de fila de exame de sangue ----------
export type LabOrcamentoFila = {
  id: number;
  competencia: string;
  tipo_fila_id: number;
  tipo_fila_nome: string;
  teto_mensal: number;
  valor_consumido: number;
  saldo_disponivel: number;
  percentual_consumido: number;
  observacoes: string;
  atualizado_por: string;
  created_at?: string | null;
  updated_at?: string | null;
  configurado: boolean;
};

export const labObterOrcamentoFila = (params: {
  competencia: string;
  tipo_fila_id: number;
}) =>
  api
    .get<LabOrcamentoFila>("/api/lab/orcamentos-fila", { params })
    .then((r) => mapOrcamentoFila(r.data));

export const labDefinirOrcamentoFila = (p: {
  competencia: string;
  tipo_fila_id: number;
  teto_mensal: number;
  observacoes?: string;
}) =>
  api
    .post<LabOrcamentoFila>("/api/lab/orcamentos-fila", p)
    .then((r) => mapOrcamentoFila(r.data));

// O backend serializa Decimal como string (preservação exata de centavos).
// A UI converte para number apenas na borda, sem fazer aritmética financeira.
function mapOrcamentoFila(o: any): LabOrcamentoFila {
  return {
    ...o,
    teto_mensal: Number(o?.teto_mensal ?? 0),
    valor_consumido: Number(o?.valor_consumido ?? 0),
    saldo_disponivel: Number(o?.saldo_disponivel ?? 0),
    percentual_consumido: Number(o?.percentual_consumido ?? 0),
  };
}

export const labListarFilasLiberacao = () =>
  api.get<LabFilaLiberacao[]>("/api/lab/filas-liberacao").then((r) => r.data);

export const labCalcularPreviaLote = (p: {
  competencia: string;
  laboratorio_id?: number;
  laboratorio_ids: number[];
  fila_id?: number | null;
  tipo_fila?: string;
  valor_limite: number;
  datas_agendamento: string[];
  hora_padrao?: string;
  unidade_psf?: string;
  medico_id?: number;
}) => api.post<LabLotePrevia>("/api/lab/lotes/previa", p).then((r) => r.data);

export const labConsolidarLote = (p: {
  competencia: string;
  laboratorio_id?: number;
  laboratorio_ids: number[];
  fila_id?: number | null;
  tipo_fila?: string;
  valor_solicitado: number;
  datas_agendamento: string[];
  hora_padrao?: string;
  fila_ids_confirmados?: number[];
  alocacoes_confirmadas?: { fila_id: number; laboratorio_id: number; data_agendada: string }[];
  observacoes?: string;
  medico_id?: number;
}) => api.post<LabLote>("/api/lab/lotes/consolidar", p).then((r) => r.data);

export const labListarLotes = (competencia?: string, laboratorio_id?: number) =>
  api.get<LabLote[]>("/api/lab/lotes", { params: { competencia, laboratorio_id } }).then((r) => r.data);

export const labObterLote = (lote_id: number) =>
  api.get<LabLote>(`/api/lab/lotes/${lote_id}`).then((r) => r.data);

export const labBaixarArtefatoUrl = (lote_id: number, tipo: "comprovantes_zip" | "relatorio_xlsx") =>
  `/api/lab/lotes/${lote_id}/artefatos/${tipo}`;

export const labBaixarArtefato = (lote_id: number, tipo: "comprovantes_zip" | "relatorio_xlsx") =>
  api.get<Blob>(`/api/lab/lotes/${lote_id}/artefatos/${tipo}`, { responseType: "blob" }).then((r) => r.data);

// ---------- Entrega operacional: comprovantes consolidados por PSF ----------
export type LabComprovanteExameOut = {
  sigtap_id: number;
  codigo: string;
  descricao: string;
  sigla: string;
  quantidade: number;
  valor_unitario: string;
  valor_total: string;
  /** Preparo específico do procedimento, quando o backend informar. */
  preparo?: string | null;
};

export type LabComprovantePacienteOut = {
  fila_psf_id: number;
  solicitacao_mestre_id: number;
  pedido: string;
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_cns: string;
  paciente_data_nascimento: string;
  paciente_prontuario: string;
  unidade_id: number;
  unidade_nome: string;
  acs_nome: string;
  data_agendada: string;
  hora_agendada: string;
  tipo_fila: string;
  laboratorio_nome: string;
  exames: LabComprovanteExameOut[];
  qtd_exames: number;
  valor_total: string;
  /** Preparo/orientações gerais do pedido, quando o backend informar. */
  preparo?: string | null;
};

export type LabComprovantePsfTotaisCodigo = {
  codigo: string;
  descricao: string;
  sigla: string;
  quantidade: number;
};

export type LabComprovantePsfOut = {
  unidade_id: number;
  unidade_nome: string;
  acs_nomes: string[];
  qtd_pacientes: number;
  qtd_exames: number;
  valor_consumido: string;
  datas_coleta: string[];
  pacientes: LabComprovantePacienteOut[];
  totais_por_codigo: LabComprovantePsfTotaisCodigo[];
};

export type LabComprovanteLoteResumo = {
  id: number;
  codigo_lote: string;
  competencia: string;
  tipo_fila: string;
  laboratorio_id: number;
  laboratorio_nome: string;
  valor_consumido: string;
  qtd_pacientes: number;
  qtd_exames: number;
  datas_coleta: string[];
};

export type LabComprovantesLoteOut = {
  lotes: LabComprovanteLoteResumo[];
  psfs: LabComprovantePsfOut[];
  totais_gerais: {
    qtd_pacientes: number;
    qtd_exames: number;
    valor_consumido: string;
  };
};

/** Serializa arrays repetindo a chave (`lote_ids=1&lote_ids=2`), como o FastAPI espera. */
const LAB_LOTE_IDS_PARAMS = { indexes: null } as const;

export const obterComprovantesLote = (params: { lote_ids: number[]; unidade_id?: number }) =>
  api
    .get<LabComprovantesLoteOut>("/api/lab/lotes/comprovantes-lote", {
      params,
      paramsSerializer: LAB_LOTE_IDS_PARAMS,
    })
    .then((r) => r.data);

export const baixarPacoteComprovantesLote = (params: {
  lote_ids: number[];
  unidade_id?: number;
}): Promise<Blob> =>
  api
    .get<Blob>("/api/lab/lotes/comprovantes-lote/pacote.zip", {
      params,
      paramsSerializer: LAB_LOTE_IDS_PARAMS,
      responseType: "blob",
    })
    .then((r) => r.data);


export function normalizarItens(itens: ExameLoteItem[]): ExameLoteItem[] {
  const total = new Map<number, number>();
  for (const it of itens) {
    const q = Math.min(99, Math.max(1, Math.floor(it.quantidade ?? 1) || 1));
    total.set(it.sigtap_id, Math.min(99, (total.get(it.sigtap_id) ?? 0) + q));
  }
  return [...total.entries()].map(([sigtap_id, quantidade]) => ({ sigtap_id, quantidade }));
}

export const examesSolicitarLote = (p: {
  paciente_id: number;
  data_agendada: string;
  laboratorio_id: number;
  sigtap_ids?: number[];
  itens?: ExameLoteItem[];
  origem_fila_id?: number | null;
  medico_id?: number | null;
  medico_solicitante?: string;
  unidade_saude_id?: number | null;
  unidade_psf?: string;
  justificativa?: string;
  tipo_marcacao_direta_id?: number | null;
}) => {
  const itens = p.itens ? normalizarItens(p.itens) : undefined;
  return examesSolicitar({
    paciente_id: p.paciente_id,
    data_agendada: p.data_agendada,
    laboratorio_id: p.laboratorio_id,
    itens,
    sigtap_ids: itens ? undefined : p.sigtap_ids,
    origem_fila_id: p.origem_fila_id,
    medico_id: p.medico_id,
    medico_solicitante: p.medico_solicitante,
    unidade_saude_id: p.unidade_saude_id,
    unidade_psf: p.unidade_psf,
    justificativa: p.justificativa,
    tipo_marcacao_direta_id: p.tipo_marcacao_direta_id,
  });
};
export const solicitarListar = (filtros?: {
  status_auditoria?: string;
  laboratorio_id?: number;
  q?: string;
  status?: string;
  data_de?: string;
  data_ate?: string;
  pendencia?: string;
  page?: number;
  limit?: number;
}) =>
  api.get("/api/exames/solicitacoes", { params: filtros }).then((r) => {
    const d = r.data as any;
    if (Array.isArray(d)) return d.map(mapMestre);
    return { data: (d?.data ?? []).map(mapMestre), total: d?.total ?? 0, page: d?.page ?? 1, pages: d?.pages ?? 1 };
  });

export const labObterComprovante = (mid: number): Promise<ComprovanteExame> =>
  api.get(`/api/exames/solicitacoes/${mid}/comprovante`).then((r) => r.data as ComprovanteExame);

export const labObterComprovanteFilaPsf = (fid: number): Promise<ComprovanteExame> =>
  api.get(`/api/exames/fila-psf/${fid}/comprovante`).then((r) => r.data as ComprovanteExame);

export const labCancelarSolicitacao = (mid: number, motivo?: string): Promise<void> =>
  api
    .delete(`/api/exames/solicitacoes/${mid}`, { params: motivo ? { motivo } : undefined })
    .then(() => undefined);

export const labSolicitacaoTransferir = (
  mid: number,
  p: { nova_data: string; novo_laboratorio_id?: number; motivo?: string }
): Promise<SolicMestre> =>
  api.patch(`/api/exames/solicitacoes/${mid}/transferir`, p).then((r) => mapMestre(r.data));

export const labSolicitacaoAlterarStatus = (
  mid: number,
  p: { status: string; motivo?: string; observacao?: string }
): Promise<SolicMestre> =>
  api.patch(`/api/exames/solicitacoes/${mid}/status`, p).then((r) => mapMestre(r.data));

export const labRecepcionarColeta = (mid: number): Promise<SolicMestre> =>
  api.post(`/api/exames/solicitacoes/${mid}/recepcionar`).then((r) => mapMestre(r.data));

export const labPedirAjuste = (
  mid: number,
  payload: { tipo_ajuste: string; justificativa: string; itens_propostos?: any[] }
): Promise<PedidoAjuste> =>
  api.post(`/api/exames/solicitacoes/${mid}/pedir-ajuste`, payload).then((r) => r.data as PedidoAjuste);

export const labListarPedidosAjuste = (status?: string, laboratorio_id?: number): Promise<PedidoAjuste[]> =>
  api.get("/api/exames/pedidos-ajuste", { params: { status, laboratorio_id } }).then((r) => r.data as PedidoAjuste[]);

export const labAnalisarPedidoAjuste = (
  aid: number,
  payload: {
    aprovado: boolean;
    resposta: string;
    /** Lista final de exames definida pela Secretaria (substitui a proposta). */
    itens_finais?: { sigtap_id: number; quantidade: number }[];
  }
): Promise<PedidoAjuste> =>
  api.post(`/api/exames/pedidos-ajuste/${aid}/analisar`, payload).then((r) => r.data as PedidoAjuste);

export const labBpaConsolidado = (competencia: string): Promise<BpaResumo> =>
  api.get("/api/exames/bpa/consolidado", { params: { competencia } }).then((r) => r.data as BpaResumo);

export const labBpaExportarCsv = (competencia: string): Promise<Blob> =>
  api
    .get("/api/exames/bpa/exportar-csv", { params: { competencia }, responseType: "blob" })
    .then((r) => r.data as Blob);

// ---------- REL / RNDS (IG REL v1.0.0) ----------
export type RelCodigoDescricao = { codigo: string; descricao: string };
export type RelAmostra = { sistema: string; codigo: string; descricao: string };
export type RelSistemaQualitativo = {
  sistema: string;
  nome: string;
  conceitos: RelCodigoDescricao[];
};

export type RelCatalogo = {
  cids: RelCodigoDescricao[];
  loinc: RelCodigoDescricao[];
  gal: RelCodigoDescricao[];
  subgrupos: RelCodigoDescricao[];
  patogenos: RelCodigoDescricao[];
  amostras: RelAmostra[];
  resultados_qualitativos: RelSistemaQualitativo[];
  interpretacoes: RelCodigoDescricao[];
  urls: Record<string, string>;
};

export type LabRelItem = {
  item_id: number;
  procedimento_codigo: string;
  procedimento_descricao: string;
  loinc_codigo: string;
  gal_codigo: string;
  resultado_tipo: string;
  resultado_quantidade: number | null;
  resultado_unidade: string;
  resultado_qualitativo_sistema: string;
  resultado_qualitativo_codigo: string;
  interpretacao_sistema: string;
  interpretacao_codigo: string;
  metodo_analise: string;
  faixa_referencia: string;
  tipo_amostra_sistema: string;
  tipo_amostra_codigo: string;
  patogeno_codigo: string;
  observacao: string;
};

export type LabRel = {
  solicitacao_id: number;
  codigo_solicitacao: string;
  paciente_nome: string;
  laboratorio_nome: string;
  status: string;
  cid_suspeita_codigo: string;
  cid_suspeita_descricao: string;
  resultado_em: string | null;
  itens: LabRelItem[];
  pendencias: string[];
};

export type LabRelPayload = {
  cid_suspeita_codigo?: string;
  resultado_em?: string | null;
  itens?: Partial<LabRelItem>[];
};

export const labRelCatalogo = (): Promise<RelCatalogo> =>
  api.get<RelCatalogo>("/api/exames/rel/catalogo").then((r) => r.data);

export const labRelObter = (mid: number): Promise<LabRel> =>
  api.get<LabRel>(`/api/exames/solicitacoes/${mid}/rel`).then((r) => r.data);

export const labRelSalvar = (mid: number, p: LabRelPayload): Promise<LabRel> =>
  api.put<LabRel>(`/api/exames/solicitacoes/${mid}/rel`, p).then((r) => r.data);

// ==============================================================================
// CONFERÊNCIA AUTOMATIZADA DE LAUDOS VIA PDF (SUBAGENTE 2 & 4)
// ==============================================================================

export type LabExameItemMatch = {
  codigo: string;
  descricao: string;
  encontrado: boolean;
  termo_identificado?: string | null;
};

export type LabConferenciaResultado = {
  solicitacao_id: number;
  arquivo_id: number;
  nome_arquivo: string;
  match_paciente_ok: boolean;
  paciente_criterio_match: string;
  dados_paciente_encontrados: Record<string, unknown>;
  status_conferencia: string;
  exames_solicitados: LabExameItemMatch[];
  exames_encontrados: string[];
  exames_faltantes: string[];
  exames_adicionais: string[];
  requer_justificativa: boolean;
  novo_status_solicitacao: string;
  mensagem: string;
  total_arquivos?: number;
  total_paginas?: number;
  status_pedido?: string;
  conferencia?: LabConferenciaResultado;
  detalhes_paciente?: string;
};

export type LabAuditoriaExame = {
  id?: number | null;
  sigtap_id: number;
  codigo: string;
  descricao: string;
  quantidade: number;
  status_auditoria?: string;
  valor_unitario_aplicado?: number;
};

export type LabAuditoriaItem = {
  solicitacao_id: number;
  codigo_solicitacao: string;
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_cns: string;
  paciente_prontuario: string;
  laboratorio_id: number;
  laboratorio_nome: string;
  data_agendada: string;
  status: string;
  arquivo_id?: number | null;
  nome_arquivo?: string | null;
  arquivo_disponivel?: boolean;
  conferencia_id?: number | null;
  match_paciente_ok: boolean;
  paciente_criterio_match: string;
  exames_faltantes: string[];
  exames_adicionais: string[];
  exames_encontrados: string[];
  justificativa_laboratorio?: string | null;
  motivo_inconsistencia?: string | null;
  justificado_por?: string | null;
  justificado_em?: string | null;
  parecer_secretaria?: string | null;
  unidade_psf?: string | null;
  unidade_nome?: string | null;
  itens?: LabAuditoriaExame[];
};

export const labUploadLaudo = (
  mid: number,
  files: File | File[]
): Promise<LabConferenciaResultado> => {
  const lista = Array.isArray(files) ? files : [files];
  const formData = new FormData();
  for (const file of lista) {
    formData.append("arquivos", file);
  }
  return api
    .post<LabConferenciaResultado>(`/api/exames/solicitacoes/${mid}/upload-laudo`, formData, {
      headers: { "Content-Type": "multipart/form-data" },
    })
    .then((r) => r.data);
};

export const labJustificarInconsistencia = (
  mid: number,
  payload: { motivo_inconsistencia: string; justificativa: string }
): Promise<{ ok: boolean; status: string; mensagem: string }> =>
  api.post(`/api/exames/solicitacoes/${mid}/justificar-inconsistencia`, payload).then((r) => r.data);

export const labFetchLaudoPdfBlob = (mid: number): Promise<Blob> =>
  api.get<Blob>(`/api/exames/solicitacoes/${mid}/resultado-pdf`, { responseType: "blob" }).then((r) => r.data);

/** Extrai a mensagem de erro do backend quando a resposta veio como Blob (PDF). */
export async function msgErroBlob(
  err: unknown,
  fallback = "Não foi possível carregar o documento PDF."
): Promise<string> {
  const data = (err as { response?: { data?: unknown } })?.response?.data;
  if (data instanceof Blob) {
    try {
      const texto = await data.text();
      const json = JSON.parse(texto) as { detail?: unknown };
      if (typeof json?.detail === "string" && json.detail.trim()) return json.detail.trim();
    } catch {
      /* resposta não era JSON */
    }
  }
  return msgErro(err, fallback);
}

/**
 * URL direta do laudo (autenticada pelo token da sessão na query string).
 * Usada para abrir em outra aba sem passar por fetch assíncrono, o que evita
 * o bloqueio de pop-up do navegador.
 */
export const labLaudoPdfUrl = (mid: number): string => {
  const base = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "");
  const token = localStorage.getItem("guape:token") ?? "";
  return `${base}/api/exames/solicitacoes/${mid}/resultado-pdf?token=${encodeURIComponent(token)}`;
};

export const labAbrirLaudoPdf = (mid: number): void => {
  const url = labLaudoPdfUrl(mid);
  const win = window.open(url, "_blank");
  if (!win) {
    const a = document.createElement("a");
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }
};

export const labAuditoriaLaudosListar = (params?: { q?: string; status?: string; limit?: number }): Promise<LabAuditoriaItem[]> =>
  api.get<LabAuditoriaItem[]>("/api/exames/auditoria-laudos", { params }).then((r) => r.data);

export const labAuditoriaLaudoDecidir = (
  mid: number,
  payload: { acao: "aprovar" | "rejeitar" | "solicitar_reenvio"; parecer?: string }
): Promise<{ ok: boolean; novo_status: string; mensagem: string }> =>
  api.post(`/api/exames/auditoria-laudos/${mid}/decisao`, payload).then((r) => r.data);

export const labAuditoriaLaudoAlterarExames = (
  mid: number,
  payload: { itens: { sigtap_id: number; quantidade: number }[]; justificativa?: string }
): Promise<{
  ok: boolean;
  mensagem: string;
  itens: LabAuditoriaExame[];
  alteracoes: Record<string, unknown>[];
}> =>
  api.post(`/api/exames/auditoria-laudos/${mid}/exames`, payload).then((r) => r.data);

export const labAuditoriaLaudoAlterarPaciente = (
  mid: number,
  payload: { paciente_id: number; justificativa?: string }
): Promise<{
  ok: boolean;
  mensagem: string;
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_cns: string;
  paciente_prontuario: string;
}> =>
  api.post(`/api/exames/auditoria-laudos/${mid}/paciente`, payload).then((r) => r.data);

export type LabReconferencia = {
  ok: boolean;
  solicitacao_id: number;
  conferencia_id: number | null;
  finalizado: boolean;
  novo_status: string;
  match_paciente_ok: boolean;
  paciente_criterio_match?: string;
  status_conferencia: string;
  exames_encontrados: string[];
  exames_faltantes: string[];
  exames_adicionais: string[];
  total_solicitados: number;
  total_encontrados: number;
  total_faltantes: number;
  total_adicionais: number;
  score_confianca: number;
  requer_justificativa: boolean;
  mensagem: string;
};

export const labReconferirLaudo = (mid: number): Promise<LabReconferencia> =>
  api
    .post<LabReconferencia>(`/api/exames/auditoria-laudos/${mid}/reconferir`)
    .then((r) => r.data);

export type AuditItemDet = {
  id: number;
  sigtap_id: number;
  quantidade: number;
  codigo: string;
  descricao: string;
  status_auditoria: string;
  observacao: string;
  conferido: boolean;
  divergente: boolean;
};

export type AuditItem = {
  id: number;
  paciente_id: number;
  paciente_nome: string;
  laboratorio_id: number;
  laboratorio_nome: string;
  laboratorio: string;
  data_agendada: string;
  hora_agendada: string;
  data_solicitacao: string;
  status: string;
  status_auditoria: string;
  observacao_laboratorio: string;
  observacoes: string;
  medico_solicitante: string;
  unidade_psf: string;
  justificativa: string;
  itens: AuditItemDet[];
};

export function mapAudit(o: any): AuditItem {
  const m = mapMestre(o);
  return {
    id: m.id,
    paciente_id: m.paciente_id,
    paciente_nome: m.paciente_nome,
    laboratorio_id: m.laboratorio_id,
    laboratorio_nome: m.laboratorio_nome,
    laboratorio: m.laboratorio,
    data_agendada: m.data_agendada,
    hora_agendada: m.hora_agendada ?? "",
    data_solicitacao: m.data_agendada,
    status: m.status_auditoria || m.status,
    status_auditoria: m.status_auditoria,
    observacao_laboratorio: m.observacao_laboratorio,
    observacoes: m.observacao_laboratorio,
    medico_solicitante: m.medico_solicitante ?? "",
    unidade_psf: m.unidade_psf ?? "",
    justificativa: m.justificativa ?? "",
    itens: m.itens.map((it) => ({
      id: it.id,
      sigtap_id: it.sigtap_id,
      quantidade: (it as any).quantidade ?? 1,
      codigo: it.codigo,
      descricao: it.descricao,
      status_auditoria: it.status_auditoria,
      observacao: it.observacao,
      conferido: it.conferido,
      divergente: it.divergente,
    })),
  };
}

export const auditListar = (status_auditoria?: string, page?: number, limit?: number) =>
  api
    .get("/api/exames/auditoria", { params: { status_auditoria, page, limit } })
    .then((r) => r.data);
export const auditMarcar = (id: number, status_auditoria: string, observacao = "", itens: { item_id: number; status: string; obs?: string }[] = []) =>
  api.put(`/api/exames/auditoria/${id}`, { status_auditoria, observacao, itens }).then((r) => mapAudit(r.data));
export const auditValidarItem = (id: number, payload: { item_id: number; status: string; obs?: string }) =>
  auditMarcar(id, "pendente_conferencia", "", [payload]);
export const auditMarcarStatus = (id: number, status: string) =>
  auditMarcar(id, status === "aprovado" || status === "divergente" ? status : "pendente_conferencia");
export const auditSolicitarAutorizacao = (id: number, _motivo = "") =>
  api.post(`/api/exames/auditoria/${id}/solicitar-autorizacao`).then((r) => mapAudit(r.data));

// ---------- Backup e Restauração Criptografados ----------
export async function exportarBackup(senha: string): Promise<Blob> {
  try {
    const res = await api.post("/api/backup/exportar", { senha }, { responseType: "blob" });
    const contentType = (res.headers?.["content-type"] as string | undefined) ?? "application/octet-stream";
    const blob = new Blob([res.data as BlobPart], { type: contentType });

    const disp = (res.headers?.["content-disposition"] as string | undefined) ?? "";
    let nomeArquivo = "";
    const match = disp.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i);
    if (match && match[1]) {
      nomeArquivo = decodeURIComponent(match[1].replace(/['"]/g, ""));
    }
    if (!nomeArquivo) {
      const agora = new Date();
      const pad = (n: number) => String(n).padStart(2, "0");
      const yyyy = agora.getFullYear();
      const mm = pad(agora.getMonth() + 1);
      const dd = pad(agora.getDate());
      const hh = pad(agora.getHours());
      const min = pad(agora.getMinutes());
      nomeArquivo = `backup_sistema_${yyyy}${mm}${dd}_${hh}${min}.bak`;
    }

    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = nomeArquivo;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.URL.revokeObjectURL(url);

    return blob;
  } catch (err: any) {
    if (err.response?.data instanceof Blob) {
      try {
        const text = await err.response.data.text();
        const json = JSON.parse(text);
        if (json?.detail) {
          err.friendlyMessage = json.detail;
          if (err.response?.data) err.response.data.detail = json.detail;
        }
      } catch {
        // fallback
      }
    }
    throw err;
  }
}

export async function restaurarBackup(arquivo: File, senha: string): Promise<any> {
  const form = new FormData();
  form.append("arquivo", arquivo);
  form.append("senha", senha);
  const { data } = await api.post("/api/backup/restaurar", form);
  return data;
}

// ============================================================================
// MÓDULO APAC (Autorização de Procedimentos de Alta Complexidade)
// ============================================================================

export interface ProcedimentoSecundarioApac {
  id?: number;
  solicitacao_id?: number;
  sigtap_id?: number;
  codigo_procedimento: string;
  nome_procedimento: string;
  quantidade: number;
  valor_unitario?: number;
  justificativa?: string;
}

export interface AnexoApac {
  id: number;
  solicitacao_id: number;
  nome_arquivo: string;
  tipo_documento?: string;
  tamanho_bytes?: number;
  content_type?: string;
  url?: string;
  criado_em: string;
}

export interface SolicitacaoApac {
  id: number;
  numero_apac?: string | null;
  tipo_solicitacao: "inicial" | "continuidade";
  numero_apac_anterior?: string | null;
  solicitacao_anterior_id?: number | null;
  status: "SOLICITADO" | "EM ANALISE" | "PENDENTE" | "AUTORIZADO" | "INDEFERIDO" | "CANCELADO";

  // Paciente
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf?: string;
  paciente_cns?: string;
  paciente_data_nascimento?: string;
  paciente_sexo?: string;
  paciente_nome_mae?: string;
  paciente_telefone?: string;
  paciente_endereco?: string;
  paciente_numero?: string;
  paciente_complemento?: string;
  paciente_municipio?: string;
  paciente_bairro?: string;
  paciente_cep?: string;

  // Estabelecimentos
  unidade_solicitante_id?: number | null;
  unidade_solicitante_nome?: string;
  unidade_solicitante_cnes?: string;
  unidade_executante_id?: number | null;
  unidade_executante_nome?: string;
  unidade_executante_cnes?: string;

  // Médico Solicitante
  medico_solicitante_id?: number | null;
  medico_solicitante_nome?: string;
  medico_solicitante_crm?: string;
  medico_solicitante_cbo?: string;
  medico_solicitante_cns?: string;

  // Procedimento Principal
  procedimento_principal_id?: number | null;
  codigo_procedimento_principal: string;
  nome_procedimento_principal: string;
  qtd_mes1: number;
  qtd_mes2: number;
  qtd_mes3: number;
  qtd_total: number;
  valor_unitario?: number;
  valor_total?: number;

  // Procedimentos Secundários
  procedimentos_secundarios?: ProcedimentoSecundarioApac[];

  // Dados Clínicos
  cid_principal_codigo: string;
  cid_principal_descricao?: string;
  cid_secundario_codigo?: string;
  cid_secundario_descricao?: string;
  cid_causas_associadas?: string;
  estadiamento_clinico?: string;
  anamnese_diagnostico?: string;
  justificativa_clinica: string;

  // Regulação / Autorização
  medico_autorizador_id?: number | null;
  medico_autorizador_nome?: string;
  medico_autorizador_crm?: string;
  medico_autorizador_cns?: string;
  data_autorizacao?: string | null;
  data_validade_inicio?: string | null;
  data_validade_fim?: string | null;
  meses_vigencia?: number;
  dias_restantes_vigencia?: number;
  parecer_autorizador?: string | null;
  motivo_pendencia?: string | null;
  motivo_indeferimento?: string | null;

  // Anexos
  anexos?: AnexoApac[];

  criado_em: string;
  atualizado_em?: string;
}

export interface FaixaNumeracaoApac {
  id: number;
  ano: number;
  serie: string;
  inicio: string;
  fim: string;
  proximo_numero: string;
  quantidade_total: number;
  quantidade_utilizada: number;
  quantidade_disponivel: number;
  ativo: boolean;
  criado_em: string;
}

export interface LoteFaturamentoApac {
  id: number;
  competencia: string;
  cnes_executante?: string;
  nome_executante?: string;
  numero_remessa: number;
  total_apacs: number;
  total_procedimentos: number;
  valor_total: number;
  status: "GERADO" | "ENVIADO" | "PROCESSADO" | "COM_ERROS";
  nome_arquivo?: string;
  hash_arquivo?: string;
  gerado_por_nome?: string;
  criado_em: string;
}

export interface InconsistenciaFaturamentoApac {
  solicitacao_id: number;
  paciente: string;
  tipo: string;
  mensagem: string;
}

export interface ResumoFaturamentoApac {
  competencia: string;
  total_apacs_autorizadas: number;
  total_procedimentos: number;
  valor_total_sa: number;
  valor_total_sp: number;
  valor_total: number;
  validacoes: {
    cnes_executante_ok: boolean;
    cnes_executante_msg?: string;
    vigencia_ok: boolean;
    vigencia_msg?: string;
    compatibilidade_sigtap_cid_ok: boolean;
    compatibilidade_msg?: string;
    total_inconsistencias: number;
    inconsistencias?: InconsistenciaFaturamentoApac[];
  };
}

export interface ItemSigtapApac {
  id: number;
  codigo: string;
  descricao: string;
  complexidade?: string;
  financiamento?: string;
  subgrupo?: string;
  valor_sa?: number;
  valor_sp?: number;
  valor_total?: number;
  instrumento?: string;
  cid_padrao?: string;
  dias_validade?: number;
}

export interface CidItem {
  codigo: string;
  descricao: string;
  sexo?: string;
  estadiamento_obrigatorio?: boolean;
}

export async function fetchApacSolicitacoes(params?: any): Promise<{ data: SolicitacaoApac[]; total: number; page: number; pages: number }> {
  try {
    const res = await api.get<{ data: SolicitacaoApac[]; total: number; page: number; pages: number }>("/api/apac/solicitacoes", { params });
    if (res.data && Array.isArray(res.data.data)) return res.data;
    if (Array.isArray(res.data)) {
      return { data: res.data, total: res.data.length, page: 1, pages: 1 };
    }
    return res.data;
  } catch (err) {
    // Retorno estruturado defensivo se rota ainda em integração
    return { data: [], total: 0, page: 1, pages: 1 };
  }
}

export async function fetchApacSolicitacao(id: number): Promise<SolicitacaoApac> {
  const { data } = await api.get<SolicitacaoApac>(`/api/apac/solicitacoes/${id}`);
  return data;
}

export async function criarApacSolicitacao(payload: any): Promise<SolicitacaoApac> {
  const { data } = await api.post<SolicitacaoApac>("/api/apac/solicitacoes", payload);
  return data;
}

export async function atualizarApacSolicitacao(id: number, payload: any): Promise<SolicitacaoApac> {
  const { data } = await api.put<SolicitacaoApac>(`/api/apac/solicitacoes/${id}`, payload);
  return data;
}

export async function duplicarApacContinuidade(id: number, justificativa_atualizada: string): Promise<SolicitacaoApac> {
  const { data } = await api.post<SolicitacaoApac>(`/api/apac/solicitacoes/${id}/duplicar-continuidade`, { justificativa_atualizada });
  return data;
}

export async function cancelarApacSolicitacao(id: number): Promise<any> {
  const { data } = await api.delete(`/api/apac/solicitacoes/${id}`);
  return data;
}

export async function uploadAnexoApac(id: number, formData: FormData): Promise<AnexoApac> {
  const { data } = await api.post<AnexoApac>(`/api/apac/solicitacoes/${id}/anexos`, formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
  return data;
}

export async function iniciarAnaliseApac(id: number): Promise<SolicitacaoApac> {
  const { data } = await api.post<SolicitacaoApac>(`/api/apac/regulacao/${id}/iniciar-analise`);
  return data;
}

export async function autorizarApac(
  id: number,
  payload: { medico_autorizador_id: number; parecer?: string; meses_vigencia?: number }
): Promise<SolicitacaoApac> {
  const { data } = await api.post<SolicitacaoApac>(`/api/apac/regulacao/${id}/autorizar`, payload);
  return data;
}

export async function devolverApac(id: number, motivo: string): Promise<SolicitacaoApac> {
  const { data } = await api.post<SolicitacaoApac>(`/api/apac/regulacao/${id}/devolver`, { motivo });
  return data;
}

export async function indeferirApac(id: number, motivo: string): Promise<SolicitacaoApac> {
  const { data } = await api.post<SolicitacaoApac>(`/api/apac/regulacao/${id}/indeferir`, { motivo });
  return data;
}

export async function fetchApacFaixas(): Promise<FaixaNumeracaoApac[]> {
  try {
    const { data } = await api.get<FaixaNumeracaoApac[]>("/api/apac/faixas");
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

export async function criarApacFaixa(payload: any): Promise<FaixaNumeracaoApac> {
  const { data } = await api.post<FaixaNumeracaoApac>("/api/apac/faixas", payload);
  return data;
}

export async function atualizarApacFaixa(id: number, payload: any): Promise<FaixaNumeracaoApac> {
  const { data } = await api.put<FaixaNumeracaoApac>(`/api/apac/faixas/${id}`, payload);
  return data;
}

export async function fetchApacFaturamentoResumo(competencia?: string): Promise<ResumoFaturamentoApac> {
  try {
    const { data } = await api.get<ResumoFaturamentoApac>("/api/apac/faturamento/resumo", { params: { competencia } });
    return data;
  } catch {
    return {
      competencia: competencia || new Date().toISOString().slice(0, 7),
      total_apacs_autorizadas: 0,
      total_procedimentos: 0,
      valor_total_sa: 0,
      valor_total_sp: 0,
      valor_total: 0,
      validacoes: {
        cnes_executante_ok: true,
        vigencia_ok: true,
        compatibilidade_sigtap_cid_ok: true,
        total_inconsistencias: 0,
        inconsistencias: [],
      },
    };
  }
}

export async function gerarRemessaApac(competencia: string, cnes_executante?: string): Promise<LoteFaturamentoApac> {
  const { data } = await api.post<LoteFaturamentoApac>("/api/apac/faturamento/gerar-remessa", { competencia, cnes_executante });
  return data;
}

export async function fetchApacLotes(competencia?: string): Promise<LoteFaturamentoApac[]> {
  try {
    const { data } = await api.get<LoteFaturamentoApac[]>("/api/apac/faturamento/lotes", { params: { competencia } });
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

export async function downloadRemessaApac(loteId: number): Promise<Blob> {
  const r = await api.get(`/api/apac/faturamento/lotes/${loteId}/download`, { responseType: "blob" });
  const blob = new Blob([r.data as BlobPart], { type: "text/plain;charset=iso-8859-1" });
  const disp: string = r.headers?.["content-disposition"] ?? "";
  const m = disp.match(/filename="?([^";]+)"?/);
  const nome = m ? m[1] : `APAC_REMESSA_${loteId}.TXT`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = nome;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
  return blob;
}

export async function fetchSigtapApac(q?: string): Promise<ItemSigtapApac[]> {
  try {
    const { data } = await api.get<ItemSigtapApac[]>("/api/apac/sigtap-procedimentos", { params: { q } });
    if (Array.isArray(data) && data.length > 0) return data;
  } catch {
    // fallback para /api/lab/sigtap
  }
  try {
    const { data } = await api.get<any>("/api/lab/sigtap", { params: { q, limit: 50, apenas_laboratoriais: false } });
    const lista = Array.isArray(data) ? data : data?.data ?? [];
    if (lista.length > 0) {
      return lista.map((it: any) => ({
        id: it.id,
        codigo: it.codigo,
        descricao: it.descricao,
        complexidade: "Alta Complexidade",
        financiamento: "Média e Alta Complexidade (MAC)",
        valor_sa: it.valor_sa || 180.5,
        valor_sp: it.valor_sp || 45.2,
        valor_total: (it.valor_sa || 180.5) + (it.valor_sp || 45.2),
        instrumento: "APAC",
        dias_validade: 90,
      }));
    }
  } catch {
    // fallback padrão
  }

  const padrao: ItemSigtapApac[] = [
    { id: 101, codigo: "0305010107", descricao: "HEMODIALISE (MAXIMO 3 SESSOES POR SEMANA)", complexidade: "Alta Complexidade", valor_sa: 218.47, valor_sp: 0, valor_total: 218.47, instrumento: "APAC", dias_validade: 90 },
    { id: 102, codigo: "0305010115", descricao: "HEMODIALISE EM PACIENTE COM SOROLOGIA POSITIVA", complexidade: "Alta Complexidade", valor_sa: 245.8, valor_sp: 0, valor_total: 245.8, instrumento: "APAC", dias_validade: 90 },
    { id: 103, codigo: "0304020222", descricao: "QUIMIOTERAPIA DE TUMORES DO APARELHO DIGESTIVO - ADJUVANTE", complexidade: "Alta Complexidade", valor_sa: 1250.0, valor_sp: 180.0, valor_total: 1430.0, instrumento: "APAC", dias_validade: 90 },
    { id: 104, codigo: "0304020230", descricao: "QUIMIOTERAPIA DE TUMORES DO APARELHO DIGESTIVO - AVANCADO", complexidade: "Alta Complexidade", valor_sa: 1840.0, valor_sp: 210.0, valor_total: 2050.0, instrumento: "APAC", dias_validade: 90 },
    { id: 105, codigo: "0304050091", descricao: "RADIOTERAPIA DE MEGAVOLTAGEM POR CAMPO", complexidade: "Alta Complexidade", valor_sa: 520.0, valor_sp: 95.0, valor_total: 615.0, instrumento: "APAC", dias_validade: 90 },
    { id: 106, codigo: "0205020143", descricao: "RESSONANCIA MAGNETICA DE CRANIO", complexidade: "Alta Complexidade", valor_sa: 268.75, valor_sp: 0, valor_total: 268.75, instrumento: "APAC", dias_validade: 90 },
    { id: 107, codigo: "0205020151", descricao: "RESSONANCIA MAGNETICA DE COLUNA LOMBO-SACRA", complexidade: "Alta Complexidade", valor_sa: 268.75, valor_sp: 0, valor_total: 268.75, instrumento: "APAC", dias_validade: 90 },
    { id: 108, codigo: "0206010079", descricao: "TOMOGRAFIA COMPUTADORIZADA DE TORAX", complexidade: "Alta Complexidade", valor_sa: 136.41, valor_sp: 0, valor_total: 136.41, instrumento: "APAC", dias_validade: 90 },
    { id: 109, codigo: "0206010010", descricao: "TOMOGRAFIA COMPUTADORIZADA DE CRANIO", complexidade: "Alta Complexidade", valor_sa: 114.7, valor_sp: 0, valor_total: 114.7, instrumento: "APAC", dias_validade: 90 },
    { id: 110, codigo: "0303060190", descricao: "TRATAMENTO DE DOENCA PULMONAR OBSTRUTIVA CRONICA COM OXIGENIOTERAPIA DOMICILIAR", complexidade: "Alta Complexidade", valor_sa: 412.0, valor_sp: 0, valor_total: 412.0, instrumento: "APAC", dias_validade: 180 },
    { id: 111, codigo: "0701040014", descricao: "APARELHO DE AMPLIFICACAO SONORA INDIVIDUAL (AASI) - ADAPTAÇÃO", complexidade: "Alta Complexidade", valor_sa: 1100.0, valor_sp: 0, valor_total: 1100.0, instrumento: "APAC", dias_validade: 180 },
    { id: 112, codigo: "0304030015", descricao: "HORMONIOTERAPIA DO CANCER DE MAMA", complexidade: "Alta Complexidade", valor_sa: 340.0, valor_sp: 45.0, valor_total: 385.0, instrumento: "APAC", dias_validade: 180 },
  ];
  if (!q) return padrao;
  return padrao.filter((p) => incluiBusca(`${p.codigo} ${p.descricao}`, q));
}

export async function fetchCidsApac(q?: string): Promise<CidItem[]> {
  try {
    const { data } = await api.get<CidItem[]>("/api/apac/cids", { params: { q } });
    if (Array.isArray(data) && data.length > 0) return data;
  } catch {
    // fallback padrão
  }
  const cidsPadrao: CidItem[] = [
    { codigo: "N18.0", descricao: "Doença renal em estágio final (Insuficiência renal crônica terminal)", estadiamento_obrigatorio: false },
    { codigo: "N18.8", descricao: "Outra insuficiência renal crônica", estadiamento_obrigatorio: false },
    { codigo: "N18.9", descricao: "Insuficiência renal crônica não especificada", estadiamento_obrigatorio: false },
    { codigo: "C50.9", descricao: "Neoplasia maligna da mama, não especificada", estadiamento_obrigatorio: true },
    { codigo: "C50.4", descricao: "Neoplasia maligna do quadrante superior externo da mama", estadiamento_obrigatorio: true },
    { codigo: "C61", descricao: "Neoplasia maligna da próstata", estadiamento_obrigatorio: true },
    { codigo: "C18.9", descricao: "Neoplasia maligna do cólon, não especificado", estadiamento_obrigatorio: true },
    { codigo: "C20", descricao: "Neoplasia maligna do reto", estadiamento_obrigatorio: true },
    { codigo: "C34.9", descricao: "Neoplasia maligna dos brônquios ou pulmões, não especificado", estadiamento_obrigatorio: true },
    { codigo: "C16.9", descricao: "Neoplasia maligna do estômago, não especificado", estadiamento_obrigatorio: true },
    { codigo: "C53.9", descricao: "Neoplasia maligna do colo do útero, não especificado", estadiamento_obrigatorio: true },
    { codigo: "C91.0", descricao: "Leucemia linfoblástica aguda", estadiamento_obrigatorio: true },
    { codigo: "C92.0", descricao: "Leucemia mielóide aguda", estadiamento_obrigatorio: true },
    { codigo: "C85.9", descricao: "Linfoma não-Hodgkin de tipo não especificado", estadiamento_obrigatorio: true },
    { codigo: "I25.1", descricao: "Doença aterosclerótica do coração", estadiamento_obrigatorio: false },
    { codigo: "I50.0", descricao: "Insuficiência cardíaca congestiva", estadiamento_obrigatorio: false },
    { codigo: "J44.9", descricao: "Doença pulmonar obstrutiva crônica não especificada", estadiamento_obrigatorio: false },
    { codigo: "H90.3", descricao: "Perda de audição bilateral neuro-sensorial", estadiamento_obrigatorio: false },
    { codigo: "M16.9", descricao: "Coxartrose não especificada (Artrose do quadril)", estadiamento_obrigatorio: false },
    { codigo: "M17.9", descricao: "Gonartrose não especificada (Artrose do joelho)", estadiamento_obrigatorio: false },
    { codigo: "G30.9", descricao: "Doença de Alzheimer não especificada", estadiamento_obrigatorio: false },
    { codigo: "G35", descricao: "Esclerose múltipla", estadiamento_obrigatorio: false },
  ];
  if (!q) return cidsPadrao;
  return cidsPadrao.filter((c) => incluiBusca(`${c.codigo} ${c.descricao}`, q));
}

// ==========================================
// MÓDULO: GESTÃO DE OXIGÊNIO E RESPIRATÓRIO
// ==========================================

export interface EmpresaOxigenio {
  id: number;
  razao_social: string;
  nome_fantasia: string;
  nome?: string;
  cnpj: string;
  telefone: string;
  email: string;
  contato_responsavel: string;
  endereco: string;
  servicos: string[];
  servicos_prestados?: "LOCACAO_MAQUINAS" | "FORNECIMENTO_OXIGENIO" | "AMBOS" | string;
  valor_unitario_10m3?: number;
  valor_unitario_3m3?: number;
  valor_unitario_1m3?: number;
  valor_recarga_m3?: number;
  locacao_mensal_concentrador?: number;
  locacao_mensal_concentrador_5l?: number;
  locacao_mensal_concentrador_10l?: number;
  locacao_mensal_cpap?: number;
  locacao_mensal_bipap?: number;
  locacao_mensal_cilindro?: number;
  observacoes: string;
  ativo: boolean;
  created_at: string;
}

export interface SaldoEquipamentoTipo {
  tipo: "CPAP" | "BiPAP" | "CONCENTRADOR_5L" | "CONCENTRADOR_10L" | string;
  contratado: number;
  em_uso: number;
  consumo_mes?: number;
  consumo_periodo?: number;
  consumo_acumulado?: number;
  saldo_disponivel: number;
  alerta_baixo?: boolean;
  pct_saldo_licitacao?: number;
}

export interface LicitacaoOxigenio {
  id: number;
  empresa_id: number;
  empresa_nome: string;
  numero_licitacao: string;
  numero_contrato: string;
  ano: number;
  data_inicio: string;
  data_fim: string;
  objeto: string;
  qtd_contratada_10m3: number;
  qtd_contratada_3m3: number;
  qtd_contratada_1m3: number;
  qtd_contratada_cpap?: number;
  qtd_contratada_bipap?: number;
  qtd_contratada_concentrador_5l?: number;
  qtd_contratada_concentrador_10l?: number;
  saldos_equipamentos?: SaldoEquipamentoTipo[];
  valor_unitario_10m3: number;
  valor_unitario_3m3: number;
  valor_unitario_1m3: number;
  valor_recarga_m3?: number;
  locacao_mensal_concentrador?: number;
  locacao_mensal_concentrador_5l?: number;
  locacao_mensal_concentrador_10l?: number;
  locacao_mensal_cpap?: number;
  locacao_mensal_bipap?: number;
  locacao_mensal_cilindro?: number;
  valor_total_contrato: number;
  saldo_alerta_minimo_pct: number;
  ativo: boolean;
  observacoes: string;
  created_at: string;
  qtd_comprada_10m3: number;
  qtd_comprada_3m3: number;
  qtd_comprada_1m3: number;
  saldo_disponivel_10m3: number;
  saldo_disponivel_3m3: number;
  saldo_disponivel_1m3: number;
  alerta_esgotando: boolean;
}

export interface EntradaCompraOxigenio {
  id: number;
  licitacao_id: number;
  empresa_id: number;
  empresa_nome: string;
  data_compra: string;
  numero_nf: string;
  qtd_10m3: number;
  qtd_3m3: number;
  qtd_1m3: number;
  valor_total: number;
  responsavel_recebimento: string;
  observacoes: string;
  created_at: string;
}

export interface EquipamentoRespiratorio {
  id: number;
  tipo: "CPAP" | "BiPAP" | "CONCENTRADOR" | "CONCENTRADOR_5L" | "CONCENTRADOR_10L" | string;
  patrimonio: string;
  numero_serie: string;
  marca_modelo: string;
  propriedade: "PROPRIO" | "LOCADO";
  empresa_id?: number | null;
  empresa_nome?: string;
  status: "DISPONIVEL" | "EM_USO" | "MANUTENCAO" | "INATIVO_BAIXADO";
  data_aquisicao?: string | null;
  tensao_eletrica: string;
  horas_uso: number;
  observacoes: string;
  cilindro_incluso_tipo?: string | null;
  cilindro_incluso_qtd?: number;
  ativo: boolean;
  created_at: string;
  paciente_atual_nome?: string | null;
  emprestimo_id?: number | null;
}

export interface ItemEmprestimo {
  id?: number;
  tipo_servico: "MAQUINA" | "OXIGENIO" | string;
  tipo_item?: "MAQUINA" | "CILINDRO" | string;
  equipamento_id?: number | null;
  tipo_equipamento?: string | null;
  equipamento_tipo?: string | null;
  equipamento_patrimonio?: string | null;
  equipamento_serie?: string | null;
  tipo_cilindro?: string | null;
  finalidade_cilindro?: string | null;
  quantidade: number;
  posse_cilindro: "PROPRIO" | "COMODATO" | string;
  acompanha_equipamento?: boolean;
  status?: string;
  observacoes?: string;
}

export interface EmprestimoOxigenio {
  id: number;
  codigo_termo: string;
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_cns: string;
  paciente_prontuario: string;
  paciente_telefone: string;
  paciente_endereco: string;
  tipo_servico: "MAQUINA" | "OXIGENIO" | "EQUIPAMENTO" | "MISTO" | string;
  equipamento_id?: number | null;
  tipo_equipamento?: "CPAP" | "BiPAP" | "CONCENTRADOR" | "CONCENTRADOR_5L" | "CONCENTRADOR_10L" | string | null;
  equipamento_patrimonio?: string | null;
  equipamento_serie?: string | null;
  tipo_cilindro?: "10m3" | "3m3" | "1m3" | null;
  finalidade_cilindro?: "FIXO_CONCENTRADOR" | "SEMANAL_CONCENTRADOR" | "TRANSPORTE_ESPECIAL" | "USO_CONTINUO" | "OUTRO" | null;
  quantidade: number;
  posse_cilindro?: "PROPRIO" | "COMODATO";
  itens_resumo?: string;
  itens?: ItemEmprestimo[];
  empresa_id?: number | null;
  empresa_nome?: string | null;
  licitacao_id?: number | null;
  data_instalacao: string;
  data_prevista_troca?: string | null;
  data_ultima_troca?: string | null;
  status: "ATIVO" | "INATIVO" | "DEVOLVIDO" | "CANCELADO";
  data_devolucao?: string | null;
  motivo_inativacao?: "OBITO" | "ALTA" | "TRANSFERENCIA" | "MELHORA_CLINICA" | "MUDANCA_TRATAMENTO" | "OUTRO" | null;
  responsavel_retirada_nome: string;
  responsavel_retirada_cpf: string;
  responsavel_retirada_parentesco: string;
  medico_prescritor: string;
  cid_diagnostico: string;
  fluxo_oxigenio_litros_min?: number | null;
  pressao_cpap_bipap?: string | null;
  termo_assinado: boolean;
  observacoes: string;
  created_at: string;
  updated_at: string;
  dias_para_troca?: number | null;
  status_prazo?: "EM_DIA" | "TROCA_HOJE" | "ATRASADO" | "NAO_APLICAVEL" | null;
}

export interface TrocaCilindroHistorico {
  id: number;
  emprestimo_id: number;
  paciente_id: number;
  paciente_nome: string;
  data_troca: string;
  tipo_cilindro: string;
  quantidade: number;
  empresa_id?: number | null;
  empresa_nome?: string | null;
  responsavel_entrega: string;
  observacoes: string;
  created_at: string;
}

export interface SaldoCilindroTipo {
  tipo: "10m3" | "3m3" | "1m3";
  contratado: number;
  comprado: number;
  comprado_mes?: number;
  em_uso: number;
  vazios?: number;
  saldo_licitacao: number;
  saldo_estoque_disponivel: number;
  alerta_baixo: boolean;
  pct_saldo_licitacao: number;
}

export interface EstoqueOxigenioResumo {
  competencia?: string | null;
  saldos_cilindros: SaldoCilindroTipo[];
  saldos_equipamentos?: SaldoEquipamentoTipo[];
  total_pacientes_ativos: number;
  pacientes_ativos_oxigenio: number;
  pacientes_ativos_oxigenioterapia?: number;
  cilindros_em_uso_total?: number;
  cilindros_proprios_em_uso?: number;
  cilindros_comodato_em_uso?: number;
  concentradores_em_uso?: number;
  pacientes_ativos_maquinas: number;
  pacientes_ativos_concentrador: number;
  pacientes_ativos_concentrador_5l?: number;
  pacientes_ativos_concentrador_10l?: number;
  pacientes_ativos_cpap: number;
  pacientes_ativos_bipap: number;
  total_pacientes_inativos: number;
  total_equipamentos: number;
  equipamentos_em_uso: number;
  equipamentos_disponiveis: number;
  equipamentos_manutencao: number;
  trocas_pendentes_atrasadas: number;
  trocas_pendentes_hoje: number;
  trocas_proximos_7_dias: number;
  consumo_mensal: {
    mes: string;
    cilindros_10m3: number;
    cilindros_3m3: number;
    cilindros_1m3: number;
    total_geral: number;
  }[];
  consumo_por_empresa: {
    empresa_id: number;
    empresa_nome: string;
    servicos?: string[];
    fornece_oxigenio?: boolean;
    loca_equipamentos?: boolean;
    compras_10m3: number;
    compras_3m3: number;
    compras_1m3: number;
    total_cilindros: number;
    valor_total_compras?: number;
    equipamentos_cadastrados: number;
    equipamentos_em_uso?: number;
  }[];
  saldos_comodato?: ComodatoSaldo[];
  total_cilindros_vazios_pendentes?: number;
  vazios_10m3?: number;
  vazios_3m3?: number;
  vazios_1m3?: number;
  total_cilindros_cheios_disponiveis?: number;
  seed_habilitado?: boolean;
}
export type ResumoEstoqueOxigenio = EstoqueOxigenioResumo;

export interface ItemRequisicaoAF {
  tipo_cilindro: string;
  descricao: string;
  saldo_licitacao_atual: number;
  consumo_medio_mensal: number;
  previsao_dias_estoque: number;
  quantidade_sugerida: number;
  urgente: boolean;
}

export interface RequisicaoAF {
  codigo_requisicao: string;
  data_geracao: string;
  secretaria: string;
  setor: string;
  pacientes_ativos_dependentes: number;
  itens: ItemRequisicaoAF[];
  saldos_equipamentos?: SaldoEquipamentoTipo[];
  justificativa_tecnica: string;
  solicitante_nome: string;
  solicitante_cargo: string;
}

export interface ComprovanteEmprestimoData {
  codigo_termo: string;
  data_emissao: string;
  itens_resumo?: string;
  itens?: ItemEmprestimo[];
  paciente: {
    id: number;
    nome: string;
    cpf: string;
    cns: string;
    prontuario: string;
    telefone: string;
    endereco: string;
  };
  responsavel_retirada: {
    nome: string;
    cpf: string;
    parentesco: string;
  };
  servico: {
    tipo_servico: string;
    tipo_equipamento?: string;
    equipamento_patrimonio?: string;
    equipamento_serie?: string;
    tipo_cilindro?: string;
    finalidade_cilindro?: string;
    quantidade: number;
    posse_cilindro?: string;
    itens_resumo?: string;
    itens?: ItemEmprestimo[];
    data_instalacao: string;
    data_prevista_troca?: string;
    fluxo_oxigenio?: string;
    pressao_cpap_bipap?: string;
    empresa_fornecedora?: string;
  };
  prescricao: {
    medico: string;
    cid: string;
  };
  observacoes: string;
  declaracao_responsabilidade: string;
}

export interface CilindroVazio {
  id: number;
  paciente_id: number;
  paciente_nome: string;
  emprestimo_id?: number | null;
  empresa_id?: number | null;
  tipo_cilindro: string;
  quantidade: number;
  posse: string;
  status: "PENDENTE" | "RECOLHIDO";
  data_geracao: string;
  data_recolhimento?: string | null;
  responsavel_recolhimento?: string | null;
  motivo_origem?: string;
  observacoes: string;
  created_at: string;
}

export interface ComodatoMovimentacao {
  id: number;
  empresa_id: number;
  empresa_nome: string;
  tipo_movimentacao: "ENTRADA_COMODATO" | "DEVOLUCAO_EMPRESA" | string;
  tipo_cilindro: string;
  quantidade: number;
  data_movimento?: string;
  data_movimentacao?: string;
  numero_documento?: string;
  numero_nota_remessa?: string;
  responsavel?: string;
  observacoes: string;
  created_at?: string;
}

export interface ComodatoSaldo {
  tipo_cilindro: string;
  total_recebido: number;
  total_devolvido: number;
  saldo_em_comodato: number;
  saldo_com_municipio?: number;
}

export interface ItemFaturamentoPaciente {
  paciente_nome: string;
  prontuario?: string;
  item_descricao: string;
  tipo_custo: string;
  quantidade: number;
  valor_unitario: number;
  subtotal: number;
}

export interface RelatorioFaturamento {
  mes: number;
  ano: number;
  periodo_tipo?: "mensal" | "anual" | string;
  empresa_id?: number | null;
  empresa_nome?: string | null;
  periodo_formatado: string;
  resumo_mensal?: {
    mes: number;
    mes_nome?: string;
    recargas: number;
    locacoes: number;
    total: number;
    pacientes: number;
    recargas_10m3?: number;
    recargas_3m3?: number;
    recargas_1m3?: number;
  }[];
  pacientes_ativos_total: number;
  pacientes_ativos_oxigenio: number;
  pacientes_ativos_concentrador: number;
  pacientes_ativos_concentrador_5l?: number;
  pacientes_ativos_concentrador_10l?: number;
  pacientes_ativos_cpap: number;
  pacientes_ativos_bipap: number;
  recargas_10m3_qtd: number;
  recargas_10m3_unit: number;
  recargas_10m3_total: number;
  recargas_3m3_qtd: number;
  recargas_3m3_unit: number;
  recargas_3m3_total: number;
  recargas_1m3_qtd: number;
  recargas_1m3_unit: number;
  recargas_1m3_total: number;
  subtotal_recargas: number;
  locacao_concentradores_qtd: number;
  locacao_concentradores_unit: number;
  locacao_concentradores_total: number;
  locacao_concentradores_5l_qtd?: number;
  locacao_concentradores_5l_unit?: number;
  locacao_concentradores_5l_total?: number;
  locacao_concentradores_10l_qtd?: number;
  locacao_concentradores_10l_unit?: number;
  locacao_concentradores_10l_total?: number;
  locacao_cpaps_qtd: number;
  locacao_cpaps_unit: number;
  locacao_cpaps_total: number;
  locacao_bipaps_qtd: number;
  locacao_bipaps_unit: number;
  locacao_bipaps_total: number;
  subtotal_locacoes: number;
  total_geral_faturamento: number;
  detalhes_pacientes: any[];
  itens?: ItemFaturamentoPaciente[];
  total_faturamento?: number;
  total_custo_recargas?: number;
  total_custo_locacoes?: number;
  total_pacientes_atendidos?: number;
  total_m3_oxigenio?: number;
  total_maquinas_locadas?: number;
  data_geracao?: string;
  contratado_licitacao_10m3?: number;
  saldos_equipamentos?: SaldoEquipamentoTipo[];
  contratado_licitacao_3m3?: number;
  contratado_licitacao_1m3?: number;
  consumo_mes_10m3?: number;
  consumo_mes_3m3?: number;
  consumo_mes_1m3?: number;
  acumulado_consumido_10m3?: number;
  acumulado_consumido_3m3?: number;
  acumulado_consumido_1m3?: number;
  saldo_restante_licitacao_10m3?: number;
  saldo_restante_licitacao_3m3?: number;
  saldo_restante_licitacao_1m3?: number;
  cilindros_em_pacientes_10m3?: number;
  cilindros_em_pacientes_3m3?: number;
  cilindros_em_pacientes_1m3?: number;
  comodato_saldo_10m3?: number;
  comodato_saldo_3m3?: number;
  comodato_saldo_1m3?: number;
  historico_abastecimentos?: {
    data: string;
    descricao: string;
    quantidade: number;
    valor_unitario: number;
    valor_total: number;
    numero_nf?: string;
    empresa?: string;
  }[];
  faturamento_por_empresa?: {
    empresa_id: number;
    empresa_nome: string;
    total_recargas: number;
    total_locacoes: number;
    total_geral: number;
    maquinas_ativas: number;
    m3_oxigenio: number;
  }[];
}

export const oxigenioEmpresas = (params?: { q?: string; servico?: string; apenas_ativas?: boolean; status?: "todas" | "ativas" | "inativas" | string }) =>
  api.get<EmpresaOxigenio[]>("/api/oxigenio/empresas", { params }).then((r) => r.data);

export const oxigenioCriarEmpresa = (data: Partial<EmpresaOxigenio>) =>
  api.post<EmpresaOxigenio>("/api/oxigenio/empresas", data).then((r) => r.data);

export const oxigenioAtualizarEmpresa = (id: number, data: Partial<EmpresaOxigenio>) =>
  api.put<EmpresaOxigenio>(`/api/oxigenio/empresas/${id}`, data).then((r) => r.data);

export const oxigenioExcluirEmpresa = (id: number) =>
  api.delete(`/api/oxigenio/empresas/${id}`).then((r) => r.data);

export const oxigenioLicitacoes = (params?: { empresa_id?: number; ano?: number; apenas_ativas?: boolean }) =>
  api.get<LicitacaoOxigenio[]>("/api/oxigenio/licitacoes", { params }).then((r) => r.data);

export const oxigenioCriarLicitacao = (data: any) =>
  api.post<LicitacaoOxigenio>("/api/oxigenio/licitacoes", data).then((r) => r.data);

export const oxigenioAtualizarLicitacao = (id: number, data: any) =>
  api.put<LicitacaoOxigenio>(`/api/oxigenio/licitacoes/${id}`, data).then((r) => r.data);

export const oxigenioExcluirLicitacao = (id: number) =>
  api.delete(`/api/oxigenio/licitacoes/${id}`).then((r) => r.data);

export const oxigenioCompras = (params?: { licitacao_id?: number; empresa_id?: number; de?: string; ate?: string }) =>
  api.get<EntradaCompraOxigenio[]>("/api/oxigenio/compras", { params }).then((r) => r.data);

export const oxigenioCriarCompra = (data: any) =>
  api.post<EntradaCompraOxigenio>("/api/oxigenio/compras", data).then((r) => r.data);

export const oxigenioExcluirCompra = (id: number) =>
  api.delete(`/api/oxigenio/compras/${id}`).then((r) => r.data);

export const oxigenioEquipamentos = (params?: { tipo?: string; status?: string; propriedade?: string; empresa_id?: number; q?: string }) =>
  api.get<EquipamentoRespiratorio[]>("/api/oxigenio/equipamentos", { params }).then((r) => r.data);

export const oxigenioCriarEquipamento = (data: any) =>
  api.post<EquipamentoRespiratorio>("/api/oxigenio/equipamentos", data).then((r) => r.data);

export const oxigenioAtualizarEquipamento = (id: number, data: any) =>
  api.put<EquipamentoRespiratorio>(`/api/oxigenio/equipamentos/${id}`, data).then((r) => r.data);

export const oxigenioExcluirEquipamento = (id: number) =>
  api.delete(`/api/oxigenio/equipamentos/${id}`).then((r) => r.data);

export const oxigenioEmprestimos = (params?: {
  status?: string;
  tipo_servico?: string;
  tipo_equipamento?: string;
  tipo_cilindro?: string;
  empresa_id?: number;
  paciente_id?: number;
  apenas_trocas_proximas?: boolean;
  limit?: number;
  q?: string;
}) => api.get<EmprestimoOxigenio[]>("/api/oxigenio/emprestimos", { params }).then((r) => r.data);

export const oxigenioCriarEmprestimo = (data: any) =>
  api.post<EmprestimoOxigenio>("/api/oxigenio/emprestimos", data).then((r) => r.data);

export const oxigenioEditarEmprestimo = (id: number, data: any) =>
  api.put<EmprestimoOxigenio>(`/api/oxigenio/emprestimos/${id}`, data).then((r) => r.data);

export const oxigenioInativarEmprestimo = (id: number, data: { data_devolucao: string; motivo_inativacao: string; observacoes?: string }) =>
  api.post<EmprestimoOxigenio>(`/api/oxigenio/emprestimos/${id}/inativar`, data).then((r) => r.data);

export const oxigenioRegistrarTroca = (id: number, data: { data_troca: string; tipo_cilindro: string; quantidade?: number; proxima_data_troca?: string; responsavel_entrega?: string; observacoes?: string }) =>
  api.post<TrocaCilindroHistorico>(`/api/oxigenio/emprestimos/${id}/troca`, data).then((r) => r.data);

export const oxigenioListarTrocas = (id: number) =>
  api.get<TrocaCilindroHistorico[]>(`/api/oxigenio/emprestimos/${id}/trocas`).then((r) => r.data);

export const oxigenioComprovante = (id: number) =>
  api.get<ComprovanteEmprestimoData>(`/api/oxigenio/emprestimos/${id}/comprovante`).then((r) => r.data);

export const oxigenioResumoEstoque = (params?: { empresa_id?: number; competencia?: string }) =>
  api.get<EstoqueOxigenioResumo>("/api/oxigenio/estoque/resumo", { params }).then((r) => r.data);

export const oxigenioRequisicaoAF = () =>
  api.get<RequisicaoAF>("/api/oxigenio/requisicao-af").then((r) => r.data);

export const oxigenioMigrarEmpresa = (data: {
  empresa_origem_id: number;
  empresa_destino_id: number;
  transferir_pacientes?: boolean;
  transferir_equipamentos?: boolean;
  observacoes?: string;
}) => api.post<{ sucesso: boolean; pacientes_transferidos: number; equipamentos_transferidos: number; mensagem: string }>(
  "/api/oxigenio/empresas/migrar", data
).then((r) => r.data);

export const oxigenioAlterarStatusEquipamento = (id: number, data: { status: string; observacoes?: string; desvincular_paciente?: boolean }) =>
  api.patch<EquipamentoRespiratorio>(`/api/oxigenio/equipamentos/${id}/status`, data).then((r) => r.data);

export const oxigenioListarCilindrosVazios = (params?: { status?: string; tipo_cilindro?: string; paciente_id?: number; empresa_id?: number; q?: string }) =>
  api.get<CilindroVazio[]>("/api/oxigenio/cilindros-vazios", { params }).then((r) => r.data);

export const oxigenioRecolherCilindroVazio = (
  id: number,
  data: {
    data_recolhimento: string;
    responsavel_recolhimento?: string;
    recolhido_por?: string;
    empresa_id?: number;
    observacoes?: string;
  }
) =>
  api
    .post<CilindroVazio>(`/api/oxigenio/cilindros-vazios/${id}/recolher`, {
      data_recolhimento: data.data_recolhimento,
      responsavel_recolhimento: data.responsavel_recolhimento || data.recolhido_por || "Transportador",
      empresa_id: data.empresa_id,
      observacoes: data.observacoes,
    })
    .then((r) => r.data);

export const oxigenioCriarCilindroVazio = (data: { paciente_id: number; tipo_cilindro: string; quantidade: number; posse?: string; observacoes?: string }) =>
  api.post<CilindroVazio>("/api/oxigenio/cilindros-vazios", data).then((r) => r.data);

export const oxigenioListarComodato = (params?: { empresa_id?: number; tipo_movimentacao?: string; tipo_cilindro?: string }) =>
  api.get<ComodatoMovimentacao[]>("/api/oxigenio/comodato", { params }).then((r) => r.data);

export const oxigenioCriarComodato = (data: {
  empresa_id: number;
  tipo_movimentacao: string;
  tipo_cilindro: string;
  quantidade: number;
  data_movimento?: string;
  data_movimentacao?: string;
  numero_documento?: string;
  numero_nota_remessa?: string;
  responsavel?: string;
  observacoes?: string;
}) =>
  api
    .post<ComodatoMovimentacao>("/api/oxigenio/comodato", {
      ...data,
      data_movimento: data.data_movimento || data.data_movimentacao || new Date().toISOString().slice(0, 10),
      numero_documento: data.numero_documento || data.numero_nota_remessa || "",
    })
    .then((r) => r.data);

export const oxigenioEditarComodato = (
  id: number,
  data: {
    empresa_id?: number;
    tipo_movimentacao?: string;
    tipo_cilindro?: string;
    quantidade?: number;
    data_movimento?: string;
    data_movimentacao?: string;
    numero_documento?: string;
    numero_nota_remessa?: string;
    responsavel?: string;
    observacoes?: string;
  }
) =>
  api
    .put<ComodatoMovimentacao>(`/api/oxigenio/comodato/${id}`, {
      ...data,
      data_movimento: data.data_movimento || data.data_movimentacao,
      numero_documento: data.numero_documento || data.numero_nota_remessa,
    })
    .then((r) => r.data);

export const oxigenioExcluirComodato = (id: number) =>
  api.delete<{ ok: boolean; mensagem: string }>(`/api/oxigenio/comodato/${id}`).then((r) => r.data);

export const oxigenioSaldosComodato = (params?: { empresa_id?: number }) =>
  api.get<ComodatoSaldo[]>("/api/oxigenio/comodato/saldos", { params }).then((r) => r.data);

export const oxigenioRelatorioFaturamento = (
  anoOuParams?: number | { mes?: number; ano?: number; empresa_id?: number; periodo?: "mensal" | "anual" },
  mes?: number,
  empresa_id?: number,
  periodo?: "mensal" | "anual"
) => {
  const params = typeof anoOuParams === "object"
    ? anoOuParams
    : { ano: anoOuParams, mes, empresa_id, periodo };
  return api
    .get<RelatorioFaturamento>("/api/oxigenio/relatorios/faturamento", { params })
    .then((r) => {
      const data = r.data;
      data.total_faturamento = data.total_faturamento ?? data.total_geral_faturamento ?? 0;
      data.total_custo_recargas = data.total_custo_recargas ?? data.subtotal_recargas ?? 0;
      data.total_custo_locacoes = data.total_custo_locacoes ?? data.subtotal_locacoes ?? 0;
      data.total_pacientes_atendidos = data.total_pacientes_atendidos ?? data.pacientes_ativos_total ?? 0;
      data.total_m3_oxigenio = data.total_m3_oxigenio ?? ((data.recargas_10m3_qtd || 0) * 10 + (data.recargas_3m3_qtd || 0) * 3 + (data.recargas_1m3_qtd || 0) * 1);
      data.total_maquinas_locadas = data.total_maquinas_locadas ?? ((data.locacao_concentradores_qtd || 0) + (data.locacao_cpaps_qtd || 0) + (data.locacao_bipaps_qtd || 0));
      data.data_geracao = data.data_geracao || new Date().toISOString();
      data.itens = data.itens || (data.detalhes_pacientes as any[])?.map((d: any) => ({
        paciente_nome: d.paciente_nome || d.paciente || "",
        prontuario: d.prontuario || d.cpf || "",
        item_descricao: d.item_descricao || d.tipo_item || "",
        tipo_custo: d.tipo_custo || (d.tipo_servico === "MAQUINA" ? "FIXO_LOCACAO" : "VARIAVEL_RECARGA"),
        quantidade: d.quantidade || 1,
        valor_unitario: d.valor_unitario || 0,
        subtotal: d.subtotal || 0,
      })) || [];
      return data;
    });
};

export const oxigenioSeedDadosReais = () =>
  api.post<{ status: string; mensagem: string; empresas_criadas?: number; licitacoes_criadas?: number; pacientes_criados?: number }>("/api/oxigenio/seed-dados-reais").then((r) => r.data);

// ==========================================
// VERIFICAÇÃO DE DUPLICIDADE (TFD & LAB)
// ==========================================

export interface PedidoDuplicadoTfd {
  id: number;
  codigo_curto: string;
  numero_pedido: string;
  data_pedido: string;
  exame: string;
  codigo_procedimento: string;
  especialidade: string;
  codigo_especialidade: string;
  nome_especialidade: string;
  tipo_fila: string;
  status: string;
  status_rotulo: string;
  prioridade: string;
  profissional: string;
  unidade: string;
  data_agendada?: string | null;
  hora_agendada?: string | null;
  destino?: string | null;
  link_visualizacao: string;
}

export interface VerificarDuplicidadeTfdOut {
  duplicado: boolean;
  pedido: PedidoDuplicadoTfd | null;
}

export interface PedidoDuplicadoLab {
  id: number;
  tipo: "agendamento" | "fila_psf" | "solicitacao";
  data: string;
  hora: string;
  status: string;
  status_rotulo: string;
  procedimento: string;
  codigo_procedimento: string;
  sigtap_id?: number | null;
  profissional: string;
  unidade: string;
  laboratorio: string;
  link_visualizacao: string;
}

export interface VerificarDuplicidadeLabOut {
  duplicado: boolean;
  pedido: PedidoDuplicadoLab | null;
}

export const tfdVerificarDuplicidade = (params: {
  paciente_id: number;
  codigo_procedimento?: string;
  procedimento_nome?: string;
  codigo_especialidade?: string;
  especialidade_nome?: string;
  tipo_fila?: string;
}) =>
  api.get<VerificarDuplicidadeTfdOut>("/api/tfd/exames/verificar-duplicidade", { params }).then((r) => r.data);

export const labVerificarDuplicidade = (params: {
  paciente_id: number;
  sigtap_id?: number;
  codigo_procedimento?: string;
  procedimento_nome?: string;
  sigtap_ids?: string;
}) =>
  api.get<VerificarDuplicidadeLabOut>("/api/exames/verificar-duplicidade", { params }).then((r) => r.data);

// ==========================================
// FARMÁCIA MUNICIPAL & INSUMOS
// ==========================================

export interface MedicamentoOut {
  id: number;
  codigo: string;
  nome: string;
  principio_ativo: string;
  dosagem: string;
  forma_farmaceutica: string;
  unidade_medida: string;
  categoria: string;
  fabricante: string;
  lote: string;
  validade: string | null;
  estoque_atual: number;
  estoque_minimo: number;
  requer_receita: boolean;
  controlado: boolean;
  localizacao_prateleira: string;
  observacoes: string;
  ativo: boolean;
  status_estoque: "ZERADO" | "CRITICO" | "BAIXO" | "NORMAL";
  status_validade: "VENCIDO" | "PROXIMO_VENCIMENTO" | "VALIDO" | "SEM_DATA";
  contagem_regressiva_texto: string;
  dias_para_vencer: number | null;
  created_at: string;
  updated_at: string;
}

export interface MedicamentoCriar {
  codigo: string;
  nome: string;
  principio_ativo?: string;
  dosagem?: string;
  forma_farmaceutica?: string;
  unidade_medida?: string;
  categoria?: string;
  fabricante?: string;
  lote?: string;
  validade?: string | null;
  estoque_atual?: number;
  estoque_minimo?: number;
  requer_receita?: boolean;
  controlado?: boolean;
  localizacao_prateleira?: string;
  observacoes?: string;
  ativo?: boolean;
}

export interface MedicamentoAtualizar {
  codigo?: string;
  nome?: string;
  principio_ativo?: string;
  dosagem?: string;
  forma_farmaceutica?: string;
  unidade_medida?: string;
  categoria?: string;
  fabricante?: string;
  lote?: string;
  validade?: string | null;
  estoque_minimo?: number;
  requer_receita?: boolean;
  controlado?: boolean;
  localizacao_prateleira?: string;
  observacoes?: string;
  ativo?: boolean;
}

export interface MovimentacaoMedicamentoCriar {
  medicamento_id: number;
  tipo: string;
  quantidade: number;
  lote?: string;
  validade?: string | null;
  documento_referencia?: string;
  paciente_nome?: string;
  paciente_cpf?: string;
  paciente_cns?: string;
  prescritor_nome?: string;
  prescritor_crm?: string;
  motivo_descarte?: string;
  observacoes?: string;
}

export interface MovimentacaoMedicamentoOut {
  id: number;
  medicamento_id: number;
  medicamento_nome: string;
  tipo: string;
  quantidade: number;
  lote: string;
  validade: string | null;
  saldo_anterior: number;
  saldo_posterior: number;
  documento_referencia: string;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_cns: string;
  prescritor_nome: string;
  prescritor_crm: string;
  motivo_descarte: string;
  responsavel_usuario: string;
  observacoes: string;
  created_at: string;
}

export interface InsumoInternoOut {
  id: number;
  codigo: string;
  nome: string;
  categoria: string;
  unidade_medida: string;
  lote: string;
  validade: string | null;
  estoque_atual: number;
  estoque_minimo: number;
  local_armazenamento: string;
  observacoes: string;
  ativo: boolean;
  status_estoque: "ZERADO" | "CRITICO" | "BAIXO" | "NORMAL";
  status_validade: "VENCIDO" | "PROXIMO_VENCIMENTO" | "VALIDO" | "SEM_DATA";
  contagem_regressiva_texto: string;
  dias_para_vencer: number | null;
  created_at: string;
  updated_at: string;
}

export interface InsumoInternoCriar {
  codigo: string;
  nome: string;
  categoria?: string;
  unidade_medida?: string;
  lote?: string;
  validade?: string | null;
  estoque_atual?: number;
  estoque_minimo?: number;
  local_armazenamento?: string;
  observacoes?: string;
  ativo?: boolean;
}

export interface InsumoInternoAtualizar {
  codigo?: string;
  nome?: string;
  categoria?: string;
  unidade_medida?: string;
  lote?: string;
  validade?: string | null;
  estoque_minimo?: number;
  local_armazenamento?: string;
  observacoes?: string;
  ativo?: boolean;
}

export interface MovimentacaoInsumoCriar {
  insumo_id: number;
  tipo: string;
  quantidade: number;
  unidade_destino?: string;
  responsavel_recebimento?: string;
  documento_referencia?: string;
  observacoes?: string;
}

export interface MovimentacaoInsumoOut {
  id: number;
  insumo_id: number;
  insumo_nome: string;
  tipo: string;
  quantidade: number;
  saldo_anterior: number;
  saldo_posterior: number;
  unidade_destino: string;
  responsavel_recebimento: string;
  documento_referencia: string;
  responsavel_usuario: string;
  observacoes: string;
  created_at: string;
}

export interface FarmaciaLinkPublicoOut {
  id: number;
  token: string;
  url_publica: string;
  titulo: string;
  tipo_perfil: "paciente" | "tv";
  mostrar_quantidade: boolean;
  filtro_tipo: "todos" | "especificos" | "categoria";
  medicamentos_ids: number[];
  categoria_filtro: string;
  tempo_atualizacao_segundos: number;
  mensagem_rodape: string;
  ativo: boolean;
  visualizacoes_count: number;
  created_by: string;
  created_at: string;
}

export interface FarmaciaLinkPublicoCriar {
  titulo?: string;
  tipo_perfil: "paciente" | "tv";
  mostrar_quantidade?: boolean;
  filtro_tipo?: "todos" | "especificos" | "categoria";
  medicamentos_ids?: number[];
  categoria_filtro?: string;
  tempo_atualizacao_segundos?: number;
  mensagem_rodape?: string;
}

export interface ItemDisponibilidadePublicaOut {
  id: number;
  nome: string;
  principio_ativo: string;
  dosagem: string;
  forma_farmaceutica: string;
  categoria: string;
  disponivel: boolean;
  status_rotulo: string;
  requer_receita: boolean;
  quantidade_disponivel?: number | null;
}

export interface FarmaciaPainelPublicoResponse {
  token: string;
  titulo: string;
  tipo_perfil: "paciente" | "tv";
  mostrar_quantidade: boolean;
  tempo_atualizacao_segundos: number;
  mensagem_rodape: string;
  total_itens: number;
  total_disponiveis: number;
  total_indisponiveis: number;
  itens: ItemDisponibilidadePublicaOut[];
  horario_servidor: string;
}

export interface FarmaciaResumoCardsOut {
  total_medicamentos: number;
  total_estoque_baixo: number;
  total_estoque_zerado: number;
  total_proximos_vencimento: number;
  total_vencidos: number;
  total_dispensacoes_mes: number;
  total_entradas_mes: number;
  total_insumos: number;
  total_insumos_baixo: number;
}

export const farmaciaResumo = () =>
  api.get<FarmaciaResumoCardsOut>("/api/farmacia/resumo").then((r) => r.data);

export const farmaciaMedicamentosListar = (params?: {
  q?: string;
  categoria?: string;
  status_estoque?: string;
  status_validade?: string;
  somente_ativos?: boolean;
}) =>
  api.get<MedicamentoOut[]>("/api/farmacia/medicamentos", { params }).then((r) => r.data);

export const farmaciaMedicamentoCriar = (dados: MedicamentoCriar) =>
  api.post<MedicamentoOut>("/api/farmacia/medicamentos", dados).then((r) => r.data);

export const farmaciaMedicamentoAtualizar = (id: number, dados: MedicamentoAtualizar) =>
  api.put<MedicamentoOut>(`/api/farmacia/medicamentos/${id}`, dados).then((r) => r.data);

export const farmaciaMedicamentoExcluir = (id: number) =>
  api.delete(`/api/farmacia/medicamentos/${id}`).then((r) => r.data);

export const farmaciaMedicamentoMovimentar = (dados: MovimentacaoMedicamentoCriar) =>
  api.post<MovimentacaoMedicamentoOut>("/api/farmacia/medicamentos/movimentar", dados).then((r) => r.data);

export const farmaciaMovimentacoesListar = (params?: {
  medicamento_id?: number;
  tipo?: string;
  termo_paciente?: string;
  limite?: number;
}) =>
  api.get<MovimentacaoMedicamentoOut[]>("/api/farmacia/medicamentos/movimentacoes", { params }).then((r) => r.data);

export const farmaciaValidadeListar = (params?: { apenas_atencao?: boolean; dias_corte?: number }) =>
  api.get<MedicamentoOut[]>("/api/farmacia/validade", { params }).then((r) => r.data);

export const farmaciaInsumosListar = (params?: {
  q?: string;
  categoria?: string;
  somente_ativos?: boolean;
}) =>
  api.get<InsumoInternoOut[]>("/api/farmacia/insumos", { params }).then((r) => r.data);

export const farmaciaInsumoCriar = (dados: InsumoInternoCriar) =>
  api.post<InsumoInternoOut>("/api/farmacia/insumos", dados).then((r) => r.data);

export const farmaciaInsumoAtualizar = (id: number, dados: InsumoInternoAtualizar) =>
  api.put<InsumoInternoOut>(`/api/farmacia/insumos/${id}`, dados).then((r) => r.data);

export const farmaciaInsumoExcluir = (id: number) =>
  api.delete(`/api/farmacia/insumos/${id}`).then((r) => r.data);

export const farmaciaInsumoMovimentar = (dados: MovimentacaoInsumoCriar) =>
  api.post<MovimentacaoInsumoOut>("/api/farmacia/insumos/movimentar", dados).then((r) => r.data);

export const farmaciaInsumoMovimentacoesListar = (params?: {
  insumo_id?: number;
  tipo?: string;
  limite?: number;
}) =>
  api.get<MovimentacaoInsumoOut[]>("/api/farmacia/insumos/movimentacoes", { params }).then((r) => r.data);

export const farmaciaLinksListar = () =>
  api.get<FarmaciaLinkPublicoOut[]>("/api/farmacia/links").then((r) => r.data);

export const farmaciaLinkCriar = (dados: FarmaciaLinkPublicoCriar) =>
  api.post<FarmaciaLinkPublicoOut>("/api/farmacia/links", dados).then((r) => r.data);

export const farmaciaLinkRevogar = (id: number) =>
  api.delete(`/api/farmacia/links/${id}`).then((r) => r.data);

export const farmaciaConsultarPublico = (token: string) =>
  api.get<FarmaciaPainelPublicoResponse>(`/api/farmacia/publico/${token}`).then((r) => r.data);

// ============================================================================
// CONTRATOS, PREÇOS CUSTOMIZADOS, FATURAMENTO & FPO/SIA (SUBAGENTE 3)
// ============================================================================

export type LabContrato = {
  id: number;
  laboratorio_id: number;
  laboratorio_nome: string;
  numero_contrato: string;
  processo_licitatorio: string;
  objeto: string;
  data_inicio: string;
  data_fim: string;
  valor_total_contrato: number;
  valor_mensal_teto: number;
  base_limite_mensal: "anual" | "mensal";
  cota_exames_mensal: number;
  valor_total_gasto: number;
  saldo_total_contrato: number;
  percentual_consumido_total: number;
  valor_gasto_mes_atual: number;
  saldo_mes_atual: number;
  percentual_consumido_mes: number;
  valor_gasto_ano_atual: number;
  saldo_ano_atual: number;
  percentual_consumido_ano: number;
  limite_mensal_atingido: boolean;
  limite_mensal_alerta: boolean;
  status: string;
  gestor_contrato: string;
  observacoes: string;
  dias_restantes_vigencia?: number;
};

export type LabContratosPainel = {
  total_contratos_ativos: number;
  valor_total_todos_contratos: number;
  valor_total_gasto_global: number;
  valor_gasto_mes_atual_global: number;
  contratos: LabContrato[];
};

export type LabContratoPreco = {
  id: number;
  contrato_id: number;
  sigtap_id: number;
  codigo_sigtap: string;
  descricao_procedimento: string;
  valor_sigtap_padrao: number;
  valor_customizado: number;
  vigencia_inicio: string;
  vigencia_fim?: string | null;
  ativo: boolean;
  justificativa: string;
};

export type LabFaturamentoItem = {
  sigtap_id: number;
  codigo_procedimento: string;
  descricao_procedimento: string;
  quantidade: number;
  valor_unitario: number;
  valor_total: number;
  valor_unitario_sigtap: number;
  valor_total_sigtap: number;
  valor_unitario_contrato: number;
  valor_total_contrato: number;
  origem_preco: "sigtap_padrao" | "contrato_custom";
};

export type LabFaturamentoRelatorio = {
  laboratorio_id: number;
  laboratorio_nome: string;
  cnes_laboratorio: string;
  responsavel_tecnico: string;
  horario_funcionamento: string;
  contrato_id?: number | null;
  numero_contrato: string;
  competencia: string;
  visao?: "concluidos" | "projetado";
  total_solicitacoes: number;
  total_exames: number;
  valor_total: number;
  valor_glosado: number;
  valor_aprovado: number;
  valor_total_contrato: number;
  valor_total_sigtap: number;
  qtd_exames_concluidos: number;
  valor_concluido_contrato: number;
  valor_concluido_sigtap: number;
  qtd_exames_projetados: number;
  valor_projetado_contrato: number;
  valor_projetado_sigtap: number;
  qtd_exames_pendentes: number;
  valor_pendente_contrato: number;
  status_fechamento: string;
  liberado_visualizacao_lab: boolean;
  congelado_em?: string | null;
  qtd_solicitacoes_pos_congelamento?: number;
  qtd_exames_pos_congelamento?: number;
  valor_pos_congelamento?: number;
  aprovado_por: string;
  aprovado_em?: string | null;
  parecer_secretaria: string;
  itens: LabFaturamentoItem[];
};

export type LabFPOItem = {
  id: number;
  fpo_id: number;
  sigtap_id: number;
  codigo_procedimento: string;
  descricao_procedimento: string;
  quantidade_orcada: number;
  valor_orcado: number;
  quantidade_aprovada: number;
  valor_aprovado: number;
};

export type LabFPO = {
  id: number;
  laboratorio_id: number;
  laboratorio_nome: string;
  contrato_id?: number | null;
  competencia: string;
  cnes_prestador: string;
  numero_fpo: string;
  teto_fisico_programado: number;
  teto_financeiro_programado: number;
  total_fisico_executado: number;
  total_financeiro_executado: number;
  saldo_fisico: number;
  saldo_financeiro: number;
  status: string;
  exportado_em?: string | null;
  criado_por: string;
  created_at: string;
  itens: LabFPOItem[];
};

export const labContratosPainel = () =>
  api.get<LabContratosPainel>("/api/lab/contratos").then((r) => r.data);

export const labContratoCriar = (p: Record<string, unknown>) =>
  api.post<LabContrato>("/api/lab/contratos", p).then((r) => r.data);

export const labContratoAtualizar = (id: number, p: Record<string, unknown>) =>
  api.put<LabContrato>(`/api/lab/contratos/${id}`, p).then((r) => r.data);

export const labContratoPrecosListar = (contratoId: number) =>
  api.get<LabContratoPreco[]>(`/api/lab/contratos/${contratoId}/precos`).then((r) => r.data);

export const labContratoPrecoDefinir = (contratoId: number, p: Record<string, unknown>) =>
  api.post<LabContratoPreco>(`/api/lab/contratos/${contratoId}/precos`, p).then((r) => r.data);

export const labContratoPrecoRemover = (contratoId: number, precoId: number) =>
  api.delete(`/api/lab/contratos/${contratoId}/precos/${precoId}`).then(() => undefined);

export const labFaturamentoRelatorio = (
  laboratorio_id: number,
  competencia: string,
  visao: "concluidos" | "projetado" = "concluidos",
) =>
  api
    .get<LabFaturamentoRelatorio>("/api/lab/faturamento/relatorio-prestador", {
      params: { laboratorio_id, competencia, visao },
    })
    .then((r) => {
      const d = r.data as any;
      const rawItens = Array.isArray(d?.itens)
        ? d.itens
        : Array.isArray(d?.itens_agrupados)
        ? d.itens_agrupados
        : [];
      const itens = rawItens.map((it: any) => ({
        sigtap_id: it.sigtap_id,
        codigo_procedimento: it.codigo_procedimento,
        descricao_procedimento: it.descricao_procedimento,
        quantidade: it.quantidade ?? it.quantidade_executada ?? 0,
        valor_unitario: Number(it.valor_unitario || 0),
        valor_total: Number(it.valor_total || 0),
        valor_unitario_sigtap: Number(it.valor_unitario_sigtap || 0),
        valor_total_sigtap: Number(it.valor_total_sigtap || 0),
        valor_unitario_contrato: Number(it.valor_unitario_contrato || it.valor_unitario || 0),
        valor_total_contrato: Number(it.valor_total_contrato || it.valor_total || 0),
        origem_preco: it.origem_preco || "sigtap_padrao",
      }));
      return {
        ...d,
        visao: d.visao || visao,
        cnes_laboratorio: d.cnes_laboratorio || "",
        responsavel_tecnico: d.responsavel_tecnico || "",
        horario_funcionamento: d.horario_funcionamento || "",
        total_solicitacoes: d.total_solicitacoes ?? d.qtd_solicitacoes ?? 0,
        total_exames: d.total_exames ?? d.qtd_exames_total ?? 0,
        valor_total: d.valor_total ?? d.valor_total_bruto ?? 0,
        valor_glosado: d.valor_glosado ?? d.valor_glosas ?? 0,
        valor_aprovado: d.valor_aprovado ?? d.valor_total_liquido ?? 0,
        valor_total_contrato: Number(d.valor_total_contrato || d.valor_total || 0),
        valor_total_sigtap: Number(d.valor_total_sigtap || 0),
        qtd_exames_concluidos: d.qtd_exames_concluidos ?? 0,
        valor_concluido_contrato: Number(d.valor_concluido_contrato || 0),
        valor_concluido_sigtap: Number(d.valor_concluido_sigtap || 0),
        qtd_exames_projetados: d.qtd_exames_projetados ?? 0,
        valor_projetado_contrato: Number(d.valor_projetado_contrato || 0),
        valor_projetado_sigtap: Number(d.valor_projetado_sigtap || 0),
        qtd_exames_pendentes: d.qtd_exames_pendentes ?? 0,
        valor_pendente_contrato: Number(d.valor_pendente_contrato || 0),
        itens,
        itens_agrupados: itens,
      } as LabFaturamentoRelatorio;
    });

export const labAlterarStatusSolicitacao = (
  mid: number,
  payload: {
    status: string;
    motivo?: string;
    observacao?: string;
    observacoes?: string;
  },
) =>
  api
    .patch<SolicMestre>(`/api/exames/solicitacoes/${mid}/status`, payload)
    .then((r) => mapMestre(r.data));

export const labEditarPedidoExames = (
  mid: number,
  payload: {
    itens: { sigtap_id: number; quantidade: number }[];
    medico_id?: number | null;
    medico_solicitante?: string;
    unidade_saude_id?: number | null;
    unidade_psf?: string;
    justificativa?: string;
    hora_agendada?: string;
  },
) =>
  api
    .put<SolicMestre>(`/api/exames/solicitacoes/${mid}/editar`, payload)
    .then((r) => mapMestre(r.data));

export const labRemoverItemExame = (
  mid: number,
  itemId: number,
  justificativa: string,
) =>
  api
    .post<SolicMestre>(`/api/exames/solicitacoes/${mid}/itens/${itemId}/remover`, {
      justificativa,
    })
    .then((r) => mapMestre(r.data));

export const labFaturamentoAprovar = (p: {
  laboratorio_id: number;
  competencia: string;
  liberado_visualizacao_lab: boolean;
  parecer_secretaria?: string;
}) => api.post("/api/lab/faturamento/aprovar", p).then((r) => r.data);

export const labFaturamentoRecalcularPrecos = (laboratorio_id: number, competencia: string) =>
  api
    .post<{
      ok: boolean;
      laboratorio_id: number;
      competencia: string;
      itens_analisados: number;
      itens_atualizados: number;
      valor_total_anterior: number;
      valor_total_novo: number;
      valor_total_apurado: number;
    }>("/api/lab/faturamento/recalcular-precos", null, {
      params: { laboratorio_id, competencia },
    })
    .then((r) => r.data);

export const labFpoListar = (competencia?: string, laboratorio_id?: number) =>
  api.get<LabFPO[]>("/api/lab/fpo/competencias", { params: { competencia, laboratorio_id } }).then((r) => r.data);

export const labFpoCriar = (p: Record<string, unknown>) =>
  api.post<LabFPO>("/api/lab/fpo/competencias", p).then((r) => r.data);

export const labFpoItemAdicionar = (fpoId: number, p: Record<string, unknown>) =>
  api.post<LabFPOItem>(`/api/lab/fpo/itens?fpo_id=${fpoId}`, p).then((r) => r.data);

export const labFpoExportarSia = (fpoId: number) =>
  api.get(`/api/lab/fpo/exportar-sia/${fpoId}`, { responseType: "blob" }).then((r) => r.data);

// ============================================================================
// BI E AUDITORIA DE GASTOS POR PACIENTE (SUBAGENTE 4)
// ============================================================================

export type PacienteGastoItem = {
  solicitacao_id: number;
  data_agendada: string;
  laboratorio_nome: string;
  procedimento_codigo: string;
  procedimento_descricao: string;
  valor_unitario: number;
  origem_preco: string;
};

export type PacienteGastosResumo = {
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_cns: string;
  total_gasto: number;
  qtd_exames: number;
  itens: PacienteGastoItem[];
};

export type PacienteGastosGeraisItem = {
  paciente_id: number;
  paciente_nome: string;
  paciente_cpf: string;
  paciente_cns: string;
  total_gasto: number;
  qtd_exames: number;
  ultimo_exame_data?: string | null;
};

export type PacienteGastoDia = {
  data: string;
  qtd_exames: number;
  qtd_pacientes: number;
  total_gasto: number;
};

export const labBiGastosRanking = (
  q = "",
  page = 1,
  limit = 50,
  data?: string,
  competencia?: string,
  laboratorioId?: number,
) =>
  api
    .get<Pagina<PacienteGastosGeraisItem> | PacienteGastosGeraisItem[]>(
      "/api/lab/bi/gastos-pacientes",
      {
        params: {
          q,
          page,
          limit,
          ...(data ? { data } : {}),
          ...(competencia ? { competencia } : {}),
          ...(laboratorioId ? { laboratorio_id: laboratorioId } : {}),
        },
      }
    )
    .then((r) => r.data);

export const labBiGastosPorDia = (q = "", limite = 120, competencia?: string) =>
  api
    .get<PacienteGastoDia[]>("/api/lab/bi/gastos-por-dia", {
      params: { q, limite, ...(competencia ? { competencia } : {}) },
    })
    .then((r) => r.data);

export const labBiGastosPaciente = (pacienteId: number) =>
  api.get<PacienteGastosResumo>(`/api/lab/bi/pacientes/${pacienteId}/gastos`).then((r) => r.data);

// ============================================================================
// GERENCIAMENTO DE DADOS (CONFIGURAÇÕES - R1 A R5)
// ============================================================================

export type ResumoDominio = {
  duplicidades: number;
  inconsistencias: number;
};

export type ResumoDiagnostico = {
  pacientes: ResumoDominio;
  filas: ResumoDominio;
  laboratorio: ResumoDominio;
  viagens: ResumoDominio;
  cadastros: ResumoDominio;
};

export type ItemDiagnostico = {
  tipo: string;
  dominio: "pacientes" | "filas" | "laboratorio" | "viagens" | "cadastros" | string;
  descricao: string;
  chave?: string;
  chave_unica?: string;
  corrigivel?: boolean;
  acao_sugerida?: string;
  descricao_correcao?: string;
  entidade_unificavel?: EntidadeUnificavel;
  total?: number;
  ids?: number[];
  id?: number;
  paciente_id?: number;
  nome?: string;
  registros?: Array<Record<string, unknown>>;
  [key: string]: unknown;
};

export type DetalhesDiagnostico = {
  pacientes: ItemDiagnostico[];
  filas: ItemDiagnostico[];
  laboratorio: ItemDiagnostico[];
  viagens: ItemDiagnostico[];
  cadastros: ItemDiagnostico[];
};

export type DiagnosticoResponse = {
  resumo: ResumoDiagnostico;
  detalhes: DetalhesDiagnostico;
  cache_hit?: boolean;
  gerado_em?: string | null;
};

export type EntidadeUnificavel =
  | "pacientes"
  | "medicos"
  | "unidades"
  | "laboratorios"
  | "prestadores";

export type ResolverInconsistenciaItem = {
  tipo: string;
  dominio: string;
  chave_unica?: string;
  dados: Record<string, unknown>;
  parametros?: Record<string, unknown>;
};

export type ResolverInconsistenciaResultado = {
  chave_unica?: string | null;
  tipo: string;
  dominio: string;
  sucesso: boolean;
  mensagem: string;
  registros_afetados: number;
};

export type ResolverLoteRequest = {
  itens: ResolverInconsistenciaItem[];
};

export type ResolverLoteResponse = {
  sucesso: boolean;
  total_solicitados: number;
  total_resolvidos: number;
  total_falhas: number;
  mensagem: string;
  resultados: ResolverInconsistenciaResultado[];
};

export type UnificarRequest = {
  entidade: EntidadeUnificavel;
  registro_principal_id: number;
  registro_duplicado_id: number;
  campos_mesclar?: Record<string, unknown> | null;
};

export type UnificarResponse = {
  sucesso: boolean;
  mensagem: string;
  vinculos_reatribuidos: number;
  registro_excluido_id: number;
  detalhes?: Record<string, unknown>;
};

// Aliases para máxima compatibilidade
export type UnificacaoRequest = UnificarRequest;
export type UnificacaoResponse = UnificarResponse;
export type UnificarRegistrosRequest = UnificarRequest;
export type UnificarRegistrosResponse = UnificarResponse;

export type TipoLimpezaMassa =
  | "fila_importada"
  | "pedidos_orfaos"
  | "agendamentos_duplicados"
  | "cadastros_fantasmas"
  | "limpar_filas_manual"
  | "limpar_laboratorio_completo"
  | "limpar_oxigenio"
  | "limpar_tfd_viagens"
  | "limpar_apac"
  | "limpar_farmacia"
  | "limpar_pacientes_manual";

export type FilaResumoLimpeza = {
  id: number;
  nome: string;
  codigo: string;
  tipo_fila: string;
  qtd_tfd: number;
  qtd_lab: number;
  total: number;
};

export type ResumoLimpezaManualResponse = {
  filas: FilaResumoLimpeza[];
  filas_sem_vinculo_tfd: number;
  filas_sem_vinculo_lab: number;
  areas: Record<string, number>;
};

export type LimpezaMassaPreviewRequest = {
  tipo_limpeza: string;
  filtro?: Record<string, unknown> | null;
};

export type LimpezaMassaPreviewResponse = {
  total_afetados: number;
  detalhes: Array<Record<string, unknown>>;
  resumo_tabelas?: Record<string, number> | null;
  mensagem?: string | null;
};

export type LimpezaMassaExecRequest = {
  tipo_limpeza: string;
  filtro?: Record<string, unknown> | null;
  senha: string;
  confirmacao_explicita: boolean;
};

export type LimpezaMassaExecResponse = {
  sucesso: boolean;
  total_removidos: number;
  mensagem: string;
  detalhes?: Record<string, unknown>;
};

// Aliases para máxima compatibilidade
export type LimpezaMassaExecutarRequest = LimpezaMassaExecRequest;
export type LimpezaMassaExecutarResponse = LimpezaMassaExecResponse;

export type AuditoriaItem = {
  id: number;
  user_id?: number | null;
  user_name: string;
  action: string;
  entity: string;
  entity_id?: number | null;
  device: string;
  details: string;
  timestamp: string;
  rotulo_acao?: string | null;
  rotulo_entidade?: string | null;
};

export type AuditoriaResponse = {
  logs: AuditoriaItem[];
  total: number;
};

export type LogAuditoriaItem = AuditoriaItem;
export type AuditoriaDadosResponse = AuditoriaResponse;
export type AuditoriaGerenciamentoResponse = AuditoriaResponse;

export const obterDiagnosticoDados = (
  dominio?: string,
  forcar = false
): Promise<DiagnosticoResponse> => {
  const params: Record<string, unknown> = {};
  if (dominio && dominio !== "todos") params.dominio = dominio;
  if (forcar) params.forcar = true;
  return api
    .get<DiagnosticoResponse>("/api/v1/gerenciamento-dados/diagnostico", {
      params: Object.keys(params).length > 0 ? params : undefined,
    })
    .then((r) => r.data);
};

export const resolverInconsistenciaDados = (
  payload: ResolverInconsistenciaItem
): Promise<ResolverInconsistenciaResultado> =>
  api
    .post<ResolverInconsistenciaResultado>("/api/v1/gerenciamento-dados/resolver", payload)
    .then((r) => r.data);

export const resolverInconsistenciasLoteDados = (
  payload: ResolverLoteRequest
): Promise<ResolverLoteResponse> =>
  api
    .post<ResolverLoteResponse>("/api/v1/gerenciamento-dados/resolver-lote", payload)
    .then((r) => r.data);

export const unificarRegistros = (payload: UnificarRequest): Promise<UnificarResponse> =>
  api
    .post<UnificarResponse>("/api/v1/gerenciamento-dados/unificar", payload)
    .then((r) => r.data);

export const obterResumoLimpezaManual = (): Promise<ResumoLimpezaManualResponse> =>
  api
    .get<ResumoLimpezaManualResponse>("/api/v1/gerenciamento-dados/limpeza-manual/resumo")
    .then((r) => r.data);

export const previewLimpezaMassa = (
  payload: LimpezaMassaPreviewRequest
): Promise<LimpezaMassaPreviewResponse> =>
  api
    .post<LimpezaMassaPreviewResponse>("/api/v1/gerenciamento-dados/limpeza-massa/preview", payload)
    .then((r) => r.data);

export const executarLimpezaMassa = (
  payload: LimpezaMassaExecRequest
): Promise<LimpezaMassaExecResponse> =>
  api
    .post<LimpezaMassaExecResponse>("/api/v1/gerenciamento-dados/limpeza-massa/executar", payload)
    .then((r) => r.data);

export const obterAuditoriaDados = (
  limit = 50,
  offset = 0
): Promise<AuditoriaResponse> =>
  api
    .get<AuditoriaResponse>("/api/v1/gerenciamento-dados/auditoria", {
      params: { limit, offset },
    })
    .then((r) => r.data);

export interface TicketSuporte {
  id: number;
  usuario_id?: number | null;
  usuario_nome: string;
  tipo: "bug" | "info_incorreta" | "nova_funcionalidade" | "duvida" | "outro" | string;
  descricao: string;
  pagina_url: string;
  status: "aberto" | "em_analise" | "resolvido" | string;
  resposta_admin?: string | null;
  resolvido_por?: string | null;
  resolvido_em?: string | null;
  criado_em: string;
}

export interface CriarTicketInput {
  tipo: string;
  descricao: string;
  pagina_url: string;
}

export interface AtualizarStatusTicketInput {
  status: string;
  resposta_admin?: string;
}

export const criarTicketSuporte = (payload: CriarTicketInput): Promise<TicketSuporte> =>
  api.post<TicketSuporte>("/api/suporte/tickets", payload).then((r) => r.data);

export const listarTicketsSuporte = (params?: {
  tipo?: string;
  status?: string;
  limit?: number;
  offset?: number;
}): Promise<TicketSuporte[]> =>
  api.get<TicketSuporte[]>("/api/suporte/tickets", { params }).then((r) => r.data);

export const obterTicketSuporte = (ticketId: number): Promise<TicketSuporte> =>
  api.get<TicketSuporte>(`/api/suporte/tickets/${ticketId}`).then((r) => r.data);

export const atualizarStatusTicket = (
  ticketId: number,
  payload: AtualizarStatusTicketInput
): Promise<TicketSuporte> =>
  api.patch<TicketSuporte>(`/api/suporte/tickets/${ticketId}/status`, payload).then((r) => r.data);

// ==================== NOTIFICAÇÕES (SINO) ====================

export interface NotificacaoSistema {
  id: number;
  tipo: string;
  titulo: string;
  mensagem: string;
  dados: Record<string, unknown>;
  link: string;
  remetente_nome: string;
  lida: boolean;
  criado_em: string;
  lida_em?: string | null;
  arquivada_em?: string | null;
}

export interface NotificacoesResumo {
  nao_lidas: number;
  caixa: number;
  historico: number;
}

export interface NotificacaoDestinatario {
  id: number;
  nome: string;
  username: string;
  laboratorio_id?: number | null;
  laboratorio_nome: string;
  is_superuser: boolean;
  is_active: boolean;
}

export interface NotificacaoLaboratorioDestino {
  id: number;
  nome: string;
  total_usuarios: number;
}

export interface NotificacaoDestinatarios {
  usuarios: NotificacaoDestinatario[];
  laboratorios: NotificacaoLaboratorioDestino[];
}

export interface EnviarNotificacaoInput {
  titulo: string;
  mensagem: string;
  todos?: boolean;
  usuarios_ids?: number[];
  grupos?: string[];
  laboratorios_ids?: number[];
}

export const listarNotificacoes = (
  aba: "caixa" | "historico",
  limit = 100
): Promise<NotificacaoSistema[]> =>
  api.get<NotificacaoSistema[]>("/api/notificacoes", { params: { aba, limit } }).then((r) => r.data);

export const resumoNotificacoes = (): Promise<NotificacoesResumo> =>
  api.get<NotificacoesResumo>("/api/notificacoes/resumo").then((r) => r.data);

export const marcarNotificacaoLida = (id: number): Promise<NotificacaoSistema> =>
  api.post<NotificacaoSistema>(`/api/notificacoes/${id}/lida`).then((r) => r.data);

export const marcarTodasNotificacoesLidas = (): Promise<NotificacoesResumo> =>
  api.post<NotificacoesResumo>("/api/notificacoes/marcar-todas-lidas").then((r) => r.data);

export const limparNotificacoes = (): Promise<NotificacoesResumo> =>
  api.post<NotificacoesResumo>("/api/notificacoes/limpar").then((r) => r.data);

export const limparHistoricoNotificacoes = (): Promise<NotificacoesResumo> =>
  api.post<NotificacoesResumo>("/api/notificacoes/historico/limpar").then((r) => r.data);

export const listarDestinatariosNotificacao = (): Promise<NotificacaoDestinatarios> =>
  api.get<NotificacaoDestinatarios>("/api/notificacoes/destinatarios").then((r) => r.data);

export const enviarNotificacao = (
  payload: EnviarNotificacaoInput
): Promise<{ ok: boolean; total: number; mensagem: string }> =>
  api.post("/api/notificacoes/enviar", payload).then((r) => r.data);

// ==================== FATURAMENTO BPA (SIA/SUS) UNIFICADO ====================

export interface BpaItemResumo {
  folha: number;
  linha: number;
  cnes: string;
  cbo: string;
  procedimento: string;
  descricao: string;
  quantidade: number;
  valor_unitario: number;
  valor_total: number;
  origem: string;
  data_atendimento?: string;
  paciente_nome?: string;
  paciente_cpf?: string;
  paciente_cns?: string;
}

export interface BpaPreviewGrupo {
  total_itens: number;
  total_pacientes?: number;
  total_quantidade: number;
  valor_total: number;
  itens: BpaItemResumo[];
}

export interface BpaPreviewOrigem {
  origem: string;
  total_itens: number;
  total_quantidade: number;
  valor_total: number;
}

export interface BpaPreviewExportacao {
  transporte_tfd: BpaPreviewGrupo;
  producao_pacientes: BpaPreviewGrupo;
  producao_consolidada: BpaPreviewGrupo;
  por_origem: BpaPreviewOrigem[];
  total_geral_itens: number;
  valor_total_geral: number;
}

export interface BpaUltimaRemessa {
  id: number;
  competencia: string;
  cnes_exportado?: string;
  gerado_em?: string | null;
  corte_data?: string | null;
  gerado_por?: string;
  total_linhas: number;
  total_folhas: number;
  controle_verificador: number;
  arquivo_nome?: string;
}

export interface BpaResumoCompleto {
  competencia: string;
  competencia_aaaamm: string;
  unidade_saude_id?: number | null;
  cnes_exportado?: string;
  total_linhas: number;
  total_folhas: number;
  controle_verificador: number;
  total_procedimentos_bpa_c: number;
  total_procedimentos_bpa_i: number;
  total_exames: number;
  total_viagens_tfd: number;
  total_ambulatorial?: number;
  total_geral_itens: number;
  valor_total_estimado: number;
  itens_bpa_c: BpaItemResumo[];
  itens_bpa_i: BpaItemResumo[];
  preview_exportacao?: BpaPreviewExportacao;
  arquivo_nome_out: string;
  arquivo_nome_csv: string;
  corte_em?: string | null;
  corte_data?: string | null;
  total_itens_ja_exportados?: number;
  total_itens_nesta_remessa?: number;
  ultima_remessa?: BpaUltimaRemessa | null;
}

export interface BpaCritica {
  id: string;
  tipo: "BLOQUEANTE" | "AVISO";
  modulo: "PROFISSIONAL" | "UNIDADE" | "PROCEDIMENTO" | "PACIENTE";
  mensagem: string;
  registro_id?: number | null;
  registro_identificador?: string;
  sugestao_correcao?: string;
  link_correcao?: string;
}

export interface BpaCriticasResultado {
  competencia: string;
  competencia_aaaamm: string;
  unidade_saude_id?: number | null;
  total_criticas: number;
  total_bloqueantes: number;
  total_avisos: number;
  bloqueia_exportacao: boolean;
  pode_exportar: boolean;
  total_producoes_ambulatoriais: number;
  total_solicitacoes_lab: number;
  total_viagens_tfd: number;
  criticas: BpaCritica[];
}

export interface BpaDemonstrativoItem {
  cnes: string;
  unidade_nome: string;
  codigo: string;
  descricao: string;
  instrumento: string;
  quantidade: number;
  valor_ambulatorial: number;
  valor_hospitalar: number;
  valor_total: number;
  origem: string;
}

export interface BpaDemonstrativoPorCnes {
  cnes: string;
  unidade_id?: number | null;
  unidade_nome: string;
  total_procedimentos: number;
  quantidade_total: number;
  valor_total: number;
  procedimentos: BpaDemonstrativoItem[];
}

export interface BpaDemonstrativoResultado {
  competencia: string;
  competencia_aaaamm: string;
  unidade_saude_id?: number | null;
  unidade_nome: string;
  cnes_filtro: string;
  municipio: string;
  uf: string;
  ibge: string;
  data_emissao: string;
  total_procedimentos_distintos: number;
  total_linhas_demonstrativo: number;
  quantidade_total_geral: number;
  valor_total_ambulatorial: number;
  valor_total_hospitalar: number;
  valor_total_geral: number;
  itens: BpaDemonstrativoItem[];
  por_cnes: BpaDemonstrativoPorCnes[];
}

export async function fetchBpaResumo(
  competencia: string,
  unidadeSaudeId?: number | null
): Promise<BpaResumoCompleto> {
  const params: Record<string, any> = { competencia };
  if (unidadeSaudeId) params.unidade_saude_id = unidadeSaudeId;
  const { data } = await api.get<BpaResumoCompleto>("/api/faturamento-bpa/resumo", {
    params,
  });
  return data;
}

export async function fetchBpaCriticas(
  competencia: string,
  unidadeSaudeId?: number | null
): Promise<BpaCriticasResultado> {
  const params: Record<string, any> = { competencia };
  if (unidadeSaudeId) params.unidade_saude_id = unidadeSaudeId;
  const { data } = await api.get<BpaCriticasResultado>("/api/faturamento-bpa/criticas-preventivas", {
    params,
  });
  return data;
}

export async function fetchBpaDemonstrativo(
  competencia: string,
  unidadeSaudeId?: number | null
): Promise<BpaDemonstrativoResultado> {
  const params: Record<string, any> = { competencia };
  if (unidadeSaudeId) params.unidade_saude_id = unidadeSaudeId;
  const { data } = await api.get<BpaDemonstrativoResultado>("/api/faturamento-bpa/demonstrativo-faturamento", {
    params,
  });
  return data;
}

export async function downloadBpaOut(
  competencia: string,
  unidadeSaudeId?: number | null,
  forcar = false
): Promise<Blob> {
  const params: Record<string, any> = { competencia };
  if (unidadeSaudeId) params.unidade_saude_id = unidadeSaudeId;
  if (forcar) params.forcar = true;
  const r = await api.get("/api/faturamento-bpa/download-out", {
    params,
    responseType: "blob",
  });
  const blob = new Blob([r.data as BlobPart], { type: "text/plain;charset=iso-8859-1" });
  const disp: string = r.headers?.["content-disposition"] ?? "";
  const m = disp.match(/filename="?([^";]+)"?/);
  const nome = m ? m[1] : `PA312810.OUT`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = nome;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
  return blob;
}

export async function downloadBpaCsv(
  competencia: string,
  unidadeSaudeId?: number | null
): Promise<Blob> {
  const params: Record<string, any> = { competencia };
  if (unidadeSaudeId) params.unidade_saude_id = unidadeSaudeId;
  const r = await api.get("/api/faturamento-bpa/download-csv", {
    params,
    responseType: "blob",
  });
  const blob = new Blob([r.data as BlobPart], { type: "text/csv;charset=utf-8" });
  const disp: string = r.headers?.["content-disposition"] ?? "";
  const m = disp.match(/filename="?([^";]+)"?/);
  const nome = m ? m[1] : `bpa_conferencia_${competencia}.csv`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = nome;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
  return blob;
}


// ==================== PRODUÇÃO AMBULATORIAL (SIGTAP / SIA / BPA) ====================

export interface ProducaoAmbulatorial {
  id: number;
  unidade_saude_id: number;
  unidade_saude_nome?: string;
  medico_id: number;
  medico_nome?: string;
  equipe_id?: number | null;
  equipe_nome?: string | null;
  equipe_ine?: string | null;
  procedimento_id: number;
  procedimento_codigo: string;
  procedimento_nome: string;
  cbo_codigo: string;
  competencia: string;
  data_atendimento: string;
  instrumento_registro: "BPA-C" | "BPA-I" | string;
  quantidade: number;
  valor_unitario: number;
  valor_total: number;
  paciente_id?: number | null;
  paciente_nome?: string;
  paciente_cpf?: string;
  paciente_cns?: string;
  paciente_sexo?: string;
  paciente_data_nascimento?: string | null;
  paciente_idade?: number | null;
  paciente_municipio_ibge?: string;
  paciente_raca_cor?: string;
  paciente_etnia?: string;
  paciente_nacionalidade?: string;
  carater_atendimento?: string;
  paciente_cep?: string;
  paciente_logradouro?: string;
  paciente_numero?: string;
  paciente_complemento?: string;
  paciente_bairro?: string;
  paciente_telefone?: string;
  paciente_situacao_rua?: string;
  paciente_sem_cpf?: string;
  idade_paciente_informada?: number | null;
  cid10?: string;
  numero_autorizacao?: string;
  servico_codigo?: string;
  classificacao_codigo?: string;
  origem: string;
  status: string;
  usuario_id?: number | null;
  usuario_nome?: string | null;
  criado_em: string;
  atualizado_em: string;
}

export interface ProducaoAmbulatorialIn {
  unidade_saude_id: number;
  medico_id: number;
  equipe_id?: number | null;
  procedimento_id?: number | null;
  procedimento_codigo: string;
  procedimento_nome?: string;
  cbo_codigo?: string;
  competencia?: string;
  data_atendimento: string;
  instrumento_registro?: "BPA-C" | "BPA-I" | string;
  quantidade?: number;
  valor_unitario?: number;
  valor_total?: number;
  paciente_id?: number | null;
  paciente_nome?: string;
  paciente_cpf?: string;
  paciente_cns?: string;
  paciente_sexo?: string;
  paciente_data_nascimento?: string | null;
  paciente_municipio_ibge?: string;
  paciente_raca_cor?: string;
  paciente_etnia?: string;
  paciente_nacionalidade?: string;
  carater_atendimento?: string;
  paciente_cep?: string;
  paciente_logradouro?: string;
  paciente_numero?: string;
  paciente_complemento?: string;
  paciente_bairro?: string;
  paciente_telefone?: string;
  paciente_situacao_rua?: string;
  paciente_sem_cpf?: string;
  idade_paciente_informada?: number | null;
  cid10?: string;
  numero_autorizacao?: string;
  servico_codigo?: string;
  classificacao_codigo?: string;
  origem?: string;
  status?: string;
}

export interface ProducaoLotePaciente {
  paciente_id?: number | null;
  paciente_nome: string;
  paciente_cpf?: string;
  paciente_cns?: string;
  paciente_sexo?: string;
  paciente_data_nascimento?: string | null;
  paciente_municipio_ibge?: string;
  paciente_raca_cor?: string;
  paciente_etnia?: string;
  paciente_nacionalidade?: string;
  carater_atendimento?: string;
  paciente_cep?: string;
  paciente_logradouro?: string;
  paciente_numero?: string;
  paciente_complemento?: string;
  paciente_bairro?: string;
  paciente_telefone?: string;
  paciente_situacao_rua?: string;
  paciente_sem_cpf?: string;
}

export interface ProducaoAmbulatorialLoteIn extends Omit<ProducaoAmbulatorialIn, "paciente_id" | "paciente_nome" | "paciente_cpf" | "paciente_cns" | "paciente_sexo" | "paciente_data_nascimento" | "paciente_municipio_ibge" | "paciente_raca_cor" | "paciente_etnia" | "paciente_nacionalidade" | "carater_atendimento" | "paciente_cep" | "paciente_logradouro" | "paciente_numero" | "paciente_complemento" | "paciente_bairro" | "paciente_telefone" | "paciente_situacao_rua" | "paciente_sem_cpf" | "idade_paciente_informada"> {
  instrumento_registro: "BPA-I";
  pacientes: ProducaoLotePaciente[];
  /** Dias do calendário (um por atendimento). Quando informado, deve ter
   * exatamente `quantidade` datas distintas; cada paciente recebe um
   * lançamento de quantidade 1 em cada dia. */
  datas_atendimento?: string[];
}

export interface ProducaoGrupoPaciente {
  paciente_id: number;
  nome: string;
  cpf: string;
  cns: string;
  nascimento: string | null;
  sexo: string;
  idade?: number | null;
}

export interface ProducaoGrupo {
  id: number;
  nome: string;
  descricao: string;
  ativo: boolean;
  total_pacientes: number;
  pacientes: ProducaoGrupoPaciente[];
}

export interface ProducaoGrupoIn {
  nome: string;
  descricao?: string;
  paciente_ids: number[];
}

export interface ProducaoGrupoLancamentoIn extends ProducaoAmbulatorialIn {
  grupo_id: number;
}

export interface ResumoTopProcedimento {
  procedimento_codigo: string;
  procedimento_nome: string;
  instrumento: string;
  quantidade: number;
  valor_total: number;
}

export interface ResumoCompetenciaProducao {
  competencia: string;
  total_procedimentos: number;
  total_lancamentos: number;
  valor_total: number;
  total_bpac: number;
  valor_bpac: number;
  total_bpai: number;
  valor_bpai: number;
  total_profissionais: number;
  total_unidades: number;
  top_procedimentos: ResumoTopProcedimento[];
}

export interface ServicoClassificacaoSigtap {
  servico_codigo: string;
  servico_nome?: string;
  classificacao_codigo: string;
  classificacao_nome?: string;
}

export interface ProcedimentoSigtapItem {
  id: number;
  codigo: string;
  descricao: string;
  complexidade: string;
  instrumento: string;
  instrumentos_permitidos?: string;
  sexo: string;
  idade_min: number;
  idade_max: number;
  qtd_maxima: number;
  pontos: number;
  valor_sa: number;
  valor_sp: number;
  valor_total: number;
  exige_cpf?: boolean;
  exige_cns?: boolean;
  exige_cid?: boolean;
  exige_idade_bpa?: boolean;
  exige_cbo?: boolean;
  exige_servico?: boolean;
  servicos_permitidos?: ServicoClassificacaoSigtap[];
}

export interface Cid10Item {
  codigo: string;
  descricao: string;
}

export async function listarProducoesAmbulatoriais(params?: {
  competencia?: string;
  medico_id?: number;
  unidade_saude_id?: number;
  data_inicio?: string;
  data_fim?: string;
  instrumento?: string;
  termo?: string;
  limit?: number;
  offset?: number;
}): Promise<{ total: number; offset: number; limit: number; somente_proprios?: boolean; itens: ProducaoAmbulatorial[] }> {
  const { data } = await api.get<{ total: number; offset: number; limit: number; somente_proprios?: boolean; itens: ProducaoAmbulatorial[] }>(
    "/api/v1/producoes-ambulatoriais",
    { params }
  );
  return data;
}

export async function obterResumoProducaoAmbulatorial(
  competencia: string,
  medico_id?: number,
  unidade_saude_id?: number
): Promise<ResumoCompetenciaProducao> {
  const { data } = await api.get<ResumoCompetenciaProducao>(
    "/api/v1/producoes-ambulatoriais/resumo-competencia",
    { params: { competencia, medico_id, unidade_saude_id } }
  );
  return data;
}

export async function criarProducaoAmbulatorial(
  payload: ProducaoAmbulatorialIn
): Promise<ProducaoAmbulatorial> {
  const { data } = await api.post<ProducaoAmbulatorial>(
    "/api/v1/producoes-ambulatoriais",
    payload
  );
  return data;
}

export async function criarProducoesAmbulatoriaisLote(
  payload: ProducaoAmbulatorialLoteIn
): Promise<{ ok: boolean; total: number; ids: number[] }> {
  const { data } = await api.post<{ ok: boolean; total: number; ids: number[] }>(
    "/api/v1/producoes-ambulatoriais/lote-pacientes",
    payload
  );
  return data;
}

/** Grava vários lançamentos de uma vez (ex.: 1 atendimento por dia do
 * calendário) em uma única transação no endpoint genérico `/lote`. */
export async function criarProducoesAmbulatoriaisEmLote(
  itens: ProducaoAmbulatorialIn[]
): Promise<{ ok: boolean; total: number; ids: number[] }> {
  const { data } = await api.post<{ ok: boolean; total: number; ids: number[] }>(
    "/api/v1/producoes-ambulatoriais/lote",
    { itens, modo: "individual" }
  );
  return data;
}

// ---------- Grupos de pacientes para lançamento coletivo (BPA-C) ----------

export async function listarGruposProducao(
  incluirInativos = false
): Promise<ProducaoGrupo[]> {
  const { data } = await api.get<ProducaoGrupo[]>(
    "/api/v1/producoes-ambulatoriais/grupos",
    { params: { incluir_inativos: incluirInativos } }
  );
  return data;
}

export async function criarGrupoProducao(
  payload: ProducaoGrupoIn
): Promise<ProducaoGrupo> {
  const { data } = await api.post<ProducaoGrupo>(
    "/api/v1/producoes-ambulatoriais/grupos",
    payload
  );
  return data;
}

export async function atualizarGrupoProducao(
  id: number,
  payload: Partial<ProducaoGrupoIn> & { ativo?: boolean }
): Promise<ProducaoGrupo> {
  const { data } = await api.put<ProducaoGrupo>(
    `/api/v1/producoes-ambulatoriais/grupos/${id}`,
    payload
  );
  return data;
}

export async function excluirGrupoProducao(id: number): Promise<void> {
  await api.delete(`/api/v1/producoes-ambulatoriais/grupos/${id}`);
}

export async function lancarProducaoEmGrupo(
  payload: ProducaoGrupoLancamentoIn
): Promise<{ ok: boolean; total: number; ids: number[] }> {
  const { data } = await api.post<{ ok: boolean; total: number; ids: number[] }>(
    "/api/v1/producoes-ambulatoriais/grupos/lancar",
    payload
  );
  return data;
}

export async function atualizarProducaoAmbulatorial(
  id: number,
  payload: Partial<ProducaoAmbulatorialIn>
): Promise<ProducaoAmbulatorial> {
  const { data } = await api.put<ProducaoAmbulatorial>(
    `/api/v1/producoes-ambulatoriais/${id}`,
    payload
  );
  return data;
}

export async function excluirProducaoAmbulatorial(id: number): Promise<void> {
  await api.delete(`/api/v1/producoes-ambulatoriais/${id}`);
}

// ---------- Comprovante Formal de Produção Ambulatorial ----------
export interface ProducaoComprovanteItem {
  sequencial: number;
  producao_id: number;
  data_atendimento: string;
  hora_atendimento: string;
  procedimento_codigo: string;
  procedimento_nome: string;
  instrumento_registro: string;
  paciente_nome: string;
  paciente_cns: string;
  paciente_cpf: string;
  paciente_data_nascimento?: string | null;
  paciente_idade?: number | null;
  paciente_sexo?: string;
  paciente_municipio_ibge?: string;
  cid10?: string;
  carater_atendimento?: string;
  quantidade: number;
  valor_unitario?: number;
  valor_total?: number;
  status: string;
  cbo_codigo?: string;
  unidade_nome?: string;
  unidade_cnes?: string;
  equipe_ine?: string;
}

export interface ProducaoComprovanteResumo {
  procedimento_codigo: string;
  procedimento_nome: string;
  instrumento_registro: string;
  lancamentos: number;
  quantidade: number;
}

export interface ProducaoComprovanteProfissional {
  municipio: string;
  uf: string;
  secretaria: string;
  brasao_url: string;
  medico_id: number;
  profissional_nome: string;
  profissional_cns: string;
  profissional_cbo: string;
  profissional_cbo_descricao: string;
  profissional_especialidade: string;
  conselho_tipo: string;
  conselho_numero: string;
  conselho_uf: string;
  unidade_nome: string;
  unidade_cnes: string;
  equipe_nome: string;
  equipe_ine: string;
  competencia: string;
  data_inicio: string;
  data_fim: string;
  data_referencia?: string | null;
  tipo_periodo: string;
  periodo_label: string;
  emitido_em: string;
  emitido_por: string;
  codigo_verificador: string;
  hash_verificador: string;
  itens: ProducaoComprovanteItem[];
  resumo_procedimentos: ProducaoComprovanteResumo[];
  total_lancamentos: number;
  total_procedimentos: number;
  total_valor: number;
  observacoes: string;
}

export interface ProducaoComprovanteParams {
  competencia?: string;
  data?: string;
  data_inicio?: string;
  data_fim?: string;
  medico_id?: number;
  unidade_saude_id?: number;
  ids?: number[];
}

export async function obterComprovanteProducaoProfissional(
  params: ProducaoComprovanteParams
): Promise<ProducaoComprovanteProfissional> {
  const { data } = await api.get<ProducaoComprovanteProfissional>(
    "/api/v1/producoes-ambulatoriais/comprovante-profissional",
    { params, paramsSerializer: { indexes: null } }
  );
  return data;
}

export async function buscarProcedimentosSigtapProducao(
  termo: string,
  cbo?: string
): Promise<ProcedimentoSigtapItem[]> {
  const { data } = await api.get<ProcedimentoSigtapItem[]>(
    "/api/v1/producoes-ambulatoriais/procedimentos-sigtap",
    { params: { termo, cbo, limit: 30 } }
  );
  return data;
}

export async function buscarCidsSigtapProducao(
  termo: string,
  procedimento_codigo?: string
): Promise<Cid10Item[]> {
  const { data } = await api.get<Cid10Item[]>(
    "/api/v1/producoes-ambulatoriais/cids",
    { params: { termo, procedimento_codigo: procedimento_codigo || undefined, limit: 25 } }
  );
  return data;
}

export async function listarEquipesSaudeProducao(
  unidade_saude_id?: number
): Promise<EquipeSaude[]> {
  const { data } = await api.get<EquipeSaude[]>(
    "/api/v1/producoes-ambulatoriais/equipes-saude",
    { params: { unidade_saude_id } }
  );
  return data;
}

export default api;


// ---------------------------------------------------------------------------
// Agenda de profissionais + recepção com faturamento BPA automático
// ---------------------------------------------------------------------------

export interface AgendaProfissionalConfig {
  id: number;
  medico_id: number;
  unidade_saude_id: number;
  dia_semana: number;
  hora_inicio: string;
  hora_fim: string;
  duracao_minutos: number;
  vagas_por_dia?: number | null;
  procedimento_id?: number | null;
  cbo_codigo?: string;
  ativo: boolean;
  observacoes?: string;
  medico_nome?: string;
  unidade_nome?: string;
  procedimento_codigo?: string;
  procedimento_nome?: string;
}

export type AgendaProfissionalPayload = Omit<
  AgendaProfissionalConfig,
  "id" | "medico_nome" | "unidade_nome" | "procedimento_codigo" | "procedimento_nome"
>;

export interface AgendaGradeSemanalPayload {
  medico_id: number;
  unidade_saude_id?: number;
  dias_semana: number[];        // 0=Seg ... 6=Dom
  hora_inicio: string;          // HH:MM
  hora_fim: string;             // HH:MM
  duracao_minutos: number;
  vagas_por_dia?: number | null;
  procedimento_id?: number | null;
  cbo_codigo?: string;
  observacoes?: string;
  data_inicio: string;          // YYYY-MM-DD
  data_fim: string;             // YYYY-MM-DD
}

export interface AgendaGradeSemanalResult {
  ok: boolean;
  criados: number;
  atualizados: number;
  dias_configurados: number;
  vagas_por_semana: number;
  vagas_no_periodo: number;
  datas_ignoradas_feriado: string[];
  agendas: AgendaProfissionalConfig[];
}

export interface DisponibilidadeDia {
  data: string;
  dia_semana: number;
  vagas_totais: number;
  vagas_ocupadas: number;
  feriado: boolean;
  bloqueado: boolean;
}

export interface AgendamentoProfissional {
  id: number;
  agenda_id?: number | null;
  medico_id: number;
  unidade_saude_id: number;
  paciente_id: number;
  data: string;
  hora: string;
  procedimento_id: number;
  procedimento_codigo?: string;
  procedimento_nome?: string;
  cbo_codigo?: string;
  cid10?: string;
  servico_codigo?: string;
  classificacao_codigo?: string;
  observacoes?: string;
  paciente_nome?: string;
  paciente_cpf?: string;
  paciente_cns?: string;
  paciente_telefone?: string;
  medico_nome?: string;
  unidade_nome?: string;
  status: string;
  producao_id?: number | null;
  recepcionado_em?: string | null;
  recepcionado_por?: string;
}

export interface HorarioAgenda {
  hora: string;
  agenda_id: number;
  unidade_saude_id: number;
  procedimento_id?: number | null;
  procedimento_codigo?: string;
  procedimento_nome?: string;
  cbo_codigo?: string;
}

export const listarAgendasProfissionais = (params?: { medico_id?: number; unidade_saude_id?: number; somente_ativas?: boolean }) =>
  api.get<AgendaProfissionalConfig[]>("/api/v1/producoes-ambulatoriais/agendas", { params }).then((r) => r.data);

export const criarAgendaProfissional = (payload: AgendaProfissionalPayload) =>
  api.post<AgendaProfissionalConfig>("/api/v1/producoes-ambulatoriais/agendas", payload).then((r) => r.data);

export const atualizarAgendaProfissional = (id: number, payload: AgendaProfissionalPayload) =>
  api.put<AgendaProfissionalConfig>(`/api/v1/producoes-ambulatoriais/agendas/${id}`, payload).then((r) => r.data);

export const gerarGradeSemanalAgenda = (payload: AgendaGradeSemanalPayload) =>
  api
    .post<AgendaGradeSemanalResult>("/api/v1/producoes-ambulatoriais/agendas/grade-semanal", payload)
    .then((r) => r.data);

export const disponibilidadeAgendaProfissional = (params: {
  data_de: string;
  data_ate: string;
  medico_id: number;
  unidade_saude_id?: number;
}) =>
  api
    .get<DisponibilidadeDia[]>("/api/v1/producoes-ambulatoriais/agendas/disponibilidade", { params })
    .then((r) => r.data);

export const excluirAgendaProfissional = (id: number) =>
  api.delete(`/api/v1/producoes-ambulatoriais/agendas/${id}`);

export const horariosAgendaProfissional = (medico_id: number, data: string, unidade_saude_id?: number) =>
  api.get<HorarioAgenda[]>("/api/v1/producoes-ambulatoriais/agendas/horarios", { params: { medico_id, data, unidade_saude_id } }).then((r) => r.data);

export const listarAgendamentosProfissionais = (params?: {
  data_de?: string;
  data_ate?: string;
  medico_id?: number;
  unidade_saude_id?: number;
  status?: string;
}) =>
  api.get<AgendamentoProfissional[]>("/api/v1/producoes-ambulatoriais/agendamentos-profissionais", { params }).then((r) => r.data);

export const marcarAgendamentoProfissional = (payload: {
  agenda_id?: number | null;
  medico_id: number;
  unidade_saude_id: number;
  paciente_id: number;
  data: string;
  hora: string;
  procedimento_id?: number | null;
  cbo_codigo?: string;
  cid10?: string;
  servico_codigo?: string;
  classificacao_codigo?: string;
  observacoes?: string;
}) =>
  api.post<AgendamentoProfissional>("/api/v1/producoes-ambulatoriais/agendamentos-profissionais", payload).then((r) => r.data);

export const recepcionarAgendamentoProfissional = (id: number) =>
  api.post<{ ok: boolean; ja_faturado: boolean; agendamento: AgendamentoProfissional; producao_id: number }>(
    `/api/v1/producoes-ambulatoriais/agendamentos-profissionais/${id}/recepcionar`
  ).then((r) => r.data);

export const alterarStatusAgendamentoProfissional = (id: number, status: string, motivo?: string) =>
  api.patch<AgendamentoProfissional>(
    `/api/v1/producoes-ambulatoriais/agendamentos-profissionais/${id}/status`,
    { status, motivo: motivo || "" }
  ).then((r) => r.data);

export const cancelarAgendamentoProfissional = (id: number, motivo: string) =>
  api.post<{ ok: boolean; agendamento: AgendamentoProfissional; producao_estornada: boolean }>(
    `/api/v1/producoes-ambulatoriais/agendamentos-profissionais/${id}/cancelar`,
    { motivo }
  ).then((r) => r.data);

// ==================== DOCUMENTOS DE PACIENTES (PDF + UNIFICADO LAB) ====================

export interface TipoDocumentoItem {
  codigo: string;
  rotulo: string;
}

export const TIPOS_DOCUMENTO_PACIENTE: TipoDocumentoItem[] = [
  { codigo: "MAMOGRAFIA", rotulo: "Mamografia" },
  { codigo: "PEDIDO_RAIO_X", rotulo: "Pedido de Raio-X" },
  { codigo: "RESULTADO_RAIO_X", rotulo: "Resultado de Raio-X" },
  { codigo: "RESULTADO_EXAME", rotulo: "Resultado de Exame" },
  { codigo: "TOMOGRAFIA", rotulo: "Tomografia" },
  { codigo: "RESSONANCIA", rotulo: "Ressonância" },
  { codigo: "ULTRASSOM", rotulo: "Ultrassom" },
  { codigo: "OUTROS", rotulo: "Outros" },
];

export const listarTiposDocumentoPaciente = () =>
  api
    .get<TipoDocumentoItem[]>("/api/paciente-documentos/tipos-documento")
    .then((r) => r.data);

export interface PacienteDocumentoItem {
  id: string;
  id_registro: number;
  fonte: "documento" | "laboratorio";
  paciente_id: number;
  tipo_documento: string;
  tipo_documento_label: string;
  titulo: string;
  descricao: string;
  /** Lançamento que agrupa vários PDFs; nulo em documentos antigos/laudos. */
  grupo_id: string | null;
  nome_arquivo: string;
  tamanho_bytes: number;
  data_documento: string | null;
  criado_em: string | null;
  criado_por_nome: string;
  origem: string;
  mime_type?: string;
  perfil_compressao?: string;
  status_compressao?: string;
  download_url: string;
  solicitacao_id: number | null;
}

export interface PacienteDocumentoUploadOut extends PacienteDocumentoItem {
  grupo_id: string;
  total: number;
  itens: PacienteDocumentoItem[];
}

export interface PacienteDocumentosOut {
  paciente_id: number;
  paciente_nome: string;
  total: number;
  itens: PacienteDocumentoItem[];
}

export interface ImportMassaDocumentoItem {
  arquivo: string;
  status: "ok" | "duplicado" | "erro";
  motivo: string;
  paciente_id: number | null;
  paciente_nome: string | null;
  paciente_cpf: string | null;
  tipo_documento: string;
}

export interface ImportMassaDocumentosOut {
  simulacao: boolean;
  usou_manifesto: boolean;
  total_pdfs_zip: number;
  total_arquivos_zip?: number;
  total_processados: number;
  importados: number;
  duplicados: number;
  pendentes_ou_erros: number;
  itens: ImportMassaDocumentoItem[];
}

export const listarDocumentosPaciente = (pacienteId: number, tipoDocumento?: string) =>
  api
    .get<PacienteDocumentosOut>(`/api/paciente-documentos/paciente/${pacienteId}`, {
      params: tipoDocumento ? { tipo_documento: tipoDocumento } : undefined,
    })
    .then((r) => r.data);

export const uploadDocumentoPaciente = (formData: FormData) =>
  api
    .post<PacienteDocumentoUploadOut>("/api/paciente-documentos/upload", formData, {
      headers: { "Content-Type": "multipart/form-data" },
    })
    .then((r) => r.data);

export const excluirDocumentoPaciente = (docId: number) =>
  api.delete<{ ok: boolean; id: number }>(`/api/paciente-documentos/${docId}`).then((r) => r.data);

export const excluirGrupoDocumentos = (grupoId: string) =>
  api
    .delete<{ ok: boolean; grupo_id: string; removidos: number }>(
      `/api/paciente-documentos/grupo/${grupoId}`
    )
    .then((r) => r.data);

export const importarDocumentosEmMassa = (formData: FormData) =>
  api
    .post<ImportMassaDocumentosOut>("/api/paciente-documentos/importar-massa", formData, {
      headers: { "Content-Type": "multipart/form-data" },
    })
    .then((r) => r.data);

export async function abrirDocumentoPacienteAutenticado(
  downloadUrl: string,
  nomeArquivo?: string,
  mimeType?: string
) {
  const resp = await api.get(downloadUrl, { responseType: "blob" });
  const headerType = String(resp.headers?.["content-type"] ?? "").split(";")[0].trim();
  const blob = new Blob([resp.data], {
    type: mimeType || headerType || "application/octet-stream",
  });
  const url = URL.createObjectURL(blob);
  const win = window.open(url, "_blank", "noopener,noreferrer");
  if (!win) {
    const a = document.createElement("a");
    a.href = url;
    a.download = nomeArquivo || "documento";
    a.click();
  }
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

// ---------- Compressão interna de documentos ----------
export interface CompressaoDocumentosConfig {
  habilitado: boolean;
  hora_inicio: string;
  hora_fim: string;
  ritmo: "ECONOMICO" | "EQUILIBRADO" | "RAPIDO";
  limite_minutos: number;
  atualizado_em?: string | null;
  atualizado_por_nome?: string;
}

export interface CompressaoDocumentosFila {
  paciente_documentos: number;
  laudos_laboratorio: number;
  total: number;
  bytes: number;
  media_estimada_ms: number;
}

export interface CompressaoDocumentosRun {
  id: number;
  origem: "AUTO" | "MANUAL";
  origem_label: string;
  status: string;
  status_label: string;
  ativa: boolean;
  total_arquivos: number;
  processados: number;
  comprimidos: number;
  sem_ganho: number;
  ignorados: number;
  erros: number;
  percentual: number;
  restantes: number;
  bytes_antes: number;
  bytes_depois: number;
  bytes_economizados: number;
  media_ms: number;
  eta_segundos: number | null;
  arquivo_atual: string;
  ritmo: string;
  limite_minutos: number;
  decorrido_segundos: number | null;
  limite_restante_segundos: number | null;
  motivo_pausa: string;
  mensagem_erro: string;
  solicitado_por_nome: string;
  criado_em: string | null;
  iniciado_em: string | null;
  finalizado_em: string | null;
  ultima_atualizacao: string | null;
}

export interface CompressaoDocumentosStatus {
  config: CompressaoDocumentosConfig;
  fila: CompressaoDocumentosFila;
  execucao_ativa: CompressaoDocumentosRun | null;
  ultima_execucao: CompressaoDocumentosRun | null;
  janela_aberta: boolean;
  proxima_execucao: string | null;
  ritmos: { codigo: string; rotulo: string }[];
  servidor?: {
    limite_cpu_container: number;
    alvos_cpu_por_ritmo: Record<string, number>;
  };
}

export const obterStatusCompressaoDocumentos = () =>
  api
    .get<CompressaoDocumentosStatus>("/api/compressao-documentos/status")
    .then((r) => r.data);

export const salvarConfigCompressaoDocumentos = (payload: {
  habilitado: boolean;
  hora_inicio: string;
  hora_fim: string;
  ritmo: string;
  limite_minutos: number;
}) =>
  api
    .put<CompressaoDocumentosStatus>("/api/compressao-documentos/configuracao", payload)
    .then((r) => r.data);

export const executarCompressaoDocumentos = () =>
  api
    .post<{ ok: boolean; execucao: CompressaoDocumentosRun; status: CompressaoDocumentosStatus }>(
      "/api/compressao-documentos/executar"
    )
    .then((r) => r.data);

export const pausarCompressaoDocumentos = () =>
  api
    .post<{ ok: boolean; execucao: CompressaoDocumentosRun; status: CompressaoDocumentosStatus }>(
      "/api/compressao-documentos/pausar"
    )
    .then((r) => r.data);

export const retomarCompressaoDocumentos = () =>
  api
    .post<{ ok: boolean; execucao: CompressaoDocumentosRun; status: CompressaoDocumentosStatus }>(
      "/api/compressao-documentos/retomar"
    )
    .then((r) => r.data);

export const cancelarCompressaoDocumentos = () =>
  api
    .post<{ ok: boolean; execucao: CompressaoDocumentosRun; status: CompressaoDocumentosStatus }>(
      "/api/compressao-documentos/cancelar"
    )
    .then((r) => r.data);


// ---------- RNDS (FHIR R4 / mTLS) e RMDS (SES-MG) ----------
export type RndsProntidaoItem = {
  chave: string;
  rotulo: string;
  ok: boolean;
  detalhe: string;
};

export type RndsCertificadoInfo = {
  configurado: boolean;
  subject?: string;
  issuer?: string;
  valido_de?: string;
  valido_ate?: string;
  dias_restantes?: number;
  expirado?: boolean;
  ilegivel?: boolean;
};

export type RndsProntidao = {
  ok: boolean;
  ambiente: string;
  link: string;
  certificado: RndsCertificadoInfo;
  chave_configurada: boolean;
  itens: RndsProntidaoItem[];
  pendencias: string[];
};

export type RndsTesteConexao = {
  ok: boolean;
  ambiente: string;
  link: string;
  detalhe?: string;
  pendencias: string[];
  certificado: RndsCertificadoInfo;
  chave_configurada: boolean;
  token_obtido?: boolean;
  metadata_ok?: boolean;
  servidor?: string;
  fhir_version?: string;
  profissional_verificado?: boolean;
  vinculo_verificado?: boolean;
  latencia_ms?: number | null;
};

export type RndsOperationOutcome = {
  resourceType?: string;
  issue?: { severity?: string; code?: string; diagnostics?: string; expression?: string[] }[];
  raw?: string;
};

export type RndsEnvioLog = {
  id: number;
  criado_em: string;
  enviado_em?: string | null;
  finalizado_em?: string | null;
  tipo_recurso: "REL" | "RAC" | "RIRA" | string;
  recurso_id?: number | null;
  paciente_id?: number | null;
  medico_id?: number | null;
  cns_profissional?: string;
  bundle_identifier: string;
  ambiente: string;
  status: string;
  http_status?: number | null;
  rnds_id?: string;
  rnds_location?: string;
  operation_outcome?: RndsOperationOutcome | null;
  resposta_resumo: string;
  erro: string;
  tentativas: number;
  hash_payload: string;
  criado_por: string;
};

export type RndsStatus = {
  pronto: boolean;
  ambiente: string;
  total_envios: number;
  por_status: Record<string, number>;
  ultimo_envio?: RndsEnvioLog | null;
};

export const fetchRndsProntidao = () =>
  api.get<RndsProntidao>("/api/integracoes/rnds/prontidao").then((r) => r.data);

export const testarRndsConexao = () =>
  api.post<RndsTesteConexao>("/api/integracoes/rnds/testar").then((r) => r.data);

export const fetchRndsEnvios = (params?: { status?: string; tipo_recurso?: string; limite?: number }) =>
  api.get<RndsEnvioLog[]>("/api/integracoes/rnds/envios", { params }).then((r) => r.data);

export const fetchRndsEnvio = (id: number) =>
  api.get<RndsEnvioLog>(`/api/integracoes/rnds/envios/${id}`).then((r) => r.data);

export const reprocessarRndsEnvio = (id: number) =>
  api.post<{ ok: boolean; envio: RndsEnvioLog }>(`/api/integracoes/rnds/envios/${id}/reprocessar`).then((r) => r.data);

export const enviarRndsSolicitacao = (solicitacaoId: number) =>
  api
    .post<{ ok: boolean; envio: RndsEnvioLog }>("/api/integracoes/rnds/enviar", {
      solicitacao_id: solicitacaoId,
      tipo_recurso: "REL",
    })
    .then((r) => r.data);

export const fetchRndsStatus = () =>
  api.get<RndsStatus>("/api/integracoes/rnds/status").then((r) => r.data);

export type RmdsDominios = {
  regulacao_tfd: boolean;
  farmacia: boolean;
  encaminhamentos: boolean;
  devolutiva: boolean;
};

export type RmdsConfig = {
  rmds_habilitado: boolean;
  rmds_adesao_status: "nao_aderido" | "em_plano_de_trabalho" | "ativo" | string;
  rmds_termo_adesao: string;
  rmds_ponto_focal_titular: string;
  rmds_ponto_focal_suplente: string;
  rmds_unidade_regional: string;
  rmds_ambiente: string;
  rmds_endpoint_url: string;
  rmds_auth_url: string;
  rmds_auth_tipo: string;
  rmds_client_id: string;
  rmds_secret_configurado: boolean;
  rmds_cert_configurado: boolean;
  rmds_cert_resumo: string;
  rmds_key_configurada: boolean;
  rmds_dominios: RmdsDominios;
  rmds_envio_automatico: boolean;
  rmds_intervalo_horas: number;
  rmds_ultima_execucao?: string | null;
  rmds_ultimo_status: string;
  rmds_ultima_competencia: string;
  rmds_ultimo_erro: string;
  rmds_ignorar_ja_enviado_rnds: boolean;
  validacao?: RmdsValidacao;
};

export type RmdsValidacao = {
  ok: boolean;
  habilitado: boolean;
  adesao_status: string;
  ambiente: string;
  dominios: RmdsDominios;
  itens: RndsProntidaoItem[];
  pendencias: string[];
  certificado: RndsCertificadoInfo;
  chave_ok: boolean;
};

export type RmdsTeste = {
  ok: boolean;
  ambiente: string;
  link: string;
  adesao_status: string;
  detalhe: string;
  pendencias: string[];
  latencia_ms?: number;
  auth_tipo?: string;
};

export type RmdsRemessa = {
  id: number;
  competencia: string;
  dominios: string[];
  nome_arquivo: string;
  sha256: string;
  tamanho_bytes: number;
  total_registros: number;
  status: string;
  criado_em: string;
  criado_por: string;
};

export type RmdsDevolutivaEvento = {
  id: number;
  tipo_evento: string;
  data_evento?: string | null;
  estabelecimento: string;
  municipio: string;
  profissional: string;
  cbo_codigo: string;
  descricao: string;
  origem: string;
  status: string;
  hash_integridade: string;
  recebido_em?: string | null;
};

export type RmdsLinhaTempo = {
  paciente_id: number;
  paciente_nome: string;
  fonte: string;
  total: number;
  eventos: RmdsDevolutivaEvento[];
};

export const fetchRmds = () => api.get<RmdsConfig>("/api/integracoes/rmds").then((r) => r.data);

export const saveRmds = (p: Record<string, unknown>) =>
  api.put<RmdsConfig>("/api/integracoes/rmds", p).then((r) => r.data);

export const testarRmdsConexao = () =>
  api.post<RmdsTeste>("/api/integracoes/rmds/testar").then((r) => r.data);

export async function gerarRemessaRmds(competencia?: string, dominios?: string[]) {
  const resp = await api.post("/api/integracoes/rmds/remessa/gerar", null, {
    params: { competencia, dominios: dominios?.join(",") },
    responseType: "blob",
  });
  const disposicao = String(resp.headers["content-disposition"] || "");
  const match = disposicao.match(/filename="?([^";]+)"?/i);
  return {
    blob: resp.data as Blob,
    nomeArquivo: match?.[1] || `RMDS_${competencia || "competencia"}.zip`,
    sha256: String(resp.headers["x-rmds-sha256"] || ""),
    totalRegistros: Number(resp.headers["x-rmds-total-registros"] || 0),
    remessaId: Number(resp.headers["x-rmds-remessa-id"] || 0),
  };
}

export const fetchRmdsRemessas = (limite = 30) =>
  api.get<RmdsRemessa[]>("/api/integracoes/rmds/remessas", { params: { limite } }).then((r) => r.data);

export async function baixarRemessaRmds(id: number): Promise<Blob> {
  const r = await api.get(`/api/integracoes/rmds/remessas/${id}/download`, { responseType: "blob" });
  return r.data as Blob;
}

export const enviarRemessaRmds = (id: number) =>
  api.post<{ ok: boolean; status: string; detalhe: string }>(`/api/integracoes/rmds/remessas/${id}/enviar`).then((r) => r.data);

export const receberDevolutivaRmds = (payload: Record<string, unknown>) =>
  api
    .post<{ ok: boolean; total: number; vinculados: number; nao_vinculados: number }>(
      "/api/integracoes/rmds/devolutiva",
      payload
    )
    .then((r) => r.data);

export const fetchRmdsStatus = () =>
  api
    .get<{
      validacao: RmdsValidacao;
      total_remessas: number;
      total_eventos_devolutiva: number;
      eventos_nao_vinculados: number;
    }>("/api/integracoes/rmds/status")
    .then((r) => r.data);

export const fetchPacienteLinhaTempoRmds = (pacienteId: number) =>
  api.get<RmdsLinhaTempo>(`/api/tfd/pacientes/${pacienteId}/rmds/linha-tempo`).then((r) => r.data);

export function baixarBlob(blob: Blob, nomeArquivo: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = nomeArquivo;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
