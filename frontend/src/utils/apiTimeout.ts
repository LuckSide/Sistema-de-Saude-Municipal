/** Timeout padrão das requisições da API (30s).
 *
 * Sem teto, uma requisição perdida com a aba congelada em segundo plano
 * nunca retornava: a tela ficava em "carregando" para sempre e só voltava
 * recarregando a página. */
export const API_TIMEOUT_MS = 30000;

/** Uploads (FormData) podem ser lentos e ficam sem teto, salvo quando o
 * chamador definiu um timeout próprio diferente do padrão. */
export function timeoutParaRequisicao(data: unknown, timeoutAtual?: number): number {
  const padrao = !timeoutAtual || timeoutAtual === API_TIMEOUT_MS;
  if (padrao && typeof FormData !== "undefined" && data instanceof FormData) {
    return 0;
  }
  return timeoutAtual ?? API_TIMEOUT_MS;
}
