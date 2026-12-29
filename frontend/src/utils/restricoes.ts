/** Restrições de seleção por perfil profissional, espelhando o backend. */

const CODIGOS_ULTRASSOM_OBSTETRICO = new Set([
  "0205010059", // Doppler obstétrico
  "0205020143", // Ultrassonografia obstétrica
  "0205020151", // Ultrassonografia obstétrica com Doppler
]);

function normalizar(texto: string): string {
  return (texto || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

export function isUltrassomObstetricoMorfologico(
  exame?: string | null,
  codigoProcedimento?: string | null,
  tipoFila?: string | null,
): boolean {
  const codigo = (codigoProcedimento || "").replace(/\D/g, "");
  if (CODIGOS_ULTRASSOM_OBSTETRICO.has(codigo)) return true;

  const texto = normalizar(`${exame || ""} ${tipoFila || ""}`);
  if (!texto.trim()) return false;

  const temUltrassom = ["ultrassom", "ultrassonografia", "ultra-som", "ecografia", "usg", "doppler"].some(
    (termo) => texto.includes(termo),
  );
  if (!temUltrassom) return false;

  const temObstetrico = ["obstetric", "obstetríc", "morfológic", "morfologic", "gestacional", "gestac"].some(
    (termo) => texto.includes(termo),
  );
  if (!temAlvo(texto)) return false;
  return temObstetrico;
}

function temAlvo(texto: string): boolean {
  return !texto.includes("nao obstetric") && !texto.includes("não obstétrica");
}

export type FilaRegraCbo = {
  nome?: string | null;
  codigo?: string | null;
  sinonimos?: string | null;
  cbos_permitidos?: string | null;
  cbos_detalhes?: Array<{ cbo?: string | null; descricao?: string | null }> | null;
};

function normalizarCbo(cbo?: string | null): string {
  return (cbo || "").replace(/\D/g, "");
}

function normalizarNomeFila(texto?: string | null): string {
  return normalizar(texto || "").trim().toUpperCase();
}

function extrairCbosDaFila(fila?: FilaRegraCbo | null): string[] {
  if (!fila) return [];
  const encontrados = new Set<string>();
  const adicionar = (valor: unknown) => {
    const limpo = normalizarCbo(typeof valor === "string" || typeof valor === "number" ? String(valor) : "");
    if (limpo) encontrados.add(limpo);
  };
  for (const detalhe of fila.cbos_detalhes || []) adicionar(detalhe?.cbo);

  const raw = (fila.cbos_permitidos || "").trim();
  if (raw) {
    if (raw.startsWith("[") && raw.endsWith("]")) {
      try {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) {
          for (const item of parsed) {
            if (item && typeof item === "object") {
              const obj = item as { cbo?: unknown; codigo?: unknown };
              adicionar(obj.cbo ?? obj.codigo);
            } else {
              adicionar(item);
            }
          }
          return Array.from(encontrados);
        }
      } catch {
        // fallback CSV abaixo
      }
    }
    for (const parte of raw.replace(/;/g, ",").split(",")) adicionar(parte);
  }
  return Array.from(encontrados);
}

function cboLiberadoNaFila(fila: FilaRegraCbo | null | undefined, cbo?: string | null): boolean {
  const alvo = normalizarCbo(cbo);
  if (!alvo) return false;
  return extrairCbosDaFila(fila).some(
    (permitido) =>
      permitido === alvo || (permitido.length >= 4 && alvo.startsWith(permitido)),
  );
}

function filaCorrespondeNome(fila: FilaRegraCbo, nomeFila?: string | null): boolean {
  const alvo = normalizarNomeFila(nomeFila);
  if (!alvo) return false;
  const candidatos = [fila.nome, fila.codigo, ...((fila.sinonimos || "").split(/[,;]/))]
    .map((c) => normalizarNomeFila(c))
    .filter(Boolean);
  return candidatos.some((c) => c === alvo);
}

/** Espelha o backend: o CBO liberado em `cbos_permitidos` do tipo de fila pode requisitar/lançar. */
export function cboLiberadoPorFila(
  tiposFila: FilaRegraCbo[] | undefined,
  nomeFila: string | null | undefined,
  cbo: string | null | undefined,
): boolean {
  if (!tiposFila?.length || !nomeFila || !cbo) return false;
  return tiposFila.some(
    (tf) => filaCorrespondeNome(tf, nomeFila) && cboLiberadoNaFila(tf, cbo),
  );
}

/** Bloqueio visual consistente para enfermagem. */
export function bloqueadoParaEnfermagem(
  restringe: boolean | undefined,
  exame?: string | null,
  codigoProcedimento?: string | null,
  tipoFila?: string | null,
  liberadoNaFila = false,
): boolean {
  if (!restringe || liberadoNaFila) return false;
  return isUltrassomObstetricoMorfologico(exame, codigoProcedimento, tipoFila);
}
