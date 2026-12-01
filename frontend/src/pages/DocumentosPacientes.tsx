import { useRef, useState } from "react";
import { CheckCircle2, FileText, ShieldCheck, Upload } from "lucide-react";
import BuscaPacienteAutocomplete from "../components/BuscaPacienteAutocomplete";
import PacienteDocumentosLista from "../components/PacienteDocumentosLista";
import { Button, Card, Input, Label, Select } from "../components/ui/primitives";
import { useAuth } from "../hooks/useAuth";
import { useTiposDocumentoPaciente } from "../hooks/useTiposDocumentoPaciente";
import { acoesEfetivas, type Acao } from "../permissoes";
import { msgErro, uploadDocumentoPaciente, type Paciente } from "../services/api";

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
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState("");
  const [sucesso, setSucesso] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const fileRef = useRef<HTMLInputElement>(null);
  const tiposDocumento = useTiposDocumentoPaciente();

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErro("");
    setSucesso("");

    if (!paciente?.id) {
      setErro("Selecione um paciente antes de anexar o documento.");
      return;
    }
    if (!arquivo) {
      setErro("Selecione um arquivo PDF válido.");
      return;
    }
    if (!arquivo.name.toLowerCase().endsWith(".pdf") && arquivo.type !== "application/pdf") {
      setErro("Apenas arquivos no formato PDF são permitidos.");
      return;
    }

    const fd = new FormData();
    fd.append("paciente_id", String(paciente.id));
    fd.append("tipo_documento", tipoDocumento);
    fd.append("titulo", titulo.trim());
    fd.append("descricao", descricao.trim());
    if (dataDocumento) fd.append("data_documento", dataDocumento);
    fd.append("arquivo", arquivo);

    setEnviando(true);
    try {
      await uploadDocumentoPaciente(fd);
      setSucesso("Documento PDF anexado com sucesso ao prontuário do paciente.");
      setTitulo("");
      setDescricao("");
      setDataDocumento("");
      setArquivo(null);
      if (fileRef.current) fileRef.current.value = "";
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setErro(msgErro(err, "Erro ao anexar o documento PDF."));
    } finally {
      setEnviando(false);
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-teal">
            Prontuário Unificado · Anexos PDF
          </p>
          <h1 className="font-display text-2xl font-bold text-sus-950">Documentos de Pacientes</h1>
          <p className="mt-1 max-w-2xl text-xs text-ink/60">
            Anexe mamografias, pedidos e resultados de Raio-X, tomografias, ressonâncias, ultrassons,
            resultados de exames e demais PDFs diretamente ao prontuário do paciente.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-sus-900/10 px-3 py-1 text-[11px] font-semibold text-sus-900">
            <FileText className="h-3.5 w-3.5" /> Somente PDF · até 25 MB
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
              <h2 className="font-display text-base font-bold text-sus-950">Anexar Documento PDF</h2>
              <p className="text-xs text-ink/60">Vinculado ao paciente oficial do e-SUS PEC</p>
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
                  placeholder="Ex: Mamografia Bilateral, RX Tórax"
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
              <Label>Arquivo PDF *</Label>
              <input
                ref={fileRef}
                type="file"
                accept="application/pdf,.pdf"
                onChange={(e) => setArquivo(e.target.files?.[0] ?? null)}
                className="block w-full cursor-pointer rounded-xl border border-sus-900/15 bg-white px-3 py-2 text-xs text-ink transition file:mr-3 file:rounded-lg file:border-0 file:bg-sus-900/10 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-sus-900 hover:border-sus-900/25 hover:file:bg-sus-900/20"
              />
              <p className="mt-1 text-[11px] text-ink/55">Apenas PDF válido (máx. 25 MB).</p>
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
              {enviando ? "Enviando PDF…" : "Anexar PDF ao Paciente"}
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
            />
          )}
        </Card>
      </div>
    </div>
  );
}
