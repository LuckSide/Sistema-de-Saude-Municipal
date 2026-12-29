import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  Archive,
  Bus,
  Building2,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Coins,
  Database,
  Download,
  Eye,
  EyeOff,
  FileArchive,
  FlaskConical,
  GitBranch,
  History,
  ImagePlus,
  Layers,
  ListOrdered,
  Loader2,
  Lock,
  MessageCircle,
  Plus,
  RefreshCw,
  Save,
  Search,
  Send,
  Server,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Terminal,
  Trash2,
  UploadCloud,
  Users,
  X,
} from "lucide-react";
import { Badge, Button, Card, Input, Label, Select } from "../components/ui/primitives";
import { useAuth } from "../hooks/useAuth";
import { useUndo } from "../components/UndoToast";
import { useConfirm } from "../components/ConfirmDialog";
import Medicos from "./Medicos";
import UnidadesSaude from "./UnidadesSaude";
import GestaoFilas from "./GestaoFilas";
import GerenciamentoDados from "./GerenciamentoDados";
import { normalizarBusca } from "../utils/busca";
import ImportacaoMassaDocumentos from "../components/ImportacaoMassaDocumentos";
import CompressaoDocumentos from "../components/CompressaoDocumentos";
import {
  confirmarImportacaoContratoLocal,
  exportarBackup,
  fetchCnesStatus,
  fetchExamesPermitidos,
  fetchIntegracoes,
  fetchPecResetPreview,
  fetchPecSyncLogs,
  fetchPecSyncStatus,
  fetchRndsEnvios,
  fetchRndsProntidao,
  fetchRndsStatus,
  fetchRmds,
  fetchRmdsRemessas,
  fetchRmdsStatus,
  fetchSettings,
  diagnosticarConflitosCodigos,
  gerarRemessaRmds,
  baixarBlob,
  baixarRemessaRmds,
  reprocessarRndsEnvio,
  saveRmds,
  testarRmdsConexao,
  testarRndsConexao,
  enviarRemessaRmds,
  resolverConflitosCodigos,
  importarArquivoCnes,
  importarCertificadoPfxRnds,
  importarFilas,
  importarViagensCarro,
  labSigtap,
  labSigtapCriar,
  limparDuplicadosPec,
  pagData,
  previewImportacaoContratoLocal,
  resetarERessincronizarPec,
  restaurarBackup,
  salvarExamesPermitidos,
  salvarPecSyncConfig,
  savePec,
  saveRnds,
  saveSettings,
  uploadSettingsBrasao,
  deleteSettingsBrasao,
  sincronizarCnesOnline,
  sincronizarPecPacientes,
  testarPec,
  updateStatus,
  validarRnds,
  whatsappLogs,
  whatsappObterConfig,
  whatsappSalvarConfig,
  whatsappTestar,
  type CnesSyncResumo,
  type CnesSyncStatus,
  type ContratoLocalPreviewItem,
  type ContratoLocalPreviewOut,
  type ExamePermitidoItem,
  type DiagnosticoConflitosCodigos,
  type ImportFilasOut,
  type ImportViagensCarroOut,
  type Integracoes,
  type PecResetPreview,
  type PecSyncLogItem,
  type PecSyncStatus,
  type RndsEnvioLog,
  type RndsProntidao,
  type RndsStatus,
  type RndsTesteConexao,
  type RmdsConfig,
  type RmdsRemessa,
  type RmdsTeste,
  type SigtapProc,
  type UpdateStatus,
  type WhatsAppConfig,
  type WhatsAppLogItem,
} from "../services/api";

type Aba = "geral" | "gestao_filas" | "filas" | "pec" | "rnds" | "rmds" | "whatsapp" | "exames" | "medicos" | "unidades" | "dados" | "backup";
const ABAS: { id: Aba; rotulo: string }[] = [
  { id: "geral", rotulo: "Geral" },
  { id: "gestao_filas", rotulo: "Tipos de Serviço & Regras CBO" },
  { id: "filas", rotulo: "Importar dados" },
  { id: "pec", rotulo: "PEC / e-SUS APS" },
  { id: "rnds", rotulo: "RNDS" },
  { id: "rmds", rotulo: "RMDS (SES-MG)" },
  { id: "whatsapp", rotulo: "WhatsApp / Notificações" },
  { id: "exames", rotulo: "Procedimentos / Exames Permitidos" },
  { id: "medicos", rotulo: "Profissionais de Saúde" },
  { id: "unidades", rotulo: "Unidades de Saúde e PSFs" },
  { id: "dados", rotulo: "Gerenciamento de Dados" },
  { id: "backup", rotulo: "Backup e Restauração" },
];

function msgErro(e: unknown, padrao: string): string {
  const d = (e as { response?: { status?: number; data?: { detail?: unknown } } }).response;
  if (d?.status === 401) return "Sessão expirada. Entre novamente.";
  if (d?.status === 403) return "Sem permissão ou troca de senha pendente.";
  if (typeof d?.data?.detail === "string" && d.data.detail) return d.data.detail;
  return padrao;
}

export default function Configuracoes() {
  const { user, can } = useAuth();
  const { confirmar } = useConfirm();
  const [params, setParams] = useSearchParams();

  if (params.get("aba") === "laboratorios") {
    return <Navigate to="/prestadores?aba=laboratorios" replace />;
  }

  // Abas condicionais à matriz (pai "integracoes" implica as 4 via can()).
  // "usuarios" mantém acesso à Geral como antes da granularidade.
  // Médicos/PSFs exigem "usuarios" (mesma regra das telas standalone —
  // nada é concedido a quem não tinha).
  const abasVisiveis = ABAS.filter((a) => {
    if (a.id === "geral") return can("cfg_geral");
    if (a.id === "gestao_filas") return can("cfg_filas");
    if (a.id === "filas") return can("cfg_importar") || can("cfg_filas");
    if (a.id === "pec") return can("cfg_pec");
    if (a.id === "rmds") return can("cfg_rmds") || can("cfg_rnds");
    if (a.id === "whatsapp") return can("cfg_whatsapp");
    if (a.id === "exames") return can("cfg_exames");
    if (a.id === "medicos") return can("cfg_medicos");
    if (a.id === "unidades") return can("cfg_unidades");
    if (a.id === "dados") return !!user?.is_superuser || can("cfg_dados");
    if (a.id === "backup") return !!user?.is_superuser || can("cfg_backup");
    return can("cfg_rnds");
  });
  const normalizarAbaParam = (raw: string | null): Aba => {
    if (!raw) return "geral";
    if (raw === "servicos" || raw === "tipos_servico") return "gestao_filas";
    if (raw === "importar" || raw === "importar_dados" || raw === "dados_import") return "filas";
    return raw as Aba;
  };
  const pedida = normalizarAbaParam(params.get("aba"));
  const inicial: Aba = abasVisiveis.some((a) => a.id === pedida)
    ? pedida
    : (abasVisiveis[0]?.id ?? "geral");
  const [aba, setAba] = useState<Aba>(inicial);

  useEffect(() => {
    const p = normalizarAbaParam(params.get("aba"));
    if (abasVisiveis.some((a) => a.id === p) && p !== aba) {
      setAba(p);
    }
  }, [params, abasVisiveis, aba]);

  function trocar(a: Aba) {
    setAba(a);
    setParams(a === "geral" ? {} : { aba: a }, { replace: true });
  }

  return (
    <div>
      <h1 className="font-display text-2xl font-extrabold text-sus-950">Configurações do sistema</h1>
      <p className="mb-4 mt-1 text-sm text-ink/55">
        Módulo administrativo único: município e marca, importação de dados, PEC, RNDS e backup do sistema.
      </p>
      <div className="mb-4 flex flex-wrap gap-2">
        {abasVisiveis.map((a) => (
          <button
            key={a.id}
            onClick={() => trocar(a.id)}
            className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-sm font-bold transition ${
              aba === a.id ? "bg-sus-900 text-white" : "border border-sus-900/15 text-sus-900 hover:bg-sand"
            }`}
          >
            {a.id === "gestao_filas" && <ListOrdered className="h-4 w-4" />}
            {a.id === "whatsapp" && <MessageCircle className="h-4 w-4" />}
            {a.id === "exames" && <FlaskConical className="h-4 w-4" />}
            {a.id === "dados" && <Database className="h-4 w-4" />}
            {a.id === "backup" && <Database className="h-4 w-4" />}
            {a.rotulo}
          </button>
        ))}
      </div>
      {aba === "geral" && <AbaGeral />}
      {aba === "gestao_filas" && <GestaoFilas />}
      {aba === "filas" && <AbaFilas />}
      {aba === "pec" && <AbaPec />}
      {aba === "rnds" && <AbaRnds />}
      {aba === "rmds" && <AbaRmds />}
      {aba === "whatsapp" && <AbaWhatsApp />}
      {aba === "exames" && <AbaExamesPermitidos />}
      {aba === "medicos" && <Medicos />}
      {aba === "unidades" && <UnidadesSaude />}
      {aba === "dados" && <GerenciamentoDados />}
      {aba === "backup" && <AbaBackup />}
    </div>
  );
}

function formatarOrigemCnes(origem?: string | null): string {
  const o = (origem || "").trim().toUpperCase();
  if (!o) return "—";
  if (o.includes("DEMAS") || o.includes("API") || o.includes("ONLINE")) return "API DEMAS";
  if (o.includes("ZIP")) return "Arquivo ZIP";
  if (o.includes("XML")) return "Arquivo XML";
  if (o.includes("BCK")) return "Arquivo BCK";
  return origem || "—";
}

function badgeStatusCnes(status?: string | null) {
  const s = (status || "").trim().toUpperCase();
  if (s === "SUCESSO" || s === "OK") {
    return (
      <Badge variant="success" className="gap-1">
        <CheckCircle2 className="h-3 w-3" />
        SUCESSO
      </Badge>
    );
  }
  if (s === "ERRO") {
    return (
      <Badge variant="danger" className="gap-1">
        <AlertTriangle className="h-3 w-3" />
        ERRO
      </Badge>
    );
  }
  return <Badge variant="outline">Nunca sincronizado</Badge>;
}

// ---------- Geral: município + marca + BPA/SIA + versão ----------
function AbaGeral() {
  const { confirmar } = useConfirm();
  const [cidade, setCidade] = useState("Guapé");
  const [uf, setUf] = useState("MG");
  const [subtitulo, setSubtitulo] = useState("Secretaria Municipal");
  const [brasao, setBrasao] = useState("");
  const [icone, setIcone] = useState("");
  const [enviandoBrasao, setEnviandoBrasao] = useState(false);
  // Ordem de Circulação de Veículos: identidade do documento impresso
  const [ordemCabecalhoAtivo, setOrdemCabecalhoAtivo] = useState(true);
  const [ordemBrasaoAtivo, setOrdemBrasaoAtivo] = useState(true);
  const [ordemPrefeitura, setOrdemPrefeitura] = useState("");
  const [ordemDepartamento, setOrdemDepartamento] = useState("");

  // Parâmetros Institucionais BPA / SIA (DATASUS)
  const [codigoIbge, setCodigoIbge] = useState("312810");
  const [ibgeSalvo, setIbgeSalvo] = useState("312810");
  const [cepPadrao, setCepPadrao] = useState("37177000");
  const [cnpjOrgaoGestor, setCnpjOrgaoGestor] = useState("18239616000185");
  const [nomeOrgaoGestor, setNomeOrgaoGestor] = useState("SMS GUAPE");
  const [siglaOrgaoGestor, setSiglaOrgaoGestor] = useState("312810");
  const [nomeOrgaoDestino, setNomeOrgaoDestino] = useState("SECRETARIA MUNICIPAL DE SAUDE");
  const [tipoOrgaoDestino, setTipoOrgaoDestino] = useState("M");
  const [cnesSmsPadrao, setCnesSmsPadrao] = useState("2146479");
  const [cnesTfdPadrao, setCnesTfdPadrao] = useState("2147092");
  const [cnsResponsavelTfd, setCnsResponsavelTfd] = useState("703403201915616");
  const [cboResponsavelTfd, setCboResponsavelTfd] = useState("225142");
  const [cnesLabPadrao, setCnesLabPadrao] = useState("2172909");
  const [cnsResponsavelLab, setCnsResponsavelLab] = useState("700508575563459");
  const [cboResponsavelLab, setCboResponsavelLab] = useState("223415");

  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [upd, setUpd] = useState<UpdateStatus | null>(null);
  const [updChecking, setUpdChecking] = useState(false);
  const [conflitosDiag, setConflitosDiag] = useState<DiagnosticoConflitosCodigos | null>(null);
  const [conflitosBusy, setConflitosBusy] = useState(false);
  const [conflitosErro, setConflitosErro] = useState("");
  const [conflitosOk, setConflitosOk] = useState("");

  // Integração CNES
  const [cnesStatus, setCnesStatus] = useState<CnesSyncStatus | null>(null);
  const [cnesStatusLoading, setCnesStatusLoading] = useState(true);
  const [cnesSyncBusy, setCnesSyncBusy] = useState(false);
  const [cnesImportBusy, setCnesImportBusy] = useState(false);
  const [cnesArquivo, setCnesArquivo] = useState<File | null>(null);
  const [cnesDryRun, setCnesDryRun] = useState(false);
  const [cnesResumo, setCnesResumo] = useState<CnesSyncResumo | null>(null);
  const [cnesErro, setCnesErro] = useState("");
  const [cnesOk, setCnesOk] = useState("");
  const [cnesAvisosAbertos, setCnesAvisosAbertos] = useState(false);
  const cnesInputRef = useRef<HTMLInputElement>(null);

  async function carregarCnesStatus() {
    setCnesStatusLoading(true);
    try {
      const st = await fetchCnesStatus();
      setCnesStatus(st);
    } catch {
      // Mantém estado atual caso status ainda não esteja disponível
    } finally {
      setCnesStatusLoading(false);
    }
  }

  useEffect(() => {
    fetchSettings()
      .then((s) => {
        const ibgeCarregado = (s.codigo_ibge || "").trim() || "312810";
        setCidade((s.cidade || "").trim() || "Guapé");
        setUf(((s.uf || "").trim().toUpperCase() || "MG").slice(0, 2));
        setSubtitulo((s.subtitulo || "").trim() || "Secretaria Municipal");
        setBrasao((s.brasao_url || "").trim());
        setIcone((s.icone_url || "").trim());
        setOrdemCabecalhoAtivo(s.ordem_cabecalho_ativo !== false);
        setOrdemBrasaoAtivo(s.ordem_brasao_ativo !== false);
        setOrdemPrefeitura((s.ordem_prefeitura || "").trim());
        setOrdemDepartamento((s.ordem_departamento || "").trim());
        setCodigoIbge(ibgeCarregado);
        setIbgeSalvo(ibgeCarregado);
        setCepPadrao((s.cep_padrao || "").trim() || "37177000");
        setCnpjOrgaoGestor((s.cnpj_orgao_gestor || "").trim() || "18239616000185");
        setNomeOrgaoGestor((s.nome_orgao_gestor || "").trim() || "SMS GUAPE");
        setSiglaOrgaoGestor((s.sigla_orgao_gestor || "").trim() || "312810");
        setNomeOrgaoDestino((s.nome_orgao_destino || "").trim() || "SECRETARIA MUNICIPAL DE SAUDE");
        setTipoOrgaoDestino((s.tipo_orgao_destino || "").trim().toUpperCase() || "M");
        setCnesSmsPadrao((s.cnes_sms_padrao || "").trim() || "2146479");
        setCnesTfdPadrao((s.cnes_tfd_padrao || "").trim() || "2147092");
        setCnsResponsavelTfd((s.cns_responsavel_tfd || "").trim() || "703403201915616");
        setCboResponsavelTfd((s.cbo_responsavel_tfd || "").trim() || "225142");
        setCnesLabPadrao((s.cnes_lab_padrao || "").trim() || "2172909");
        setCnsResponsavelLab((s.cns_responsavel_lab || "").trim() || "700508575563459");
        setCboResponsavelLab((s.cbo_responsavel_lab || "").trim() || "223415");
      })
      .catch((e: unknown) => {
        const st = (e as { response?: { status?: number } }).response?.status;
        if (st === 401) setErro("Sessão expirada. Entre novamente.");
        else if (st === 403) setErro("Sem permissão ou troca de senha pendente.");
        else setErro("Falha ao carregar configurações. Tente recarregar.");
      })
      .finally(() => setLoading(false));
    updateStatus(false).then(setUpd).catch(() => {});
    carregarCnesStatus();
  }, []);

  async function salvar() {
    setErro("");
    setOk("");
    if (cidade.trim().length < 2) {
      setErro("Nome da cidade inválido.");
      return;
    }
    setBusy(true);
    try {
      const s = await saveSettings({
        cidade: cidade.trim(),
        uf: uf.trim().toUpperCase().slice(0, 2) || "MG",
        subtitulo: subtitulo.trim() || "Secretaria Municipal",
        brasao_url: brasao.trim(),
        icone_url: icone.trim(),
        ordem_cabecalho_ativo: ordemCabecalhoAtivo,
        ordem_brasao_ativo: ordemBrasaoAtivo,
        ordem_prefeitura: ordemPrefeitura.trim(),
        ordem_departamento: ordemDepartamento.trim(),
        codigo_ibge: codigoIbge.replace(/\D/g, "").slice(0, 7) || "312810",
        cep_padrao: cepPadrao.replace(/\D/g, "").slice(0, 8) || "37177000",
        cnpj_orgao_gestor: cnpjOrgaoGestor.replace(/\D/g, "").slice(0, 14) || "18239616000185",
        nome_orgao_gestor: nomeOrgaoGestor.trim().toUpperCase().slice(0, 30) || "SMS GUAPE",
        sigla_orgao_gestor: siglaOrgaoGestor.trim().toUpperCase().slice(0, 6) || "312810",
        nome_orgao_destino: nomeOrgaoDestino.trim().toUpperCase().slice(0, 40) || "SECRETARIA MUNICIPAL DE SAUDE",
        tipo_orgao_destino: tipoOrgaoDestino === "E" ? "E" : "M",
        cnes_sms_padrao: cnesSmsPadrao.replace(/\D/g, "").slice(0, 7) || "2146479",
        cnes_tfd_padrao: cnesTfdPadrao.replace(/\D/g, "").slice(0, 7) || "2147092",
        cns_responsavel_tfd: cnsResponsavelTfd.replace(/\D/g, "").slice(0, 15) || "703403201915616",
        cbo_responsavel_tfd: cboResponsavelTfd.replace(/\D/g, "").slice(0, 6) || "225142",
        cnes_lab_padrao: cnesLabPadrao.replace(/\D/g, "").slice(0, 7) || "2172909",
        cns_responsavel_lab: cnsResponsavelLab.replace(/\D/g, "").slice(0, 15) || "700508575563459",
        cbo_responsavel_lab: cboResponsavelLab.replace(/\D/g, "").slice(0, 6) || "223415",
      });
      const ibgeAtualizado = s.codigo_ibge || "312810";
      setCidade(s.cidade);
      setUf(s.uf);
      setSubtitulo(s.subtitulo);
      setBrasao(s.brasao_url || "");
      setIcone(s.icone_url || "");
      setOrdemCabecalhoAtivo(s.ordem_cabecalho_ativo !== false);
      setOrdemBrasaoAtivo(s.ordem_brasao_ativo !== false);
      setOrdemPrefeitura((s.ordem_prefeitura || "").trim());
      setOrdemDepartamento((s.ordem_departamento || "").trim());
      setCodigoIbge(ibgeAtualizado);
      setIbgeSalvo(ibgeAtualizado);
      setCepPadrao(s.cep_padrao || "37177000");
      setCnpjOrgaoGestor(s.cnpj_orgao_gestor || "18239616000185");
      setNomeOrgaoGestor(s.nome_orgao_gestor || "SMS GUAPE");
      setSiglaOrgaoGestor(s.sigla_orgao_gestor || "312810");
      setNomeOrgaoDestino(s.nome_orgao_destino || "SECRETARIA MUNICIPAL DE SAUDE");
      setTipoOrgaoDestino(s.tipo_orgao_destino || "M");
      setCnesSmsPadrao(s.cnes_sms_padrao || "2146479");
      setCnesTfdPadrao(s.cnes_tfd_padrao || "2147092");
      setCnsResponsavelTfd(s.cns_responsavel_tfd || "703403201915616");
      setCboResponsavelTfd(s.cbo_responsavel_tfd || "225142");
      setCnesLabPadrao(s.cnes_lab_padrao || "2172909");
      setCnsResponsavelLab(s.cns_responsavel_lab || "700508575563459");
      setCboResponsavelLab(s.cbo_responsavel_lab || "223415");
      setOk(`Configurações de ${s.cidade} (${s.uf}) e parâmetros BPA/SIA atualizados com sucesso.`);
      await carregarCnesStatus();
    } catch (e: unknown) {
      setErro(msgErro(e, "Erro ao salvar. Confira os campos e tente de novo."));
    } finally {
      setBusy(false);
    }
  }

  const ibgeFormLimpo = codigoIbge.replace(/\D/g, "");
  const ibgeSalvoLimpo = (cnesStatus?.codigo_ibge || ibgeSalvo || "").replace(/\D/g, "");
  const ibgeIncompleto = ibgeFormLimpo.length < 6;
  const ibgeAlteradoNaoSalvo = ibgeFormLimpo !== (ibgeSalvo || "").replace(/\D/g, "");
  const resumoSalvoValido =
    cnesStatus?.ultimo_resumo && typeof cnesStatus.ultimo_resumo.unidades_criadas === "number"
      ? cnesStatus.ultimo_resumo
      : null;
  const resumoExibido = cnesResumo ?? resumoSalvoValido;

  async function handleSincronizarCnes() {
    setCnesErro("");
    setCnesOk("");
    if (ibgeSalvoLimpo.length < 6) {
      setCnesErro("Configure e salve um Código IBGE válido (6 ou 7 dígitos) antes de sincronizar com o CNES.");
      return;
    }
    const confirmado = await confirmar({
      titulo: "Sincronizar cadastros com o CNES (DEMAS)?",
      descricao: (
        <div className="space-y-2">
          <p>
            Os dados oficiais do município (IBGE <strong className="font-mono">{ibgeSalvoLimpo}</strong>) serão consultados no CNES (DEMAS).
          </p>
          <p>
            Unidades de saúde, profissionais, CBOs, serviços e equipes (INE) existentes serão enriquecidos e atualizados{" "}
            <strong>sem duplicar cadastros</strong>.
          </p>
        </div>
      ),
      textoConfirmar: "Sim, sincronizar com o CNES",
      variante: "primary",
    });
    if (!confirmado) return;

    setCnesSyncBusy(true);
    try {
      const res = await sincronizarCnesOnline(false);
      setCnesResumo(res);
      setCnesAvisosAbertos(false);
      setCnesOk(
        `Sincronização CNES concluída (${formatarOrigemCnes(res.origem)} · IBGE ${res.codigo_ibge}).`
      );
      await carregarCnesStatus();
    } catch (e: unknown) {
      setCnesErro(msgErro(e, "Falha ao sincronizar com o CNES (DEMAS)."));
      await carregarCnesStatus();
    } finally {
      setCnesSyncBusy(false);
    }
  }

  async function handleImportarCnes() {
    setCnesErro("");
    setCnesOk("");
    if (!cnesArquivo) {
      setCnesErro("Selecione um arquivo CNES (.zip, .xml ou .bck) antes de importar.");
      return;
    }
    if (!cnesDryRun) {
      const confirmado = await confirmar({
        titulo: "Importar arquivo CNES para o banco?",
        descricao: (
          <div className="space-y-2">
            <p>
              O arquivo <strong className="font-mono">{cnesArquivo.name}</strong> será importado e gravado no banco de dados.
            </p>
            <p>
              Unidades, profissionais e serviços existentes serão enriquecidos e atualizados{" "}
              <strong>sem duplicar cadastros</strong>. Para simular antes sem gravar, marque o{" "}
              <em>Modo Prévia</em>.
            </p>
          </div>
        ),
        textoConfirmar: "Sim, importar e gravar",
        variante: "warning",
      });
      if (!confirmado) return;
    }

    setCnesImportBusy(true);
    try {
      const res = await importarArquivoCnes(cnesArquivo, cnesDryRun);
      setCnesResumo(res);
      setCnesAvisosAbertos(false);
      if (res.dry_run ?? cnesDryRun) {
        setCnesOk(
          `Prévia concluída para ${cnesArquivo.name} — nenhuma alteração foi gravada no banco.`
        );
      } else {
        setCnesOk(
          `Arquivo CNES ${cnesArquivo.name} importado com sucesso (${formatarOrigemCnes(res.origem)}).`
        );
        await carregarCnesStatus();
      }
    } catch (e: unknown) {
      setCnesErro(msgErro(e, "Falha ao importar arquivo CNES."));
      if (!cnesDryRun) {
        await carregarCnesStatus();
      }
    } finally {
      setCnesImportBusy(false);
    }
  }

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <div className="space-y-4">
        <Card className="p-6">
          <p className="mb-4 flex items-center gap-2 font-display text-base font-bold text-sus-950">
            <Building2 className="h-5 w-5" /> Município e Identidade Visual
          </p>
          {loading ? (
            <p className="text-sm text-ink/50">Carregando…</p>
          ) : (
            <div className="space-y-3">
              <div>
                <Label>Nome da cidade / município *</Label>
                <Input value={cidade} onChange={(e) => setCidade(e.target.value)} placeholder="Ex: Guapé" />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label>UF</Label>
                  <Input value={uf} onChange={(e) => setUf(e.target.value.toUpperCase().slice(0, 2))} placeholder="MG" maxLength={2} />
                </div>
                <div>
                  <Label>Subtítulo</Label>
                  <Input value={subtitulo} onChange={(e) => setSubtitulo(e.target.value)} placeholder="Secretaria Municipal" />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label>Código IBGE (6 ou 7 dígitos)</Label>
                  <Input value={codigoIbge} onChange={(e) => setCodigoIbge(e.target.value.replace(/\D/g, ""))} placeholder="312810" maxLength={7} />
                </div>
                <div>
                  <Label>CEP Padrão</Label>
                  <Input value={cepPadrao} onChange={(e) => setCepPadrao(e.target.value.replace(/\D/g, ""))} placeholder="37177000" maxLength={8} />
                </div>
              </div>
            </div>
          )}
        </Card>

        <Card className="p-6">
          <p className="mb-1 flex items-center gap-2 font-display text-base font-bold text-sus-950">
            <ImagePlus className="h-5 w-5" /> Marca: brasão e ícone
          </p>
          <p className="mb-4 text-xs text-ink/55">
            Brasão aparece no menu lateral e no login; ícone substitui o favicon gerado.
            Use URL https://… ou data:image/…. Vazio mantém o padrão.
          </p>
          <div className="space-y-3">
            <div className="rounded-xl border border-sus-900/10 bg-sand/40 p-3">
              <Label>Enviar imagem do brasão (fica no servidor, não no código)</Label>
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/gif"
                  onChange={async (e) => {
                    const arq = e.target.files?.[0];
                    e.target.value = "";
                    if (!arq) return;
                    setErro("");
                    setOk("");
                    setEnviandoBrasao(true);
                    try {
                      const s = await uploadSettingsBrasao(arq);
                      setBrasao(s.brasao_url || "");
                      setOk("Brasão enviado para o servidor.");
                    } catch (err: unknown) {
                      const d = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
                      setErro(typeof d === "string" ? d : "Falha ao enviar o brasão.");
                    } finally {
                      setEnviandoBrasao(false);
                    }
                  }}
                  disabled={enviandoBrasao}
                  className="text-xs"
                />
                {brasao.trim() === "/api/settings/brasao" && (
                  <Button
                    type="button"
                    variant="outline"
                    disabled={enviandoBrasao}
                    onClick={async () => {
                      setErro("");
                      setOk("");
                      setEnviandoBrasao(true);
                      try {
                        await deleteSettingsBrasao();
                        setBrasao("");
                        setOk("Brasão removido do servidor.");
                      } catch {
                        setErro("Falha ao remover o brasão.");
                      } finally {
                        setEnviandoBrasao(false);
                      }
                    }}
                    className="text-xs"
                  >
                    Remover brasão
                  </Button>
                )}
              </div>
              <p className="mt-1.5 text-[11px] text-ink/55">
                PNG, JPG ou GIF até 3 MB. Também pode informar uma URL https abaixo.
              </p>
            </div>
            <div>
              <Label>URL do brasão / logo</Label>
              <Input value={brasao} onChange={(e) => setBrasao(e.target.value)} placeholder="https://… ou /api/settings/brasao" autoComplete="off" />
            </div>
            <div>
              <Label>URL do ícone (favicon)</Label>
              <Input value={icone} onChange={(e) => setIcone(e.target.value)} placeholder="https://… .png/.svg" autoComplete="off" />
            </div>
            {(brasao.trim() || icone.trim()) && (
              <div className="flex items-center gap-3 rounded-xl bg-sand px-3 py-2">
                {brasao.trim() && <img src={brasao.trim()} alt="Prévia do brasão" className="h-10 w-10 rounded-lg bg-white object-contain p-0.5" />}
                {icone.trim() && <img src={icone.trim()} alt="Prévia do ícone" className="h-8 w-8 rounded-lg bg-white object-contain p-0.5" />}
                <span className="text-xs text-ink/55">Prévia — salva junto com as configurações abaixo.</span>
              </div>
            )}
          </div>
        </Card>

        <Card className="p-6">
          <p className="mb-1 flex items-center gap-2 font-display text-base font-bold text-sus-950">
            <Bus className="h-5 w-5" /> Ordem de Circulação de Veículos
          </p>
          <p className="mb-4 text-xs text-ink/55">
            Identificação impressa (ou baixada em Word) na Ordem de Circulação de cada viagem.
            Fica salva no banco do sistema — não faz parte do código do aplicativo. Desligue o
            cabeçalho para imprimir a ordem sem identificação do município.
          </p>
          <div className="space-y-3">
            <label className="flex items-start gap-2.5 rounded-xl border border-sus-900/10 bg-sand/40 p-3 cursor-pointer">
              <input
                type="checkbox"
                checked={ordemCabecalhoAtivo}
                onChange={(e) => setOrdemCabecalhoAtivo(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                <span className="block text-xs font-bold text-sus-950">
                  Imprimir cabeçalho do município (prefeitura e estado)
                </span>
                <span className="mt-0.5 block text-[11px] text-ink/60">
                  Usa o nome da prefeitura abaixo e o estado da UF configurada acima.
                </span>
              </span>
            </label>
            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <Label>Nome da prefeitura</Label>
                <Input
                  value={ordemPrefeitura}
                  onChange={(e) => setOrdemPrefeitura(e.target.value)}
                  placeholder={`Prefeitura Municipal de ${cidade || "…"}`}
                  maxLength={120}
                />
                <p className="mt-1 text-[11px] text-ink/55">
                  Em branco usa “Prefeitura Municipal de {cidade || "…"}”.
                </p>
              </div>
              <div>
                <Label>Departamento padrão</Label>
                <Input
                  value={ordemDepartamento}
                  onChange={(e) => setOrdemDepartamento(e.target.value)}
                  placeholder="Ex.: Secretaria Municipal de Saúde"
                  maxLength={120}
                />
                <p className="mt-1 text-[11px] text-ink/55">
                  Usado quando a viagem não define o próprio departamento.
                </p>
              </div>
            </div>
            <label className="flex items-start gap-2.5 rounded-xl border border-sus-900/10 bg-sand/40 p-3 cursor-pointer">
              <input
                type="checkbox"
                checked={ordemBrasaoAtivo}
                onChange={(e) => setOrdemBrasaoAtivo(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                <span className="block text-xs font-bold text-sus-950">Incluir brasão no cabeçalho</span>
                <span className="mt-0.5 block text-[11px] text-ink/60">
                  Usa a imagem do campo “URL do brasão / logo” acima.
                </span>
              </span>
            </label>
          </div>
        </Card>

        <Card className="p-6">
          <p className="mb-1 flex items-center gap-2 font-display text-base font-bold text-sus-950">
            <GitBranch className="h-5 w-5" /> Versão do Sistema e GitHub
          </p>
          <p className="mb-4 text-xs text-ink/55">
            Verifica se há uma versão mais recente publicada no repositório oficial. As atualizações são executadas exclusivamente via script no terminal do servidor.
          </p>
          {upd ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className={`rounded-full px-3 py-1 text-xs font-bold ${upd.atual ? "bg-teal/15 text-teal" : "bg-amber-100 text-amber-900"}`}>
                  {upd.atual ? "Atualizado" : "Nova atualização disponível no GitHub"}
                </span>
                <span className="font-mono text-xs text-ink/60">
                  v{upd.versao} · local {upd.commit_local ?? "sem-git"} → remoto {upd.commit_remoto ?? "?"}
                </span>
              </div>
              <p className="text-xs text-ink/55">
                {upd.repo}@{upd.branch}
                {upd.release ? ` · release ${upd.release}` : ""}
                {upd.erro ? ` · ${upd.erro}` : ""}
              </p>
              {upd.tem_atualizacao && (
                <div className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
                  <p className="font-bold flex items-center gap-1.5 mb-1">
                    <Terminal className="h-4 w-4" /> Atualização disponível no GitHub
                  </p>
                  <p>
                    Existe um commit mais recente no repositório remoto. Para aplicar a atualização com segurança, acesse o servidor via SSH/terminal e execute o script de atualização (ex: <code className="rounded bg-amber-100 px-1 py-0.5 font-mono">./deploy.sh</code>).
                  </p>
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                <button
                  disabled={updChecking}
                  onClick={async () => {
                    setUpdChecking(true);
                    const s = await updateStatus(true).catch(() => null);
                    if (s) setUpd(s);
                    setUpdChecking(false);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-sus-900/15 px-3 py-2 text-xs font-bold text-sus-900 hover:bg-sand disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${updChecking ? "animate-spin" : ""}`} />
                  {updChecking ? "Verificando…" : "Verificar atualizações no GitHub"}
                </button>
              </div>
            </div>
          ) : (
            <p className="text-sm text-ink/50">Verificando versão…</p>
          )}
        </Card>

        <Card className="p-6">
          <p className="mb-1 flex items-center gap-2 font-display text-base font-bold text-sus-950">
            <Sparkles className="h-5 w-5 text-teal" /> Códigos de Solicitações e Exames de Sangue
          </p>
          <p className="mb-4 text-xs text-ink/55">
            Analisa códigos duplicados, colisões entre módulos e protocolos legados muito longos de exames de sangue, padronizando para o formato compacto <code className="font-mono">SL-XXXXXX</code> sem perda de histórico.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={conflitosBusy}
              onClick={async () => {
                setConflitosBusy(true);
                setConflitosErro("");
                setConflitosOk("");
                try {
                  const res = await diagnosticarConflitosCodigos();
                  setConflitosDiag(res);
                } catch (e: unknown) {
                  setConflitosErro(msgErro(e, "Falha ao analisar códigos de solicitação."));
                } finally {
                  setConflitosBusy(false);
                }
              }}
              className="text-xs"
            >
              <Search className="h-3.5 w-3.5" /> {conflitosBusy ? "Analisando…" : "Analisar Conflitos"}
            </Button>
            <Button
              type="button"
              disabled={conflitosBusy}
              onClick={async () => {
                setConflitosBusy(true);
                setConflitosErro("");
                setConflitosOk("");
                try {
                  const res = await resolverConflitosCodigos();
                  setConflitosDiag(res);
                  setConflitosOk(
                    res.total_atualizados > 0
                      ? `${res.total_atualizados} código(s) corrigido(s)/padronizado(s) com sucesso (${res.atualizados_tfd} TFD, ${res.atualizados_lab} Laboratório).`
                      : "Nenhum conflito ou código legado longo pendente encontrado."
                  );
                } catch (e: unknown) {
                  setConflitosErro(msgErro(e, "Falha ao resolver conflitos de códigos."));
                } finally {
                  setConflitosBusy(false);
                }
              }}
              className="text-xs bg-teal hover:bg-teal/90 text-white"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${conflitosBusy ? "animate-spin" : ""}`} />
              {conflitosBusy ? "Resolvendo…" : "Resolver Conflitos de Códigos"}
            </Button>
          </div>
          {conflitosErro && <p className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-xs font-medium text-red-700">{conflitosErro}</p>}
          {conflitosOk && <p className="mt-3 rounded-xl bg-teal/10 px-3 py-2 text-xs font-medium text-teal">{conflitosOk}</p>}
          {conflitosDiag && (
            <div className="mt-3 rounded-xl border border-sus-900/10 bg-sand/40 p-3 text-xs space-y-1.5">
              <p className="font-bold text-sus-950">
                {conflitosDiag.aplicado ? "Resultado da padronização:" : "Diagnóstico atual:"}{" "}
                <span className={conflitosDiag.total_pendencias > 0 && !conflitosDiag.aplicado ? "text-amber-700" : "text-teal"}>
                  {conflitosDiag.aplicado
                    ? `${conflitosDiag.total_atualizados} registro(s) atualizado(s)`
                    : `${conflitosDiag.total_pendencias} pendência(s) encontrada(s)`}
                </span>
              </p>
              <p className="text-[11px] text-ink/70">
                Duplicados TFD: <b>{conflitosDiag.duplicados_tfd}</b> · Vazios TFD: <b>{conflitosDiag.vazios_tfd}</b> · Duplicados Lab: <b>{conflitosDiag.duplicados_lab}</b> · Códigos longos/vazios Lab: <b>{conflitosDiag.longos_lab}</b> · Colisões cruzadas: <b>{conflitosDiag.colisoes_cruzadas}</b>
              </p>
              {conflitosDiag.exemplos.length > 0 && (
                <div className="max-h-28 overflow-y-auto rounded-lg border border-sus-900/10 bg-white p-2 text-[10px] font-mono space-y-0.5">
                  {conflitosDiag.exemplos.slice(0, 10).map((ex, idx) => (
                    <div key={idx} className="flex justify-between gap-2 text-ink/75">
                      <span>{ex.tabela} #{ex.id} ({ex.motivo})</span>
                      <span>{ex.codigo_antigo} → <b>{ex.codigo_novo}</b></span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </Card>
      </div>

      <div className="space-y-4">
        <Card className="p-6">
          <p className="mb-1 flex items-center gap-2 font-display text-base font-bold text-sus-950">
            <Coins className="h-5 w-5" /> Parâmetros Institucionais BPA / SIA-SUS (DATASUS)
          </p>
          <p className="mb-4 text-xs text-ink/55">
            Estes dados preenchem o cabeçalho oficial (registro 01) do arquivo <code className="font-mono">.OUT</code> exportado para o BPA Mag e SIA/SUS.
          </p>
          {loading ? (
            <p className="text-sm text-ink/50">Carregando…</p>
          ) : (
            <div className="space-y-3">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <Label>Órgão de Origem (máx 30 chars)</Label>
                  <Input value={nomeOrgaoGestor} onChange={(e) => setNomeOrgaoGestor(e.target.value.toUpperCase())} maxLength={30} placeholder="SMS GUAPE" />
                </div>
                <div>
                  <Label>Sigla / Cód. Origem (6 chars)</Label>
                  <Input value={siglaOrgaoGestor} onChange={(e) => setSiglaOrgaoGestor(e.target.value.toUpperCase())} maxLength={6} placeholder="312810" />
                </div>
              </div>
              <div>
                <Label>CNPJ do Órgão Responsável (apenas números)</Label>
                <Input value={cnpjOrgaoGestor} onChange={(e) => setCnpjOrgaoGestor(e.target.value.replace(/\D/g, ""))} maxLength={14} placeholder="18239616000185" />
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="sm:col-span-2">
                  <Label>Órgão de Saúde Destino (máx 40 chars)</Label>
                  <Input value={nomeOrgaoDestino} onChange={(e) => setNomeOrgaoDestino(e.target.value.toUpperCase())} maxLength={40} placeholder="SECRETARIA MUNICIPAL DE SAUDE" />
                </div>
                <div>
                  <Label>Gestão Destino</Label>
                  <Select value={tipoOrgaoDestino} onChange={(e) => setTipoOrgaoDestino(e.target.value)}>
                    <option value="M">M - Municipal</option>
                    <option value="E">E - Estadual</option>
                  </Select>
                </div>
              </div>

              <div className="border-t border-sus-900/10 pt-3">
                <p className="mb-2 text-xs font-bold uppercase tracking-wide text-ink/60">Unidades e Responsáveis Técnicos Padrão (Fallback)</p>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <Label>CNES Padrão SMS</Label>
                    <Input value={cnesSmsPadrao} onChange={(e) => setCnesSmsPadrao(e.target.value.replace(/\D/g, ""))} maxLength={7} placeholder="2146479" />
                  </div>
                  <div>
                    <Label>CNES Padrão TFD</Label>
                    <Input value={cnesTfdPadrao} onChange={(e) => setCnesTfdPadrao(e.target.value.replace(/\D/g, ""))} maxLength={7} placeholder="2147092" />
                  </div>
                  <div>
                    <Label>CNS Responsável TFD (15 díg.)</Label>
                    <Input value={cnsResponsavelTfd} onChange={(e) => setCnsResponsavelTfd(e.target.value.replace(/\D/g, ""))} maxLength={15} placeholder="703403201915616" />
                  </div>
                  <div>
                    <Label>CBO Responsável TFD</Label>
                    <Input value={cboResponsavelTfd} onChange={(e) => setCboResponsavelTfd(e.target.value.replace(/\D/g, ""))} maxLength={6} placeholder="225142" />
                  </div>
                  <div>
                    <Label>CNS Responsável Lab (15 díg.)</Label>
                    <Input value={cnsResponsavelLab} onChange={(e) => setCnsResponsavelLab(e.target.value.replace(/\D/g, ""))} maxLength={15} placeholder="700508575563459" />
                  </div>
                  <div>
                    <Label>CBO Responsável Lab</Label>
                    <Input value={cboResponsavelLab} onChange={(e) => setCboResponsavelLab(e.target.value.replace(/\D/g, ""))} maxLength={6} placeholder="223415" />
                  </div>
                  <div>
                    <Label>CNES do Laboratório (Centro Diagnóstico)</Label>
                    <Input value={cnesLabPadrao} onChange={(e) => setCnesLabPadrao(e.target.value.replace(/\D/g, ""))} maxLength={7} placeholder="2172909" />
                    <p className="mt-1 text-[11px] text-ink/60">CNES executante de todos os exames de sangue no BPA.</p>
                  </div>
                </div>
              </div>

              {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">{erro}</p>}
              {ok && <p className="rounded-xl bg-teal/10 px-3 py-2 text-sm font-medium text-teal">{ok}</p>}
              <Button onClick={salvar} disabled={busy} className="w-full">
                <Save className="h-4 w-4" /> {busy ? "Salvando…" : "Salvar Configurações Gerais e BPA"}
              </Button>
            </div>
          )}
        </Card>

        <Card className="p-6">
          <div className="mb-4 flex flex-wrap items-start justify-between gap-3 border-b border-sus-900/10 pb-4">
            <div>
              <p className="flex items-center gap-2 font-display text-base font-bold text-sus-950">
                <Database className="h-5 w-5 text-teal" /> Integração CNES
              </p>
              <p className="mt-1 text-xs text-ink/55">
                Sincronize unidades, profissionais, CBOs, serviços e equipes (INE) com o CNES oficial (DEMAS) ou importe arquivo local do SCNES.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {cnesStatus?.origem && (
                <Badge variant="outline">{formatarOrigemCnes(cnesStatus.origem)}</Badge>
              )}
              {badgeStatusCnes(cnesStatus?.ultimo_status)}
            </div>
          </div>

          <div className="space-y-4">
            {/* Status e Código IBGE */}
            <div className="grid grid-cols-1 gap-2.5 rounded-xl border border-sus-900/10 bg-sand/40 p-3.5 sm:grid-cols-2">
              <div>
                <p className="text-[10px] font-bold uppercase tracking-wider text-ink/50">
                  IBGE ativo para sincronização
                </p>
                <p className="mt-0.5 font-mono text-sm font-bold text-sus-950">
                  {ibgeSalvoLimpo || "Não configurado"}
                  {cnesStatus?.cidade ? ` · ${cnesStatus.cidade}${cnesStatus.uf ? `/${cnesStatus.uf}` : ""}` : ""}
                </p>
              </div>
              <div>
                <p className="text-[10px] font-bold uppercase tracking-wider text-ink/50">
                  Última sincronização / importação
                </p>
                <p className="mt-0.5 text-xs font-semibold text-sus-950">
                  {cnesStatusLoading
                    ? "Carregando…"
                    : cnesStatus?.ultima_execucao
                    ? new Date(cnesStatus.ultima_execucao).toLocaleString("pt-BR")
                    : "Nunca sincronizado"}
                </p>
              </div>
            </div>

            {ibgeIncompleto && (
              <div className="flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2.5 text-xs text-amber-900">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
                <span>
                  O campo <strong>Código IBGE</strong> está vazio ou com menos de 6 dígitos. Preencha em{" "}
                  <em>Município e Identidade Visual</em> e salve antes de sincronizar online.
                </span>
              </div>
            )}

            {!ibgeIncompleto && ibgeAlteradoNaoSalvo && (
              <div className="flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2.5 text-xs text-amber-900">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
                <span>
                  O Código IBGE no formulário (<strong className="font-mono">{ibgeFormLimpo}</strong>) foi alterado e ainda não foi salvo. Clique em{" "}
                  <strong>Salvar Configurações Gerais e BPA</strong> para aplicá-lo na sincronização.
                </span>
              </div>
            )}

            {cnesStatus?.ultimo_status === "ERRO" && cnesStatus?.ultimo_erro && !cnesErro && (
              <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 whitespace-pre-line">
                <span className="font-bold">Último erro registrado: </span>
                {cnesStatus.ultimo_erro}
              </div>
            )}

            {/* Sincronização Online */}
            <div className="rounded-xl border border-sus-900/10 bg-sus-50/50 p-3.5 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-900">
                  Sincronização Online (API DEMAS)
                </p>
              </div>
              <p className="text-xs text-ink/60">
                Consulta diretamente os dados públicos do CNES para o município configurado sem duplicar unidades ou profissionais já cadastrados.
              </p>
              <Button
                type="button"
                onClick={handleSincronizarCnes}
                disabled={cnesSyncBusy || cnesImportBusy || ibgeSalvoLimpo.length < 6}
                className="w-full"
              >
                <RefreshCw className={`h-4 w-4 ${cnesSyncBusy ? "animate-spin" : ""}`} />
                {cnesSyncBusy ? "Sincronizando com o CNES…" : "Sincronizar com o CNES"}
              </Button>
            </div>

            {/* Importação de Arquivo Local */}
            <div className="rounded-xl border border-sus-900/10 bg-white p-3.5 space-y-3">
              <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-900">
                Importar Arquivo (ZIP / XML / BCK)
              </p>
              <div>
                <Label>Arquivo do CNES / SCNES (.zip, .xml ou .bck)</Label>
                <input
                  ref={cnesInputRef}
                  type="file"
                  accept=".zip,.xml,.bck"
                  onChange={(e) => {
                    const file = e.target.files?.[0] ?? null;
                    setCnesArquivo(file);
                    setCnesErro("");
                    setCnesOk("");
                  }}
                  className="w-full rounded-xl border border-sus-900/15 bg-white px-3.5 py-2.5 text-sm text-ink file:mr-3 file:rounded-lg file:border-0 file:bg-sus-900 file:px-3 file:py-1.5 file:text-xs file:font-bold file:text-white"
                />
                {cnesArquivo && (
                  <p className="mt-1 text-xs text-ink/55">
                    {cnesArquivo.name} ·{" "}
                    {cnesArquivo.size >= 1024 * 1024
                      ? `${(cnesArquivo.size / (1024 * 1024)).toFixed(2)} MB`
                      : `${Math.max(1, Math.round(cnesArquivo.size / 1024))} KB`}
                  </p>
                )}
              </div>

              <label className="flex items-start gap-2 text-xs text-ink/75 cursor-pointer">
                <input
                  type="checkbox"
                  checked={cnesDryRun}
                  onChange={(e) => setCnesDryRun(e.target.checked)}
                  className="mt-0.5 h-4 w-4 accent-teal"
                />
                <span>
                  <strong className="text-sus-950">Modo Prévia (simular sem gravar no banco)</strong>
                  <span className="block text-[11px] text-ink/55">
                    Analisa o arquivo e exibe quantos registros seriam criados ou atualizados antes de gravar definitivamente.
                  </span>
                </span>
              </label>

              <Button
                type="button"
                variant="outline"
                onClick={handleImportarCnes}
                disabled={cnesImportBusy || cnesSyncBusy || !cnesArquivo}
                className="w-full"
              >
                {cnesImportBusy ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <UploadCloud className="h-4 w-4" />
                )}
                {cnesImportBusy ? "Importando arquivo CNES…" : "Importar Arquivo CNES"}
              </Button>
            </div>

            {cnesErro && (
              <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium leading-relaxed text-red-800 whitespace-pre-line">
                {cnesErro}
              </div>
            )}

            {cnesOk && (
              <div className="rounded-xl border border-teal/25 bg-teal/10 px-3.5 py-2.5 text-xs font-medium text-teal">
                {cnesOk}
              </div>
            )}

            {/* Relatório detalhado */}
            {resumoExibido && (
              <div className="space-y-3 rounded-xl border border-sus-900/10 bg-sand/30 p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    {resumoExibido.dry_run ? (
                      <Badge variant="warning">PRÉVIA — nada gravado no banco</Badge>
                    ) : (
                      <Badge variant="success">
                        {cnesResumo ? "Relatório da sincronização" : "Último relatório registrado"}
                      </Badge>
                    )}
                    <Badge variant="outline">{formatarOrigemCnes(resumoExibido.origem)}</Badge>
                  </div>
                  <span className="font-mono text-[11px] text-ink/60">
                    IBGE {resumoExibido.codigo_ibge}
                    {resumoExibido.executado_em
                      ? ` · ${new Date(resumoExibido.executado_em).toLocaleString("pt-BR")}`
                      : ""}
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                  {[
                    ["Unidades atualizadas", resumoExibido.unidades_atualizadas, "bg-emerald-50 text-emerald-900"],
                    ["Unidades criadas", resumoExibido.unidades_criadas, "bg-teal-50 text-teal-900"],
                    ...(typeof resumoExibido.unidades_inalteradas === "number"
                      ? [["Unidades inalteradas", resumoExibido.unidades_inalteradas, "bg-white text-sus-950"]]
                      : []),
                    ["Profissionais atualizados", resumoExibido.profissionais_atualizados, "bg-emerald-50 text-emerald-900"],
                    ["Profissionais criados", resumoExibido.profissionais_criados, "bg-teal-50 text-teal-900"],
                    ...(typeof resumoExibido.profissionais_inalterados === "number"
                      ? [["Profissionais inalterados", resumoExibido.profissionais_inalterados, "bg-white text-sus-950"]]
                      : []),
                    ["Serviços sincronizados", resumoExibido.servicos_sincronizados, "bg-sky-50 text-sky-900"],
                    ["Equipes (INE) sincronizadas", resumoExibido.equipes_ine_sincronizadas, "bg-sky-50 text-sky-900"],
                  ].map(([rotulo, valor, cls]) => (
                    <div key={rotulo as string} className={`rounded-xl border border-sus-900/10 px-3 py-2 ${cls}`}>
                      <p className="text-[10px] font-bold uppercase tracking-wide opacity-65">{rotulo}</p>
                      <p className="font-display text-lg font-extrabold">{valor}</p>
                    </div>
                  ))}
                </div>

                {resumoExibido.avisos && resumoExibido.avisos.length > 0 && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-2.5">
                    <button
                      type="button"
                      onClick={() => setCnesAvisosAbertos((v) => !v)}
                      className="flex w-full items-center justify-between text-xs font-bold text-amber-900"
                    >
                      <span className="flex items-center gap-1.5">
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-700" />
                        Avisos ({resumoExibido.avisos.length})
                      </span>
                      {cnesAvisosAbertos ? (
                        <ChevronUp className="h-4 w-4 text-amber-800" />
                      ) : (
                        <ChevronDown className="h-4 w-4 text-amber-800" />
                      )}
                    </button>
                    {cnesAvisosAbertos && (
                      <ul className="mt-2 max-h-40 space-y-1 overflow-y-auto rounded-lg border border-amber-200 bg-white p-2 font-mono text-[11px] text-amber-950">
                        {resumoExibido.avisos.map((aviso, idx) => (
                          <li key={idx}>{aviso}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}

// ---------- Importar dados (filas + viagens de carro) ----------
function AbaFilas() {
  const { confirmar } = useConfirm();
  const [modo, setModo] = useState<"filas" | "viagens_carro" | "documentos_pdf" | "compressao">("filas");
  const [arq, setArq] = useState<File | null>(null);
  const [simular, setSimular] = useState(true);
  const [criarPacientesNovos, setCriarPacientesNovos] = useState(true);
  const [gerarFaturamento, setGerarFaturamento] = useState(true);
  const [busy, setBusy] = useState(false);
  const [erro, setErro] = useState("");
  const [res, setRes] = useState<ImportFilasOut | null>(null);
  const [resViagens, setResViagens] = useState<ImportViagensCarroOut | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  function trocarModo(novo: "filas" | "viagens_carro" | "documentos_pdf" | "compressao") {
    setModo(novo);
    setArq(null);
    setErro("");
    setRes(null);
    setResViagens(null);
    if (inputRef.current) inputRef.current.value = "";
  }

  async function enviar() {
    setErro("");
    if (!arq) {
      setErro(
        modo === "viagens_carro"
          ? "Escolha um arquivo .csv ou .json de viagens de carro."
          : "Escolha um arquivo .csv, .xlsx ou .xml.",
      );
      return;
    }

    if (modo === "viagens_carro") {
      if (!simular && criarPacientesNovos) {
        const qtdPrev =
          resViagens && resViagens.simulacao && resViagens.arquivo === arq.name
            ? resViagens.pacientes_novos
            : null;
        if (qtdPrev !== null && qtdPrev > 0) {
          const ok = await confirmar({
            titulo: `Cadastrar ${qtdPrev} paciente(s) novos?`,
            descricao: `A simulação identificou ${qtdPrev} paciente(s)/acompanhante(s) que ainda não existem no cadastro local. Se continuar, eles serão cadastrados automaticamente para vincular às viagens.`,
            textoConfirmar: "Sim, importar e cadastrar",
            variante: "warning",
          });
          if (!ok) return;
        }
      }
      setResViagens(null);
      setBusy(true);
      try {
        setResViagens(await importarViagensCarro(arq, simular, criarPacientesNovos, gerarFaturamento));
      } catch (e: unknown) {
        setErro(msgErro(e, "Falha ao importar viagens de carro."));
      } finally {
        setBusy(false);
      }
      return;
    }

    // Ao gravar de fato, se a simulação anterior detectou criação de pacientes novos (sem PEC), avisa e pede confirmação explícita
    if (!simular && criarPacientesNovos) {
      const qtdSemPecPrev =
        res && res.simulacao && res.arquivo === arq.name
          ? (res.pacientes_criados_sem_pec ?? res.pacientes_novos ?? 0)
          : null;
      if (qtdSemPecPrev !== null && qtdSemPecPrev > 0) {
        const ok = await confirmar({
          titulo: `Criar ${qtdSemPecPrev} novo(s) paciente(s) fora do PEC?`,
          descricao: `A simulação identificou ${qtdSemPecPrev} paciente(s) que NÃO existem no banco local nem no e-SUS PEC. Se continuar, eles serão cadastrados como novos pacientes sem vínculo PEC. Caso prefira apenas vincular aos pacientes já existentes do PEC, cancele e desmarque a criação automática.`,
          textoConfirmar: "Sim, importar e criar ausentes",
          variante: "warning",
        });
        if (!ok) return;
      }
    }

    setRes(null);
    setBusy(true);
    try {
      setRes(await importarFilas(arq, simular, criarPacientesNovos));
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao importar."));
    } finally {
      setBusy(false);
    }
  }

  const qtdSemPec = modo === "viagens_carro"
    ? (resViagens?.pacientes_novos ?? 0)
    : (res?.pacientes_criados_sem_pec ?? 0);
  const qtdIgnoradosSemPec = modo === "viagens_carro"
    ? (resViagens?.pacientes_nao_encontrados_ignorados ?? 0)
    : (res?.pacientes_nao_encontrados_ignorados ?? 0);
  const avisosPacientes = modo === "viagens_carro"
    ? (resViagens?.avisos_pacientes_novos ?? [])
    : (res?.avisos_pacientes_novos ?? []);
  const avisoCriacaoPac = modo === "viagens_carro"
    ? resViagens?.aviso_criacao_pacientes
    : res?.aviso_criacao_pacientes;
  const simulacaoAtiva = modo === "viagens_carro" ? resViagens?.simulacao : res?.simulacao;

  return (
    <Card className={modo === "compressao" ? "max-w-5xl p-6" : "max-w-2xl p-6"}>
      <p className="mb-1 font-display text-base font-bold text-sus-950">Importação de dados</p>
      <p className="mb-3 text-xs text-ink/55">
        Central única para carga de filas/exames (Vivver / e-SUS), histórico/lote de viagens de carro TFD e manutenção dos documentos anexados.
      </p>
      <div className="mb-4 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
        <button
          type="button"
          onClick={() => trocarModo("filas")}
          className={`rounded-xl border px-3 py-2 text-left text-xs transition ${
            modo === "filas"
              ? "border-sus-900 bg-sus-900 text-white font-bold"
              : "border-sus-900/15 bg-sand/50 text-sus-950 hover:bg-sand font-semibold"
          }`}
        >
          <span className="block">Filas de espera e exames</span>
          <span className={`block text-[10px] font-normal ${modo === "filas" ? "text-white/75" : "text-ink/55"}`}>
            CSV, XLSX ou XML (Vivver / e-SUS)
          </span>
        </button>
        <button
          type="button"
          onClick={() => trocarModo("viagens_carro")}
          className={`rounded-xl border px-3 py-2 text-left text-xs transition ${
            modo === "viagens_carro"
              ? "border-teal bg-teal text-white font-bold"
              : "border-sus-900/15 bg-sand/50 text-sus-950 hover:bg-sand font-semibold"
          }`}
        >
          <span className="block">Viagens de carro (TFD)</span>
          <span className={`block text-[10px] font-normal ${modo === "viagens_carro" ? "text-white/80" : "text-ink/55"}`}>
            CSV convertido ou JSON (.doc extraído)
          </span>
        </button>
        <button
          type="button"
          onClick={() => trocarModo("documentos_pdf")}
          className={`rounded-xl border px-3 py-2 text-left text-xs transition ${
            modo === "documentos_pdf"
              ? "border-indigo-700 bg-indigo-700 text-white font-bold"
              : "border-sus-900/15 bg-sand/50 text-sus-950 hover:bg-sand font-semibold"
          }`}
        >
          <span className="block">Documentos de Pacientes (PDF e imagens)</span>
          <span className={`block text-[10px] font-normal ${modo === "documentos_pdf" ? "text-white/80" : "text-ink/55"}`}>
            ZIP com PDFs/JPG/PNG + manifesto CSV/XLSX
          </span>
        </button>
        <button
          type="button"
          onClick={() => trocarModo("compressao")}
          className={`rounded-xl border px-3 py-2 text-left text-xs transition ${
            modo === "compressao"
              ? "border-sus-950 bg-sus-950 text-white font-bold"
              : "border-sus-900/15 bg-sand/50 text-sus-950 hover:bg-sand font-semibold"
          }`}
        >
          <span className="block">Compressão de documentos</span>
          <span className={`block text-[10px] font-normal ${modo === "compressao" ? "text-white/80" : "text-ink/55"}`}>
            Agendamento, execução manual e progresso
          </span>
        </button>
      </div>
      {modo === "documentos_pdf" ? (
        <ImportacaoMassaDocumentos />
      ) : modo === "compressao" ? (
        <CompressaoDocumentos />
      ) : (
      <>
      {modo === "filas" ? (
        <p className="mb-4 text-xs text-ink/55">
          O importador busca e vincula prioritariamente os pacientes já sincronizados do <strong>e-SUS PEC</strong> no banco local (por CPF, CNS, nome/nascimento e nome compatível).
          Novos cadastros só são criados quando o paciente realmente não existir no banco e exibem aviso explícito. Máx 60MB / 200 mil linhas.
        </p>
      ) : (
        <p className="mb-4 text-xs text-ink/55">
          Aceita arquivos <strong>.csv</strong> (colunas <span className="font-mono">arquivo;arquivo_sha1;data;hora;destino;tipo;prontuario;nome;procedimento;quantidade;protocolo</span>) ou <strong>.json</strong> exportado das viagens de carro.
          Cada linha gera 1 pessoa (paciente ou acompanhante) com deduplicação idempotente por viagem/SHA1 e protocolo.
        </p>
      )}
      <div className="space-y-3">
        <div>
          <Label>{modo === "viagens_carro" ? "Arquivo (.csv / .json)" : "Arquivo (.csv / .xlsx / .xml)"}</Label>
          <input
            ref={inputRef}
            type="file"
            accept={modo === "viagens_carro" ? ".csv,.json" : ".csv,.xlsx,.xlsm,.xml"}
            onChange={(e) => {
              const file = e.target.files?.[0] ?? null;
              if (file && modo === "filas" && file.name.toLowerCase().endsWith(".json")) {
                setModo("viagens_carro");
              }
              setArq(file);
              setRes(null);
              setResViagens(null);
            }}
            className="w-full rounded-xl border border-sus-900/15 bg-white px-3.5 py-2.5 text-sm text-ink file:mr-3 file:rounded-lg file:border-0 file:bg-sus-900 file:px-3 file:py-1.5 file:text-xs file:font-bold file:text-white"
          />
          {arq && <p className="mt-1 text-xs text-ink/55">{arq.name} · {(arq.size / 1024).toFixed(0)} KB</p>}
        </div>
        <label className="flex items-center gap-2 text-sm text-ink/70">
          <input type="checkbox" checked={simular} onChange={(e) => setSimular(e.target.checked)} className="h-4 w-4 accent-teal-700" />
          {modo === "viagens_carro"
            ? "Simular primeiro (não grava — mostra quantas viagens, passageiros e faturamentos serão importados)"
            : "Simular primeiro (não grava — mostra quais pacientes existem no PEC e se algum novo seria criado)"}
        </label>
        <label className="flex items-start gap-2 text-sm text-ink/70">
          <input
            type="checkbox"
            checked={criarPacientesNovos}
            onChange={(e) => setCriarPacientesNovos(e.target.checked)}
            className="mt-0.5 h-4 w-4 accent-teal-700"
          />
          <span>
            {modo === "viagens_carro"
              ? "Cadastrar paciente/acompanhante automaticamente caso não exista pelo prontuário/nome"
              : "Permitir cadastrar paciente novo somente se não existir no banco/PEC (com aviso)"}
            <span className="block text-[11px] text-ink/50">
              {modo === "viagens_carro"
                ? "Desmarque para vincular apenas a pacientes já existentes no cadastro."
                : "Desmarque para modo estrito: apenas vincula a pacientes já cadastrados (PEC/local) e ignora linhas de pacientes inexistentes."}
            </span>
          </span>
        </label>
        {modo === "viagens_carro" && (
          <label className="flex items-center gap-2 text-sm text-ink/70">
            <input
              type="checkbox"
              checked={gerarFaturamento}
              onChange={(e) => setGerarFaturamento(e.target.checked)}
              className="h-4 w-4 accent-teal-700"
            />
            Registrar também os códigos de deslocamento no Faturamento TFD (idempotente)
          </label>
        )}
        {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">{erro}</p>}
        <Button onClick={enviar} disabled={busy || !arq} className="w-full">
          {busy ? "Importando…" : simular ? "Simular importação" : "Importar e gravar"}
        </Button>
      </div>
      {(res || resViagens) && (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={simulacaoAtiva ? "warning" : "success"}>{simulacaoAtiva ? "SIMULAÇÃO — nada gravado" : "IMPORTADO"}</Badge>
            <span className="font-mono text-xs text-ink/60">{modo === "viagens_carro" ? resViagens?.arquivo : res?.arquivo}</span>
          </div>

          {(Boolean(avisoCriacaoPac) || qtdSemPec > 0 || qtdIgnoradosSemPec > 0) && (
            <div className="rounded-xl border border-amber-300 bg-amber-50 p-3.5 text-amber-950 space-y-2">
              <div className="flex items-start gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0 text-amber-700 mt-0.5" />
                <div className="text-xs leading-relaxed">
                  <p className="font-bold text-amber-900">
                    {avisoCriacaoPac ||
                      `Atenção: ${qtdSemPec} paciente(s) não foram encontrados na base local.`}
                  </p>
                  {simulacaoAtiva && qtdSemPec > 0 && (
                    <p className="mt-0.5 text-amber-800">
                      Revise a lista abaixo antes de gravar. Se não quiser criar esses cadastros, desmarque a opção de criação automática acima.
                    </p>
                  )}
                </div>
              </div>
              {avisosPacientes.length > 0 && (
                <ul className="max-h-36 space-y-1 overflow-auto rounded-lg bg-white/80 p-2 font-mono text-[11px] text-amber-950 border border-amber-200">
                  {avisosPacientes.map((a, idx) => (
                    <li key={idx}>
                      linha {a.linha}: <strong>{a.nome}</strong>
                      {a.prontuario ? ` (pront. ${a.prontuario})` : ""} — {a.acao === "ignorado" ? "ignorado" : "novo cadastro"}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {modo === "viagens_carro" && resViagens ? (
            <>
              <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-3">
                {[
                  ["Linhas lidas", resViagens.lidas, "bg-sand text-sus-950"],
                  ["Viagens no arquivo", resViagens.viagens_identificadas, "bg-sky-50 text-sky-900"],
                  ["Viagens novas", resViagens.viagens_novas, "bg-teal-50 text-teal-900"],
                  ["Viagens já existentes", resViagens.viagens_existentes, "bg-slate-100 text-slate-800"],
                  ["Passageiros novos", resViagens.passageiros_novos, "bg-emerald-50 text-emerald-900"],
                  ["Acompanhantes novos", resViagens.acompanhantes_novos, "bg-emerald-50 text-emerald-900"],
                  ["Duplicados (ignorados)", resViagens.passageiros_duplicados, "bg-sand text-sus-950"],
                  ["Pacientes vinculados", resViagens.pacientes_vinculados, "bg-sand text-sus-950"],
                  ["Pacientes novos", resViagens.pacientes_novos, resViagens.pacientes_novos > 0 ? "bg-amber-50 text-amber-900" : "bg-sand text-sus-950"],
                  ...(resViagens.faturamentos_novos > 0 ? [["Faturamentos TFD", resViagens.faturamentos_novos, "bg-sky-50 text-sky-900"]] : []),
                ].map(([k, v, cls]) => (
                  <div key={k as string} className={`rounded-xl px-3 py-2 ${cls}`}>
                    <p className="text-[11px] font-semibold uppercase tracking-wide opacity-65">{k}</p>
                    <p className="font-display text-lg font-extrabold">{v}</p>
                  </div>
                ))}
              </div>
              {resViagens.simulacao && (resViagens.viagens_novas + resViagens.passageiros_novos + resViagens.acompanhantes_novos) > 0 && (
                <p className="rounded-xl bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">
                  Conferiu? Desmarque “Simular primeiro” e envie novamente para gravar as viagens de carro.
                </p>
              )}
              {resViagens.erros.length > 0 && (
                <div>
                  <p className="mb-1 text-xs font-bold uppercase tracking-wide text-ink/50">Linhas com problema (máx 25)</p>
                  <ul className="max-h-40 space-y-1 overflow-auto rounded-xl bg-sus-950 p-3 font-mono text-[11px] text-teal-100">
                    {resViagens.erros.map((e, i) => (
                      <li key={i}>linha {e.linha}: {e.motivo}</li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          ) : res ? (
            <>
              <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-3">
                {[
                  ["Lidas", res.lidas, "bg-sand text-sus-950"],
                  ["Vinculados ao PEC", (res.pacientes_vinculados_pec ?? 0) + (res.pacientes_sincronizados_pec ?? 0), "bg-emerald-50 text-emerald-900"],
                  ["Pacientes novos (sem PEC)", qtdSemPec, qtdSemPec > 0 ? "bg-amber-50 text-amber-900" : "bg-sand text-sus-950"],
                  ["Exames/Pedidos novos", res.exames_novos, "bg-sand text-sus-950"],
                  ["Atualizados", res.atualizados, "bg-sand text-sus-950"],
                  ["Duplicados", res.duplicados, "bg-sand text-sus-950"],
                  ["Ignoradas", res.ignoradas, "bg-sand text-sus-950"],
                  ...(res.pedidos_fila_ativa !== undefined ? [["Fila de Espera Ativa", res.pedidos_fila_ativa, "bg-sky-50 text-sky-900"]] : []),
                  ...(res.pedidos_historico_prontuario !== undefined ? [["Histórico Prontuário", res.pedidos_historico_prontuario, "bg-blue-50 text-blue-900"]] : []),
                  ...(res.pedidos_historico_cancelados !== undefined ? [["Histórico Cancelados", res.pedidos_historico_cancelados, "bg-slate-100 text-slate-800"]] : []),
                  ...(res.itens_lab_novos ? [["Itens lab novos", res.itens_lab_novos, "bg-teal-50 text-teal-900"]] : []),
                ].map(([k, v, cls]) => (
                  <div key={k as string} className={`rounded-xl px-3 py-2 ${cls}`}>
                    <p className="text-[11px] font-semibold uppercase tracking-wide opacity-65">{k}</p>
                    <p className="font-display text-lg font-extrabold">{v}</p>
                  </div>
                ))}
              </div>
              <p className="text-xs text-ink/55">
                Catálogo: +{res.catalogo.tipos_novos} tipos, +{res.catalogo.especialidades_novas} especialidades, +{res.catalogo.procedimentos_novos} procedimentos.
              </p>
              {res.simulacao && res.exames_novos + res.pacientes_novos > 0 && (
                <p className="rounded-xl bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">
                  Conferiu? Desmarque “Simular” e envie de novo para gravar.
                </p>
              )}
              {res.erros.length > 0 && (
                <div>
                  <p className="mb-1 text-xs font-bold uppercase tracking-wide text-ink/50">Linhas com problema (máx 25)</p>
                  <ul className="max-h-40 space-y-1 overflow-auto rounded-xl bg-sus-950 p-3 font-mono text-[11px] text-teal-100">
                    {res.erros.map((e, i) => (
                      <li key={i}>linha {e.linha}: {e.motivo}</li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          ) : null}
        </div>
      )}
      </>
      )}
    </Card>
  );
}

// ---------- PEC: conexão e teste ----------
function AbaPec() {
  const { user } = useAuth();
  const [cfg, setCfg] = useState<Integracoes | null>(null);
  const [loading, setLoading] = useState(true);
  const [fonte, setFonte] = useState("auto");
  const [url, setUrl] = useState("");
  const [bancoNome, setBancoNome] = useState("esus");
  const [usuario, setUsuario] = useState("");
  const [senha, setSenha] = useState("");
  const [dsn, setDsn] = useState("");

  // SSH Tunnel state
  const [sshHabilitado, setSshHabilitado] = useState(true);
  const [sshHost, setSshHost] = useState("");
  const [sshPorta, setSshPorta] = useState(22);
  const [sshUsuario, setSshUsuario] = useState("");
  const [sshSenha, setSshSenha] = useState("");
  const [sshChave, setSshChave] = useState("");
  const [portaLocal, setPortaLocal] = useState(5433);
  const [verSenhaSsh, setVerSenhaSsh] = useState(false);
  const [verSenhaDb, setVerSenhaDb] = useState(false);
  const [mostrarAvancado, setMostrarAvancado] = useState(false);

  // Sincronização Periódica e em Segundo Plano
  const [syncStatus, setSyncStatus] = useState<PecSyncStatus | null>(null);
  const [syncAuto, setSyncAuto] = useState(true);
  const [syncIntervalo, setSyncIntervalo] = useState(6);
  const [salvandoConfigSync, setSalvandoConfigSync] = useState(false);
  const [disparandoSync, setDisparandoSync] = useState(false);
  const [limpandoDup, setLimpandoDup] = useState(false);
  const [logsSync, setLogsSync] = useState<PecSyncLogItem[]>([]);
  const [modalLogsAberto, setModalLogsAberto] = useState(false);
  const [carregandoLogs, setCarregandoLogs] = useState(false);
  const [syncOk, setSyncOk] = useState("");
  const [syncErro, setSyncErro] = useState("");

  // Modal: Limpar pacientes e ressincronizar PEC
  const [modalResetAberto, setModalResetAberto] = useState(false);
  const [resetPreview, setResetPreview] = useState<PecResetPreview | null>(null);
  const [carregandoResetPreview, setCarregandoResetPreview] = useState(false);
  const [resetLimparVinculos, setResetLimparVinculos] = useState(false);
  const [resetSenha, setResetSenha] = useState("");
  const [resetConfirmado, setResetConfirmado] = useState(false);
  const [executandoReset, setExecutandoReset] = useState(false);
  const [resetErroModal, setResetErroModal] = useState("");

  const [busy, setBusy] = useState(false);
  const [testando, setTestando] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  const [teste, setTeste] = useState<{
    ok: boolean;
    fonte_efetiva: string;
    detalhe: string;
    latencia_ms?: number;
    banco?: string;
    usuario?: string;
    total_cidadaos?: number;
    total_cidadaos_ativos?: number;
    total_pacientes_locais?: number;
    tunel_ssh?: boolean;
  } | null>(null);

  useEffect(() => {
    fetchIntegracoes()
      .then((c) => {
        setCfg(c);
        setFonte(c.pec_fonte || "auto");
        setUrl(c.pec_servidor_url || "");
        setBancoNome(c.pec_banco_nome || "esus");
        setUsuario(c.pec_usuario || "painel_readonly");
        setSshHabilitado(c.pec_ssh_habilitado ?? true);
        setSshHost(c.pec_ssh_host || "");
        setSshPorta(c.pec_ssh_porta || 22);
        setSshUsuario(c.pec_ssh_usuario || "");
        setPortaLocal(c.pec_porta_local || 5433);
      })
      .catch((e: unknown) => setErro(msgErro(e, "Falha ao carregar configurações de integração.")))
      .finally(() => setLoading(false));
  }, []);

  async function salvar() {
    setErro("");
    setOk("");
    setBusy(true);
    try {
      const payload: Record<string, unknown> = {
        pec_fonte: fonte,
        pec_servidor_url: url.trim(),
        pec_banco_nome: bancoNome.trim() || "esus",
        pec_usuario: usuario.trim(),
        pec_ssh_habilitado: sshHabilitado,
        pec_ssh_host: sshHost.trim(),
        pec_ssh_porta: Number(sshPorta) || 22,
        pec_ssh_usuario: sshUsuario.trim() || "master",
        pec_porta_local: Number(portaLocal) || 5433,
      };
      if (senha) payload.pec_senha = senha;
      if (dsn.trim()) payload.pec_database_url = dsn.trim();
      if (sshSenha) payload.pec_ssh_senha = sshSenha;
      if (sshChave.trim()) payload.pec_ssh_chave_privada = sshChave.trim();

      const atualizado = await savePec(payload);
      setCfg(atualizado);
      setSenha("");
      setSshSenha("");
      setDsn("");
      setOk("Configurações do e-SUS PEC salvas com sucesso!");
    } catch (e: unknown) {
      setErro(msgErro(e, "Erro ao salvar configurações do PEC."));
    } finally {
      setBusy(false);
    }
  }

  async function testar() {
    setTestando(true);
    setTeste(null);
    setErro("");
    try {
      const res = await testarPec();
      setTeste(res);
      if (res.ok) {
        setOk("Conexão testada com sucesso! Prontuários e cidadãos sincronizados.");
      } else {
        setErro(`Falha na conexão: ${res.detalhe}`);
      }
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao executar teste de conexão com o e-SUS PEC."));
    } finally {
      setTestando(false);
    }
  }

  async function carregarSyncStatus() {
    try {
      const st = await fetchPecSyncStatus();
      setSyncStatus(st);
      setSyncAuto(st.automatica);
      setSyncIntervalo(st.intervalo_horas || 6);
    } catch {
      // Ignora silenciosamente no polling
    }
  }

  async function carregarLogsSync() {
    setCarregandoLogs(true);
    try {
      const logs = await fetchPecSyncLogs(25);
      setLogsSync(logs);
    } catch (e: unknown) {
      setSyncErro(msgErro(e, "Falha ao carregar logs de sincronização."));
    } finally {
      setCarregandoLogs(false);
    }
  }

  useEffect(() => {
    carregarSyncStatus();
    carregarLogsSync();
  }, []);

  // Polling a cada 3s se a sincronização estiver em andamento (pausa quando aba oculta)
  useEffect(() => {
    let timer: ReturnType<typeof setInterval> | null = null;
    if (syncStatus?.em_execucao) {
      timer = setInterval(() => {
        if (document.visibilityState === "visible") {
          carregarSyncStatus();
          carregarLogsSync();
        }
      }, 3000);
    }
    return () => {
      if (timer) clearInterval(timer);
    };
  }, [syncStatus?.em_execucao]);

  async function salvarConfigSync() {
    setSalvandoConfigSync(true);
    setSyncErro("");
    setSyncOk("");
    try {
      await salvarPecSyncConfig({
        pec_sync_automatica: syncAuto,
        pec_sync_intervalo_horas: syncIntervalo,
      });
      setSyncOk("Configuração de sincronização periódica salva com sucesso!");
      await carregarSyncStatus();
    } catch (e: unknown) {
      setSyncErro(msgErro(e, "Erro ao salvar agendamento de sincronização."));
    } finally {
      setSalvandoConfigSync(false);
    }
  }

  async function dispararSyncAgora() {
    setDisparandoSync(true);
    setSyncErro("");
    setSyncOk("");
    try {
      const res = await sincronizarPecPacientes(true);
      setSyncOk(res.mensagem || "Sincronização de pacientes iniciada em segundo plano!");
      await carregarSyncStatus();
      await carregarLogsSync();
    } catch (e: unknown) {
      setSyncErro(msgErro(e, "Falha ao disparar sincronização com o e-SUS PEC."));
    } finally {
      setDisparandoSync(false);
    }
  }

  async function limparDuplicadosAgora() {
    setLimpandoDup(true);
    setSyncErro("");
    setSyncOk("");
    try {
      const r = await limparDuplicadosPec();
      setSyncOk(
        `Limpeza e unificação concluídas: ${r.duplicados_mesclados} duplicado(s) mesclado(s), ${r.inelegiveis_removidos} cadastro(s) inativo(s)/óbito/mudança sem vínculo removido(s). Total na base: ${r.total_depois.toLocaleString("pt-BR")} (antes: ${r.total_antes.toLocaleString("pt-BR")}).`,
      );
      await carregarSyncStatus();
    } catch (e: unknown) {
      setSyncErro(msgErro(e, "Falha ao limpar duplicados e cadastros inelegíveis."));
    } finally {
      setLimpandoDup(false);
    }
  }

  async function abrirModalResetPec() {
    setResetErroModal("");
    setResetSenha("");
    setResetConfirmado(false);
    setResetLimparVinculos(false);
    setResetPreview(null);
    setModalResetAberto(true);
    setCarregandoResetPreview(true);
    try {
      const prev = await fetchPecResetPreview();
      setResetPreview(prev);
    } catch (e: unknown) {
      setResetErroModal(msgErro(e, "Falha ao calcular prévia de pacientes para limpeza."));
    } finally {
      setCarregandoResetPreview(false);
    }
  }

  async function executarResetRessincronizar(e: FormEvent) {
    e.preventDefault();
    setResetErroModal("");
    if (!resetConfirmado) {
      setResetErroModal("Marque a confirmação explícita de ciência antes de prosseguir.");
      return;
    }
    if (!resetSenha.trim()) {
      setResetErroModal("Informe sua senha de administrador para autorizar.");
      return;
    }
    setExecutandoReset(true);
    setSyncErro("");
    setSyncOk("");
    try {
      const resp = await resetarERessincronizarPec({
        limpar_vinculos_operacionais: resetLimparVinculos,
        disparar_sync: true,
        senha: resetSenha.trim(),
        confirmacao_explicita: true,
      });
      setModalResetAberto(false);
      setResetSenha("");
      setResetConfirmado(false);
      setSyncOk(resp.mensagem);
      await carregarSyncStatus();
      await carregarLogsSync();
    } catch (err: unknown) {
      setResetErroModal(msgErro(err, "Falha ao limpar pacientes e iniciar ressincronização."));
    } finally {
      setExecutandoReset(false);
    }
  }

  if (loading) return <p className="text-sm text-ink/50">Carregando dados da integração…</p>;

  return (
    <div className="space-y-6 max-w-4xl">
      <Card className="p-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-sus-900/10 pb-4">
        <div>
          <div className="flex items-center gap-2">
            <Server className="h-5 w-5 text-sus-900" />
            <p className="font-display text-base font-bold text-sus-950">
              Prontuário Eletrônico (e-SUS APS / PEC)
            </p>
          </div>
          <p className="text-xs text-ink/60">
            Conecte o sistema ao PostgreSQL do e-SUS PEC oficial para sincronização de pacientes, consultas e exames.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {cfg?.pec_database_configurada ? (
            <Badge variant="success">Banco Configurado</Badge>
          ) : (
            <Badge variant="warning">Sem Banco Conectado</Badge>
          )}
          {cfg?.pec_ssh_habilitado ? (
            cfg.pec_ssh_tunel_ativo ? (
              <Badge variant="success">Túnel SSH Ativo (127.0.0.1:{cfg.pec_porta_local})</Badge>
            ) : (
              <Badge variant="outline">Túnel SSH Pronto</Badge>
            )
          ) : (
            <Badge variant="default">Conexão Direta</Badge>
          )}
        </div>
      </div>

      <div className="space-y-5">
        {/* Seletor de Modo de Conexão */}
        <div>
          <Label className="mb-2 block font-semibold text-sus-950">Método de Conexão com o e-SUS</Label>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <button
              type="button"
              onClick={() => setSshHabilitado(true)}
              className={`flex flex-col items-start rounded-xl border p-3.5 text-left transition-all ${
                sshHabilitado
                  ? "border-sus-700 bg-sus-50/60 ring-2 ring-sus-700/20"
                  : "border-sus-900/15 bg-white hover:bg-sand/30"
              }`}
            >
              <div className="flex items-center gap-2 font-bold text-sus-950">
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
                <span>Túnel SSH Seguro (Recomendado)</span>
              </div>
              <p className="mt-1 text-xs text-ink/65">
                Criptografia ponta-a-ponta via SSH (porta 22). Não requer expor a porta 5432 do Postgres na rede nem alterar arquivos de configuração do servidor do PEC.
              </p>
            </button>

            <button
              type="button"
              onClick={() => setSshHabilitado(false)}
              className={`flex flex-col items-start rounded-xl border p-3.5 text-left transition-all ${
                !sshHabilitado
                  ? "border-sus-700 bg-sus-50/60 ring-2 ring-sus-700/20"
                  : "border-sus-900/15 bg-white hover:bg-sand/30"
              }`}
            >
              <div className="flex items-center gap-2 font-bold text-sus-950">
                <Database className="h-4 w-4 text-sus-800" />
                <span>Conexão Direta PostgreSQL</span>
              </div>
              <p className="mt-1 text-xs text-ink/65">
                Para servidores rodando na mesma máquina (localhost) ou em rede local com a porta 5432 do PostgreSQL configurada para conexões externas.
              </p>
            </button>
          </div>
        </div>

        {/* Bloco SSH Tunnel */}
        {sshHabilitado && (
          <div className="rounded-xl border border-sus-900/15 bg-sand/20 p-4">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Terminal className="h-4 w-4 text-sus-900" />
                <h4 className="text-sm font-bold text-sus-950">Acesso SSH ao Servidor do e-SUS PEC</h4>
              </div>
              <span className="text-[11px] font-medium text-ink/60">Encaminhamento Seguro (Port Forward)</span>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="sm:col-span-2">
                <Label>Host / IP do Servidor SSH</Label>
                <Input
                  value={sshHost}
                  onChange={(e) => setSshHost(e.target.value)}
                  placeholder="ex: 192.168.1.100 ou ssh.saude.gov.br"
                />
              </div>
              <div>
                <Label>Porta SSH</Label>
                <Input
                  type="number"
                  value={sshPorta}
                  onChange={(e) => setSshPorta(Number(e.target.value))}
                  placeholder="22"
                />
              </div>
            </div>

            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <Label>Usuário SSH do Linux</Label>
                <Input
                  value={sshUsuario}
                  onChange={(e) => setSshUsuario(e.target.value)}
                  placeholder="ex: usuario_ssh"
                  autoComplete="off"
                />
              </div>
              <div>
                <div className="flex items-center justify-between">
                  <Label>Senha SSH</Label>
                  {cfg?.pec_ssh_senha_configurada && (
                    <span className="text-[10px] text-emerald-700 font-semibold">Configurada no servidor</span>
                  )}
                </div>
                <div className="relative">
                  <Input
                    type={verSenhaSsh ? "text" : "password"}
                    value={sshSenha}
                    onChange={(e) => setSshSenha(e.target.value)}
                    placeholder={cfg?.pec_ssh_senha_configurada ? "•••••• (mantenha vazio p/ não alterar)" : "Senha SSH do usuário"}
                    autoComplete="new-password"
                  />
                  <button
                    type="button"
                    onClick={() => setVerSenhaSsh(!verSenhaSsh)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-ink/40 hover:text-ink/80"
                  >
                    {verSenhaSsh ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>
            </div>

            <div className="mt-3 flex items-center justify-between">
              <div className="text-xs text-ink/60">
                Porta local segura de encaminhamento: <span className="font-mono font-bold text-sus-950">{portaLocal}</span>
              </div>
              <button
                type="button"
                onClick={() => setMostrarAvancado(!mostrarAvancado)}
                className="text-xs font-semibold text-sus-900 underline hover:text-sus-700"
              >
                {mostrarAvancado ? "Ocultar chave SSH / avançado" : "Usar chave privada SSH ou porta customizada"}
              </button>
            </div>

            {mostrarAvancado && (
              <div className="mt-3 space-y-3 border-t border-sus-900/10 pt-3">
                <div>
                  <Label>Porta Local (Túnel)</Label>
                  <Input
                    type="number"
                    value={portaLocal}
                    onChange={(e) => setPortaLocal(Number(e.target.value))}
                    placeholder="5433"
                  />
                </div>
                <div>
                  <Label>Chave Privada SSH (PEM / OpenSSH - opcional se usar senha)</Label>
                  <textarea
                    rows={3}
                    value={sshChave}
                    onChange={(e) => setSshChave(e.target.value)}
                    placeholder="Cole aqui o conteúdo da chave privada SSH (id_rsa, id_ed25519 ou formato PEM)..."
                    className="w-full rounded-xl border border-sus-900/15 bg-white p-2.5 font-mono text-xs text-ink outline-none focus:border-sus-700"
                  />
                </div>
              </div>
            )}
          </div>
        )}

        {/* Bloco Banco de Dados PostgreSQL */}
        <div className="rounded-xl border border-sus-900/15 bg-white p-4">
          <div className="mb-3 flex items-center gap-2">
            <Database className="h-4 w-4 text-sus-900" />
            <h4 className="text-sm font-bold text-sus-950">Credenciais do Banco de Dados PostgreSQL (e-SUS PEC)</h4>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <Label>Nome do Banco</Label>
              <Input
                value={bancoNome}
                onChange={(e) => setBancoNome(e.target.value)}
                placeholder="esus"
              />
            </div>
            <div>
              <Label>Usuário do Banco (Readonly)</Label>
              <Input
                value={usuario}
                onChange={(e) => setUsuario(e.target.value)}
                placeholder="painel_readonly"
                autoComplete="off"
              />
            </div>
            <div>
              <div className="flex items-center justify-between">
                <Label>Senha do Banco</Label>
                {cfg?.pec_senha_configurada && (
                  <span className="text-[10px] text-emerald-700 font-semibold">Configurada</span>
                )}
              </div>
              <div className="relative">
                <Input
                  type={verSenhaDb ? "text" : "password"}
                  value={senha}
                  onChange={(e) => setSenha(e.target.value)}
                  placeholder={cfg?.pec_senha_configurada ? "•••••• (vazio mantém)" : "Senha do Postgres"}
                  autoComplete="new-password"
                />
                <button
                  type="button"
                  onClick={() => setVerSenhaDb(!verSenhaDb)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-ink/40 hover:text-ink/80"
                >
                  {verSenhaDb ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>
          </div>

          <div className="mt-3">
            <Label>URL Web do Servidor PEC / e-SUS APS (opcional p/ links e portal)</Label>
            <Input
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="ex: http://192.168.1.100:8080"
            />
          </div>

          {!sshHabilitado && (
            <div className="mt-3">
              <Label>
                DSN Customizado (opcional) {cfg?.pec_database_configurada ? `— atual: ${cfg.pec_database_resumo}` : ""}
              </Label>
              <Input
                type="password"
                value={dsn}
                onChange={(e) => setDsn(e.target.value)}
                placeholder="postgresql://readonly:senha@servidor:5432/esus"
                autoComplete="new-password"
              />
              <p className="mt-1 text-[11px] text-ink/50">
                Se informado, sobrepõe as configurações automáticas de usuário, senha e porta.
              </p>
            </div>
          )}
        </div>

        {/* Fonte de dados avançada */}
        <div>
          <Label>Fonte de Dados Ativa</Label>
          <Select
            value={fonte}
            onChange={(e) => setFonte(e.target.value)}
          >
            <option value="auto">auto (Banco PEC se configurado → Arquivos locais → Mock)</option>
            <option value="postgres">postgres (Obrigatório banco oficial do PEC)</option>
            <option value="files">files (Arquivos locais em app/data/pec)</option>
            <option value="mock">mock (Demonstração estática)</option>
          </Select>
        </div>

        {/* Mensagens de Feedback */}
        {erro && (
          <div className="flex items-start gap-2 rounded-xl bg-red-50 p-3 text-sm font-medium text-red-700">
            <AlertTriangle className="h-5 w-5 shrink-0 text-red-500" />
            <div>
              <p className="font-bold">Aviso / Erro</p>
              <p className="text-xs">{erro}</p>
            </div>
          </div>
        )}

        {ok && (
          <div className="flex items-center gap-2 rounded-xl bg-emerald-50 p-3 text-sm font-medium text-emerald-800">
            <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" />
            <span>{ok}</span>
          </div>
        )}

        {/* Botões de Ação */}
        <div className="flex flex-wrap items-center gap-3 pt-2">
          <Button onClick={salvar} disabled={busy} className="gap-2">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            {busy ? "Salvando configurações…" : "Salvar Configuração"}
          </Button>

          <button
            type="button"
            onClick={testar}
            disabled={testando}
            className="inline-flex items-center gap-2 rounded-xl border border-sus-900/20 bg-white px-4 py-2.5 text-sm font-bold text-sus-900 shadow-sm transition hover:bg-sand disabled:opacity-50"
          >
            {testando ? <RefreshCw className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
            {testando ? "Testando Conexão…" : "Testar Conexão com o e-SUS PEC"}
          </button>
        </div>

        {/* Resultado Detalhado do Teste */}
        {teste && (
          <div
            className={`mt-4 rounded-xl border p-4 transition-all ${
              teste.ok
                ? "border-emerald-200 bg-emerald-50/50 text-emerald-950"
                : "border-red-200 bg-red-50/50 text-red-950"
            }`}
          >
            <div className="flex items-center justify-between gap-2 border-b border-sus-900/10 pb-3">
              <div className="flex items-center gap-2 font-bold">
                {teste.ok ? (
                  <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                ) : (
                  <AlertTriangle className="h-5 w-5 text-red-600" />
                )}
                <span>
                  {teste.ok
                    ? "Conexão Estabelecida com o e-SUS PEC!"
                    : "Falha na Comunicação com o Servidor"}
                </span>
              </div>
              <Badge variant={teste.ok ? "success" : "danger"}>
                {teste.ok ? "CONECTADO COM SUCESSO" : "NÃO CONECTOU"}
              </Badge>
            </div>

            {teste.ok && (
              <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-lg bg-white/80 p-2.5 shadow-xs">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-ink/50">Ativos no e-SUS / Bruto</p>
                  <p className="font-display text-lg font-black text-sus-950">
                    {(teste.total_cidadaos_ativos ?? teste.total_cidadaos ?? 0).toLocaleString("pt-BR")}
                    {teste.total_cidadaos ? (
                      <span className="ml-1 text-[11px] font-normal text-ink/50">
                        / {teste.total_cidadaos.toLocaleString("pt-BR")}
                      </span>
                    ) : null}
                  </p>
                </div>
                <div className="rounded-lg bg-white/80 p-2.5 shadow-xs">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-ink/50">Latência</p>
                  <p className="font-display text-lg font-black text-emerald-700">
                    {teste.latencia_ms ? `${teste.latencia_ms} ms` : "< 15 ms"}
                  </p>
                </div>
                <div className="rounded-lg bg-white/80 p-2.5 shadow-xs">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-ink/50">Canal Seguro</p>
                  <p className="font-display text-sm font-bold text-sus-900">
                    {teste.tunel_ssh ? "Túnel SSH Ativo" : "Conexão Direta"}
                  </p>
                </div>
                <div className="rounded-lg bg-white/80 p-2.5 shadow-xs">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-ink/50">Banco / Usuário</p>
                  <p className="truncate text-xs font-bold text-ink/80">
                    {teste.banco || "esus"} ({teste.usuario || "painel_readonly"})
                  </p>
                </div>
              </div>
            )}

            <p className="mt-3 text-xs text-ink/70">
              <span className="font-semibold">Diagnóstico:</span> {teste.detalhe}
            </p>
          </div>
        )}
      </div>
    </Card>

    {/* Card: Sincronização Periódica e em Segundo Plano de Pacientes */}
    <Card className="p-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-sus-900/10 pb-4">
        <div>
          <div className="flex items-center gap-2">
            <Users className="h-5 w-5 text-emerald-700" />
            <h3 className="font-display text-base font-bold text-sus-950">
              Sincronização Periódica de Pacientes (e-SUS PEC)
            </h3>
          </div>
          <p className="text-xs text-ink/60">
            Rotina em segundo plano que sincroniza e consolida prontuários e cadastros na base local com desduplicação inteligente.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {syncStatus?.em_execucao ? (
            <Badge variant="warning" className="gap-1.5 animate-pulse">
              <Loader2 className="h-3 w-3 animate-spin" />
              Sincronizando em 2º Plano...
            </Badge>
          ) : syncStatus?.ultimo_status === "SUCESSO" ? (
            <Badge variant="success" className="gap-1">
              <CheckCircle2 className="h-3 w-3" />
              Base Sincronizada
            </Badge>
          ) : syncStatus?.ultimo_status === "ERRO" ? (
            <Badge variant="danger" className="gap-1">
              <AlertTriangle className="h-3 w-3" />
              Falha na Sincronização
            </Badge>
          ) : (
            <Badge variant="outline">Aguardando Execução</Badge>
          )}
        </div>
      </div>

      {/* Métricas de Sincronização e Desduplicação */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="rounded-xl border border-sus-900/10 bg-sand/20 p-3">
          <p className="text-[10px] font-bold uppercase tracking-wider text-ink/50">Ativos na Base Local</p>
          <p className="font-display text-lg font-black text-emerald-700">
            {(syncStatus?.total_pacientes ?? 0).toLocaleString("pt-BR")}
          </p>
          <span className="text-[9px] text-ink/50">Lidos PEC: {(syncStatus?.ultimo_log?.total_lidos ?? 0).toLocaleString("pt-BR")}</span>
        </div>
        <div className="rounded-xl border border-sus-900/10 bg-sand/20 p-3">
          <p className="text-[10px] font-bold uppercase tracking-wider text-ink/50">Novos / Atualizados</p>
          <p className="font-display text-lg font-black text-sus-950">
            {(syncStatus?.ultimo_log?.total_inseridos ?? 0).toLocaleString("pt-BR")}
            <span className="ml-1 text-xs font-semibold text-ink/50">
              / {(syncStatus?.ultimo_log?.total_atualizados ?? 0).toLocaleString("pt-BR")}
            </span>
          </p>
        </div>
        <div className="rounded-xl border border-sus-900/10 bg-sand/20 p-3">
          <p className="text-[10px] font-bold uppercase tracking-wider text-ink/50">Ignorados (PEC)</p>
          <p className="font-display text-lg font-black text-amber-700">
            {((syncStatus?.ultimo_log?.total_ignorados_pec ?? 0) + (syncStatus?.ultimo_log?.total_removidos_inativos ?? 0)).toLocaleString("pt-BR")}
          </p>
          <span className="text-[9px] text-ink/50">Óbitos, mudanças e inativos</span>
        </div>
        <div className="rounded-xl border border-sus-900/10 bg-sand/20 p-3">
          <p className="text-[10px] font-bold uppercase tracking-wider text-ink/50">Duplicidades Unificadas</p>
          <p className="font-display text-lg font-black text-sus-900">
            {(syncStatus?.ultimo_log?.total_duplicados_mesclados ?? 0).toLocaleString("pt-BR")}
          </p>
          <span className="text-[9px] text-ink/50">Fichas mescladas</span>
        </div>
        <div className="rounded-xl border border-sus-900/10 bg-sand/20 p-3">
          <p className="text-[10px] font-bold uppercase tracking-wider text-ink/50">Última Execução</p>
          <p className="truncate text-xs font-bold text-ink/80">
            {syncStatus?.ultima_execucao
              ? new Date(syncStatus.ultima_execucao).toLocaleString("pt-BR")
              : "Ainda não executado"}
          </p>
          <span className="text-[9px] text-ink/50">
            {syncStatus?.ultimo_log?.duracao_segundos ? `Duração: ${syncStatus.ultimo_log.duracao_segundos}s` : ""}
          </span>
        </div>
      </div>

      {/* Configurações da Rotina Automática */}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-sus-900/10 bg-sand/15 p-4">
        <div className="flex items-center gap-3">
          <label className="relative inline-flex cursor-pointer items-center">
            <input
              type="checkbox"
              checked={syncAuto}
              onChange={(e) => setSyncAuto(e.target.checked)}
              className="peer sr-only"
            />
            <div className="peer h-6 w-11 rounded-full bg-sus-900/20 after:absolute after:left-[2px] after:top-[2px] after:h-5 after:w-5 after:rounded-full after:bg-white after:transition-all after:content-[''] peer-checked:bg-emerald-600 peer-checked:after:translate-x-full" />
          </label>
          <div>
            <p className="text-xs font-bold text-sus-950">Sincronização Periódica Automática</p>
            <p className="text-[11px] text-ink/60">Executa em segundo plano pelo worker sem interferir na performance do sistema</p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Label className="text-xs text-ink/70">Intervalo:</Label>
          <Select
            value={syncIntervalo}
            onChange={(e) => setSyncIntervalo(Number(e.target.value))}
            className="w-auto min-w-[190px] !h-9 text-xs font-semibold text-sus-950"
          >
            <option value={1}>A cada 1 hora</option>
            <option value={6}>A cada 6 horas (Recomendado)</option>
            <option value={12}>A cada 12 horas</option>
            <option value={24}>Diariamente (24 horas)</option>
          </Select>
            <button
              type="button"
              onClick={salvarConfigSync}
              disabled={salvandoConfigSync}
              className="inline-flex items-center gap-1.5 rounded-lg border border-sus-900/20 bg-white px-3 py-1.5 text-xs font-bold text-sus-900 shadow-xs hover:bg-sand disabled:opacity-50"
            >
              {salvandoConfigSync ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
              Salvar
            </button>
        </div>
      </div>

      {/* Botões de Ação */}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 pt-2">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            onClick={dispararSyncAgora}
            disabled={syncStatus?.em_execucao || disparandoSync}
            className="gap-2 bg-emerald-700 hover:bg-emerald-800 text-white"
          >
            {syncStatus?.em_execucao || disparandoSync ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            {syncStatus?.em_execucao ? "Sincronização em Andamento..." : "Sincronizar Pacientes Agora"}
          </Button>

          <button
            type="button"
            onClick={limparDuplicadosAgora}
            disabled={limpandoDup || syncStatus?.em_execucao}
            className="inline-flex items-center gap-1.5 rounded-xl border border-sus-900/20 bg-white px-3.5 py-2.5 text-xs font-bold text-sus-900 shadow-xs hover:bg-sand disabled:opacity-50"
          >
            {limpandoDup ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ShieldCheck className="h-3.5 w-3.5 text-emerald-700" />}
            {limpandoDup ? "Unificando base..." : "Unificar Duplicados e Limpar Inativos"}
          </button>

          {user?.is_superuser && (
            <button
              type="button"
              onClick={abrirModalResetPec}
              disabled={syncStatus?.em_execucao || disparandoSync || executandoReset}
              className="inline-flex items-center gap-1.5 rounded-xl border border-red-300 bg-red-50 px-3.5 py-2.5 text-xs font-bold text-red-800 shadow-xs hover:bg-red-100 disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5 text-red-700" />
              Limpar Pacientes e Ressincronizar PEC
            </button>
          )}
        </div>

        <button
          type="button"
          onClick={() => {
            carregarLogsSync();
            setModalLogsAberto(true);
          }}
          className="inline-flex items-center gap-1.5 text-xs font-bold text-sus-900 hover:text-sus-700 underline"
        >
          <History className="h-3.5 w-3.5" />
          Histórico e Auditoria de Sincronizações ({logsSync.length} logs)
        </button>
      </div>

      {/* Mensagens de Feedback da Sincronização */}
      {syncErro && (
        <div className="mt-4 flex items-start gap-2 rounded-xl bg-red-50 p-3 text-sm font-medium text-red-700">
          <AlertTriangle className="h-5 w-5 shrink-0 text-red-500" />
          <div>
            <p className="font-bold">Aviso / Erro na Sincronização</p>
            <p className="text-xs">{syncErro}</p>
          </div>
        </div>
      )}

      {syncOk && (
        <div className="mt-4 flex items-center gap-2 rounded-xl bg-emerald-50 p-3 text-sm font-medium text-emerald-800">
          <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" />
          <span>{syncOk}</span>
        </div>
      )}
    </Card>

    {/* Modal: Limpar Pacientes e Ressincronizar PEC */}
    {modalResetAberto && (
      <div
        className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-xs"
        onClick={() => !executandoReset && setModalResetAberto(false)}
      >
        <div
          className="max-h-[90vh] w-full max-w-lg overflow-auto rounded-2xl bg-white p-6 shadow-2xl"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="mb-4 flex items-center justify-between border-b border-sus-900/10 pb-3">
            <div className="flex items-center gap-2">
              <div className="rounded-lg bg-red-100 p-2 text-red-700">
                <ShieldAlert className="h-5 w-5" />
              </div>
              <div>
                <h3 className="font-display text-base font-bold text-sus-950">
                  Limpar Pacientes e Ressincronizar com o PEC
                </h3>
                <p className="text-xs text-ink/60">
                  Exclusivo para superusuários · Todos os prontuários serão gerados com códigos aleatórios
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => !executandoReset && setModalResetAberto(false)}
              className="rounded-lg p-1 text-ink/40 hover:bg-sand hover:text-ink/80"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          <form onSubmit={executarResetRessincronizar} className="space-y-4">
            {carregandoResetPreview ? (
              <div className="flex items-center gap-2 rounded-xl bg-sand/50 p-4 text-xs text-ink/70">
                <Loader2 className="h-4 w-4 animate-spin" /> Analisando base de pacientes...
              </div>
            ) : resetPreview ? (
              <div className="rounded-xl border border-sus-900/15 bg-sand/30 p-3.5 space-y-2 text-xs">
                <div className="grid grid-cols-3 gap-2 text-center">
                  <div className="rounded-lg bg-white p-2">
                    <p className="text-[10px] font-bold uppercase text-ink/50">Total Atual</p>
                    <p className="font-display text-base font-black text-sus-950">
                      {resetPreview.total_pacientes.toLocaleString("pt-BR")}
                    </p>
                  </div>
                  <div className="rounded-lg bg-white p-2">
                    <p className="text-[10px] font-bold uppercase text-ink/50">Sem Vínculos</p>
                    <p className="font-display text-base font-black text-emerald-700">
                      {resetPreview.pacientes_sem_vinculo.toLocaleString("pt-BR")}
                    </p>
                  </div>
                  <div className="rounded-lg bg-white p-2">
                    <p className="text-[10px] font-bold uppercase text-ink/50">Com Vínculos</p>
                    <p className="font-display text-base font-black text-amber-700">
                      {resetPreview.pacientes_com_vinculo.toLocaleString("pt-BR")}
                    </p>
                  </div>
                </div>
                {Object.keys(resetPreview.tabelas_vinculadas).length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {Object.entries(resetPreview.tabelas_vinculadas).map(([t, q]) => (
                      <span
                        key={t}
                        className="rounded border border-amber-200 bg-amber-50 px-2 py-0.5 font-mono text-[10px] text-amber-900"
                      >
                        {t}: {q}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ) : null}

            <div className="space-y-2 rounded-xl border border-red-200 bg-red-50/50 p-3.5 text-xs">
              <label className="flex cursor-pointer items-start gap-2.5">
                <input
                  type="radio"
                  name="modoResetPec"
                  checked={!resetLimparVinculos}
                  onChange={() => setResetLimparVinculos(false)}
                  className="mt-0.5"
                />
                <span>
                  <strong className="text-sus-950 block">Modo Seguro (Recomendado): remover apenas pacientes sem vínculos</strong>
                  <span className="text-ink/70">
                    Preserva pacientes que possuem filas, exames, viagens, oxigênio, APAC ou conta de usuário, remove todos os demais e ressincroniza com o e-SUS PEC.
                  </span>
                </span>
              </label>

              <label className="flex cursor-pointer items-start gap-2.5 pt-1 border-t border-red-200/70">
                <input
                  type="radio"
                  name="modoResetPec"
                  checked={resetLimparVinculos}
                  onChange={() => setResetLimparVinculos(true)}
                  className="mt-0.5"
                />
                <span>
                  <strong className="text-red-800 block">Reset TOTAL (100%): zerar todos os pacientes e registros vinculados</strong>
                  <span className="text-red-900/80">
                    Apaga também filas, exames lab, viagens, oxigênio operacional e APAC, desvincula contas de pacientes, zera 100% da tabela de pacientes e ressincroniza limpa do e-SUS PEC.
                  </span>
                </span>
              </label>
            </div>

            <div>
              <Label>Senha do Administrador *</Label>
              <Input
                type="password"
                value={resetSenha}
                onChange={(e) => setResetSenha(e.target.value)}
                placeholder="Digite sua senha atual de superusuário"
                autoComplete="current-password"
              />
            </div>

            <label className="flex cursor-pointer items-start gap-2 text-xs font-medium text-sus-950">
              <input
                type="checkbox"
                checked={resetConfirmado}
                onChange={(e) => setResetConfirmado(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded border-sus-900/30 text-red-700"
              />
              <span>
                Confirmo que compreendo que esta limpeza é irreversível e autorizo a ressincronização imediata com o e-SUS PEC.
              </span>
            </label>

            {resetErroModal && (
              <p className="rounded-xl bg-red-50 px-3 py-2 text-xs font-semibold text-red-700">
                {resetErroModal}
              </p>
            )}

            <div className="flex items-center justify-end gap-2 border-t border-sus-900/10 pt-3">
              <Button
                type="button"
                variant="outline"
                onClick={() => setModalResetAberto(false)}
                disabled={executandoReset}
                className="!w-auto"
              >
                Cancelar
              </Button>
              <Button
                type="submit"
                disabled={executandoReset || carregandoResetPreview}
                className="!w-auto !bg-red-700 !text-white hover:!bg-red-800 gap-2"
              >
                {executandoReset ? <Loader2 className="h-4 w-4 animate-spin" /> : <Trash2 className="h-4 w-4" />}
                {executandoReset ? "Limpando e iniciando sync…" : "Limpar e Ressincronizar PEC"}
              </Button>
            </div>
          </form>
        </div>
      </div>
    )}

    {/* Modal: Histórico de Sincronizações PEC */}
    {modalLogsAberto && (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-xs">
        <div className="flex max-h-[85vh] w-full max-w-3xl flex-col rounded-2xl bg-white shadow-2xl">
          <div className="flex items-center justify-between border-b border-sus-900/10 p-5">
            <div className="flex items-center gap-2">
              <History className="h-5 w-5 text-sus-900" />
              <h3 className="font-display text-base font-bold text-sus-950">
                Histórico de Sincronizações com o e-SUS PEC
              </h3>
            </div>
            <button
              type="button"
              onClick={() => setModalLogsAberto(false)}
              className="rounded-lg p-1 text-ink/40 hover:bg-sand hover:text-ink/80"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-5">
            {carregandoLogs ? (
              <div className="flex items-center justify-center py-8 text-sm text-ink/50">
                <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Carregando histórico...
              </div>
            ) : logsSync.length === 0 ? (
              <p className="py-8 text-center text-sm text-ink/50">
                Nenhum registro de sincronização encontrado. Clique em "Sincronizar Pacientes Agora" para iniciar.
              </p>
            ) : (
              <div className="space-y-3">
                {logsSync.map((l) => (
                  <div
                    key={l.id}
                    className="rounded-xl border border-sus-900/10 bg-sand/10 p-4 transition-all"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sus-900/10 pb-2">
                      <div className="flex items-center gap-2">
                        <Badge
                          variant={
                            l.status === "SUCESSO"
                              ? "success"
                              : l.status === "ERRO"
                              ? "danger"
                              : "warning"
                          }
                        >
                          {l.status}
                        </Badge>
                        <span className="text-xs font-bold text-sus-950">
                          {new Date(l.iniciado_em).toLocaleString("pt-BR")}
                        </span>
                        <span className="text-[11px] text-ink/50">
                          ({l.origem === "agendado" ? "Automático / Agendado" : "Disparo Manual"})
                        </span>
                      </div>
                      <span className="text-xs font-mono text-ink/60">
                        {l.duracao_segundos ? `${l.duracao_segundos}s` : "Em execução"}
                      </span>
                    </div>

                    <div className="mt-2.5 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                      <div>
                        <span className="text-[10px] text-ink/50 block">Lidos PEC:</span>
                        <span className="font-bold text-sus-950">{l.total_lidos}</span>
                      </div>
                      <div>
                        <span className="text-[10px] text-ink/50 block">Novos Inseridos:</span>
                        <span className="font-bold text-emerald-700">{l.total_inseridos}</span>
                      </div>
                      <div>
                        <span className="text-[10px] text-ink/50 block">Atualizados:</span>
                        <span className="font-bold text-blue-700">{l.total_atualizados}</span>
                      </div>
                      <div>
                        <span className="text-[10px] text-ink/50 block">Duplicidades Unificadas:</span>
                        <span className="font-bold text-amber-700">{l.total_duplicados_mesclados}</span>
                      </div>
                    </div>

                    {l.mensagem && (
                      <p className="mt-2 text-xs text-ink/75 bg-white/70 rounded-lg p-2 border border-sus-900/5">
                        {l.mensagem}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="flex justify-end border-t border-sus-900/10 p-4">
            <button
              type="button"
              onClick={() => setModalLogsAberto(false)}
              className="rounded-xl border border-sus-900/20 bg-white px-4 py-2 text-xs font-bold text-sus-900 shadow-xs hover:bg-sand"
            >
              Fechar
            </button>
          </div>
        </div>
      </div>
    )}
  </div>
);
}

// ---------- RNDS: credenciais e certificado ----------
function AbaRnds() {
  const [cfg, setCfg] = useState<Integracoes | null>(null);
  const [loading, setLoading] = useState(true);
  const [amb, setAmb] = useState("homologacao");
  const [identificadorSolicitante, setIdentificadorSolicitante] = useState("");
  const [cnesAutorizado, setCnesAutorizado] = useState("");
  const [authUrl, setAuthUrl] = useState("");
  const [servicesUrl, setServicesUrl] = useState("");
  const [cert, setCert] = useState("");
  const [key, setKey] = useState("");
  const [pfxArquivo, setPfxArquivo] = useState<File | null>(null);
  const [pfxSenha, setPfxSenha] = useState("");
  const [pfxBusy, setPfxBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [validando, setValidando] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  const [val, setVal] = useState<RndsTesteConexao | null>(null);
  const certRef = useRef<HTMLInputElement>(null);
  const pfxRef = useRef<HTMLInputElement>(null);
  const [prontidao, setProntidao] = useState<RndsProntidao | null>(null);
  const [teste, setTeste] = useState<RndsTesteConexao | null>(null);
  const [envios, setEnvios] = useState<RndsEnvioLog[]>([]);
  const [status, setStatus] = useState<RndsStatus | null>(null);
  const [filtroStatus, setFiltroStatus] = useState("");
  const [carregandoEnvios, setCarregandoEnvios] = useState(false);
  const [reprocessando, setReprocessando] = useState<number | null>(null);

  const recarregarFila = () => {
    setCarregandoEnvios(true);
    Promise.all([
      fetchRndsEnvios({ status: filtroStatus || undefined, limite: 50 }),
      fetchRndsStatus(),
    ])
      .then(([lista, st]) => {
        setEnvios(lista);
        setStatus(st);
      })
      .catch(() => {})
      .finally(() => setCarregandoEnvios(false));
  };

  useEffect(() => {
    fetchIntegracoes()
      .then((c) => {
        setCfg(c);
        setAmb(c.rnds_ambiente);
        setIdentificadorSolicitante(c.rnds_identificador_solicitante || "");
        setCnesAutorizado(c.rnds_cnes_autorizado || "");
        setAuthUrl(c.rnds_auth_url || "");
        setServicesUrl(c.rnds_services_url || "");
      })
      .catch((e: unknown) => setErro(msgErro(e, "Falha ao carregar.")))
      .finally(() => setLoading(false));
    fetchRndsProntidao().then(setProntidao).catch(() => {});
    fetchRndsEnvios({ limite: 50 }).then(setEnvios).catch(() => {});
    fetchRndsStatus().then(setStatus).catch(() => {});
  }, []);

  function lerArquivo(e: React.ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    if (!f) return;
    const r = new FileReader();
    r.onload = () => setCert(String(r.result ?? ""));
    r.readAsText(f);
  }

  async function salvar() {
    setErro("");
    setOk("");
    setBusy(true);
    try {
      const payload: Record<string, unknown> = {
        rnds_ambiente: amb,
        rnds_identificador_solicitante: identificadorSolicitante.trim(),
        rnds_cnes_autorizado: cnesAutorizado.trim(),
        rnds_auth_url: authUrl.trim(),
        rnds_services_url: servicesUrl.trim(),
      };
      if (cert.trim()) payload.rnds_cert_pem = cert.trim();
      if (key.trim()) payload.rnds_key_pem = key.trim();
      setCfg(await saveRnds(payload));
      setKey("");
      setOk("Credenciais RNDS salvas.");
    } catch (e: unknown) {
      setErro(msgErro(e, "Erro ao salvar."));
    } finally {
      setBusy(false);
    }
  }

  async function validar() {
    setValidando(true);
    setVal(null);
    try {
      setVal(await validarRnds());
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao validar."));
    } finally {
      setValidando(false);
    }
  }

  async function importarPfx() {
    if (!pfxArquivo) {
      setErro("Selecione o arquivo .pfx ou .p12.");
      return;
    }
    setErro("");
    setOk("");
    setPfxBusy(true);
    try {
      const r = await importarCertificadoPfxRnds(pfxArquivo, pfxSenha);
      setCfg(await fetchIntegracoes());
      setProntidao(await fetchRndsProntidao().catch(() => null));
      setPfxArquivo(null);
      setPfxSenha("");
      if (pfxRef.current) pfxRef.current.value = "";
      setOk(
        `Certificado A1 importado (${r.cadeia} certificado(s) na cadeia` +
          (r.certificado.valido_ate ? `, válido até ${r.certificado.valido_ate}` : "") +
          ")."
      );
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao importar o .pfx."));
    } finally {
      setPfxBusy(false);
    }
  }

  async function testarConexao() {
    setTeste(null);
    setErro("");
    setOk("");
    try {
      const r = await testarRndsConexao();
      setTeste(r);
      setProntidao(await fetchRndsProntidao());
      if (r.ok) setOk(r.detalhe || "Operação concluída.");
      else setErro(r.detalhe || "Falha na operação.");
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha no teste de conexão mTLS."));
    }
  }

  async function reprocessar(id: number) {
    setReprocessando(id);
    setErro("");
    setOk("");
    try {
      const r = await reprocessarRndsEnvio(id);
      setOk(`Envio #${r.envio.id} reprocessado: ${r.envio.status}.`);
      recarregarFila();
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao reprocessar envio."));
    } finally {
      setReprocessando(null);
    }
  }

  if (loading) return <p className="text-sm text-ink/50">Carregando…</p>;

  return (
    <Card className="max-w-2xl p-6">
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <p className="font-display text-base font-bold text-sus-950">RNDS — Rede Nacional de Dados em Saúde</p>
        <Badge variant={amb === "producao" ? "danger" : "warning"}>{amb === "producao" ? "PRODUÇÃO" : "HOMOLOGAÇÃO"}</Badge>
        {cfg?.rnds_cert_configurado ? <Badge variant="success">certificado enviado</Badge> : <Badge variant="warning">sem certificado</Badge>}
      </div>
      <div className="space-y-3">
        <div>
          <Label>Ambiente</Label>
          <Select value={amb} onChange={(e) => setAmb(e.target.value)}>
            <option value="homologacao">Homologação</option>
            <option value="producao">Produção</option>
          </Select>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label>Identificador do solicitante (DATASUS)</Label>
            <Input value={identificadorSolicitante} onChange={(e) => setIdentificadorSolicitante(e.target.value)} placeholder="ID fornecido no credenciamento (não é o CNES)" autoComplete="off" />
          </div>
          <div>
            <Label>CNES autorizado pela credencial</Label>
            <Input value={cnesAutorizado} onChange={(e) => setCnesAutorizado(e.target.value)} placeholder="Ex.: 2147009" inputMode="numeric" maxLength={7} autoComplete="off" />
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label>Auth URL (opcional)</Label>
            <Input value={authUrl} onChange={(e) => setAuthUrl(e.target.value)} placeholder="https://ehr-auth-hmg.saude.gov.br/api" />
          </div>
          <div>
            <Label>Services URL (opcional)</Label>
            <Input value={servicesUrl} onChange={(e) => setServicesUrl(e.target.value)} placeholder="https://ehr-services-hmg.saude.gov.br/api" />
          </div>
        </div>
        <div className="rounded-xl border border-sus-900/10 bg-sand/30 p-3">
          <p className="mb-2 text-xs font-bold uppercase tracking-wide text-sus-900/60">
            Certificado A1 (.pfx / .p12)
          </p>
          <div className="grid gap-2 sm:grid-cols-2">
            <input
              ref={pfxRef}
              type="file"
              accept=".pfx,.p12"
              onChange={(e) => setPfxArquivo(e.target.files?.[0] ?? null)}
              className="text-xs text-ink/60 file:mr-2 file:rounded-lg file:border-0 file:bg-sus-900 file:px-3 file:py-1.5 file:text-xs file:font-bold file:text-white"
            />
            <Input
              type="password"
              value={pfxSenha}
              onChange={(e) => setPfxSenha(e.target.value)}
              placeholder="Senha do .pfx"
              autoComplete="new-password"
            />
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button onClick={importarPfx} disabled={pfxBusy || !pfxArquivo}>
              {pfxBusy ? "Importando…" : "Importar certificado A1"}
            </Button>
            <span className="text-xs text-ink/50">
              O arquivo e a senha não ficam salvos: o servidor extrai certificado e chave.
            </span>
          </div>
        </div>
        <div>
          <Label>Ou cole o certificado digital X.509 (PEM)</Label>
          <textarea
            value={cert || ""}
            onChange={(e) => setCert(e.target.value)}
            placeholder={cfg?.rnds_cert_resumo ? `Atual: ${cfg.rnds_cert_resumo} (cole novo p/ trocar)` : "Cole o certificado digital PEM..."}
            rows={4}
            className="w-full rounded-xl border border-sus-900/15 bg-white px-3.5 py-2.5 font-mono text-xs text-ink outline-none placeholder:text-ink/35 focus:border-sus-700"
          />
          <input ref={certRef} type="file" accept=".pem,.crt,.cer" onChange={lerArquivo} className="mt-1 text-xs text-ink/60" />
        </div>
        <div>
          <Label>Chave privada (PEM, opcional — nunca exibida)</Label>
          <Input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder={cfg?.rnds_key_configurada ? "Configurada — preencha p/ trocar" : "Cole a chave privada correspondente..."} autoComplete="new-password" />
        </div>
        {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">{erro}</p>}
        {ok && <p className="rounded-xl bg-teal/10 px-3 py-2 text-sm font-medium text-teal">{ok}</p>}
        <div className="flex flex-wrap gap-2">
          <Button onClick={salvar} disabled={busy}>{busy ? "Salvando…" : "Salvar credenciais"}</Button>
          <button onClick={validar} disabled={validando} className="rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-bold text-sus-900 hover:bg-sand disabled:opacity-50">
            {validando ? "Validando…" : "Validar e ver status"}
          </button>
          <button onClick={testarConexao} className="inline-flex items-center gap-1.5 rounded-xl bg-sus-900 px-4 py-2.5 text-sm font-bold text-white hover:bg-sus-800 disabled:opacity-50">
            <ShieldCheck className="h-4 w-4" />
            Testar Conexão e Autenticação (mTLS)
          </button>
        </div>
        {teste && (
          <div className={`rounded-xl px-3 py-2 text-sm font-medium ${teste.ok ? "bg-teal/10 text-teal" : "bg-red-50 text-red-700"}`}>
            {teste.detalhe}
            {teste.token_obtido && <Badge variant="success" className="ml-2">token JWT obtido</Badge>}
            {teste.metadata_ok && <Badge variant="success" className="ml-2">FHIR metadata OK</Badge>}
            {teste.vinculo_verificado && <Badge variant="success" className="ml-2">vínculo CNS/CNES OK</Badge>}
            {typeof teste.latencia_ms === "number" && <span className="ml-2 text-xs opacity-70">{teste.latencia_ms} ms</span>}
          </div>
        )}
        {prontidao && (
          <div className="rounded-xl border border-sus-900/10 bg-sand/40 p-3">
            <p className="mb-2 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-sus-900/60">
              <ShieldCheck className="h-3.5 w-3.5" /> Checklist de prontidão RNDS
            </p>
            <ul className="space-y-1.5">
              {prontidao.itens.map((it) => (
                <li key={it.chave} className="flex items-start gap-2 text-xs">
                  {it.ok ? (
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal" />
                  ) : (
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                  )}
                  <span className={it.ok ? "text-ink/70" : "font-medium text-amber-900"}>
                    {it.rotulo}
                    {it.detalhe ? <span className="text-ink/45"> — {it.detalhe}</span> : null}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {val && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Badge variant={val.ok ? "success" : "danger"}>link {val.link}</Badge>
              <span className="text-xs text-ink/60">ambiente {val.ambiente}</span>
              {val.certificado.configurado && typeof val.certificado.dias_restantes === "number" && (
                <span className="text-xs text-ink/60">
                  cert válido até {val.certificado.valido_ate} ({val.certificado.dias_restantes} dias)
                </span>
              )}
              {val.chave_configurada && <Badge variant="outline">chave OK</Badge>}
            </div>
            {val.pendencias.length > 0 && (
              <ul className="list-disc space-y-1 rounded-xl bg-amber-50 px-6 py-3 text-xs font-medium text-amber-900">
                {val.pendencias.map((p, i) => <li key={i}>{p}</li>)}
              </ul>
            )}
          </div>
        )}

        {/* Fila e histórico de envios RNDS */}
        <div className="rounded-xl border border-sus-900/10">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sus-900/10 px-3 py-2.5">
            <p className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-sus-900/60">
              <Layers className="h-3.5 w-3.5" /> Fila e histórico de envios RNDS
              {status && <span className="rounded-full bg-sand px-2 py-0.5 text-[10px] text-sus-900">{status.total_envios}</span>}
            </p>
            <div className="flex items-center gap-1.5">
              <Select
                value={filtroStatus}
                onChange={(e) => {
                  setFiltroStatus(e.target.value);
                  setCarregandoEnvios(true);
                  fetchRndsEnvios({ status: e.target.value || undefined, limite: 50 })
                    .then(setEnvios)
                    .catch(() => {})
                    .finally(() => setCarregandoEnvios(false));
                }}
                className="!py-1.5 !text-xs"
              >
                <option value="">Todos</option>
                <option value="PENDENTE">Pendente</option>
                <option value="ENVIADO">Enviado</option>
                <option value="ERRO_VALIDACAO">Erro de validação</option>
                <option value="REJEITADO_RNDS">Rejeitado pela RNDS</option>
                <option value="ERRO_TRANSPORTE">Erro de transporte</option>
              </Select>
              <button onClick={recarregarFila} disabled={carregandoEnvios} className="rounded-lg border border-sus-900/15 p-1.5 text-sus-900 hover:bg-sand disabled:opacity-50" title="Recarregar">
                <RefreshCw className={`h-3.5 w-3.5 ${carregandoEnvios ? "animate-spin" : ""}`} />
              </button>
            </div>
          </div>
          {envios.length === 0 ? (
            <p className="px-3 py-3 text-xs text-ink/45">Nenhum envio RNDS registrado.</p>
          ) : (
            <div className="max-h-72 overflow-auto">
              <table className="w-full text-xs">
                <thead className="sticky top-0 bg-sand/80 text-left text-[10px] uppercase tracking-wide text-sus-900/50">
                  <tr>
                    <th className="px-3 py-1.5">#</th>
                    <th className="px-3 py-1.5">Tipo/Recurso</th>
                    <th className="px-3 py-1.5">Status</th>
                    <th className="px-3 py-1.5">HTTP</th>
                    <th className="px-3 py-1.5">Detalhe / OperationOutcome</th>
                    <th className="px-3 py-1.5"></th>
                  </tr>
                </thead>
                <tbody>
                  {envios.map((e) => (
                    <tr key={e.id} className="border-t border-sus-900/5 align-top">
                      <td className="px-3 py-1.5 font-mono text-ink/60">{e.id}</td>
                      <td className="px-3 py-1.5 font-medium text-sus-950">{e.tipo_recurso} · {e.recurso_id ?? "—"}</td>
                      <td className="px-3 py-1.5">
                        <Badge variant={e.status === "ENVIADO" ? "success" : e.status === "PENDENTE" ? "warning" : "danger"}>{e.status}</Badge>
                      </td>
                      <td className="px-3 py-1.5 font-mono text-ink/60">{e.http_status ?? "—"}</td>
                      <td className="max-w-[18rem] px-3 py-1.5 text-ink/60">
                        {e.resposta_resumo || e.erro || "—"}
                        {e.operation_outcome?.issue?.length ? (
                          <ul className="mt-1 list-disc space-y-0.5 pl-3 text-[10px] text-red-700">
                            {e.operation_outcome.issue.slice(0, 3).map((i, idx) => (
                              <li key={idx}>{i.code ? `[${i.code}] ` : ""}{i.diagnostics}</li>
                            ))}
                          </ul>
                        ) : null}
                      </td>
                      <td className="px-3 py-1.5">
                        {e.status !== "ENVIADO" && e.status !== "PENDENTE" && (
                          <button
                            onClick={() => reprocessar(e.id)}
                            disabled={reprocessando === e.id}
                            className="inline-flex items-center gap-1 rounded-lg border border-sus-900/15 px-2 py-1 text-[10px] font-bold text-sus-900 hover:bg-sand disabled:opacity-50"
                          >
                            <RefreshCw className={`h-3 w-3 ${reprocessando === e.id ? "animate-spin" : ""}`} /> Reprocessar
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}

// ---------- RMDS: SES-MG / Resolução SES/MG nº 11.569/2026 ----------
function AbaRmds() {
  const [cfg, setCfg] = useState<RmdsConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  const [teste, setTeste] = useState<RmdsTeste | null>(null);
  const [remessas, setRemessas] = useState<RmdsRemessa[]>([]);
  const [competencia, setCompetencia] = useState(new Date().toISOString().slice(0, 7));
  const [gerando, setGerando] = useState(false);
  const [enviando, setEnviando] = useState<number | null>(null);
  const [form, setForm] = useState({
    rmds_habilitado: false,
    rmds_adesao_status: "nao_aderido",
    rmds_termo_adesao: "",
    rmds_ponto_focal_titular: "",
    rmds_ponto_focal_suplente: "",
    rmds_unidade_regional: "SRS Passos",
    rmds_ambiente: "homologacao",
    rmds_endpoint_url: "",
    rmds_auth_url: "",
    rmds_auth_tipo: "oauth2_mtls",
    rmds_client_id: "",
    rmds_dominios: { regulacao_tfd: true, farmacia: true, encaminhamentos: true, devolutiva: true },
    rmds_envio_automatico: false,
    rmds_intervalo_horas: 24,
    rmds_ignorar_ja_enviado_rnds: true,
  });
  const [secret, setSecret] = useState("");
  const [cert, setCert] = useState("");
  const [key, setKey] = useState("");

  const carregar = () =>
    Promise.all([fetchRmds(), fetchRmdsRemessas()])
      .then(([c, lista]) => {
        setCfg(c);
        setForm({
          rmds_habilitado: c.rmds_habilitado,
          rmds_adesao_status: c.rmds_adesao_status,
          rmds_termo_adesao: c.rmds_termo_adesao,
          rmds_ponto_focal_titular: c.rmds_ponto_focal_titular,
          rmds_ponto_focal_suplente: c.rmds_ponto_focal_suplente,
          rmds_unidade_regional: c.rmds_unidade_regional,
          rmds_ambiente: c.rmds_ambiente,
          rmds_endpoint_url: c.rmds_endpoint_url,
          rmds_auth_url: c.rmds_auth_url,
          rmds_auth_tipo: c.rmds_auth_tipo,
          rmds_client_id: c.rmds_client_id,
          rmds_dominios: c.rmds_dominios,
          rmds_envio_automatico: c.rmds_envio_automatico,
          rmds_intervalo_horas: c.rmds_intervalo_horas,
          rmds_ignorar_ja_enviado_rnds: c.rmds_ignorar_ja_enviado_rnds,
        });
        setRemessas(lista);
      })
      .catch((e: unknown) => setErro(msgErro(e, "Falha ao carregar RMDS.")))
      .finally(() => setLoading(false));

  useEffect(() => {
    carregar();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function salvar() {
    setErro("");
    setOk("");
    setBusy(true);
    try {
      const payload: Record<string, unknown> = { ...form };
      if (secret) payload.rmds_secret = secret;
      if (cert.trim()) payload.rmds_cert_pem = cert.trim();
      if (key.trim()) payload.rmds_key_pem = key.trim();
      const atualizado = await saveRmds(payload);
      setCfg(atualizado);
      setSecret("");
      setKey("");
      setCert("");
      setOk("Configuração RMDS salva.");
    } catch (e: unknown) {
      setErro(msgErro(e, "Erro ao salvar RMDS."));
    } finally {
      setBusy(false);
    }
  }

  async function testar() {
    setTeste(null);
    setErro("");
    setOk("");
    try {
      const r = await testarRmdsConexao();
      setTeste(r);
      if (r.ok) setOk(r.detalhe || "Operação concluída.");
      else setErro(r.detalhe || "Falha na operação.");
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao testar RMDS."));
    }
  }

  async function gerar() {
    setGerando(true);
    setErro("");
    setOk("");
    try {
      const dominios = Object.entries(form.rmds_dominios)
        .filter(([, ativo]) => ativo)
        .map(([d]) => d);
      const r = await gerarRemessaRmds(competencia, dominios);
      baixarBlob(r.blob, r.nomeArquivo);
      setOk(
        `Arquivo ${r.nomeArquivo} gerado (${r.totalRegistros} registros, SHA-256 ${r.sha256.slice(0, 12)}…).`
      );
      setRemessas(await fetchRmdsRemessas());
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao gerar arquivo de remessa RMDS."));
    } finally {
      setGerando(false);
    }
  }

  async function enviar(id: number) {
    setEnviando(id);
    setErro("");
    setOk("");
    try {
      const r = await enviarRemessaRmds(id);
      if (r.ok) setOk(r.detalhe || "Operação concluída.");
      else setErro(r.detalhe || "Falha na operação.");
      setRemessas(await fetchRmdsRemessas());
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao enviar remessa RMDS."));
    } finally {
      setEnviando(null);
    }
  }

  if (loading) return <p className="text-sm text-ink/50">Carregando…</p>;

  const corAdesao =
    form.rmds_adesao_status === "ativo"
      ? "success"
      : form.rmds_adesao_status === "em_plano_de_trabalho"
      ? "warning"
      : "danger";

  return (
    <div className="max-w-3xl space-y-4">
      <Card className="p-6">
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <p className="font-display text-base font-bold text-sus-950">RMDS — Rede Mineira de Dados em Saúde</p>
          <Badge variant={corAdesao as "success" | "warning" | "danger"}>
            {form.rmds_adesao_status === "ativo"
              ? "ATIVO"
              : form.rmds_adesao_status === "em_plano_de_trabalho"
              ? "EM PLANO DE TRABALHO"
              : "NÃO ADERIDO"}
          </Badge>
          <Badge variant={form.rmds_ambiente === "producao" ? "danger" : "warning"}>
            {form.rmds_ambiente === "producao" ? "PRODUÇÃO" : "HOMOLOGAÇÃO"}
          </Badge>
          {cfg?.rmds_cert_configurado ? <Badge variant="success">certificado enviado</Badge> : <Badge variant="warning">sem certificado</Badge>}
        </div>
        <p className="mb-4 rounded-xl bg-sus-50 px-3 py-2 text-xs text-sus-900/70">
          Resolução SES/MG nº 11.569/2026 · Unidade Regional padrão <strong>SRS Passos</strong>.
          A RMDS é complementar à RNDS: resultados laboratoriais já aceitos pela RNDS
          <strong> não são reenviados</strong> ao estado.
        </p>

        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label>Status de adesão municipal</Label>
              <Select value={form.rmds_adesao_status} onChange={(e) => setForm({ ...form, rmds_adesao_status: e.target.value })}>
                <option value="nao_aderido">Não aderido</option>
                <option value="em_plano_de_trabalho">Em Plano de Trabalho</option>
                <option value="ativo">Ativo</option>
              </Select>
            </div>
            <div>
              <Label>Número do Termo de Adesão</Label>
              <Input value={form.rmds_termo_adesao} onChange={(e) => setForm({ ...form, rmds_termo_adesao: e.target.value })} placeholder="TERMO-2026/001" />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label>Ponto Focal Municipal (titular)</Label>
              <Input value={form.rmds_ponto_focal_titular} onChange={(e) => setForm({ ...form, rmds_ponto_focal_titular: e.target.value })} placeholder="Nome e cargo" />
            </div>
            <div>
              <Label>Ponto Focal Municipal (suplente)</Label>
              <Input value={form.rmds_ponto_focal_suplente} onChange={(e) => setForm({ ...form, rmds_ponto_focal_suplente: e.target.value })} placeholder="Nome e cargo" />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label>Unidade Regional de Saúde</Label>
              <Input value={form.rmds_unidade_regional} onChange={(e) => setForm({ ...form, rmds_unidade_regional: e.target.value })} placeholder="SRS Passos" />
            </div>
            <div>
              <Label>Ambiente</Label>
              <Select value={form.rmds_ambiente} onChange={(e) => setForm({ ...form, rmds_ambiente: e.target.value })}>
                <option value="homologacao">Homologação</option>
                <option value="producao">Produção</option>
              </Select>
            </div>
          </div>

          <div className="rounded-xl border border-sus-900/10 p-3">
            <p className="mb-2 text-xs font-bold uppercase tracking-wide text-sus-900/60">Chaves seletoras por domínio</p>
            <div className="grid grid-cols-2 gap-2">
              {([
                ["regulacao_tfd", "Regulação e TFD"],
                ["farmacia", "Assistência Farmacêutica"],
                ["encaminhamentos", "Encaminhamentos / Teleconsultoria"],
                ["devolutiva", "Receber Devolutiva da Rede"],
              ] as const).map(([chave, rotulo]) => (
                <label key={chave} className="flex items-center gap-2 rounded-lg bg-sand/40 px-2.5 py-1.5 text-xs font-medium text-sus-900">
                  <input
                    type="checkbox"
                    checked={form.rmds_dominios[chave]}
                    onChange={(e) => setForm({ ...form, rmds_dominios: { ...form.rmds_dominios, [chave]: e.target.checked } })}
                    className="h-3.5 w-3.5 accent-sus-900"
                  />
                  {rotulo}
                </label>
              ))}
            </div>
            <div className="mt-2 flex items-center gap-2 rounded-lg bg-teal/5 px-2.5 py-1.5 text-[11px] font-medium text-teal">
              <ShieldCheck className="h-3.5 w-3.5" /> Política anti-duplicidade com a RNDS ativa
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label>Endpoint RMDS (SES-MG)</Label>
              <Input value={form.rmds_endpoint_url} onChange={(e) => setForm({ ...form, rmds_endpoint_url: e.target.value })} placeholder="https://..." />
            </div>
            <div>
              <Label>Auth URL / Token</Label>
              <Input value={form.rmds_auth_url} onChange={(e) => setForm({ ...form, rmds_auth_url: e.target.value })} placeholder="https://..." />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label>Tipo de autenticação</Label>
              <Select value={form.rmds_auth_tipo} onChange={(e) => setForm({ ...form, rmds_auth_tipo: e.target.value })}>
                <option value="oauth2_mtls">OAuth2 + mTLS</option>
                <option value="oauth2">OAuth2</option>
                <option value="token">Token</option>
              </Select>
            </div>
            <div>
              <Label>Client ID SES-MG</Label>
              <Input value={form.rmds_client_id} onChange={(e) => setForm({ ...form, rmds_client_id: e.target.value })} placeholder="client-id-rmds" autoComplete="off" />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label>Secret {cfg?.rmds_secret_configurado ? "(configurado — preencha p/ trocar)" : ""}</Label>
              <Input type="password" value={secret} onChange={(e) => setSecret(e.target.value)} placeholder="••••••" autoComplete="new-password" />
            </div>
            <div>
              <Label>Intervalo do envio automático (horas)</Label>
              <Input type="number" min={1} max={168} value={form.rmds_intervalo_horas} onChange={(e) => setForm({ ...form, rmds_intervalo_horas: Number(e.target.value) })} />
            </div>
          </div>
          <div>
            <Label>Certificado digital X.509 (PEM)</Label>
            <textarea
              value={cert}
              onChange={(e) => setCert(e.target.value)}
              placeholder={cfg?.rmds_cert_resumo ? `Atual: ${cfg.rmds_cert_resumo} (cole novo p/ trocar)` : "Cole o certificado digital PEM..."}
              rows={3}
              className="w-full rounded-xl border border-sus-900/15 bg-white px-3.5 py-2.5 font-mono text-xs text-ink outline-none placeholder:text-ink/35 focus:border-sus-700"
            />
          </div>
          <div>
            <Label>Chave privada (PEM, opcional — nunca exibida)</Label>
            <Input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder={cfg?.rmds_key_configurada ? "Configurada — preencha p/ trocar" : "Cole a chave privada..."} autoComplete="new-password" />
          </div>
          <label className="flex items-center gap-2 text-xs font-medium text-sus-900">
            <input type="checkbox" checked={form.rmds_habilitado} onChange={(e) => setForm({ ...form, rmds_habilitado: e.target.checked })} className="h-3.5 w-3.5 accent-sus-900" />
            Habilitar conector RMDS
          </label>
          <label className="flex items-center gap-2 text-xs font-medium text-sus-900">
            <input type="checkbox" checked={form.rmds_envio_automatico} onChange={(e) => setForm({ ...form, rmds_envio_automatico: e.target.checked })} className="h-3.5 w-3.5 accent-sus-900" />
            Envio automático mensal por competência (worker com advisory lock)
          </label>

          {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">{erro}</p>}
          {ok && <p className="rounded-xl bg-teal/10 px-3 py-2 text-sm font-medium text-teal">{ok}</p>}

          <div className="flex flex-wrap gap-2">
            <Button onClick={salvar} disabled={busy}>{busy ? "Salvando…" : "Salvar configuração RMDS"}</Button>
            <button onClick={testar} className="inline-flex items-center gap-1.5 rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-bold text-sus-900 hover:bg-sand">
              <Server className="h-4 w-4" /> Testar Conexão RMDS
            </button>
            <button onClick={gerar} disabled={gerando} className="inline-flex items-center gap-1.5 rounded-xl bg-sus-900 px-4 py-2.5 text-sm font-bold text-white hover:bg-sus-800 disabled:opacity-50">
              {gerando ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileArchive className="h-4 w-4" />}
              {gerando ? "Gerando…" : "Gerar Arquivo de Remessa RMDS (ZIP)"}
            </button>
          </div>
          {teste && (
            <div className={`rounded-xl px-3 py-2 text-sm font-medium ${teste.ok ? "bg-teal/10 text-teal" : "bg-red-50 text-red-700"}`}>
              {teste.detalhe}
              {typeof teste.latencia_ms === "number" && <span className="ml-2 text-xs opacity-70">{teste.latencia_ms} ms</span>}
            </div>
          )}
        </div>
      </Card>

      <Card className="p-6">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <p className="font-display text-base font-bold text-sus-950">Remessas RMDS por competência</p>
          <div className="flex items-center gap-2">
            <Input type="month" value={competencia} onChange={(e) => setCompetencia(e.target.value)} className="!w-auto !py-1.5 !text-xs" />
            <button onClick={gerar} disabled={gerando} className="rounded-lg border border-sus-900/15 px-2.5 py-1.5 text-xs font-bold text-sus-900 hover:bg-sand disabled:opacity-50">
              Gerar ZIP
            </button>
          </div>
        </div>
        {remessas.length === 0 ? (
          <p className="rounded-xl bg-sand/60 px-3 py-3 text-xs text-ink/55">Nenhuma remessa gerada ainda.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-left text-[10px] uppercase tracking-wide text-sus-900/50">
                <tr>
                  <th className="px-2 py-1.5">Competência</th>
                  <th className="px-2 py-1.5">Arquivo</th>
                  <th className="px-2 py-1.5">Registros</th>
                  <th className="px-2 py-1.5">SHA-256</th>
                  <th className="px-2 py-1.5">Status</th>
                  <th className="px-2 py-1.5"></th>
                </tr>
              </thead>
              <tbody>
                {remessas.map((r) => (
                  <tr key={r.id} className="border-t border-sus-900/5">
                    <td className="px-2 py-1.5 font-mono text-sus-900">{r.competencia}</td>
                    <td className="px-2 py-1.5 text-ink/70">{r.nome_arquivo}</td>
                    <td className="px-2 py-1.5 font-mono text-ink/70">{r.total_registros}</td>
                    <td className="px-2 py-1.5 font-mono text-[10px] text-ink/45">{r.sha256.slice(0, 12)}…</td>
                    <td className="px-2 py-1.5"><Badge variant={r.status === "ENVIADO" ? "success" : "outline"}>{r.status}</Badge></td>
                    <td className="px-2 py-1.5">
                      <div className="flex items-center gap-1">
                        <button
                          onClick={() => baixarRemessaRmds(r.id).then((b) => baixarBlob(b, r.nome_arquivo)).catch(() => {})}
                          className="rounded-lg border border-sus-900/15 p-1 text-sus-900 hover:bg-sand"
                          title="Baixar ZIP"
                        >
                          <Download className="h-3 w-3" />
                        </button>
                        {r.status !== "ENVIADO" && (
                          <button
                            onClick={() => enviar(r.id)}
                            disabled={enviando === r.id}
                            className="rounded-lg border border-sus-900/15 p-1 text-sus-900 hover:bg-sand disabled:opacity-50"
                            title="Enviar via API RMDS"
                          >
                            {enviando === r.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Send className="h-3 w-3" />}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

// ---------- Aba: WhatsApp / Notificações aos Pacientes ----------
function AbaWhatsApp() {
  const [config, setConfig] = useState<WhatsAppConfig>({
    whatsapp_habilitado: false,
    whatsapp_provedor: "api_oficial",
    whatsapp_api_url: "",
    whatsapp_token_configurado: false,
    whatsapp_api_token: "",
    whatsapp_instancia_id: "",
    whatsapp_notificar_entrada_fila: true,
    whatsapp_notificar_agendamento: true,
    whatsapp_ddd_padrao: "35",
  });
  const [carregando, setCarregando] = useState(true);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState("");
  const [sucesso, setSucesso] = useState("");
  const [verToken, setVerToken] = useState(false);

  // Teste de disparo
  const [telefoneTeste, setTelefoneTeste] = useState("");
  const [testando, setTestando] = useState(false);
  const [resultadoTeste, setResultadoTeste] = useState<{ sucesso: boolean; status: string; erro?: string } | null>(null);

  // Logs de envio
  const [logs, setLogs] = useState<WhatsAppLogItem[]>([]);
  const [carregandoLogs, setCarregandoLogs] = useState(false);

  useEffect(() => {
    carregar();
  }, []);

  async function carregar() {
    setCarregando(true);
    setErro("");
    try {
      const c = await whatsappObterConfig();
      setConfig(c);
      await carregarLogs();
    } catch (e: any) {
      setErro(msgErro(e, "Falha ao carregar configurações do WhatsApp."));
    } finally {
      setCarregando(false);
    }
  }

  async function carregarLogs() {
    setCarregandoLogs(true);
    try {
      const data = await whatsappLogs(25);
      setLogs(data);
    } catch {
      // silencioso
    } finally {
      setCarregandoLogs(false);
    }
  }

  async function salvar(e: React.FormEvent) {
    e.preventDefault();
    setSalvando(true);
    setErro("");
    setSucesso("");
    try {
      const res = await whatsappSalvarConfig(config);
      setConfig(res);
      setSucesso("Configurações do WhatsApp salvas com sucesso!");
      setTimeout(() => setSucesso(""), 4000);
    } catch (e: any) {
      setErro(msgErro(e, "Erro ao salvar configurações do WhatsApp."));
    } finally {
      setSalvando(false);
    }
  }

  async function testarEnvio(e: React.FormEvent) {
    e.preventDefault();
    if (!telefoneTeste.trim()) return;
    setTestando(true);
    setResultadoTeste(null);
    try {
      const res = await whatsappTestar(telefoneTeste);
      setResultadoTeste(res);
      await carregarLogs();
    } catch (e: any) {
      setResultadoTeste({
        sucesso: false,
        status: "erro",
        erro: msgErro(e, "Erro ao tentar enviar mensagem de teste."),
      });
    } finally {
      setTestando(false);
    }
  }

  return (
    <div className="space-y-6">
      <Card className="max-w-3xl p-6">
        <div className="flex items-center gap-2 border-b border-sus-900/10 pb-4 mb-5">
          <MessageCircle className="h-5 w-5 text-teal" />
          <div>
            <h2 className="font-display text-base font-bold text-sus-950">
              Notificações via WhatsApp aos Pacientes
            </h2>
            <p className="text-xs text-ink/60">
              Disparo automático de mensagens para entrada na fila e confirmação de agendamentos com orientações clínicas de preparo.
            </p>
          </div>
        </div>

        {carregando ? (
          <div className="flex items-center justify-center py-10 text-xs text-ink/60">
            <Loader2 className="h-5 w-5 animate-spin mr-2 text-teal" /> Carregando configurações…
          </div>
        ) : (
          <form onSubmit={salvar} className="space-y-5">
            {/* Habilitar / Desabilitar */}
            <div className="rounded-xl border border-sus-900/10 bg-sand/30 p-4">
              <label className="flex items-center gap-3 cursor-pointer">
                <input
                  type="checkbox"
                  checked={config.whatsapp_habilitado}
                  onChange={(e) => setConfig({ ...config, whatsapp_habilitado: e.target.checked })}
                  className="h-4 w-4 rounded accent-teal cursor-pointer"
                />
                <div>
                  <span className="font-bold text-xs text-sus-950 block">
                    Ativar integração e disparos automáticos via WhatsApp
                  </span>
                  <span className="text-[11px] text-ink/60">
                    Quando desativado, os operadores ainda podem usar o botão de "Copiar Mensagem" ou "Abrir no WhatsApp" manualmente.
                  </span>
                </div>
              </label>
            </div>

            {/* Provedor */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <Label className="text-xs font-bold text-sus-950">
                  Provedor de Conexão WhatsApp <span className="text-red-500">*</span>
                </Label>
                <Select
                  value={config.whatsapp_provedor}
                  onChange={(e) => setConfig({ ...config, whatsapp_provedor: e.target.value })}
                  className="mt-1"
                >
                  <option value="api_oficial">Meta Cloud API (Oficial / WhatsApp Business)</option>
                  <option value="z_api">Z-API (Instância Conectada por QR Code)</option>
                  <option value="evolution">Evolution API (Open-source / Auto-hospedado)</option>
                  <option value="webhook_generico">Webhook REST Genérico (POST JSON)</option>
                </Select>
                <p className="mt-1 text-[11px] text-ink/50">
                  Selecione o gateway ou provedor contratado pelo município.
                </p>
              </div>

              <div>
                <Label className="text-xs font-bold text-sus-950">
                  DDD Padrão do Município
                </Label>
                <Input
                  value={config.whatsapp_ddd_padrao}
                  onChange={(e) => setConfig({ ...config, whatsapp_ddd_padrao: e.target.value })}
                  placeholder="35"
                  maxLength={2}
                  className="mt-1 text-xs"
                />
                <p className="mt-1 text-[11px] text-ink/50">
                  Usado automaticamente quando o telefone do paciente é cadastrado sem DDD.
                </p>
              </div>
            </div>

            {/* URL e Instância */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <Label className="text-xs font-bold text-sus-950">
                  URL da API / Endpoint
                </Label>
                <Input
                  value={config.whatsapp_api_url}
                  onChange={(e) => setConfig({ ...config, whatsapp_api_url: e.target.value })}
                  placeholder="https://api.z-api.io/instances/SUA_INSTANCIA/token/SEU_TOKEN"
                  autoComplete="off"
                  name="whatsapp_gateway_endpoint"
                  className="mt-1 text-xs font-mono"
                />
                <p className="mt-1 text-[11px] text-ink/50">
                  URL completa do endpoint de envio de mensagem de texto.
                </p>
              </div>

              <div>
                <Label className="text-xs font-bold text-sus-950">
                  Instância ID / Phone Number ID (opcional)
                </Label>
                <Input
                  value={config.whatsapp_instancia_id}
                  onChange={(e) => setConfig({ ...config, whatsapp_instancia_id: e.target.value })}
                  placeholder="Ex: 3A59B28D... ou 104928374928"
                  autoComplete="off"
                  name="whatsapp_gateway_instance_id"
                  className="mt-1 text-xs font-mono"
                />
                <p className="mt-1 text-[11px] text-ink/50">
                  ID da instância ou número remetente no provedor.
                </p>
              </div>
            </div>

            {/* Token com toggle */}
            <div>
              <div className="flex items-center justify-between">
                <Label className="text-xs font-bold text-sus-950">
                  Token de Autenticação / Bearer Token / API Key
                </Label>
                <button
                  type="button"
                  onClick={() => setVerToken(!verToken)}
                  className="text-[11px] text-teal font-semibold hover:underline"
                >
                  {verToken ? "Ocultar token" : "Exibir token"}
                </button>
              </div>
              <Input
                type={verToken ? "text" : "password"}
                value={config.whatsapp_api_token}
                onChange={(e) => setConfig({ ...config, whatsapp_api_token: e.target.value })}
                placeholder="Token de acesso Bearer ou Client-Token"
                autoComplete="new-password"
                name="whatsapp_gateway_api_token"
                className="mt-1 text-xs font-mono"
              />
              <p className="mt-1 text-[11px] text-ink/50">
                Armazenado com segurança no servidor e nunca exposto publicamente no repositório.
              </p>
            </div>

            {/* Gatilhos de Notificação Automática */}
            <div className="rounded-xl border border-sus-900/10 p-4 space-y-3">
              <p className="text-xs font-bold text-sus-950">
                Gatilhos de Notificação Automática
              </p>
              <div className="space-y-2">
                <label className="flex items-center gap-2 cursor-pointer text-xs font-semibold text-sus-900">
                  <input
                    type="checkbox"
                    checked={config.whatsapp_notificar_entrada_fila}
                    onChange={(e) =>
                      setConfig({ ...config, whatsapp_notificar_entrada_fila: e.target.checked })
                    }
                    className="accent-teal h-4 w-4"
                  />
                  <span>1. Entrada na Fila de Exames / Solicitações</span>
                </label>
                <p className="text-[11px] text-ink/60 pl-6">
                  Envia mensagem com o código do pedido, procedimento solicitado e orientações assim que o pedido for lançado pelo PSF ou Central.
                </p>

                <label className="flex items-center gap-2 cursor-pointer text-xs font-semibold text-sus-900 pt-1">
                  <input
                    type="checkbox"
                    checked={config.whatsapp_notificar_agendamento}
                    onChange={(e) =>
                      setConfig({ ...config, whatsapp_notificar_agendamento: e.target.checked })
                    }
                    className="accent-teal h-4 w-4"
                  />
                  <span>2. Agendamento Confirmado / Marcação em Lote</span>
                </label>
                <p className="text-[11px] text-ink/60 pl-6">
                  Envia confirmação com data, horário, local/laboratório conveniado e o preparo clínico necessário (jejum de 8 a 12h ou orientações específicas).
                </p>
              </div>
            </div>

            {erro && (
              <div className="rounded-xl bg-red-50 border border-red-200 p-3 text-xs font-semibold text-red-800">
                {erro}
              </div>
            )}

            {sucesso && (
              <div className="rounded-xl bg-teal/10 border border-teal/20 p-3 text-xs font-semibold text-teal">
                ✓ {sucesso}
              </div>
            )}

            <div className="flex justify-end pt-2">
              <Button type="submit" disabled={salvando} className="bg-teal text-white text-xs font-bold px-6">
                <Save className="h-4 w-4 mr-1.5" />
                {salvando ? "Salvando…" : "Salvar Configurações do WhatsApp"}
              </Button>
            </div>
          </form>
        )}
      </Card>

      {/* Teste de Disparo */}
      <Card className="max-w-3xl p-6">
        <div className="flex items-center gap-2 border-b border-sus-900/10 pb-4 mb-4">
          <Send className="h-5 w-5 text-teal" />
          <div>
            <h3 className="font-display text-sm font-bold text-sus-950">
              Testar Conectividade e Disparo de Mensagem
            </h3>
            <p className="text-xs text-ink/60">
              Envie uma mensagem de teste para o seu próprio WhatsApp para verificar se as credenciais e a URL da API estão funcionando.
            </p>
          </div>
        </div>

        <form onSubmit={testarEnvio} className="space-y-3">
          <div className="flex flex-col sm:flex-row gap-3">
            <div className="flex-1">
              <Label className="text-xs font-bold text-sus-950">Número de WhatsApp para Teste</Label>
              <Input
                value={telefoneTeste}
                onChange={(e) => setTelefoneTeste(e.target.value)}
                placeholder="Ex: (35) 99999-9999 ou 35999999999"
                className="mt-1 text-xs"
                required
              />
            </div>
            <div className="flex items-end">
              <Button
                type="submit"
                disabled={testando || !telefoneTeste.trim()}
                className="bg-sus-900 hover:bg-sus-950 text-white text-xs font-bold h-10 w-full sm:w-auto px-5"
              >
                {testando ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin mr-1.5" /> Enviando teste…
                  </>
                ) : (
                  <>
                    <Send className="h-4 w-4 mr-1.5" /> Enviar Mensagem de Teste
                  </>
                )}
              </Button>
            </div>
          </div>

          {resultadoTeste && (
            <div
              className={`rounded-xl border p-3.5 text-xs font-medium ${
                resultadoTeste.sucesso
                  ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                  : "bg-red-50 border-red-200 text-red-900"
              }`}
            >
              <div className="flex items-center gap-2 font-bold mb-1">
                {resultadoTeste.sucesso ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                ) : (
                  <AlertTriangle className="h-4 w-4 text-red-600" />
                )}
                <span>{resultadoTeste.sucesso ? "Envio bem-sucedido!" : "Falha no envio"}</span>
              </div>
              <p>{resultadoTeste.erro || "Mensagem de teste disparada com sucesso."}</p>
            </div>
          )}
        </form>
      </Card>

      {/* Histórico / Logs */}
      <Card className="max-w-3xl p-6">
        <div className="flex items-center justify-between border-b border-sus-900/10 pb-4 mb-4">
          <div className="flex items-center gap-2">
            <History className="h-5 w-5 text-teal" />
            <div>
              <h3 className="font-display text-sm font-bold text-sus-950">
                Histórico Recente de Notificações
              </h3>
              <p className="text-xs text-ink/60">
                Últimos registros de disparos efetuados pelo sistema com status de entrega e erros.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={carregarLogs}
            disabled={carregandoLogs}
            className="flex items-center gap-1.5 rounded-lg border border-sus-900/15 px-3 py-1.5 text-xs font-bold text-sus-900 hover:bg-sand transition"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${carregandoLogs ? "animate-spin" : ""}`} />
            Atualizar
          </button>
        </div>

        {logs.length === 0 ? (
          <p className="text-center py-6 text-xs text-ink/50">
            Nenhuma notificação registrada ainda.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-sus-900/10 text-[10px] uppercase font-bold text-ink/50">
                <tr>
                  <th className="py-2 px-2">Data/Hora</th>
                  <th className="py-2 px-2">Evento</th>
                  <th className="py-2 px-2">Telefone</th>
                  <th className="py-2 px-2">Status</th>
                  <th className="py-2 px-2">Detalhes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-sus-900/5">
                {logs.map((log) => (
                  <tr key={log.id} className="hover:bg-sand/30">
                    <td className="py-2.5 px-2 text-ink/70 whitespace-nowrap">
                      {new Date(log.criado_em).toLocaleString("pt-BR")}
                    </td>
                    <td className="py-2.5 px-2 font-semibold text-sus-950 capitalize">
                      {log.tipo_evento?.replace("_", " ") || "Notificação"}
                    </td>
                    <td className="py-2.5 px-2 font-mono text-ink/80">
                      {log.telefone_destinatario}
                    </td>
                    <td className="py-2.5 px-2 whitespace-nowrap">
                      <span
                        className={`inline-block rounded px-2 py-0.5 text-[10px] font-bold ${
                          log.status === "enviado"
                            ? "bg-emerald-100 text-emerald-800"
                            : log.status === "erro"
                            ? "bg-red-100 text-red-800"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {log.status?.toUpperCase()}
                      </span>
                    </td>
                    <td className="py-2.5 px-2 text-[11px] text-ink/60 truncate max-w-xs" title={log.erro || log.mensagem}>
                      {log.erro ? (
                        <span className="text-red-600 font-semibold">{log.erro}</span>
                      ) : (
                        log.mensagem || "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

// ---------- Aba: Procedimentos / Exames Permitidos (SIGTAP) ----------
const EXAMES_ROTINA_PADRAO = [
  "0202020380", // HEMOGRAMA COMPLETO
  "0202010473", // DOSAGEM DE GLICOSE
  "0202010295", // DOSAGEM DE COLESTEROL TOTAL
  "0202010279", // DOSAGEM DE COLESTEROL HDL
  "0202010260", // DOSAGEM DE COLESTEROL LDL
  "0202010678", // DOSAGEM DE TRIGLICERIDEOS
  "0202010694", // DOSAGEM DE UREIA
  "0202010317", // DOSAGEM DE CREATININA
  "0202010643", // DOSAGEM DE TGO
  "0202010651", // DOSAGEM DE TGP
  "0202010422", // DOSAGEM DE FOSFATASE ALCALINA
  "0202050017", // ANALISE DE CARACTERES FISICOS, ELEMENTOS E SEDIMENTO DA URINA (EAS)
  "0202040143", // PESQUISA DE SANGUE OCULTO NAS FEZES
  "0202020142", // DETERMINACAO DE VHS
  "0202010503", // DOSAGEM DE HEMOGLOBINA GLICOSILADA
  "0202060250", // DOSAGEM DE TSH
  "0202010600", // DOSAGEM DE POTASSIO
  "0202010635", // DOSAGEM DE SODIO
];

/** Códigos locais/inventados pelo município (prefixo 99...) e não oficiais do SIGTAP. */
function ehCodigoLocal(codigo?: string | null): boolean {
  return (codigo || "").trim().startsWith("99");
}

function AbaExamesPermitidos() {
  const [loading, setLoading] = useState(true);
  const [salvando, setSalvando] = useState(false);
  const [procedimentos, setProcedimentos] = useState<ExamePermitidoItem[]>([]);
  const [selecionados, setSelecionados] = useState<Set<string>>(new Set());
  const [tiposFila, setTiposFila] = useState<{
    id: string;
    nome: string;
    codigo?: string;
    categoria?: "LABORATORIO" | "MARCACAO_DIRETA";
    tipo_fila?: string;
  }[]>([]);
  const [tipoFilaAtiva, setTipoFilaAtiva] = useState<string>("");
  const [examesPorFila, setExamesPorFila] = useState<Record<string, Set<string>>>({});
  const [valoresCombinados, setValoresCombinados] = useState<Record<string, string>>({});
  const [busca, setBusca] = useState("");
  const [filtro, setFiltro] = useState<"todos" | "habilitados" | "desmarcados" | "locais">("todos");
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  const [alterado, setAlterado] = useState(false);

  // Inclusão manual de procedimento compatível com SIGTAP (Subagente 4)
  const [modalNovo, setModalNovo] = useState(false);
  const [novoCodigo, setNovoCodigo] = useState("");
  const [novoDescricao, setNovoDescricao] = useState("");
  const [novoComplexidade, setNovoComplexidade] = useState("MC");
  const [novoInstrumento, setNovoInstrumento] = useState("BPA-C");
  const [novoValorSa, setNovoValorSa] = useState("0,00");
  const [novoValorSh, setNovoValorSh] = useState("0,00");
  const [novoValorSp, setNovoValorSp] = useState("0,00");
  const [novoValorCombinado, setNovoValorCombinado] = useState("");
  const [novoSemCodigo, setNovoSemCodigo] = useState(false);
  const [novoCodigoFat, setNovoCodigoFat] = useState("");
  const [buscaSigtapRef, setBuscaSigtapRef] = useState("");
  const [resultadosSigtapRef, setResultadosSigtapRef] = useState<SigtapProc[]>([]);
  const [buscandoSigtapRef, setBuscandoSigtapRef] = useState(false);
  const [procSigtapRefSel, setProcSigtapRefSel] = useState<SigtapProc | null>(null);
  const [salvandoNovo, setSalvandoNovo] = useState(false);
  const [erroNovo, setErroNovo] = useState("");

  // Importação em lote de Valor Contrato Local (.doc/.docx/.xlsx/.csv/.pdf)
  type LinhaContratoEditavel = ContratoLocalPreviewItem & {
    selecionado: boolean;
    valor_contrato_str: string;
    criar_novo: boolean;
    criar_oficial: boolean;
    nome_exame_novo: string;
    codigo_interno_novo: string;
  };
  const [modalImportContrato, setModalImportContrato] = useState(false);
  const [importArquivo, setImportArquivo] = useState<File | null>(null);
  const [importPrevia, setImportPrevia] = useState<ContratoLocalPreviewOut | null>(null);
  const [importLinhas, setImportLinhas] = useState<LinhaContratoEditavel[]>([]);
  const [importCarregando, setImportCarregando] = useState(false);
  const [importAplicando, setImportAplicando] = useState(false);
  const [importErro, setImportErro] = useState("");
  const [importFiltroStatus, setImportFiltroStatus] = useState<
    "todos" | "selecionados" | "modificado" | "novo" | "nao_identificado"
  >("todos");
  const [importFiltroSecao, setImportFiltroSecao] = useState<string>("");
  const [importBusca, setImportBusca] = useState("");
  const [importModo, setImportModo] = useState<"mesclar" | "substituir">("mesclar");
  const [importEditandoLinhaId, setImportEditandoLinhaId] = useState<number | null>(null);
  const [importBuscaCatalogo, setImportBuscaCatalogo] = useState("");

  function abrirModalImportContrato() {
    setModalImportContrato(true);
    setImportArquivo(null);
    setImportPrevia(null);
    setImportLinhas([]);
    setImportErro("");
    setImportFiltroStatus("todos");
    setImportFiltroSecao("");
    setImportBusca("");
    setImportModo("mesclar");
    setImportEditandoLinhaId(null);
    setImportBuscaCatalogo("");
  }

  async function gerarPreviaContrato(fileToParse?: File | null) {
    const alvo = fileToParse ?? importArquivo;
    if (!alvo) {
      setImportErro("Selecione um arquivo (.doc, .docx, .xlsx, .csv ou .pdf) para gerar a prévia.");
      return;
    }
    setImportCarregando(true);
    setImportErro("");
    try {
      const prev = await previewImportacaoContratoLocal(alvo);
      setImportPrevia(prev);
      // A revisão mostra somente itens acionáveis. Os idênticos ao valor vigente
      // (SIGTAP/contrato local) ficam ocultos e nunca são enviados na confirmação.
      const revisao = prev.itens_revisao ?? prev.itens.filter((it) => !it.oculto_identico);
      setImportLinhas(
        revisao.map((it) => ({
          ...it,
          selecionado: (it.selecionado_padrao || it.precisa_criar) && Boolean(it.codigo_sigtap || it.precisa_criar),
          valor_contrato_str: it.valor_contrato.toFixed(2).replace(".", ","),
          criar_novo: Boolean(it.precisa_criar),
          criar_oficial: Boolean(it.precisa_criar),
          nome_exame_novo: it.nome_arquivo,
          codigo_interno_novo: "",
        })),
      );
      setImportFiltroStatus("todos");
      setImportFiltroSecao("");
      setImportEditandoLinhaId(null);
    } catch (e: unknown) {
      setImportErro(msgErro(e, "Não foi possível ler os exames/valores deste arquivo."));
      setImportPrevia(null);
      setImportLinhas([]);
    } finally {
      setImportCarregando(false);
    }
  }

  function atualizarVinculoLinha(
    linhaId: number,
    codigo: string,
    descricao: string,
    valorSigtap: number,
    valorCombAtual: number,
  ) {
    setImportLinhas((prev) =>
      prev.map((l) => {
        if (l.linha_id !== linhaId) return l;
        const vNum = parseFloat(l.valor_contrato_str.replace(/\./g, "").replace(",", ".")) || l.valor_contrato;
        return {
          ...l,
          codigo_sigtap: codigo,
          descricao_sigtap: descricao,
          valor_sigtap_atual: valorSigtap,
          valor_combinado_atual: valorCombAtual,
          diferenca_sigtap: Math.round((vNum - valorSigtap) * 100) / 100,
          criar_novo: false,
          criar_oficial: false,
          precisa_criar: false,
          // Vínculo feito manualmente pelo gestor entra na revisão como item acionável.
          classificacao: "modificado",
          oculto_identico: false,
          selecionado: Boolean(codigo),
        };
      }),
    );
    setImportEditandoLinhaId(null);
    setImportBuscaCatalogo("");
  }

  function alternarCriarNovoLinha(linhaId: number, ativar: boolean) {
    setImportLinhas((prev) =>
      prev.map((l) => {
        if (l.linha_id !== linhaId) return l;
        return {
          ...l,
          criar_novo: ativar,
          // O botão manual sempre cria código local 99..., nunca o código oficial do arquivo.
          criar_oficial: false,
          selecionado: ativar
            ? true
            : Boolean(l.codigo_sigtap) && l.selecionado_padrao && l.classificacao !== "novo",
        };
      }),
    );
  }

  function marcarNaoEncontradosParaCriarLocal(ativar: boolean) {
    setImportLinhas((prev) =>
      prev.map((l) => {
        if (l.status !== "nao_encontrado" && !(!l.codigo_sigtap && l.status === "ambiguo")) return l;
        if (l.status !== "nao_encontrado") return l;
        return {
          ...l,
          criar_novo: ativar,
          criar_oficial: false,
          selecionado: ativar,
        };
      }),
    );
  }

  const importLinhasFiltradas = useMemo(() => {
    const q = importBusca.trim().toLowerCase();
    return importLinhas.filter((l) => {
      if (importFiltroSecao && l.secao !== importFiltroSecao) return false;
      if (importFiltroStatus === "selecionados" && !l.selecionado) return false;
      if (importFiltroStatus === "modificado" && l.classificacao !== "modificado") return false;
      if (importFiltroStatus === "novo" && l.classificacao !== "novo") return false;
      if (importFiltroStatus === "nao_identificado" && l.classificacao !== "nao_identificado") return false;
      if (importBusca.trim()) {
        if (
          !normalizarBusca(
            `${l.nome_arquivo} ${l.codigo_sigtap} ${l.descricao_sigtap}`
          ).includes(normalizarBusca(importBusca))
        ) {
          return false;
        }
      }
      return true;
    });
  }, [importLinhas, importFiltroSecao, importFiltroStatus, importBusca]);

  const opcoesCatalogoFiltradas = useMemo(() => {
    const base = importPrevia?.catalogo_opcoes ?? [];
    const q = normalizarBusca(importBuscaCatalogo);
    if (!q) return base.slice(0, 30);
    return base
      .filter((o) =>
        normalizarBusca(`${o.codigo} ${o.descricao}`).includes(q)
      )
      .slice(0, 40);
  }, [importPrevia, importBuscaCatalogo]);

  const codigosSelecionadosMapa = useMemo(() => {
    const mapa = new Map<string, number>();
    const novos: {
      nome_exame: string;
      codigo_interno: string;
      codigo_sigtap?: string;
      criar_sigtap?: boolean;
      valor_contrato: number;
    }[] = [];
    let duplicadosSelecionados = 0;
    for (const l of importLinhas) {
      if (!l.selecionado) continue;
      const val = parseFloat(l.valor_contrato_str.replace(/\./g, "").replace(",", "."));
      if (isNaN(val) || val <= 0) continue;
      const valRound = Math.round(val * 100) / 100;
      if (l.criar_novo) {
        const nomeEx = (l.nome_exame_novo || l.nome_arquivo || "").trim();
        if (l.criar_oficial && l.codigo_sigtap) {
          // Código SIGTAP válido lido do arquivo e ainda ausente do catálogo local.
          novos.push({
            nome_exame: nomeEx || l.descricao_sigtap || l.codigo_sigtap,
            codigo_interno: "",
            codigo_sigtap: l.codigo_sigtap,
            criar_sigtap: true,
            valor_contrato: valRound,
          });
        } else if (nomeEx.length >= 2) {
          novos.push({
            nome_exame: nomeEx,
            codigo_interno: (l.codigo_interno_novo || "").trim(),
            valor_contrato: valRound,
          });
        }
        continue;
      }
      if (!l.codigo_sigtap) continue;
      if (mapa.has(l.codigo_sigtap)) duplicadosSelecionados += 1;
      mapa.set(l.codigo_sigtap, valRound);
    }
    return {
      mapa,
      novos,
      totalProntos: mapa.size + novos.length,
      duplicadosSelecionados,
    };
  }, [importLinhas]);

  async function confirmarAplicacaoContratoLocal() {
    if (codigosSelecionadosMapa.totalProntos === 0) {
      setImportErro("Selecione ao menos um exame vinculado ou marcado para criar código local sem SIGTAP.");
      return;
    }
    setImportAplicando(true);
    setImportErro("");
    try {
      // No modo "substituir", os itens idênticos ocultados que já possuem
      // contrato local precisam ser reenviados para NÃO serem zerados.
      // Itens ocultos sem contrato local permanecem como estão (sem escrita extra).
      const mapaFinal = new Map(codigosSelecionadosMapa.mapa);
      if (importModo === "substituir" && importPrevia) {
        for (const it of importPrevia.itens) {
          if (
            it.classificacao === "identico" &&
            it.codigo_sigtap &&
            it.valor_combinado_atual > 0 &&
            !mapaFinal.has(it.codigo_sigtap)
          ) {
            mapaFinal.set(it.codigo_sigtap, Math.round(it.valor_contrato * 100) / 100);
          }
        }
      }
      const itens = [
        ...Array.from(mapaFinal.entries()).map(([codigo_sigtap, valor_contrato]) => ({
          codigo_sigtap,
          valor_contrato,
        })),
        ...codigosSelecionadosMapa.novos.map((n) => ({
          valor_contrato: n.valor_contrato,
          criar_novo: !n.criar_sigtap,
          criar_sigtap: Boolean(n.criar_sigtap),
          codigo_sigtap: n.codigo_sigtap || "",
          nome_exame: n.nome_exame,
          codigo_interno: n.codigo_interno,
        })),
      ];
      const resp = await confirmarImportacaoContratoLocal(itens, importModo);
      setModalImportContrato(false);
      const criadosInfo =
        resp.total_criados_sem_sigtap && resp.total_criados_sem_sigtap > 0
          ? `, ${resp.total_criados_sem_sigtap} novo(s) criado(s) com código próprio 99... (não faturáveis no BPA)`
          : "";
      const criadosSigtapInfo =
        resp.total_criados_sigtap && resp.total_criados_sigtap > 0
          ? `, ${resp.total_criados_sigtap} código(s) SIGTAP do arquivo cadastrado(s) no catálogo local`
          : "";
      setOk(
        `Valor Contrato Local atualizado com sucesso para ${resp.total_recebidos} exame(s) (${resp.total_atualizados} alterado(s)${criadosInfo}${criadosSigtapInfo}, ${resp.total_valores_combinados_ativos} ativo(s) no município). Os valores oficiais SIGTAP/SUS foram preservados.`,
      );
      await carregar();
    } catch (e: unknown) {
      setImportErro(msgErro(e, "Falha ao aplicar os valores de contrato local."));
    } finally {
      setImportAplicando(false);
    }
  }

  useEffect(() => {
    const termo = buscaSigtapRef.trim();
    if (!modalNovo || !novoSemCodigo || termo.length < 2) {
      setResultadosSigtapRef([]);
      setBuscandoSigtapRef(false);
      return;
    }
    let cancelado = false;
    const timer = setTimeout(async () => {
      setBuscandoSigtapRef(true);
      try {
        const resp = await labSigtap(termo, undefined, 1, 15, false);
        if (!cancelado) {
          setResultadosSigtapRef(pagData<SigtapProc>(resp));
        }
      } catch {
        if (!cancelado) setResultadosSigtapRef([]);
      } finally {
        if (!cancelado) setBuscandoSigtapRef(false);
      }
    }, 250);
    return () => {
      cancelado = true;
      clearTimeout(timer);
    };
  }, [buscaSigtapRef, modalNovo, novoSemCodigo]);

  function selecionarProcedimentoSigtapRef(proc: SigtapProc) {
    setProcSigtapRefSel(proc);
    setNovoCodigoFat(proc.codigo);
    setNovoValorSa(Number(proc.valor_sa || 0).toFixed(2).replace(".", ","));
    setNovoValorSh(Number(proc.valor_sh || 0).toFixed(2).replace(".", ","));
    setNovoValorSp(Number(proc.valor_sp || 0).toFixed(2).replace(".", ","));
    if (proc.complexidade) setNovoComplexidade(proc.complexidade);
    if (proc.instrumento) setNovoInstrumento(proc.instrumento);
    if (!novoDescricao.trim()) {
      setNovoDescricao(proc.descricao);
    }
    setBuscaSigtapRef("");
    setResultadosSigtapRef([]);
  }

  function limparBuscaSigtapRef() {
    setBuscaSigtapRef("");
    setResultadosSigtapRef([]);
    setProcSigtapRefSel(null);
  }

  async function criarProcedimentoManual() {
    setErroNovo("");
    const codLimpo = novoCodigo.trim().replace(/\D/g, "");
    if (!novoSemCodigo && codLimpo.length !== 10) {
      setErroNovo("O código SIGTAP padrão deve conter exatamente 10 dígitos numéricos.");
      return;
    }
    const codFatLimpo = novoCodigoFat.trim().replace(/\D/g, "");
    if (novoSemCodigo && codFatLimpo && codFatLimpo.length !== 10) {
      setErroNovo("O código SIGTAP para faturamento deve conter exatamente 10 dígitos numéricos.");
      return;
    }
    if (novoDescricao.trim().length < 3) {
      setErroNovo("A descrição do procedimento deve ter no mínimo 3 caracteres.");
      return;
    }
    setSalvandoNovo(true);
    try {
      const vSa = parseFloat(novoValorSa.replace(/\./g, "").replace(",", ".")) || 0;
      const vSh = parseFloat(novoValorSh.replace(/\./g, "").replace(",", ".")) || 0;
      const vSp = parseFloat(novoValorSp.replace(/\./g, "").replace(",", ".")) || 0;
      const vComb = parseFloat(novoValorCombinado.replace(/\./g, "").replace(",", ".")) || 0;
      const resp = await labSigtapCriar({
        codigo: novoSemCodigo ? novoCodigo.trim() : codLimpo,
        descricao: novoDescricao.trim().toUpperCase(),
        complexidade: novoComplexidade,
        instrumento: novoInstrumento,
        valor_sa: vSa,
        valor_sh: vSh,
        valor_sp: vSp,
        valor_combinado: Math.max(0, vComb),
        sem_codigo_especifico: novoSemCodigo,
        codigo_faturamento_sigtap: codFatLimpo,
      });
      setOk(`Procedimento ${resp.codigo} cadastrado com sucesso.`);
      setModalNovo(false);
      setNovoCodigo("");
      setNovoDescricao("");
      setNovoValorSa("0,00");
      setNovoValorSh("0,00");
      setNovoValorSp("0,00");
      setNovoValorCombinado("");
      setNovoSemCodigo(false);
      setNovoCodigoFat("");
      limparBuscaSigtapRef();
      await carregar();
    } catch (e: unknown) {
      setErroNovo(msgErro(e, "Falha ao cadastrar procedimento manual compatível com o SIGTAP."));
    } finally {
      setSalvandoNovo(false);
    }
  }

  useEffect(() => {
    carregar();
  }, []);

  async function carregar() {
    setLoading(true);
    setErro("");
    try {
      const data = await fetchExamesPermitidos();
      setProcedimentos(data.procedimentos_sigtap || []);
      setTiposFila(data.tipos_fila || []);
      setSelecionados(new Set(data.codigos_habilitados || []));

      const mapaPorFila: Record<string, Set<string>> = {};
      for (const [tf, cods] of Object.entries(data.exames_por_tipo_fila || {})) {
        mapaPorFila[tf] = new Set(cods);
      }
      setExamesPorFila(mapaPorFila);

      const mapaValores: Record<string, string> = {};
      for (const p of data.procedimentos_sigtap || []) {
        if (p.valor_combinado && p.valor_combinado > 0) {
          mapaValores[p.codigo] = p.valor_combinado.toFixed(2).replace(".", ",");
        }
      }
      for (const [cod, val] of Object.entries(data.valores_combinados || {})) {
        if (val > 0) {
          mapaValores[cod] = val.toFixed(2).replace(".", ",");
        }
      }
      setValoresCombinados(mapaValores);
      setAlterado(false);
    } catch {
      setErro("Falha ao carregar lista de exames permitidos.");
    } finally {
      setLoading(false);
    }
  }

  const setAtual = useMemo(() => {
    if (!tipoFilaAtiva) return selecionados;
    return examesPorFila[tipoFilaAtiva] || new Set<string>();
  }, [tipoFilaAtiva, selecionados, examesPorFila]);

  function toggleCodigo(codigo: string) {
    if (!tipoFilaAtiva) {
      setSelecionados((prev) => {
        const next = new Set(prev);
        if (next.has(codigo)) next.delete(codigo);
        else next.add(codigo);
        return next;
      });
    } else {
      setExamesPorFila((prev) => {
        const currentSet = new Set(prev[tipoFilaAtiva] || []);
        if (currentSet.has(codigo)) currentSet.delete(codigo);
        else currentSet.add(codigo);
        return {
          ...prev,
          [tipoFilaAtiva]: currentSet,
        };
      });
    }
    setAlterado(true);
  }

  function marcarTodosFiltrados() {
    if (!tipoFilaAtiva) {
      setSelecionados((prev) => {
        const next = new Set(prev);
        for (const p of filtrados) next.add(p.codigo);
        return next;
      });
    } else {
      setExamesPorFila((prev) => {
        const currentSet = new Set(prev[tipoFilaAtiva] || []);
        for (const p of filtrados) currentSet.add(p.codigo);
        return { ...prev, [tipoFilaAtiva]: currentSet };
      });
    }
    setAlterado(true);
  }

  function desmarcarTodosFiltrados() {
    if (!tipoFilaAtiva) {
      setSelecionados((prev) => {
        const next = new Set(prev);
        for (const p of filtrados) next.delete(p.codigo);
        return next;
      });
    } else {
      setExamesPorFila((prev) => {
        const currentSet = new Set(prev[tipoFilaAtiva] || []);
        for (const p of filtrados) currentSet.delete(p.codigo);
        return { ...prev, [tipoFilaAtiva]: currentSet };
      });
    }
    setAlterado(true);
  }

  function marcarTodosGeral() {
    if (!tipoFilaAtiva) {
      setSelecionados(new Set(procedimentos.map((p) => p.codigo)));
    } else {
      setExamesPorFila((prev) => ({
        ...prev,
        [tipoFilaAtiva]: new Set(procedimentos.map((p) => p.codigo)),
      }));
    }
    setAlterado(true);
  }

  function limparTodosGeral() {
    if (!tipoFilaAtiva) {
      setSelecionados(new Set());
    } else {
      setExamesPorFila((prev) => ({
        ...prev,
        [tipoFilaAtiva]: new Set(),
      }));
    }
    setAlterado(true);
  }

  function carregarPacoteRotina() {
    const codsRotina = new Set(
      procedimentos.filter((p) => EXAMES_ROTINA_PADRAO.includes(p.codigo)).map((p) => p.codigo)
    );
    const primeiroLaboratorio = tiposFila.find((tf) => tf.categoria === "LABORATORIO");
    const alvo = tipoFilaAtiva || primeiroLaboratorio?.id || "";
    if (!alvo) {
      setErro("Nenhum tipo de fila laboratorial configurado para receber o pacote básico de rotina.");
      return;
    }
    setExamesPorFila((prev) => ({
      ...prev,
      [alvo]: codsRotina,
    }));
    setAlterado(true);
    setOk(`Lista básica de exames de rotina (${codsRotina.size} exames) selecionada com sucesso para ${alvo}!`);
  }

  function alterarValorCombinado(codigo: string, valorStr: string) {
    setValoresCombinados((prev) => ({
      ...prev,
      [codigo]: valorStr,
    }));
    setAlterado(true);
  }

  async function salvar() {
    setSalvando(true);
    setErro("");
    setOk("");
    try {
      const codigos = Array.from(selecionados);
      const exames_por_tipo_fila: Record<string, string[]> = {};
      for (const [tf, setCods] of Object.entries(examesPorFila)) {
        if (setCods.size > 0) {
          exames_por_tipo_fila[tf] = Array.from(setCods);
        }
      }
      const valores_combinados: Record<string, number> = {};
      for (const [cod, valStr] of Object.entries(valoresCombinados)) {
        if (!valStr) continue;
        const num = parseFloat(valStr.replace(/\./g, "").replace(",", "."));
        if (!isNaN(num) && num > 0) {
          valores_combinados[cod] = Math.round(num * 100) / 100;
        }
      }

      const res = await salvarExamesPermitidos({
        codigos,
        exames_por_tipo_fila,
        valores_combinados,
      });

      setOk(
        `Configurações salvas com sucesso! ${res.total_habilitados} procedimentos gerais habilitados, regras de serviços/filas e valores de contrato local atualizados.`
      );
      setAlterado(false);
      await carregar();
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao salvar configurações de exames."));
    } finally {
      setSalvando(false);
    }
  }

  const totalLocais = useMemo(
    () => procedimentos.filter((p) => ehCodigoLocal(p.codigo)).length,
    [procedimentos],
  );

  const filtrados = useMemo(() => {
    let lista = procedimentos;
    const q = normalizarBusca(busca);
    if (q) {
      lista = lista.filter((p) =>
        normalizarBusca(`${p.codigo} ${p.descricao} ${p.instrumento || ""}`).includes(q)
      );
    }
    if (filtro === "habilitados") {
      lista = lista.filter((p) => setAtual.has(p.codigo));
    } else if (filtro === "desmarcados") {
      lista = lista.filter((p) => !setAtual.has(p.codigo));
    } else if (filtro === "locais") {
      lista = lista.filter((p) => ehCodigoLocal(p.codigo));
    }
    return lista;
  }, [procedimentos, busca, filtro, setAtual]);

  if (loading) {
    return (
      <Card className="flex items-center justify-center p-12 text-ink/60">
        <Loader2 className="mr-2 h-5 w-5 animate-spin text-teal" />
        <span>Carregando catálogo de exames laboratoriais SIGTAP…</span>
      </Card>
    );
  }

  const totalAtuais = setAtual.size;
  const padraoTodosLiberados = !tipoFilaAtiva && totalAtuais === 0;
  const tipoFilaAtivaInfo = tiposFila.find((tf) => tf.id === tipoFilaAtiva);
  const categoriaAtiva: "LABORATORIO" | "MARCACAO_DIRETA" | undefined = tipoFilaAtiva
    ? tipoFilaAtivaInfo?.categoria ||
      (tipoFilaAtivaInfo?.tipo_fila === "MARCACAO_DIRETA" ? "MARCACAO_DIRETA" : "LABORATORIO")
    : undefined;
  const podeCarregarRotina = !tipoFilaAtiva || categoriaAtiva === "LABORATORIO";

  return (
    <div className="space-y-4">
      <Card className="p-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-3">
            <div className="rounded-xl bg-teal/10 p-2.5 text-teal">
              <FlaskConical className="h-6 w-6" />
            </div>
            <div>
              <h2 className="font-display text-lg font-bold text-sus-950">
                Procedimentos e Exames Permitidos (SIGTAP)
              </h2>
              <p className="mt-0.5 text-xs text-ink/65">
                Defina os exames liberados por tipo de fila/serviço (ex: Rotina PSF) e configure o Valor Contrato Local com laboratórios credenciados.
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              onClick={abrirModalImportContrato}
              className="gap-1.5 text-xs !h-9 border-teal/40 text-teal hover:bg-teal/10"
              title="Importa valores negociados de contrato/PPI (.doc, .docx, .xlsx, .csv, .pdf) apenas para o Valor Contrato Local, sem alterar o SIGTAP"
            >
              <UploadCloud className="h-4 w-4" />
              Importar Contrato (.doc / .xlsx / .pdf)
            </Button>
            <Button
              variant="outline"
              onClick={() => setModalNovo(true)}
              className="gap-1.5 text-xs !h-9"
            >
              <Plus className="h-4 w-4 text-teal" />
              Incluir Procedimento Manual SIGTAP
            </Button>
            <Button
              onClick={salvar}
              disabled={salvando || (!alterado && !erro)}
              className="!w-auto gap-1.5 !h-9"
            >
              {salvando ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Salvando…
                </>
              ) : (
                <>
                  <Save className="h-4 w-4" />
                  Salvar Exames Permitidos
                </>
              )}
            </Button>
          </div>
        </div>

        {erro && <p className="mt-3 rounded-xl bg-red-50 p-3 text-xs font-medium text-red-700">{erro}</p>}
        {ok && <p className="mt-3 rounded-xl bg-teal/10 p-3 text-xs font-medium text-teal">{ok}</p>}

        <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-sus-900/10 pt-4 text-xs">
          <div className="flex items-center gap-2">
            <span className="font-bold text-sus-950">Contexto selecionado:</span>
            {tipoFilaAtiva ? (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-purple-100 px-2.5 py-0.5 font-bold text-purple-800">
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold ${
                    categoriaAtiva === "MARCACAO_DIRETA"
                      ? "bg-sky-200 text-sky-900"
                      : "bg-emerald-200 text-emerald-900"
                  }`}
                >
                  {categoriaAtiva === "MARCACAO_DIRETA" ? "Marcação Direta" : "Laboratório"}
                </span>
                {tipoFilaAtiva} ({totalAtuais} liberados)
              </span>
            ) : padraoTodosLiberados ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2.5 py-0.5 font-bold text-blue-700">
                <CheckCircle2 className="h-3.5 w-3.5" /> Todos liberados (regra geral)
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 rounded-full bg-teal/15 px-2.5 py-0.5 font-bold text-teal">
                <CheckCircle2 className="h-3.5 w-3.5" /> {totalAtuais} de {procedimentos.length} selecionados
              </span>
            )}
          </div>
          {alterado && (
            <span className="rounded-full bg-amber-100 px-2.5 py-0.5 font-bold text-amber-800">
              Alterações pendentes de salvamento
            </span>
          )}
        </div>
      </Card>

      {/* Seletor de Tipo de Fila / Serviço e Ações Específicas */}
      <Card className="p-4">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-sus-900/10 pb-3 mb-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-bold text-sus-950 flex items-center gap-1">
              <Layers className="h-4 w-4 text-teal" /> Tipo de Fila / Serviço:
            </span>
            <select
              value={tipoFilaAtiva}
              onChange={(e) => setTipoFilaAtiva(e.target.value)}
              className="rounded-lg border border-sus-900/20 bg-white px-3 py-1.5 text-xs font-semibold text-sus-900 focus:border-teal focus:outline-none"
            >
              <option value="">🌐 Regra Geral / Todas as Unidades PSF</option>
              {tiposFila.map((tf) => {
                const categoria =
                  tf.categoria || (tf.tipo_fila === "MARCACAO_DIRETA" ? "MARCACAO_DIRETA" : "LABORATORIO");
                return (
                  <option key={tf.id} value={tf.id}>
                    {categoria === "MARCACAO_DIRETA" ? "📌 [Marcação Direta]" : "🩸 [Laboratório]"} {tf.nome}
                  </option>
                );
              })}
            </select>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {podeCarregarRotina && (
              <Button
                type="button"
                variant="outline"
                onClick={carregarPacoteRotina}
                className="gap-1.5 text-xs !h-8 border-teal/40 text-teal hover:bg-teal/10"
                title="Aplica lista restrita e enxuta de exames laboratoriais básicos para a rotina dos PSFs (Hemograma, Glicose, Lipídios, etc.)"
              >
                <Sparkles className="h-3.5 w-3.5" />
                Carregar Pacote Básico de Rotina (18 exames)
              </Button>
            )}
          </div>
        </div>

        {/* Controles de busca e ações em lote */}
        <div className="grid gap-3 md:grid-cols-12 md:items-center">
          <div className="md:col-span-5">
            <Input
              placeholder="Buscar por código (ex: 0202...) ou nome do exame..."
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              className="w-full text-xs"
            />
          </div>
          <div className="flex flex-wrap items-center gap-1.5 md:col-span-4">
            <button
              type="button"
              onClick={() => setFiltro("todos")}
              className={`rounded-lg px-2.5 py-1.5 text-xs font-bold transition ${
                filtro === "todos" ? "bg-sus-900 text-white" : "bg-sand text-sus-900 hover:bg-sand/80"
              }`}
            >
              Todos ({procedimentos.length})
            </button>
            <button
              type="button"
              onClick={() => setFiltro("habilitados")}
              className={`rounded-lg px-2.5 py-1.5 text-xs font-bold transition ${
                filtro === "habilitados" ? "bg-teal text-white" : "bg-sand text-sus-900 hover:bg-sand/80"
              }`}
            >
              Habilitados ({totalAtuais})
            </button>
            <button
              type="button"
              onClick={() => setFiltro("desmarcados")}
              className={`rounded-lg px-2.5 py-1.5 text-xs font-bold transition ${
                filtro === "desmarcados" ? "bg-sus-900 text-white" : "bg-sand text-sus-900 hover:bg-sand/80"
              }`}
            >
              Desmarcados ({procedimentos.length - totalAtuais})
            </button>
            <button
              type="button"
              onClick={() => setFiltro("locais")}
              className={`rounded-lg px-2.5 py-1.5 text-xs font-bold transition ${
                filtro === "locais"
                  ? "bg-amber-600 text-white"
                  : "bg-amber-50 text-amber-900 hover:bg-amber-100"
              }`}
              title="Mostra somente os códigos locais/inventados pelo município (99...), usados no contrato e não faturados no BPA SUS"
            >
              Códigos locais 99... ({totalLocais})
            </button>
          </div>
          <div className="flex flex-wrap items-center justify-end gap-1.5 md:col-span-3">
            <button
              type="button"
              onClick={marcarTodosGeral}
              className="rounded-lg border border-sus-900/15 px-2.5 py-1.5 text-xs font-bold text-sus-900 hover:bg-sand"
            >
              Marcar Todos
            </button>
            <button
              type="button"
              onClick={limparTodosGeral}
              className="rounded-lg border border-sus-900/15 px-2.5 py-1.5 text-xs font-bold text-red-600 hover:bg-red-50"
            >
              Desmarcar Todos
            </button>
          </div>
        </div>
        <p className="mt-3 rounded-lg bg-sand/60 px-2.5 py-1.5 text-[11px] text-ink/60">
          O <strong className="font-semibold text-sus-950">Valor Contrato Local</strong> é único por
          procedimento e se aplica a <strong className="font-semibold text-sus-950">todos os tipos de fila/serviço</strong>.
        </p>
      </Card>

      {/* Lista de exames com checkboxes, valores e status */}
      <Card className="overflow-hidden">
        <div className="max-h-[600px] overflow-y-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 z-10 border-b border-sus-900/10 bg-sand uppercase tracking-wide text-sus-900/60">
              <tr>
                <th className="w-10 px-3 py-3 text-center">
                  <input
                    type="checkbox"
                    checked={filtrados.length > 0 && filtrados.every((p) => setAtual.has(p.codigo))}
                    onChange={(e) => (e.target.checked ? marcarTodosFiltrados() : desmarcarTodosFiltrados())}
                    className="h-4 w-4 accent-teal cursor-pointer"
                  />
                </th>
                <th className="w-28 px-3 py-3">Código SIGTAP</th>
                <th className="px-3 py-3">Descrição do Procedimento</th>
                <th className="w-20 px-3 py-3 text-center">Inst.</th>
                <th className="w-28 px-3 py-3 text-right">Valor SIGTAP/SUS</th>
                <th className="w-40 px-3 py-3 text-center" title="O Valor Contrato Local é único por procedimento e vale para todos os tipos de fila/serviço.">Valor Contrato Local</th>
                <th className="w-32 px-3 py-3 text-right">Disponibilidade</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-sus-900/5">
              {filtrados.map((p) => {
                const ativo = setAtual.has(p.codigo);
                const valSig = (p.valor_sigtap ?? (p.valor_sa || 0) + (p.valor_sp || 0)).toFixed(2);
                const valCombInput = valoresCombinados[p.codigo] ?? "";
                const temValorComb =
                  (valCombInput && parseFloat(valCombInput.replace(",", ".")) > 0) ||
                  (!valCombInput && p.valor_combinado && p.valor_combinado > 0);

                return (
                  <tr
                    key={p.codigo}
                    onClick={() => toggleCodigo(p.codigo)}
                    className={`cursor-pointer transition hover:bg-sand/60 ${
                      ativo ? "bg-teal/5" : ""
                    }`}
                  >
                    <td className="px-3 py-2 text-center" onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        checked={ativo}
                        onChange={() => toggleCodigo(p.codigo)}
                        className="h-4 w-4 accent-teal cursor-pointer"
                      />
                    </td>
                    <td className="px-3 py-2 font-mono font-semibold text-sus-950">
                      <div className="flex flex-wrap items-center gap-1">
                        <span>{p.codigo}</span>
                        {p.sem_codigo_especifico && !p.codigo_faturamento_sigtap && (
                          <span
                            className="rounded bg-amber-100 px-1 py-0.5 font-sans text-[9px] font-bold text-amber-800"
                            title="Exame local sem vínculo SIGTAP — não é faturado no BPA SUS"
                          >
                            Sem BPA
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-2 font-medium text-ink/80" title={p.descricao}>
                      {p.descricao}
                    </td>
                    <td className="px-3 py-2 text-center text-ink/55">
                      <span className="rounded bg-sand px-1.5 py-0.5 font-mono text-[10px]">
                        {p.instrumento || "BPA-C"}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-right font-mono font-medium text-ink/75">
                      R$ {valSig}
                    </td>
                    <td className="px-3 py-2 text-center" onClick={(e) => e.stopPropagation()}>
                      <div className="flex items-center justify-center gap-1.5">
                        <span className="text-[11px] font-medium text-ink/40">R$</span>
                        <input
                          type="text"
                          value={valCombInput}
                          onChange={(e) => alterarValorCombinado(p.codigo, e.target.value)}
                          placeholder="0,00"
                          title="Valor Contrato Local com laboratório (prevalece sobre o Valor SIGTAP/SUS)"
                          className="w-20 rounded border border-sus-900/20 bg-white px-2 py-1 text-right font-mono text-xs font-semibold text-sus-950 focus:border-teal focus:outline-none"
                        />
                        {temValorComb && (
                          <span
                            className="rounded bg-emerald-100 px-1 py-0.5 text-[9px] font-bold text-emerald-800"
                            title="Valor Contrato Local ativo! Será utilizado no faturamento ao invés do Valor SIGTAP/SUS."
                          >
                            Local
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-2 text-right">
                      {ativo ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-teal/15 px-2 py-0.5 text-[11px] font-bold text-teal">
                          {tipoFilaAtiva ? "Liberado" : "Habilitado"}
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full bg-sus-900/10 px-2 py-0.5 text-[11px] font-medium text-ink/45">
                          Desmarcado
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
              {filtrados.length === 0 && (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-sm text-ink/45">
                    Nenhum procedimento encontrado com os filtros atuais.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>

      {modalNovo && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-xs">
          <Card className="w-full max-w-xl overflow-hidden bg-white shadow-2xl animate-in fade-in zoom-in-95 duration-150">
            <div className="flex items-center justify-between border-b border-sus-900/10 px-6 py-4 bg-sand/30">
              <h2 className="text-base font-bold text-sus-950 flex items-center gap-2">
                <FlaskConical className="h-5 w-5 text-teal" />
                Cadastrar Procedimento Manual (Tabela SIGTAP)
              </h2>
              <button
                onClick={() => setModalNovo(false)}
                className="rounded-lg p-1 text-ink/40 hover:bg-sand hover:text-sus-950"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="p-6 space-y-4 max-h-[80vh] overflow-y-auto">
              {erroNovo && (
                <div className="rounded-xl bg-red-50 p-3 text-xs font-semibold text-red-700">
                  {erroNovo}
                </div>
              )}

              {/* Checkbox: Não tem código específico */}
              <div className="rounded-xl border border-amber-300 bg-amber-50/70 p-3 space-y-1.5">
                <label className="flex items-center gap-2 text-xs font-bold text-amber-950 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={novoSemCodigo}
                    onChange={(e) => {
                      const checked = e.target.checked;
                      setNovoSemCodigo(checked);
                      if (checked) {
                        setNovoCodigo("");
                      }
                    }}
                    className="rounded border-amber-400 text-teal"
                  />
                  <span>Procedimento não tem código específico no SIGTAP (Gerar código próprio 99...)</span>
                </label>
                <p className="text-[11px] text-amber-900/90 leading-relaxed">
                  Deixe o vínculo SIGTAP abaixo em branco para exames exclusivos do município que <strong>não</strong> serão faturados no BPA SUS (pagos apenas via Valor Contrato Local). Se houver equivalência SUS, vincule opcionalmente o código SIGTAP para BPA.
                </p>
              </div>

              {novoSemCodigo && (
                <div className="rounded-xl border border-teal/20 bg-teal/5 p-3.5 space-y-2.5">
                  <Label className="text-xs font-bold text-teal-950">
                    Vincular Procedimento da Tabela SIGTAP (Opcional — apenas se faturar no BPA SUS)
                  </Label>
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-teal-700/60" />
                    <Input
                      placeholder="Buscar procedimento SIGTAP por código ou descrição..."
                      value={buscaSigtapRef}
                      onChange={(e) => setBuscaSigtapRef(e.target.value)}
                      className="pl-8 text-xs bg-white"
                    />
                    {buscandoSigtapRef && (
                      <span className="absolute right-3 top-1/2 -translate-y-1/2 text-[11px] text-teal">
                        Buscando…
                      </span>
                    )}
                    {resultadosSigtapRef.length > 0 && (
                      <div className="absolute left-0 right-0 top-full z-30 mt-1 max-h-52 overflow-y-auto rounded-xl border border-sus-900/15 bg-white shadow-lg">
                        {resultadosSigtapRef.map((pr) => {
                          const valRef = Number(pr.valor_sa || 0) + Number(pr.valor_sp || 0);
                          return (
                            <button
                              key={pr.id ?? pr.codigo}
                              type="button"
                              onClick={() => selecionarProcedimentoSigtapRef(pr)}
                              className="w-full border-b border-sus-900/5 px-3 py-2 text-left text-xs hover:bg-sand/70 last:border-0"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-mono font-bold text-teal">{pr.codigo}</span>
                                <span className="font-mono text-[11px] text-ink/60">
                                  {pr.instrumento} · {pr.complexidade} · Valor SIGTAP/SUS: R$ {valRef.toFixed(2)}
                                </span>
                              </div>
                              <p className="mt-0.5 font-medium text-sus-950">{pr.descricao}</p>
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>
                  {procSigtapRefSel && (
                    <div className="flex items-start justify-between gap-2 rounded-lg border border-teal/25 bg-white/90 px-3 py-2 text-[11px]">
                      <div>
                        <p className="font-bold text-teal-950">
                          Selecionado: <span className="font-mono">{procSigtapRefSel.codigo}</span> — {procSigtapRefSel.descricao}
                        </p>
                        <p className="text-ink/65 mt-0.5">
                          Valor SIGTAP/SUS: <strong>R$ {(Number(procSigtapRefSel.valor_sa || 0) + Number(procSigtapRefSel.valor_sp || 0)).toFixed(2)}</strong> · Instrumento: <strong>{procSigtapRefSel.instrumento}</strong> · Complexidade: <strong>{procSigtapRefSel.complexidade}</strong>
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={limparBuscaSigtapRef}
                        className="text-ink/40 hover:text-ink"
                        title="Limpar seleção"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  )}
                  <div>
                    <Label className="text-[11px] font-semibold text-teal-950">
                      Código SIGTAP para Faturamento SUS (10 dígitos)
                    </Label>
                    <Input
                      placeholder="Ex: 0202010183 (10 dígitos numéricos)"
                      maxLength={10}
                      value={novoCodigoFat}
                      onChange={(e) => {
                        setNovoCodigoFat(e.target.value.replace(/\D/g, ""));
                        if (procSigtapRefSel && e.target.value.replace(/\D/g, "") !== procSigtapRefSel.codigo) {
                          setProcSigtapRefSel(null);
                        }
                      }}
                      className="mt-1 text-xs font-mono font-bold bg-white"
                    />
                  </div>
                  <p className="text-[10px] text-ink/50">
                    Código oficial que constará no BPA/Faturamento, preenchendo automaticamente os valores e regras deste item no SUS.
                  </p>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <Label className="text-xs font-bold text-sus-950">
                    {novoSemCodigo ? "Código Interno (opcional — gerado 99... se vazio)" : "Código SIGTAP (10 dígitos) *"}
                  </Label>
                  <Input
                    value={novoCodigo}
                    onChange={(e) => setNovoCodigo(novoSemCodigo ? e.target.value : e.target.value)}
                    placeholder={novoSemCodigo ? "Deixe vazio para gerar 99... automático" : "Ex: 0202010120"}
                    maxLength={novoSemCodigo ? 20 : 10}
                    className="mt-1 text-xs font-mono font-bold"
                  />
                  <p className="text-[10px] text-ink/50 mt-0.5">
                    {novoSemCodigo ? "Identificador do procedimento no catálogo" : "Padrão oficial DATASUS (somente números)"}
                  </p>
                </div>

                <div>
                  <Label className="text-xs font-bold text-sus-950">Complexidade</Label>
                  <select
                    value={novoComplexidade}
                    onChange={(e) => setNovoComplexidade(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-xs font-medium text-sus-950"
                  >
                    <option value="MC">Média Complexidade (MC)</option>
                    <option value="AB">Atenção Básica (AB)</option>
                    <option value="AC">Alta Complexidade (AC)</option>
                    <option value="NA">Não se Aplica (NA)</option>
                  </select>
                </div>

                <div className="sm:col-span-2">
                  <Label className="text-xs font-bold text-sus-950">Descrição Oficial do Exame / Procedimento *</Label>
                  <Input
                    value={novoDescricao}
                    onChange={(e) => setNovoDescricao(e.target.value)}
                    placeholder="Ex: DOSAGEM DE HEMOGLOBINA GLICADA A1C"
                    maxLength={1000}
                    className="mt-1 text-xs uppercase"
                  />
                </div>

                <div>
                  <Label className="text-xs font-bold text-sus-950">Instrumento de Registro</Label>
                  <select
                    value={novoInstrumento}
                    onChange={(e) => setNovoInstrumento(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-xs font-medium text-sus-950"
                  >
                    <option value="BPA-C">BPA Consolidado (BPA-C)</option>
                    <option value="BPA-I">BPA Individualizado (BPA-I)</option>
                    <option value="APAC">Laudo APAC (APAC)</option>
                    <option value="AIH">Hospitalar (AIH)</option>
                  </select>
                </div>

                <div>
                  <Label className="text-xs font-bold text-sus-950">Valor Ambulatorial (SA - R$)</Label>
                  <Input
                    value={novoValorSa}
                    onChange={(e) => setNovoValorSa(e.target.value)}
                    placeholder="0,00"
                    className="mt-1 text-xs font-mono"
                  />
                </div>

                <div>
                  <Label className="text-xs font-bold text-sus-950">Valor Hospitalar (SH - R$)</Label>
                  <Input
                    value={novoValorSh}
                    onChange={(e) => setNovoValorSh(e.target.value)}
                    placeholder="0,00"
                    className="mt-1 text-xs font-mono"
                  />
                </div>

                <div>
                  <Label className="text-xs font-bold text-sus-950">Valor Profissional (SP - R$)</Label>
                  <Input
                    value={novoValorSp}
                    onChange={(e) => setNovoValorSp(e.target.value)}
                    placeholder="0,00"
                    className="mt-1 text-xs font-mono"
                  />
                </div>

                <div>
                  <Label className="text-xs font-bold text-emerald-900">Valor Contrato Local (R$)</Label>
                  <Input
                    value={novoValorCombinado}
                    onChange={(e) => setNovoValorCombinado(e.target.value)}
                    placeholder="Ex: 190,00"
                    className="mt-1 text-xs font-mono font-bold border-emerald-300"
                  />
                  <p className="text-[10px] text-ink/50 mt-0.5">
                    Valor pago pelo município ao laboratório credenciado
                  </p>
                </div>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 border-t border-sus-900/10 bg-sand/30 px-6 py-4">
              <Button
                variant="outline"
                onClick={() => setModalNovo(false)}
                disabled={salvandoNovo}
                className="text-xs"
              >
                Cancelar
              </Button>
              <Button
                onClick={criarProcedimentoManual}
                disabled={salvandoNovo || (!novoSemCodigo && !novoCodigo) || !novoDescricao.trim()}
                className="bg-teal text-white hover:bg-teal/90 text-xs"
              >
                {salvandoNovo ? "Salvando..." : "Cadastrar no SIGTAP"}
              </Button>
            </div>
          </Card>
        </div>
      )}

      {modalImportContrato && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-xs">
          <Card className="w-full max-w-6xl overflow-hidden bg-white shadow-2xl flex flex-col max-h-[92vh]">
            <div className="flex items-center justify-between border-b border-sus-900/10 px-6 py-4 bg-sand/40">
              <div className="flex items-center gap-3">
                <div className="rounded-xl bg-teal/15 p-2 text-teal">
                  <UploadCloud className="h-5 w-5" />
                </div>
                <div>
                  <h2 className="font-display text-base font-bold text-sus-950">
                    Importar Tabela do Contrato Local (Laboratórios)
                  </h2>
                  <p className="text-xs text-ink/65">
                    Atualiza <strong>exclusivamente o Valor Contrato Local</strong> — os valores oficiais SIGTAP/SUS nunca são alterados.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setModalImportContrato(false)}
                disabled={importCarregando || importAplicando}
                className="rounded-lg p-1.5 text-ink/45 hover:bg-sand hover:text-sus-950"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="p-5 space-y-4 overflow-y-auto flex-1">
              {/* Upload + Regras */}
              <div className="grid gap-3 md:grid-cols-12 md:items-center rounded-xl border border-sus-900/15 bg-sand/25 p-4">
                <div className="md:col-span-7 space-y-1.5">
                  <Label className="text-xs font-bold text-sus-950">
                    Arquivo do Termo de Referência / Contrato (.doc, .docx, .xlsx, .csv ou .pdf)
                  </Label>
                  <input
                    type="file"
                    accept=".doc,.docx,.xlsx,.csv,.txt,.pdf"
                    onChange={(e) => {
                      const f = e.target.files?.[0] || null;
                      setImportArquivo(f);
                      if (f) gerarPreviaContrato(f);
                    }}
                    className="block w-full text-xs text-ink/80 file:mr-3 file:rounded-lg file:border-0 file:bg-teal file:px-3 file:py-1.5 file:text-xs file:font-bold file:text-white hover:file:bg-teal/90 cursor-pointer"
                  />
                </div>
                <div className="md:col-span-3">
                  <Label className="text-xs font-bold text-sus-950">Modo de aplicação</Label>
                  <select
                    value={importModo}
                    onChange={(e) => setImportModo(e.target.value as "mesclar" | "substituir")}
                    className="mt-1 w-full rounded-lg border border-sus-900/20 bg-white px-2.5 py-1.5 text-xs font-semibold text-sus-900 focus:border-teal focus:outline-none"
                  >
                    <option value="mesclar">Mesclar (mantém outros já salvos)</option>
                    <option value="substituir">Substituir todos os contratos locais</option>
                  </select>
                </div>
                <div className="md:col-span-2 flex justify-end pt-4 md:pt-0">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => gerarPreviaContrato()}
                    disabled={!importArquivo || importCarregando}
                    className="gap-1.5 text-xs !h-9"
                  >
                    {importCarregando ? (
                      <>
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        Lendo…
                      </>
                    ) : (
                      <>
                        <Search className="h-3.5 w-3.5" />
                        Reanalisar
                      </>
                    )}
                  </Button>
                </div>
              </div>

              {importErro && (
                <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs font-semibold text-red-700 flex items-start gap-2">
                  <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{importErro}</span>
                </div>
              )}

              {importCarregando && (
                <div className="flex items-center justify-center py-10 text-xs text-ink/65">
                  <Loader2 className="mr-2 h-5 w-5 animate-spin text-teal" />
                  Extraindo tabelas e cruzando com os exames do SIGTAP…
                </div>
              )}

              {importPrevia && !importCarregando && (
                <>
                  {/* Resumo e Estatísticas */}
                  <div className="flex flex-wrap items-center gap-2 text-[11px]">
                    <span className="rounded-full bg-sus-900/10 px-2.5 py-1 font-bold text-sus-950">
                      Extraídos: {importPrevia.estatisticas.total_extraidos} ({importPrevia.formato.toUpperCase()})
                    </span>
                    {importPrevia.estatisticas.identicos_ocultados > 0 && (
                      <span
                        className="rounded-full border border-sus-900/15 bg-white px-2.5 py-1 font-semibold text-ink/60"
                        title="O arquivo foi processado por inteiro; estes exames já têm o mesmo valor vigente e não precisam de gravação."
                      >
                        {importPrevia.estatisticas.identicos_ocultados} exame(s) idêntico(s) ao SIGTAP ocultado(s) automaticamente
                      </span>
                    )}
                    <span className="rounded-full bg-amber-100 px-2.5 py-1 font-bold text-amber-800">
                      Valores alterados: {importPrevia.estatisticas.modificados}
                    </span>
                    <span className="rounded-full bg-teal/15 px-2.5 py-1 font-bold text-teal">
                      Novos a criar: {importPrevia.estatisticas.novos}
                    </span>
                    <span className="rounded-full bg-slate-100 px-2.5 py-1 font-bold text-slate-700">
                      Não identificados: {importPrevia.estatisticas.nao_identificados}
                    </span>
                    {importPrevia.estatisticas.conflitos_sigtap > 0 && (
                      <span className="rounded-full bg-orange-100 px-2.5 py-1 font-bold text-orange-800">
                        Duplicados no arquivo (PPI vs Lab): {importPrevia.estatisticas.conflitos_sigtap}
                      </span>
                    )}
                    <span className="ml-auto rounded-full bg-teal px-3 py-1 font-bold text-white">
                      Prontos para gravar: {codigosSelecionadosMapa.totalProntos}
                    </span>
                  </div>

                  {/* Ação em lote para exames sem SIGTAP */}
                  {importPrevia.estatisticas.nao_encontrados > 0 && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50/70 px-3.5 py-2 text-xs">
                      <span className="text-amber-950">
                        <strong>{importPrevia.estatisticas.nao_encontrados}</strong> exame(s) do contrato não têm código SIGTAP correspondente (ex.: exames PPI fora do SUS). Deseja criar códigos próprios (<code>99...</code>, não faturados no BPA)?
                      </span>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => marcarNaoEncontradosParaCriarLocal(true)}
                          className="rounded-lg bg-amber-600 px-3 py-1 text-[11px] font-bold text-white hover:bg-amber-700"
                        >
                          Criar código local (99...) para todos &quot;Não encontrados&quot;
                        </button>
                        {codigosSelecionadosMapa.novos.length > 0 && (
                          <button
                            type="button"
                            onClick={() => marcarNaoEncontradosParaCriarLocal(false)}
                            className="rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-bold text-amber-900 hover:bg-amber-100"
                          >
                            Desmarcar novos
                          </button>
                        )}
                      </div>
                    </div>
                  )}

                  {/* Filtros */}
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="w-full sm:w-64">
                      <Input
                        placeholder="Filtrar exame ou código SIGTAP..."
                        value={importBusca}
                        onChange={(e) => setImportBusca(e.target.value)}
                        className="text-xs !h-8"
                      />
                    </div>
                    {(
                      [
                        ["todos", `Todos da revisão (${importPrevia.estatisticas.itens_revisao})`],
                        ["modificado", `Valores alterados (${importPrevia.estatisticas.modificados})`],
                        ["novo", `Novos a criar (${importPrevia.estatisticas.novos})`],
                        ["nao_identificado", `Não identificados (${importPrevia.estatisticas.nao_identificados})`],
                        ["selecionados", "Selecionados"],
                      ] as const
                    ).map(([chave, rotulo]) => (
                      <button
                        key={chave}
                        type="button"
                        onClick={() => setImportFiltroStatus(chave)}
                        className={`rounded-lg px-2.5 py-1 text-[11px] font-bold transition ${
                          importFiltroStatus === chave
                            ? "bg-sus-900 text-white"
                            : "bg-sand text-sus-900 hover:bg-sand/80"
                        }`}
                      >
                        {rotulo}
                      </button>
                    ))}
                    {importPrevia.secoes_encontradas.length > 1 && (
                      <select
                        value={importFiltroSecao}
                        onChange={(e) => setImportFiltroSecao(e.target.value)}
                        className="rounded-lg border border-sus-900/20 bg-white px-2.5 py-1 text-[11px] font-bold text-sus-900"
                      >
                        <option value="">Todas as seções</option>
                        {importPrevia.secoes_encontradas.map((sec) => (
                          <option key={sec} value={sec}>
                            {sec}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>

                  {/* Tabela de Conferência */}
                  <div className="max-h-[42vh] overflow-y-auto rounded-xl border border-sus-900/15">
                    <table className="w-full text-left text-xs">
                      <thead className="sticky top-0 z-10 border-b border-sus-900/10 bg-sand text-[11px] uppercase text-sus-900/70">
                        <tr>
                          <th className="w-10 px-2.5 py-2 text-center">Aplicar</th>
                          <th className="px-2.5 py-2">Exame no Contrato</th>
                          <th className="px-2.5 py-2">Vínculo SIGTAP (Somente Valor Contrato Local)</th>
                          <th className="w-24 px-2.5 py-2 text-right">SIGTAP atual</th>
                          <th className="w-24 px-2.5 py-2 text-right">Diferença</th>
                          <th className="w-32 px-2.5 py-2 text-right">Novo valor contrato (R$)</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-sus-900/5">
                        {importLinhasFiltradas.map((l) => {
                          const semSigtap =
                            (!l.codigo_sigtap && !l.criar_novo) || (l.precisa_criar && !l.criar_oficial);
                          const editando = importEditandoLinhaId === l.linha_id;
                          const valorDigitado = parseFloat(l.valor_contrato_str.replace(/\./g, "").replace(",", "."));
                          const diffCentavos = Number.isFinite(valorDigitado)
                            ? Math.round(valorDigitado * 100) - Math.round(l.valor_sigtap_atual * 100)
                            : 0;
                          return (
                            <tr
                              key={l.linha_id}
                              className={
                                l.criar_novo && l.selecionado
                                  ? "bg-amber-50/70"
                                  : l.selecionado
                                    ? "bg-teal/5"
                                    : l.conflito_mesmo_sigtap
                                      ? "bg-amber-50/40"
                                      : ""
                              }
                            >
                              <td className="px-2.5 py-2 text-center">
                                <input
                                  type="checkbox"
                                  checked={l.selecionado}
                                  disabled={semSigtap}
                                  title={semSigtap ? "Vincule um código SIGTAP ou clique em 'Criar código local' ao lado" : "Incluir na importação"}
                                  onChange={(e) => {
                                    const checked = e.target.checked;
                                    setImportLinhas((prev) =>
                                      prev.map((x) => (x.linha_id === l.linha_id ? { ...x, selecionado: checked } : x)),
                                    );
                                  }}
                                  className="h-4 w-4 accent-teal cursor-pointer disabled:opacity-30"
                                />
                              </td>
                              <td className="px-2.5 py-2 align-top">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span className="rounded bg-sus-900/10 px-1.5 py-0.5 text-[10px] font-bold text-sus-900">
                                    {l.secao}{l.item_numero ? ` #${l.item_numero}` : ""}
                                  </span>
                                  {l.status === "exato" && (
                                    <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-bold text-emerald-800">
                                      Exato
                                    </span>
                                  )}
                                  {l.status === "sugerido" && (
                                    <span className="rounded bg-teal/15 px-1.5 py-0.5 text-[10px] font-bold text-teal">
                                      Sugerido ({Math.round(l.confianca * 100)}%)
                                    </span>
                                  )}
                                  {l.status === "ambiguo" && (
                                    <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800">
                                      Revisar ({Math.round(l.confianca * 100)}%)
                                    </span>
                                  )}
                                  {l.status === "nao_encontrado" && (
                                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold text-slate-600">
                                      Sem vínculo
                                    </span>
                                  )}
                                  {l.classificacao === "modificado" && (
                                    <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800">
                                      Valor alterado
                                    </span>
                                  )}
                                  {l.classificacao === "novo" && (
                                    <span className="rounded bg-teal/15 px-1.5 py-0.5 text-[10px] font-bold text-teal">
                                      Novo — a cadastrar
                                    </span>
                                  )}
                                  {l.classificacao === "nao_identificado" && (
                                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold text-slate-700">
                                      Não identificado
                                    </span>
                                  )}
                                  {l.conflito_mesmo_sigtap && (
                                    <span className="rounded bg-orange-100 px-1.5 py-0.5 text-[10px] font-bold text-orange-800">
                                      Mesmo SIGTAP em outra seção
                                    </span>
                                  )}
                                </div>
                                <div className="mt-1 font-medium text-sus-950">{l.nome_arquivo}</div>
                              </td>
                              <td className="px-2.5 py-2 align-top">
                                {!editando ? (
                                  l.criar_novo && l.criar_oficial ? (
                                    <div className="space-y-1.5 rounded-lg border border-teal/40 bg-teal/5 p-2">
                                      <div className="flex items-center justify-between gap-2">
                                        <span className="text-[10px] font-bold uppercase text-teal">
                                          Novo código SIGTAP identificado no arquivo
                                        </span>
                                        <button
                                          type="button"
                                          onClick={() => alternarCriarNovoLinha(l.linha_id, false)}
                                          className="text-[10px] font-bold text-ink/60 hover:text-red-600"
                                        >
                                          Ignorar
                                        </button>
                                      </div>
                                      <div className="text-ink/85">
                                        <span className="font-mono font-bold text-sus-950">{l.codigo_sigtap}</span>{" "}
                                        <span>— {l.nome_arquivo}</span>
                                      </div>
                                      <p className="text-[10px] leading-relaxed text-ink/60">
                                        Ainda não cadastrado no catálogo local. Será criado com este código SIGTAP, com os
                                        valores oficiais zerados (preservados para a próxima carga oficial) e o Valor
                                        Contrato Local deste arquivo.
                                      </p>
                                    </div>
                                  ) : l.criar_novo ? (
                                    <div className="space-y-1.5 rounded-lg border border-amber-300 bg-amber-50/80 p-2">
                                      <div className="flex items-center justify-between gap-2">
                                        <span className="text-[10px] font-bold uppercase text-amber-900">
                                          Novo exame sem SIGTAP (Fora do BPA)
                                        </span>
                                        <button
                                          type="button"
                                          onClick={() => alternarCriarNovoLinha(l.linha_id, false)}
                                          className="text-[10px] font-bold text-ink/60 hover:text-red-600"
                                        >
                                          Cancelar criação
                                        </button>
                                      </div>
                                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-1.5">
                                        <input
                                          type="text"
                                          value={l.codigo_interno_novo}
                                          maxLength={20}
                                          placeholder="Auto 99... se vazio"
                                          onChange={(e) => {
                                            const v = e.target.value;
                                            setImportLinhas((prev) =>
                                              prev.map((x) => (x.linha_id === l.linha_id ? { ...x, codigo_interno_novo: v } : x)),
                                            );
                                          }}
                                          className="rounded border border-amber-300 bg-white px-2 py-1 font-mono text-[11px] text-sus-950"
                                          title="Código interno (opcional — gerado 99... automaticamente se vazio)"
                                        />
                                        <input
                                          type="text"
                                          value={l.nome_exame_novo}
                                          maxLength={250}
                                          placeholder="Nome do exame"
                                          onChange={(e) => {
                                            const v = e.target.value;
                                            setImportLinhas((prev) =>
                                              prev.map((x) => (x.linha_id === l.linha_id ? { ...x, nome_exame_novo: v } : x)),
                                            );
                                          }}
                                          className="sm:col-span-2 rounded border border-amber-300 bg-white px-2 py-1 text-[11px] font-medium uppercase text-sus-950"
                                        />
                                      </div>
                                    </div>
                                  ) : (
                                  <div className="space-y-1">
                                    {l.codigo_sigtap ? (
                                      <div className="text-ink/85">
                                        <span className="font-mono font-bold text-sus-950">{l.codigo_sigtap}</span>{" "}
                                        <span>— {l.descricao_sigtap}</span>
                                      </div>
                                    ) : (
                                      <span className="text-ink/45 italic">Nenhum procedimento vinculado</span>
                                    )}
                                    <div className="flex flex-wrap items-center gap-2">
                                      <button
                                        type="button"
                                        onClick={() => {
                                          setImportEditandoLinhaId(l.linha_id);
                                          setImportBuscaCatalogo("");
                                        }}
                                        className="text-[11px] font-bold text-teal hover:underline"
                                      >
                                        {l.codigo_sigtap ? "Trocar vínculo SIGTAP" : "+ Vincular SIGTAP"}
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => alternarCriarNovoLinha(l.linha_id, true)}
                                        className="text-[11px] font-bold text-amber-800 hover:underline"
                                      >
                                        + Criar código local (sem BPA)
                                      </button>
                                      {l.candidatos.slice(0, 3).map((c) =>
                                        c.codigo !== l.codigo_sigtap ? (
                                          <button
                                            key={c.codigo}
                                            type="button"
                                            onClick={() =>
                                              atualizarVinculoLinha(
                                                l.linha_id,
                                                c.codigo,
                                                c.descricao,
                                                c.valor_sigtap,
                                                c.valor_combinado_atual,
                                              )
                                            }
                                            className="rounded border border-sus-900/15 bg-white px-1.5 py-0.5 text-[10px] text-ink/75 hover:border-teal hover:text-teal"
                                            title={c.descricao}
                                          >
                                            {c.codigo} ({Math.round(c.score * 100)}%)
                                          </button>
                                        ) : null,
                                      )}
                                    </div>
                                  </div>
                                  )
                                ) : (
                                  <div className="space-y-1.5 rounded-lg border border-teal/40 bg-white p-2">
                                    <div className="flex items-center gap-1.5">
                                      <Input
                                        placeholder="Buscar código ou descrição SIGTAP..."
                                        value={importBuscaCatalogo}
                                        onChange={(e) => setImportBuscaCatalogo(e.target.value)}
                                        className="text-xs !h-7 flex-1"
                                        autoFocus
                                      />
                                      <button
                                        type="button"
                                        onClick={() => setImportEditandoLinhaId(null)}
                                        className="rounded px-2 py-1 text-[11px] font-bold text-ink/60 hover:bg-sand"
                                      >
                                        Fechar
                                      </button>
                                    </div>
                                    <div className="max-h-32 overflow-y-auto divide-y divide-sus-900/5">
                                      {opcoesCatalogoFiltradas.map((op) => (
                                        <button
                                          key={op.codigo}
                                          type="button"
                                          onClick={() =>
                                            atualizarVinculoLinha(
                                              l.linha_id,
                                              op.codigo,
                                              op.descricao,
                                              op.valor_sigtap,
                                              op.valor_combinado_atual,
                                            )
                                          }
                                          className="w-full text-left px-2 py-1 text-[11px] hover:bg-teal/10 flex items-center justify-between gap-2"
                                        >
                                          <span className="truncate">
                                            <span className="font-mono font-bold">{op.codigo}</span> — {op.descricao}
                                          </span>
                                          <span className="font-mono text-[10px] text-ink/55 shrink-0">
                                            R$ {op.valor_sigtap.toFixed(2)}
                                          </span>
                                        </button>
                                      ))}
                                      {opcoesCatalogoFiltradas.length === 0 && (
                                        <p className="p-2 text-[11px] text-ink/45">Nenhum procedimento encontrado.</p>
                                      )}
                                    </div>
                                  </div>
                                )}
                              </td>
                              <td className="px-2.5 py-2 text-right font-mono text-ink/65 align-top">
                                {l.codigo_sigtap && l.classificacao !== "novo"
                                  ? `R$ ${l.valor_sigtap_atual.toFixed(2)}`
                                  : "—"}
                              </td>
                              <td className="px-2.5 py-2 text-right align-top">
                                {l.classificacao === "modificado" ? (
                                  <span
                                    className={`font-mono font-bold ${
                                      diffCentavos > 0
                                        ? "text-red-700"
                                        : diffCentavos < 0
                                          ? "text-emerald-700"
                                          : "text-ink/50"
                                    }`}
                                    title="Diferença entre o novo valor do contrato e o valor SIGTAP atual"
                                  >
                                    {diffCentavos > 0 ? "+" : diffCentavos < 0 ? "−" : ""} R${" "}
                                    {(Math.abs(diffCentavos) / 100).toFixed(2).replace(".", ",")}
                                  </span>
                                ) : (
                                  <span className="text-ink/35">—</span>
                                )}
                              </td>
                              <td className="px-2.5 py-2 text-right align-top">
                                <div className="flex items-center justify-end gap-1">
                                  <span className="text-[11px] text-ink/45">R$</span>
                                  <input
                                    type="text"
                                    value={l.valor_contrato_str}
                                    onChange={(e) => {
                                      const valStr = e.target.value;
                                      setImportLinhas((prev) =>
                                        prev.map((x) => (x.linha_id === l.linha_id ? { ...x, valor_contrato_str: valStr } : x)),
                                      );
                                    }}
                                    className="w-20 rounded border border-sus-900/20 bg-white px-2 py-1 text-right font-mono text-xs font-bold text-sus-950 focus:border-teal focus:outline-none"
                                  />
                                </div>
                                {l.valor_combinado_atual > 0 && (
                                  <div className="mt-0.5 text-[10px] text-ink/50">
                                    Atual: R$ {l.valor_combinado_atual.toFixed(2)}
                                  </div>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                        {importLinhasFiltradas.length === 0 && (
                          <tr>
                            <td colSpan={6} className="py-8 text-center text-xs text-ink/45">
                              {importLinhas.length === 0
                                ? "Nenhum exame exige alteração: todos os itens identificados já estão com o valor vigente do SIGTAP/contrato local."
                                : "Nenhum item exibido com o filtro atual."}
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>

                  {codigosSelecionadosMapa.duplicadosSelecionados > 0 && (
                    <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] font-medium text-amber-900">
                      Há {codigosSelecionadosMapa.duplicadosSelecionados} código(s) SIGTAP selecionado(s) em mais de uma linha (ex.: PPI e Laboratorial). Revise ou desmarque a linha repetida antes de confirmar.
                    </div>
                  )}
                </>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-sus-900/10 bg-sand/30 px-6 py-4">
              <span className="text-xs text-ink/65">
                {importPrevia
                  ? `${codigosSelecionadosMapa.mapa.size} vinculado(s) ao SIGTAP + ${codigosSelecionadosMapa.novos.length} novo(s) a cadastrar. ${
                      importPrevia.estatisticas.identicos_ocultados > 0
                        ? `${importPrevia.estatisticas.identicos_ocultados} idêntico(s) ocultado(s) sem gravação.`
                        : ""
                    }`
                  : "Envie o arquivo para conferir os valores antes de gravar."}
              </span>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setModalImportContrato(false)}
                  disabled={importAplicando}
                  className="text-xs"
                >
                  Cancelar
                </Button>
                <Button
                  type="button"
                  onClick={confirmarAplicacaoContratoLocal}
                  disabled={!importPrevia || importAplicando || codigosSelecionadosMapa.totalProntos === 0}
                  className="bg-teal text-white hover:bg-teal/90 text-xs gap-1.5"
                >
                  {importAplicando ? (
                    <>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Aplicando…
                    </>
                  ) : (
                    <>
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Aplicar Valor Contrato Local ({codigosSelecionadosMapa.totalProntos})
                    </>
                  )}
                </Button>
              </div>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}

// ---------- Aba: Backup e Restauração Criptografados ----------
function AbaBackup() {
  const [modalGerar, setModalGerar] = useState(false);
  const [modalRestaurar, setModalRestaurar] = useState(false);

  return (
    <div className="space-y-6">
      <div className="grid max-w-4xl grid-cols-1 gap-6 md:grid-cols-2">
        {/* Card 1: Gerar Backup Criptografado */}
        <Card className="flex flex-col justify-between p-6">
          <div>
            <div className="mb-4 flex items-center gap-3">
              <div className="rounded-xl bg-sus-900/10 p-3 text-sus-900">
                <Database className="h-6 w-6" />
              </div>
              <div>
                <h2 className="font-display text-lg font-bold text-sus-950">Gerar Backup Criptografado</h2>
                <Badge variant="outline" className="border-teal/30 bg-teal/10 text-teal">
                  Criptografia AES-256
                </Badge>
              </div>
            </div>

            <p className="text-sm leading-relaxed text-ink/75">
              Gera um arquivo de segurança criptografado contendo todos os dados do sistema (banco de dados relacional, cadastros, usuários, configurações e histórico de viagens).
            </p>

            <div className="mt-4 space-y-2 rounded-xl bg-sand/60 p-3.5 text-xs text-ink/80">
              <div className="flex items-center gap-2">
                <Lock className="h-4 w-4 shrink-0 text-sus-900" />
                <span>Chave de criptografia derivada de senha mestra</span>
              </div>
              <div className="flex items-center gap-2">
                <Download className="h-4 w-4 shrink-0 text-sus-900" />
                <span>Download de arquivo seguro com extensão <strong>.bak</strong></span>
              </div>
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 shrink-0 text-teal" />
                <span>Proteção total contra acesso indevido</span>
              </div>
            </div>
          </div>

          <div className="mt-6 border-t border-sus-900/10 pt-4">
            <Button onClick={() => setModalGerar(true)} className="w-full">
              <Download className="h-4 w-4" /> Gerar Backup do Sistema
            </Button>
          </div>
        </Card>

        {/* Card 2: Restaurar Backup do Sistema */}
        <Card className="flex flex-col justify-between p-6">
          <div>
            <div className="mb-4 flex items-center gap-3">
              <div className="rounded-xl bg-red-100 p-3 text-red-700">
                <UploadCloud className="h-6 w-6" />
              </div>
              <div>
                <h2 className="font-display text-lg font-bold text-sus-950">Restaurar Backup do Sistema</h2>
                <Badge variant="danger">
                  Operação Crítica
                </Badge>
              </div>
            </div>

            <div className="mb-4 rounded-xl border border-red-200 bg-red-50 p-3.5 text-xs leading-relaxed text-red-900">
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />
                <div>
                  <strong className="block font-bold">ATENÇÃO: Operação Irreversível</strong>
                  A restauração substituirá os dados atuais pelos dados contidos no arquivo de backup.
                </div>
              </div>
            </div>

            <p className="text-sm leading-relaxed text-ink/75">
              Permite restaurar o estado completo do sistema a partir de um arquivo <strong>.bak</strong> previamente exportado e protegido por senha.
            </p>
          </div>

          <div className="mt-6 border-t border-sus-900/10 pt-4">
            <Button
              onClick={() => setModalRestaurar(true)}
              className="w-full !border !border-sus-900/20 !bg-white !text-sus-900 hover:!bg-sand"
            >
              <Archive className="h-4 w-4" /> Restaurar a partir de Arquivo .bak
            </Button>
          </div>
        </Card>
      </div>

      {/* Modais de ação */}
      <ModalGerarBackup aberto={modalGerar} onFechar={() => setModalGerar(false)} />
      <ModalRestaurarBackup aberto={modalRestaurar} onFechar={() => setModalRestaurar(false)} />
    </div>
  );
}

// ---------- Modal: Gerar Backup Criptografado ----------
function ModalGerarBackup({ aberto, onFechar }: { aberto: boolean; onFechar: () => void }) {
  const [senha, setSenha] = useState("");
  const [confirmacao, setConfirmacao] = useState("");
  const [mostrarSenha, setMostrarSenha] = useState(false);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");
  const [sucesso, setSucesso] = useState("");

  if (!aberto) return null;

  function resetar() {
    setSenha("");
    setConfirmacao("");
    setMostrarSenha(false);
    setErro("");
    setSucesso("");
  }

  function fechar() {
    if (carregando) return;
    resetar();
    onFechar();
  }

  async function handleExportar(e: React.FormEvent) {
    e.preventDefault();
    setErro("");
    setSucesso("");

    if (!senha) {
      setErro("Informe a senha de criptografia.");
      return;
    }
    if (senha.length < 6) {
      setErro("A senha de criptografia deve conter no mínimo 6 caracteres.");
      return;
    }
    if (senha !== confirmacao) {
      setErro("A confirmação da senha não coincide com a senha digitada.");
      return;
    }

    setCarregando(true);
    try {
      await exportarBackup(senha);
      setSucesso("Backup gerado e baixado com sucesso! Arquivo .bak salvo no seu computador.");
    } catch (err: unknown) {
      setErro(msgErro(err, "Falha ao gerar o arquivo de backup. Verifique a conexão e tente novamente."));
    } finally {
      setCarregando(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={fechar}>
      <div
        className="rise max-h-[90vh] w-full max-w-lg overflow-auto rounded-2xl bg-white p-6 shadow-card"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between gap-2 border-b border-sus-900/10 pb-3">
          <div className="flex items-center gap-2">
            <div className="rounded-lg bg-teal/10 p-2 text-teal">
              <Database className="h-5 w-5" />
            </div>
            <div>
              <p className="font-display text-base font-bold text-sus-950">Gerar Backup Criptografado</p>
              <p className="text-xs text-ink/55">Criptografia AES-256 com derivação de chave segura</p>
            </div>
          </div>
          <button
            onClick={fechar}
            disabled={carregando}
            className="rounded-lg p-2 text-ink/50 hover:bg-sand disabled:opacity-50"
            aria-label="Fechar"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleExportar} className="space-y-4">
          <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 text-xs text-amber-900">
            <div className="flex items-start gap-2.5">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
              <div>
                <p className="font-bold">Guarde esta senha com segurança!</p>
                <p className="mt-1 leading-relaxed">
                  Sem ela, será <strong>impossível restaurar</strong> os dados deste arquivo. O sistema não guarda sua chave de criptografia.
                </p>
              </div>
            </div>
          </div>

          <div>
            <Label>Senha de Criptografia *</Label>
            <div className="relative">
              <Input
                type={mostrarSenha ? "text" : "password"}
                value={senha}
                onChange={(e) => setSenha(e.target.value)}
                placeholder="Mínimo de 6 caracteres"
                disabled={carregando}
                className="pr-10"
                autoComplete="new-password"
              />
              <button
                type="button"
                onClick={() => setMostrarSenha(!mostrarSenha)}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-ink/50 hover:text-ink"
                tabIndex={-1}
              >
                {mostrarSenha ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>

          <div>
            <Label>Confirmação da Senha *</Label>
            <Input
              type={mostrarSenha ? "text" : "password"}
              value={confirmacao}
              onChange={(e) => setConfirmacao(e.target.value)}
              placeholder="Digite a mesma senha para confirmar"
              disabled={carregando}
              autoComplete="new-password"
            />
          </div>

          {erro && (
            <div className="rounded-xl bg-red-50 p-3 text-sm font-medium text-red-700">
              {erro}
            </div>
          )}

          {sucesso && (
            <div className="flex items-center gap-2 rounded-xl bg-teal/10 p-3 text-sm font-medium text-teal">
              <CheckCircle2 className="h-5 w-5 shrink-0" />
              <span>{sucesso}</span>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={fechar}
              disabled={carregando}
              className="rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-bold text-sus-900 hover:bg-sand disabled:opacity-50"
            >
              Cancelar
            </button>
            <Button
              type="submit"
              disabled={carregando || !senha || !confirmacao}
              className="!w-auto"
            >
              {carregando ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Gerando e baixando…
                </>
              ) : (
                <>
                  <Download className="h-4 w-4" />
                  Exportar e Baixar Arquivo .bak
                </>
              )}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}

// ---------- Modal: Restaurar Backup do Sistema ----------
function ModalRestaurarBackup({ aberto, onFechar }: { aberto: boolean; onFechar: () => void }) {
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [senha, setSenha] = useState("");
  const [mostrarSenha, setMostrarSenha] = useState(false);
  const [ciente, setCiente] = useState(false);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");
  const [sucesso, setSucesso] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  if (!aberto) return null;

  function resetar() {
    setArquivo(null);
    setSenha("");
    setMostrarSenha(false);
    setCiente(false);
    setErro("");
    setSucesso(false);
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  function fechar() {
    if (carregando) return;
    resetar();
    onFechar();
  }

  function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (file) {
      setArquivo(file);
      setErro("");
    }
  }

  async function handleRestaurar(e: React.FormEvent) {
    e.preventDefault();
    setErro("");

    if (!arquivo) {
      setErro("Selecione o arquivo de backup (.bak) para restaurar.");
      return;
    }
    if (!senha) {
      setErro("Informe a senha de descriptografia do backup.");
      return;
    }
    if (!ciente) {
      setErro("Você precisa marcar a caixa de ciência antes de prosseguir.");
      return;
    }

    setCarregando(true);
    try {
      await restaurarBackup(arquivo, senha);
      setSucesso(true);
    } catch (err: unknown) {
      setErro(msgErro(err, "Falha ao restaurar o backup. Verifique se o arquivo e a senha estão corretos."));
    } finally {
      setCarregando(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={sucesso ? undefined : fechar}>
      <div
        className="rise max-h-[90vh] w-full max-w-lg overflow-auto rounded-2xl bg-white p-6 shadow-card"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between gap-2 border-b border-sus-900/10 pb-3">
          <div className="flex items-center gap-2">
            <div className="rounded-lg bg-red-100 p-2 text-red-700">
              <ShieldAlert className="h-5 w-5" />
            </div>
            <div>
              <p className="font-display text-base font-bold text-sus-950">Restaurar Backup do Sistema</p>
              <p className="text-xs text-ink/55">Substituição da base de dados atual</p>
            </div>
          </div>
          {!sucesso && (
            <button
              onClick={fechar}
              disabled={carregando}
              className="rounded-lg p-2 text-ink/50 hover:bg-sand disabled:opacity-50"
              aria-label="Fechar"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        {sucesso ? (
          <div className="space-y-4 py-2">
            <div className="rounded-2xl border border-teal/20 bg-teal/10 p-5 text-center">
              <CheckCircle2 className="mx-auto mb-2 h-12 w-12 text-teal" />
              <h3 className="font-display text-lg font-bold text-sus-950">Restauração Concluída com Sucesso!</h3>
              <p className="mt-2 text-sm text-ink/75">
                Os dados foram restaurados a partir do arquivo de backup. Para garantir a sincronização de todas as telas e dados, recarregue o sistema agora.
              </p>
            </div>
            <Button
              onClick={() => window.location.reload()}
              className="w-full !bg-teal !text-sus-950 hover:opacity-90"
            >
              <RefreshCw className="h-4 w-4" /> Recarregar Sistema Agora
            </Button>
          </div>
        ) : (
          <form onSubmit={handleRestaurar} className="space-y-4">
            <div className="rounded-xl border border-red-200 bg-red-50 p-3.5 text-xs text-red-900">
              <div className="flex items-start gap-2.5">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />
                <div>
                  <p className="font-bold">ATENÇÃO: A restauração substituirá os dados atuais pelos dados contidos no arquivo de backup. Esta operação é irreversível.</p>
                  <p className="mt-1 leading-relaxed">
                    Certifique-se de que selecionou o arquivo correto e de que possui uma cópia de segurança recente antes de prosseguir.
                  </p>
                </div>
              </div>
            </div>

            <div>
              <Label>Arquivo de Backup (.bak) *</Label>
              <div
                onClick={() => fileInputRef.current?.click()}
                className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed p-4 text-center transition ${
                  arquivo
                    ? "border-teal bg-teal/5 text-sus-950"
                    : "border-sus-900/20 bg-sand/30 hover:border-sus-900/40 hover:bg-sand/60"
                }`}
              >
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".bak,application/octet-stream"
                  onChange={handleFileChange}
                  className="hidden"
                  disabled={carregando}
                />
                {arquivo ? (
                  <div className="flex items-center gap-2 text-sm font-semibold text-sus-900">
                    <FileArchive className="h-6 w-6 text-teal" />
                    <span className="max-w-[280px] truncate">{arquivo.name}</span>
                    <span className="text-xs text-ink/50">
                      ({(arquivo.size / (1024 * 1024)).toFixed(2)} MB)
                    </span>
                  </div>
                ) : (
                  <>
                    <UploadCloud className="mb-1 h-8 w-8 text-sus-900/50" />
                    <p className="text-sm font-semibold text-sus-900">Clique para selecionar o arquivo .bak</p>
                    <p className="text-xs text-ink/50">Arquivo gerado pela ferramenta de backup</p>
                  </>
                )}
              </div>
            </div>

            <div>
              <Label>Senha de Descriptografia *</Label>
              <div className="relative">
                <Input
                  type={mostrarSenha ? "text" : "password"}
                  value={senha}
                  onChange={(e) => setSenha(e.target.value)}
                  placeholder="Senha utilizada na geração do backup"
                  disabled={carregando}
                  className="pr-10"
                  autoComplete="current-password"
                />
                <button
                  type="button"
                  onClick={() => setMostrarSenha(!mostrarSenha)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-ink/50 hover:text-ink"
                  tabIndex={-1}
                >
                  {mostrarSenha ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            <div className="rounded-xl border border-sus-900/10 bg-sand/40 p-3">
              <label className="flex cursor-pointer items-start gap-2.5 text-xs leading-relaxed text-sus-950">
                <input
                  type="checkbox"
                  checked={ciente}
                  onChange={(e) => setCiente(e.target.checked)}
                  disabled={carregando}
                  className="mt-0.5 h-4 w-4 rounded border-sus-900/30 text-sus-900 focus:ring-sus-700"
                />
                <span className="font-semibold">
                  Estou ciente de que os dados atuais serão substituídos pelo conteúdo do backup.
                </span>
              </label>
            </div>

            {erro && (
              <div className="rounded-xl bg-red-50 p-3 text-sm font-medium text-red-700">
                {erro}
              </div>
            )}

            {carregando && (
              <div className="rounded-xl border border-sus-900/10 bg-sand p-3.5 text-center text-xs text-ink/75">
                <Loader2 className="mx-auto mb-1.5 h-5 w-5 animate-spin text-sus-900" />
                <p className="font-bold text-sus-950">Enviando e restaurando base de dados…</p>
                <p className="mt-0.5">Por favor aguarde, o processo pode levar alguns instantes.</p>
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={fechar}
                disabled={carregando}
                className="rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-bold text-sus-900 hover:bg-sand disabled:opacity-50"
              >
                Cancelar
              </button>
              <Button
                type="submit"
                disabled={carregando || !arquivo || !senha.trim() || !ciente}
                className="!w-auto !bg-red-700 !text-white hover:!bg-red-800 disabled:!bg-sus-900 disabled:opacity-50"
              >
                {carregando ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Restaurando…
                  </>
                ) : (
                  <>
                    <RefreshCw className="h-4 w-4" />
                    Iniciar Restauração
                  </>
                )}
              </Button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

