import { useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, FileArchive, FileSpreadsheet, RefreshCw } from "lucide-react";
import {
  importarDocumentosEmMassa,
  msgErro,
  TIPOS_DOCUMENTO_PACIENTE,
  type ImportMassaDocumentosOut,
} from "../services/api";
import { Button, Label, Select } from "./ui/primitives";

export default function ImportacaoMassaDocumentos() {
  const [arqZip, setArqZip] = useState<File | null>(null);
  const [arqManifesto, setArqManifesto] = useState<File | null>(null);
  const [tipoPadrao, setTipoPadrao] = useState("OUTROS");
  const [simular, setSimular] = useState(true);
  const [busy, setBusy] = useState(false);
  const [erro, setErro] = useState("");
  const [res, setRes] = useState<ImportMassaDocumentosOut | null>(null);
  const zipRef = useRef<HTMLInputElement>(null);
  const manRef = useRef<HTMLInputElement>(null);

  async function executarImportacao(modoSimulacao: boolean) {
    setErro("");
    if (!arqZip) {
      setErro("Selecione um arquivo .zip contendo os documentos PDF.");
      return;
    }
    const fd = new FormData();
    fd.append("arquivo_zip", arqZip);
    if (arqManifesto) fd.append("manifesto", arqManifesto);
    fd.append("tipo_documento_padrao", tipoPadrao);
    fd.append("simular", String(modoSimulacao));

    setBusy(true);
    try {
      const out = await importarDocumentosEmMassa(fd);
      setRes(out);
    } catch (err) {
      setErro(msgErro(err, "Erro ao processar importação em massa de documentos."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-teal/30 bg-teal/5 p-3 text-xs text-sus-900">
        <p className="font-semibold">Como funciona a Importação em Massa de Documentos PDF:</p>
        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-ink/75">
          <li>
            Envie um pacote <strong>.zip</strong> com os PDFs. O cruzamento com os pacientes oficiais (PEC) é feito
            sem criar cadastros duplicados.
          </li>
          <li>
            Você pode incluir um manifesto <strong>.csv/.xlsx</strong> (colunas:{" "}
            <code>arquivo, cpf, cns, paciente_id, tipo_documento, titulo, data_documento</code>) dentro do ZIP ou
            anexado abaixo, ou nomear os PDFs com CPF/CNS/ID (ex: <code>12345678901_mamografia.pdf</code> ou{" "}
            <code>ID_123_rx.pdf</code>).
          </li>
        </ul>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label>Pacote ZIP com PDFs *</Label>
          <input
            ref={zipRef}
            type="file"
            accept=".zip,application/zip"
            onChange={(e) => {
              setArqZip(e.target.files?.[0] ?? null);
              setRes(null);
            }}
            className="block w-full rounded-xl border border-sus-900/15 bg-white px-3 py-2 text-xs text-ink file:mr-2 file:rounded-lg file:border-0 file:bg-sus-900/10 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-sus-900"
          />
        </div>
        <div>
          <Label>Manifesto CSV/XLSX (opcional)</Label>
          <input
            ref={manRef}
            type="file"
            accept=".csv,.xlsx"
            onChange={(e) => {
              setArqManifesto(e.target.files?.[0] ?? null);
              setRes(null);
            }}
            className="block w-full rounded-xl border border-sus-900/15 bg-white px-3 py-2 text-xs text-ink file:mr-2 file:rounded-lg file:border-0 file:bg-sus-900/10 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-sus-900"
          />
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label>Tipo de documento padrão</Label>
          <Select value={tipoPadrao} onChange={(e) => setTipoPadrao(e.target.value)}>
            {TIPOS_DOCUMENTO_PACIENTE.map((t) => (
              <option key={t.codigo} value={t.codigo}>
                {t.rotulo}
              </option>
            ))}
          </Select>
        </div>
        <div className="flex items-end">
          <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-sus-900/15 bg-sand/40 px-3 py-2 text-xs font-medium text-sus-950">
            <input
              type="checkbox"
              checked={simular}
              onChange={(e) => setSimular(e.target.checked)}
              className="h-4 w-4 accent-sus-900"
            />
            Modo prévia (validar sem gravar no banco)
          </label>
        </div>
      </div>

      {erro && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
          {erro}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <Button type="button" onClick={() => executarImportacao(simular)} disabled={busy}>
          {busy ? <RefreshCw className="h-4 w-4 animate-spin" /> : <FileArchive className="h-4 w-4" />}
          {busy ? "Processando…" : simular ? "Gerar Prévia de Validação" : "Importar e Gravar PDFs"}
        </Button>
        {res && res.simulacao && res.importados > 0 && (
          <Button
            type="button"
            variant="outline"
            onClick={() => executarImportacao(false)}
            disabled={busy}
            className="border-emerald-600 text-emerald-700 hover:bg-emerald-50"
          >
            <CheckCircle2 className="h-4 w-4" />
            Confirmar e Gravar {res.importados} PDF(s)
          </Button>
        )}
      </div>

      {res && (
        <div className="space-y-3 rounded-xl border border-sus-900/15 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-sm font-bold text-sus-950">
              <FileSpreadsheet className="h-4 w-4 text-teal" />
              {res.simulacao ? "Prévia de Validação (não gravado)" : "Relatório de Importação Concluída"}
            </span>
            <span className="text-xs text-ink/60">
              {res.usou_manifesto ? "Via manifesto CSV/XLSX" : "Via padrão de nome do arquivo"}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div className="rounded-lg bg-sand/50 p-2 text-center">
              <div className="text-lg font-bold text-sus-950">{res.total_pdfs_zip}</div>
              <div className="text-[11px] text-ink/60">PDFs no ZIP</div>
            </div>
            <div className="rounded-lg bg-emerald-50 p-2 text-center">
              <div className="text-lg font-bold text-emerald-700">{res.importados}</div>
              <div className="text-[11px] text-emerald-800">{res.simulacao ? "Prontos" : "Importados"}</div>
            </div>
            <div className="rounded-lg bg-amber-50 p-2 text-center">
              <div className="text-lg font-bold text-amber-700">{res.duplicados}</div>
              <div className="text-[11px] text-amber-800">Duplicados</div>
            </div>
            <div className="rounded-lg bg-red-50 p-2 text-center">
              <div className="text-lg font-bold text-red-700">{res.pendentes_ou_erros}</div>
              <div className="text-[11px] text-red-800">Pendências / Erros</div>
            </div>
          </div>

          {res.itens.length > 0 && (
            <div className="max-h-64 overflow-y-auto rounded-lg border border-sus-900/10">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-sand text-[11px] font-semibold text-sus-950">
                  <tr>
                    <th className="px-2.5 py-1.5">Arquivo</th>
                    <th className="px-2.5 py-1.5">Status</th>
                    <th className="px-2.5 py-1.5">Paciente</th>
                    <th className="px-2.5 py-1.5">Tipo</th>
                    <th className="px-2.5 py-1.5">Detalhe</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-sus-900/10">
                  {res.itens.map((it, idx) => (
                    <tr key={`${it.arquivo}-${idx}`}>
                      <td className="px-2.5 py-1.5 font-mono text-[11px]">{it.arquivo}</td>
                      <td className="px-2.5 py-1.5">
                        {it.status === "ok" && (
                          <span className="inline-flex items-center gap-1 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-bold text-emerald-800">
                            <CheckCircle2 className="h-3 w-3" /> OK
                          </span>
                        )}
                        {it.status === "duplicado" && (
                          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800">
                            Duplicado
                          </span>
                        )}
                        {it.status === "erro" && (
                          <span className="inline-flex items-center gap-1 rounded bg-red-100 px-1.5 py-0.5 text-[10px] font-bold text-red-800">
                            <AlertTriangle className="h-3 w-3" /> Erro
                          </span>
                        )}
                      </td>
                      <td className="px-2.5 py-1.5">{it.paciente_nome || "—"}</td>
                      <td className="px-2.5 py-1.5">{it.tipo_documento}</td>
                      <td className="px-2.5 py-1.5 text-ink/70">{it.motivo}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
