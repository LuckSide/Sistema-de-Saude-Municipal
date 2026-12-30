import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { gerarQrDataUri } from "../../utils/qrSvg";
import { createPortal } from "react-dom";
import { AlertTriangle, Building2, Bus, Calendar, CheckCircle2, ClipboardList, Copy, Download, Eye, Layers, MapPin, MessageSquare, Pencil, Plus, Printer, QrCode, RefreshCw, RotateCcw, Search, Stethoscope, Trash2, User, UserX, X } from "lucide-react";
import {
  tfdAtualizarExame,
  tfdAtualizarExamesLote,
  tfdBuscarCids,
  tfdBuscarPacientesPec,
  tfdCatalogoExames,
  tfdCboEspecialidades,
  tfdConsultarExamePublico,
  tfdCriarExame,
  tfdEspecialidades,
  tfdExameDetalhe,
  tfdExames,
  tfdExcluirExame,
  tfdReativarExame,
  tfdFiltrosOpcoes,
  tfdPacientes,
  tfdRegenerarTokenExame,
  tfdTipos,
  validarCboProcedimento,
  msgErro,
  type ValidarCboResult,
  pagData,
  pagMeta,
  sigtapCbos,
  type CatalogoProc,
  type EspecialidadeCat,
  type Exame,
  type FilaExamesParams,
  type OpcaoFiltro,
  type Paciente,
  type PacientePec,
  type SigtapCbo,
  type SigtapCidItem,
  type TipoFila,
  fetchMedicos,
  fetchUnidadesSaude,
  type Medico,
  type UnidadeSaude,
} from "../../services/api";
import { useAuth } from "../../hooks/useAuth";
import { podeAcessarTipoFila, podeCancelarPedido } from "../../permissoes";
import { bloqueadoParaEnfermagem, cboLiberadoPorFila } from "../../utils/restricoes";
import { useUndo } from "../../components/UndoToast";
import { Button, Card, Input, Label, Select } from "../../components/ui/primitives";
import Timeline from "../../components/Timeline";
import { Combobox, type ComboOption } from "../../components/ui/combobox";
import JustificativaCancelamentoModal, {
  comporJustificativaCancelamento,
  type JustificativaCancelamentoValor,
} from "../../components/JustificativaCancelamentoModal";
import Paginacao from "../../components/Paginacao";
import ExportarExcel from "../../components/ExportarExcel";
import ExamesObrigatorios from "../../components/tfd/ExamesObrigatorios";
import PerfilPaciente from "../../components/PerfilPaciente";
import SituacaoPacienteBadge, { normalizarSituacao } from "../../components/SituacaoPacienteBadge";
import BotaoWhatsApp from "../../components/BotaoWhatsApp";
import ComprovanteExameModal from "../../components/ComprovanteExameModal";
import ModalPedidosInelegiveis from "../../components/ModalPedidosInelegiveis";
import ModalLeituraRapidaQR from "../../components/ModalLeituraRapidaQR";
import {
  formatarSubMedico,
  isMedicoGenericoNome,
  keywordsMedico,
  NOME_MEDICO_UNIDADE,
} from "../../utils/medicos";
import { useBackdropClose } from "../../hooks/useBackdropClose";
import { PRIO_ROTULO } from "../../utils/rotulos";

const STATUS = ["aguardando", "agendado", "realizado", "cancelado"];
const PRIOS = ["rotina", "urgente"];
const JUST_MIN = 12;
const GENERICO_UNIDADE = "GENERICO_UNIDADE";

function acharMedicoGenerico(meds: Medico[]): Medico | undefined {
  return meds.find((m) => {
    const n = (m.nome || "").toLowerCase();
    return (
      n.includes("responsável técnico") ||
      n.includes("responsavel tecnico") ||
      n.includes("médico da unidade") ||
      n.includes("medico da unidade")
    );
  });
}

function hoje(): string {
  return new Date().toISOString().slice(0, 10);
}

function novoForm(unidadePadraoId?: string | number | null, medicoPadraoId?: string | number | null) {
  return {
    paciente_id: "",
    exame: "",
    codigo_curto: "",
    justificativa: "",
    // Número do Pedido (identificador único mantido do lançamento à conclusão).
    numero_pedido: "",
    especialidade: "",
    tipo_fila: "ELETIVO",
    codigo_procedimento: "",
    codigo_especialidade: "",
    nome_especialidade: "",
    cid_codigo: "",
    cid_descricao: "",
    prioridade: "rotina",
    justificativa_prioridade: "",
    status: "aguardando",
    data_pedido: hoje(),
    data_agendada: "",
    hora_agendada: "",
    medico_id: medicoPadraoId ? String(medicoPadraoId) : GENERICO_UNIDADE,
    medico_nome: "",
    unidade_saude_id: unidadePadraoId ? String(unidadePadraoId) : "",
    destino: "",
    observacoes: "",
  };
}

function fmtData(s: string | null | undefined): string {
  if (!s || typeof s !== "string") return "—";
  const base = s.slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(base)) return "—";
  return base.split("-").reverse().join("/");
}

function tempoEspera(s: string | null | undefined): string {
  if (!s || typeof s !== "string") return "";
  const base = s.slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(base)) return "";
  const [ano, mes, dia] = base.split("-").map(Number);
  const data = new Date(ano, mes - 1, dia);
  if (isNaN(data.getTime())) return "";
  const hoje = new Date();
  hoje.setHours(0, 0, 0, 0);
  const diffMs = hoje.getTime() - data.getTime();
  const dias = Math.floor(diffMs / (1000 * 60 * 60 * 24));
  if (dias < 0) return "";
  if (dias === 0) return "hoje";
  if (dias === 1) return "1 dia";
  if (dias < 30) return `${dias} dias`;
  const meses = Math.floor(dias / 30.4375);
  if (meses < 12) return `${meses} ${meses === 1 ? "mês" : "meses"}`;
  const anos = Math.floor(dias / 365.25);
  const mesesResto = Math.floor((dias % 365.25) / 30.4375);
  return mesesResto > 0 ? `${anos}a ${mesesResto}m` : `${anos} ${anos === 1 ? "ano" : "anos"}`;
}

function nomeLimpo(exame: string): string {
  const s = (exame || "").trim();
  const m = s.match(/^[0-9.\-]{4,}\s*-\s*(.+)$/);
  return (m ? m[1] : s).trim() || s;
}

/** Rótulo da posição na fila específica (tipo p/ exames, especialidade p/ consultas). */
function rotuloPosicao(e: { posicao?: number | null; grupo_fila?: string }): string {
  if (!e.posicao) return "";
  const onde = e.grupo_fila ? ` na fila ${e.grupo_fila}` : "";
  return `${e.posicao}º${onde}`;
}

function sigtapDe(exame: string): string {
  const s = (exame || "").trim();
  const m = s.match(/^([0-9.\-]{4,})\s*-/);
  return m ? m[1].trim() : "";
}

function removerAcentos(texto: string): string {
  if (!texto) return "";
  return texto.normalize("NFD").replace(/[\u0300-\u036f]/g, "");
}

function codigosVinculadosTipoFila(tf: TipoFila): string[] {
  const raw = (tf.procedimentos_vinculados || "").trim();
  if (!raw) return [];
  if (raw.startsWith("[")) {
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        return parsed.map((x) => String(x).trim()).filter(Boolean);
      }
    } catch {
      // fallback CSV
    }
  }
  return raw
    .replace(/;/g, ",")
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);
}

function matchTipoFila(
  tipoProc?: string,
  siglaProc?: string,
  filtro?: string,
  tiposCadastrados: TipoFila[] = [],
  codigoProc?: string,
): boolean {
  if (!filtro || !filtro.trim()) return true;
  const f = removerAcentos(filtro.trim().toUpperCase());
  const tp = removerAcentos((tipoProc || "").toUpperCase());
  const sp = (siglaProc || "").trim().toUpperCase();

  if (tp === f || sp === f) return true;
  if (tp && f && (tp.includes(f) || f.includes(tp))) return true;

  for (const tf of tiposCadastrados) {
    const termos = [
      tf.codigo || "",
      tf.nome || "",
      ...(tf.sinonimos || "").split(","),
    ]
      .map((s) => removerAcentos(s.trim().toUpperCase()))
      .filter(Boolean);
    const filtroCasou = termos.some((s) => s === f || f.includes(s) || s.includes(f));
    if (filtroCasou) {
      // Exames liberados explicitamente no serviço (inclusive locais sem SIGTAP)
      // aparecem mesmo quando o tipo_fila do procedimento não casa com a fila.
      if (codigoProc && codigosVinculadosTipoFila(tf).includes(codigoProc)) {
        return true;
      }
      if ((sp && termos.includes(sp)) || termos.some((s) => s === tp || (tp && tp.includes(s)))) {
        return true;
      }
    }
  }

  return false;
}

function baseAcompanhar(): string {
  const env = (import.meta as any).env?.VITE_PUBLIC_URL as string | undefined;
  if (env) return env.replace(/\/$/, "");
  return window.location.origin;
}

function qrUrl(link: string): string {
  return gerarQrDataUri(link);
}

export default function FilaExames() {
  const {
    user,
    isMedico,
    podeAlterarPrioridade,
    retroativoBloqueado,
    isLancamentoRestrito,
    isBloqueadoPsfUnidadeMedico,
    unidadesPermitidasIds,
  } = useAuth();
  const { notificarUndo } = useUndo();
  const RETRO_MSG = "Seu perfil não possui permissão para realizar lançamentos com datas retroativas.";
  const hojeISO = () => new Date().toISOString().slice(0, 10);
  const ehRetroativa = (d: string) => !!d && d < hojeISO();
  const [lista, setLista] = useState<Exame[]>([]);
  const [sp, setSearchParams] = useSearchParams();
  const [soMeus, setSoMeus] = useState(false);
  const [filtro, setFiltro] = useState(() => {
    const st = sp.get("status");
    if (st === "todos" || st === "") return "";
    if (st) return st;
    if (sp.get("q") || sp.get("registro") || sp.get("id")) return "";
    return "aguardando";
  });
  const [q, setQ] = useState(() => sp.get("q") || "");
  // Busca ao vivo da fila: ``q`` é o texto digitado; ``qDebounce`` só muda
  // ~300ms após parar de digitar, evitando uma ida ao banco por tecla.
  const [qDebounce, setQDebounce] = useState(() => sp.get("q") || "");
  const qBuscaMontadaRef = useRef(true);
  const carregarSeqRef = useRef(0);
  const carregarAbortRef = useRef<AbortController | null>(null);
  const [prio, setPrio] = useState("");
  const [tipoFila, setTipoFila] = useState("");
  const [proc, setProc] = useState("");
  const [filtroCbo, setFiltroCbo] = useState("");
  const [espCbo, setEspCbo] = useState("");
  const [opTipos, setOpTipos] = useState<OpcaoFiltro[]>([]);
  const [tiposCadastrados, setTiposCadastrados] = useState<TipoFila[]>([]);
  const [opProcs, setOpProcs] = useState<OpcaoFiltro[]>([]);
  const [opEsps, setOpEsps] = useState<OpcaoFiltro[]>([]);
  const [opCbos, setOpCbos] = useState<OpcaoFiltro[]>([]);
  const [dest, setDest] = useState("");
  const [filtroUnidadeId, setFiltroUnidadeId] = useState("");
  const [de, setDe] = useState("");
  const [ate, setAte] = useState("");
  const [idadeMin, setIdadeMin] = useState("");
  const [idadeMax, setIdadeMax] = useState("");
  const [filtroJustificativa, setFiltroJustificativa] = useState("");
  const [espsCboModal, setEspsCboModal] = useState<{ codigo_cbo: string; nome: string }[]>([]);
  const [pageSize, setPageSize] = useState(10);
  const [modalConfirmacaoLancamento, setModalConfirmacaoLancamento] = useState(false);
  const [modalInelegiveisAberto, setModalInelegiveisAberto] = useState(false);
  const [modal, setModal] = useState(false);
  const [editId, setEditId] = useState<number | null>(null);
  const [form, setForm] = useState(novoForm());
  const [pacientesPec, setPacientesPec] = useState<PacientePec[]>([]);
  const [pacientesLocais, setPacientesLocais] = useState<Paciente[]>([]);
  const [pacienteSelecionado, setPacienteSelecionado] = useState<Paciente | PacientePec | null>(null);
  const [buscaPac, setBuscaPac] = useState("");
  const [buscaDebounce, setBuscaDebounce] = useState("");
  const [buscando, setBuscando] = useState(false);
  const [erroBuscaPac, setErroBuscaPac] = useState("");
  const [catalogo, setCatalogo] = useState<CatalogoProc[]>([]);
  const [buscaExame, setBuscaExame] = useState("");
  const [exameFoco, setExameFoco] = useState(false);
  const [catLoading, setCatLoading] = useState(false);
  // Resultados da busca de procedimentos no servidor (SIGTAP + catálogo
  // dinâmico). O catálogo completo é grande demais para filtrar só no
  // navegador, que era o motivo de sugestões sumirem no dialog de edição.
  const [procsDinamicos, setProcsDinamicos] = useState<CatalogoProc[]>([]);
  const [termoDinamico, setTermoDinamico] = useState("");
  const [buscandoProc, setBuscandoProc] = useState(false);
  const [erroCatalogo, setErroCatalogo] = useState("");
  const [valCbo, setValCbo] = useState<ValidarCboResult | null>(null);
  const [salvando, setSalvando] = useState(false);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  const [toast, setToast] = useState("");

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(""), 4000);
    return () => window.clearTimeout(t);
  }, [toast]);
  const [removerAlvo, setRemoverAlvo] = useState<Exame | null>(null);
  const [removendo, setRemovendo] = useState(false);
  const [cancelamentoLoteAberto, setCancelamentoLoteAberto] = useState(false);
  const [comprovante, setComprovante] = useState<Exame | null>(null);
  const [modalLeituraQR, setModalLeituraQR] = useState(false);
  const [detalhe, setDetalhe] = useState<Exame | null>(null);
  const [perfilId, setPerfilId] = useState<number | null>(null);
  const [page, setPage] = useState(1);
  const [filtrosAvancados, setFiltrosAvancados] = useState(false);
  const [ordem, setOrdem] = useState<"prioridade" | "cronologica">("prioridade");
  const [total, setTotal] = useState(0);
  const [pages, setPages] = useState(1);
  const [sel, setSel] = useState<number[]>([]);
  const [loteModal, setLoteModal] = useState<"agendar" | "status" | "editar" | null>(null);
  const loteFormVazio = {
    data_agendada: "", hora_agendada: "", medico_id: "", medico_nome_livre: "",
    unidade_id: "", destino: "", status: "", prioridade: "", justificativa: "",
    observacoes: "", enviar_whatsapp: true, instrucoes_transporte: "",
    tipo_fila: "", fila_id: "", exame: "", codigo_procedimento: "",
    codigo_especialidade: "", nome_especialidade: "", especialidade: "",
  };
  const [loteForm, setLoteForm] = useState({ ...loteFormVazio });
  const [loteSalvando, setLoteSalvando] = useState(false);
  const [loteProcBusca, setLoteProcBusca] = useState("");
  const [loteProcOpcoes, setLoteProcOpcoes] = useState<CatalogoProc[]>([]);
  const [loteProcBuscando, setLoteProcBuscando] = useState(false);
  const [confirmandoEdicaoLote, setConfirmandoEdicaoLote] = useState(false);
  const [medicos, setMedicos] = useState<Medico[]>([]);
  const medGenerico = useMemo(() => acharMedicoGenerico(medicos), [medicos]);
  const [medicosErro, setMedicosErro] = useState("");
  const [cbos, setCbos] = useState<SigtapCbo[]>([]);
  const [mostrarAgendamento, setMostrarAgendamento] = useState(false);
  const [unidades, setUnidades] = useState<UnidadeSaude[]>([]);
  const [confirmandoLote, setConfirmandoLote] = useState(false);
  const [buscaCidModal, setBuscaCidModal] = useState("");
  const [cidsModal, setCidsModal] = useState<SigtapCidItem[]>([]);
  const [listaEspecialidades, setListaEspecialidades] = useState<EspecialidadeCat[]>([]);

  useEffect(() => {
    if (!buscaCidModal || buscaCidModal.trim().length < 1) {
      setCidsModal([]);
      return;
    }
    const t = setTimeout(() => {
      tfdBuscarCids(buscaCidModal.trim())
        .then(setCidsModal)
        .catch(() => setCidsModal([]));
    }, 250);
    return () => clearTimeout(t);
  }, [buscaCidModal]);

  const fecharDetalhe = () => {
    setDetalhe(null);
    const nextSp = new URLSearchParams(sp);
    if (nextSp.has("registro") || nextSp.has("id")) {
      nextSp.delete("registro");
      nextSp.delete("id");
      setSearchParams(nextSp, { replace: true });
    }
  };

  const detalheBackdrop = useBackdropClose(fecharDetalhe, !!detalhe);
  const perfilBackdrop = useBackdropClose(() => setPerfilId(null), perfilId !== null);
  const isModalDirty = useMemo(() => {
    if (!modal) return false;
    return Boolean(form.exame || form.paciente_id || form.justificativa.trim() || form.observacoes.trim());
  }, [modal, form.exame, form.paciente_id, form.justificativa, form.observacoes]);
  const modalBackdrop = useBackdropClose({ onClose: fecharModal, aberto: modal, isDirty: isModalDirty });

  // Modo de visualização da fila: por tipo de fila, por especialidade ou simultâneo (ambas)
  const [modoVisualizacao, setModoVisualizacao] = useState<"tipo" | "especialidade" | "ambas">("ambas");
  // Modal de seleção de colunas para exportação
  const [exportModal, setExportModal] = useState(false);
  const [exportarApenasSel, setExportarApenasSel] = useState(false);
  const exportBackdrop = useBackdropClose(() => setExportModal(false), exportModal);
  const COLUNAS_EXPORTACAO = [
    { id: "codigo_curto", label: "Número do Pedido", padrao: true },
    { id: "posicao", label: "Posição", padrao: true },
    { id: "posicao_tipo", label: "Posição Geral (serviço/especialidade)", padrao: true },
    { id: "posicao_especialidade", label: "Posição Especialidade", padrao: true },
    { id: "prioridade", label: "Prioridade / Classificação de risco", padrao: true },
    { id: "status", label: "Status", padrao: true },
    { id: "data_pedido", label: "Data do Envio para Fila", padrao: true },
    { id: "exame", label: "Procedimento", padrao: true },
    { id: "especialidade", label: "Especialidade", padrao: true },
    { id: "prontuario", label: "Prontuário", padrao: true },
    { id: "paciente", label: "Paciente", padrao: true },
    { id: "cpf", label: "CPF", padrao: true },
    { id: "cns", label: "Cartão SUS / CNS", padrao: true },
    { id: "logradouro", label: "Logradouro", padrao: true },
    { id: "numero", label: "Número", padrao: true },
    { id: "bairro", label: "Bairro", padrao: true },
    { id: "complemento", label: "Complemento", padrao: false },
    { id: "municipio", label: "Município", padrao: false },
    { id: "cep", label: "CEP", padrao: false },
    { id: "telefone", label: "Telefone", padrao: false },
    { id: "endereco_completo", label: "Endereço Completo", padrao: false },
    { id: "codigo_procedimento", label: "Código do Procedimento", padrao: false },
    { id: "tipo_fila", label: "Fila específica", padrao: false },
    { id: "data_agendada", label: "Data Agendada", padrao: false },
    { id: "destino", label: "Destino/Unidade", padrao: false },
    { id: "observacoes", label: "Observações", padrao: false },
    { id: "justificativa", label: "Justificativa", padrao: false },
  ];
  const [colunasExport, setColunasExport] = useState<string[]>(
    COLUNAS_EXPORTACAO.filter((c) => c.padrao).map((c) => c.id)
  );

  const idsVisiveis = useMemo(() => lista.map((e) => e.id), [lista]);
  const todosVisiveis = idsVisiveis.length > 0 && idsVisiveis.every((id) => sel.includes(id));
  const algunsVisiveis = idsVisiveis.some((id) => sel.includes(id));

  const medicosFiltrados = useMemo(() => {
    const ativos = medicos.filter((m) => m.ativo);
    // A trava de unidade/PSF não restringe médicos: todos os médicos liberados
    // para a conta permanecem selecionáveis. A restrição por médicos
    // específicos já é aplicada pela API /medicos.
    const apenasUnidade = false;
    if (!form.unidade_saude_id) {
      return { daUnidade: ativos, outros: [], temFiltro: false, apenasUnidade };
    }
    const uid = Number(form.unidade_saude_id);
    const unidade = unidades.find((u) => u.id === uid);
    const idsNn = new Set<number>(unidade?.medicos_ids ?? []);
    const vincularPorUnidade =
      idsNn.size > 0
        ? (m: Medico) => idsNn.has(m.id)
        : (m: Medico) => Boolean(m.unidades_ids && m.unidades_ids.includes(uid));
    const daUnidade = ativos.filter(vincularPorUnidade);
    const outros = ativos.filter((m) => !vincularPorUnidade(m));
    return { daUnidade, outros, temFiltro: true, apenasUnidade };
  }, [medicos, form.unidade_saude_id, unidades]);

  const opcoesUnidades = useMemo<ComboOption[]>(() => {
    const ativas = unidades.filter((u) => u.ativo);
    const lista =
      isBloqueadoPsfUnidadeMedico && unidadesPermitidasIds.length > 0
        ? ativas.filter((u) => unidadesPermitidasIds.includes(u.id))
        : ativas;
    return lista.map((u) => ({
      value: String(u.id),
      label: u.nome,
      sub: u.cnes ? `CNES: ${u.cnes}` : undefined,
    }));
  }, [unidades, isBloqueadoPsfUnidadeMedico, unidadesPermitidasIds]);

  const opcoesMedicos = useMemo<ComboOption[]>(() => {
    const opts: ComboOption[] = [
      {
        value: GENERICO_UNIDADE,
        label: NOME_MEDICO_UNIDADE,
        sub: "Padrão da rede municipal",
      },
    ];
    const pushMed = (m: Medico, extra?: string) => {
      if (isMedicoGenericoNome(m.nome)) return;
      opts.push({
        value: String(m.id),
        label: m.nome,
        sub: formatarSubMedico(m, extra ? [extra] : []) || undefined,
        keywords: keywordsMedico(m),
      });
    };
    if (medicosFiltrados.apenasUnidade) {
      medicosFiltrados.daUnidade.forEach((m) => pushMed(m, "Vinculado à unidade"));
    } else if (medicosFiltrados.temFiltro && medicosFiltrados.daUnidade.length > 0) {
      medicosFiltrados.daUnidade.forEach((m) => pushMed(m, "Vinculado à unidade"));
      medicosFiltrados.outros.forEach((m) => pushMed(m));
    } else {
      medicos.filter((m) => m.ativo).forEach((m) => pushMed(m));
    }
    return opts;
  }, [medicos, medicosFiltrados]);

  function toggleUm(id: number) {
    setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  }
  function toggleTodos() {
    setSel((s) => (todosVisiveis ? s.filter((id) => !idsVisiveis.includes(id)) : [...new Set([...s, ...idsVisiveis])]));
  }
  function abrirLote(kind: "agendar" | "status" | "editar") {
    setErro("");
    setLoteForm({ ...loteFormVazio });
    setLoteProcBusca("");
    setLoteProcOpcoes([]);
    setConfirmandoEdicaoLote(false);
    setLoteModal(kind);
  }
  async function salvarLote(motivoCancelamento?: string) {
    if (sel.length === 0) return;
    setLoteSalvando(true);
    setErro("");
    try {
      const payload: Record<string, unknown> = { ids: sel };
      if (loteModal === "agendar") {
        if (!loteForm.data_agendada && !loteForm.destino.trim() && !loteForm.unidade_id) {
          setErro("Informe data agendada e/ou unidade/destino.");
          setLoteSalvando(false);
          return;
        }
        if (retroativoBloqueado && loteForm.data_agendada && ehRetroativa(loteForm.data_agendada)) {
          setErro(RETRO_MSG);
          setLoteSalvando(false);
          return;
        }
        if (loteForm.data_agendada && ((!loteForm.medico_id && !loteForm.medico_nome_livre.trim()) || !loteForm.unidade_id)) {
          setErro("Agendamento exige profissional executante (selecionado ou digitado) e unidade de atendimento (PSF).");
          setLoteSalvando(false);
          return;
        }
        if (loteForm.data_agendada) payload.data_agendada = loteForm.data_agendada;
        if (loteForm.hora_agendada) payload.hora_agendada = loteForm.hora_agendada;
        if (loteForm.medico_nome_livre.trim()) {
          payload.medico_nome = loteForm.medico_nome_livre.trim();
        } else if (loteForm.medico_id) {
          const mid = loteForm.medico_id === GENERICO_UNIDADE ? (medGenerico?.id ?? null) : Number(loteForm.medico_id);
          if (mid) payload.medico_id = mid;
        }
        if (loteForm.unidade_id) {
          payload.unidade_saude_id = Number(loteForm.unidade_id);
          const u = unidades.find((x) => String(x.id) === loteForm.unidade_id);
          if (u && !loteForm.destino.trim()) payload.destino = u.nome;
        }
        if (loteForm.destino.trim()) payload.destino = loteForm.destino.trim();
        payload.status = "agendado";
        if (loteForm.instrucoes_transporte.trim()) {
          payload.instrucoes_transporte = loteForm.instrucoes_transporte.trim();
        }
        payload.enviar_whatsapp = loteForm.enviar_whatsapp;
      } else if (loteModal === "status") {
        if (!loteForm.status) {
          setErro("Escolha o novo status.");
          setLoteSalvando(false);
          return;
        }
        // Mesmo fluxo do cancelamento individual: o motivo é obrigatório e
        // aplicado a todos os pedidos selecionados.
        if (loteForm.status === "cancelado" && !motivoCancelamento) {
          setErro("");
          setCancelamentoLoteAberto(true);
          setLoteSalvando(false);
          return;
        }
        payload.status = loteForm.status;
        if (motivoCancelamento) payload.motivo_cancelamento = motivoCancelamento;
      } else {
        const temAlgo =
          loteForm.tipo_fila.trim() ||
          loteForm.exame.trim() ||
          loteForm.codigo_procedimento.trim() ||
          loteForm.nome_especialidade.trim() ||
          loteForm.especialidade.trim() ||
          loteForm.codigo_especialidade.trim() ||
          loteForm.medico_id ||
          loteForm.medico_nome_livre.trim() ||
          loteForm.unidade_id ||
          loteForm.destino.trim() ||
          loteForm.prioridade ||
          loteForm.observacoes.trim() ||
          loteForm.instrucoes_transporte.trim();
        if (!temAlgo) {
          setErro("Escolha pelo menos um campo para modificar nos pedidos selecionados.");
          setLoteSalvando(false);
          return;
        }
        if (loteForm.prioridade) {
          if (loteForm.justificativa.trim().length < 12) {
            setErro("A justificativa deve conter no mínimo 12 caracteres.");
            setLoteSalvando(false);
            return;
          }
          payload.prioridade = loteForm.prioridade;
          payload.justificativa_prioridade = loteForm.justificativa.trim();
        }
        if (loteForm.tipo_fila.trim()) {
          payload.tipo_fila = loteForm.tipo_fila.trim().toUpperCase();
          const tfLote = tiposCadastrados.find(
            (t) =>
              removerAcentos((t.nome || "").trim().toUpperCase()) ===
              removerAcentos(loteForm.tipo_fila.trim().toUpperCase()),
          );
          if (tfLote) payload.fila_id = tfLote.id;
        }
        if (loteForm.exame.trim()) payload.exame = loteForm.exame.trim();
        if (loteForm.codigo_procedimento.trim()) {
          payload.codigo_procedimento = loteForm.codigo_procedimento.trim();
        }
        if (loteForm.codigo_especialidade.trim()) {
          payload.codigo_especialidade = loteForm.codigo_especialidade.replace(/\D/g, "").slice(0, 10);
        }
        const nomeEspLote = (loteForm.nome_especialidade || loteForm.especialidade).trim();
        if (nomeEspLote) {
          payload.nome_especialidade = nomeEspLote;
          payload.especialidade = nomeEspLote;
        }
        if (loteForm.medico_nome_livre.trim()) {
          payload.medico_nome = loteForm.medico_nome_livre.trim();
        } else if (loteForm.medico_id) {
          const midLote =
            loteForm.medico_id === GENERICO_UNIDADE
              ? medGenerico?.id ?? null
              : Number(loteForm.medico_id);
          if (midLote) payload.medico_id = midLote;
        }
        if (loteForm.unidade_id) payload.unidade_saude_id = Number(loteForm.unidade_id);
        if (loteForm.destino.trim()) payload.destino = loteForm.destino.trim();
        if (loteForm.observacoes.trim()) payload.observacoes = loteForm.observacoes.trim();
        if (loteForm.instrucoes_transporte.trim()) {
          payload.instrucoes_transporte = loteForm.instrucoes_transporte.trim();
        }
      }
      const anteriores = lista
        .filter((x) => sel.includes(x.id))
        .map((x) => ({ ...x }));
      const r = await tfdAtualizarExamesLote(payload as { ids: number[] });
      setLoteModal(null);
      setConfirmandoLote(false);
      // Pulados por falta de permissão na fila ficam selecionados p/ agir depois.
      setSel(r.nao_autorizados?.length ? r.nao_autorizados : []);
      const avisoNaoAutorizados = r.nao_autorizados?.length
        ? ` ${r.nao_autorizados.length} pedido(s) não foram alterados: sem permissão na fila de origem (mantidos selecionados).`
        : "";
      await carregar();
      carregarOpcoes().catch(() => {});
      if (anteriores.length > 0) {
        const rotuloLote = loteModal === "agendar" ? "agendados" : loteModal === "status" ? "status alterado" : "modificados";
        notificarUndo({
          titulo: `${r.atualizados} pedido(s) ${rotuloLote} em lote.${avisoNaoAutorizados}`,
          descricao: "Desfazer restaura os valores anteriores de cada pedido.",
          onUndo: async () => {
            for (const a of anteriores) {
              if (r.nao_autorizados?.includes(a.id)) continue;
              await tfdAtualizarExame(a.id, {
                paciente_id: a.paciente_id, exame: a.exame,
                especialidade: a.especialidade, tipo_fila: a.tipo_fila,
                codigo_procedimento: a.codigo_procedimento ?? "",
                codigo_especialidade: a.codigo_especialidade ?? "",
                nome_especialidade: a.nome_especialidade ?? "",
                prioridade: a.prioridade,
                justificativa_prioridade: a.justificativa_prioridade ?? "",
                status: a.status, data_pedido: a.data_pedido,
                data_agendada: a.data_agendada,
                hora_agendada: a.hora_agendada ?? "",
                medico_id: a.medico_id ?? null,
                unidade_saude_id: a.unidade_saude_id ?? null,
                fila_id: a.fila_id ?? null,
                destino: a.destino ?? "",
                observacoes: a.observacoes ?? "",
                instrucoes_transporte: a.instrucoes_transporte ?? "",
              }).catch(() => null);
            }
            await carregar();
          },
        });
      } else {
        setOk(`${r.atualizados} pedido(s) atualizado(s).${avisoNaoAutorizados}`);
      }
    } catch (e: unknown) {
      // msgErro trata detail em lista (422 de validação) e erros sem resposta;
      // ler detail cru jogava uma lista no estado e quebrava a tela.
      setErro(msgErro(e, "Erro ao atualizar em lote."));
    } finally {
      setLoteSalvando(false);
    }
  }

  async function confirmarCancelamentoLote(valor: JustificativaCancelamentoValor) {
    setCancelamentoLoteAberto(false);
    await salvarLote(comporJustificativaCancelamento(valor));
  }

  async function carregar(
    p = page,
    over?: {
      tipo?: string;
      proc?: string;
      esp?: string;
      cbo?: string;
      meus?: boolean;
      ordenacao?: string;
      justificativa?: string;
      idadeMin?: string;
      idadeMax?: string;
      limit?: number;
    },
  ) {
    const tipoAtual = over?.tipo !== undefined ? over.tipo : tipoFila;
    const procAtual = over?.proc !== undefined ? over.proc : proc;
    const cboAtual = over?.cbo !== undefined ? over.cbo : filtroCbo;
    const espAtual = over?.esp !== undefined ? over.esp : espCbo;
    const meusAtual = over?.meus !== undefined ? over.meus : soMeus;
    const ordAtual = over?.ordenacao !== undefined ? over.ordenacao : ordem;
    const justAtual = over?.justificativa !== undefined ? over.justificativa : filtroJustificativa;
    const idadeMinAtual = over?.idadeMin !== undefined ? over.idadeMin : idadeMin;
    const idadeMaxAtual = over?.idadeMax !== undefined ? over.idadeMax : idadeMax;
    const limitAtual = over?.limit !== undefined ? over.limit : pageSize;
    const codEspFiltro = espAtual.trim() || cboAtual.trim() || undefined;
    const params: FilaExamesParams = {
      status: filtro || undefined,
      meus: meusAtual || undefined,
      q: q.trim() || undefined,
      justificativa: justAtual.trim() || undefined,
      prioridade: prio || undefined,
      tipo_fila: tipoAtual.trim() || undefined,
      excluir_laboratorio: true,
      procedimento: procAtual.trim() || undefined,
      codigo_especialidade: codEspFiltro,
      destino: dest.trim() || undefined,
      unidade_id: filtroUnidadeId ? Number(filtroUnidadeId) : undefined,
      data_de: de || undefined,
      data_ate: ate || undefined,
      idade_min: idadeMinAtual.trim() ? Number(idadeMinAtual) : undefined,
      idade_max: idadeMaxAtual.trim() ? Number(idadeMaxAtual) : undefined,
      ordenacao: ordAtual,
      page: p,
      limit: limitAtual,
    };
    const seq = ++carregarSeqRef.current;
    // Cancela a listagem anterior: libera a conexão em vez de deixá-la
    // pendurada (ex.: requisição congelada com a aba em segundo plano).
    carregarAbortRef.current?.abort();
    const controller = new AbortController();
    carregarAbortRef.current = controller;
    setCarregando(true);
    setErro("");
    try {
      const r = await tfdExames(params, controller.signal);
      // Resposta de uma busca superada pela digitação não pode sobrescrever a atual.
      if (seq !== carregarSeqRef.current) return;
      setLista(pagData<Exame>(r));
      const m = pagMeta(r);
      setTotal(m.total);
      setPage(m.page);
      setPages(m.pages);
    } catch (e: unknown) {
      if (seq !== carregarSeqRef.current) return;
      console.error("Erro ao carregar fila de procedimentos:", e);
      const msg = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail ?? "Falha ao carregar fila de procedimentos.";
      setErro(msg);
      setLista([]);
    } finally {
      if (seq === carregarSeqRef.current) setCarregando(false);
    }
  }

  // Ao voltar para esta aba, se houver uma listagem pendurada (requisição
  // congelada com a aba em segundo plano), cancela e recarrega em vez de
  // deixar a tela em "Carregando..." até o usuário recarregar a página.
  useEffect(() => {
    if (!carregando) return;
    function aoVoltarParaAba() {
      if (document.visibilityState === "visible") void carregar(page);
    }
    document.addEventListener("visibilitychange", aoVoltarParaAba);
    return () => document.removeEventListener("visibilitychange", aoVoltarParaAba);
    // carregar é recriada a cada render; o efeito só precisa re-registrar
    // quando o estado de carregamento/página muda.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [carregando, page]);

  async function carregarOpcoes(st = filtro, tf = tipoFila, cboSel = filtroCbo) {
    try {
      const o = await tfdFiltrosOpcoes(st || undefined, tf || undefined, cboSel || undefined);
      const tiposLista = o.tipos ?? [];
      setOpTipos(tiposLista);
      setOpProcs(o.procedimentos ?? []);
      setOpEsps(o.especialidades ?? []);
      setOpCbos(o.cbos ?? []);
      return { ...o, tipos: tiposLista };
    } catch {
      setOpTipos([]);
      setOpProcs([]);
      setOpEsps([]);
      setOpCbos([]);
      return { tipos: [], procedimentos: [], especialidades: [], cbos: [] };
    }
  }

  useEffect(() => {
    carregarOpcoes(filtro, tipoFila, filtroCbo).then((novas) => {
      if (espCbo && novas?.especialidades) {
        const existe = novas.especialidades.some((e) => e.value === espCbo);
        if (!existe) {
          setEspCbo("");
        }
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tipoFila, filtroCbo]);

  useEffect(() => {
    // Marca o body durante a impressão p/ CSS isolar só o comprovante.
    document.body.classList.toggle("imprimindo-comprovante", !!comprovante);
    return () => document.body.classList.remove("imprimindo-comprovante");
  }, [comprovante]);

  useEffect(() => {
    setPage(1);
    setSel([]);
    carregar(1).catch(() => setErro("Falha ao carregar fila."));
    carregarOpcoes().catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filtro]);

  useEffect(() => {
    tfdPacientes("").then((r) => setPacientesLocais(pagData<Paciente>(r))).catch(() => {});
  }, []);

  useEffect(() => {
    const rid = Number(sp.get("registro") || sp.get("id"));
    const sq = sp.get("q");
    if (sq && !q) {
      setQ(sq);
      setFiltro("");
    }
    if (!rid || detalhe) return;
    const found = lista.find((x) => x.id === rid);
    if (found) {
      setDetalhe(found);
    } else {
      tfdExameDetalhe(rid).then((item) => {
        if (item) setDetalhe(item);
      }).catch(() => {});
    }
  }, [sp, lista, detalhe, q]);

  // Busca da fila ao vivo: ao parar de digitar (600ms), recarrega já filtrado
  // pelo termo — sem precisar de Enter/botão (que seguem funcionando).
  // O intervalo maior evita disparar uma varredura da fila a cada tecla.
  useEffect(() => {
    const t = setTimeout(() => setQDebounce(q), 600);
    return () => clearTimeout(t);
  }, [q]);

  useEffect(() => {
    // A montagem inicial já carrega pelo efeito de ``filtro`` acima.
    if (qBuscaMontadaRef.current) {
      qBuscaMontadaRef.current = false;
      return;
    }
    // Com 1 ou 2 letras a busca traria quase a fila inteira; espera o usuário
    // digitar mais (Enter e o botão de busca continuam valendo para qualquer
    // termo, inclusive número de pedido curto).
    const termo = qDebounce.trim();
    if (termo.length > 0 && termo.length < 3) return;
    // A seleção em lote é preservada entre buscas: o usuário pode buscar um
    // paciente, selecionar, buscar outro e seguir marcando. Só é limpa ao
    // aplicar o lote, pelo botão Limpar ou ao trocar de escopo (status/meus).
    setPage(1);
    carregar(1).catch(() => setErro("Falha ao carregar fila."));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qDebounce]);

  useEffect(() => {
    const t = setTimeout(() => setBuscaDebounce(buscaPac), 250);
    return () => clearTimeout(t);
  }, [buscaPac]);

  useEffect(() => {
    const cod = form.codigo_procedimento || sigtapDe(form.exame);
    if (!cod || !modal) {
      setValCbo(null);
      return;
    }
    const t = setTimeout(() => {
      const nomeMed =
        form.medico_id === GENERICO_UNIDADE
          ? "Médico da Unidade / Responsável Técnico"
          : medicos.find((m) => m.id === Number(form.medico_id))?.nome || undefined;
      validarCboProcedimento({
        codigo_procedimento: cod,
        medico_id: form.medico_id && form.medico_id !== GENERICO_UNIDADE ? Number(form.medico_id) : undefined,
        medico_nome: nomeMed,
        tipo_fila: form.tipo_fila || undefined,
      })
        .then(setValCbo)
        .catch(() => setValCbo(null));
    }, 250);
    return () => clearTimeout(t);
  }, [form.codigo_procedimento, form.exame, form.medico_id, form.tipo_fila, modal]);

  useEffect(() => {
    if (!buscaDebounce || buscaDebounce.trim().length < 1) {
      setPacientesPec([]);
      setErroBuscaPac("");
      return;
    }
    let vivo = true;
    setBuscando(true);
    setErroBuscaPac("");
    const termo = buscaDebounce.trim();

    Promise.allSettled([
      tfdBuscarPacientesPec(termo),
      tfdPacientes(termo, 1, 50),
    ])
      .then(([resPec, resLocais]) => {
        if (!vivo) return;
        const combinados: PacientePec[] = [];
        const idsVistos = new Set<number>();

        if (resLocais.status === "fulfilled") {
          const locais = pagData<Paciente>(resLocais.value);
          setPacientesLocais(locais);
          for (const l of locais) {
            if (l.id && !idsVistos.has(l.id)) {
              idsVistos.add(l.id);
              combinados.push({
                id: l.id,
                origem: "local",
                nome: l.nome,
                cns: l.cns || "",
                cpf: l.cpf || "",
                prontuario: "",
                nascimento: l.nascimento || null,
                situacao_cadastral: l.situacao_cadastral || "ativo",
                motivo_situacao: l.motivo_situacao || "",
              });
            }
          }
        }

        if (resPec.status === "fulfilled" && resPec.value?.resultados) {
          for (const p of resPec.value.resultados) {
            if (p.id && idsVistos.has(p.id)) continue;
            if (p.id) idsVistos.add(p.id);
            combinados.push(p);
          }
        }

        if (resLocais.status === "rejected" && resPec.status === "rejected") {
          setErroBuscaPac(msgErro(resLocais.reason ?? resPec.reason, "Falha ao buscar pacientes."));
        }

        setPacientesPec(combinados);
      })
      .finally(() => {
        if (vivo) setBuscando(false);
      });

    return () => {
      vivo = false;
    };
  }, [buscaDebounce]);

  // CBO SIGTAP do procedimento selecionado (informativo para o agendamento).
  useEffect(() => {
    if (!modal) return;
    const cod = (form.codigo_procedimento || sigtapDe(form.exame) || "").replace(/\D/g, "");
    if (!cod) { setCbos([]); return; }
    let vivo = true;
    sigtapCbos(cod).then((r) => vivo && setCbos(r)).catch(() => vivo && setCbos([]));
    return () => { vivo = false; };
  }, [modal, form.codigo_procedimento, form.exame]);

  function aplicarFiltros(e?: React.FormEvent) {
    e?.preventDefault();
    setErro("");
    setPage(1);
    carregar(1).catch(() => setErro("Falha ao carregar fila."));
  }

  function escolherExame(c: CatalogoProc) {
    setForm((f) => ({
      ...f,
      exame: c.exame,
      especialidade: c.especialidade || c.nome_especialidade || f.especialidade,
      tipo_fila: c.tipo_fila || f.tipo_fila,
      codigo_procedimento: c.codigo_procedimento || sigtapDe(c.exame) || f.codigo_procedimento,
      codigo_especialidade: c.codigo_especialidade || f.codigo_especialidade,
      nome_especialidade: c.nome_especialidade || c.especialidade || f.nome_especialidade,
      codigo_curto: c.codigo_curto || f.codigo_curto,
    }));
    setBuscaExame("");
    setExameFoco(false);
  }

  // Mesmo comportamento da tela de nova solicitação: trocar o Tipo de Serviço
  // limpa um procedimento incompatível e aplica especialidade/CBO padrão.
  function aoMudarTipoServico(novo: string) {
    setForm((f) => {
      const compativel =
        !f.exame ||
        matchTipoFila(f.tipo_fila, f.codigo_curto, novo, tiposCadastrados, f.codigo_procedimento);
      const tf = tiposCadastrados.find(
        (t) => removerAcentos((t.nome || "").trim().toUpperCase()) === removerAcentos(novo.trim().toUpperCase()),
      );
      return {
        ...f,
        tipo_fila: novo,
        ...(compativel
          ? {}
          : {
              exame: "",
              codigo_curto: "",
              codigo_procedimento: "",
              nome_especialidade: "",
              codigo_especialidade: "",
            }),
        ...(tf?.especialidade_padrao
          ? { nome_especialidade: tf.especialidade_padrao, especialidade: tf.especialidade_padrao }
          : {}),
        ...(tf?.cbo_padrao ? { codigo_especialidade: tf.cbo_padrao } : {}),
      };
    });
    setBuscaExame("");
    setExameFoco(false);
  }
  function paraCombo(lista: OpcaoFiltro[]): ComboOption[] {
    return (lista ?? []).map((o) => ({
      value: o.value,
      label: o.label,
      keywords: `${o.value} ${o.label}`,
    }));
  }
  const opcoesTipo = useMemo<ComboOption[]>(() => {
    const mapa = new Map<string, ComboOption>();
    const contagensPorNome = new Map<string, OpcaoFiltro>();
    for (const o of opTipos) {
      const k = removerAcentos((o.value || "").trim().toUpperCase());
      if (k) contagensPorNome.set(k, o);
    }
    // Tipos permitidos ao usuário: os bloqueados pela allowlist de filas
    // (restringir_tipos_fila_tfd) não devem nem aparecer na busca/lançamento.
    const permitidoPorNome = new Map<string, boolean>();
    for (const tf of tiposCadastrados) {
      const nome = (tf.nome || "").trim();
      if (!nome) continue;
      const k = removerAcentos(nome.toUpperCase());
      permitidoPorNome.set(k, podeAcessarTipoFila(user, tf.id, "tfd"));
    }
    const restrito = Boolean(user && !user.is_superuser && user.restringir_tipos_fila_tfd);
    for (const tf of tiposCadastrados) {
      if (!tf.ativo) continue;
      const nome = (tf.nome || "").trim();
      if (!nome) continue;
      if (!podeAcessarTipoFila(user, tf.id, "tfd")) continue;
      const k = removerAcentos(nome.toUpperCase());
      const contagem = contagensPorNome.get(k);
      mapa.set(k, {
        value: contagem?.value || nome,
        label:
          contagem?.label ||
          (tf.codigo &&
          removerAcentos(tf.codigo).trim().toUpperCase() !==
            removerAcentos(nome).trim().toUpperCase()
            ? `${tf.codigo} · ${nome}`
            : nome),
        keywords: `${tf.codigo || ""} ${nome} ${tf.sinonimos || ""}`.trim(),
      });
    }
    for (const o of opTipos) {
      const k = removerAcentos((o.value || "").trim().toUpperCase());
      if (!k || mapa.has(k)) continue;
      // Contagens antigas podem não estar em tiposCadastrados (fila legada).
      // Com restrição ativa, só exibe o que estiver explicitamente liberado.
      if (permitidoPorNome.get(k) === false) continue;
      if (restrito && !permitidoPorNome.has(k)) continue;
      mapa.set(k, {
        value: o.value,
        label: o.label,
        keywords: `${o.value} ${o.label}`,
      });
    }
    return Array.from(mapa.values());
  }, [opTipos, tiposCadastrados, user]);

  // O Combobox de Tipo de Serviço precisa exibir também tipos legados que não
  // estão na lista de contagens (ex.: pedido antigo com fila desativada).
  const opcoesTipoModal = useMemo<ComboOption[]>(() => {
    const disponiveis = opcoesTipo;
    const atual = (form.tipo_fila || "").trim();
    if (!atual) return disponiveis;
    const normalizado = removerAcentos(atual.toUpperCase());
    const existe = disponiveis.some(
      (o) => removerAcentos((o.value || "").trim().toUpperCase()) === normalizado,
    );
    return existe ? disponiveis : [{ value: atual, label: atual }, ...disponiveis];
  }, [opcoesTipo, form.tipo_fila]);
  const opcoesProc = useMemo(() => paraCombo(opProcs), [opProcs]);
  const opcoesCbo = useMemo(() => paraCombo(opCbos), [opCbos]);
  const opcoesEsp = useMemo(() => paraCombo(opEsps), [opEsps]);

  // Catálogo do procedimento no "Modificar em conjunto": busca no servidor
  // (mesma fonte do lançamento individual) conforme tipo de fila/termo.
  useEffect(() => {
    if (loteModal !== "editar") return;
    let ativo = true;
    setLoteProcBuscando(true);
    const timer = window.setTimeout(() => {
      tfdCatalogoExames(
        loteProcBusca.trim() || undefined,
        loteForm.tipo_fila.trim() || undefined,
      )
        .then((r) => {
          if (ativo) setLoteProcOpcoes(r || []);
        })
        .catch(() => {
          if (ativo) setLoteProcOpcoes([]);
        })
        .finally(() => {
          if (ativo) setLoteProcBuscando(false);
        });
    }, 250);
    return () => {
      ativo = false;
      window.clearTimeout(timer);
    };
  }, [loteModal, loteProcBusca, loteForm.tipo_fila]);

  const opcoesProcLote = useMemo<ComboOption[]>(() => {
    const mapa = new Map<string, ComboOption>();
    for (const c of loteProcOpcoes) {
      const cod = (c.codigo_procedimento || "").trim();
      const nome = (c.exame || c.nome_procedimento || "").trim();
      const chave = cod || nome;
      if (!chave || mapa.has(chave)) continue;
      mapa.set(chave, {
        value: chave,
        label: nome,
        keywords: `${cod} ${c.codigo_curto || ""} ${c.nome_especialidade || c.especialidade || ""}`.trim(),
      });
    }
    return Array.from(mapa.values());
  }, [loteProcOpcoes]);

  function escolherProcedimentoLote(chave: string) {
    const c =
      loteProcOpcoes.find((x) => (x.codigo_procedimento || "").trim() === chave) ||
      loteProcOpcoes.find((x) => (x.exame || x.nome_procedimento || "").trim() === chave);
    if (!c) {
      setLoteForm((f) => ({ ...f, codigo_procedimento: "", exame: "", especialidade: "", nome_especialidade: "" }));
      return;
    }
    setLoteForm((f) => ({
      ...f,
      exame: c.exame || c.nome_procedimento || "",
      codigo_procedimento: c.codigo_procedimento || sigtapDe(c.exame) || "",
      codigo_especialidade: c.codigo_especialidade || f.codigo_especialidade,
      nome_especialidade: c.nome_especialidade || c.especialidade || f.nome_especialidade,
      especialidade: c.especialidade || c.nome_especialidade || f.especialidade,
    }));
  }

  function limparProcedimentoLote() {
    setLoteForm((f) => ({ ...f, exame: "", codigo_procedimento: "" }));
    setLoteProcBusca("");
  }

  useEffect(() => {
    // Opções com contagem p/ Tipo / Procedimento / CBO ao abrir a tela + filas cadastradas no banco.
    carregarOpcoes("aguardando").catch(() => {});
    tfdTipos({ ativos: true, limit: 500 })
      .then((r) =>
        setTiposCadastrados(
          pagData<TipoFila>(r).filter(
            (t) =>
              t.ativo &&
              (t.tipo_fila || "").toUpperCase() !== "EXAME_LABORATORIAL" &&
              (t.tipo_fila || "").toUpperCase() !== "MARCACAO_DIRETA"
          )
        )
      )
      .catch(() => setTiposCadastrados([]));
    fetchMedicos({ somente_ativos: true })
      .then((m) => { setMedicos(m); setMedicosErro(""); })
      .catch(() => { setMedicos([]); setMedicosErro("Falha ao carregar profissionais. Confira o cadastro em Profissionais de Saúde."); });
    fetchUnidadesSaude().then(setUnidades).catch(() => {});
    tfdEspecialidades({ limit: 500, ativos: true })
      .then((r) => setListaEspecialidades(pagData<EspecialidadeCat>(r)))
      .catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    // Catálogo alimenta o autocomplete mesmo antes de abrir o modal.
    setCatLoading(true);
    tfdCatalogoExames()
      .then(setCatalogo)
      .catch(() => setCatalogo([]))
      .finally(() => setCatLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A nova solicitação consulta o servidor a cada termo digitado; o dialog de
  // edição herdou apenas o filtro local do catálogo inicialmente carregado.
  // Isso escondia procedimentos que ficavam fora das primeiras páginas do
  // catálogo (principalmente os da tabela SIGTAP). Aqui a busca segue o mesmo
  // fluxo da tela de nova solicitação.
  useEffect(() => {
    if (!modal) {
      setProcsDinamicos([]);
      setTermoDinamico("");
      setBuscandoProc(false);
      setErroCatalogo("");
      return;
    }
    const termo = buscaExame.trim();
    setProcsDinamicos([]);
    setTermoDinamico("");
    setErroCatalogo("");
    if (!termo) {
      setBuscandoProc(false);
      return;
    }
    let ativo = true;
    setBuscandoProc(true);
    const tipoBusca =
      form.tipo_fila && form.tipo_fila.trim().toUpperCase() !== "ELETIVO"
        ? form.tipo_fila
        : undefined;
    const timer = window.setTimeout(() => {
      tfdCatalogoExames(termo, tipoBusca)
        .then((res) => {
          if (!ativo) return;
          setProcsDinamicos(res || []);
          setTermoDinamico(removerAcentos(termo.toLowerCase()));
        })
        .catch((e: unknown) => {
          if (!ativo) return;
          setErroCatalogo(msgErro(e, "Erro ao pesquisar procedimentos no servidor."));
          setProcsDinamicos([]);
          setTermoDinamico("");
        })
        .finally(() => {
          if (ativo) setBuscandoProc(false);
        });
    }, 180);
    return () => {
      ativo = false;
      window.clearTimeout(timer);
    };
  }, [modal, buscaExame, form.tipo_fila]);

  const procsDoTipo = useMemo(() => {
    if (!form.tipo_fila?.trim()) return catalogo;
    const filtrados = catalogo.filter((c) => matchTipoFila(c.tipo_fila, c.codigo_curto, form.tipo_fila, tiposCadastrados, c.codigo_procedimento));
    return filtrados.length > 0 ? filtrados : catalogo;
  }, [catalogo, form.tipo_fila, tiposCadastrados]);

  // Mescla o catálogo local (resposta imediata) com os resultados da consulta
  // ao servidor (SIGTAP e procedimentos fora da primeira página).
  const opcoesFiltradas = useMemo(() => {
    let list = procsDoTipo;
    const cboUsuario = user?.medico_cbo_codigo || user?.perfil_profissional?.cbo || "";
    const filaModal = (form.tipo_fila || "").trim();
    const filaSelecionada = filaModal && filaModal.toUpperCase() !== "ELETIVO" ? filaModal : "";
    if (user?.restringe_ultrassom) {
      list = list.filter((c) => {
        const filaCandidata = filaSelecionada || c.tipo_fila || "";
        const liberadoNaFila = cboLiberadoPorFila(tiposCadastrados, filaCandidata, cboUsuario);
        return !bloqueadoParaEnfermagem(
          true,
          c.exame || c.nome_procedimento,
          c.codigo_procedimento,
          c.tipo_fila,
          liberadoNaFila,
        );
      });
    }
    const t = buscaExame.trim().toLowerCase();
    const tSemAcento = removerAcentos(t);
    const locais = t
      ? list.filter((c) => {
          const haystack = removerAcentos(
            `${c.codigo_curto || ""} ${c.codigo_procedimento || ""} ${c.exame} ${c.nome_procedimento || ""} ${c.descricao_sigtap || ""} ${c.especialidade || ""} ${c.nome_especialidade || ""} ${c.instrumento || ""} ${nomeLimpo(c.exame)}`.toLowerCase()
          );
          return haystack.includes(tSemAcento);
        })
      : list;

    const mapa = new Map<string, CatalogoProc>();
    // Resultados remotos só entram se corresponderem ao termo atual (evita
    // mostrar sugestões de uma digitação anterior).
    if (t && termoDinamico === tSemAcento) {
      const remotos = user?.restringe_ultrassom
        ? procsDinamicos.filter((p) => {
            const filaCandidata = filaSelecionada || p.tipo_fila || "";
            const liberadoNaFila = cboLiberadoPorFila(tiposCadastrados, filaCandidata, cboUsuario);
            return !bloqueadoParaEnfermagem(
              true,
              p.exame || p.nome_procedimento,
              p.codigo_procedimento,
              p.tipo_fila,
              liberadoNaFila,
            );
          })
        : procsDinamicos;
      for (const p of remotos) {
        const chave = p.codigo_procedimento || p.exame || p.nome_procedimento || "";
        if (chave) mapa.set(chave, p);
      }
    }
    for (const p of locais) {
      const chave = p.codigo_procedimento || p.exame || p.nome_procedimento || "";
      if (chave && !mapa.has(chave)) mapa.set(chave, p);
    }

    const resultado = Array.from(mapa.values());
    if (!t) resultado.sort((a, b) => nomeLimpo(a.exame).localeCompare(nomeLimpo(b.exame), "pt-BR"));
    else {
      resultado.sort((a, b) => {
        const nomeA = removerAcentos(nomeLimpo(a.exame)).toLowerCase();
        const nomeB = removerAcentos(nomeLimpo(b.exame)).toLowerCase();
        const codA = (a.codigo_procedimento || a.codigo_curto || "").toLowerCase();
        const codB = (b.codigo_procedimento || b.codigo_curto || "").toLowerCase();
        const comecaA = nomeA.startsWith(tSemAcento) || codA.startsWith(tSemAcento) ? 0 : 1;
        const comecaB = nomeB.startsWith(tSemAcento) || codB.startsWith(tSemAcento) ? 0 : 1;
        if (comecaA !== comecaB) return comecaA - comecaB;
        return nomeA.localeCompare(nomeB, "pt-BR");
      });
    }
    return resultado.slice(0, 150);
  }, [buscaExame, procsDoTipo, procsDinamicos, termoDinamico, user?.restringe_ultrassom, user?.medico_cbo_codigo, user?.perfil_profissional?.cbo, form.tipo_fila, tiposCadastrados]);

  useEffect(() => {
    if (!modal) {
      setEspsCboModal([]);
      return;
    }
    const cod = (form.codigo_especialidade || "").replace(/\D/g, "");
    if (cod.length < 4) {
      setEspsCboModal([]);
      return;
    }
    const controller = new AbortController();
    const t = setTimeout(() => {
      tfdCboEspecialidades(cod, controller.signal)
        .then((res) => {
          if (!controller.signal.aborted) setEspsCboModal(res?.especialidades ?? []);
        })
        .catch(() => {
          if (!controller.signal.aborted) setEspsCboModal([]);
        });
    }, 350);
    return () => {
      clearTimeout(t);
      controller.abort();
    };
  }, [modal, form.codigo_especialidade]);

  const especialidadesDoTipo = useMemo(() => {
    const mapa = new Map<string, { nome: string; cbo: string }>();
    const nomesVistos = new Set<string>();
    const ehTudoMaiusculo = (s: string) => s.length > 3 && s === s.toUpperCase() && s !== s.toLowerCase();
    const nomesDistintos = new Set(
      listaEspecialidades
        .filter((e) => e.tipo_profissional_distinto)
        .map((e) => removerAcentos(e.nome || "").toLowerCase()),
    );
    const adicionar = (nomeRaw?: string | null, cboRaw?: string | null, distinto?: boolean) => {
      const nome = (nomeRaw || "").trim();
      if (!nome) return;
      const nomeNorm = removerAcentos(nome).toLowerCase();
      const cboLimpo = (cboRaw || "").replace(/\D/g, "");
      // Profissional distinto com o mesmo CBO (ex.: Neuropediatra 225112)
      // mantém opção própria; deduplicar só pelo CBO apagava o Neuropediatra.
      const ehDistinto = Boolean(distinto) || nomesDistintos.has(nomeNorm);
      const chave = ehDistinto || !cboLimpo ? `TXT:${nomeNorm}` : `CBO:${cboLimpo}`;
      const atual = mapa.get(chave);
      if (atual) {
        if (ehTudoMaiusculo(atual.nome) && !ehTudoMaiusculo(nome)) {
          atual.nome = nome;
        }
        return;
      }
      if (nomesVistos.has(nomeNorm)) return;
      nomesVistos.add(nomeNorm);
      mapa.set(chave, { nome, cbo: cboLimpo });
    };
    for (const e of listaEspecialidades) {
      adicionar(e.nome, e.codigo_cbo, Boolean(e.tipo_profissional_distinto));
    }
    for (const p of procsDoTipo) {
      adicionar(p.nome_especialidade || p.especialidade, p.codigo_especialidade);
    }
    for (const ec of espsCboModal) {
      adicionar(ec.nome, ec.codigo_cbo);
    }
    const todas = Array.from(mapa.values()).sort((a, b) => a.nome.localeCompare(b.nome, "pt-BR"));
    const cboModal = (form.codigo_especialidade || "").replace(/\D/g, "");
    if (cboModal.length >= 4) {
      const nomesAutorizadosCbo = new Set(espsCboModal.map((x) => x.nome.toLowerCase()));
      const filtradas = todas.filter((item) => {
        const ic = (item.cbo || "").replace(/\D/g, "");
        if (ic && (ic === cboModal || (cboModal.length >= 4 && ic.startsWith(cboModal.slice(0, 4))))) {
          return true;
        }
        return nomesAutorizadosCbo.has(item.nome.toLowerCase());
      });
      if (filtradas.length > 0) return filtradas;
    }
    return todas;
  }, [procsDoTipo, listaEspecialidades, espsCboModal, form.codigo_especialidade]);

  function abrirModal(id?: number) {
    setErro("");
    setExameFoco(false);
    // Pré-carrega catálogo p/ dropdown abrir imediato no clique.
    tfdCatalogoExames().then(setCatalogo).catch(() => {});
    if (id) {
      const e = lista.find((x) => x.id === id);
      if (e) {
        const procCod = e.codigo_procedimento ?? sigtapDe(e.exame);
        const siglaCat = catalogo.find((c) => (c.codigo_procedimento || "") === procCod)?.codigo_curto ?? "";
        setEditId(e.id);
        setForm({
          paciente_id: String(e.paciente_id),
          exame: e.exame,
          codigo_curto: siglaCat,
          justificativa: e.justificativa ?? "",
          numero_pedido: e.numero_pedido ?? "",
          especialidade: e.especialidade,
          tipo_fila: e.tipo_fila ?? "",
          codigo_procedimento: e.codigo_procedimento ?? sigtapDe(e.exame),
          codigo_especialidade: e.codigo_especialidade ?? "",
          nome_especialidade: e.nome_especialidade ?? e.especialidade ?? "",
          cid_codigo: e.cid_codigo ?? "",
          cid_descricao: e.cid_descricao ?? "",
          prioridade: e.prioridade,
          justificativa_prioridade: e.justificativa_prioridade ?? "",
          status: e.status,
          data_pedido: (e.data_pedido || "").slice(0, 10),
          data_agendada: (e.data_agendada || "").slice(0, 10),
          hora_agendada: e.hora_agendada ?? "",
          medico_id: e.medico_id ? String(e.medico_id) : "",
          medico_nome: !e.medico_id && e.medico_nome ? e.medico_nome : "",
          unidade_saude_id: e.unidade_saude_id ? String(e.unidade_saude_id) : "",
          destino: e.destino,
          observacoes: e.observacoes,
        });
        setBuscaPac(e.paciente_nome);
        setPacienteSelecionado({
          id: e.paciente_id,
          nome: e.paciente_nome,
          cpf: "",
          cns: "",
        } as any);
        setBuscaExame("");
        // Edição com agendamento existente abre a seção expandida.
        setMostrarAgendamento(!!(e.data_agendada || e.medico_id || e.unidade_saude_id || e.hora_agendada));
      }
    } else {
      setEditId(null);
      const unidDefault = user?.unidade_saude_id ? String(user.unidade_saude_id) : "";
      setForm(novoForm(unidDefault));
      setBuscaPac("");
      setPacienteSelecionado(null);
      setBuscaExame("");
      setMostrarAgendamento(false);
    }
    tfdPacientes("", 1, 100).then((r) => setPacientesLocais(pagData<Paciente>(r))).catch(() => {});
    setModal(true);
  }

  function fecharModal() {
    setModal(false);
    setEditId(null);
    const unidDefault = user?.unidade_saude_id ? String(user.unidade_saude_id) : "";
    setForm(novoForm(unidDefault));
    setBuscaPac("");
    setBuscaDebounce("");
    setPacienteSelecionado(null);
    setPacientesPec([]);
    setBuscaExame("");
    setExameFoco(false);
    setMostrarAgendamento(false);
    setValCbo(null);
    setBuscaCidModal("");
    setCidsModal([]);
    setErro("");
    setModalConfirmacaoLancamento(false);
  }

  function erroPacienteInaptoLancamento(): string | null {
    const pidN = Number(form.paciente_id);
    const pacSel: any =
      pacienteSelecionado && Number((pacienteSelecionado as any).id) === pidN
        ? pacienteSelecionado
        : pacientesLocais.find((p) => p.id === pidN);
    const sit = normalizarSituacao(pacSel?.situacao_cadastral);
    if (sit !== "obito" && sit !== "mudanca_municipio" && sit !== "inativo") return null;
    const rot = sit === "obito" ? "em óbito" : sit === "mudanca_municipio" ? "com mudança de município" : "inativo";
    return (
      `Não é possível lançar pedido para este paciente: cadastro ${rot}` +
      `${(pacSel?.motivo_situacao || "").trim() ? ` — ${(pacSel.motivo_situacao || "").trim()}` : ""}. ` +
      `Regularize/reative o cadastro do paciente antes de lançar.`
    );
  }

  function iniciarSalvar() {
    setErro("");
    setOk("");
    if (!form.paciente_id || !form.exame.trim() || !form.data_pedido) {
      setErro("Paciente, exame e data do pedido são obrigatórios.");
      return;
    }
    if (!form.justificativa || form.justificativa.trim().length < 12) {
      setErro("A justificativa é obrigatória e deve ter pelo menos 12 caracteres.");
      return;
    }
    if (mostrarAgendamento && (!form.data_agendada || (!form.medico_id && !form.medico_nome.trim()) || !form.unidade_saude_id)) {
      setErro("Agendamento exige data agendada, profissional executante (selecionado ou digitado) e unidade de atendimento.");
      return;
    }
    const pid = Number(form.paciente_id);
    if (!Number.isInteger(pid) || pid <= 0) {
      setErro("Paciente inválido.");
      return;
    }
    const espChecagem = (form.nome_especialidade || form.especialidade || form.tipo_fila || "").trim();
    if (!espChecagem) {
      setErro("O campo 'Especialidade' é obrigatório para lançar o paciente na fila de exames.");
      return;
    }
    const original = editId ? lista.find((x) => x.id === editId) : undefined;
    if (retroativoBloqueado && ehRetroativa(form.data_pedido)) {
      setErro(RETRO_MSG);
      return;
    }
    const dataOriginal = (original?.data_agendada || "").slice(0, 10);
    const novoAgendamento = !!form.data_agendada && form.data_agendada !== dataOriginal;
    if (retroativoBloqueado && novoAgendamento && ehRetroativa(form.data_agendada)) {
      setErro(RETRO_MSG);
      return;
    }
    if (novoAgendamento && ((!form.medico_id && !form.medico_nome.trim()) || !form.unidade_saude_id)) {
      setErro("Agendamento exige profissional executante e unidade de atendimento.");
      return;
    }

    if (!editId) {
      const msgInapto = erroPacienteInaptoLancamento();
      if (msgInapto) {
        setErro(msgInapto);
        return;
      }
      setModalConfirmacaoLancamento(true);
      return;
    }
    salvar();
  }

  async function salvar() {
    setErro("");
    setOk("");
    setModalConfirmacaoLancamento(false);
    if (!form.paciente_id || !form.exame.trim() || !form.data_pedido) {
      setErro("Paciente, exame e data do pedido são obrigatórios.");
      return;
    }
    if (!form.justificativa || form.justificativa.trim().length < 12) {
      setErro("A justificativa é obrigatória e deve ter pelo menos 12 caracteres.");
      return;
    }
    if (!editId) {
      const msgInaptoSalvar = erroPacienteInaptoLancamento();
      if (msgInaptoSalvar) {
        setErro(msgInaptoSalvar);
        return;
      }
    }
    // Agendamento expandido exige data + médico + unidade.
    if (mostrarAgendamento && (!form.data_agendada || (!form.medico_id && !form.medico_nome.trim()) || !form.unidade_saude_id)) {
      setErro("Agendamento exige data agendada, profissional executante (selecionado ou digitado) e unidade de atendimento.");
      return;
    }
    const pid = Number(form.paciente_id);
    if (!Number.isInteger(pid) || pid <= 0) {
      setErro("Paciente inválido.");
      return;
    }
    const espChecagem = (form.nome_especialidade || form.especialidade || form.tipo_fila || "").trim();
    if (!espChecagem) {
      setErro("O campo 'Especialidade' é obrigatório para lançar o paciente na fila de exames.");
      return;
    }
    const original = editId ? lista.find((x) => x.id === editId) : undefined;
    if (retroativoBloqueado && ehRetroativa(form.data_pedido)) {
      setErro(RETRO_MSG);
      return;
    }
    const dataOriginal = (original?.data_agendada || "").slice(0, 10);
    const novoAgendamento = !!form.data_agendada && form.data_agendada !== dataOriginal;
    if (retroativoBloqueado && novoAgendamento && ehRetroativa(form.data_agendada)) {
      setErro(RETRO_MSG);
      return;
    }
    if (novoAgendamento && ((!form.medico_id && !form.medico_nome.trim()) || !form.unidade_saude_id)) {
      setErro("Agendamento exige profissional executante e unidade de atendimento.");
      return;
    }
    // Exames complementares obrigatórios pendentes travam o agendamento.
    if (novoAgendamento && original && (original.obrigatorios_pendentes ?? 0) > 0) {
      const nomes = (original.obrigatorios_pendentes_nomes || []).join("; ");
      setErro(
        `Agendamento bloqueado: ${original.obrigatorios_pendentes} exame(s) complementar(es) obrigatório(s) ainda não concluído(s)${nomes ? `: ${nomes}` : ""}. Marque como realizado ou ignorado na seção 7 para liberar.`
      );
      return;
    }
    setSalvando(true);
    // Compat legado: especialidade espelha tipo_fila / nome especialidade.
    const espFinal = (form.nome_especialidade || form.especialidade || form.tipo_fila || "").trim();
    const tipoFinal = (form.tipo_fila || form.especialidade || "").trim().toUpperCase();
    const nomeMedLivre = form.medico_nome.trim();
    const midFinal = nomeMedLivre
      ? null
      : form.medico_id === GENERICO_UNIDADE
      ? (medGenerico?.id ?? null)
      : form.medico_id
      ? Number(form.medico_id)
      : null;
    // `codigo_curto` do formulário é a sigla do procedimento (ex.: MAMO/USG-TV),
    // NÃO o identificador do pedido. Ele não deve ser enviado como
    // ExameFila.codigo_curto: o identificador é sempre numero_pedido.
    const { codigo_curto: _siglaProcedimento, ...formSemSigla } = form;
    const payload: Record<string, unknown> = {
      ...formSemSigla,
      exame: form.exame.trim(),
      especialidade: espFinal || tipoFinal,
      tipo_fila: tipoFinal,
      codigo_procedimento: (form.codigo_procedimento || sigtapDe(form.exame) || "").trim(),
      codigo_especialidade: (form.codigo_especialidade || "").replace(/\D/g, "").slice(0, 6),
      nome_especialidade: espFinal,
      numero_pedido: form.numero_pedido.trim().toUpperCase(),
      justificativa: form.justificativa.trim(),
      paciente_id: pid,
      data_agendada: form.data_agendada || null,
      hora_agendada: form.hora_agendada || "",
      medico_id: midFinal,
      medico_nome: nomeMedLivre,
      unidade_saude_id: form.unidade_saude_id ? Number(form.unidade_saude_id) : null,
      justificativa_prioridade: form.justificativa_prioridade.trim(),
    };
    if (form.data_agendada) payload.status = "agendado";
    try {
      let salvo: Exame;
      if (editId) {
        salvo = await tfdAtualizarExame(editId, payload);
        setOk("Exame atualizado.");
      } else {
        salvo = await tfdCriarExame(payload);
        setOk("Exame inserido na fila.");
      }
      fecharModal();
      setComprovante(salvo);
      await carregar();
      carregarOpcoes().catch(() => {});
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Erro ao salvar.";
      setErro(msg);
    } finally {
      setSalvando(false);
    }
  }

  async function excluir(valor: JustificativaCancelamentoValor) {
    if (!removerAlvo) return;
    setRemovendo(true);
    try {
      await tfdExcluirExame(removerAlvo.id, comporJustificativaCancelamento(valor));
      setOk("Removido da fila (registro preservado na linha do tempo).");
      setRemoverAlvo(null);
      setSel((ids) => ids.filter((x) => x !== removerAlvo.id));
      await carregar();
      carregarOpcoes().catch(() => {});
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Erro ao remover.";
      setErro(msg);
    } finally {
      setRemovendo(false);
    }
  }

  async function reativar(id: number) {
    if (!window.confirm("Reativar este pedido cancelado e devolvê-lo à fila de espera?")) return;
    try {
      await tfdReativarExame(id);
      setOk("Pedido reativado e devolvido à fila de espera.");
      await carregar();
      carregarOpcoes().catch(() => {});
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Erro ao reativar.";
      setErro(msg);
    }
  }

  async function regenerar(id: number) {
    try {
      const e = await tfdRegenerarTokenExame(id);
      setOk("Link de acompanhamento renovado.");
      setComprovante(e);
      await carregar();
    } catch {
      setErro("Erro ao renovar link.");
    }
  }

  function linkAcompanhar(e: Exame): string {
    return `${baseAcompanhar()}/acompanhar/${encodeURIComponent(e.public_token ?? "")}`;
  }

  function copiar(link: string) {
    const done = () => {
      setToast("Link copiado com sucesso!");
      setOk("Link copiado.");
    };
    const fallback = () => {
      try {
        const ta = document.createElement("textarea");
        ta.value = link;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        const okCopy = document.execCommand("copy");
        document.body.removeChild(ta);
        if (okCopy) done();
        else setErro("Não foi possível copiar.");
      } catch {
        setErro("Não foi possível copiar.");
      }
    };
    try {
      if (navigator.clipboard?.writeText) {
        navigator.clipboard.writeText(link).then(done, fallback);
      } else {
        fallback();
      }
    } catch {
      fallback();
    }
  }

  const selecionadosBloqueadosObrigatorios = lista.filter(
    (x) => sel.includes(x.id) && (x.obrigatorios_pendentes ?? 0) > 0
  );
  const exameEmEdicao = editId ? lista.find((x) => x.id === editId) : undefined;
  const podeEditarPrio = !editId || podeAlterarPrioridade(exameEmEdicao?.medico_id);
  const prioAlterada = !!exameEmEdicao && form.prioridade !== exameEmEdicao.prioridade;

  const temFiltroFila = Boolean(tipoFila || proc || filtroCbo || espCbo);
  const badgeTotal = temFiltroFila && lista.length > 0 ? lista[0].total_fila ?? total : total;
  const prioCor: Record<string, string> = {
    rotina: "bg-sus-900/10 text-sus-900",
    urgente: "bg-red-100 text-red-700 border border-red-200",
  };

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 print:hidden">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-display text-lg font-bold text-sus-950">Fila de Procedimentos</h2>
          <span className="rounded-full bg-teal/10 px-2.5 py-0.5 text-xs font-semibold text-teal">
            {temFiltroFila
              ? `${total} no filtro · ${badgeTotal} na fila`
              : `${total} ${total === 1 ? "pedido na fila" : "pedidos na fila"}`}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <Button
            type="button"
            onClick={() => setModalLeituraQR(true)}
            className="border border-teal/40 bg-teal/5 text-teal hover:bg-teal/15 text-xs font-bold flex items-center gap-1.5 !h-9"
          >
            <QrCode className="h-4 w-4" /> Leitura Rápida QR
          </Button>
          <Button
            type="button"
            onClick={() => setModalInelegiveisAberto(true)}
            className="border border-rose-300 bg-rose-50 text-rose-800 hover:bg-rose-100 text-xs font-bold flex items-center gap-1.5 !h-9 shadow-xs"
            title="Analisar e dar baixa em pedidos ligados a pacientes com óbito ou mudança"
          >
            <UserX className="h-4 w-4 text-rose-600" />
            <span>Casos Inelegíveis (Óbito/Mudança)</span>
          </Button>
          <Link to="/tfd/solicitacoes/nova?modo=lote">
            <Button
              type="button"
              className="border border-teal/40 bg-teal/5 text-teal hover:bg-teal/15 text-xs font-bold flex items-center gap-1.5 !h-9 shadow-xs"
              title="Lançamento múltiplo de pacientes em lote"
            >
              <Layers className="h-4 w-4" /> Lançamento em Lote
            </Button>
          </Link>
          <Link to="/tfd/solicitacoes/nova">
            <Button className="bg-teal text-white hover:brightness-110 text-xs shadow-xs font-bold flex items-center gap-1.5 !h-9">
              <Plus className="h-4 w-4" /> Nova Solicitação
            </Button>
          </Link>
        </div>
      </div>
      {erro && !modal && !comprovante && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-red-50 px-4 py-2.5 text-sm text-red-700 print:hidden">
          <span>{erro}</span>
          <button
            type="button"
            onClick={() => carregar(page)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-red-100 px-3 py-1 text-xs font-bold text-red-800 hover:bg-red-200"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Tentar novamente
          </button>
        </div>
      )}
      {ok && <p className="mb-3 rounded-xl bg-teal/10 px-3 py-2 text-sm text-teal print:hidden">{ok}</p>}
      {toast && (
        <div className="fixed bottom-6 left-1/2 z-[60] -translate-x-1/2 print:hidden">
          <p className="flex items-center gap-2 rounded-xl bg-sus-950 px-4 py-3 text-sm font-semibold text-white shadow-lg">
            <CheckCircle2 className="h-4 w-4 text-teal" /> {toast}
          </p>
        </div>
      )}

      <Card className="mb-4 p-4 print:hidden">
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-3">
            <div>
              <h3 className="font-display text-sm font-bold text-sus-950">Filtros rápidos</h3>
              <p className="text-xs text-ink/55">Busque imediatamente ou refine a lista por status, prioridade e categoria.</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {isMedico && (
                <button
                  type="button"
                  onClick={() => { const v = !soMeus; setSoMeus(v); setPage(1); setSel([]); setErro(""); carregar(1, { meus: v }).catch(() => setErro("Falha ao carregar fila.")); }}
                  title="Mostrar apenas solicitações vinculadas ao seu cadastro de profissional"
                  className={`inline-flex min-h-[38px] items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-bold transition ${soMeus ? "border-teal bg-teal text-white" : "border-sus-900/10 bg-white text-sus-900 hover:bg-sus-900/5"}`}
                >
                  Meus encaminhamentos
                </button>
              )}
              <button
                type="button"
                onClick={() => setFiltrosAvancados((v) => !v)}
                className="inline-flex min-h-[38px] items-center gap-1.5 rounded-xl border border-sus-900/10 bg-white px-3.5 py-1.5 text-xs font-bold text-sus-900 hover:bg-sus-900/5"
              >
                <Search className="h-4 w-4" /> {filtrosAvancados ? "Ocultar avançados" : "Filtros avançados"}
              </button>
            </div>
          </div>

          <form onSubmit={aplicarFiltros} className="space-y-3">
            <div className="relative">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/40" />
              <Input
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Buscar por nome, CNS, CPF, nascimento (DD/MM/AAAA) ou código do procedimento"
                className="pl-10"
              />
            </div>

            {/* 3 por linha: campos largos p/ ler o texto completo (status/CBO/especialidade/procedimento) sem corte */}
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <div>
                <Label>Status</Label>
                <Select value={filtro} onChange={(e) => setFiltro(e.target.value)}>
                  <option value="">Todos</option>
                  <option value="fora_da_fila">✓ Já saíram da fila (Agendados / Realizados / Cancelados)</option>
                  {STATUS.map((s) => (
                    <option key={s} value={s}>
                      {s === "aguardando" ? "Na Fila (Aguardando)" : s.charAt(0).toUpperCase() + s.slice(1)}
                    </option>
                  ))}
                </Select>
              </div>
              <div>
                <Label>Prioridade</Label>
                <Select value={prio} onChange={(e) => setPrio(e.target.value)}>
                  <option value="">Todas</option>
                  {PRIOS.map((p) => <option key={p} value={p}>{PRIO_ROTULO[p]}</option>)}
                </Select>
              </div>
              <div>
                <Label>Tipo de fila</Label>
                <Combobox
                  value={tipoFila}
                  onChange={(v) => {
                    setTipoFila(v);
                    setPage(1);
                    setErro("");
                    carregar(1, { tipo: v }).catch(() => setErro("Falha ao carregar fila."));
                  }}
                  options={opcoesTipo}
                  placeholder="Todos os tipos de fila"
                  emptyText="Nenhum tipo encontrado"
                  searchPlaceholder="Buscar tipo de fila…"
                />
              </div>
              <div>
                <Label>CBO</Label>
                <Combobox
                  value={filtroCbo}
                  onChange={(v) => {
                    setFiltroCbo(v);
                    setEspCbo("");
                    setPage(1);
                    setErro("");
                    carregar(1, { cbo: v, esp: "" }).catch(() => setErro("Falha ao carregar fila."));
                  }}
                  options={opcoesCbo}
                  placeholder="Todos os CBOs"
                  emptyText="Nenhum CBO encontrado"
                  searchPlaceholder="Buscar código ou ocupação CBO…"
                />
              </div>
              <div>
                <Label>
                  Especialidade {filtroCbo ? <span className="text-[10px] font-normal text-teal">(do CBO)</span> : ""}
                </Label>
                <Combobox
                  value={espCbo}
                  onChange={(v) => {
                    setEspCbo(v);
                    setPage(1);
                    setErro("");
                    if (v && modoVisualizacao === "tipo") {
                      setModoVisualizacao("especialidade");
                    }
                    carregar(1, { esp: v }).catch(() => setErro("Falha ao carregar fila."));
                  }}
                  options={opcoesEsp}
                  placeholder={filtroCbo ? "Especialidades deste CBO" : "Todas as especialidades"}
                  emptyText="Nenhuma especialidade encontrada"
                  searchPlaceholder="Buscar especialidade…"
                />
              </div>
              <div>
                <Label>Procedimento</Label>
                <Combobox
                  value={proc}
                  onChange={(v) => {
                    setProc(v);
                    setPage(1);
                    setErro("");
                    carregar(1, { proc: v }).catch(() => setErro("Falha ao carregar fila."));
                  }}
                  options={opcoesProc}
                  placeholder="Todos os procedimentos"
                  emptyText="Nenhum procedimento encontrado"
                  searchPlaceholder="Buscar código ou nome…"
                />
              </div>
            </div>

            {filtrosAvancados && (
              <div className="grid gap-3 rounded-2xl bg-sand/50 p-3 sm:grid-cols-2 md:grid-cols-4">
                <div>
                  <Label>Unidade de Saúde (PSF)</Label>
                  <Select
                    value={filtroUnidadeId}
                    onChange={(e) => setFiltroUnidadeId(e.target.value)}
                    className="!h-10 text-xs font-medium"
                  >
                    <option value="">Todas as unidades</option>
                    {unidades.map((u) => (
                      <option key={u.id} value={String(u.id)}>
                        {u.nome}
                      </option>
                    ))}
                  </Select>
                </div>
                <div>
                  <Label>Destino</Label>
                  <Input placeholder="Ex: Hospital ou Município" value={dest} onChange={(e) => setDest(e.target.value)} />
                </div>
                <div>
                  <Label>De</Label>
                  <Input type="date" value={de} onChange={(e) => setDe(e.target.value)} />
                </div>
                <div>
                  <Label>Até</Label>
                  <Input type="date" value={ate} onChange={(e) => setAte(e.target.value)} />
                </div>
                <div>
                  <Label>Idade Mínima (anos)</Label>
                  <Input
                    type="number"
                    min={0}
                    max={130}
                    placeholder="Ex: 60"
                    value={idadeMin}
                    onChange={(e) => setIdadeMin(e.target.value.replace(/\D/g, "").slice(0, 3))}
                  />
                </div>
                <div>
                  <Label>Idade Máxima (anos)</Label>
                  <Input
                    type="number"
                    min={0}
                    max={130}
                    placeholder="Ex: 120"
                    value={idadeMax}
                    onChange={(e) => setIdadeMax(e.target.value.replace(/\D/g, "").slice(0, 3))}
                  />
                </div>
                <div className="sm:col-span-2 md:col-span-2">
                  <Label>Buscar por Justificativa Clínica / Médica</Label>
                  <Input
                    placeholder="Pesquise por termos na justificativa médica (ex: dor pré-cordial, suspeita, neoplasia, urgência...)"
                    value={filtroJustificativa}
                    onChange={(e) => setFiltroJustificativa(e.target.value)}
                  />
                </div>
              </div>
            )}

            {/* Barra de Ferramentas / Controles Integrados da Fila */}
            <div className="mt-4 flex flex-col gap-3.5 border-t border-sus-900/10 pt-4 xl:flex-row xl:items-center xl:justify-between">
              {/* Controles de Ordenação e Visualização de Posição */}
              <div className="flex flex-wrap items-center gap-3">
                {/* Bloco 1: Ordenação da Fila */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold text-sus-900/70">Ordenação:</span>
                  <div className="inline-flex rounded-xl border border-sus-900/10 bg-sand/60 p-1">
                    <button
                      type="button"
                      onClick={() => { setOrdem("prioridade"); setPage(1); carregar(1, { ordenacao: "prioridade" }).catch(() => setErro("Falha ao carregar fila.")); }}
                      className={`rounded-lg px-3 py-1.5 text-xs font-bold transition ${ordem === "prioridade" ? "bg-sus-900 text-white shadow-xs" : "text-sus-900 hover:bg-sand"}`}
                      title="Prioriza pacientes com urgência médica seguidos por data de solicitação"
                    >Com prioridade</button>
                    <button
                      type="button"
                      onClick={() => { setOrdem("cronologica"); setPage(1); carregar(1, { ordenacao: "cronologica" }).catch(() => setErro("Falha ao carregar fila.")); }}
                      className={`rounded-lg px-3 py-1.5 text-xs font-bold transition ${ordem === "cronologica" ? "bg-sus-900 text-white shadow-xs" : "text-sus-900 hover:bg-sand"}`}
                      title="Ordena estritamente por tempo de espera / data de pedido"
                    >Cronológica</button>
                  </div>
                </div>

                <div className="hidden h-5 w-px bg-sus-900/15 md:block" />

                {/* Bloco 2: Modo de Exibição da Posição */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold text-sus-900/70">Posição:</span>
                  <div className="inline-flex rounded-xl border border-sus-900/10 bg-sand/60 p-1">
                    <button
                      type="button"
                      onClick={() => setModoVisualizacao("tipo")}
                      className={`rounded-lg px-2.5 py-1.5 text-xs font-bold transition ${modoVisualizacao === "tipo" ? "bg-sus-900 text-white shadow-xs" : "text-sus-900 hover:bg-sand"}`}
                      title="Exibe a posição geral em relação ao Tipo de Fila (ex: Consultas Especializadas)"
                    >Por Tipo</button>
                    <button
                      type="button"
                      onClick={() => setModoVisualizacao("especialidade")}
                      className={`rounded-lg px-2.5 py-1.5 text-xs font-bold transition ${modoVisualizacao === "especialidade" ? "bg-sus-900 text-white shadow-xs" : "text-sus-900 hover:bg-sand"}`}
                      title="Exibe a posição na Especialidade médica"
                    >Por Especialidade</button>
                    <button
                      type="button"
                      onClick={() => setModoVisualizacao("ambas")}
                      className={`rounded-lg px-2.5 py-1.5 text-xs font-bold transition ${modoVisualizacao === "ambas" ? "bg-sus-900 text-white shadow-xs" : "text-sus-900 hover:bg-sand"}`}
                      title="Exibe simultaneamente a posição Geral e na Especialidade"
                    >Ambas (Geral + Esp)</button>
                  </div>
                </div>
              </div>

              {/* Bloco 3: Ações de Filtragem e Exportação Excel */}
              <div className="flex flex-wrap items-center gap-2 sm:self-start xl:self-center">
                <Button type="submit" className="!px-4 !py-2 text-xs">
                  <Search className="h-3.5 w-3.5" /> Filtrar
                </Button>
                <button
                  type="button"
                  onClick={() => {
                    setQ("");
                    setPrio("");
                    setTipoFila("");
                    setProc("");
                    setFiltroCbo("");
                    setEspCbo("");
                    setDest("");
                    setFiltroUnidadeId("");
                    setDe("");
                    setAte("");
                    setIdadeMin("");
                    setIdadeMax("");
                    setFiltroJustificativa("");
                    setFiltro("aguardando");
                    setSoMeus(false);
                    setFiltrosAvancados(false);
                    setPage(1);
                    carregarOpcoes("aguardando", "", "").catch(() => {});
                    carregar(1, { tipo: "", proc: "", esp: "", cbo: "", idadeMin: "", idadeMax: "", justificativa: "" }).catch(() => {});
                  }}
                  className="rounded-xl px-3 py-2 text-xs font-semibold text-ink/70 hover:bg-sus-900/5 transition"
                >
                  Limpar
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setExportarApenasSel(sel.length > 0);
                    setExportModal(true);
                  }}
                  className="inline-flex min-h-[38px] items-center gap-1.5 rounded-xl border border-sus-900/15 bg-white px-3.5 py-1.5 text-xs font-bold text-sus-900 hover:bg-sus-900/5 transition shadow-xs"
                  title="Selecionar colunas e exportar a fila para arquivo Excel"
                >
                  <Download className="h-4 w-4 text-teal" /> Exportar Excel
                </button>
              </div>
            </div>
          </form>
        </div>
      </Card>
      <Card className="overflow-hidden print:hidden">
        {sel.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 border-b border-sus-900/10 bg-sus-900 px-4 py-2.5 text-sm text-white">
            <span className="font-semibold">{sel.length} selecionado(s)</span>
            <button onClick={() => setSel([])} className="rounded-lg px-2 py-1 text-xs text-white/70 hover:bg-white/10 hover:text-white">Limpar</button>
            <div className="ml-auto flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setExportarApenasSel(true);
                  setExportModal(true);
                }}
                className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-white/20 px-3 text-xs font-bold text-white hover:bg-white/30 transition shadow-xs"
                title="Exportar apenas os pacientes selecionados para planilha Excel"
              >
                <Download className="h-3.5 w-3.5" /> Exportar selecionados ({sel.length})
              </button>
              <button
                type="button"
                onClick={() => abrirLote("agendar")}
                className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-teal px-3 text-xs font-bold text-white shadow-xs hover:brightness-110 transition"
              >
                Agendar em lote
              </button>
              <button
                type="button"
                onClick={() => abrirLote("status")}
                className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-white/15 px-3 text-xs font-bold text-white shadow-xs hover:bg-white/25 transition"
              >
                Alterar status em lote
              </button>
              <button
                type="button"
                onClick={() => abrirLote("editar")}
                className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-white/15 px-3 text-xs font-bold text-white shadow-xs hover:bg-white/25 transition"
              >
                Modificar em conjunto
              </button>
            </div>
          </div>
        )}
        <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead><tr className="border-b border-sus-900/10 bg-sand text-xs uppercase text-sus-900/60">
            <th className="w-10 px-3 py-3">
              <input type="checkbox" checked={todosVisiveis} ref={(el) => { if (el) el.indeterminate = !todosVisiveis && algunsVisiveis; }} onChange={toggleTodos} aria-label="Selecionar todos visíveis" className="h-4 w-4 accent-teal" />
            </th>
            <th className={modoVisualizacao === "ambas" ? "min-w-[210px] px-4 py-3 whitespace-nowrap" : "w-40 px-4 py-3"}>
              {modoVisualizacao === "tipo"
                ? "Posição / Tipo"
                : modoVisualizacao === "especialidade"
                ? "Posição / Especialidade"
                : "Posições (Geral | Esp)"}
            </th>
            <th className="min-w-[220px] px-4 py-3">Paciente</th>
            <th className="w-28 px-4 py-3 whitespace-nowrap">Prioridade</th>
            <th className="min-w-[200px] px-4 py-3">Procedimento</th>
            {modoVisualizacao !== "tipo" && <th className="w-40 px-4 py-3">Cód. Procedimento</th>}
            <th className="w-36 px-4 py-3">Status</th>
            <th className="w-32 px-4 py-3 text-right">Ações</th>
          </tr></thead>
          <tbody>
            {carregando && (
              <tr>
                <td colSpan={modoVisualizacao === "tipo" ? 7 : 8} className="px-4 py-12 text-center text-ink/50">
                  <div className="flex flex-col items-center justify-center gap-2">
                    <RefreshCw className="h-6 w-6 animate-spin text-teal" />
                    <span className="text-xs font-medium">Carregando procedimentos da fila…</span>
                  </div>
                </td>
              </tr>
            )}
            {!carregando && lista.map((e) => (
              <tr key={e.id} className={`border-b border-sus-900/5 last:border-0 ${sel.includes(e.id) ? "bg-teal/5" : ""}`}>
                <td className="px-3 py-3">
                  <input type="checkbox" checked={sel.includes(e.id)} onChange={() => toggleUm(e.id)} aria-label={`Selecionar pedido ${e.id}`} className="h-4 w-4 accent-teal" />
                </td>
                <td className={`px-4 py-3 font-display ${modoVisualizacao === "ambas" ? "whitespace-nowrap" : ""}`}>
                  {modoVisualizacao === "tipo" && (
                    <div>
                      <span className="text-base font-extrabold text-teal">
                        {(e.posicao_tipo ?? e.posicao) ? `${e.posicao_tipo ?? e.posicao}º` : "—"}
                      </span>
                      {(e.total_tipo ?? e.total_fila) ? (
                        <span className="block text-[10px] font-normal text-ink/45">
                          de {e.total_tipo ?? e.total_fila} · {e.grupo_tipo || e.tipo_fila || "Geral"}
                        </span>
                      ) : null}
                    </div>
                  )}
                  {modoVisualizacao === "especialidade" && (
                    <div>
                      <span className="text-base font-extrabold text-sus-900">
                        {(e.posicao_especialidade ?? e.posicao) ? `${e.posicao_especialidade ?? e.posicao}º` : "—"}
                      </span>
                      {(e.total_especialidade ?? e.total_fila) ? (
                        <span className="block text-[10px] font-normal text-ink/45">
                          de {e.total_especialidade ?? e.total_fila} · {e.grupo_especialidade || e.nome_especialidade || e.especialidade || "Especialidade"}
                        </span>
                      ) : null}
                    </div>
                  )}
                  {modoVisualizacao === "ambas" && (
                    <div className="whitespace-nowrap">
                      <div className="flex items-center gap-1.5 text-xs font-bold whitespace-nowrap">
                        <span className="inline-flex items-center rounded-md bg-teal/15 px-2 py-0.5 text-teal whitespace-nowrap" title="Posição geral do serviço: por especialidade nas consultas especializadas; por tipo de serviço nos demais exames">
                          G: {(e.posicao_tipo ?? e.posicao) ? `${e.posicao_tipo ?? e.posicao}` : "—"}{e.total_tipo ? `/${e.total_tipo}` : ""}
                        </span>
                        <span className="inline-flex items-center rounded-md bg-sus-900/10 px-2 py-0.5 text-sus-900 whitespace-nowrap" title="Posição na fila específica (Especialidade ou Procedimento)">
                          Esp: {(e.posicao_especialidade ?? e.posicao) ? `${e.posicao_especialidade ?? e.posicao}` : "—"}{e.total_especialidade ? `/${e.total_especialidade}` : ""}
                        </span>
                      </div>
                      <p className="mt-0.5 block max-w-[210px] truncate text-[10px] font-normal text-ink/45" title={`${e.grupo_tipo || e.tipo_fila || "Tipo"} · ${e.grupo_especialidade || e.nome_especialidade || "Especialidade"}`}>
                        {e.grupo_tipo || e.tipo_fila || "Geral"} · {e.grupo_especialidade || e.nome_especialidade || e.especialidade || "Esp."}
                      </p>
                    </div>
                  )}
                </td>
                <td className="px-4 py-3">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-semibold text-sus-950">{e.paciente_nome}</span>
                    <span
                      className="inline-flex items-center rounded bg-sus-900/10 px-1.5 py-0.5 text-[11px] font-mono font-bold text-sus-900"
                      title="Identificador Único e Imutável do Pedido na Fila"
                    >
                      {e.numero_pedido || e.codigo_curto || `EX-${String(e.id).padStart(6, "0")}`}
                    </span>
                    {e.codigo_solicitacao_origem ? (
                      <span
                        className="inline-flex items-center rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-mono font-bold text-amber-900 border border-amber-200"
                        title="Número da solicitação no sistema anterior (Vivver) — buscável na fila"
                      >
                        Vivver {e.codigo_solicitacao_origem}
                      </span>
                    ) : null}
                    {e.paciente_obito_ou_mudanca && (
                      <span
                        className="inline-flex items-center gap-1 rounded bg-rose-100 text-rose-800 border border-rose-300 px-2 py-0.5 text-[11px] font-bold shadow-xs animate-pulse"
                        title={e.paciente_motivo_situacao ? `${e.alerta_situacao}: ${e.paciente_motivo_situacao}` : (e.alerta_situacao || "Paciente com pendência cadastral")}
                      >
                        <AlertTriangle className="h-3.5 w-3.5 text-rose-600 shrink-0" />
                        {e.alerta_situacao || "Óbito / Mudança"}
                      </span>
                    )}
                  </div>
                  {(e.paciente_endereco || e.paciente_bairro) && (
                    <div
                      className="mt-0.5 flex items-center gap-1 text-[11px] text-ink/70 truncate max-w-[340px]"
                      title={`${e.paciente_endereco || ""}${e.paciente_numero ? `, nº ${e.paciente_numero}` : ""}${e.paciente_complemento ? ` (${e.paciente_complemento})` : ""}${e.paciente_bairro ? ` · ${e.paciente_bairro}` : ""}${e.paciente_municipio ? ` - ${e.paciente_municipio}` : ""}`}
                    >
                      <MapPin className="h-3 w-3 shrink-0 text-teal" />
                      <span className="truncate">
                        {e.paciente_endereco ? `${e.paciente_endereco}${e.paciente_numero ? `, ${e.paciente_numero}` : ""}` : ""}
                        {e.paciente_bairro ? `${e.paciente_endereco ? " · " : ""}${e.paciente_bairro}` : ""}
                      </span>
                    </div>
                  )}
                  <div className="mt-1 flex flex-wrap items-center gap-1.5">
                    <span className="inline-flex items-center gap-1 rounded-md bg-amber-500/15 border border-amber-600/30 px-2 py-0.5 text-[11px] font-bold text-amber-950 shadow-xs" title="Data em que o paciente foi adicionado à fila de espera">
                      <Calendar className="h-3.5 w-3.5 text-amber-800 shrink-0" />
                      <span>Na fila desde: <strong className="font-black text-amber-950">{fmtData(e.data_pedido)}</strong></span>
                      {tempoEspera(e.data_pedido) ? <span className="font-semibold text-amber-900/80">({tempoEspera(e.data_pedido)})</span> : null}
                    </span>
                    {e.destino && <span className="text-[11px] text-ink/60 truncate max-w-[180px]" title={e.destino}>· {e.destino}</span>}
                    {(e.criado_por_nome || e.criado_por) && (
                      <span className="text-[11px] text-ink/65 truncate max-w-[200px]" title={`Inserido por: ${e.criado_por_nome || e.criado_por}`}>
                        · Por: <strong className="font-semibold text-sus-900">{e.criado_por_nome || e.criado_por}</strong>
                      </span>
                    )}
                  </div>
                </td>
                <td className="px-4 py-3 whitespace-nowrap">
                  <span className={`inline-flex items-center rounded-md px-2 py-0.5 text-xs font-bold leading-none ${prioCor[e.prioridade] ?? "bg-sand"}`}>
                    {PRIO_ROTULO[e.prioridade] ?? e.prioridade}
                  </span>
                </td>
                <td className="px-4 py-3">{nomeLimpo(e.exame)}</td>
                {modoVisualizacao !== "tipo" && (
                  <td className="px-4 py-3">
                    <span className="font-mono text-xs font-semibold text-sus-900">{e.codigo_procedimento || sigtapDe(e.exame) || "—"}</span>
                    <p className="text-xs text-ink/50">{e.nome_especialidade || e.especialidade || "—"}</p>
                  </td>
                )}
                <td className="px-4 py-3 text-xs">
                  {e.status}{e.data_agendada ? ` · ${fmtData(e.data_agendada)}` : ""}
                  {e.status === "cancelado" && e.motivo_cancelamento ? (
                    <p className="mt-0.5 max-w-[260px] truncate text-[11px] font-semibold text-red-700" title={e.motivo_cancelamento}>
                      Motivo: {e.motivo_cancelamento}
                    </p>
                  ) : null}
                  {e.status === "cancelado" && e.alerta_situacao ? (
                    <p className="mt-0.5 max-w-[260px] text-[11px] font-semibold text-red-700" title={e.paciente_motivo_situacao || e.alerta_situacao}>
                      Paciente: {e.alerta_situacao}
                      {e.paciente_motivo_situacao ? ` — ${e.paciente_motivo_situacao}` : ""}
                    </p>
                  ) : null}
                  {(e.obrigatorios_total ?? 0) > 0 && (e.obrigatorios_pendentes ?? 0) > 0 ? (
                    <p
                      className="mt-1 inline-flex max-w-[280px] items-center gap-1 rounded-md border border-amber-300 bg-amber-100 px-2 py-1 text-[11px] font-bold text-amber-950"
                      title={`Exames complementares obrigatórios pendentes: ${(e.obrigatorios_pendentes_nomes || []).join("; ") || "—"}. Marque como realizado ou ignorado ao abrir/editar o pedido para liberar o agendamento.`}
                    >
                      <AlertTriangle className="h-3 w-3 shrink-0" />
                      {e.obrigatorios_pendentes} exame(s) obrigatório(s) pendente(s) — não pode agendar
                    </p>
                  ) : (e.obrigatorios_total ?? 0) > 0 ? (
                    <p
                      className="mt-1 inline-flex items-center gap-1 rounded-md border border-emerald-300 bg-emerald-50 px-2 py-1 text-[11px] font-bold text-emerald-900"
                      title="Todos os exames complementares obrigatórios foram concluídos ou ignorados."
                    >
                      <CheckCircle2 className="h-3 w-3 shrink-0" />
                      Liberado p/ agendar (obrigatórios concluídos)
                    </p>
                  ) : null}
                </td>
                <td className="px-4 py-3"><div className="flex items-center justify-end gap-1">
                  <BotaoWhatsApp exameId={e.id} exame={e} variante="compacto" />
                  <button onClick={() => setDetalhe(e)} className="rounded-lg p-2 text-sus-900 hover:bg-sand" title="Detalhes"><Eye className="h-4 w-4" /></button>
                  {e.public_token && (
                    <button onClick={() => setComprovante(e)} className="rounded-lg p-2 text-teal hover:bg-teal/10" title="Comprovante / QR"><QrCode className="h-4 w-4" /></button>
                  )}
                  {e.status === "cancelado" ? (
                    <button onClick={() => reativar(e.id)} className="inline-flex items-center gap-1 rounded-lg p-2 text-emerald-700 hover:bg-emerald-50" title="Devolver à fila"><RotateCcw className="h-4 w-4" /><span className="text-xs font-bold">Devolver à fila</span></button>
                  ) : (
                    <button onClick={() => abrirModal(e.id)} className="rounded-lg p-2 text-sus-800 hover:bg-sus-100" title="Editar"><Pencil className="h-4 w-4" /></button>
                  )}
                  {podeCancelarPedido(user, e, ["tfd_exames", "tfd_agenda"], ["tfd_fila_lancamento"], ["aguardando", "pendente", "na_fila", ""]) && (
                    <button onClick={() => { setRemoverAlvo(e); setErro(""); }} className="rounded-lg p-2 text-red-600 hover:bg-red-50" title="Remover da fila"><Trash2 className="h-4 w-4" /></button>
                  )}
                </div></td>
              </tr>
            ))}
            {!carregando && lista.length === 0 && (
              <tr>
                <td colSpan={modoVisualizacao === "tipo" ? 7 : 8} className="px-4 py-12 text-center text-ink/50">
                  <p className="font-semibold text-sus-950">Nenhum procedimento encontrado</p>
                  <p className="mt-1 text-xs text-ink/40">
                    {filtro ? `Não há registros com o status "${filtro}".` : "Não há procedimentos cadastrados na fila."}
                  </p>
                  <button
                    type="button"
                    onClick={() => { setQ(""); setPrio(""); setTipoFila(""); setProc(""); setEspCbo(""); setDest(""); setDe(""); setAte(""); setFiltro(""); setSoMeus(false); setPage(1); carregar(1, { tipo: "", proc: "", esp: "" }).catch(() => {}); }}
                    className="mt-3 inline-flex items-center gap-1.5 rounded-xl border border-sus-900/15 bg-white px-3 py-1.5 text-xs font-bold text-sus-900 hover:bg-sand"
                  >
                    Exibir todos os registros
                  </button>
                </td>
              </tr>
            )}
          </tbody>
        </table>
        </div>
        <p className="bg-sand/50 px-4 py-2 text-[11px] text-ink/50">* Posição na fila específica: por tipo de fila p/ exames, por especialidade p/ consultas especializadas.{total > 0 ? ` ${total} registro(s) no filtro.` : ""}{sel.length > 0 ? ` ${sel.length} selecionado(s) no total.` : ""}</p>
        <Paginacao
          page={page}
          pages={pages}
          total={total}
          pageSize={pageSize}
          onPageSize={(sz) => {
            setPageSize(sz);
            setPage(1);
            carregar(1, { limit: sz }).catch(() => setErro("Falha ao carregar fila."));
          }}
          onPage={(p) => {
            setPage(p);
            carregar(p).catch(() => setErro("Falha ao carregar fila."));
          }}
        />
      </Card>

      {loteModal && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4 print:hidden" onClick={() => { setConfirmandoLote(false); setConfirmandoEdicaoLote(false); setLoteModal(null); }}>
          <div className="max-h-[90vh] w-full max-w-full sm:max-w-xl md:max-w-2xl overflow-y-auto rounded-2xl bg-white p-6 shadow-card" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <p className="font-display text-base font-bold text-sus-950">
                {loteModal === "agendar" ? `Agendar ${sel.length} pedido(s)` : loteModal === "status" ? `Alterar status de ${sel.length} pedido(s)` : `Modificar ${sel.length} pedido(s)`}
              </p>
              <button onClick={() => setLoteModal(null)} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar"><X className="h-4 w-4" /></button>
            </div>
            <div className="space-y-3">
              {loteModal === "agendar" && (
                <>
                  <div className="grid gap-3 md:grid-cols-2">
                    <div><Label>Data do agendamento *</Label><Input type="date" value={loteForm.data_agendada} min={retroativoBloqueado ? hojeISO() : undefined} onChange={(e) => setLoteForm({ ...loteForm, data_agendada: e.target.value })} /></div>
                    <div><Label>Hora</Label><Input type="time" value={loteForm.hora_agendada} onChange={(e) => setLoteForm({ ...loteForm, hora_agendada: e.target.value })} /></div>
                  </div>
                  <div>
                    <Label className="mb-1.5 flex items-center gap-1.5">
                      <Stethoscope className="h-3.5 w-3.5 text-teal" /> Profissional Executante *
                    </Label>
                    <Combobox
                      value={
                        medGenerico && String(loteForm.medico_id) === String(medGenerico.id)
                          ? GENERICO_UNIDADE
                          : loteForm.medico_id
                      }
                      onChange={(val) => {
                        if (val === GENERICO_UNIDADE) {
                          setLoteForm({ ...loteForm, medico_id: medGenerico ? String(medGenerico.id) : GENERICO_UNIDADE, medico_nome_livre: "" });
                        } else {
                          setLoteForm({ ...loteForm, medico_id: val, medico_nome_livre: "" });
                        }
                      }}
                      options={opcoesMedicos}
                      placeholder="Selecionar profissional executante…"
                      searchPlaceholder="Digite o nome, CRM, CBO ou especialidade…"
                      emptyText="Nenhum profissional encontrado"
                      showAll={false}
                    />
                    <Input
                      value={loteForm.medico_nome_livre}
                      onChange={(e) => setLoteForm({ ...loteForm, medico_nome_livre: e.target.value, medico_id: e.target.value.trim() ? "" : loteForm.medico_id })}
                      placeholder="Ou digite o nome do profissional executante (caso não exista no sistema)…"
                      className="mt-1.5 text-xs"
                      maxLength={150}
                    />
                  </div>
                  <div>
                    <Label className="mb-1.5 flex items-center gap-1.5">
                      <Building2 className="h-3.5 w-3.5 text-teal" /> PSF / Unidade de saúde
                    </Label>
                    <Combobox
                      value={loteForm.unidade_id}
                      onChange={(v) => setLoteForm({ ...loteForm, unidade_id: v })}
                      options={opcoesUnidades}
                      placeholder="Buscar unidade / PSF…"
                      searchPlaceholder="Digite o nome da unidade…"
                      emptyText="Nenhuma unidade encontrada"
                      showAll={false}
                    />
                  </div>
                  <div><Label>Unidade / destino (texto)</Label><Input value={loteForm.destino} onChange={(e) => setLoteForm({ ...loteForm, destino: e.target.value })} placeholder="Cidade / unidade (se não selecionar PSF)" /></div>
                  <div>
                    <Label className="flex items-center gap-1.5">
                      <Bus className="h-3.5 w-3.5 text-teal" />
                      Instruções Adicionais / Transporte para o Paciente
                    </Label>
                    <textarea
                      value={loteForm.instrucoes_transporte}
                      onChange={(e) => setLoteForm({ ...loteForm, instrucoes_transporte: e.target.value })}
                      rows={2}
                      maxLength={500}
                      placeholder="Ex: Aguardar na prefeitura às 07h para o transporte do exame..."
                      className="w-full rounded-xl border border-sus-900/15 bg-white p-2.5 text-xs outline-none focus:border-teal"
                    />
                    <p className="mt-0.5 text-[10px] text-ink/50">
                      Esse texto será incluído automaticamente no comprovante impresso e no WhatsApp do paciente.
                    </p>
                  </div>
                  <div className="rounded-xl border border-emerald-500/20 bg-emerald-50/50 p-3">
                    <label className="flex items-center gap-2.5 text-xs font-semibold text-emerald-950 cursor-pointer select-none">
                      <input
                        type="checkbox"
                        checked={loteForm.enviar_whatsapp}
                        onChange={(e) => setLoteForm({ ...loteForm, enviar_whatsapp: e.target.checked })}
                        className="h-4 w-4 rounded border-emerald-400 text-teal focus:ring-teal"
                      />
                      <MessageSquare className="h-4 w-4 text-emerald-600 shrink-0" />
                      <span>Enviar confirmação via WhatsApp para os pacientes selecionados</span>
                    </label>
                  </div>
                  <p className="text-xs text-ink/55">Status muda para <b>agendado</b>. Campos vazios mantêm valor atual.</p>
                  {selecionadosBloqueadosObrigatorios.length > 0 && (
                    <p className="flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-950">
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
                      <span>
                        {selecionadosBloqueadosObrigatorios.length} pedido(s) selecionado(s) têm exame(s)
                        complementar(es) obrigatório(s) pendente(s) e não poderão ser agendados:{" "}
                        {selecionadosBloqueadosObrigatorios
                          .map((e) => `${e.numero_pedido || `#${e.id}`} (${(e.obrigatorios_pendentes_nomes || []).join(", ") || `${e.obrigatorios_pendentes} pendente(s)`})`)
                          .join("; ")}
                        . Abra o pedido, marque como realizado/ignorado e agende individualmente.
                      </span>
                    </p>
                  )}
                </>
              )}
              {loteModal === "status" && (
                <div>
                  <Label>Novo status</Label>
                  <Select value={loteForm.status} onChange={(e) => setLoteForm({ ...loteForm, status: e.target.value })}>
                    <option value="">Escolher…</option>
                    {STATUS.map((s) => <option key={s} value={s}>{s}</option>)}
                  </Select>
                  {loteForm.status === "cancelado" && (
                    <p className="mt-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                      Ao confirmar, será solicitada a justificativa do cancelamento — a mesma aplicada
                      individualmente — para todos os pedidos selecionados.
                    </p>
                  )}
                </div>
              )}
              {loteModal === "editar" && (
                <>
                  <p className="rounded-xl bg-sand/60 px-3 py-2 text-xs leading-relaxed text-ink/65">
                    Os campos preenchidos abaixo são aplicados a <b>todos os {sel.length} pedido(s) selecionado(s)</b>.
                    Campo vazio mantém o valor atual de cada pedido. Use para corrigir pacientes que estão
                    na fila/tipo de serviço errado.
                  </p>
                  <div className="grid gap-3 md:grid-cols-2">
                    <div>
                      <Label>Tipo de fila / serviço</Label>
                      <Combobox
                        value={loteForm.tipo_fila}
                        onChange={(v) => setLoteForm({ ...loteForm, tipo_fila: v })}
                        options={opcoesTipo}
                        placeholder="Manter atual"
                        searchPlaceholder="Digite o tipo de serviço…"
                        emptyText="Nenhum tipo encontrado"
                        showAll={false}
                      />
                    </div>
                    <div>
                      <Label>Procedimento</Label>
                      <Combobox
                        value={loteForm.codigo_procedimento || loteForm.exame}
                        onChange={(v) => escolherProcedimentoLote(v)}
                        options={opcoesProcLote}
                        placeholder={loteProcBuscando ? "Buscando procedimentos…" : "Manter atual"}
                        searchPlaceholder="Digite o nome ou código do procedimento…"
                        emptyText="Nenhum procedimento encontrado"
                        showAll={false}
                      />
                      {loteForm.codigo_procedimento && (
                        <button
                          type="button"
                          onClick={limparProcedimentoLote}
                          className="mt-1 text-[11px] font-semibold text-red-700 hover:underline"
                        >
                          Limpar procedimento escolhido
                        </button>
                      )}
                    </div>
                    <div>
                      <Label>Especialidade</Label>
                      <Input
                        value={loteForm.nome_especialidade || loteForm.especialidade}
                        onChange={(e) =>
                          setLoteForm({
                            ...loteForm,
                            nome_especialidade: e.target.value,
                            especialidade: e.target.value,
                          })
                        }
                        placeholder="Manter atual"
                        list="especialidades-lote-datalist"
                      />
                      <datalist id="especialidades-lote-datalist">
                        {especialidadesDoTipo.map((esp) => (
                          <option key={`${esp.cbo}-${esp.nome}`} value={esp.nome}>
                            {esp.cbo ? `CBO ${esp.cbo} · ` : ""}
                            {esp.nome}
                          </option>
                        ))}
                      </datalist>
                    </div>
                    <div>
                      <Label>CBO</Label>
                      <Input
                        value={loteForm.codigo_especialidade}
                        onChange={(e) =>
                          setLoteForm({
                            ...loteForm,
                            codigo_especialidade: e.target.value.replace(/\D/g, "").slice(0, 6),
                          })
                        }
                        placeholder="Manter atual"
                        inputMode="numeric"
                      />
                    </div>
                    <div>
                      <Label>Profissional solicitante</Label>
                      <Combobox
                        value={
                          medGenerico && String(loteForm.medico_id) === String(medGenerico.id)
                            ? GENERICO_UNIDADE
                            : loteForm.medico_id
                        }
                        onChange={(val) => {
                          if (val === GENERICO_UNIDADE) {
                            setLoteForm({
                              ...loteForm,
                              medico_id: medGenerico ? String(medGenerico.id) : GENERICO_UNIDADE,
                              medico_nome_livre: "",
                            });
                          } else {
                            setLoteForm({ ...loteForm, medico_id: val, medico_nome_livre: "" });
                          }
                        }}
                        options={opcoesMedicos}
                        placeholder="Manter atual"
                        searchPlaceholder="Digite o nome, CRM, CBO ou especialidade…"
                        emptyText="Nenhum profissional encontrado"
                        showAll={false}
                      />
                      <Input
                        value={loteForm.medico_nome_livre}
                        onChange={(e) =>
                          setLoteForm({
                            ...loteForm,
                            medico_nome_livre: e.target.value,
                            medico_id: e.target.value.trim() ? "" : loteForm.medico_id,
                          })
                        }
                        placeholder="Ou digite o nome do solicitante (se não cadastrado)…"
                        className="mt-1.5 text-xs"
                        maxLength={150}
                      />
                    </div>
                    <div>
                      <Label>PSF / Unidade solicitante</Label>
                      <Combobox
                        value={loteForm.unidade_id}
                        onChange={(v) => setLoteForm({ ...loteForm, unidade_id: v })}
                        options={opcoesUnidades}
                        placeholder="Manter atual"
                        searchPlaceholder="Digite o nome da unidade…"
                        emptyText="Nenhuma unidade encontrada"
                        showAll={false}
                      />
                    </div>
                    <div>
                      <Label>Destino</Label>
                      <Input
                        value={loteForm.destino}
                        onChange={(e) => setLoteForm({ ...loteForm, destino: e.target.value })}
                        placeholder="Manter atual"
                      />
                    </div>
                    <div>
                      <Label>Prioridade{!isMedico ? " (somente perfil Médico)" : ""}</Label>
                      <Select
                        value={loteForm.prioridade}
                        disabled={!isMedico}
                        onChange={(e) => setLoteForm({ ...loteForm, prioridade: e.target.value })}
                        title={!isMedico ? "Somente o perfil Médico altera prioridade" : "O backend exige vínculo com cada pedido"}
                      >
                        <option value="">Manter atual</option>
                        {PRIOS.map((p) => <option key={p} value={p}>{PRIO_ROTULO[p]}</option>)}
                      </Select>
                    </div>
                    {loteForm.prioridade && (
                      <div className="md:col-span-2">
                        <Label>Justificativa técnica * (mín. 12 caracteres)</Label>
                        <textarea
                          value={loteForm.justificativa}
                          disabled={!isMedico}
                          onChange={(e) => setLoteForm({ ...loteForm, justificativa: e.target.value })}
                          rows={2}
                          maxLength={500}
                          placeholder="Obrigatória ao alterar a prioridade…"
                          className="w-full rounded-xl border border-sus-900/15 bg-white px-3 py-2.5 text-sm outline-none focus:border-teal disabled:bg-sand disabled:text-ink/50"
                        />
                        <p className="mt-1 text-xs text-ink/45">{loteForm.justificativa.trim().length}/{JUST_MIN} caracteres mínimos</p>
                      </div>
                    )}
                    <div className="md:col-span-2">
                      <Label>Observações</Label>
                      <Input
                        value={loteForm.observacoes}
                        onChange={(e) => setLoteForm({ ...loteForm, observacoes: e.target.value })}
                        placeholder="Vazio mantém valor atual"
                      />
                    </div>
                    <div className="md:col-span-2">
                      <Label>Instruções de transporte</Label>
                      <textarea
                        value={loteForm.instrucoes_transporte}
                        onChange={(e) => setLoteForm({ ...loteForm, instrucoes_transporte: e.target.value })}
                        rows={2}
                        maxLength={500}
                        placeholder="Vazio mantém valor atual"
                        className="w-full rounded-xl border border-sus-900/15 bg-white p-2.5 text-xs outline-none focus:border-teal"
                      />
                    </div>
                  </div>
                </>
              )}
              {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
              {loteModal === "agendar" ? (
                <Button
                  onClick={() => {
                    setErro("");
                    if (!loteForm.data_agendada) {
                      setErro("Informe a data do agendamento.");
                      return;
                    }
                    if (!loteForm.medico_id && !loteForm.medico_nome_livre.trim()) {
                      setErro("Informe ou digite o profissional executante e selecione a unidade de atendimento.");
                      return;
                    }
                    if (!loteForm.unidade_id) {
                      setErro("Agendamento exige profissional executante e unidade de atendimento.");
                      return;
                    }
                    setConfirmandoLote(true);
                  }}
                  disabled={loteSalvando}
                  className="w-full"
                >
                  Revisar agendamento em lote
                </Button>
              ) : loteModal === "editar" ? (
                <Button onClick={() => { setErro(""); setConfirmandoEdicaoLote(true); }} disabled={loteSalvando} className="w-full">
                  Conferir alterações em {sel.length} pedido(s)
                </Button>
              ) : (
                <Button onClick={() => salvarLote()} disabled={loteSalvando} className="w-full">
                  {loteSalvando ? "Aplicando…" : `Aplicar a ${sel.length} pedido(s)`}
                </Button>
              )}
            </div>
          </div>
        </div>
      )}

      {confirmandoLote && loteModal === "agendar" && (
        <div className="fixed inset-0 z-[60] grid place-items-center bg-sus-950/50 p-4 print:hidden" onClick={() => setConfirmandoLote(false)}>
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-card" onClick={(e) => e.stopPropagation()}>
            <p className="font-display text-base font-bold text-sus-950">Confirmar agendamento em lote</p>
            <div className="mt-3 space-y-1 text-sm text-ink/70">
              <p><b>{sel.length}</b> paciente(s) afetado(s).</p>
              <p>Especialidade: <b>{[...new Set(lista.filter((e) => sel.includes(e.id)).map((e) => e.nome_especialidade || e.especialidade).filter(Boolean))].join(", ") || "—"}</b></p>
              <p>Data: <b>{loteForm.data_agendada.split("-").reverse().join("/")}{loteForm.hora_agendada ? ` · ${loteForm.hora_agendada}` : ""}</b></p>
              <p>Profissional Executante: <b>{loteForm.medico_nome_livre.trim() ? loteForm.medico_nome_livre.trim() : loteForm.medico_id === GENERICO_UNIDADE ? NOME_MEDICO_UNIDADE : medicos.find((m) => String(m.id) === loteForm.medico_id)?.nome || "—"}</b></p>
              <p>Unidade / PSF: <b>{unidades.find((u) => String(u.id) === loteForm.unidade_id)?.nome || (loteForm.destino.trim() || "—")}</b></p>
            </div>
            <div className="mt-4 flex gap-2">
              <button onClick={() => setConfirmandoLote(false)} className="flex-1 rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-semibold text-sus-900 hover:bg-sand">Cancelar</button>
              <Button onClick={async () => { setConfirmandoLote(false); await salvarLote(); }} disabled={loteSalvando} className="flex-1">{loteSalvando ? "Aplicando…" : "Confirmar Agendamento em Lote"}</Button>
            </div>
          </div>
        </div>
      )}
      <JustificativaCancelamentoModal
        aberto={!!removerAlvo}
        onClose={() => setRemoverAlvo(null)}
        onConfirm={excluir}
        titulo="Remover pedido da fila de espera"
        pacienteNome={removerAlvo?.paciente_nome}
        identificacao={
          removerAlvo
            ? `${removerAlvo.codigo_curto || `#${removerAlvo.id}`} · ${removerAlvo.exame}`
            : undefined
        }
        textoConfirmar="Remover pedido"
        processando={removendo}
      />
      <JustificativaCancelamentoModal
        aberto={cancelamentoLoteAberto}
        onClose={() => setCancelamentoLoteAberto(false)}
        onConfirm={confirmarCancelamentoLote}
        titulo={`Cancelar ${sel.length} pedido(s) em lote`}
        pacienteNome={`${sel.length} paciente(s) selecionado(s)`}
        identificacao="A justificativa será aplicada a todos os pedidos selecionados."
        textoConfirmar="Confirmar cancelamento em lote"
        processando={loteSalvando}
      />
      {confirmandoEdicaoLote && loteModal === "editar" && (() => {
        const alvos = lista.filter((e) => sel.includes(e.id));
        const foraDaPagina = sel.length - alvos.length;
        const mudancasDe = (e: Exame) => {
          const itens: { rotulo: string; de: string; para: string }[] = [];
          const add = (rotulo: string, atual: string, novo: string) => {
            if (novo && novo.trim() && novo.trim() !== (atual || "").trim()) {
              itens.push({ rotulo, de: atual || "—", para: novo.trim() });
            }
          };
          add("Tipo de fila", e.tipo_fila || "", loteForm.tipo_fila);
          add("Procedimento", e.exame || "", loteForm.exame);
          add("Cód. procedimento", e.codigo_procedimento || "", loteForm.codigo_procedimento);
          add(
            "Especialidade",
            e.nome_especialidade || e.especialidade || "",
            loteForm.nome_especialidade || loteForm.especialidade,
          );
          add("CBO", e.codigo_especialidade || "", loteForm.codigo_especialidade);
          const nomeMedNovo = loteForm.medico_nome_livre.trim()
            ? loteForm.medico_nome_livre.trim()
            : loteForm.medico_id
              ? loteForm.medico_id === GENERICO_UNIDADE
                ? NOME_MEDICO_UNIDADE
                : medicos.find((m) => String(m.id) === loteForm.medico_id)?.nome || ""
              : "";
          add("Médico solicitante", e.medico_nome || "", nomeMedNovo);
          add(
            "Unidade solicitante",
            e.unidade_nome || "",
            loteForm.unidade_id
              ? unidades.find((u) => String(u.id) === loteForm.unidade_id)?.nome || ""
              : "",
          );
          add("Destino", e.destino || "", loteForm.destino);
          add(
            "Prioridade",
            PRIO_ROTULO[e.prioridade] || e.prioridade || "",
            loteForm.prioridade ? PRIO_ROTULO[loteForm.prioridade] || loteForm.prioridade : "",
          );
          add("Observações", e.observacoes || "", loteForm.observacoes);
          add("Instruções de transporte", e.instrucoes_transporte || "", loteForm.instrucoes_transporte);
          return itens;
        };
        const semAlteracao = alvos.filter((e) => mudancasDe(e).length === 0).length;
        return (
          <div
            className="fixed inset-0 z-[60] grid place-items-center bg-sus-950/50 p-4 print:hidden"
            onClick={() => setConfirmandoEdicaoLote(false)}
          >
            <div
              className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl bg-white shadow-card"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="border-b border-sus-900/10 px-6 py-4">
                <p className="font-display text-base font-bold text-sus-950">
                  Conferir modificação em conjunto
                </p>
                <p className="mt-1 text-xs text-ink/60">
                  Estes são os pedidos que serão alterados. Confira antes de aplicar.
                </p>
              </div>
              <div className="flex-1 overflow-y-auto px-6 py-4">
                <p className="mb-3 text-sm text-ink/70">
                  <b>{sel.length}</b> pedido(s) selecionado(s)
                  {foraDaPagina > 0 ? ` — ${foraDaPagina} de outra(s) página(s) também serão alterados` : ""}.
                  {semAlteracao > 0 ? ` ${semAlteracao} não terá(ão) mudança nos campos escolhidos.` : ""}
                </p>
                <div className="space-y-3">
                  {alvos.map((e) => {
                    const mudancas = mudancasDe(e);
                    return (
                      <div key={e.id} className="rounded-xl border border-sus-900/10 p-3">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="rounded bg-sus-900/10 px-1.5 py-0.5 text-[11px] font-mono font-bold text-sus-900">
                            {e.numero_pedido || e.codigo_curto || `EX-${String(e.id).padStart(6, "0")}`}
                          </span>
                          <span className="text-sm font-semibold text-sus-950">{e.paciente_nome}</span>
                          <span className="text-xs text-ink/50">{e.tipo_fila || "—"}</span>
                        </div>
                        {mudancas.length === 0 ? (
                          <p className="mt-1.5 text-xs text-ink/45">Sem alteração nos campos escolhidos.</p>
                        ) : (
                          <ul className="mt-1.5 space-y-0.5 text-xs">
                            {mudancas.map((m) => (
                              <li key={m.rotulo}>
                                <span className="font-semibold text-sus-900">{m.rotulo}:</span>{" "}
                                <span className="text-ink/55 line-through">{m.de}</span>
                                {" → "}
                                <span className="font-semibold text-teal">{m.para}</span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    );
                  })}
                  {alvos.length === 0 && (
                    <p className="text-sm text-ink/60">
                      Os pedidos selecionados estão em outras páginas; a alteração será aplicada a todos
                      os {sel.length} selecionado(s).
                    </p>
                  )}
                </div>
              </div>
              <div className="flex gap-2 border-t border-sus-900/10 px-6 py-4">
                <button
                  onClick={() => setConfirmandoEdicaoLote(false)}
                  className="flex-1 rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-semibold text-sus-900 hover:bg-sand"
                >
                  Voltar e ajustar
                </button>
                <Button
                  onClick={async () => {
                    setConfirmandoEdicaoLote(false);
                    await salvarLote();
                  }}
                  disabled={loteSalvando}
                  className="flex-1"
                >
                  {loteSalvando ? "Aplicando…" : `Aplicar a ${sel.length} pedido(s)`}
                </Button>
              </div>
            </div>
          </div>
        );
      })()}
      {modal && (
        <div className="fixed inset-0 z-50 grid place-items-center overflow-y-auto bg-sus-950/50 p-4 print:hidden" {...modalBackdrop}>
          <div
            className="max-h-[90vh] w-full max-w-full sm:max-w-2xl md:max-w-4xl lg:max-w-5xl xl:max-w-6xl 2xl:max-w-[90vw] overflow-auto rounded-2xl bg-white p-6 shadow-card md:p-8 transition-all duration-200"
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.target as HTMLElement).tagName !== "TEXTAREA") {
                e.preventDefault();
              }
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-5 flex items-start justify-between gap-3 border-b border-sus-900/10 pb-4">
              <div className="flex items-start gap-3">
                <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-teal/10 text-teal">
                  <ClipboardList className="h-5 w-5" />
                </div>
                <div>
                  <p className="text-[11px] font-bold uppercase tracking-wide text-ink/50">
                    Fila de procedimentos
                  </p>
                  <h3 className="font-display text-lg font-bold text-sus-950">
                    {editId ? "Editar pedido na fila" : "Novo pedido na fila"}
                  </h3>
                  <p className="mt-1 text-xs text-ink/60">
                    Mesmo fluxo da nova solicitação: informe o Tipo de Serviço e selecione o
                    procedimento no catálogo SIGTAP.
                  </p>
                </div>
              </div>
              <button
                onClick={fecharModal}
                className="rounded-lg p-2 text-ink/50 hover:bg-sand"
                aria-label="Fechar"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="grid gap-5 lg:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)] lg:items-start">
              <div className="space-y-5">
                {/* 1. Paciente */}
                <section className="rounded-2xl border border-sus-900/10 p-4">
                  <div className="mb-3 flex items-center gap-2 border-b border-sus-900/10 pb-2.5">
                    <User className="h-4 w-4 text-teal" />
                    <h4 className="font-display text-sm font-bold text-sus-950">1. Paciente</h4>
                    <span className="text-[11px] font-semibold text-ink/50">obrigatório</span>
                  </div>
                    <div className="grid gap-4 md:grid-cols-3">
                      <div className="md:col-span-3">
                        {pacienteSelecionado || (form.paciente_id && (pacientesLocais.find(p => String(p.id) === form.paciente_id) || buscaPac)) ? (
                          <div className="flex items-center justify-between rounded-xl border border-teal/40 bg-teal/5 p-3.5 shadow-xs">
                            <div className="flex flex-col">
                              <div className="flex items-center gap-2">
                                <span className="font-bold text-sus-950 text-sm">
                                  {pacienteSelecionado?.nome || pacientesLocais.find(p => String(p.id) === form.paciente_id)?.nome || buscaPac}
                                </span>
                                <span className="rounded-md bg-teal/20 px-2 py-0.5 text-[10px] font-bold text-teal uppercase">
                                  {(pacienteSelecionado as any)?.origem === "pec" ? "PEC e-SUS" : "Cadastro Local"}
                                </span>
                              </div>
                              <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-ink/70 mt-1">
                                {(pacienteSelecionado?.cpf || pacientesLocais.find(p => String(p.id) === form.paciente_id)?.cpf) && (
                                  <span>CPF: <strong>{pacienteSelecionado?.cpf || pacientesLocais.find(p => String(p.id) === form.paciente_id)?.cpf}</strong></span>
                                )}
                                {(pacienteSelecionado?.cns || pacientesLocais.find(p => String(p.id) === form.paciente_id)?.cns) && (
                                  <span>CNS: <strong>{pacienteSelecionado?.cns || pacientesLocais.find(p => String(p.id) === form.paciente_id)?.cns}</strong></span>
                                )}
                                {(pacienteSelecionado?.nascimento || pacientesLocais.find(p => String(p.id) === form.paciente_id)?.nascimento) && (
                                  <span>Nasc.: {fmtData(String(pacienteSelecionado?.nascimento || pacientesLocais.find(p => String(p.id) === form.paciente_id)?.nascimento))}</span>
                                )}
                              </div>
                              {(() => {
                                const pacChip: any =
                                  pacienteSelecionado && Number((pacienteSelecionado as any).id) === Number(form.paciente_id)
                                    ? pacienteSelecionado
                                    : pacientesLocais.find((p) => String(p.id) === form.paciente_id);
                                const sitChip = normalizarSituacao(pacChip?.situacao_cadastral);
                                if (sitChip !== "obito" && sitChip !== "mudanca_municipio" && sitChip !== "inativo") return null;
                                const rotChip =
                                  sitChip === "obito" ? "em óbito" : sitChip === "mudanca_municipio" ? "com mudança de município" : "inativo";
                                return (
                                  <p className="mt-1.5 text-[11px] font-semibold text-red-700">
                                    Cadastro {rotChip}
                                    {(pacChip?.motivo_situacao || "").trim() ? ` — ${pacChip.motivo_situacao.trim()}` : ""}.
                                    Não é possível lançar pedidos para este paciente.
                                  </p>
                                );
                              })()}
                            </div>
                            <button
                              type="button"
                              onClick={() => {
                                setPacienteSelecionado(null);
                                setForm({ ...form, paciente_id: "" });
                                setBuscaPac("");
                                setBuscaDebounce("");
                                setPacientesPec([]);
                              }}
                              className="rounded-xl border border-sus-900/15 bg-white px-3 py-1.5 text-xs font-semibold text-sus-900 hover:bg-red-50 hover:text-red-700 hover:border-red-200 transition shadow-xs"
                              title="Alterar paciente selecionado"
                            >
                              Trocar Paciente
                            </button>
                          </div>
                        ) : (
                          <div className="space-y-2">
                            <Label>Pesquisar Paciente</Label>
                            <div className="relative">
                              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/40" />
                              <Input
                                placeholder="Digite o nome, CPF (com ou sem pontuação), CNS ou nascimento (DD/MM/AAAA)…"
                                value={buscaPac}
                                onChange={(e) => {
                                  // Só atualiza o texto: a busca dispara pelo
                                  // debounce de 250ms (efeito de buscaDebounce).
                                  setBuscaPac(e.target.value);
                                }}
                                className="pl-10 pr-4"
                                autoComplete="off"
                              />
                            </div>

                            {buscando && (
                              <p className="mt-1 flex items-center gap-2 text-xs text-ink/60">
                                <span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-teal border-t-transparent" />
                                Pesquisando pacientes no banco de dados e no PEC…
                              </p>
                            )}

                            {/* Lista Interativa de Resultados da Busca */}
                            {pacientesPec.length > 0 && (
                              <div className="mt-1 max-h-56 overflow-y-auto rounded-xl border border-sus-900/15 bg-white shadow-lg divide-y divide-sus-900/5">
                                <div className="bg-sand/40 px-3 py-1.5 text-[11px] font-bold text-sus-900/60 uppercase">
                                  {pacientesPec.length} paciente(s) encontrado(s) — clique para selecionar:
                                </div>
                                {pacientesPec.slice(0, 30).map((p, i) => (
                                  <button
                                    key={`${p.origem}-${p.id ?? "pec"}-${i}`}
                                    type="button"
                                    onClick={() => {
                                      if (p.origem === "pec" && p.id === null) {
                                        setErro("Este paciente existe no PEC mas ainda não possui ficha local. Selecione um paciente cadastrado localmente.");
                                        return;
                                      }
                                      setForm({ ...form, paciente_id: String(p.id!) });
                                      setPacienteSelecionado(p);
                                      setBuscaPac(p.nome);
                                      setPacientesPec([]);
                                    }}
                                    className="flex w-full items-center justify-between px-3 py-2.5 text-left text-sm hover:bg-teal/5 transition group"
                                  >
                                    <div className="flex flex-col">
                                      <span className="flex flex-wrap items-center gap-2">
                                        <span className="font-semibold text-sus-950 group-hover:text-teal">{p.nome}</span>
                                        {normalizarSituacao(p.situacao_cadastral) !== "ativo" && (
                                          <SituacaoPacienteBadge situacao={p.situacao_cadastral} />
                                        )}
                                      </span>
                                      {["obito", "mudanca_municipio", "inativo"].includes(normalizarSituacao(p.situacao_cadastral)) && (
                                        <span className="text-[11px] font-semibold text-red-700">
                                          {(p.motivo_situacao || "").trim() || "Cadastro inativo"} · Não é possível lançar pedidos
                                        </span>
                                      )}
                                      <div className="flex flex-wrap gap-2 text-xs text-ink/60 mt-0.5">
                                        {p.cpf && <span>CPF: <strong>{p.cpf}</strong></span>}
                                        {p.cns && <span>CNS: <strong>{p.cns}</strong></span>}
                                        {p.nascimento && <span>Nasc.: {fmtData(String(p.nascimento))}</span>}
                                        <span className={p.origem === "pec" ? "text-teal font-semibold" : "text-sus-900/80 font-medium"}>
                                          {p.origem === "pec" ? "e-SUS PEC" : "Local"}
                                        </span>
                                      </div>
                                    </div>
                                    <span className="rounded-lg bg-sand px-2 py-1 text-xs font-semibold text-sus-900 group-hover:bg-teal group-hover:text-white transition">
                                      Selecionar
                                    </span>
                                  </button>
                                ))}
                              </div>
                            )}

                            {!buscando && erroBuscaPac && (
                              <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-700">
                                {erroBuscaPac}
                              </div>
                            )}

                            {buscaDebounce && buscaDebounce.trim().length >= 2 && !buscando && !erroBuscaPac && pacientesPec.length === 0 && (
                              <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-3 text-xs text-amber-900">
                                Nenhum paciente encontrado para a busca "<strong>{buscaDebounce}</strong>". Verifique o nome ou documento digitado.
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                </section>

                {/* 2. Data do Pedido, Tipo de Serviço e Especialidade */}
                <section className="rounded-2xl border border-sus-900/10 p-4">
                  <div className="mb-3 flex items-center gap-2 border-b border-sus-900/10 pb-2.5">
                    <Calendar className="h-4 w-4 text-teal" />
                    <h4 className="font-display text-sm font-bold text-sus-950">
                      2. Data do Pedido, Tipo de Serviço e Especialidade
                    </h4>
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                      <Label>Data do Pedido *</Label>
                      <Input
                        type="date"
                        value={form.data_pedido}
                        min={retroativoBloqueado ? hojeISO() : undefined}
                        onChange={(e) => setForm({ ...form, data_pedido: e.target.value })}
                      />
                      <p className="mt-1 text-[11px] text-ink/55">
                        Data constante no pedido médico ou encaminhamento.
                      </p>
                    </div>
                    <div>
                      <Label>Número do Pedido</Label>
                      <Input
                        value={form.numero_pedido}
                        onChange={(e) =>
                          setForm({ ...form, numero_pedido: e.target.value.toUpperCase().slice(0, 30) })
                        }
                        placeholder="Ex: SL-123456"
                      />
                      <p className="mt-1 text-[11px] text-ink/55">
                        Gerado automaticamente se vazio e mantido até a conclusão.
                      </p>
                    </div>
                    <div>
                      <Label>Tipo de Serviço *</Label>
                      <Combobox
                        value={form.tipo_fila}
                        onChange={aoMudarTipoServico}
                        options={opcoesTipoModal}
                        placeholder="Selecione ou busque o Tipo de Serviço…"
                        searchPlaceholder="Digite o nome do tipo de serviço…"
                        emptyText="Nenhum tipo de serviço encontrado"
                        showAll={false}
                      />
                      <p className="mt-1 text-[11px] text-ink/55">
                        Filtra automaticamente o catálogo de procedimentos ao lado.
                      </p>
                    </div>
                    <div>
                      <Label>Especialidade</Label>
                      <Input
                        value={form.nome_especialidade || form.especialidade}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            nome_especialidade: e.target.value,
                            especialidade: e.target.value,
                          })
                        }
                        placeholder="Ex: Médico urologista"
                        list="especialidades-datalist"
                      />
                      <datalist id="especialidades-datalist">
                        {especialidadesDoTipo.map((esp) => (
                          <option key={`${esp.cbo}-${esp.nome}`} value={esp.nome}>
                            {esp.cbo ? `CBO ${esp.cbo} · ` : ""}
                            {esp.nome}
                          </option>
                        ))}
                      </datalist>
                    </div>
                    <div>
                      <Label>
                        CBO
                        {form.codigo_especialidade ? (
                          <span className="ml-1 text-[10px] font-normal text-teal">(filtra a especialidade)</span>
                        ) : null}
                      </Label>
                      <Input
                        value={form.codigo_especialidade}
                        onChange={(e) => {
                          const novoCbo = e.target.value.replace(/\D/g, "").slice(0, 6);
                          const matchLista = listaEspecialidades.filter(
                            (esp) => (esp.codigo_cbo || "") === novoCbo,
                          );
                          const nomeAtual = (form.nome_especialidade || form.especialidade || "").trim();
                          const nomeEhMatch = matchLista.some(
                            (esp) => esp.nome.trim().toLowerCase() === nomeAtual.toLowerCase(),
                          );
                          setForm({
                            ...form,
                            codigo_especialidade: novoCbo,
                            ...(matchLista.length === 1
                              ? {
                                  nome_especialidade: matchLista[0].nome,
                                  especialidade: matchLista[0].nome,
                                }
                              : novoCbo.length >= 6 && matchLista.length === 0
                                ? { nome_especialidade: "", especialidade: "" }
                                : nomeEhMatch
                                  ? {}
                                  : matchLista.length > 1 && novoCbo.length >= 6
                                    ? // CBO compartilhado (ex.: 225112 = Neurologista e
                                      // Neuropediatra): mantém o nome digitado/selecionado
                                      // em vez de apagá-lo; a fila segue o nome_especialidade.
                                      {}
                                    : {}),
                          });
                        }}
                        placeholder="Ex: 225285"
                        inputMode="numeric"
                        list="cbos-datalist"
                      />
                      <datalist id="cbos-datalist">
                        {Array.from(
                          new Map(
                            listaEspecialidades
                              .filter((esp) => esp.codigo_cbo)
                              .map((esp) => [`${esp.codigo_cbo}|${esp.nome}`, { cbo: esp.codigo_cbo, nome: esp.nome }]),
                          ).values(),
                        ).map((esp) => (
                          <option key={esp.cbo} value={esp.cbo}>
                            {esp.nome}
                          </option>
                        ))}
                      </datalist>
                    </div>
                  </div>
                </section>

                {/* 3. Origem e Profissional Solicitante */}
                <section className="rounded-2xl border border-sus-900/10 p-4">
                  <div className="mb-3 flex items-center gap-2 border-b border-sus-900/10 pb-2.5">
                    <Building2 className="h-4 w-4 text-teal" />
                    <h4 className="font-display text-sm font-bold text-sus-950">
                      3. Origem e Profissional Solicitante
                    </h4>
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2 items-start">
                    <div>
                      <Label>PSF / Unidade Solicitante *</Label>
                      <Combobox
                        value={form.unidade_saude_id}
                        onChange={(v) => setForm({ ...form, unidade_saude_id: v })}
                        options={opcoesUnidades}
                        placeholder="Buscar PSF / Unidade…"
                        searchPlaceholder="Digite o nome da unidade…"
                        emptyText="Nenhuma unidade encontrada"
                        showAll={false}
                      />
                      {user?.unidade_saude_id &&
                      String(user.unidade_saude_id) === form.unidade_saude_id ? (
                        <p className="mt-1.5 text-[11px] font-medium text-teal">
                          ✓ Sua unidade de cadastro
                        </p>
                      ) : (
                        <p className="mt-1.5 text-[11px] text-ink/50">
                          Unidade de saúde de origem do pedido.
                        </p>
                      )}
                    </div>
                    <div>
                      <Label>Profissional Solicitante *</Label>
                      <Combobox
                        value={
                          medGenerico && String(form.medico_id) === String(medGenerico.id)
                            ? GENERICO_UNIDADE
                            : form.medico_id
                        }
                        onChange={(val) => {
                          let novoMedId = val;
                          let medObj: Medico | undefined;
                          if (val === GENERICO_UNIDADE) {
                            novoMedId = medGenerico ? String(medGenerico.id) : GENERICO_UNIDADE;
                            medObj = medGenerico;
                          } else {
                            medObj = medicos.find((m) => String(m.id) === String(val));
                          }
                          const cboMed = (medObj?.cbo_codigo || "").trim();
                          const espMed = (
                            medObj?.especialidade ||
                            (medObj?.especialidades ? medObj.especialidades.split(",")[0].trim() : "") ||
                            ""
                          ).trim();
                          setForm((prev) => ({
                            ...prev,
                            medico_id: novoMedId,
                            medico_nome: "",
                            ...(cboMed ? { codigo_especialidade: cboMed } : {}),
                            ...(espMed
                              ? {
                                  nome_especialidade: espMed,
                                  especialidade: prev.especialidade || espMed,
                                }
                              : {}),
                          }));
                        }}
                        options={opcoesMedicos}
                        placeholder="Buscar profissional solicitante…"
                        searchPlaceholder="Digite o nome, CRM, CBO ou especialidade…"
                        emptyText="Nenhum profissional encontrado"
                        showAll={false}
                      />
                      <Input
                        value={form.medico_nome}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            medico_nome: e.target.value,
                            medico_id: e.target.value.trim() ? "" : prev.medico_id,
                          }))
                        }
                        placeholder="Ou digite o nome do profissional (se não cadastrado)…"
                        className="mt-1.5 text-xs"
                        maxLength={150}
                      />
                      {medicosErro ? (
                        <p className="mt-1.5 text-[11px] font-medium text-red-600">{medicosErro}</p>
                      ) : (
                        <p className="mt-1.5 text-[11px] text-ink/50">
                          Padrão: Médico da Unidade / Responsável Técnico.
                        </p>
                      )}
                    </div>
                  </div>
                  {valCbo && !valCbo.compativel && valCbo.alerta && (
                    <div className="mt-3 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
                      <div className="flex items-start gap-2">
                        <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                        <div className="flex-1">
                          <p className="font-bold text-amber-950">
                            Aviso de CBO / Habilitação Profissional no SIGTAP
                          </p>
                          <p className="mt-0.5 text-amber-900 leading-relaxed">{valCbo.alerta}</p>
                        </div>
                      </div>
                    </div>
                  )}
                  {valCbo && valCbo.compativel && valCbo.exige_cbo_estrito && !valCbo.alerta && (
                    <p className="mt-2 flex items-center gap-1 text-[11px] font-medium text-emerald-700">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                      CBO do profissional compatível com o procedimento no SIGTAP.
                    </p>
                  )}
                </section>

                {/* 4. Classificação e Justificativa */}
                <section className="rounded-2xl border border-sus-900/10 p-4">
                  <div className="mb-3 flex items-center gap-2 border-b border-sus-900/10 pb-2.5">
                    <ClipboardList className="h-4 w-4 text-teal" />
                    <h4 className="font-display text-sm font-bold text-sus-950">
                      4. Classificação e Justificativa
                    </h4>
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                      <Label>
                        Prioridade
                        {(editId && !podeEditarPrio) || isLancamentoRestrito ? " (somente leitura)" : ""}
                      </Label>
                      <Select
                        value={form.prioridade}
                        disabled={(!!editId && !podeEditarPrio) || isLancamentoRestrito}
                        onChange={(e) => setForm({ ...form, prioridade: e.target.value })}
                        title={
                          editId && !podeEditarPrio
                            ? "Somente o médico envolvido altera a prioridade"
                            : isLancamentoRestrito
                              ? "Seu perfil não permite definir urgência"
                              : undefined
                        }
                      >
                        {PRIOS.filter((p) => !isLancamentoRestrito || p === "rotina").map((p) => (
                          <option key={p} value={p}>
                            {PRIO_ROTULO[p]}
                          </option>
                        ))}
                      </Select>
                      {isLancamentoRestrito && (
                        <p className="mt-1 text-xs text-amber-700">
                          Seu perfil permite apenas lançamentos com prioridade Rotina.
                        </p>
                      )}
                    </div>
                    <div>
                      <Label>Status</Label>
                      <Select
                        value={form.status}
                        onChange={(e) => setForm({ ...form, status: e.target.value })}
                      >
                        {STATUS.map((s) => (
                          <option key={s} value={s}>
                            {s}
                          </option>
                        ))}
                      </Select>
                    </div>
                  </div>
                  {editId && (
                    <div className="mt-4">
                      <Label>
                        Justificativa técnica da prioridade {prioAlterada ? "*" : ""}
                        {!podeEditarPrio ? " (somente leitura)" : ""}
                      </Label>
                      <textarea
                        value={form.justificativa_prioridade}
                        disabled={!podeEditarPrio}
                        onChange={(e) => setForm({ ...form, justificativa_prioridade: e.target.value })}
                        rows={2}
                        maxLength={500}
                        placeholder={
                          podeEditarPrio
                            ? "Justificativa da prioridade…"
                            : "Somente o médico envolvido registra justificativa"
                        }
                        className="w-full rounded-xl border border-sus-900/15 bg-white px-3 py-2.5 text-sm outline-none focus:border-teal disabled:bg-sand disabled:text-ink/50"
                      />
                    </div>
                  )}
                  <div className="mt-4">
                    <Label>Justificativa Clínica do Pedido *</Label>
                    <textarea
                      rows={3}
                      maxLength={500}
                      value={form.justificativa}
                      onChange={(e) => setForm({ ...form, justificativa: e.target.value })}
                      placeholder="Informe a justificativa clínica do pedido..."
                      className={`w-full rounded-xl border bg-white px-3 py-2 text-sm outline-none transition focus:border-teal ${
                        form.justificativa.length > 0 && form.justificativa.trim().length < 12
                          ? "border-red-500 focus:border-red-500"
                          : "border-sus-900/15"
                      }`}
                    />
                    <div className="mt-1 flex items-center justify-between text-xs">
                      <span
                        className={
                          form.justificativa.trim().length < 12
                            ? "font-medium text-red-600"
                            : "font-medium text-teal"
                        }
                      >
                        {form.justificativa.trim().length < 12
                          ? "A justificativa é obrigatória e deve ter pelo menos 12 caracteres."
                          : "Justificativa clínica válida."}
                      </span>
                      <span
                        className={
                          form.justificativa.trim().length < 12 ? "text-ink/45" : "text-teal"
                        }
                      >
                        {form.justificativa.trim().length}/12 caracteres mínimos
                      </span>
                    </div>
                  </div>
                </section>

                {/* 5. Agendamento */}
                <section className="rounded-2xl border border-sus-900/10 p-4">
                  <div className="mb-3 flex items-center gap-2 border-b border-sus-900/10 pb-2.5">
                    <Calendar className="h-4 w-4 text-teal" />
                    <h4 className="font-display text-sm font-bold text-sus-950">5. Agendamento</h4>
                  </div>
                  {isLancamentoRestrito ? (
                    <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
                      <p className="text-[11px] font-bold uppercase tracking-wide text-amber-800">
                        Agendamento bloqueado
                      </p>
                      <p className="mt-0.5 text-xs text-amber-700">
                        Seu perfil permite apenas adicionar o paciente à fila de espera. O agendamento
                        deve ser realizado por um operador com perfil de regulação.
                      </p>
                    </div>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => setMostrarAgendamento((v) => !v)}
                        aria-expanded={mostrarAgendamento}
                        className={`flex w-full items-center justify-between rounded-xl border px-4 py-3 text-left transition ${
                          mostrarAgendamento
                            ? "border-teal bg-teal/5"
                            : "border-sus-900/15 bg-sand/40 hover:border-teal/50"
                        }`}
                      >
                        <span>
                          <span className="block text-[11px] font-bold uppercase tracking-wide text-sus-900/55">
                            Marcar data e horário
                          </span>
                          <span className="block text-xs text-ink/55">
                            {mostrarAgendamento
                              ? "Seção expandida: data e horário do atendimento."
                              : "Expandir para marcar a data e o horário do atendimento."}
                          </span>
                        </span>
                        <span
                          className={`rounded-full px-3 py-1.5 text-xs font-bold ${
                            mostrarAgendamento ? "bg-teal text-white" : "bg-sus-900/10 text-sus-900"
                          }`}
                        >
                          {mostrarAgendamento ? "Ocultar" : "Agendar Atendimento"}
                        </span>
                      </button>
                      {mostrarAgendamento && (
                        <div className="mt-3 grid gap-4 sm:grid-cols-2">
                          <div>
                            <Label>Data agendada *</Label>
                            <Input
                              type="date"
                              value={form.data_agendada}
                              min={retroativoBloqueado ? hojeISO() : undefined}
                              onChange={(e) => setForm({ ...form, data_agendada: e.target.value })}
                            />
                          </div>
                          <div>
                            <Label>Hora</Label>
                            <Input
                              type="time"
                              value={form.hora_agendada}
                              onChange={(e) => setForm({ ...form, hora_agendada: e.target.value })}
                            />
                          </div>
                        </div>
                      )}
                      <p className="mt-2 text-[11px] text-ink/55">
                        A unidade e o profissional informados na seção 3 são usados no agendamento.
                      </p>
                    </>
                  )}
                </section>

                {/* 6. Destino e observações */}
                <section className="rounded-2xl border border-sus-900/10 p-4">
                  <div className="mb-3 flex items-center gap-2 border-b border-sus-900/10 pb-2.5">
                    <MapPin className="h-4 w-4 text-teal" />
                    <h4 className="font-display text-sm font-bold text-sus-950">
                      6. Destino e Observações
                    </h4>
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                      <Label>Destino / unidade</Label>
                      <Input
                        value={form.destino}
                        onChange={(e) => setForm({ ...form, destino: e.target.value })}
                        placeholder="Cidade / unidade"
                      />
                    </div>
                    <div>
                      <Label>Observações</Label>
                      <Input
                        value={form.observacoes}
                        onChange={(e) => setForm({ ...form, observacoes: e.target.value })}
                      />
                    </div>
                  </div>
                </section>

                {/* 7. Exames complementares obrigatórios (só na edição) */}
                {editId && (
                  <ExamesObrigatorios
                    exameId={editId}
                    titulo="7. Exames complementares obrigatórios"
                    onAlterou={() => { void carregar(); }}
                  />
                )}
              </div>

              {/* Coluna direita: procedimento (mesmo fluxo da nova solicitação) */}
              <div className="space-y-5 lg:sticky lg:top-0">
                <section className="rounded-2xl border border-sus-900/10 p-4">
                  <div className="mb-3 flex items-center gap-2 border-b border-sus-900/10 pb-2.5">
                    <ClipboardList className="h-4 w-4 text-teal" />
                    <h4 className="font-display text-sm font-bold text-sus-950">Procedimento</h4>
                    <span className="text-[11px] font-semibold text-ink/50">obrigatório</span>
                  </div>
                  <Label>Procedimento (SIGTAP, sigla ou nome) *</Label>
                  <div className="relative">
                    <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/40" />
                    <Input
                      placeholder={
                        form.tipo_fila
                          ? `Buscar em ${form.tipo_fila} por nome, SIGTAP ou sigla…`
                          : "Buscar procedimento por SIGTAP, sigla ou nome…"
                      }
                      value={buscaExame}
                      onChange={(e) => {
                        setBuscaExame(e.target.value);
                        setExameFoco(true);
                      }}
                      onFocus={() => setExameFoco(true)}
                      onBlur={() => setTimeout(() => setExameFoco(false), 220)}
                      onClick={() => setExameFoco(true)}
                      onKeyDown={(e) => {
                        if (e.key === "Escape") setExameFoco(false);
                        if (e.key === "Enter" && opcoesFiltradas.length > 0) {
                          e.preventDefault();
                          escolherExame(opcoesFiltradas[0]);
                        }
                      }}
                      className="pl-10 pr-10"
                      autoComplete="off"
                    />
                    {(buscaExame || form.exame) && (
                      <button
                        type="button"
                        title="Limpar seleção"
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => {
                          setForm({
                            ...form,
                            exame: "",
                            codigo_curto: "",
                            codigo_procedimento: "",
                          });
                          setBuscaExame("");
                          setExameFoco(true);
                        }}
                        className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-ink/40 hover:bg-sand hover:text-ink"
                      >
                        <X className="h-4 w-4" />
                      </button>
                    )}
                  </div>

                  {form.exame && (
                    <div className="mt-2 rounded-xl border border-teal/20 bg-teal/5 px-3 py-2 text-xs">
                      <div className="flex items-start gap-2">
                        <CheckCircle2 className="h-4 w-4 shrink-0 text-teal mt-0.5" />
                        <div className="min-w-0">
                          <p className="font-bold break-words text-sus-950">{nomeLimpo(form.exame)}</p>
                          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-ink/60">
                            {form.codigo_procedimento && (
                              <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-semibold text-emerald-800 border border-emerald-200">
                                SIGTAP {form.codigo_procedimento}
                              </span>
                            )}
                            {form.codigo_curto && (
                              <span className="rounded bg-teal/15 px-1.5 py-0.5 font-bold uppercase text-teal">
                                {form.codigo_curto}
                              </span>
                            )}
                            {form.tipo_fila && <span>{form.tipo_fila}</span>}
                            {form.nome_especialidade && <span>· {form.nome_especialidade}</span>}
                          </div>
                        </div>
                      </div>
                    </div>
                  )}

                  {exameFoco && (
                    <div className="mt-2 max-h-[22rem] overflow-y-auto rounded-xl border border-sus-900/10 bg-white shadow-card">
                      <p className="sticky top-0 z-10 flex items-center justify-between border-b border-sus-900/5 bg-sand/80 px-3 py-1.5 text-[11px] font-semibold text-sus-900/60">
                        <span>
                          {buscandoProc && opcoesFiltradas.length === 0
                            ? "Pesquisando no catálogo SIGTAP…"
                            : opcoesFiltradas.length > 0
                              ? `${opcoesFiltradas.length} procedimento(s) — clique para selecionar`
                              : erroCatalogo
                                ? `Falha ao consultar o catálogo: ${erroCatalogo}`
                                : buscaExame.trim()
                                  ? "Nenhum procedimento encontrado"
                                  : catLoading
                                    ? "Carregando catálogo…"
                                    : "Nenhum procedimento disponível"}
                        </span>
                        {buscandoProc && (
                          <span className="flex items-center gap-1 text-[10px] font-bold text-teal">
                            <span className="h-1.5 w-1.5 animate-ping rounded-full bg-teal" />
                            SIGTAP
                          </span>
                        )}
                      </p>
                      {opcoesFiltradas.map((c, idx) => {
                        const sigtapCod = c.codigo_procedimento || sigtapDe(c.exame);
                        return (
                          <button
                            key={`${c.codigo_curto || ""}-${c.codigo_procedimento || ""}-${idx}-${c.exame}`}
                            type="button"
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={() => escolherExame(c)}
                            className="flex w-full items-start justify-between gap-3 border-b border-sus-900/5 px-3 py-2 text-left text-sm last:border-0 hover:bg-teal/5 transition"
                          >
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1.5">
                                {c.codigo_curto && (
                                  <span className="shrink-0 rounded bg-teal/15 px-1.5 py-0.5 text-[10px] font-bold uppercase text-teal">
                                    {c.codigo_curto}
                                  </span>
                                )}
                                <span className="truncate font-semibold text-sus-950">
                                  {nomeLimpo(c.exame)}
                                </span>
                              </div>
                              <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-ink/60">
                                {sigtapCod && (
                                  <span className="inline-flex items-center gap-0.5 rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                                    ✓ SIGTAP {sigtapCod}
                                  </span>
                                )}
                                {c.instrumento && (
                                  <span className="rounded border border-sky-200 bg-sky-50 px-1.5 py-0.5 text-[10px] font-medium text-sky-800">
                                    {c.instrumento}
                                  </span>
                                )}
                                {c.complexidade && (
                                  <span className="rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                                    {c.complexidade}
                                  </span>
                                )}
                                {c.tipo_fila && <span className="text-[11px] text-ink/70">{c.tipo_fila}</span>}
                                {c.especialidade && (
                                  <span className="text-[11px] text-ink/50">· {c.especialidade}</span>
                                )}
                                {c.usos > 0 && (
                                  <span className="text-[11px] font-medium text-teal">
                                    · {c.usos} na fila
                                  </span>
                                )}
                              </div>
                            </div>
                            <Plus className="mt-1 h-4 w-4 shrink-0 text-teal" />
                          </button>
                        );
                      })}
                      {buscaExame.trim().length >= 2 && (
                        <button
                          type="button"
                          onMouseDown={(e) => e.preventDefault()}
                          onClick={() => {
                            setForm((f) => ({
                              ...f,
                              exame: buscaExame.trim(),
                              codigo_procedimento: sigtapDe(buscaExame.trim()) || f.codigo_procedimento,
                            }));
                            setBuscaExame("");
                            setExameFoco(false);
                          }}
                          className="flex w-full items-center gap-2 border-t border-sus-900/10 bg-sand/30 px-3 py-2 text-left text-xs font-semibold text-teal hover:bg-teal/10 transition"
                        >
                          <Plus className="h-3.5 w-3.5" /> Usar texto digitado: “{buscaExame.trim()}”
                        </button>
                      )}
                    </div>
                  )}

                  <div className="mt-4 border-t border-sus-900/10 pt-3">
                    <Label>Código do procedimento (SIGTAP)</Label>
                    <Input
                      value={form.codigo_procedimento}
                      onChange={(e) => setForm({ ...form, codigo_procedimento: e.target.value })}
                      placeholder="Ex: 0205020186"
                      list="procedimentos-datalist"
                    />
                    <datalist id="procedimentos-datalist">
                      {procsDoTipo.slice(0, 200).map((p, idx) => (
                        <option
                          key={`${p.codigo_procedimento || p.exame}-${idx}`}
                          value={p.codigo_procedimento || sigtapDe(p.exame) || ""}
                        >
                          {p.codigo_curto ? `${p.codigo_curto} · ` : ""}
                          {nomeLimpo(p.exame)}
                        </option>
                      ))}
                    </datalist>
                    <p className="mt-1 text-[11px] text-ink/55">
                      Preenchido ao selecionar um procedimento; pode ser ajustado manualmente.
                    </p>
                    {cbos.length > 0 && (
                      <p className="mt-2 text-[11px] text-ink/55">
                        CBO SIGTAP do procedimento:{" "}
                        {cbos
                          .slice(0, 3)
                          .map((c) => `${c.cbo}${c.descricao ? ` ${c.descricao}` : ""}`)
                          .join(" · ")}
                        {cbos.length > 3 ? ` (+${cbos.length - 3})` : ""}
                      </p>
                    )}
                  </div>
                </section>

                <p className="rounded-xl border border-teal/20 bg-teal/5 px-3 py-2 text-[11px] text-ink/65">
                  As sugestões consultam o catálogo oficial SIGTAP e o catálogo dinâmico do TFD,
                  filtrados pelo Tipo de Serviço escolhido — o mesmo comportamento da tela de
                  nova solicitação.
                </p>
              </div>
            </div>

            <div className="mt-5 flex flex-col-reverse gap-2 border-t border-sus-900/10 pt-4 sm:flex-row sm:items-center sm:justify-end">
              {erro && (
                <p className="mr-auto rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>
              )}
              <Button variant="outline" onClick={fecharModal} className="text-xs">
                Cancelar
              </Button>
              <Button onClick={iniciarSalvar} disabled={salvando} className="text-xs font-bold">
                <Plus className="h-4 w-4" />
                {salvando ? "Salvando…" : editId ? "Atualizar pedido" : "Entrar na fila"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Confirmação de Lançamento / Prevenção de Envio Acidental (Requisito 4) */}
      {modalConfirmacaoLancamento && (
        <div className="fixed inset-0 z-[70] grid place-items-center bg-sus-950/60 p-4 print:hidden backdrop-blur-xs" onClick={() => setModalConfirmacaoLancamento(false)}>
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl animate-in fade-in zoom-in-95 duration-150" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center gap-3 border-b border-sus-900/10 pb-3">
              <div className="grid h-10 w-10 place-items-center rounded-xl bg-teal/10 text-teal">
                <CheckCircle2 className="h-6 w-6" />
              </div>
              <div>
                <p className="font-display text-base font-bold text-sus-950">Confirmar Inclusão na Fila</p>
                <p className="text-xs text-ink/60">Revise os dados da solicitação antes de gravar definitivamente no banco.</p>
              </div>
            </div>

            <div className="space-y-2.5 rounded-xl bg-slate-50 p-4 text-xs">
              <div>
                <span className="font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Paciente</span>
                <p className="text-sm font-bold text-slate-900">{pacienteSelecionado?.nome || pacientesLocais.find((p) => String(p.id) === form.paciente_id)?.nome || buscaPac || "—"}</p>
              </div>
              <div>
                <span className="font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Procedimento</span>
                <p className="font-medium text-slate-800">{form.exame}</p>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <span className="font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Prioridade</span>
                  <p className="font-medium text-slate-800">{PRIO_ROTULO[form.prioridade] || form.prioridade}</p>
                </div>
                <div>
                  <span className="font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Data do Pedido</span>
                  <p className="font-medium text-slate-800">{fmtData(form.data_pedido)}</p>
                </div>
              </div>
              {form.cid_codigo && (
                <div>
                  <span className="font-semibold text-slate-500 uppercase tracking-wide text-[10px]">CID-10</span>
                  <p className="font-medium text-slate-800">{form.cid_codigo}{form.cid_descricao ? ` — ${form.cid_descricao}` : ""}</p>
                </div>
              )}
              <div>
                <span className="font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Justificativa Clínica</span>
                <p className="text-slate-700 italic bg-white p-2 rounded border border-slate-200 mt-0.5 line-clamp-3">{form.justificativa}</p>
              </div>
            </div>

            <div className="mt-5 flex gap-2.5">
              <Button
                type="button"
                variant="outline"
                onClick={() => setModalConfirmacaoLancamento(false)}
                className="flex-1"
                disabled={salvando}
              >
                Voltar e Corrigir
              </Button>
              <Button
                type="button"
                onClick={async () => {
                  setModalConfirmacaoLancamento(false);
                  await salvar();
                }}
                disabled={salvando}
                className="flex-1 bg-teal text-white hover:brightness-110 font-bold"
              >
                {salvando ? "Gravando…" : "Confirmar e Gravar"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {comprovante && (
        <ComprovanteExameModal
          exameId={comprovante.id}
          numeroPedido={comprovante.numero_pedido}
          onClose={() => setComprovante(null)}
        />
      )}

      {modalLeituraQR && (
        <ModalLeituraRapidaQR
          onClose={() => setModalLeituraQR(false)}
          onRecepcaoSucesso={() => carregar(page)}
        />
      )}
      {detalhe && (
        <div className="fixed inset-0 z-[70] grid place-items-center overflow-y-auto bg-sus-950/60 p-4 print:hidden" {...detalheBackdrop}>
          <div className="max-h-[90vh] w-full max-w-full sm:max-w-3xl md:max-w-5xl lg:max-w-6xl xl:max-w-7xl 2xl:max-w-[94vw] overflow-auto rounded-2xl bg-white p-6 shadow-card md:p-8 transition-all duration-200" onClick={(e) => e.stopPropagation()}>
            <div className="mb-5 flex items-center justify-between">
              <p className="flex items-center gap-2 font-display text-lg font-bold text-sus-950">
                <Eye className="h-5 w-5 text-sus-900" /> Detalhes do pedido #{detalhe.id}
              </p>
              <button onClick={fecharDetalhe} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar"><X className="h-4 w-4" /></button>
            </div>
            <div className="grid gap-4 text-sm lg:grid-cols-3">
              <div className="space-y-4 lg:col-span-2">
              <div className="rounded-2xl border border-sus-900/10 p-4">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-sus-900/50">Paciente</p>
                <p className="mt-1 text-base font-bold text-sus-950">{detalhe.paciente_nome}</p>
                <p className="mt-1 text-xs text-ink/75">
                  <span className="font-semibold text-ink/55">Agente de Saúde (ACS):</span>{" "}
                  <span className="font-semibold">{detalhe.paciente_acs?.trim() || "—"}</span>
                </p>
                {(detalhe.paciente_endereco || detalhe.paciente_bairro) && (
                  <p className="mt-1 flex items-center gap-1.5 text-xs text-ink/75">
                    <MapPin className="h-3.5 w-3.5 text-teal shrink-0" />
                    <span>
                      {detalhe.paciente_endereco}
                      {detalhe.paciente_numero ? `, nº ${detalhe.paciente_numero}` : ""}
                      {detalhe.paciente_complemento ? ` (${detalhe.paciente_complemento})` : ""}
                      {detalhe.paciente_bairro ? ` · Bairro ${detalhe.paciente_bairro}` : ""}
                      {detalhe.paciente_municipio ? ` · ${detalhe.paciente_municipio}` : ""}
                    </span>
                  </p>
                )}
                <button onClick={() => setPerfilId(detalhe.paciente_id)} className="mt-2 inline-flex min-h-[44px] items-center gap-1.5 rounded-xl bg-teal/10 px-3 py-2 text-xs font-bold text-teal hover:bg-teal/15">
                  <Eye className="h-4 w-4" /> Ver perfil e demanda reprimida
                </button>
                {(detalhe.posicao || detalhe.posicao_tipo || detalhe.posicao_especialidade) ? (
                  <div className="mt-2.5 flex flex-wrap items-center gap-2">
                    <span className="rounded-lg bg-teal/15 px-2.5 py-1 text-xs font-bold text-teal">
                      Tipo de Fila: {detalhe.posicao_tipo ?? detalhe.posicao}º (de {detalhe.total_tipo ?? detalhe.total_fila ?? "—"}) · {detalhe.grupo_tipo || detalhe.tipo_fila || "Geral"}
                    </span>
                    <span className="rounded-lg bg-sus-900/10 px-2.5 py-1 text-xs font-bold text-sus-900">
                      Especialidade: {detalhe.posicao_especialidade ?? detalhe.posicao}º (de {detalhe.total_especialidade ?? detalhe.total_fila ?? "—"}) · {detalhe.grupo_especialidade || detalhe.nome_especialidade || "Esp."}
                    </span>
                  </div>
                ) : (
                  <p className="mt-1 text-xs text-ink/60">Fora da fila ativa (status {detalhe.status}).</p>
                )}
              </div>
              <div className="rounded-2xl border border-sus-900/10 p-4">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-sus-900/50">Procedimento</p>
                <p className="mt-1 font-display text-base font-bold text-sus-950">{nomeLimpo(detalhe.exame)}</p>
                <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2.5 text-xs md:grid-cols-3">
                  <div><dt className="text-ink/45">Código SIGTAP</dt><dd className="font-semibold">{sigtapDe(detalhe.exame) || detalhe.codigo_procedimento || "—"}</dd></div>
                  <div><dt className="text-ink/45">Número do Pedido</dt><dd className="font-mono font-semibold">{detalhe.numero_pedido || detalhe.codigo_curto || "—"}</dd></div>
                  <div><dt className="text-ink/45">Tipo de fila</dt><dd className="font-semibold">{detalhe.tipo_fila || "—"}</dd></div>
                  <div><dt className="text-ink/45">Tipo / especialidade</dt><dd className="font-semibold">{detalhe.especialidade || "—"}</dd></div>
                  <div><dt className="text-ink/45">Especialidade</dt><dd className="font-semibold">{detalhe.nome_especialidade || "—"}{detalhe.codigo_especialidade ? ` · ${detalhe.codigo_especialidade}` : ""}</dd></div>
                  <div>
                    <dt className="text-ink/45">Prioridade</dt>
                    <dd className="mt-0.5">
                      <span className={`inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-bold leading-none ${prioCor[detalhe.prioridade] ?? "bg-sand"}`}>
                        {PRIO_ROTULO[detalhe.prioridade] ?? detalhe.prioridade}
                      </span>
                    </dd>
                  </div>
                  <div><dt className="text-ink/45">Status</dt><dd className="font-semibold">{detalhe.status}</dd></div>
                  {detalhe.status === "cancelado" && detalhe.motivo_cancelamento ? (
                    <div className="md:col-span-2">
                      <dt className="text-ink/45">Motivo do cancelamento</dt>
                      <dd className="mt-0.5 font-semibold text-red-700">
                        {detalhe.motivo_cancelamento}
                        {detalhe.cancelado_em ? (
                          <span className="ml-1 font-normal text-ink/55">
                            · {fmtData(detalhe.cancelado_em)}{detalhe.cancelado_por ? ` por ${detalhe.cancelado_por}` : ""}
                          </span>
                        ) : null}
                      </dd>
                      {detalhe.alerta_situacao && (
                        <p className="mt-1 text-xs font-semibold text-red-700">
                          Paciente: {detalhe.alerta_situacao}
                          {detalhe.paciente_motivo_situacao ? ` — ${detalhe.paciente_motivo_situacao}` : ""}
                        </p>
                      )}
                      <button
                        type="button"
                        onClick={async () => { await reativar(detalhe.id); setDetalhe(null); }}
                        className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-bold text-emerald-800 hover:bg-emerald-100"
                      >
                        <RotateCcw className="h-3.5 w-3.5" /> Devolver à fila
                      </button>
                    </div>
                  ) : null}
                  <div>
                    <dt className="text-ink/45">Data do pedido (fila)</dt>
                    <dd className="mt-0.5 inline-flex items-center gap-1 font-bold text-amber-950 bg-amber-500/15 border border-amber-600/30 px-2 py-0.5 rounded text-xs">
                      <Calendar className="h-3 w-3 text-amber-800" />
                      {fmtData(detalhe.data_pedido)} {tempoEspera(detalhe.data_pedido) ? `(${tempoEspera(detalhe.data_pedido)})` : ""}
                    </dd>
                  </div>
                  <div><dt className="text-ink/45">Data agendada</dt><dd className="font-semibold">{fmtData(detalhe.data_agendada)}</dd></div>
                  <div><dt className="text-ink/45">Destino</dt><dd className="font-semibold">{detalhe.destino || "—"}</dd></div>
                </dl>
                {detalhe.cid_codigo && (
                  <div className="mt-3 flex items-center gap-2 rounded-xl border border-teal/30 bg-teal/5 p-2.5 text-xs">
                    <ClipboardList className="h-4 w-4 text-teal shrink-0" />
                    <div>
                      <span className="font-bold text-teal">CID-10 {detalhe.cid_codigo}:</span>{" "}
                      <span className="text-sus-950 font-medium">{detalhe.cid_descricao || "Diagnóstico informado"}</span>
                    </div>
                  </div>
                )}
                {detalhe.justificativa && (
                  <p className="mt-2 rounded-xl bg-teal/10 p-3 text-xs text-ink/80">
                    <span className="font-bold text-sus-950">Justificativa do pedido: </span>
                    {detalhe.justificativa}
                  </p>
                )}
                {detalhe.observacoes && (
                  <p className="mt-2 rounded-xl bg-sand/60 px-3 py-2 text-xs text-ink/70">{detalhe.observacoes}</p>
                )}
                <p className="mt-2 break-all text-[11px] text-ink/40" title="Registro completo (legado)">{detalhe.exame}</p>
              </div>
              <ExamesObrigatorios
                exameId={detalhe.id}
                titulo="Exames complementares obrigatórios"
                onAlterou={() => { void carregar(); }}
              />
              <div className="rounded-2xl border border-teal/25 bg-teal/5 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-sus-900/60">Médico solicitante / atendente</p>
                  {(detalhe.criado_por_nome || detalhe.criado_por) && (
                    <span className="text-xs text-ink/70">
                      Inserido na fila por: <b className="text-sus-950 font-bold">{detalhe.criado_por_nome || detalhe.criado_por}</b>
                    </span>
                  )}
                </div>
                <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2.5 text-xs md:grid-cols-3">
                  <div><dt className="text-ink/45">Nome</dt><dd className="font-semibold">{detalhe.medico_nome || "—"}</dd></div>
                  <div><dt className="text-ink/45">CPF</dt><dd className="font-semibold">{detalhe.medico_cpf || "—"}</dd></div>
                  <div><dt className="text-ink/45">CBO</dt><dd className="font-semibold">{detalhe.medico_cbo_codigo ? `${detalhe.medico_cbo_codigo}${detalhe.medico_cbo_descricao ? ` · ${detalhe.medico_cbo_descricao}` : ""}` : "—"}</dd></div>
                </dl>
                {detalhe.justificativa_prioridade ? (
                  <p className="mt-2 rounded-xl bg-white/70 px-3 py-2 text-xs text-ink/70"><b>Justificativa da prioridade:</b> {detalhe.justificativa_prioridade}</p>
                ) : (
                  <p className="mt-2 text-xs text-ink/45">Sem justificativa registrada.</p>
                )}
              </div>
              <div className="rounded-2xl border border-sus-900/10 p-4">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-sus-900/50">Unidade de atendimento</p>
                <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2.5 text-xs md:grid-cols-3">
                  <div className="col-span-2 md:col-span-1"><dt className="text-ink/45">Nome</dt><dd className="font-semibold">{detalhe.unidade_nome || detalhe.destino || "—"}</dd></div>
                  <div><dt className="text-ink/45">CNES</dt><dd className="font-semibold">{detalhe.unidade_cnes || "—"}</dd></div>
                  <div><dt className="text-ink/45">CEP</dt><dd className="font-semibold">{detalhe.unidade_cep || "—"}</dd></div>
                  <div className="col-span-2 md:col-span-3"><dt className="text-ink/45">Endereço completo</dt><dd className="font-semibold">{[detalhe.unidade_endereco, detalhe.unidade_numero ? `Nº ${detalhe.unidade_numero}` : "", detalhe.unidade_bairro, detalhe.unidade_municipio].filter(Boolean).join(" · ") || "—"}</dd></div>
                </dl>
              </div>
              <div className="rounded-2xl border border-sus-900/10 p-4">
                <Timeline pacienteId={detalhe.paciente_id} filtrarProcedimento={detalhe.exame} />
              </div>
              </div>
              <div className="space-y-4">
              <BotaoWhatsApp exameId={detalhe.id} exame={detalhe} variante="card" />
              <div className="rounded-2xl border border-sus-900/10 p-4">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-sus-900/50">Rastreio público</p>
                {detalhe.public_token ? (
                  <>
                    <div className="mt-2 grid place-items-center rounded-xl bg-sand/60 p-3">
                      <img src={qrUrl(linkAcompanhar(detalhe))} alt="QR Code acompanhamento" className="h-48 w-48" loading="lazy" />
                      <p className="mt-2 flex items-center gap-1 text-xs font-semibold text-sus-900"><QrCode className="h-3.5 w-3.5" /> Escaneie para acompanhar</p>
                    </div>
                    <p className="mt-2 break-all rounded-xl bg-sand/60 px-3 py-2 text-xs text-sus-900">{linkAcompanhar(detalhe)}</p>
                    <div className="mt-2 grid grid-cols-2 gap-2">
                      <Button onClick={() => copiar(linkAcompanhar(detalhe))} className="!w-auto"><Copy className="h-4 w-4" /> Copiar link</Button>
                      <button onClick={() => { setComprovante(detalhe); setDetalhe(null); }} className="flex items-center justify-center gap-2 rounded-xl bg-sus-900/10 px-4 py-2.5 text-sm font-semibold text-sus-900 hover:bg-sus-900/15">
                        <Printer className="h-4 w-4" /> Comprovante
                      </button>
                    </div>
                  </>
                ) : (
                  <p className="mt-1 text-xs text-ink/55">Sem token gerado.</p>
                )}
              </div>
              <div className="grid grid-cols-1 gap-2">
                <Button onClick={() => { const id = detalhe.id; setDetalhe(null); abrirModal(id); }} className="!w-auto"><Pencil className="h-4 w-4" /> Editar</Button>
                <button onClick={() => { setDetalhe(null); regenerar(detalhe.id); }} className="flex items-center justify-center gap-2 rounded-xl bg-sus-900/10 px-4 py-2.5 text-sm font-semibold text-sus-900 hover:bg-sus-900/15">
                  <RefreshCw className="h-4 w-4" /> Renovar link
                </button>
              </div>
              </div>
            </div>
          </div>
        </div>
      )}
      {perfilId !== null && (
        <div className="fixed inset-0 z-50 grid place-items-center overflow-y-auto bg-sus-950/50 p-4 print:hidden" {...perfilBackdrop}>
          <div className="max-h-[90vh] w-full max-w-full sm:max-w-2xl md:max-w-4xl lg:max-w-6xl xl:max-w-7xl 2xl:max-w-[94vw] overflow-auto rounded-2xl bg-white p-6 shadow-card md:p-8 transition-all duration-200" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <p className="font-display text-lg font-bold text-sus-950">Perfil do paciente</p>
              <button onClick={() => setPerfilId(null)} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar"><X className="h-4 w-4" /></button>
            </div>
            <PerfilPaciente
              pid={perfilId}
              onVerExame={(id) => {
                tfdExameDetalhe(id).then((item) => {
                  if (item) setDetalhe(item);
                });
              }}
            />
          </div>
        </div>
      )}
      {/* Modal de seleção de colunas para exportação */}
      {exportModal && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4 print:hidden" {...exportBackdrop}>
          <div className="w-full max-w-2xl max-h-[90vh] flex flex-col rounded-2xl bg-white shadow-2xl overflow-hidden" onClick={(e) => e.stopPropagation()}>
            {/* Cabeçalho Fixo (Header / Sticky) com Título e Ações */}
            <div className="border-b border-sus-900/10 p-5 bg-sand/40">
              <div className="flex items-center justify-between mb-3">
                <div>
                  <p className="font-display text-base font-bold text-sus-950">Exportar Fila para Excel (.xlsx)</p>
                  <p className="text-xs text-ink/60">
                    {sel.length > 0 && exportarApenasSel
                      ? `Exportando apenas os ${sel.length} paciente(s) selecionado(s)`
                      : "Exportando todos os registros do filtro ativo"}
                    {" · "}
                    {colunasExport.length} de {COLUNAS_EXPORTACAO.length} colunas selecionadas
                  </p>
                </div>
                <button onClick={() => setExportModal(false)} className="rounded-lg p-2 text-ink/50 hover:bg-sand transition" aria-label="Fechar">
                  <X className="h-4 w-4" />
                </button>
              </div>

              {sel.length > 0 && (
                <div className="mb-3 flex items-center justify-between rounded-xl border border-teal/30 bg-teal/5 px-3.5 py-2 text-xs text-sus-950">
                  <div className="flex items-center gap-2">
                    <CheckCircle2 className="h-4 w-4 text-teal shrink-0" />
                    <span>
                      {exportarApenasSel ? (
                        <>Exportando <strong>apenas os {sel.length} paciente(s) selecionado(s)</strong> na tabela.</>
                      ) : (
                        <>Exportando <strong>todos os registros do filtro ativo</strong> (ignorando a seleção).</>
                      )}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setExportarApenasSel(!exportarApenasSel)}
                    className="font-bold text-teal hover:underline ml-2 whitespace-nowrap"
                  >
                    {exportarApenasSel
                      ? "Alternar para: Exportar todos do filtro"
                      : `Alternar para: Exportar apenas selecionados (${sel.length})`}
                  </button>
                </div>
              )}

              {/* Botões de Ação Permanentes no Topo */}
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setColunasExport(COLUNAS_EXPORTACAO.map((c) => c.id))}
                  className="rounded-xl border border-sus-900/20 bg-white px-3 py-1.5 text-xs font-semibold text-sus-900 hover:bg-sand transition"
                >
                  Selecionar Todas
                </button>
                <button
                  type="button"
                  onClick={() => setColunasExport(COLUNAS_EXPORTACAO.filter((c) => c.padrao).map((c) => c.id))}
                  className="rounded-xl border border-sus-900/20 bg-white px-3 py-1.5 text-xs font-semibold text-sus-900 hover:bg-sand transition"
                >
                  Padrão
                </button>
                <button
                  type="button"
                  onClick={() => setColunasExport([])}
                  className="rounded-xl border border-sus-900/15 bg-white px-3 py-1.5 text-xs font-semibold text-ink/70 hover:bg-sand transition"
                >
                  Limpar
                </button>

                <div className="ml-auto">
                  <ExportarExcel
                    url="/api/tfd/exames/exportar"
                    arquivo={sel.length > 0 && exportarApenasSel ? `fila_selecionados_${sel.length}` : "fila_procedimentos"}
                    params={{
                      status: filtro || undefined,
                      q: q.trim() || undefined,
                      prioridade: prio || undefined,
                      tipo_fila: tipoFila.trim() || undefined,
                      excluir_laboratorio: true,
                      procedimento: proc.trim() || undefined,
                      codigo_especialidade: espCbo.trim() || filtroCbo.trim() || undefined,
                      destino: dest.trim() || undefined,
                      unidade_id: filtroUnidadeId ? Number(filtroUnidadeId) : undefined,
                      data_de: de || undefined,
                      data_ate: ate || undefined,
                      idade_min: idadeMin.trim() ? Number(idadeMin) : undefined,
                      idade_max: idadeMax.trim() ? Number(idadeMax) : undefined,
                      meus: soMeus || undefined,
                      ordenacao: ordem,
                      colunas: colunasExport.join(","),
                      ids: (sel.length > 0 && exportarApenasSel) ? sel.join(",") : undefined,
                    }}
                    rotulo={sel.length > 0 && exportarApenasSel ? `Exportar ${sel.length} selecionado(s)` : "Baixar / Exportar Excel"}
                    className="inline-flex min-h-[38px] items-center gap-2 rounded-xl bg-teal px-4 py-2 text-xs font-bold text-white shadow-sm hover:brightness-110 transition disabled:opacity-50"
                  />
                </div>
              </div>
            </div>

            {/* Grid Responsivo de 2 Colunas com Altura Máxima Contida */}
            <div className="max-h-[60vh] overflow-y-auto p-5">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {COLUNAS_EXPORTACAO.map((col) => {
                  const marcada = colunasExport.includes(col.id);
                  return (
                    <label
                      key={col.id}
                      className={`flex cursor-pointer items-center gap-3 rounded-xl border p-3 transition text-sm ${
                        marcada
                          ? "border-teal/40 bg-teal/5 text-sus-950 font-semibold"
                          : "border-sus-900/10 bg-white text-ink/75 hover:bg-sand/60"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={marcada}
                        onChange={(e) => {
                          setColunasExport((prev) =>
                            e.target.checked ? [...prev, col.id] : prev.filter((c) => c !== col.id)
                          );
                        }}
                        className="h-4 w-4 accent-teal rounded cursor-pointer"
                      />
                      <span className="truncate">{col.label}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            {/* Rodapé informativo discreto */}
            <div className="border-t border-sus-900/10 px-5 py-3 bg-sand/20 flex items-center justify-between text-xs text-ink/50">
              <span>{colunasExport.length} colunas selecionadas para exportação</span>
              <button
                type="button"
                onClick={() => setExportModal(false)}
                className="text-xs font-semibold text-ink/70 hover:text-sus-950"
              >
                Fechar
              </button>
            </div>
          </div>
        </div>
      )}

      {modalInelegiveisAberto && (
        <ModalPedidosInelegiveis
          aberto={modalInelegiveisAberto}
          onClose={() => setModalInelegiveisAberto(false)}
          onSuccess={() => {
            setToast("Baixa realizada com sucesso nos pedidos inelegíveis!");
            carregar(page);
          }}
          tipoFila="tfd"
          titulo="Auditoria & Baixa de Pedidos Inelegíveis (TFD)"
        />
      )}
    </div>
  );
}

function ComprovanteCheck({ token }: { token: string }) {
  const [msg, setMsg] = useState("");
  useEffect(() => {
    tfdConsultarExamePublico(token).then(
      () => setMsg(""),
      () => setMsg("Link público indisponível no momento.")
    );
  }, [token]);
  if (!msg) return null;
  return <p className="mt-2 text-center text-xs text-red-600 print:hidden">{msg}</p>;
}
