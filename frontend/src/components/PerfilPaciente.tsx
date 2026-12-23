import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Activity,
  CalendarDays,
  CheckCircle2,
  Clock,
  ExternalLink,
  History,
  Layers,
  ListOrdered,
  MapPin,
  Stethoscope,
  User,
  Users,
  DollarSign,
  Printer,
  ReceiptText,
  FileText,
  FileCheck,
  RotateCcw,
  XCircle,
} from "lucide-react";
import SituacaoPacienteBadge, {
  normalizarSituacao,
  situacaoDescricao,
  situacaoRotulo,
} from "./SituacaoPacienteBadge";
import {
  tfdPerfilPaciente,
  tfdPacienteFamilia,
  tfdReativarExame,
  type PacientePerfil,
  labBiGastosPaciente,
  type PacienteGastosResumo,
  labAbrirLaudoPdf,
  fetchPacienteLinhaTempoRmds,
  type RmdsLinhaTempo,
} from "../services/api";
import ExportarExcel from "./ExportarExcel";
import { Badge } from "./ui/primitives";

function fmtNasc(s: string | null): string {
  if (!s || typeof s !== "string") return "—";
  const base = s.slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(base)) return "—";
  return base.split("-").reverse().join("/");
}

function fmtDataHora(s?: string | null): string {
  if (!s || typeof s !== "string") return "—";
  const base = s.slice(0, 10);
  const data = /^\d{4}-\d{2}-\d{2}$/.test(base) ? base.split("-").reverse().join("/") : s;
  const horaMatch = s.match(/T(\d{2}:\d{2})/);
  return horaMatch ? `${data} ${horaMatch[1]}` : data;
}

function enderecoCompleto(p: PacientePerfil["paciente"]): string {
  const partes = [
    p.endereco,
    p.endereco_numero ? `Nº ${p.endereco_numero}` : "",
    p.complemento ?? "",
    p.bairro,
    p.cep ? `CEP ${p.cep}` : "",
  ].filter(Boolean);
  return partes.join(" · ") || "—";
}

const RISCO_COR: Record<string, string> = {
  Eletivo: "bg-sus-900/10 text-sus-900",
  Urgente: "bg-red-100 text-red-700",
  Priorizado: "bg-red-100 text-red-700",
};

export default function PerfilPaciente({
  pid,
  onVerExame,
}: {
  pid: number;
  onVerExame?: (exameId: number) => void;
}) {
  const navigate = useNavigate();
  const [perfil, setPerfil] = useState<PacientePerfil | null>(null);
  const [erro, setErro] = useState("");
  const [abaDemanda, setAbaDemanda] = useState<"espera" | "realizados" | "cancelados" | "historico" | "financeiro" | "rede">("espera");
  const [modoVisao, setModoVisao] = useState<"geral" | "procedimento">("geral");
  const [gastos, setGastos] = useState<PacienteGastosResumo | null>(null);
  const [carregandoGastos, setCarregandoGastos] = useState(false);
  const [linhaTempoRede, setLinhaTempoRede] = useState<RmdsLinhaTempo | null>(null);
  const [carregandoRede, setCarregandoRede] = useState(false);
  const [familia, setFamilia] = useState<{
    disponivel: boolean;
    fonte: string;
    motivo: string;
    familia_id: number | null;
    familia?: {
      ine?: string | null;
      qtd_membros?: number | null;
      responsavel_cpf_cns?: string | null;
      prontuario_familiar?: string | null;
      domicilio_ativo?: boolean | null;
    } | null;
    integrantes: {
      co_seq_cidadao: number;
      nome: string;
      nome_social?: string;
      cpf?: string;
      cns?: string;
      nascimento?: string;
      sexo?: string;
      parentesco?: string;
      responsavel?: string;
      paciente_local_id?: number | null;
    }[];
  } | null>(null);
  const [carregandoFamilia, setCarregandoFamilia] = useState(false);

  const itensEspera = useMemo(() => {
    return (perfil?.demanda || []).filter((d) => (d.status || "").toLowerCase() === "aguardando");
  }, [perfil]);

  const itensRealizados = useMemo(() => {
    return (perfil?.demanda || []).filter((d) => {
      const st = (d.status || "").toLowerCase();
      return st !== "aguardando" && st !== "cancelado";
    });
  }, [perfil]);

  const itensCancelados = useMemo(() => {
    return (perfil?.demanda || []).filter((d) => (d.status || "").toLowerCase() === "cancelado");
  }, [perfil]);

  const historico = useMemo(() => perfil?.historico ?? [], [perfil]);

  const abrirExame = (id: number, tipoFila?: string, link?: string) => {
    const url = (link || "").trim() || (tipoFila && (tipoFila.includes("PSF") || tipoFila.includes("SANGUE"))
      ? `/lab/fila?q=${id}`
      : `/fila-exames?registro=${id}&q=${id}`);
    window.open(url, "_blank", "noopener,noreferrer");
  };

  async function reativarPedido(id: number) {
    if (!window.confirm("Reativar este pedido cancelado e devolvê-lo à fila de espera?")) return;
    try {
      await tfdReativarExame(id);
      const atualizado = await tfdPerfilPaciente(pid);
      setPerfil(atualizado);
    } catch {
      setErro("Não foi possível reativar o pedido. Verifique suas permissões.");
    }
  }

  useEffect(() => {
    setPerfil(null);
    setErro("");
    setGastos(null);
    setFamilia(null);
    setLinhaTempoRede(null);
    tfdPerfilPaciente(pid).then(setPerfil).catch(() => setErro("Falha ao carregar perfil."));
    setCarregandoFamilia(true);
    tfdPacienteFamilia(pid)
      .then(setFamilia)
      .catch(() => setFamilia({ disponivel: false, fonte: "e-SUS PEC", motivo: "Falha ao consultar o PEC.", familia_id: null, integrantes: [] }))
      .finally(() => setCarregandoFamilia(false));
  }, [pid]);

  useEffect(() => {
    if (abaDemanda === "financeiro" && pid && !gastos) {
      setCarregandoGastos(true);
      labBiGastosPaciente(pid)
        .then(setGastos)
        .catch(() => {})
        .finally(() => setCarregandoGastos(false));
    }
  }, [abaDemanda, pid, gastos]);

  useEffect(() => {
    if (abaDemanda === "rede" && pid && !linhaTempoRede) {
      setCarregandoRede(true);
      fetchPacienteLinhaTempoRmds(pid)
        .then(setLinhaTempoRede)
        .catch(() => setLinhaTempoRede({ paciente_id: pid, paciente_nome: "", fonte: "RMDS / SES-MG", total: 0, eventos: [] }))
        .finally(() => setCarregandoRede(false));
    }
  }, [abaDemanda, pid, linhaTempoRede]);

  if (erro) return <p className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>;
  if (!perfil) return <p className="py-6 text-center text-sm text-ink/50">Carregando perfil…</p>;

  const p = perfil.paciente;
  const situacaoTipo = normalizarSituacao(p.situacao_cadastral);
  const isInativoCadastral = situacaoTipo !== "ativo";
  return (
    <div className="space-y-4">
      {/* Situação do paciente — sempre visível, inclusive quando está ativo */}
      <section
        className={`rounded-2xl border p-4 ${
          situacaoTipo === "obito"
            ? "border-red-300 bg-red-50/50"
            : isInativoCadastral
              ? "border-amber-300 bg-amber-50/50"
              : "border-emerald-200 bg-emerald-50/40"
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-wide text-sus-900/60">
            <Activity className="h-3.5 w-3.5" /> Situação do paciente
          </p>
          <SituacaoPacienteBadge situacao={p.situacao_cadastral} />
        </div>
        <p
          className={`mt-2 text-sm font-semibold ${
            situacaoTipo === "obito"
              ? "text-red-900"
              : isInativoCadastral
                ? "text-amber-900"
                : "text-emerald-900"
          }`}
        >
          {situacaoDescricao(p.situacao_cadastral, p.data_obito, p.motivo_situacao)}
        </p>
        <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2.5 text-xs md:grid-cols-4">
          <div>
            <dt className="text-ink/45">Situação cadastral</dt>
            <dd className="font-semibold">{situacaoRotulo(p.situacao_cadastral)}</dd>
          </div>
          {p.data_obito && (
            <div>
              <dt className="text-ink/45">Data do óbito</dt>
              <dd className="font-semibold">{fmtNasc(p.data_obito)}</dd>
            </div>
          )}
          {p.motivo_situacao && (
            <div className="col-span-2">
              <dt className="text-ink/45">Motivo / observação</dt>
              <dd className="font-semibold">{p.motivo_situacao}</dd>
            </div>
          )}
          {p.situacao_atualizada_em && (
            <div className="col-span-2">
              <dt className="text-ink/45">Última atualização da situação</dt>
              <dd className="font-semibold">{fmtDataHora(p.situacao_atualizada_em)}</dd>
            </div>
          )}
        </dl>
        {isInativoCadastral && (
          <div className="mt-3 rounded-xl border border-red-200 bg-white/70 px-3 py-2 text-xs text-red-900">
            Pedidos ativos na fila de espera foram baixados automaticamente e registrados no histórico do prontuário.
          </div>
        )}
      </section>

      {/* Cabeçalho do perfil */}
      <section className="rounded-2xl border border-sus-900/10 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-wide text-sus-900/50">
            <User className="h-3.5 w-3.5" /> Dados pessoais
          </p>
          <div className="flex flex-wrap items-center gap-2">
            {(p.eh_teste || p.nome?.trim().toLowerCase() === "testes") && (
              <span className="rounded-full bg-amber-100 border border-amber-300 px-2.5 py-0.5 text-xs font-bold text-amber-800 uppercase tracking-wider">
                Ambiente de Teste
              </span>
            )}
            <span className="rounded-md bg-sus-900/10 px-2.5 py-0.5 text-xs font-mono font-bold text-sus-900">
              Prontuário: {p.codigo_prontuario || `PR-${String(p.id).padStart(5, "0")}`}
            </span>
          </div>
        </div>
        <p className="mt-1 font-display text-lg font-bold text-sus-950">{p.nome}</p>
        {(p.eh_teste || p.nome?.trim().toLowerCase() === "testes") && (
          <div className="mt-2 rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
            <strong>Paciente Padrão para Testes Operacionais:</strong> Nenhum pedido, agendamento ou viagem associado a este paciente contará nos relatórios contábeis, faturamentos, limites contratuais ou BI financeiro do SUS municipal.
          </div>
        )}
        <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2.5 text-xs md:grid-cols-3">
          <div><dt className="text-ink/45">Nome completo</dt><dd className="font-semibold">{p.nome}</dd></div>
          <div><dt className="text-ink/45">Prontuário / ID</dt><dd className="font-semibold font-mono text-sus-900">{p.codigo_prontuario || `PR-${String(p.id).padStart(5, "0")}`}</dd></div>
          <div><dt className="text-ink/45">CPF</dt><dd className="font-semibold">{p.cpf || "—"}</dd></div>
          <div><dt className="text-ink/45">Cartão SUS (CNS)</dt><dd className="font-semibold">{p.cns || "—"}</dd></div>
          <div><dt className="text-ink/45">Data de nascimento</dt><dd className="font-semibold">{fmtNasc(p.nascimento)}</dd></div>
          <div><dt className="text-ink/45">Nome da mãe</dt><dd className="font-semibold">{p.nome_mae?.trim() || "—"}</dd></div>
          <div><dt className="text-ink/45">Nome do pai</dt><dd className="font-semibold">{p.nome_pai?.trim() || "—"}</dd></div>
          <div><dt className="text-ink/45">Agente de Saúde (ACS)</dt><dd className="font-semibold">{p.acs_nome?.trim() || "—"}</dd></div>
          <div><dt className="text-ink/45">Telefone</dt><dd className="font-semibold">{p.telefone || "—"}</dd></div>
          <div className="col-span-2 md:col-span-3"><dt className="text-ink/45">Endereço</dt><dd className="font-semibold">{enderecoCompleto(p)}</dd></div>
        </dl>
      </section>

      {/* Vinculação APS / PSF */}
      <section className="rounded-2xl border border-teal/25 bg-teal/5 p-4">
        <p className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-wide text-sus-900/60">
          <MapPin className="h-3.5 w-3.5" /> Vinculação APS / PSF
        </p>
        <dl className="mt-3 grid grid-cols-1 gap-x-6 gap-y-2.5 text-xs md:grid-cols-3">
          <div><dt className="text-ink/45">Unidade de Saúde principal</dt><dd className="font-semibold">{perfil.unidade_saude_nome || "—"}</dd></div>
          <div><dt className="text-ink/45">Equipe de Saúde da Família (eSF)</dt><dd className="font-semibold">{p.equipe_esf || "—"}</dd></div>
          <div><dt className="text-ink/45">Agente Comunitário de Saúde (ACS)</dt><dd className="font-semibold">{p.acs_nome || "—"}</dd></div>
          {perfil.unidades_vinculadas && perfil.unidades_vinculadas.length > 1 && (
            <div className="md:col-span-3">
              <dt className="text-ink/45">Unidades vinculadas</dt>
              <dd className="mt-1 flex flex-wrap gap-1.5">
                {perfil.unidades_vinculadas.map((u) => (
                  <span
                    key={u.id}
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                      u.principal ? "bg-teal text-white" : "bg-white text-sus-900 border border-sus-900/15"
                    }`}
                  >
                    {u.nome}{u.principal ? " · principal" : ""}
                  </span>
                ))}
              </dd>
            </div>
          )}
        </dl>
      </section>

      {/* Composição familiar — consulta read-only ao e-SUS PEC */}
      <section className="rounded-2xl border border-sus-900/10 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-wide text-sus-900/60">
            <Users className="h-3.5 w-3.5" /> Composição familiar (e-SUS PEC)
          </p>
          {familia?.familia_id && (
            <span className="flex flex-wrap items-center gap-1.5">
              {familia.familia?.ine && (
                <span className="rounded-md bg-teal/10 px-2 py-0.5 font-mono text-[11px] font-bold text-teal">
                  INE {familia.familia.ine}
                </span>
              )}
              {familia.familia?.qtd_membros ? (
                <span className="rounded-md bg-sus-900/10 px-2 py-0.5 text-[11px] font-semibold text-sus-900">
                  {familia.familia.qtd_membros} membros
                </span>
              ) : null}
              <span className="rounded-md bg-sus-900/10 px-2 py-0.5 font-mono text-[11px] font-bold text-sus-900">
                Família #{familia.familia_id}
              </span>
            </span>
          )}
        </div>
        {carregandoFamilia ? (
          <p className="mt-3 text-xs text-ink/50">Consultando família no e-SUS PEC…</p>
        ) : familia?.disponivel && familia.integrantes.length > 0 ? (
          <div className="mt-3 overflow-x-auto rounded-xl border border-sus-900/10">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead>
                <tr className="border-b border-sus-900/10 bg-sand/50 text-[11px] uppercase text-sus-900/60">
                  <th className="px-3 py-2">Nome</th>
                  <th className="px-3 py-2">Parentesco</th>
                  <th className="px-3 py-2">Nascimento</th>
                  <th className="px-3 py-2">CPF / CNS</th>
                  <th className="px-3 py-2">Vínculo local</th>
                </tr>
              </thead>
              <tbody>
                {familia.integrantes.map((m) => (
                  <tr key={m.co_seq_cidadao} className="border-b border-sus-900/5 last:border-0">
                    <td className="px-3 py-2 font-semibold text-sus-950">
                      {m.nome}
                      {m.nome_social && m.nome_social !== m.nome && (
                        <span className="block text-[10px] font-normal text-ink/50">Social: {m.nome_social}</span>
                      )}
                      {m.responsavel && ["1", "true", "t", "S"].includes(m.responsavel.toLowerCase()) && (
                        <span className="ml-1 rounded bg-amber-100 px-1 py-px text-[9px] font-bold text-amber-800">RESPONSÁVEL</span>
                      )}
                    </td>
                    <td className="px-3 py-2">{m.parentesco || "—"}</td>
                    <td className="px-3 py-2">{m.nascimento ? fmtNasc(m.nascimento) : "—"}</td>
                    <td className="px-3 py-2 font-mono text-[11px]">
                      {m.cpf || "—"}<br />{m.cns || "—"}
                    </td>
                    <td className="px-3 py-2">
                      {m.paciente_local_id ? (
                        <span className="rounded-full bg-teal/10 px-2 py-0.5 text-[10px] font-bold text-teal">
                          Cadastro local #{m.paciente_local_id}
                        </span>
                      ) : (
                        <span className="text-[10px] text-ink/45">Somente PEC</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="mt-3 rounded-xl bg-sand/60 px-3 py-3 text-xs text-ink/60">
            {familia?.motivo || "Nenhum integrante familiar localizado no e-SUS PEC para este paciente."}
          </p>
        )}
      </section>

      {/* Painel de demanda reprimida e histórico de procedimentos */}
      <section className="rounded-2xl border border-sus-900/10 p-4">
        {/* Cabeçalho com Abas Principais: Fila de Espera vs Procedimentos Já Realizados */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-sus-900/10 pb-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setAbaDemanda("espera")}
              className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-bold transition shadow-xs ${
                abaDemanda === "espera"
                  ? "bg-teal text-white shadow-teal/20"
                  : "bg-sand/60 text-sus-900/70 hover:bg-sand hover:text-sus-950 border border-sus-900/10"
              }`}
            >
              <Clock className="h-4 w-4" />
              <span>Fila de Espera</span>
              <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                abaDemanda === "espera" ? "bg-white/20 text-white" : "bg-teal/10 text-teal"
              }`}>
                {itensEspera.length}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setAbaDemanda("realizados")}
              className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-bold transition shadow-xs ${
                abaDemanda === "realizados"
                  ? "bg-emerald-600 text-white shadow-emerald-600/20"
                  : "bg-sand/60 text-sus-900/70 hover:bg-sand hover:text-sus-950 border border-sus-900/10"
              }`}
            >
              <CheckCircle2 className="h-4 w-4" />
              <span>Procedimentos Já Realizados</span>
              <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                abaDemanda === "realizados" ? "bg-white/20 text-white" : "bg-emerald-600/10 text-emerald-700"
              }`}>
                {itensRealizados.length}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setAbaDemanda("cancelados")}
              className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-bold transition shadow-xs ${
                abaDemanda === "cancelados"
                  ? "bg-red-700 text-white shadow-red-700/20"
                  : "bg-sand/60 text-sus-900/70 hover:bg-sand hover:text-sus-950 border border-sus-900/10"
              }`}
            >
              <XCircle className="h-4 w-4" />
              <span>Cancelados</span>
              <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                abaDemanda === "cancelados" ? "bg-white/20 text-white" : "bg-red-700/10 text-red-700"
              }`}>
                {itensCancelados.length}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setAbaDemanda("historico")}
              className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-bold transition shadow-xs ${
                abaDemanda === "historico"
                  ? "bg-sus-900 text-white shadow-sus-900/20"
                  : "bg-sand/60 text-sus-900/70 hover:bg-sand hover:text-sus-950 border border-sus-900/10"
              }`}
            >
              <History className="h-4 w-4" />
              <span>Histórico do Prontuário</span>
              <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                abaDemanda === "historico" ? "bg-white/20 text-white" : "bg-sus-900/10 text-sus-900"
              }`}>
                {historico.length}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setAbaDemanda("financeiro")}
              className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-bold transition shadow-xs ${
                abaDemanda === "financeiro"
                  ? "bg-teal text-white shadow-teal/20"
                  : "bg-sand/60 text-sus-900/70 hover:bg-sand hover:text-sus-950 border border-sus-900/10"
              }`}
            >
              <DollarSign className="h-4 w-4" />
              <span>Extrato Financeiro</span>
            </button>

            <button
              type="button"
              onClick={() => setAbaDemanda("rede")}
              className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-bold transition shadow-xs ${
                abaDemanda === "rede"
                  ? "bg-sus-900 text-white shadow-sus-900/20"
                  : "bg-sand/60 text-sus-900/70 hover:bg-sand hover:text-sus-950 border border-sus-900/10"
              }`}
            >
              <History className="h-4 w-4" />
              <span>Linha do Tempo na Rede (RMDS)</span>
              {linhaTempoRede && (
                <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                  abaDemanda === "rede" ? "bg-white/20 text-white" : "bg-sus-900/10 text-sus-900"
                }`}>
                  {linhaTempoRede.total}
                </span>
              )}
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {abaDemanda === "espera" && itensEspera.length > 0 && (
              <div className="flex items-center gap-1 rounded-xl bg-sand/60 p-1 border border-sus-900/10">
                <button
                  type="button"
                  onClick={() => setModoVisao("geral")}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-bold transition ${
                    modoVisao === "geral"
                      ? "bg-sus-900 text-white shadow-2xs"
                      : "text-sus-900/70 hover:text-sus-950"
                  }`}
                  title="Visualizar todas as solicitações do paciente na Fila Geral de forma unificada"
                >
                  <Layers className="h-3.5 w-3.5" /> Fila Geral (Unificada)
                </button>
                <button
                  type="button"
                  onClick={() => setModoVisao("procedimento")}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-bold transition ${
                    modoVisao === "procedimento"
                      ? "bg-sus-900 text-white shadow-2xs"
                      : "text-sus-900/70 hover:text-sus-950"
                  }`}
                  title="Visualizar solicitações agrupadas por procedimento"
                >
                  <ListOrdered className="h-3.5 w-3.5" /> Por Procedimento
                </button>
              </div>
            )}

            {perfil.demanda.length > 0 && (
              <ExportarExcel url={`/api/tfd/pacientes/${pid}/demanda/exportar`} arquivo="demanda_reprimida" />
            )}
          </div>
        </div>

        {/* Conteúdo da Aba 1: Fila de Espera */}
        {abaDemanda === "espera" && (
          <div>
            {itensEspera.length === 0 ? (
              <p className="mt-3 rounded-xl bg-sand/60 px-3 py-4 text-center text-xs text-ink/55">
                Nenhuma solicitação aguardando na fila de espera para este paciente na regulação.
              </p>
            ) : (
              <div className="mt-4 space-y-4">
                {(() => {
                  const ordenados = [...itensEspera].sort((a, b) => {
                    const da = a.data_pedido || a.data_inclusao || "";
                    const db = b.data_pedido || b.data_inclusao || "";
                    return da.localeCompare(db);
                  });

                  if (modoVisao === "geral") {
                    return (
                      <div className="overflow-hidden rounded-xl border border-sus-900/10 bg-white">
                        <div className="flex items-center justify-between border-b border-sus-900/10 bg-sus-900/5 px-4 py-2.5">
                          <div className="flex items-center gap-2">
                            <Layers className="h-4 w-4 text-teal" />
                            <h4 className="font-display text-xs font-bold uppercase tracking-wide text-sus-950">
                              Visão Unificada da Fila Geral de Regulação
                            </h4>
                          </div>
                          <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold text-sus-900 shadow-xs">
                            {ordenados.length} {ordenados.length === 1 ? "solicitação pendente" : "solicitações pendentes"}
                          </span>
                        </div>
                        <div className="overflow-x-auto">
                          <table className="w-full min-w-[800px] text-left text-xs">
                            <thead>
                              <tr className="border-b border-sus-900/10 bg-sand/50 text-[11px] uppercase text-sus-900/60">
                                <th className="px-3 py-2.5">Data Pedido</th>
                                <th className="px-3 py-2.5">Procedimento / Exame</th>
                                <th className="px-3 py-2.5">Especialidade / Fila</th>
                                <th className="px-3 py-2.5">Risco</th>
                                <th className="px-3 py-2.5">Posição na Fila (Tipo)</th>
                                <th className="px-3 py-2.5">Posição Especialidade</th>
                                <th className="px-3 py-2.5">Status</th>
                                <th className="px-3 py-2.5 text-right">Ação</th>
                              </tr>
                            </thead>
                            <tbody>
                              {ordenados.map((d) => (
                                <tr
                                  key={d.id}
                                  onClick={() => abrirExame(d.id, d.tipo_fila, d.link_destino)}
                                  className="group cursor-pointer border-b border-sus-900/5 transition-colors last:border-0 hover:bg-teal/10"
                                  title="Clique para abrir e gerenciar na Fila de Exames"
                                >
                                  <td className="px-3 py-2 font-semibold text-sus-950">
                                    {d.data_pedido ? d.data_pedido.split("-").reverse().join("/") : (d.data_inclusao || "—")}
                                  </td>
                                  <td className="px-3 py-2 font-bold text-sus-950">
                                    {d.exame || "—"}
                                  </td>
                                  <td className="px-3 py-2">
                                    <p className="font-semibold text-sus-900">
                                      {d.nome_especialidade || d.especialidade || d.tipo_fila || "—"}
                                    </p>
                                    {d.tipo_fila && d.tipo_fila !== (d.nome_especialidade || d.especialidade) && (
                                      <span className="text-[10px] text-ink/50 block">{d.tipo_fila}</span>
                                    )}
                                  </td>
                                  <td className="px-3 py-2">
                                    <span className={`inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-bold leading-none ${RISCO_COR[d.classificacao_risco] ?? "bg-sand"}`}>
                                      {d.classificacao_risco}
                                    </span>
                                  </td>
                                  <td className="px-3 py-2 font-semibold">
                                    {d.posicao_fila_geral ? (
                                      <span className="text-teal font-extrabold">{d.posicao_fila_geral}º na fila</span>
                                    ) : (
                                      <span className="text-ink/40">—</span>
                                    )}
                                    {d.total_fila_geral ? (
                                      <span className="block text-[10px] font-normal text-ink/50">de {d.total_fila_geral} total</span>
                                    ) : null}
                                  </td>
                                  <td className="px-3 py-2 font-semibold">
                                    {d.posicao_especialidade ? `${d.posicao_especialidade}º da fila` : "—"}
                                    {d.total_fila_especialidade ? (
                                      <span className="block text-[10px] font-normal text-ink/50">de {d.total_fila_especialidade} na área</span>
                                    ) : null}
                                  </td>
                                  <td className="px-3 py-2">
                                    <span className="font-semibold">{d.status_rotulo}</span>
                                    {d.data_agendada && (
                                      <span className="mt-0.5 flex items-center gap-1 text-[11px] text-ink/50">
                                        <CalendarDays className="h-3 w-3" />
                                        {d.data_agendada.slice(0, 10).split("-").reverse().join("/")}{d.hora_agendada ? ` · ${d.hora_agendada}` : ""}
                                      </span>
                                    )}
                                  </td>
                                  <td className="px-3 py-2 text-right">
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        abrirExame(d.id, d.tipo_fila, d.link_destino);
                                      }}
                                      className="inline-flex items-center gap-1 rounded-lg border border-sus-900/15 bg-white px-2 py-1 text-[11px] font-bold text-sus-900 shadow-2xs transition-colors hover:bg-sus-900 hover:text-white"
                                      title="Abrir solicitação na fila"
                                    >
                                      <ExternalLink className="h-3.5 w-3.5" />
                                      <span>Ver na fila</span>
                                    </button>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    );
                  }

                  const grupos = new Map<string, typeof itensEspera>();
                  for (const item of ordenados) {
                    const proc = item.exame?.trim() || "Procedimento não especificado";
                    if (!grupos.has(proc)) grupos.set(proc, []);
                    grupos.get(proc)!.push(item);
                  }

                  return Array.from(grupos.entries()).map(([proc, itens]) => (
                    <div key={proc} className="overflow-hidden rounded-xl border border-sus-900/10 bg-white">
                      <div className="flex items-center justify-between border-b border-sus-900/10 bg-sus-900/5 px-4 py-2.5">
                        <div className="flex items-center gap-2">
                          <span className="h-2 w-2 rounded-full bg-teal" />
                          <h4 className="font-display text-xs font-bold uppercase tracking-wide text-sus-950">{proc}</h4>
                        </div>
                        <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold text-sus-900 shadow-xs">
                          {itens.length} {itens.length === 1 ? "solicitação" : "solicitações"}
                        </span>
                      </div>
                      <div className="overflow-x-auto">
                        <table className="w-full min-w-[750px] text-left text-xs">
                          <thead>
                            <tr className="border-b border-sus-900/10 bg-sand/50 text-[11px] uppercase text-sus-900/60">
                              <th className="px-3 py-2">Data do Pedido</th>
                              <th className="px-3 py-2">Especialidade</th>
                              <th className="px-3 py-2">Classificação de risco</th>
                              <th className="px-3 py-2">Posição na Fila (Tipo)</th>
                              <th className="px-3 py-2">Posição na Especialidade</th>
                              <th className="px-3 py-2">Status</th>
                              <th className="px-3 py-2 text-right">Ação</th>
                            </tr>
                          </thead>
                          <tbody>
                            {itens.map((d) => (
                              <tr
                                key={d.id}
                                onClick={() => abrirExame(d.id, d.tipo_fila, d.link_destino)}
                                className="group cursor-pointer border-b border-sus-900/5 transition-colors last:border-0 hover:bg-teal/10"
                                title="Clique para visualizar e gerenciar esta solicitação na Fila de Exames"
                              >
                                <td className="px-3 py-2 font-semibold">
                                  {d.data_pedido ? d.data_pedido.split("-").reverse().join("/") : (d.data_inclusao || "—")}
                                </td>
                                <td className="px-3 py-2">
                                  <p className="font-semibold text-sus-950">{d.nome_especialidade || d.especialidade || d.tipo_fila || "—"}</p>
                                </td>
                                <td className="px-3 py-2">
                                  <span className={`inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-bold leading-none ${RISCO_COR[d.classificacao_risco] ?? "bg-sand"}`}>
                                    {d.classificacao_risco}
                                  </span>
                                </td>
                                <td className="px-3 py-2 font-semibold">
                                  {d.posicao_fila_geral ? (
                                    <span className="text-teal font-extrabold">{d.posicao_fila_geral}º na fila</span>
                                  ) : "—"}
                                  {d.total_fila_geral ? <span className="block font-normal text-ink/45">de {d.total_fila_geral} total</span> : null}
                                </td>
                                <td className="px-3 py-2 font-semibold">
                                  {d.posicao_especialidade ? `${d.posicao_especialidade}º da fila` : "—"}
                                  {d.total_fila_especialidade ? <span className="block font-normal text-ink/45">de {d.total_fila_especialidade} na especialidade</span> : null}
                                </td>
                                <td className="px-3 py-2">
                                  <span className="font-semibold">{d.status_rotulo}</span>
                                  {d.data_agendada && (
                                    <span className="mt-1 flex items-center gap-1 text-ink/50">
                                      <CalendarDays className="h-3 w-3" />
                                      {d.data_agendada.slice(0, 10).split("-").reverse().join("/")}{d.hora_agendada ? ` · ${d.hora_agendada}` : ""}
                                    </span>
                                  )}
                                </td>
                                <td className="px-3 py-2 text-right">
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      abrirExame(d.id, d.tipo_fila, d.link_destino);
                                    }}
                                    className="inline-flex items-center gap-1.5 rounded-lg border border-sus-900/15 bg-white px-2.5 py-1 text-[11px] font-bold text-sus-900 shadow-2xs transition-colors hover:bg-sus-900 hover:text-white"
                                    title="Abrir solicitação na fila"
                                  >
                                    <ExternalLink className="h-3.5 w-3.5" />
                                    <span>Ver na fila</span>
                                  </button>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  ));
                })()}
              </div>
            )}
            <p className="mt-3 text-[11px] text-ink/45">
              {modoVisao === "geral"
                ? "Fila de Espera (Visão Geral): exibe todas as solicitações pendentes de agendamento em ordem cronológica de inclusão."
                : "Fila de Espera (Por Procedimento): solicitações pendentes agrupadas pelo tipo de procedimento."}
            </p>
          </div>
        )}

        {/* Conteúdo da Aba Cancelados: pedidos removidos da fila (soft delete) */}
        {abaDemanda === "cancelados" && (
          <div>
            {itensCancelados.length === 0 ? (
              <p className="mt-3 rounded-xl bg-sand/60 px-3 py-4 text-center text-xs text-ink/55">
                Nenhum pedido cancelado/removido da fila para este paciente.
              </p>
            ) : (
              <div className="mt-4 overflow-hidden rounded-xl border border-sus-900/10 bg-white">
                <div className="flex items-center justify-between border-b border-sus-900/10 bg-red-50 px-4 py-2.5">
                  <div className="flex items-center gap-2">
                    <XCircle className="h-4 w-4 text-red-700" />
                    <h4 className="font-display text-xs font-bold uppercase tracking-wide text-red-950">
                      Pedidos Cancelados / Removidos da Fila
                    </h4>
                  </div>
                  <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-bold text-red-800 shadow-xs">
                    {itensCancelados.length} {itensCancelados.length === 1 ? "registro" : "registros"}
                  </span>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[850px] text-left text-xs">
                    <thead>
                      <tr className="border-b border-sus-900/10 bg-sand/50 text-[11px] uppercase text-sus-900/60">
                        <th className="px-3 py-2.5">Cancelado em</th>
                        <th className="px-3 py-2.5">Procedimento / Exame</th>
                        <th className="px-3 py-2.5">Especialidade / Fila</th>
                        <th className="px-3 py-2.5">Motivo</th>
                        <th className="px-3 py-2.5">Status</th>
                        <th className="px-3 py-2.5 text-right">Ação</th>
                      </tr>
                    </thead>
                    <tbody>
                      {itensCancelados
                        .slice()
                        .sort((a, b) => String(b.cancelado_em || b.data_pedido || "").localeCompare(String(a.cancelado_em || a.data_pedido || "")))
                        .map((d) => (
                          <tr key={`${d.tipo_fila}-${d.id}`} className="border-b border-sus-900/5 last:border-0 hover:bg-red-50/40">
                            <td className="px-3 py-2.5 font-semibold text-sus-950">
                              {fmtDataHora(d.cancelado_em) !== "—" ? fmtDataHora(d.cancelado_em) : (d.data_pedido ? d.data_pedido.split("-").reverse().join("/") : "—")}
                              {d.cancelado_por ? (
                                <span className="block text-[10px] font-normal text-ink/50">por {d.cancelado_por}</span>
                              ) : null}
                            </td>
                            <td className="px-3 py-2.5 font-bold text-sus-950">{d.exame || "—"}</td>
                            <td className="px-3 py-2.5">
                              <span className="font-semibold text-sus-900">{d.nome_especialidade || d.especialidade || d.tipo_fila || "—"}</span>
                              {d.tipo_fila && d.tipo_fila !== (d.nome_especialidade || d.especialidade) ? (
                                <span className="block text-[10px] text-ink/50">{d.tipo_fila}</span>
                              ) : null}
                            </td>
                            <td className="px-3 py-2.5">
                              <span className="font-semibold text-red-700">{d.motivo_cancelamento || "Não informado"}</span>
                            </td>
                            <td className="px-3 py-2.5">
                              <span className="inline-flex items-center rounded-md bg-red-100 px-2 py-0.5 text-[11px] font-bold text-red-800">
                                {d.status_rotulo || "Cancelado"}
                              </span>
                            </td>
                            <td className="px-3 py-2.5">
                              <div className="flex items-center justify-end gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => abrirExame(d.id, d.tipo_fila, d.link_destino)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-sus-900/15 bg-white px-2 py-1 text-[11px] font-bold text-sus-900 hover:bg-sus-900 hover:text-white"
                                  title="Abrir os dados do pedido"
                                >
                                  <ExternalLink className="h-3.5 w-3.5" />
                                  <span>Dados</span>
                                </button>
                                {!((d.tipo_fila || "").toUpperCase().includes("SANGUE") || (d.tipo_fila || "").toUpperCase().includes("LABORAT")) && (
                                  <button
                                    type="button"
                                    onClick={() => void reativarPedido(d.id)}
                                    className="inline-flex items-center gap-1 rounded-lg border border-emerald-600/30 bg-emerald-50 px-2 py-1 text-[11px] font-bold text-emerald-800 hover:bg-emerald-600 hover:text-white"
                                    title="Devolver este pedido à fila de espera"
                                  >
                                    <RotateCcw className="h-3.5 w-3.5" />
                                    <span>Reativar</span>
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Conteúdo da Aba 2: Procedimentos Já Realizados / Histórico de Execução */}
        {abaDemanda === "realizados" && (
          <div>
            {itensRealizados.length === 0 ? (
              <p className="mt-3 rounded-xl bg-sand/60 px-3 py-4 text-center text-xs text-ink/55">
                Nenhum procedimento com agendamento ou execução registrada no histórico deste paciente.
              </p>
            ) : (
              <div className="mt-4 overflow-hidden rounded-xl border border-sus-900/10 bg-white">
                <div className="flex items-center justify-between border-b border-sus-900/10 bg-emerald-50 px-4 py-2.5">
                  <div className="flex items-center gap-2">
                    <CheckCircle2 className="h-4 w-4 text-emerald-700" />
                    <h4 className="font-display text-xs font-bold uppercase tracking-wide text-emerald-950">
                      Histórico de Execuções e Procedimentos Marcados
                    </h4>
                  </div>
                  <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-bold text-emerald-800 shadow-xs">
                    {itensRealizados.length} {itensRealizados.length === 1 ? "registro" : "registros"}
                  </span>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[850px] text-left text-xs">
                    <thead>
                      <tr className="border-b border-sus-900/10 bg-sand/50 text-[11px] uppercase text-sus-900/60">
                        <th className="px-3 py-2.5">Data Execução / Agendamento</th>
                        <th className="px-3 py-2.5">Procedimento / Exame</th>
                        <th className="px-3 py-2.5">Especialidade / CBO</th>
                        <th className="px-3 py-2.5">Profissional Responsável</th>
                        <th className="px-3 py-2.5">Unidade de Saúde</th>
                        <th className="px-3 py-2.5">Status</th>
                        <th className="px-3 py-2.5">Resultado / Laudo</th>
                        <th className="px-3 py-2.5 text-right">Ação</th>
                      </tr>
                    </thead>
                    <tbody>
                      {itensRealizados
                        .slice()
                        .sort((a, b) => {
                          const da = a.realizado_em || a.data_agendada || a.data_pedido || "";
                          const db = b.realizado_em || b.data_agendada || b.data_pedido || "";
                          return db.localeCompare(da); // Mais recente primeiro
                        })
                        .map((d) => {
                          const dataRef = d.realizado_em || d.data_agendada || d.data_pedido || "";
                          const dataFmt = dataRef ? dataRef.slice(0, 10).split("-").reverse().join("/") : "—";
                          const horaFmt = d.hora_agendada ? ` · ${d.hora_agendada}` : "";

                          return (
                            <tr
                              key={d.id}
                              onClick={() => abrirExame(d.id, d.tipo_fila, d.link_destino)}
                              className="group cursor-pointer border-b border-sus-900/5 transition-colors last:border-0 hover:bg-emerald-50/50"
                              title="Clique para abrir detalhes do registro"
                            >
                              <td className="px-3 py-2.5 font-semibold text-sus-950">
                                <div>{dataFmt}{horaFmt}</div>
                                {d.realizado_em && (
                                  <span className="text-[10px] text-emerald-700 font-normal">Realizado</span>
                                )}
                                {!d.realizado_em && d.data_agendada && (
                                  <span className="text-[10px] text-blue-700 font-normal">Agendado</span>
                                )}
                              </td>
                              <td className="px-3 py-2.5 font-bold text-sus-950">
                                {d.exame || "—"}
                              </td>
                              <td className="px-3 py-2.5">
                                <span className="font-semibold text-sus-900">
                                  {d.nome_especialidade || d.especialidade || d.tipo_fila || "—"}
                                </span>
                              </td>
                              <td className="px-3 py-2.5 text-ink/75">
                                {d.medico_nome ? (
                                  <span className="inline-flex items-center gap-1 font-medium">
                                    <Stethoscope className="h-3 w-3 text-sus-900/40" />
                                    {d.medico_nome}
                                  </span>
                                ) : (
                                  <span className="text-ink/40">—</span>
                                )}
                              </td>
                              <td className="px-3 py-2.5 text-ink/75">
                                {d.unidade_nome || "—"}
                              </td>
                              <td className="px-3 py-2.5">
                                <span className={`inline-flex items-center rounded-md px-2 py-0.5 text-[11px] font-bold ${
                                  (d.status || "").toLowerCase() === "realizado"
                                    ? "bg-emerald-100 text-emerald-800"
                                    : (d.status || "").toLowerCase() === "agendado"
                                    ? "bg-blue-100 text-blue-800"
                                    : "bg-sand text-ink/75"
                                }`}>
                                  {d.status_rotulo || d.status}
                                </span>
                              </td>
                              <td className="px-3 py-2.5 text-ink/70">
                                <div className="flex flex-col gap-1 items-start">
                                  {d.resultado && d.resultado !== "Realizado" && (
                                    <span className="font-medium text-emerald-900 bg-emerald-50 px-1.5 py-0.5 rounded text-[11px]">
                                      {d.resultado}
                                    </span>
                                  )}
                                  {d.tem_laudo ? (
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        void labAbrirLaudoPdf(d.id);
                                      }}
                                      className="inline-flex items-center gap-1 rounded bg-teal/10 hover:bg-teal/20 text-teal px-2 py-0.5 text-[11px] font-bold border border-teal/30"
                                      title="Abrir laudo oficial validado em PDF"
                                    >
                                      <FileText className="h-3 w-3" />
                                      <span>Laudo Oficial (PDF)</span>
                                    </button>
                                  ) : (
                                    <span className="text-ink/40 text-[11px] italic">Sem laudo anexo</span>
                                  )}
                                </div>
                              </td>
                              <td className="px-3 py-2.5 text-right">
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    abrirExame(d.id, d.tipo_fila, d.link_destino);
                                  }}
                                  className="inline-flex items-center gap-1 rounded-lg border border-sus-900/15 bg-white px-2 py-1 text-[11px] font-bold text-sus-900 shadow-2xs transition-colors hover:bg-sus-900 hover:text-white"
                                  title="Ver detalhes da solicitação"
                                >
                                  <ExternalLink className="h-3.5 w-3.5" />
                                  <span>Ver detalhes</span>
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
            <p className="mt-3 text-[11px] text-ink/45">
              Histórico de Procedimentos: exibe procedimentos já realizados ou marcados pelo paciente com baixa automática na fila de espera.
            </p>
          </div>
        )}

        {abaDemanda === "historico" && (
          <div className="mt-3 space-y-2.5">
            {historico.length === 0 ? (
              <p className="rounded-xl border border-sus-900/10 bg-sand/30 px-4 py-6 text-center text-xs text-ink/55">
                Nenhum evento de baixa cadastral ou movimentação automática registrado para este paciente.
              </p>
            ) : (
              historico.map((h, idx) => {
                const ev = (h.tipo_evento || "").toLowerCase();
                const isObitoEv = ev.includes("obito");
                const isMudancaEv = ev.includes("mudanca");
                const isLaudoEv = ev.includes("laudo") || h.tipo_evento === "LAUDO_EXAME_REALIZADO";
                const rotulo = isObitoEv
                  ? "Baixa por Óbito"
                  : isMudancaEv
                    ? "Baixa por Mudança de Município"
                    : isLaudoEv
                      ? "✓ Laudo Laboratorial Validado"
                      : h.tipo_evento;
                const corBadge = isObitoEv
                  ? "bg-red-100 text-red-800 border-red-200"
                  : isMudancaEv
                    ? "bg-amber-100 text-amber-800 border-amber-200"
                    : isLaudoEv
                      ? "bg-emerald-100 text-emerald-800 border-emerald-300"
                      : "bg-sus-900/10 text-sus-900 border-sus-900/15";
                return (
                  <div
                    key={h.id ?? `${h.tipo_evento}-${idx}`}
                    className={`rounded-xl border p-3 text-xs shadow-2xs ${
                      isLaudoEv ? "border-emerald-300 bg-emerald-50/20" : "border-sus-900/10 bg-white"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${corBadge}`}>
                        {isLaudoEv && <FileCheck className="h-3 w-3" />}
                        {rotulo}
                      </span>
                      <span className="font-mono text-[11px] text-ink/55">
                        {fmtDataHora(h.registrado_em)}
                      </span>
                    </div>
                    {h.motivo && (
                      <p className="mt-1.5 font-semibold text-sus-950">{h.motivo}</p>
                    )}
                    {h.descricao && (
                      <p className="mt-0.5 text-ink/75">{h.descricao}</p>
                    )}
                    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-ink/55">
                      <span>Origem: <strong className="text-ink/80">{h.origem || "—"}</strong></span>
                      <span>Exames validados: <strong className="text-ink/80">{h.exames_baixados_qtd ?? 0}</strong></span>
                      {h.exames_baixados_ids && (
                        <span>Protocolo Pedido: <strong className="font-mono text-ink/80">#{h.exames_baixados_ids}</strong></span>
                      )}
                      <span>Registrado por: <strong className="text-ink/80">{h.registrado_por || "—"}</strong></span>
                    </div>

                    {/* Botão de Acesso Direto ao PDF no Prontuário */}
                    {isLaudoEv && h.exames_baixados_ids && (
                      <div className="mt-2.5 pt-2 border-t border-emerald-200/60 flex items-center justify-between">
                        <span className="text-[11px] text-emerald-800 font-medium">Documento anexado oficialmente ao histórico PEC</span>
                        <button
                          type="button"
                          onClick={() => void labAbrirLaudoPdf(Number(h.exames_baixados_ids))}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white px-2.5 py-1 text-[11px] font-bold shadow-2xs"
                        >
                          <FileText className="h-3.5 w-3.5" />
                          <span>Visualizar Laudo Oficial (PDF)</span>
                        </button>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        )}

        {abaDemanda === "financeiro" && (
          <div className="mt-3 space-y-4">
            {carregandoGastos ? (
              <p className="rounded-xl border border-sus-900/10 bg-sand/30 px-4 py-8 text-center text-xs text-ink/55">
                Carregando demonstrativo financeiro do paciente…
              </p>
            ) : !gastos || (gastos.itens || []).length === 0 ? (
              <p className="rounded-xl border border-sus-900/10 bg-sand/30 px-4 py-8 text-center text-xs text-ink/55">
                Nenhum procedimento laboratorial ou exame com custo financeiro registrado para este paciente.
              </p>
            ) : (
              <div className="space-y-4">
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 p-4 rounded-xl bg-teal/5 border border-teal/20">
                  <div className="flex items-center gap-4">
                    <div className="p-3 bg-teal/10 rounded-xl text-teal">
                      <ReceiptText className="h-6 w-6" />
                    </div>
                    <div>
                      <p className="text-[11px] font-bold uppercase tracking-wider text-teal">Total Financeiro Investido</p>
                      <p className="text-2xl font-black text-sus-950 font-mono">
                        {new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" }).format(gastos.total_gasto || 0)}
                      </p>
                      <p className="text-[10px] text-ink/60 mt-0.5">
                        {gastos.qtd_exames} exames/procedimentos realizados no sistema
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => window.print()}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white border border-sus-900/15 text-xs font-bold text-sus-950 hover:bg-sand transition shadow-xs self-start sm:self-center"
                  >
                    <Printer className="h-4 w-4 text-teal" /> Imprimir Extrato
                  </button>
                </div>

                <div className="overflow-x-auto rounded-xl border border-sus-900/10">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="bg-sand/60 text-sus-900/70 border-b border-sus-900/10 font-bold uppercase">
                        <th className="px-3 py-2.5">Data Atendimento</th>
                        <th className="px-3 py-2.5">Laboratório Prestador</th>
                        <th className="px-3 py-2.5">Procedimento SIGTAP</th>
                        <th className="px-3 py-2.5 text-right">Valor Unitário</th>
                        <th className="px-3 py-2.5 text-center">Origem Tabela</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-sus-900/10 bg-white">
                      {(gastos.itens || []).map((it, idx) => (
                        <tr key={idx} className="hover:bg-sand/20 transition-colors">
                          <td className="px-3 py-2.5 font-mono text-[11px]">
                            {it.data_agendada ? it.data_agendada.slice(0, 10).split("-").reverse().join("/") : "—"}
                          </td>
                          <td className="px-3 py-2.5 font-medium text-sus-950">{it.laboratorio_nome || "Laboratório Municipal"}</td>
                          <td className="px-3 py-2.5">
                            <span className="font-mono font-bold text-sus-950">{it.procedimento_codigo}</span> - {it.procedimento_descricao}
                          </td>
                          <td className="px-3 py-2.5 text-right font-mono font-bold text-teal">
                            {new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" }).format(it.valor_unitario || 0)}
                          </td>
                          <td className="px-3 py-2.5 text-center">
                            {it.origem_preco === "contrato_customizado" ? (
                              <span className="rounded-full bg-purple-100 px-2 py-0.5 text-[10px] font-bold text-purple-800">
                                Preço Contratual
                              </span>
                            ) : (
                              <span className="rounded-full bg-stone-100 px-2 py-0.5 text-[10px] font-semibold text-stone-700">
                                SIGTAP SUS
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    <tfoot>
                      <tr className="bg-sand/40 border-t-2 border-sus-900/20 font-bold text-sus-950 text-xs">
                        <td colSpan={3} className="px-3 py-2.5 uppercase">Total Consumido pelo Paciente</td>
                        <td className="px-3 py-2.5 text-right font-mono text-sm text-teal">
                          {new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" }).format(gastos.total_gasto || 0)}
                        </td>
                        <td className="px-3 py-2.5 text-center">—</td>
                      </tr>
                    </tfoot>
                  </table>
                </div>
              </div>
            )}
          </div>
        )}

        {abaDemanda === "rede" && (
          <div className="mt-3 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-sus-900/10 bg-sus-50 px-4 py-3">
              <div>
                <p className="text-[11px] font-bold uppercase tracking-wider text-sus-900/60">Devolutiva da Rede — RMDS / SES-MG</p>
                <p className="text-sm font-medium text-sus-950">
                  Atendimentos, exames e internações realizados em outros municípios da rede.
                </p>
              </div>
              <Badge variant="outline">{linhaTempoRede?.fonte || "RMDS / SES-MG"}</Badge>
            </div>
            {carregandoRede ? (
              <p className="rounded-xl border border-sus-900/10 bg-sand/30 px-4 py-8 text-center text-xs text-ink/55">
                Carregando linha do tempo da rede…
              </p>
            ) : !linhaTempoRede || linhaTempoRede.eventos.length === 0 ? (
              <p className="rounded-xl border border-sus-900/10 bg-sand/30 px-4 py-8 text-center text-xs text-ink/55">
                Nenhum evento externo recebido da RMDS para este paciente. Os dados aparecem aqui
                quando a SES-MG devolve atendimentos, exames ou internações da rede.
              </p>
            ) : (
              <ol className="relative space-y-3 border-l border-sus-900/15 pl-4">
                {linhaTempoRede.eventos.map((ev) => (
                  <li key={ev.id} className="relative">
                    <span className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full bg-teal ring-4 ring-white" />
                    <div className="rounded-xl border border-sus-900/10 bg-white p-3.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="font-display text-sm font-bold text-sus-950">
                          {ev.tipo_evento.replace(/_/g, " ")}
                        </p>
                        <span className="text-xs font-mono text-ink/55">
                          {ev.data_evento ? ev.data_evento.slice(0, 10).split("-").reverse().join("/") : "—"}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-ink/65">
                        {ev.estabelecimento || "Estabelecimento não informado"}
                        {ev.municipio ? ` · ${ev.municipio}` : ""}
                      </p>
                      {ev.profissional && (
                        <p className="mt-0.5 text-xs text-ink/55">
                          Profissional: {ev.profissional}{ev.cbo_codigo ? ` (CBO ${ev.cbo_codigo})` : ""}
                        </p>
                      )}
                      {ev.descricao && <p className="mt-2 text-xs text-ink/70">{ev.descricao}</p>}
                      <div className="mt-2 flex flex-wrap items-center gap-2">
                        <Badge variant={ev.status === "vinculado" ? "success" : "outline"}>{ev.status}</Badge>
                        <span className="text-[10px] font-mono text-ink/40" title={ev.hash_integridade}>
                          SHA-256 {ev.hash_integridade ? `${ev.hash_integridade.slice(0, 12)}…` : "—"}
                        </span>
                      </div>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
