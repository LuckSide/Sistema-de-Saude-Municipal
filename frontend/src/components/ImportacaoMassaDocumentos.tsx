import { useMemo, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, FileArchive, FileSpreadsheet, Info, RefreshCw } from "lucide-react";
import {
  importarDocumentosEmMassa,
  msgErro,
  type ImportMassaDocumentosOut,
} from "../services/api";
import { useTiposDocumentoPaciente } from "../hooks/useTiposDocumentoPaciente";
import { Button, Label, Select } from "./ui/primitives";

export default function ImportacaoMassaDocumentos() {
  const tiposDocumento = useTiposDocumentoPaciente();
  const rotuloTipo = useMemo(() => {
    const mapa = new Map(tiposDocumento.map((t) => [t.codigo, t.rotulo]));
    return (codigo: string) => mapa.get(codigo) ?? codigo;
  }, [tiposDocumento]);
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
      setErro("Selecione um arquivo .zip contendo os documentos (PDF, JPG, JPEG ou PNG).");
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
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-teal">
            Importação em massa
          </p>
          <h3 className="font-display text-lg font-bold text-sus-950">Documentos de Pacientes (PDF e imagens)</h3>
          <p className="text-xs text-ink/60">
            Pacote ZIP com PDFs/imagens e manifesto opcional, vinculado aos pacientes oficiais do e-SUS PEC.
          </p>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-sus-900/10 px-3 py-1 text-[11px] font-semibold text-sus-900">
          <FileArchive className="h-3.5 w-3.5" /> ZIP até 150 MB
        </span>
      </div>

      <div className="rounded-xl border border-teal/30 bg-teal/5 p-3 text-xs text-sus-900">
        <p className="flex items-center gap-1.5 font-semibold">
          <Info className="h-3.5 w-3.5 text-teal" />
          Como funciona
        </p>
        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-ink/75">
          <li>
            Envie um pacote <strong>.zip</strong> com PDFs, JPG, JPEG ou PNG. O cruzamento com os pacientes oficiais (PEC) é feito
            sem criar cadastros duplicados.
          </li>
          <li>
            Você pode incluir um manifesto <strong>.csv/.xlsx</strong> (colunas:{" "}
            <code>arquivo, cpf, cns, paciente_id, tipo_documento, titulo, data_documento</code>) dentro do ZIP ou
            anexado abaixo, ou nomear os arquivos com CPF/CNS/ID (ex: <code>12345678901_mamografia.pdf</code> ou{" "}
            <code>ID_123_rx.pdf</code>).
          </li>
        </ul>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label>Pacote ZIP com PDFs/imagens *</Label>
          <input
            ref={zipRef}
            type="file"
            accept=".zip,application/zip"
            onChange={(e) => {
              setArqZip(e.target.files?.[0] ?? null);
              setRes(null);
            }}
            className="block w-full cursor-pointer rounded-xl border border-sus-900/15 bg-white px-3 py-2 text-xs text-ink transition file:mr-2 file:rounded-lg file:border-0 file:bg-sus-900/10 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-sus-900 hover:border-sus-900/25"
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
            className="block w-full cursor-pointer rounded-xl border border-sus-900/15 bg-white px-3 py-2 text-xs text-ink transition file:mr-2 file:rounded-lg file:border-0 file:bg-sus-900/10 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-sus-900 hover:border-sus-900/25"
          />
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label>Tipo de documento padrão</Label>
          <Select value={tipoPadrao} onChange={(e) => setTipoPadrao(e.target.value)}>
            {tiposDocumento.map((t) => (
              <option key={t.codigo} value={t.codigo}>
                {t.rotulo}
              </option>
            ))}
          </Select>
        </div>
        <div className="flex items-end">
          <label className="flex w-full cursor-pointer items-center gap-2 rounded-xl border border-sus-900/15 bg-sand/40 px-3 py-2.5 text-xs font-medium text-sus-950">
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
        <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
          <span className="mt-0.5 h-1.5 w-1.5 shrink-0 rounded-full bg-red-500" />
          <span>{erro}</span>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <Button type="button" onClick={() => executarImportacao(simular)} disabled={busy}>
          {busy ? <RefreshCw className="h-4 w-4 animate-spin" /> : <FileArchive className="h-4 w-4" />}
          {busy ? "Processando…" : simular ? "Gerar Prévia de Validação" : "Importar e Gravar Arquivos"}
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
            Confirmar e Gravar {res.importados} arquivo(s)
          </Button>
        )}
      </div>

      {res && (
        <div className="space-y-3 rounded-2xl border border-sus-900/10 bg-white p-4 shadow-card">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sus-900/10 pb-3">
            <span className="flex items-center gap-1.5 font-display text-sm font-bold text-sus-950">
              <FileSpreadsheet className="h-4 w-4 text-teal" />
              {res.simulacao ? "Prévia de Validação (não gravado)" : "Relatório de Importação Concluída"}
            </span>
            <span className="rounded-full bg-sand px-2.5 py-1 text-[11px] font-semibold text-sus-900/70">
              {res.usou_manifesto ? "Via manifesto CSV/XLSX" : "Via padrão de nome do arquivo"}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div className="rounded-xl bg-sand/50 p-3 text-center">
              <div className="font-display text-lg font-bold text-sus-950">{res.total_pdfs_zip}</div>
              <div className="text-[11px] text-ink/60">arquivos no ZIP</div>
            </div>
            <div className="rounded-xl bg-emerald-50 p-3 text-center">
              <div className="font-display text-lg font-bold text-emerald-700">{res.importados}</div>
              <div className="text-[11px] text-emerald-800">{res.simulacao ? "Prontos" : "Importados"}</div>
            </div>
            <div className="rounded-xl bg-amber-50 p-3 text-center">
              <div className="font-display text-lg font-bold text-amber-700">{res.duplicados}</div>
              <div className="text-[11px] text-amber-800">Duplicados</div>
            </div>
            <div className="rounded-xl bg-red-50 p-3 text-center">
              <div className="font-display text-lg font-bold text-red-700">{res.pendentes_ou_erros}</div>
              <div className="text-[11px] text-red-800">Pendências / Erros</div>
            </div>
          </div>

          {res.itens.length === 0 ? (
            <div className="rounded-xl border border-dashed border-sus-900/20 bg-sand/20 p-6 text-center text-xs text-ink/60">
              Nenhum arquivo foi processado neste pacote.
            </div>
          ) : (
            <div className="max-h-72 overflow-auto rounded-xl border border-sus-900/10">
              <table className="w-full min-w-[640px] text-left text-xs">
                <thead className="sticky top-0 bg-sand text-[11px] font-semibold uppercase tracking-wide text-sus-900/60">
                  <tr>
                    <th className="px-3 py-2">Arquivo</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2">Paciente</th>
                    <th className="px-3 py-2">Tipo</th>
                    <th className="px-3 py-2">Detalhe</th>
                  </tr>
                </thead>
                <tbody>
                  {res.itens.map((it, idx) => (
                    <tr
                      key={`${it.arquivo}-${idx}`}
                      className="border-b border-sus-900/5 last:border-0 hover:bg-sand/20"
                    >
                      <td className="px-3 py-2 font-mono text-[11px] text-sus-950">{it.arquivo}</td>
                      <td className="px-3 py-2">
                        {it.status === "ok" && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                            <CheckCircle2 className="h-3 w-3" /> OK
                          </span>
                        )}
                        {it.status === "duplicado" && (
                          <span className="inline-flex rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800">
                            Duplicado
                          </span>
                        )}
                        {it.status === "erro" && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2 py-0.5 text-[10px] font-bold text-red-800">
                            <AlertTriangle className="h-3 w-3" /> Erro
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2">{it.paciente_nome || "—"}</td>
                      <td className="px-3 py-2">
                        <span className="inline-flex rounded-full bg-sus-900/10 px-2 py-0.5 text-[10px] font-semibold text-sus-900">
                          {rotuloTipo(it.tipo_documento)}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-ink/70">{it.motivo}</td>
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
