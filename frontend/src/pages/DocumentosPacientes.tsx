import { useRef, useState } from "react";
import { CheckCircle2, FileImage, FileText, ShieldCheck, Upload, X } from "lucide-react";
import BuscaPacienteAutocomplete from "../components/BuscaPacienteAutocomplete";
import PacienteDocumentosLista from "../components/PacienteDocumentosLista";
import { Button, Card, Input, Label, Select } from "../components/ui/primitives";
import { useAuth } from "../hooks/useAuth";
import { useTiposDocumentoPaciente } from "../hooks/useTiposDocumentoPaciente";
import { acoesEfetivas, type Acao } from "../permissoes";
import { msgErro, uploadDocumentoPaciente, type Paciente } from "../services/api";

const LIMITE_POR_ARQUIVO = 25 * 1024 * 1024;
const LIMITE_LANCAMENTO = 150 * 1024 * 1024;

function formatarTamanho(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function chaveArquivo(arquivo: File): string {
  return `${arquivo.name}:${arquivo.size}:${arquivo.lastModified}`;
}

export default function DocumentosPacientes() {
  const { user, can } = useAuth();
  const temAcaoTela = (tela: string, acao: Acao) =>
    !!user?.is_superuser ||
    (can(tela) && acoesEfetivas((user?.acoes ?? {}) as Record<string, Acao[]>, tela).includes(acao));
  const podeCriar = temAcaoTela("documentos_pacientes", "criar") || temAcaoTela("tfd_pacientes", "criar");
  const podeExcluir = temAcaoTela("documentos_pacientes", "excluir") || temAcaoTela("tfd_pacientes", "excluir");

  const [paciente, setPaciente] = useState<Paciente | null>(null);
  const [tipoDocumento, setTipoDocumento] = useState("MAMOGRAFIA");
  const [titulo, setTitulo] = useState("");
  const [dataDocumento, setDataDocumento] = useState("");
  const [descricao, setDescricao] = useState("");
  const [arquivos, setArquivos] = useState<File[]>([]);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState("");
  const [sucesso, setSucesso] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [grupoExpandido, setGrupoExpandido] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const tiposDocumento = useTiposDocumentoPaciente();

  function adicionarArquivos(lista: FileList | null) {
    if (!lista || lista.length === 0) return;
    setErro("");
    setSucesso("");
    const novos = Array.from(lista);
    setArquivos((prev) => {
      const existentes = new Set(prev.map(chaveArquivo));
      return [...prev, ...novos.filter((f) => !existentes.has(chaveArquivo(f)))];
    });
  }

  function removerArquivo(indice: number) {
    setArquivos((prev) => prev.filter((_, i) => i !== indice));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErro("");
    setSucesso("");

    if (!paciente?.id) {
      setErro("Selecione um paciente antes de anexar o documento.");
      return;
    }
    if (arquivos.length === 0) {
      setErro("Selecione ao menos um arquivo (PDF, JPG, JPEG ou PNG).");
      return;
    }

    const extensoesValidas = [".pdf", ".jpg", ".jpeg", ".png"];
    const invalido = arquivos.find((f) => {
      const nome = f.name.toLowerCase();
      return !extensoesValidas.some((ext) => nome.endsWith(ext));
    });
    if (invalido) {
      setErro(
        `O arquivo "${invalido.name}" não é um formato permitido. Envie PDF, JPG, JPEG ou PNG.`
      );
      return;
    }
    const grande = arquivos.find((f) => f.size > LIMITE_POR_ARQUIVO);
    if (grande) {
      setErro(`O arquivo "${grande.name}" passa do limite de 25 MB por arquivo.`);
      return;
    }
    const totalBytes = arquivos.reduce((soma, f) => soma + f.size, 0);
    if (totalBytes > LIMITE_LANCAMENTO) {
      setErro(
        `A soma dos arquivos deste lançamento passa do limite de ${
          LIMITE_LANCAMENTO / (1024 * 1024)
        } MB. Divida em mais de um lançamento.`
      );
      return;
    }

    const fd = new FormData();
    fd.append("paciente_id", String(paciente.id));
    fd.append("tipo_documento", tipoDocumento);
    fd.append("titulo", titulo.trim());
    fd.append("descricao", descricao.trim());
    if (dataDocumento) fd.append("data_documento", dataDocumento);
    arquivos.forEach((f) => fd.append("arquivos", f));

    setEnviando(true);
    try {
      const resp = await uploadDocumentoPaciente(fd);
      const total = resp.total ?? arquivos.length;
      setSucesso(
        total > 1
          ? `${total} arquivos anexados como um único lançamento no prontuário do paciente.`
          : "Documento anexado com sucesso ao prontuário do paciente."
      );
      setTitulo("");
      setDescricao("");
      setDataDocumento("");
      setArquivos([]);
      if (fileRef.current) fileRef.current.value = "";
      setGrupoExpandido(resp.grupo_id);
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setErro(msgErro(err, "Erro ao anexar o documento."));
    } finally {
      setEnviando(false);
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-teal">
            Prontuário Unificado · Anexos PDF e imagens
          </p>
          <h1 className="font-display text-2xl font-bold text-sus-950">Documentos de Pacientes</h1>
          <p className="mt-1 max-w-2xl text-xs text-ink/60">
            Anexe mamografias, pedidos e resultados de Raio-X, tomografias, ressonâncias, ultrassons,
            resultados de exames e demais documentos em PDF, JPG, JPEG ou PNG diretamente ao prontuário do paciente.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-sus-900/10 px-3 py-1 text-[11px] font-semibold text-sus-900">
            <FileText className="h-3.5 w-3.5" /> PDF, JPG, PNG · até 25 MB por arquivo
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full bg-teal/10 px-3 py-1 text-[11px] font-semibold text-teal">
            <ShieldCheck className="h-3.5 w-3.5" /> Armazenamento privado
          </span>
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-12">
        <Card className="p-5 lg:col-span-5">
          <div className="mb-5 flex items-start gap-3 border-b border-sus-900/10 pb-4">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-teal/10 text-teal">
              <Upload className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <h2 className="font-display text-base font-bold text-sus-950">Anexar Documentos</h2>
              <p className="text-xs text-ink/60">
                Um ou vários arquivos (PDF ou imagens) por lançamento, vinculados ao paciente do e-SUS PEC
              </p>
            </div>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            <BuscaPacienteAutocomplete
              pacienteId={paciente?.id ?? ""}
              pacienteInicial={paciente}
              onSelect={(p) => {
                setPaciente(p);
                setErro("");
                setSucesso("");
              }}
            />

            <div>
              <Label>Tipo de documento *</Label>
              <Select value={tipoDocumento} onChange={(e) => setTipoDocumento(e.target.value)}>
                {tiposDocumento.map((t) => (
                  <option key={t.codigo} value={t.codigo}>
                    {t.rotulo}
                  </option>
                ))}
              </Select>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <Label>Título / Identificação</Label>
                <Input
                  value={titulo}
                  onChange={(e) => setTitulo(e.target.value)}
                  placeholder="Ex: Raio X Abdome, Mamografia Bilateral, RX Tórax"
                />
              </div>
              <div>
                <Label>Data do documento</Label>
                <Input
                  type="date"
                  value={dataDocumento}
                  onChange={(e) => setDataDocumento(e.target.value)}
                />
              </div>
            </div>

            <div>
              <Label>Observações / Descrição</Label>
              <Input
                value={descricao}
                onChange={(e) => setDescricao(e.target.value)}
                placeholder="Detalhes opcionais sobre o exame ou pedido"
              />
            </div>

            <div>
              <Label>Arquivos (PDF, JPG, JPEG ou PNG) *</Label>
              <input
                ref={fileRef}
                type="file"
                multiple
                accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
                onChange={(e) => {
                  adicionarArquivos(e.target.files);
                  e.target.value = "";
                }}
                className="block w-full cursor-pointer rounded-xl border border-sus-900/15 bg-white px-3 py-2 text-xs text-ink transition file:mr-3 file:rounded-lg file:border-0 file:bg-sus-900/10 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-sus-900 hover:border-sus-900/25 hover:file:bg-sus-900/20"
              />
              <p className="mt-1 text-[11px] text-ink/55">
                Selecione um ou vários PDFs ou imagens (até 25 MB cada). Todos ficam agrupados
                sob o título acima, como um único lançamento.
              </p>

              {arquivos.length > 0 && (
                <div className="mt-2 space-y-1">
                  <div className="flex items-center justify-between text-[11px] font-semibold text-ink/60">
                    <span>
                      {arquivos.length} arquivo{arquivos.length === 1 ? "" : "s"} selecionado
                      {arquivos.length === 1 ? "" : "s"}
                    </span>
                    <span>
                      {formatarTamanho(arquivos.reduce((soma, f) => soma + f.size, 0))}
                    </span>
                  </div>
                  {arquivos.map((f, i) => (
                    <div
                      key={chaveArquivo(f)}
                      className="flex items-center justify-between gap-2 rounded-lg border border-sus-900/10 bg-sand/30 px-2.5 py-1.5"
                    >
                      <span className="flex min-w-0 items-center gap-1.5">
                        {f.type.startsWith("image/") || /\.(jpe?g|png)$/i.test(f.name) ? (
                          <FileImage className="h-3.5 w-3.5 shrink-0 text-teal" />
                        ) : (
                          <FileText className="h-3.5 w-3.5 shrink-0 text-teal" />
                        )}
                        <span className="truncate text-[11px] font-medium text-sus-950" title={f.name}>
                          {f.name}
                        </span>
                      </span>
                      <span className="flex shrink-0 items-center gap-2">
                        <span className="text-[10px] text-ink/50">{formatarTamanho(f.size)}</span>
                        <button
                          type="button"
                          onClick={() => removerArquivo(i)}
                          className="rounded p-0.5 text-red-600 transition hover:bg-red-50"
                          title="Remover arquivo da seleção"
                          aria-label={`Remover ${f.name}`}
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {erro && (
              <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                <span className="mt-0.5 h-1.5 w-1.5 shrink-0 rounded-full bg-red-500" />
                <span>{erro}</span>
              </div>
            )}

            {sucesso && (
              <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>{sucesso}</span>
              </div>
            )}

            <Button type="submit" disabled={enviando || !podeCriar} className="w-full justify-center">
              <Upload className="h-4 w-4" />
              {enviando
                ? "Enviando arquivos…"
                : arquivos.length > 1
                  ? `Anexar ${arquivos.length} arquivos ao Paciente`
                  : "Anexar arquivo ao Paciente"}
            </Button>
            {!podeCriar && (
              <p className="text-center text-[11px] text-ink/55">
                Seu perfil não possui permissão para anexar documentos.
              </p>
            )}
          </form>
        </Card>

        <Card className="p-5 lg:col-span-7">
          <div className="mb-4 flex flex-wrap items-start justify-between gap-3 border-b border-sus-900/10 pb-4">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sus-900/10 text-sus-900">
                <FileText className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <h2 className="font-display text-base font-bold text-sus-950">
                  {paciente ? `Documentos de ${paciente.nome}` : "Documentos do Paciente"}
                </h2>
                <p className="text-xs text-ink/60">
                  Visão unificada de anexos manuais, importações e laudos de laboratório
                </p>
              </div>
            </div>
            {paciente?.id && (
              <span className="rounded-full bg-sand px-2.5 py-1 text-[11px] font-semibold text-sus-900/70">
                Paciente #{paciente.id}
              </span>
            )}
          </div>

          {!paciente?.id ? (
            <div className="rounded-xl border border-dashed border-sus-900/20 bg-sand/20 p-8 text-center">
              <FileText className="mx-auto h-8 w-8 text-sus-900/25" />
              <p className="mt-2 text-sm font-semibold text-sus-950">Nenhum paciente selecionado</p>
              <p className="mt-1 text-xs text-ink/60">
                Selecione um paciente ao lado para visualizar e filtrar os documentos anexados.
              </p>
            </div>
          ) : (
            <PacienteDocumentosLista
              pacienteId={paciente.id}
              podeExcluir={podeExcluir}
              refreshKey={refreshKey}
              expandirGrupoId={grupoExpandido}
            />
          )}
        </Card>
      </div>
    </div>
  );
}
