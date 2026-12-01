import { useEffect, useState } from "react";
import {
  listarTiposDocumentoPaciente,
  TIPOS_DOCUMENTO_PACIENTE,
  type TipoDocumentoItem,
} from "../services/api";

/**
 * Tipos de documento do paciente a partir do endpoint oficial
 * (`/api/paciente-documentos/tipos-documento`), com fallback local instantâneo.
 */
export function useTiposDocumentoPaciente(): TipoDocumentoItem[] {
  const [tipos, setTipos] = useState<TipoDocumentoItem[]>(TIPOS_DOCUMENTO_PACIENTE);

  useEffect(() => {
    let ativo = true;
    listarTiposDocumentoPaciente()
      .then((lista) => {
        if (ativo && Array.isArray(lista) && lista.length > 0) setTipos(lista);
      })
      .catch(() => {
        /* mantém o fallback estático */
      });
    return () => {
      ativo = false;
    };
  }, []);

  return tipos;
}
