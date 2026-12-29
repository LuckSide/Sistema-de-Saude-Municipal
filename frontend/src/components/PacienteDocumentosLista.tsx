import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Download,
  Eye,
  FileImage,
  FileText,
  FlaskConical,
  RefreshCw,
  Search,
  Trash2,
} from "lucide-react";
import {
  abrirDocumentoPacienteAutenticado,
  excluirDocumentoPaciente,
  excluirGrupoDocumentos,
  listarDocumentosPaciente,
  msgErro,
  type PacienteDocumentoItem,
} from "../services/api";
import { useTiposDocumentoPaciente } from "../hooks/useTiposDocumentoPaciente";
import { Button, Input, Label, Select } from "./ui/primitives";
import { useConfirm } from "./ConfirmDialog";
import { normalizarBusca } from "../utils/busca";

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

interface LancamentoDocumentos {
  chave: string;
  grupoId: string | null;
  titulo: string;
  descricao: string;
  tipoLabel: string;
  fonte: "documento" | "laboratorio";
  dataReferencia: string;
  criadoPor: string;
  tamanhoTotal: number;
  itens: PacienteDocumentoItem[];
}

/** Agrupa os arquivos do mesmo lançamento; documentos antigos viram lançamentos de 1 arquivo. */
function montarLancamentos(itens: PacienteDocumentoItem[]): LancamentoDocumentos[] {
  const mapa = new Map<string, PacienteDocumentoItem[]>();
  itens.forEach((item) => {
    const chave = item.grupo_id ? `g:${item.grupo_id}` : `i:${item.id}`;
    const lista = mapa.get(chave);
    if (lista) lista.push(item);
    else mapa.set(chave, [item]);
  });

  const grupos = Array.from(mapa.entries()).map(([chave, lista]) => {
    const ordenados = [...lista].sort(
      (a, b) => (a.id_registro || 0) - (b.id_registro || 0)
    );
    const primeiro = ordenados[0];
    const dataReferencia = ordenados.reduce((maior, item) => {
      const valor = item.data_documento || item.criado_em || "";
      return valor > maior ? valor : maior;
    }, "");
    return {
      chave,
      grupoId: primeiro.grupo_id,
      titulo: primeiro.titulo || primeiro.nome_arquivo,
      descricao: primeiro.descricao,
      tipoLabel: primeiro.tipo_documento_label,
      fonte: primeiro.fonte,
      dataReferencia,
      criadoPor: primeiro.criado_por_nome,
      tamanhoTotal: ordenados.reduce((soma, item) => soma + (item.tamanho_bytes || 0), 0),
      itens: ordenados,
    };
  });

  grupos.sort((a, b) => b.dataReferencia.localeCompare(a.dataReferencia));
  return grupos;
}

interface PacienteDocumentosListaProps {
  pacienteId: number;
  podeExcluir?: boolean;
  refreshKey?: number;
  /** Lançamento recém-anexado que deve aparecer aberto na listagem. */
  expandirGrupoId?: string | null;
}

export default function PacienteDocumentosLista({
  pacienteId,
  podeExcluir = false,
  refreshKey = 0,
  expandirGrupoId = null,
}: PacienteDocumentosListaProps) {
  const { confirmar } = useConfirm();
  const tiposDocumento = useTiposDocumentoPaciente();
  const [tipoFiltro, setTipoFiltro] = useState("");
  const [busca, setBusca] = useState("");
  const [itens, setItens] = useState<PacienteDocumentoItem[]>([]);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");
  const [abrindoId, setAbrindoId] = useState<string | null>(null);
  const [abertos, setAbertos] = useState<Record<string, boolean>>({});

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

  useEffect(() => {
    if (!expandirGrupoId) return;
    setAbertos((prev) => ({ ...prev, [`g:${expandirGrupoId}`]: true }));
  }, [expandirGrupoId]);

  const lancamentos = useMemo(() => montarLancamentos(itens), [itens]);

  const lancamentosVisiveis = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    if (!termo) return lancamentos;
    return lancamentos.filter((grupo) =>
      [
        grupo.titulo,
        grupo.descricao,
        grupo.tipoLabel,
        grupo.criadoPor,
        ...grupo.itens.flatMap((item) => [
          item.titulo,
          item.descricao,
          item.nome_arquivo,
          item.tipo_documento_label,
          item.criado_por_nome,
        ]),
      ]
        .filter(Boolean)
        .some((valor) => normalizarBusca(valor).includes(normalizarBusca(termo)))
    );
  }, [lancamentos, busca]);

  const totalPdfsVisiveis = lancamentosVisiveis.reduce(
    (soma, grupo) => soma + grupo.itens.length,
    0
  );

  function estaAberto(grupo: LancamentoDocumentos): boolean {
    return abertos[grupo.chave] ?? grupo.itens.length === 1;
  }

  function alternar(grupo: LancamentoDocumentos) {
    setAbertos((prev) => {
      const atual = prev[grupo.chave] ?? grupo.itens.length === 1;
      return { ...prev, [grupo.chave]: !atual };
    });
  }

  async function handleAbrir(item: PacienteDocumentoItem) {
    setAbrindoId(item.id);
    setErro("");
    try {
      await abrirDocumentoPacienteAutenticado(item.download_url, item.nome_arquivo, item.mime_type);
    } catch (err) {
      setErro(msgErro(err, "Não foi possível abrir o documento."));
    } finally {
      setAbrindoId(null);
    }
  }

  async function handleExcluir(item: PacienteDocumentoItem) {
    if (item.fonte !== "documento") return;
    const ok = await confirmar({
      titulo: "Remover documento?",
      descricao: `Deseja remover o arquivo "${item.nome_arquivo}" deste lançamento?`,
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

  async function handleExcluirLancamento(grupo: LancamentoDocumentos) {
    if (!grupo.grupoId) return;
    const ok = await confirmar({
      titulo: "Excluir lançamento inteiro?",
      descricao: `Deseja remover o lançamento "${grupo.titulo}" e seus ${grupo.itens.length} arquivo(s) do prontuário do paciente?`,
      textoConfirmar: "Excluir lançamento",
      variante: "danger",
    });
    if (!ok) return;
    try {
      await excluirGrupoDocumentos(grupo.grupoId);
      carregar();
    } catch (err) {
      setErro(msgErro(err, "Erro ao excluir o lançamento."));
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
                  ? `${lancamentosVisiveis.length} de ${lancamentos.length} lançamento${
                      lancamentos.length === 1 ? "" : "s"
                    } · ${totalPdfsVisiveis} arquivo${totalPdfsVisiveis === 1 ? "" : "s"}`
                  : `${lancamentos.length} lançamento${
                      lancamentos.length === 1 ? "" : "s"
                    } · ${itens.length} arquivo${itens.length === 1 ? "" : "s"}`}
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
      ) : lancamentosVisiveis.length === 0 ? (
        <div className="rounded-xl border border-dashed border-sus-900/20 bg-sand/20 p-8 text-center">
          <Search className="mx-auto h-8 w-8 text-sus-900/25" />
          <p className="mt-2 text-sm font-semibold text-sus-950">Nenhum documento encontrado</p>
          <p className="mt-1 text-xs text-ink/60">Revise a busca ou limpe os filtros aplicados.</p>
        </div>
      ) : (
        <div className="space-y-2">
          {lancamentosVisiveis.map((grupo) => {
            const ehLab = grupo.fonte === "laboratorio";
            const aberto = estaAberto(grupo);
            return (
              <div
                key={grupo.chave}
                className="overflow-hidden rounded-xl border border-sus-900/10 bg-white transition hover:border-teal/30"
              >
                <button
                  type="button"
                  onClick={() => alternar(grupo)}
                  aria-expanded={aberto}
                  className="flex w-full items-start gap-3 p-3 text-left transition hover:bg-sand/30"
                >
                  <span
                    className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${
                      ehLab ? "bg-indigo-50 text-indigo-700" : "bg-teal/10 text-teal"
                    }`}
                  >
                    {ehLab ? (
                      <FlaskConical className="h-4 w-4" />
                    ) : (
                      <FileText className="h-4 w-4" />
                    )}
                  </span>

                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-center gap-2">
                      <span
                        className="truncate text-sm font-semibold text-sus-950"
                        title={grupo.titulo}
                      >
                        {grupo.titulo}
                      </span>
                      {grupo.itens.length > 1 && (
                        <span className="rounded-full bg-teal/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-teal">
                          {grupo.itens.length} arquivos
                        </span>
                      )}
                      {ehLab && (
                        <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800">
                          Laudo Laboratório
                        </span>
                      )}
                    </span>

                    {grupo.descricao && (
                      <span className="mt-0.5 block line-clamp-1 text-[11px] text-ink/60">
                        {grupo.descricao}
                      </span>
                    )}

                    <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-ink/55">
                      <span
                        className={`inline-flex rounded-full px-2 py-0.5 font-semibold ${
                          ehLab ? "bg-indigo-100 text-indigo-800" : "bg-sus-900/10 text-sus-900"
                        }`}
                      >
                        {grupo.tipoLabel}
                      </span>
                      <span>{formatarDataBr(grupo.dataReferencia)}</span>
                      <span>{formatarBytes(grupo.tamanhoTotal)}</span>
                      {grupo.criadoPor && (
                        <span>
                          {ehLab ? "Laboratório" : "Por"}: {grupo.criadoPor}
                        </span>
                      )}
                    </span>
                  </span>

                  <span className="flex shrink-0 items-center gap-1 text-[11px] font-semibold text-teal">
                    <span className="hidden sm:inline">{aberto ? "Recolher" : "Abrir"}</span>
                    {aberto ? (
                      <ChevronDown className="h-4 w-4" />
                    ) : (
                      <ChevronRight className="h-4 w-4" />
                    )}
                  </span>
                </button>

                {aberto && (
                  <div className="border-t border-sus-900/5 bg-sand/20 p-2 sm:p-3">
                    <div className="space-y-1.5">
                      {grupo.itens.map((item) => (
                        <div
                          key={item.id}
                          className="flex flex-col gap-2 rounded-lg border border-sus-900/10 bg-white px-2.5 py-2 sm:flex-row sm:items-center sm:justify-between"
                        >
                          <div className="flex min-w-0 items-center gap-2">
                            {String(item.mime_type || "").startsWith("image/") ? (
                              <FileImage className="h-3.5 w-3.5 shrink-0 text-teal" />
                            ) : (
                              <FileText className="h-3.5 w-3.5 shrink-0 text-teal" />
                            )}
                            <div className="min-w-0">
                              <p
                                className="truncate text-xs font-semibold text-sus-950"
                                title={item.nome_arquivo}
                              >
                                {item.nome_arquivo}
                              </p>
                              <p className="text-[10px] text-ink/50">
                                {formatarBytes(item.tamanho_bytes)}
                                {item.data_documento
                                  ? ` · ${formatarDataBr(item.data_documento)}`
                                  : ""}
                              </p>
                            </div>
                          </div>

                          <div className="flex shrink-0 items-center justify-end gap-1.5">
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              onClick={() => handleAbrir(item)}
                              disabled={abrindoId === item.id}
                              title="Visualizar / Baixar arquivo"
                            >
                              {abrindoId === item.id ? (
                                <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <Eye className="h-3.5 w-3.5" />
                              )}
                              <Download className="h-3.5 w-3.5" />
                              {String(item.mime_type || "").startsWith("image/") ? "Imagem" : "PDF"}
                            </Button>
                            {podeExcluir && !ehLab && (
                              <button
                                type="button"
                                onClick={() => handleExcluir(item)}
                                className="rounded-lg p-2 text-red-600 transition hover:bg-red-50"
                                title="Remover este arquivo"
                                aria-label="Remover este arquivo"
                              >
                                <Trash2 className="h-4 w-4" />
                              </button>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>

                    {podeExcluir && grupo.grupoId && grupo.itens.length > 1 && (
                      <div className="mt-2 flex justify-end">
                        <button
                          type="button"
                          onClick={() => handleExcluirLancamento(grupo)}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-red-600 transition hover:bg-red-50"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          Excluir lançamento inteiro ({grupo.itens.length} arquivos)
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
