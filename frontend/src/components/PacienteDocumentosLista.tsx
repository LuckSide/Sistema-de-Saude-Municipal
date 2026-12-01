import { useCallback, useEffect, useState } from "react";
import { Download, Eye, FileText, FlaskConical, RefreshCw, Trash2 } from "lucide-react";
import {
  abrirDocumentoPacienteAutenticado,
  excluirDocumentoPaciente,
  listarDocumentosPaciente,
  msgErro,
  TIPOS_DOCUMENTO_PACIENTE,
  type PacienteDocumentoItem,
} from "../services/api";
import { Button, Label, Select } from "./ui/primitives";
import { useConfirm } from "./ConfirmDialog";

function formatarBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatarDataBr(iso?: string | null): string {
  if (!iso) return "—";
  const base = iso.slice(0, 10);
  if (/^\d{4}-\d{2}-\d{2}$/.test(base)) {
    return base.split("-").reverse().join("/");
  }
  return iso;
}

interface PacienteDocumentosListaProps {
  pacienteId: number;
  podeExcluir?: boolean;
  refreshKey?: number;
}

export default function PacienteDocumentosLista({
  pacienteId,
  podeExcluir = false,
  refreshKey = 0,
}: PacienteDocumentosListaProps) {
  const { confirmar } = useConfirm();
  const [tipoFiltro, setTipoFiltro] = useState("");
  const [itens, setItens] = useState<PacienteDocumentoItem[]>([]);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");
  const [abrindoId, setAbrindoId] = useState<string | null>(null);

  const carregar = useCallback(async () => {
    if (!pacienteId) return;
    setCarregando(true);
    setErro("");
    try {
      const resp = await listarDocumentosPaciente(pacienteId, tipoFiltro || undefined);
      setItens(resp.itens ?? []);
    } catch (err) {
      setErro(msgErro(err, "Erro ao carregar documentos do paciente."));
      setItens([]);
    } finally {
      setCarregando(false);
    }
  }, [pacienteId, tipoFiltro]);

  useEffect(() => {
    carregar();
  }, [carregar, refreshKey]);

  async function handleAbrir(item: PacienteDocumentoItem) {
    setAbrindoId(item.id);
    setErro("");
    try {
      await abrirDocumentoPacienteAutenticado(item.download_url, item.nome_arquivo);
    } catch (err) {
      setErro(msgErro(err, "Não foi possível abrir o PDF."));
    } finally {
      setAbrindoId(null);
    }
  }

  async function handleExcluir(item: PacienteDocumentoItem) {
    if (item.fonte !== "documento") return;
    const ok = await confirmar({
      titulo: "Remover documento?",
      descricao: `Deseja remover o documento "${item.titulo}" do prontuário do paciente?`,
      textoConfirmar: "Remover",
      variante: "danger",
    });
    if (!ok) return;
    try {
      await excluirDocumentoPaciente(item.id_registro);
      carregar();
    } catch (err) {
      setErro(msgErro(err, "Erro ao remover documento."));
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3 rounded-xl border border-sus-900/10 bg-sand/30 p-3">
        <div className="min-w-[220px] flex-1">
          <Label>Filtrar por tipo de documento</Label>
          <Select value={tipoFiltro} onChange={(e) => setTipoFiltro(e.target.value)}>
            <option value="">Todos os documentos (incluindo Laboratório)</option>
            {TIPOS_DOCUMENTO_PACIENTE.map((t) => (
              <option key={t.codigo} value={t.codigo}>
                {t.rotulo}
              </option>
            ))}
          </Select>
        </div>
        <Button type="button" variant="outline" onClick={carregar} disabled={carregando}>
          <RefreshCw className={`h-4 w-4 ${carregando ? "animate-spin" : ""}`} />
          Atualizar
        </Button>
      </div>

      {erro && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
          {erro}
        </div>
      )}

      {carregando ? (
        <div className="rounded-xl border border-sus-900/10 bg-white p-6 text-center text-sm text-ink/60">
          Carregando documentos do paciente…
        </div>
      ) : itens.length === 0 ? (
        <div className="rounded-xl border border-dashed border-sus-900/20 bg-sand/20 p-6 text-center text-sm text-ink/60">
          Nenhum documento encontrado para este filtro.
        </div>
      ) : (
        <div className="space-y-2">
          {itens.map((item) => {
            const ehLab = item.fonte === "laboratorio";
            return (
              <div
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-sus-900/10 bg-white p-3 transition hover:border-teal/40"
              >
                <div className="flex min-w-0 flex-1 items-start gap-3">
                  <div
                    className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${
                      ehLab ? "bg-indigo-50 text-indigo-700" : "bg-teal/10 text-teal"
                    }`}
                  >
                    {ehLab ? <FlaskConical className="h-4 w-4" /> : <FileText className="h-4 w-4" />}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-sm font-semibold text-sus-950">{item.titulo}</span>
                      <span
                        className={`rounded-md px-2 py-0.5 text-[11px] font-semibold ${
                          ehLab ? "bg-indigo-100 text-indigo-800" : "bg-sus-900/10 text-sus-900"
                        }`}
                      >
                        {item.tipo_documento_label}
                      </span>
                      {ehLab && (
                        <span className="rounded-md bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
                          Laudo Laboratório
                        </span>
                      )}
                    </div>
                    {item.descricao && <p className="mt-0.5 text-xs text-ink/70">{item.descricao}</p>}
                    <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-ink/55">
                      <span>Arquivo: {item.nome_arquivo}</span>
                      <span>Tamanho: {formatarBytes(item.tamanho_bytes)}</span>
                      <span>Data doc.: {formatarDataBr(item.data_documento || item.criado_em)}</span>
                      {item.criado_por_nome && <span>Por: {item.criado_por_nome}</span>}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => handleAbrir(item)}
                    disabled={abrindoId === item.id}
                    title="Visualizar / Baixar PDF"
                  >
                    {abrindoId === item.id ? (
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Eye className="h-3.5 w-3.5" />
                    )}
                    <Download className="h-3.5 w-3.5" />
                    PDF
                  </Button>
                  {podeExcluir && !ehLab && (
                    <button
                      type="button"
                      onClick={() => handleExcluir(item)}
                      className="rounded-lg p-2 text-red-600 hover:bg-red-50"
                      title="Remover documento"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
