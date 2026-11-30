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

/** Bloqueio visual consistente para enfermagem. */
export function bloqueadoParaEnfermagem(
  restringe: boolean | undefined,
  exame?: string | null,
  codigoProcedimento?: string | null,
  tipoFila?: string | null,
): boolean {
  return Boolean(restringe) && isUltrassomObstetricoMorfologico(exame, codigoProcedimento, tipoFila);
}
