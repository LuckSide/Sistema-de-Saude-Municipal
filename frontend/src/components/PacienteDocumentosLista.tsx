import { useCallback, useEffect, useMemo, useState } from "react";
import { Download, Eye, FileText, FlaskConical, RefreshCw, Search, Trash2 } from "lucide-react";
import {
  abrirDocumentoPacienteAutenticado,
  excluirDocumentoPaciente,
  listarDocumentosPaciente,
  msgErro,
  type PacienteDocumentoItem,
} from "../services/api";
import { useTiposDocumentoPaciente } from "../hooks/useTiposDocumentoPaciente";
import { Button, Input, Label, Select } from "./ui/primitives";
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
  const tiposDocumento = useTiposDocumentoPaciente();
  const [tipoFiltro, setTipoFiltro] = useState("");
  const [busca, setBusca] = useState("");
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

  const itensVisiveis = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    if (!termo) return itens;
    return itens.filter((item) =>
      [item.titulo, item.descricao, item.nome_arquivo, item.tipo_documento_label, item.criado_por_nome]
        .filter(Boolean)
        .some((valor) => String(valor).toLowerCase().includes(termo))
    );
  }, [itens, busca]);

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
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-sus-900/10 text-sus-900">
            <FileText className="h-4 w-4" />
          </span>
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-teal">
              Documentos do prontuário
            </p>
            <p className="font-display text-sm font-bold text-sus-950">
              {carregando
                ? "Carregando anexos…"
                : busca.trim()
                  ? `${itensVisiveis.length} de ${itens.length} documento${itens.length === 1 ? "" : "s"}`
                  : `${itens.length} documento${itens.length === 1 ? "" : "s"}`}
            </p>
          </div>
        </div>
        <Button type="button" variant="outline" size="sm" onClick={carregar} disabled={carregando}>
          <RefreshCw className={`h-3.5 w-3.5 ${carregando ? "animate-spin" : ""}`} />
          Atualizar
        </Button>
      </div>

      <div className="grid gap-3 rounded-xl border border-sus-900/10 bg-sand/30 p-3 sm:grid-cols-2">
        <div>
          <Label>Buscar documento</Label>
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/40" />
            <Input
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              placeholder="Título, arquivo, descrição ou responsável…"
              className="pl-9"
            />
          </div>
        </div>
        <div>
          <Label>Filtrar por tipo de documento</Label>
          <Select value={tipoFiltro} onChange={(e) => setTipoFiltro(e.target.value)}>
            <option value="">Todos os documentos (incluindo Laboratório)</option>
            {tiposDocumento.map((t) => (
              <option key={t.codigo} value={t.codigo}>
                {t.rotulo}
              </option>
            ))}
          </Select>
        </div>
        {(tipoFiltro || busca) && (
          <div className="flex items-center sm:col-span-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                setTipoFiltro("");
                setBusca("");
              }}
            >
              Limpar busca e filtro
            </Button>
          </div>
        )}
      </div>

      {erro && (
        <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
          <span className="mt-0.5 h-1.5 w-1.5 shrink-0 rounded-full bg-red-500" />
          <span>{erro}</span>
        </div>
      )}

      {carregando ? (
        <div className="rounded-xl border border-sus-900/10 bg-white p-6 text-center text-sm text-ink/60">
          Carregando documentos do paciente…
        </div>
      ) : itens.length === 0 ? (
        <div className="rounded-xl border border-dashed border-sus-900/20 bg-sand/20 p-8 text-center">
          <FileText className="mx-auto h-8 w-8 text-sus-900/25" />
          <p className="mt-2 text-sm font-semibold text-sus-950">
            {tipoFiltro ? "Nenhum documento para este filtro" : "Nenhum documento anexado"}
          </p>
          <p className="mt-1 text-xs text-ink/60">
            {tipoFiltro
              ? "Ajuste o tipo de documento ou limpe o filtro para ver todos os anexos."
              : "Os documentos anexados ao prontuário e os laudos do laboratório aparecerão aqui."}
          </p>
        </div>
      ) : itensVisiveis.length === 0 ? (
        <div className="rounded-xl border border-dashed border-sus-900/20 bg-sand/20 p-8 text-center">
          <Search className="mx-auto h-8 w-8 text-sus-900/25" />
          <p className="mt-2 text-sm font-semibold text-sus-950">Nenhum documento encontrado</p>
          <p className="mt-1 text-xs text-ink/60">Revise a busca ou limpe os filtros aplicados.</p>
        </div>
      ) : (
        <>
          {/* Desktop: tabela */}
          <div className="hidden overflow-x-auto rounded-xl border border-sus-900/10 md:block">
            <table className="w-full min-w-[680px] text-left text-xs">
              <thead className="bg-sand text-[11px] font-semibold uppercase tracking-wide text-sus-900/60">
                <tr>
                  <th className="px-3 py-2.5">Documento</th>
                  <th className="px-3 py-2.5">Tipo</th>
                  <th className="px-3 py-2.5">Data</th>
                  <th className="px-3 py-2.5">Tamanho</th>
                  <th className="px-3 py-2.5">Origem / Envio</th>
                  <th className="px-3 py-2.5 text-right">Ações</th>
                </tr>
              </thead>
              <tbody>
                {itensVisiveis.map((item) => {
                  const ehLab = item.fonte === "laboratorio";
                  return (
                    <tr
                      key={item.id}
                      className="border-b border-sus-900/5 transition last:border-0 hover:bg-sand/30"
                    >
                      <td className="px-3 py-3">
                        <div className="flex items-start gap-2.5">
                          <div
                            className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${
                              ehLab ? "bg-indigo-50 text-indigo-700" : "bg-teal/10 text-teal"
                            }`}
                          >
                            {ehLab ? <FlaskConical className="h-4 w-4" /> : <FileText className="h-4 w-4" />}
                          </div>
                          <div className="min-w-0">
                            <p className="truncate text-sm font-semibold text-sus-950" title={item.titulo}>
                              {item.titulo}
                            </p>
                            {item.descricao && (
                              <p className="mt-0.5 line-clamp-1 text-[11px] text-ink/60">{item.descricao}</p>
                            )}
                            <p className="mt-0.5 truncate font-mono text-[10px] text-ink/45" title={item.nome_arquivo}>
                              {item.nome_arquivo}
                            </p>
                          </div>
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex flex-col items-start gap-1">
                          <span
                            className={`inline-flex rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                              ehLab ? "bg-indigo-100 text-indigo-800" : "bg-sus-900/10 text-sus-900"
                            }`}
                          >
                            {item.tipo_documento_label}
                          </span>
                          {ehLab && (
                            <span className="inline-flex rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                              Laudo Laboratório
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-3 py-3 text-ink/70">
                        {formatarDataBr(item.data_documento || item.criado_em)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-3 text-ink/70">{formatarBytes(item.tamanho_bytes)}</td>
                      <td className="px-3 py-3">
                        <p className="text-ink/70">{item.criado_por_nome || "—"}</p>
                        <p className="text-[10px] uppercase tracking-wide text-ink/45">
                          {ehLab ? "Laboratório" : "Anexo manual"}
                        </p>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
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
                              className="rounded-lg p-2 text-red-600 transition hover:bg-red-50"
                              title="Remover documento"
                              aria-label="Remover documento"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Mobile: cards */}
          <div className="space-y-2 md:hidden">
            {itensVisiveis.map((item) => {
              const ehLab = item.fonte === "laboratorio";
              return (
                <div
                  key={item.id}
                  className="rounded-xl border border-sus-900/10 bg-white p-3 transition hover:border-teal/40"
                >
                  <div className="flex items-start gap-3">
                    <div
                      className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${
                        ehLab ? "bg-indigo-50 text-indigo-700" : "bg-teal/10 text-teal"
                      }`}
                    >
                      {ehLab ? <FlaskConical className="h-4 w-4" /> : <FileText className="h-4 w-4" />}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-sus-950">{item.titulo}</p>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                            ehLab ? "bg-indigo-100 text-indigo-800" : "bg-sus-900/10 text-sus-900"
                          }`}
                        >
                          {item.tipo_documento_label}
                        </span>
                        {ehLab && (
                          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800">
                            Laudo Laboratório
                          </span>
                        )}
                      </div>
                      {item.descricao && <p className="mt-1 text-xs text-ink/70">{item.descricao}</p>}
                      <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-ink/55">
                        <span>{formatarDataBr(item.data_documento || item.criado_em)}</span>
                        <span>{formatarBytes(item.tamanho_bytes)}</span>
                        {item.criado_por_nome && <span>Por: {item.criado_por_nome}</span>}
                      </div>
                    </div>
                  </div>
                  <div className="mt-3 flex items-center justify-end gap-1.5 border-t border-sus-900/5 pt-2">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => handleAbrir(item)}
                      disabled={abrindoId === item.id}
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
                        className="rounded-lg p-2 text-red-600 transition hover:bg-red-50"
                        title="Remover documento"
                        aria-label="Remover documento"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
