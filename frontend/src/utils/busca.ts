/** Normaliza texto para busca: remove acentos, caixa e espaços extras das pontas.
 * Uso: comparar termos digitados sem exigir que o usuário digite acentos. */
export function normalizarBusca(texto?: string | null): string {
  return String(texto ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

/** True quando o texto contém o termo ignorando acentos, caixa e espaços extras. */
export function incluiBusca(texto: string | null | undefined, termo: string): boolean {
  const t = normalizarBusca(termo);
  if (!t) return true;
  return normalizarBusca(texto).includes(t);
}
