import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Bus,
  CalendarDays,
  Check,
  CheckCircle2,
  ChevronsLeft,
  ChevronsRight,
  Clock,
  Copy,
  FileDown,
  FileText,
  MessageCircle,
  Pencil,
  Plus,
  Printer,
  ReceiptText,
  Repeat2,
  RotateCcw,
  Sparkles,
  Trash2,
  UserPlus,
  UserX,
  X,
  XCircle,
} from "lucide-react";
import { useAuth } from "../../hooks/useAuth";
import {
  tfdAddPassageiro,
  tfdAtualizarConfirmacaoPassageiro,
  tfdAtualizarFilaViagem,
  tfdAtualizarFilaViagemLote,
  tfdAtualizarViagem,
  tfdCriarFilaViagem,
  tfdCriarViagem,
  tfdDestinos,
  tfdEnviarWhatsAppConfirmacaoPassageiro,
  tfdExcluirFilaViagem,
  tfdExcluirViagem,
  tfdFaturarDeslocamento,
  tfdFilaViagem,
  tfdMotoristas,
  tfdObterViagem,
  tfdPacientes,
  tfdCandidatosPuxar,
  tfdDisponibilidade,
  tfdIgnorarAgendados,
  tfdPuxarAgendados,
  tfdRemoverPassageiro,
  tfdSugestao,
  tfdSemana,
  tfdTrocarVeiculoViagem,
  tfdUnidadesHistoricoViagens,
  tfdOrdemCirculacaoBlob,
  tfdOrdemCirculacaoDados,
  fetchQuadroFiltros,
  saveQuadroFiltros,
  pagData,
  type OrdemCirculacaoDados,
  type Destino,
  type DiaDestino,
  type DiaSemana,
  type DiaViagem,
  type CandidatoPuxar,
  type DiaPassageiro,
  type FrotaDia,
  type Motorista,
  type Paciente,
  type ViagemFila,
} from "../../services/api";
import { Button, Card, Input, Label, Select } from "../../components/ui/primitives";
import { useUndo } from "../../components/UndoToast";
import { useConfirm } from "../../components/ConfirmDialog";
import JustificativaCancelamentoModal, {
  comporJustificativaCancelamento,
  type JustificativaCancelamentoValor,
} from "../../components/JustificativaCancelamentoModal";
import { useBackdropClose } from "../../hooks/useBackdropClose";
import { rotuloPrioridade } from "../../utils/rotulos";
import { incluiBusca, normalizarBusca } from "../../utils/busca";
import { retornoAutomatico, useDisponibilidade } from "../../hooks/useDisponibilidade";
import BuscaPacienteAutocomplete from "../../components/BuscaPacienteAutocomplete";
import ImportarViagensWordModal from "../../components/ImportarViagensWordModal";
import ViagensRecorrentesModal from "../../components/ViagensRecorrentesModal";
import { copiarTextoClipboard } from "../../utils/clipboard";
import { salvarViagemComConfirmacao } from "../../utils/viagemConflito";

function hojeISO(): string {
  return new Date().toISOString().slice(0, 10);
}
function somaDias(iso: string, n: number): string {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + n);
  return d.toISOString().slice(0, 10);
}
function fmtDia(iso: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(iso) ? iso.split("-").reverse().join("/") : iso;
}
function fmtNasc(s: string | null): string {
  if (!s) return "—";
  const b = s.slice(0, 10);
  return /^\d{4}-\d{2}-\d{2}$/.test(b) ? b.split("-").reverse().join("/") : "—";
}
const normDest = (s: string) => (s || "").trim().toUpperCase();

const PRIOS = [
  { value: "rotina", rotulo: "Eletivo" },
  { value: "urgente", rotulo: "Priorizado" },
];

const vazioFila = {
  paciente_id: "", destino: "", unidade: "", tratamento: "",
  data_consulta: "", hora_consulta: "", acompanhante: false,
  acompanhante_id: "", acompanhante_nome: "", acompanhante_cpf: "",
  prioridade: "rotina", observacoes: "",
  // Segunda etapa visível do fluxo: agendamento expandido ou só fila.
  agendar: false,
};

const NOMES_DIA = ["SEG", "TER", "QUA", "QUI", "SEX", "SÁB", "DOM"];

/** Status exibido: a viagem concluída já aconteceu ("realizada"). */
function rotuloStatusViagem(status: string): string {
  return status === "concluida" ? "realizada" : status;
}

/** Nome dinâmico da viagem p/ cards e modais (nunca exibe só a placa). */
function nomeViagem(v: { destino: string; hora_saida: string; id: number }): string {
  const dest = (v.destino || "A definir").trim() || "A definir";
  const hora = (v.hora_saida || "").trim() || "s/ horário";
  return `Viagem - ${dest} - ${hora}`;
}

/** Seletor de motorista com "A definir" + cadastro + manual. */
function CampoMotorista({
  motoristas, motoristaId, motoristaNome, onMudar,
}: {
  motoristas: Motorista[];
  motoristaId: string;
  motoristaNome: string;
  onMudar: (id: string, nome: string) => void;
}) {
  if (motoristaId === "__manual__") {
    return (
      <div className="flex gap-1">
        <Input
          value={motoristaNome}
          onChange={(e) => onMudar("__manual__", e.target.value)}
          placeholder="Digite o nome do motorista"
          className="!py-1.5 text-[11px]"
        />
        <button
          onClick={() => onMudar("", "")}
          className="rounded-lg border border-sus-900/15 px-2 py-1.5 text-[10px] font-semibold"
          title="Voltar à lista"
        >
          Lista
        </button>
      </div>
    );
  }
  return (
    <Select
      value={motoristaId}
      onChange={(e) => {
        const v = e.target.value;
        if (v === "__manual__") {
          onMudar("__manual__", motoristaNome);
          return;
        }
        const m = motoristas.find((x) => String(x.id) === v);
        onMudar(v, m ? m.nome : "");
      }}
      className="!h-8 !py-1 text-[11px]"
    >
      <option value="">A definir</option>
      {motoristas.filter((m) => m.ativo).map((m) => (
        <option key={m.id} value={m.id}>{m.nome}</option>
      ))}
      <option value="__manual__">Outro (digitar)…</option>
    </Select>
  );
}

export default function QuadroViagens() {
  const { confirmar } = useConfirm();
  const { can, retroativoBloqueado, podeEditarPassadas, podeAlterarPassageirosPassadas } = useAuth();
  const { notificarUndo } = useUndo();
  const RETRO_MSG = "Seu perfil não possui permissão para realizar lançamentos com datas retroativas.";
  const PASSADA_MSG = "Seu perfil não possui permissão para alterar viagens de datas passadas.";
  const hoje = hojeISO();
  const podeEditar = can("tfd_viagens");
  // Gestão de frota restrita: vê o quadro e gerencia veículos/motoristas, sem PII de pacientes.
  const podeGerirFrota = podeEditar || can("tfd_frota_gestao");
  const podeVerPacientes = podeEditar;
  const podeFaturar = can("tfd_faturamento");
  const [dia, setDia] = useState(hojeISO());
  // Quantidade de dias visíveis na grade (desktop padrão 5; mobile sempre 1).
  const [qtdDias, setQtdDias] = useState(5);
  const [semana, setSemana] = useState<DiaSemana[]>([]);
  const [frota, setFrota] = useState<FrotaDia[]>([]);
  const [fila, setFila] = useState<ViagemFila[]>([]);
  const [buscaDestino, setBuscaDestino] = useState("");
  const [buscaPsf, setBuscaPsf] = useState("");
  // Filtros avançados da visão semanal (persistidos por operador).
  const [filtroDia, setFiltroDia] = useState("");
  const [agrupFila, setAgrupFila] = useState<"destino" | "data">("destino");
  const [prefsProntas, setPrefsProntas] = useState(false);
  // Mobile (<=768px): grade semanal vira Visão Diária (1 dia por vez).
  const [ehMobile, setEhMobile] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(max-width: 767px)").matches,
  );
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 767px)");
    const fn = (e: MediaQueryListEvent) => setEhMobile(e.matches);
    mq.addEventListener("change", fn);
    return () => mq.removeEventListener("change", fn);
  }, []);
  const [pacientes, setPacientes] = useState<Paciente[]>([]);
  const [buscaPac, setBuscaPac] = useState("");
  const [modalFila, setModalFila] = useState(false);
  const [modalImportarWord, setModalImportarWord] = useState(false);
  const [modalRecorrentes, setModalRecorrentes] = useState(false);
  const [editFila, setEditFila] = useState<number | null>(null);
  const [formFila, setFormFila] = useState(vazioFila);
  const [buscaAcomp, setBuscaAcomp] = useState("");
  const [destinoDropdownAberto, setDestinoDropdownAberto] = useState(false);
  // Gestão direta da viagem no card semanal.
  const [editViagem, setEditViagem] = useState<DiaViagem | null>(null);
  const [formViagem, setFormViagem] = useState({ destino: "", data_viagem: "", hora_saida: "", hora_retorno: "", motorista: "", motorista_id: "", status: "", observacoes: "" });
  const [formViagemOriginal, setFormViagemOriginal] = useState(formViagem);
  const [destinos, setDestinos] = useState<Destino[]>([]);
  const [trocaVeiculo, setTrocaVeiculo] = useState<DiaViagem | null>(null);
  const [trocaVeiculoId, setTrocaVeiculoId] = useState("");
  const [trocaMotorista, setTrocaMotorista] = useState("");
  const [trocaMotoristaId, setTrocaMotoristaId] = useState("");
  const [excluirViagem, setExcluirViagem] = useState<DiaViagem | null>(null);
  const [filaCancelarAlvo, setFilaCancelarAlvo] = useState<ViagemFila | null>(null);
  const [filaCancelando, setFilaCancelando] = useState(false);
  const [removerFilaAlvo, setRemoverFilaAlvo] = useState<{
    vid: number;
    passId: number;
    paciente: string;
  } | null>(null);
  const [removendoFila, setRemovendoFila] = useState(false);
  const [reagendar, setReagendar] = useState<{
    vid: number; origem: string; destino: string;
    nome: string; passageiros: number;
    hora_saida: string; hora_retorno: string;
    conflitoVeiculo: string | null; conflitoMotorista: string | null;
  } | null>(null);
  const [reagendando, setReagendando] = useState(false);
  const [puxarAberto, setPuxarAberto] = useState(false);
  const [candidatos, setCandidatos] = useState<CandidatoPuxar[]>([]);
  const [selCand, setSelCand] = useState<Set<number>>(new Set());
  const [candLoading, setCandLoading] = useState(false);
  const [ignorandoPuxar, setIgnorandoPuxar] = useState(false);
  const [buscaFilaAddPax, setBuscaFilaAddPax] = useState("");
  const [selFila, setSelFila] = useState<number | null>(null);
  const [selecionadasFila, setSelecionadasFila] = useState<Set<number>>(new Set());
  const [modalLoteFila, setModalLoteFila] = useState(false);
  const [formLoteFila, setFormLoteFila] = useState({
    destino: "",
    unidade: "",
    data_consulta: "",
    status: "",
    prioridade: "",
  });
  const [salvandoLoteFila, setSalvandoLoteFila] = useState(false);
  const [alocandoEm, setAlocandoEm] = useState<string | null>(null);
  const [novoVeiculo, setNovoVeiculo] = useState({ veiculo_id: "", motorista: "", motorista_id: "", hora: "", retorno: "" });
  const [motoristas, setMotoristas] = useState<Motorista[]>([]);
  const [novoDestino, setNovoDestino] = useState("");
  const [historicoUnidades, setHistoricoUnidades] = useState<string[]>([]);
  const [sugestao, setSugestao] = useState<Record<string, string>>({});
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  const [arrastando, setArrastando] = useState<string | null>(null);
  const [menuPassageiro, setMenuPassageiro] = useState<{
    vid: number;
    pid: number;
    p: DiaPassageiro;
  } | null>(null);
  const [enviandoWa, setEnviandoWa] = useState(false);
  const [visualizarOrdem, setVisualizarOrdem] = useState<DiaViagem | null>(null);
  const [ordemDados, setOrdemDados] = useState<OrdemCirculacaoDados | null>(null);
  const [ordemCarregando, setOrdemCarregando] = useState(false);
  const [ordemErro, setOrdemErro] = useState("");

  async function abrirOrdem(v: DiaViagem) {
    setVisualizarOrdem(v);
    setOrdemDados(null);
    setOrdemErro("");
    setOrdemCarregando(true);
    try {
      setOrdemDados(await tfdOrdemCirculacaoDados(v.id));
    } catch {
      setOrdemErro("Não foi possível carregar os dados da Ordem de Circulação.");
    } finally {
      setOrdemCarregando(false);
    }
  }
  const [orgViagem, setOrgViagem] = useState<{
    modo: "criar" | "vincular";
    viagemId?: number;
    data_viagem: string;
    destino: string;
    hora_saida: string;
    hora_retorno: string;
    veiculo_id: string;
    motorista_id: string;
    motorista: string;
    observacoes: string;
    candidatos: ViagemFila[];
    selecionados: Set<number>;
    motivoSugestao?: string;
  } | null>(null);
  const [salvandoOrg, setSalvandoOrg] = useState(false);
  const [addPaxViagem, setAddPaxViagem] = useState<DiaViagem | null>(null);
  const [addPaxForm, setAddPaxForm] = useState({
    paciente_id: "",
    tratamento: "",
    unidade: "",
    hora_consulta: "",
    observacoes: "",
    acompanhante: false,
    acompanhante_id: "",
    acompanhante_nome: "",
    acompanhante_cpf: "",
  });
  const [salvandoAddPax, setSalvandoAddPax] = useState(false);

  const viagemDirty = useMemo(
    () => !!editViagem && JSON.stringify(formViagem) !== JSON.stringify(formViagemOriginal),
    [editViagem, formViagem, formViagemOriginal],
  );
  // Viagem já ocorrida: dados (motorista/veículo/status) podem ser corrigidos,
  // mas remover/alterar passageiros exige a tela exclusiva de viagens passadas.
  const passageirosPassadaBloqueados =
    !!editViagem && editViagem.data_viagem < hoje && !podeAlterarPassageirosPassadas;
  const acompanhantesViagem = useMemo(
    () =>
      editViagem
        ? editViagem.passageiros.filter(
            (p) => p.presente && ((p.acompanhante || "").trim() !== "" || p.acompanhante_id)
          ).length
        : 0,
    [editViagem]
  );
  const viagemBackdrop = useBackdropClose({
    onClose: () => setEditViagem(null),
    aberto: !!editViagem,
    isDirty: viagemDirty,
  });

  useEffect(() => {
    if (visualizarOrdem) {
      document.body.classList.add("imprimindo-ordem");
    } else {
      document.body.classList.remove("imprimindo-ordem");
    }
    return () => {
      document.body.classList.remove("imprimindo-ordem");
    };
  }, [visualizarOrdem]);

  const dataCriacao = alocandoEm
    ? (alocandoEm.startsWith("nova:") ? alocandoEm.slice(5) : alocandoEm.split("|")[0])
    : "";
  const { disp: dispCriacao } = useDisponibilidade(
    dataCriacao, novoVeiculo.hora, novoVeiculo.retorno, null, alocandoEm !== null,
  );
  const veiculosLivresCriacao = dispCriacao
    ? dispCriacao.veiculos.filter((f) => f.disponivel && f.status !== "manutencao" && !f.ocupado_por)
    : frota.filter((f) => f.status === "disponivel");
  const motoristasLivresCriacao = dispCriacao
    ? motoristas.filter((m) => dispCriacao.motoristas.find((d) => d.id === m.id)?.disponivel !== false)
    : motoristas;
  const { disp: dispOrg } = useDisponibilidade(
    orgViagem?.data_viagem ?? "",
    orgViagem?.hora_saida ?? "",
    orgViagem?.hora_retorno ?? "",
    orgViagem?.viagemId ?? null,
    orgViagem !== null,
  );
  const veiculosLivresOrg = dispOrg
    ? dispOrg.veiculos.filter((f) => (orgViagem?.veiculo_id && String(f.id) === String(orgViagem.veiculo_id)) || (f.disponivel && f.status !== "manutencao" && !f.ocupado_por))
    : frota.filter((f) => (orgViagem?.veiculo_id && String(f.id) === String(orgViagem.veiculo_id)) || f.status === "disponivel");
  const motoristasLivresOrg = dispOrg
    ? motoristas.filter((m) => (orgViagem?.motorista_id && String(m.id) === String(orgViagem.motorista_id)) || dispOrg.motoristas.find((d) => d.id === m.id)?.disponivel !== false)
    : motoristas;
  // Edição: disponibilidade da janela editada (ignora a própria viagem).
  const { disp: dispEdicao } = useDisponibilidade(
    formViagem.data_viagem, formViagem.hora_saida, formViagem.hora_retorno,
    editViagem?.id ?? null, editViagem !== null,
  );
  const motoristasLivresEdicao = dispEdicao
    ? motoristas.filter((m) => dispEdicao.motoristas.find((d) => d.id === m.id)?.disponivel !== false
      || String(m.id) === String(formViagem.motorista_id))
    : motoristas;
  // Troca: disponibilidade da janela da viagem (ignora ela própria).
  const { disp: dispTroca } = useDisponibilidade(
    trocaVeiculo?.data_viagem ?? "", trocaVeiculo?.hora_saida ?? "",
    trocaVeiculo?.hora_retorno ?? "", trocaVeiculo?.id ?? null, trocaVeiculo !== null,
  );
  const veiculosLivresTroca = dispTroca
    ? dispTroca.veiculos.filter((f) => (String(f.id) === String(trocaVeiculo?.veiculo_id)) || (f.disponivel && f.status !== "manutencao" && !f.ocupado_por))
    : frota.filter((f) => (String(f.id) === String(trocaVeiculo?.veiculo_id)) || f.status === "disponivel");
  const motoristasLivresTroca = dispTroca
    ? motoristas.filter((m) => dispTroca.motoristas.find((d) => d.id === m.id)?.disponivel !== false
      || String(m.id) === String(trocaMotoristaId))
    : motoristas;

  const diasSemana = useMemo(
    () => Array.from({ length: ehMobile ? 1 : qtdDias }, (_, i) => somaDias(dia, i)),
    [dia, ehMobile, qtdDias]
  );

  async function recarregar(ini = dia) {
    try {
      if (podeVerPacientes) {
        const [sem, fl] = await Promise.all([
          tfdSemana(ini),
          tfdFilaViagem({
            destino: buscaDestino.trim() || undefined,
            psf: buscaPsf.trim() || undefined,
          }),
        ]);
        setSemana(sem.dias);
        setFrota(sem.frota);
        setFila(fl);
      } else {
        const sem = await tfdSemana(ini);
        setSemana(sem.dias);
        setFrota(sem.frota);
        setFila([]);
      }
    } catch {
      setErro("Falha ao carregar quadro.");
    }
  }

  useEffect(() => {
    tfdPacientes("").then((r) => setPacientes(pagData<Paciente>(r))).catch(() => {});
    tfdMotoristas({ limit: 200 }).then((r) => setMotoristas(pagData<Motorista>(r))).catch(() => {});
    tfdDestinos(1, 500).then((r) => setDestinos(pagData<Destino>(r))).catch(() => {});
    tfdUnidadesHistoricoViagens().then(setHistoricoUnidades).catch(() => {});
  }, []);

  useEffect(() => {
    recarregar().catch(() => setErro("Falha ao carregar quadro."));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dia]);

  // Restaura os filtros da visão semanal salvos no perfil do operador (1x).
  useEffect(() => {
    fetchQuadroFiltros()
      .then((p) => {
        if (p.data) setFiltroDia(p.data);
        if (p.destino) setBuscaDestino(p.destino);
        if (p.psf) setBuscaPsf(p.psf);
        if (p.agrupamento === "data" || p.agrupamento === "destino") setAgrupFila(p.agrupamento);
      })
      .catch(() => {})
      .finally(() => setPrefsProntas(true));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Persiste filtros por operador (debounce p/ não gravar a cada tecla).
  useEffect(() => {
    if (!prefsProntas) return;
    const t = setTimeout(() => {
      saveQuadroFiltros(filtroDia, buscaDestino.trim().toUpperCase(), agrupFila, buscaPsf.trim().toUpperCase()).catch(() => {});
    }, 600);
    return () => clearTimeout(t);
  }, [filtroDia, buscaDestino, buscaPsf, agrupFila, prefsProntas]);

  const filtroBuscaMountRef = useRef(true);
  useEffect(() => {
    if (filtroBuscaMountRef.current) {
      filtroBuscaMountRef.current = false;
      return;
    }
    const t = setTimeout(() => recarregar().catch(() => {}), 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [buscaDestino, buscaPsf]);

  const filaAguardando = fila.filter((f) => f.status === "aguardando");

  function destinoCompativel(destFila: string, destVeiculo: string): boolean {
    return normDest(destFila) === normDest(destVeiculo);
  }
  function msgDestino(destFila: string): string {
    return `O paciente só pode ser alocado em veículos cadastrados para o mesmo destino (ex: ${destFila}).`;
  }

  function dragFila(e: React.DragEvent, fid: number) {
    e.dataTransfer.setData("text/fila", String(fid));
    setArrastando(`fila:${fid}`);
  }
  function dragPass(e: React.DragEvent, vid: number, pid: number) {
    e.dataTransfer.setData("text/pass", `${vid}:${pid}`);
    setArrastando(`pass:${vid}:${pid}`);
  }
  function dragViagem(e: React.DragEvent, v: DiaViagem, origem: string) {
    e.dataTransfer.setData("text/viagem", JSON.stringify({ vid: v.id, origem }));
    e.dataTransfer.effectAllowed = "move";
    setArrastando(`viag:${v.id}:${origem}`);
  }
  function viagemArrastada(): { vid: number; origem: string } | null {
    if (!arrastando?.startsWith("viag:")) return null;
    const [, vid, origem] = arrastando.split(":");
    const n = Number(vid);
    if (!n || !/^\d{4}-\d{2}-\d{2}$/.test(origem || "")) return null;
    return { vid: n, origem };
  }
  function destinoArrastado(): string | null {
    if (!arrastando) return null;
    if (arrastando.startsWith("fila:")) {
      return fila.find((x) => x.id === Number(arrastando.slice(5)))?.destino ?? null;
    }
    const [vid, pid] = arrastando.slice(5).split(":").map(Number);
    for (const d of semana) {
      for (const v of d.destinos.flatMap((x) => x.viagens)) {
        if (v.id === vid && v.passageiros.some((p) => p.id === pid)) return v.destino;
      }
    }
    return null;
  }

  async function alocar(fid: number, vid: number, destVeiculo: string) {
    let viagemAlvo: DiaViagem | undefined;
    for (const d of semana) {
      viagemAlvo = d.destinos.flatMap((x) => x.viagens).find((v) => v.id === vid);
      if (viagemAlvo) break;
    }
    if (viagemAlvo && viagemAlvo.data_viagem < hoje && !podeAlterarPassageirosPassadas) {
      setErro(PASSADA_MSG);
      setArrastando(null);
      return;
    }
    const f = fila.find((x) => x.id === fid);
    if (!f) return;
    if (!destinoCompativel(f.destino, destVeiculo)) {
      setErro(msgDestino(f.destino));
      setArrastando(null);
      return;
    }
    if (viagemAlvo?.passageiros?.some((x) => x.paciente_id === f.paciente_id)) {
      setErro(`${f.paciente_nome} já está nesta viagem.`);
      setArrastando(null);
      return;
    }
    setErro("");
    try {
      const criado = await tfdAddPassageiro(vid, {
        paciente_id: f.paciente_id,
        acompanhante: f.acompanhante_nome || (f.acompanhante ? "Sim" : ""),
        acompanhante_id: f.acompanhante_id ?? null,
        acompanhante_cpf: f.acompanhante_cpf || "",
        viagem_fila_id: f.id,
        tratamento: f.tratamento,
        unidade: f.unidade,
        hora_consulta: f.hora_consulta,
        observacoes: f.observacoes || "",
      });
      setSelFila(null);
      await recarregar();
      notificarUndo({
        titulo: `${f.paciente_nome} alocado(a).`,
        descricao: "Desfazer devolve o paciente à fila de espera.",
        onUndo: async () => {
          await tfdRemoverPassageiro(vid, criado.id);
          await recarregar();
        },
      });
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao alocar.";
      setErro(msg);
    } finally {
      setArrastando(null);
    }
  }

  async function mover(vidOrigem: number, passId: number, vidDestino: number, destDestino: string) {
    if (vidOrigem === vidDestino) return;
    setErro("");
    try {
      let origem: DiaViagem | undefined;
      let destinoViagem: DiaViagem | undefined;
      for (const d of semana) {
        if (!origem) origem = d.destinos.flatMap((x) => x.viagens).find((v) => v.id === vidOrigem);
        if (!destinoViagem) destinoViagem = d.destinos.flatMap((x) => x.viagens).find((v) => v.id === vidDestino);
        if (origem && destinoViagem) break;
      }
      if (((origem && origem.data_viagem < hoje) || (destinoViagem && destinoViagem.data_viagem < hoje)) && !podeAlterarPassageirosPassadas) {
        setErro(PASSADA_MSG);
        return;
      }
      const p = origem?.passageiros.find((x) => x.id === passId);
      if (!p || !origem) return;
      if (!destinoCompativel(origem.destino, destDestino)) {
        setErro(msgDestino(origem.destino));
        return;
      }
      if (destinoViagem?.passageiros?.some((x) => x.paciente_id === p.paciente_id)) {
        setErro(`${p.paciente_nome} já está na viagem de destino.`);
        return;
      }
      const criado = await tfdAddPassageiro(vidDestino, {
        paciente_id: p.paciente_id,
        acompanhante: p.acompanhante,
        acompanhante_id: p.acompanhante_id ?? null,
        acompanhante_cpf: p.acompanhante_cpf ?? "",
        tratamento: p.tratamento,
        unidade: p.unidade,
        hora_consulta: p.hora_consulta,
        observacoes: p.observacoes || "",
      });
      await tfdRemoverPassageiro(vidOrigem, passId);
      await recarregar();
      notificarUndo({
        titulo: "Passageiro movido.",
        descricao: `Desfazer retorna ${p.paciente_nome} à viagem de origem.`,
        onUndo: async () => {
          await tfdAddPassageiro(vidOrigem, {
            paciente_id: p.paciente_id,
            acompanhante: p.acompanhante,
            acompanhante_id: p.acompanhante_id ?? null,
            acompanhante_cpf: p.acompanhante_cpf ?? "",
            viagem_fila_id: p.viagem_fila_id ?? null,
            tratamento: p.tratamento,
            unidade: p.unidade,
            hora_consulta: p.hora_consulta,
            observacoes: p.observacoes || "",
          }).catch(() => null);
          await tfdRemoverPassageiro(vidDestino, criado.id).catch(() => null);
          await recarregar();
        },
      });
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao mover.";
      setErro(msg);
    } finally {
      setArrastando(null);
    }
  }

  async function devolver(vid: number, passId: number) {
    setErro("");
    let snap: DiaPassageiro | null = null;
    let viagemAlvo: DiaViagem | undefined;
    for (const d of semana) {
      for (const v of d.destinos.flatMap((x) => x.viagens)) {
        if (v.id !== vid) continue;
        viagemAlvo = v;
        const achou = v.passageiros.find((x) => x.id === passId);
        if (achou) { snap = achou; break; }
      }
      if (snap) break;
    }
    if (viagemAlvo && viagemAlvo.data_viagem < hoje && !podeAlterarPassageirosPassadas) {
      setErro(PASSADA_MSG);
      setArrastando(null);
      return;
    }
    try {
      await tfdRemoverPassageiro(vid, passId);
      await recarregar();
      if (snap) {
        const s2: DiaPassageiro = snap;
        notificarUndo({
          titulo: "Devolvido à fila de espera.",
          descricao: `Desfazer realoca ${s2.paciente_nome} na viagem.`,
          onUndo: async () => {
            await tfdAddPassageiro(vid, {
              paciente_id: s2.paciente_id,
              acompanhante: s2.acompanhante,
              acompanhante_id: s2.acompanhante_id ?? null,
              acompanhante_cpf: s2.acompanhante_cpf ?? "",
              viagem_fila_id: s2.viagem_fila_id ?? null,
              tratamento: s2.tratamento,
              unidade: s2.unidade,
              hora_consulta: s2.hora_consulta,
              observacoes: s2.observacoes || "",
            });
            await recarregar();
          },
        });
      } else {
        setOk("Devolvido à fila de espera.");
      }
    } catch {
      setErro("Falha ao devolver.");
    } finally {
      setArrastando(null);
    }
  }

  async function removerDaFila(vid: number, passId: number) {
    const p = semana
      .flatMap((d) => d.destinos.flatMap((x) => x.viagens))
      .find((v) => v.id === vid)
      ?.passageiros.find((x) => x.id === passId);
    setRemoverFilaAlvo({ vid, passId, paciente: p?.paciente_nome || "paciente" });
  }

  async function confirmarRemocaoDaFila(valor: JustificativaCancelamentoValor) {
    if (!removerFilaAlvo) return;
    const { vid, passId } = removerFilaAlvo;
    setRemovendoFila(true);
    setErro("");
    try {
      await tfdRemoverPassageiro(
        vid,
        passId,
        "remover_fila",
        comporJustificativaCancelamento(valor),
      );
      setRemoverFilaAlvo(null);
      await recarregar();
      setOk("Paciente removido da viagem e da fila.");
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao remover da fila.";
      setErro(msg);
    } finally {
      setRemovendoFila(false);
    }
  }

  async function confirmarExclusaoFila(valor: JustificativaCancelamentoValor) {
    if (!filaCancelarAlvo) return;
    const alvo = filaCancelarAlvo;
    setFilaCancelando(true);
    setErro("");
    try {
      await tfdExcluirFilaViagem(alvo.id, comporJustificativaCancelamento(valor));
      setFilaCancelarAlvo(null);
      await recarregar();
      setOk("Solicitação removida da fila de viagens.");
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao excluir da fila.";
      setErro(msg);
    } finally {
      setFilaCancelando(false);
    }
  }

  async function alterarStatusPresenca(vid: number, passId: number, novoStatus: string) {
    setErro("");
    try {
      const atualizado = await tfdAtualizarConfirmacaoPassageiro(vid, passId, novoStatus);
      const statusFinal = atualizado?.status_confirmacao || novoStatus;
      const confirmadoEm = atualizado?.confirmado_em ?? (statusFinal === "confirmado" ? new Date().toISOString() : null);

      setEditViagem((prev) => {
        if (!prev || prev.id !== vid) return prev;
        const passageiros = prev.passageiros.map((p) =>
          p.id === passId
            ? { ...p, status_confirmacao: statusFinal, confirmado_em: confirmadoEm }
            : p
        );
        return {
          ...prev,
          passageiros,
          confirmados: passageiros.filter((p) => p.status_confirmacao === "confirmado").length,
          pendentes: passageiros.filter((p) => !p.status_confirmacao || p.status_confirmacao === "pendente").length,
          desistencias: passageiros.filter(
            (p) => p.status_confirmacao && p.status_confirmacao !== "confirmado" && p.status_confirmacao !== "pendente"
          ).length,
        };
      });

      if (menuPassageiro && menuPassageiro.pid === passId) {
        setMenuPassageiro((prev) =>
          prev
            ? {
                ...prev,
                p: { ...prev.p, status_confirmacao: statusFinal, confirmado_em: confirmadoEm },
              }
            : null
        );
      }

      await recarregar();
      setOk(`Status de presença atualizado para "${statusFinal}".`);
    } catch (e: unknown) {
      const msg =
        (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ??
        "Falha ao atualizar status de presença.";
      setErro(msg);
    }
  }

  async function enviarWhatsAppPassageiro(vid: number, passId: number) {
    setErro("");
    setEnviandoWa(true);
    try {
      const res = await tfdEnviarWhatsAppConfirmacaoPassageiro(vid, passId);
      if (res.sucesso) {
        setOk(`Lembrete e link de confirmação enviados via WhatsApp para ${res.telefone || "o paciente"}!`);
      } else if (res.whatsapp_link) {
        window.open(res.whatsapp_link, "_blank", "noopener,noreferrer");
        setOk("WhatsApp Web aberto com o link de confirmação.");
      } else {
        setOk(`Link gerado: ${res.link_confirmacao}`);
      }
      await recarregar();
    } catch {
      setErro("Falha ao disparar lembrete via WhatsApp.");
    } finally {
      setEnviandoWa(false);
    }
  }

  function parseMinutosHHMM(hhmm: string | null | undefined): number | null {
    const m = /^(\d{1,2}):(\d{2})$/.exec((hhmm || "").trim());
    if (!m) return null;
    const h = parseInt(m[1], 10);
    const mn = parseInt(m[2], 10);
    if (h < 0 || h > 23 || mn < 0 || mn > 59) return null;
    return h * 60 + mn;
  }

  function listarCandidatosDiaDestino(dataRef: string, destRef: string): ViagemFila[] {
    const destN = normDest(destRef);
    return filaAguardando
      .filter((f) => normDest(f.destino) === destN && (f.data_consulta || "").slice(0, 10) === dataRef)
      .sort((a, b) => (a.hora_consulta || "99:99").localeCompare(b.hora_consulta || "99:99"));
  }

  function selecionadosPorHorarioECapacidade(
    candidatosLista: ViagemFila[],
    horaSaida: string,
    horaRetorno: string,
    capacidade: number,
  ): Set<number> {
    const sel = new Set<number>();
    const saidaMin = parseMinutosHHMM(horaSaida) ?? 5 * 60;
    const retMin = parseMinutosHHMM(horaRetorno) ?? Math.min(23 * 60 + 59, saidaMin + 9 * 60);
    let ocup = 0;
    const vistos = new Set<number>();
    for (const f of candidatosLista) {
      if (vistos.has(f.paciente_id)) continue;
      const hc = parseMinutosHHMM(f.hora_consulta);
      const compativelHorario = hc === null || (hc >= Math.max(0, saidaMin - 30) && hc <= retMin);
      if (!compativelHorario) continue;
      const peso = f.acompanhante ? 2 : 1;
      if (capacidade > 0 && ocup + peso > capacidade) continue;
      sel.add(f.id);
      vistos.add(f.paciente_id);
      ocup += peso;
    }
    return sel;
  }

  async function criarViagemDestino(data: string, destino: string) {
    const destTrim = destino.trim().toUpperCase();
    if (!destTrim) {
      setErro("Informe a cidade de destino.");
      return;
    }
    if (data < hoje && !podeEditarPassadas) {
      setErro(PASSADA_MSG);
      return;
    }
    setErro("");
    try {
      const horaSaida = novoVeiculo.hora || "05:00";
      const horaRetorno = novoVeiculo.retorno || retornoAutomatico(horaSaida);
      const mid = /^\d+$/.test(novoVeiculo.motorista_id) ? Number(novoVeiculo.motorista_id) : null;
      const salvo = await salvarViagemComConfirmacao(confirmar, (extra) =>
        tfdCriarViagem({
          destino: destTrim,
          data_viagem: data,
          hora_saida: horaSaida,
          hora_retorno: horaRetorno,
          veiculo_id: novoVeiculo.veiculo_id ? Number(novoVeiculo.veiculo_id) : null,
          motorista_id: mid,
          motorista: novoVeiculo.motorista,
          status: "agendada",
          ...(extra ?? {}),
        }),
      );
      if (!salvo.ok) {
        if (!salvo.engano) setErro(salvo.mensagem);
        return;
      }
      const criado = salvo.valor;
      if (salvo.dobrada) {
        setOk("Viagem dobrada confirmada: as duas saídas sairão juntas na Ordem de Circulação.");
      }
      setAlocandoEm(null);
      setNovoVeiculo({ veiculo_id: "", motorista: "", motorista_id: "", hora: "", retorno: "" });
      await recarregar();

      const candDia = listarCandidatosDiaDestino(data, destTrim);
      if (candDia.length > 0 && podeEditar) {
        const veicObj = frota.find((v) => String(v.id) === String(criado.veiculo_id ?? ""));
        const cap = veicObj?.capacidade || 0;
        const preSel = selecionadosPorHorarioECapacidade(candDia, horaSaida, horaRetorno, cap);
        setOrgViagem({
          modo: "vincular",
          viagemId: criado.id,
          data_viagem: data,
          destino: destTrim,
          hora_saida: criado.hora_saida || horaSaida,
          hora_retorno: criado.hora_retorno || horaRetorno,
          veiculo_id: criado.veiculo_id ? String(criado.veiculo_id) : "",
          motorista_id: criado.motorista_id ? String(criado.motorista_id) : (novoVeiculo.motorista_id === "__manual__" ? "__manual__" : ""),
          motorista: criado.motorista || "",
          observacoes: criado.observacoes || "",
          candidatos: candDia,
          selecionados: preSel.size > 0 ? preSel : new Set(candDia.map((c) => c.id)),
          motivoSugestao: "Existem pacientes marcados na fila para este destino/horário.",
        });
      } else {
        setOk("Viagem criada com sucesso.");
      }
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Erro ao criar viagem.";
      setErro(msg);
    }
  }

  function horarioAutomaticoLocal(dataRef: string, destRef: string): { hora: string; retorno: string } {
    const destN = normDest(destRef);
    const horasMin: number[] = [];
    for (const f of filaAguardando) {
      if (normDest(f.destino) !== destN) continue;
      if ((f.data_consulta || "").slice(0, 10) !== dataRef) continue;
      const m = /^(\d{1,2}):(\d{2})$/.exec((f.hora_consulta || "").trim());
      if (m) {
        const mn = parseInt(m[1], 10) * 60 + parseInt(m[2], 10);
        if (mn >= 0 && mn < 24 * 60) horasMin.push(mn);
      }
    }
    if (horasMin.length > 0) {
      const earliest = Math.min(...horasMin);
      const saidaMin = earliest <= 7 * 60 ? Math.max(0, earliest - 120) : Math.max(5 * 60, earliest - 120);
      const hora = `${String(Math.floor(saidaMin / 60)).padStart(2, "0")}:${String(saidaMin % 60).padStart(2, "0")}`;
      return { hora, retorno: retornoAutomatico(hora) };
    }
    if (destN) {
      for (const dSem of semana) {
        for (const ddSem of dSem.destinos) {
          if (normDest(ddSem.destino) !== destN) continue;
          const comHora = ddSem.viagens.find((x) => /^\d{2}:\d{2}$/.test((x.hora_saida || "").trim()));
          if (comHora?.hora_saida) {
            return {
              hora: comHora.hora_saida,
              retorno: comHora.hora_retorno || retornoAutomatico(comHora.hora_saida),
            };
          }
        }
      }
    }
    return { hora: "05:00", retorno: retornoAutomatico("05:00") };
  }

  async function sugerir(data: string, destino: string, viagemId?: number) {
    try {
      const r = await tfdSugestao(data, destino, viagemId);
      const autoHor = horarioAutomaticoLocal(data, destino);
      const horaCalc = r.hora_saida || autoHor.hora;
      const retCalc = r.hora_retorno || retornoAutomatico(horaCalc);
      const chave = viagemId ? `viag:${viagemId}` : `${data}|${destino}`;
      setSugestao((s) => ({ ...s, [chave]: r.veiculo ? `${r.veiculo.modelo || r.veiculo.placa} (${r.veiculo.placa}) — ${r.motivo}` : r.motivo }));
      if (r.veiculo) {
        if (viagemId) {
          await tfdTrocarVeiculoViagem(viagemId, r.veiculo.id).catch(() => null);
          setOk(`Veículo sugerido aplicado: ${r.veiculo.modelo || r.veiculo.placa} (${r.veiculo.placa}).`);
          await recarregar();
        } else {
          setAlocandoEm(`${data}|${destino}`);
          setNovoVeiculo((n) => ({ ...n, veiculo_id: String(r.veiculo!.id), hora: horaCalc, retorno: retCalc }));
        }
      } else if (!viagemId) {
        setAlocandoEm(`${data}|${destino}`);
        setNovoVeiculo((n) => ({ ...n, hora: horaCalc, retorno: retCalc }));
      }
    } catch {
      setErro("Falha ao sugerir veículo.");
    }
  }

  async function gerarViagemAuto(data: string, destino: string) {
    if (data < hoje && !podeAlterarPassageirosPassadas) {
      setErro(PASSADA_MSG);
      return;
    }
    setErro("");
    const candDia = listarCandidatosDiaDestino(data, destino);
    const autoHor = horarioAutomaticoLocal(data, destino);
    let horaSaida = autoHor.hora;
    let horaRetorno = autoHor.retorno;
    let veiculoId = "";
    let capacidade = 0;
    let motivoSug = "";

    try {
      const r = await tfdSugestao(data, destino);
      if (r.hora_saida) horaSaida = r.hora_saida;
      if (r.hora_retorno) horaRetorno = r.hora_retorno;
      if (r.veiculo) {
        veiculoId = String(r.veiculo.id);
        capacidade = r.veiculo.capacidade || 0;
      }
      motivoSug = r.motivo || "";
    } catch {
      // fallback com cálculo local
    }

    const preSel = selecionadosPorHorarioECapacidade(candDia, horaSaida, horaRetorno, capacidade);
    setOrgViagem({
      modo: "criar",
      data_viagem: data,
      destino: destino.trim().toUpperCase(),
      hora_saida: horaSaida,
      hora_retorno: horaRetorno,
      veiculo_id: veiculoId,
      motorista_id: "",
      motorista: "",
      observacoes: "",
      candidatos: candDia,
      selecionados: preSel.size > 0 ? preSel : new Set(candDia.map((c) => c.id)),
      motivoSugestao: motivoSug,
    });
  }

  async function confirmarOrganizacaoViagem() {
    if (!orgViagem || salvandoOrg) return;
    if (!orgViagem.destino.trim() || !orgViagem.data_viagem) {
      setErro("Destino e data da viagem são obrigatórios.");
      return;
    }
    if (orgViagem.data_viagem < hoje && !podeAlterarPassageirosPassadas) {
      setErro(PASSADA_MSG);
      return;
    }
    setSalvandoOrg(true);
    setErro("");
    try {
      const mid = /^\d+$/.test(orgViagem.motorista_id) ? Number(orgViagem.motorista_id) : null;
      const horaSaida = orgViagem.hora_saida || "05:00";
      const horaRetorno = orgViagem.hora_retorno || retornoAutomatico(horaSaida);
      let vidAlvo = orgViagem.viagemId;

      if (orgViagem.modo === "criar" || !vidAlvo) {
        const salvo = await salvarViagemComConfirmacao(confirmar, (extra) =>
          tfdCriarViagem({
            destino: orgViagem.destino.trim().toUpperCase(),
            data_viagem: orgViagem.data_viagem,
            hora_saida: horaSaida,
            hora_retorno: horaRetorno,
            veiculo_id: orgViagem.veiculo_id ? Number(orgViagem.veiculo_id) : null,
            motorista_id: mid,
            motorista: orgViagem.motorista,
            observacoes: orgViagem.observacoes,
            status: "agendada",
            ...(extra ?? {}),
          }),
        );
        if (!salvo.ok) {
          if (!salvo.engano) setErro(salvo.mensagem);
          return;
        }
        vidAlvo = salvo.valor.id;
        if (salvo.dobrada) {
          setOk("Viagem dobrada confirmada: as duas saídas sairão juntas na Ordem de Circulação.");
        }
      } else {
        const alvoId = vidAlvo;
        const full = await tfdObterViagem(alvoId);
        const salvo = await salvarViagemComConfirmacao(confirmar, (extra) =>
          tfdAtualizarViagem(alvoId, {
            destino: orgViagem.destino.trim().toUpperCase(),
            unidade: full.unidade,
            data_viagem: orgViagem.data_viagem,
            hora_saida: horaSaida,
            hora_retorno: horaRetorno,
            veiculo_id: orgViagem.veiculo_id ? Number(orgViagem.veiculo_id) : null,
            motorista_id: mid,
            motorista: orgViagem.motorista,
            departamento: full.departamento,
            data_retorno: full.data_retorno,
            km_inicial: full.km_inicial,
            km_final: full.km_final,
            adiantamento: full.adiantamento,
            status: full.status,
            finalidade: full.finalidade,
            observacoes: orgViagem.observacoes,
            ...(extra ?? {}),
          }),
        );
        if (!salvo.ok) {
          if (!salvo.engano) setErro(salvo.mensagem);
          return;
        }
        if (salvo.dobrada) {
          setOk("Viagem dobrada confirmada: as duas saídas sairão juntas na Ordem de Circulação.");
        }
      }

      let alocados = 0;
      const falhas: string[] = [];
      for (const f of orgViagem.candidatos) {
        if (!orgViagem.selecionados.has(f.id)) continue;
        try {
          await tfdAddPassageiro(vidAlvo, {
            paciente_id: f.paciente_id,
            acompanhante: f.acompanhante_nome || (f.acompanhante ? "Sim" : ""),
            acompanhante_id: f.acompanhante_id ?? null,
            acompanhante_cpf: f.acompanhante_cpf || "",
            viagem_fila_id: f.id,
            tratamento: f.tratamento,
            unidade: f.unidade,
            hora_consulta: f.hora_consulta,
            observacoes: f.observacoes || "",
          });
          alocados += 1;
        } catch (errPax: unknown) {
          const msg = (errPax as { response?: { data?: { detail?: string } } }).response?.data?.detail;
          falhas.push(`${f.paciente_nome}${msg ? ` (${msg})` : ""}`);
        }
      }

      const destFinal = orgViagem.destino.trim().toUpperCase();
      setOrgViagem(null);
      await recarregar();
      if (falhas.length > 0) {
        setErro(`Alguns passageiros não puderam ser alocados: ${falhas.join("; ")}`);
      }
      setOk(
        orgViagem.modo === "criar"
          ? `Viagem para ${destFinal} criada${alocados > 0 ? ` com ${alocados} passageiro(s) alocado(s)` : ""}.`
          : `${alocados} passageiro(s) organizado(s) na viagem para ${destFinal}.`,
      );
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao confirmar viagem.";
      setErro(msg);
    } finally {
      setSalvandoOrg(false);
    }
  }

  function abrirModalAddPassageiro(v: DiaViagem) {
    setErro("");
    setBuscaFilaAddPax("");
    setAddPaxViagem(v);
    setAddPaxForm({
      paciente_id: "",
      tratamento: "",
      unidade: "",
      hora_consulta: "",
      observacoes: "",
      acompanhante: false,
      acompanhante_id: "",
      acompanhante_nome: "",
      acompanhante_cpf: "",
    });
  }

  async function alocarFilaNoModalAddPax(f: ViagemFila) {
    if (!addPaxViagem || salvandoAddPax) return;
    setSalvandoAddPax(true);
    setErro("");
    try {
      await tfdAddPassageiro(addPaxViagem.id, {
        paciente_id: f.paciente_id,
        acompanhante: f.acompanhante_nome || (f.acompanhante ? "Sim" : ""),
        acompanhante_id: f.acompanhante_id ?? null,
        acompanhante_cpf: f.acompanhante_cpf || "",
        viagem_fila_id: f.id,
        tratamento: f.tratamento,
        unidade: f.unidade,
        hora_consulta: f.hora_consulta,
        observacoes: f.observacoes || "",
      });
      setAddPaxViagem(null);
      setOk(`${f.paciente_nome} adicionado(a) à viagem.`);
      await recarregar();
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao adicionar passageiro.";
      setErro(msg);
    } finally {
      setSalvandoAddPax(false);
    }
  }

  async function confirmarAddPaxAvulso() {
    if (!addPaxViagem || salvandoAddPax) return;
    if (!addPaxForm.paciente_id) {
      setErro("Selecione um paciente para adicionar na viagem.");
      return;
    }
    if (addPaxForm.acompanhante_id && Number(addPaxForm.acompanhante_id) === Number(addPaxForm.paciente_id)) {
      setErro("Acompanhante não pode ser o próprio paciente.");
      return;
    }
    setSalvandoAddPax(true);
    setErro("");
    try {
      await tfdAddPassageiro(addPaxViagem.id, {
        paciente_id: Number(addPaxForm.paciente_id),
        acompanhante: addPaxForm.acompanhante ? (addPaxForm.acompanhante_nome.trim() || "Sim") : "",
        acompanhante_id: addPaxForm.acompanhante && addPaxForm.acompanhante_id ? Number(addPaxForm.acompanhante_id) : null,
        acompanhante_cpf: addPaxForm.acompanhante ? addPaxForm.acompanhante_cpf.replace(/\D/g, "").slice(0, 11) : "",
        tratamento: addPaxForm.tratamento,
        unidade: addPaxForm.unidade,
        hora_consulta: addPaxForm.hora_consulta,
        observacoes: addPaxForm.observacoes,
      });
      setAddPaxViagem(null);
      if (addPaxForm.unidade.trim()) {
        const uPax = addPaxForm.unidade.trim();
        setHistoricoUnidades((prev) =>
          prev.some((u) => u.toLowerCase() === uPax.toLowerCase()) ? prev : [uPax, ...prev]
        );
      }
      setOk("Passageiro adicionado à viagem com sucesso.");
      await recarregar();
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao adicionar passageiro.";
      setErro(msg);
    } finally {
      setSalvandoAddPax(false);
    }
  }

  async function faturar(v: DiaViagem) {
    const ok = await confirmar({
      titulo: `Gerar faturamento (${v.destino})`,
      descricao: `Deseja gerar o faturamento de deslocamento para ${v.destino} com ${v.passageiros.length} passageiro(s)?`,
      textoConfirmar: "Gerar Faturamento",
      variante: "primary",
    });
    if (!ok) return;
    setErro("");
    try {
      const r = await tfdFaturarDeslocamento(v.id);
      setOk(`Faturamento gerado: ${r.criados} lançamento(s), ${r.ignorados} ignorado(s).`);
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao faturar.";
      setErro(msg);
    }
  }

  async function baixarDocx(v: DiaViagem) {
    try {
      const blob = await tfdOrdemCirculacaoBlob(v.id);
      const { url, nome } = blob;
      const a = document.createElement("a");
      a.href = url;
      a.download = nome;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch {
      setErro("Falha ao gerar documento.");
    }
  }

  async function soltarViagem(destino: string, raw?: string) {
    setArrastando(null);
    if (!podeGerirFrota) return;
    let info: { vid: number; origem: string } | null = null;
    try {
      const o = JSON.parse(raw || "{}");
      if (o.vid && o.origem) info = { vid: Number(o.vid), origem: String(o.origem) };
    } catch { info = null; }
    info = info ?? viagemArrastada();
    if (!info || info.origem === destino) return;
    if ((info.origem < hoje || destino < hoje) && !podeEditarPassadas) {
      setErro(PASSADA_MSG);
      return;
    }
    if (retroativoBloqueado && destino < hoje) {
      setErro(RETRO_MSG);
      return;
    }
    setErro("");
    try {
      const full = await tfdObterViagem(info.vid);
      const disp = await tfdDisponibilidade(
        destino, full.hora_saida || "", full.hora_retorno || "", info.vid,
      ).catch(() => null);
      let conflitoVeiculo: string | null = null;
      let conflitoMotorista: string | null = null;
      if (disp) {
        if (full.veiculo_id) {
          const vx = disp.veiculos.find((x) => x.id === full.veiculo_id);
          if (vx && !vx.disponivel) conflitoVeiculo = vx.ocupado_por || "outra viagem";
        }
        const norm = (x: string) => (x || "").trim().toUpperCase();
        if (full.motorista_id) {
          const mx = disp.motoristas.find((x) => x.id === full.motorista_id);
          if (mx && !mx.disponivel) conflitoMotorista = mx.ocupado_por || mx.nome;
        } else if (norm(full.motorista)) {
          const mx = disp.motoristas.find((x) => norm(x.nome) === norm(full.motorista) && !x.disponivel);
          if (mx) conflitoMotorista = mx.ocupado_por || mx.nome;
        }
      }
      const nPass = semana.flatMap((d) => d.destinos.flatMap((x) => x.viagens))
        .find((x) => x.id === info!.vid)?.passageiros.length ?? 0;
      setReagendar({
        vid: info.vid, origem: info.origem, destino,
        nome: nomeViagem({ destino: full.destino, hora_saida: full.hora_saida || "", id: full.id }),
        passageiros: nPass,
        hora_saida: full.hora_saida || "", hora_retorno: full.hora_retorno || "",
        conflitoVeiculo, conflitoMotorista,
      });
    } catch {
      setErro("Falha ao preparar reagendamento.");
    }
  }

  async function confirmarReagendar() {
    if (!reagendar || reagendando) return;
    if ((reagendar.origem < hoje || reagendar.destino < hoje) && !podeEditarPassadas) {
      setErro(PASSADA_MSG);
      return;
    }
    setReagendando(true);
    setErro("");
    try {
      const full = await tfdObterViagem(reagendar.vid);
      await tfdAtualizarViagem(reagendar.vid, {
        destino: full.destino,
        unidade: full.unidade,
        data_viagem: reagendar.destino,
        hora_saida: full.hora_saida,
        veiculo_id: reagendar.conflitoVeiculo ? null : full.veiculo_id,
        motorista_id: reagendar.conflitoMotorista
          ? null
          : (full.motorista_id ?? null),
        motorista: reagendar.conflitoMotorista ? "" : full.motorista,
        departamento: full.departamento,
        data_retorno: full.data_retorno,
        hora_retorno: full.hora_retorno,
        km_inicial: full.km_inicial,
        km_final: full.km_final,
        adiantamento: full.adiantamento,
        status: full.status,
        finalidade: full.finalidade,
        observacoes: full.observacoes,
      });
      // Snapshot pré-mudança (`full`): desfazer volta data + vínculos originais.
      const snapAntes = { ...full };
      const diaOrigem = reagendar.origem;
      const diaDestino = reagendar.destino;
      const vidAlvo = reagendar.vid;
      const nomeReag = reagendar.nome;
      const teveConflito = !!(reagendar.conflitoVeiculo || reagendar.conflitoMotorista);
      setReagendar(null);
      await recarregar();
      notificarUndo({
        titulo: `${nomeReag} reagendada para ${fmtDia(diaDestino)}.`,
        descricao: `De ${fmtDia(diaOrigem)} para ${fmtDia(diaDestino)}. Desfazer retorna à data original.` +
          (teveConflito ? " (Veículo/motorista foram para A definir.)" : ""),
        onUndo: async () => {
          const antes = snapAntes;
          await tfdAtualizarViagem(vidAlvo, {
            destino: antes.destino, unidade: antes.unidade,
            data_viagem: diaOrigem,
            hora_saida: antes.hora_saida, hora_retorno: antes.hora_retorno,
            veiculo_id: antes.veiculo_id,
            motorista_id: antes.motorista_id ?? null, motorista: antes.motorista,
            departamento: antes.departamento, data_retorno: antes.data_retorno,
            km_inicial: antes.km_inicial, km_final: antes.km_final,
            adiantamento: antes.adiantamento, status: antes.status,
            finalidade: antes.finalidade, observacoes: antes.observacoes,
          });
          await recarregar();
        },
      });
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Erro ao reagendar.";
      setErro(msg);
    } finally {
      setReagendando(false);
    }
  }

  async function abrirPuxar() {
    setErro("");
    setCandLoading(true);
    try {
      const lista = await tfdCandidatosPuxar();
      setCandidatos(lista);
      setSelCand(new Set(lista.map((c) => c.exame_fila_id)));
      setPuxarAberto(true);
    } catch {
      setErro("Falha ao buscar agendados.");
    } finally {
      setCandLoading(false);
    }
  }

  async function confirmarPuxar() {
    setErro("");
    try {
      const r = await tfdPuxarAgendados(undefined, [...selCand]);
      setPuxarAberto(false);
      setOk(
        `${r.criados} pessoa(s) adicionada(s) à fila de viagens.` +
        (r.ignorados ? ` ${r.ignorados} deixada(s) de fora.` : "")
      );
      await recarregar();
    } catch {
      setErro("Falha ao puxar agendados.");
    }
  }

  async function ignorarSelecionadosPuxar() {
    const ids = [...selCand];
    if (ids.length === 0) return;
    setErro("");
    setIgnorandoPuxar(true);
    try {
      const r = await tfdIgnorarAgendados(ids);
      const removidos = new Set(ids);
      setCandidatos((prev) => prev.filter((c) => !removidos.has(c.exame_fila_id)));
      setSelCand(new Set());
      setOk(`${r.ignorados} pedido(s) ignorado(s) e removidos da lista de puxar.`);
    } catch {
      setErro("Falha ao ignorar pedidos selecionados.");
    } finally {
      setIgnorandoPuxar(false);
    }
  }

  function toggleSelecionadaFila(id: number) {
    setSelecionadasFila((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function selecionarTodasFila() {
    setSelecionadasFila(new Set(filaFiltrada.map((f) => f.id)));
  }

  async function salvarLoteFila() {
    const ids = [...selecionadasFila];
    if (ids.length === 0) return;
    const payload: {
      ids: number[];
      destino?: string;
      unidade?: string;
      data_consulta?: string;
      status?: string;
      prioridade?: string;
    } = { ids };
    if (formLoteFila.destino.trim()) payload.destino = formLoteFila.destino.trim().toUpperCase();
    if (formLoteFila.unidade.trim()) payload.unidade = formLoteFila.unidade.trim();
    if (formLoteFila.data_consulta) payload.data_consulta = formLoteFila.data_consulta;
    if (formLoteFila.status) payload.status = formLoteFila.status;
    if (formLoteFila.prioridade) payload.prioridade = formLoteFila.prioridade;
    if (Object.keys(payload).length === 1) {
      setErro("Preencha ao menos um campo para editar em lote.");
      return;
    }
    setSalvandoLoteFila(true);
    setErro("");
    try {
      const r = await tfdAtualizarFilaViagemLote(payload);
      setOk(`${r.atualizados} registro(s) da fila atualizado(s) em lote.`);
      if (r.nao_encontrados.length > 0) {
        setErro(`${r.nao_encontrados.length} registro(s) não encontrado(s): ${r.nao_encontrados.join(", ")}.`);
      }
      setModalLoteFila(false);
      setSelecionadasFila(new Set());
      setFormLoteFila({ destino: "", unidade: "", data_consulta: "", status: "", prioridade: "" });
      await recarregar();
    } catch (e) {
      const msg =
        e && typeof e === "object" && "response" in e
          ? (e as { response?: { data?: { detail?: string } } }).response?.data?.detail
          : undefined;
      setErro(msg || "Falha ao editar os registros da fila em lote.");
    } finally {
      setSalvandoLoteFila(false);
    }
  }

  function abrirFilaModal(f?: ViagemFila) {
    if (f) {
      setEditFila(f.id);
      setFormFila({
        paciente_id: String(f.paciente_id), destino: f.destino, unidade: f.unidade,
        tratamento: f.tratamento, data_consulta: (f.data_consulta || "").slice(0, 10),
        hora_consulta: f.hora_consulta, acompanhante: f.acompanhante,
        acompanhante_id: f.acompanhante_id ? String(f.acompanhante_id) : "",
        acompanhante_nome: f.acompanhante_nome || "",
        acompanhante_cpf: f.acompanhante_cpf || "",
        prioridade: f.prioridade, observacoes: f.observacoes,
        agendar: !!(f.data_consulta || f.hora_consulta),
      });
      setBuscaPac(f.paciente_nome);
      setBuscaAcomp(f.acompanhante_nome || "");
    } else {
      setEditFila(null);
      setFormFila(vazioFila);
      setBuscaPac("");
      setBuscaAcomp("");
    }
    setModalFila(true);
  }

  async function salvarFila() {
    if (!formFila.paciente_id || !formFila.destino.trim()) {
      setErro("Paciente e destino são obrigatórios.");
      return;
    }
    // Segunda etapa do fluxo: agendamento expandido exige data.
    if (formFila.agendar && !formFila.data_consulta) {
      setErro("Agendamento exige a data da consulta.");
      return;
    }
    if (formFila.acompanhante_id && Number(formFila.acompanhante_id) === Number(formFila.paciente_id)) {
      setErro("Acompanhante não pode ser o próprio paciente.");
      return;
    }
    const payload: Record<string, unknown> = {
      paciente_id: Number(formFila.paciente_id),
      destino: formFila.destino.trim().toUpperCase(),
      unidade: formFila.unidade,
      tratamento: formFila.tratamento,
      prioridade: formFila.prioridade || "rotina",
      observacoes: formFila.observacoes || "",
      // Sem agendamento expandido, não fixa data (fila contínua).
      data_consulta: formFila.agendar ? formFila.data_consulta || null : null,
      hora_consulta: formFila.agendar ? formFila.hora_consulta : "",
      acompanhante_id: formFila.acompanhante && formFila.acompanhante_id ? Number(formFila.acompanhante_id) : null,
      acompanhante_nome: formFila.acompanhante ? formFila.acompanhante_nome.trim() : "",
      acompanhante_cpf: formFila.acompanhante ? formFila.acompanhante_cpf.replace(/\D/g, "").slice(0, 11) : "",
    };
    try {
      if (editFila) await tfdAtualizarFilaViagem(editFila, payload);
      else await tfdCriarFilaViagem(payload);
      if (formFila.unidade.trim()) {
        const uFila = formFila.unidade.trim();
        setHistoricoUnidades((prev) =>
          prev.some((u) => u.toLowerCase() === uFila.toLowerCase()) ? prev : [uFila, ...prev]
        );
      }
      setModalFila(false);
      setOk(editFila ? "Registro atualizado." : "Paciente entrou na fila de viagem.");
      await recarregar();
    } catch {
      setErro("Erro ao salvar.");
    }
  }

  // Gestão direta da viagem no card semanal: editar / trocar veículo / excluir.
  async function abrirEditarViagem(v: DiaViagem) {
    if (v.data_viagem < hoje && !podeEditarPassadas) {
      setErro(PASSADA_MSG);
      return;
    }
    setErro("");
    try {
      const full = await tfdObterViagem(v.id);
      setEditViagem(v);
      const proximoForm = {
        destino: full.destino || v.destino || "",
        data_viagem: (full.data_viagem || "").slice(0, 10),
        hora_saida: full.hora_saida || "",
        hora_retorno: full.hora_retorno || "",
        motorista: full.motorista || "",
        motorista_id: full.motorista_id ? String(full.motorista_id) : "",
        status: full.status || v.status || "agendada",
        observacoes: full.observacoes || "",
      };
      setFormViagem(proximoForm);
      setFormViagemOriginal(proximoForm);
    } catch {
      setErro("Falha ao carregar viagem.");
    }
  }

  async function sairDaViagem(acao: () => void) {
    if (viagemDirty) {
      const ok = await confirmar({
        titulo: "Descartar alterações?",
        descricao: "Há alterações não salvas nos dados desta viagem. Deseja descartá-las e continuar?",
        textoConfirmar: "Descartar e continuar",
        textoCancelar: "Continuar editando",
        variante: "danger",
      });
      if (!ok) return;
    }
    setEditViagem(null);
    acao();
  }

  async function salvarEdicaoViagem() {
    if (!editViagem) return;
    if (!formViagem.data_viagem) {
      setErro("Data da viagem é obrigatória.");
      return;
    }
    if (!formViagem.destino.trim()) {
      setErro("Destino da viagem é obrigatório.");
      return;
    }
    if (((editViagem && editViagem.data_viagem < hoje) || formViagem.data_viagem < hoje) && !podeEditarPassadas) {
      setErro(PASSADA_MSG);
      return;
    }
    if (retroativoBloqueado && formViagem.data_viagem < hoje) {
      setErro(RETRO_MSG);
      return;
    }
    setErro("");
    try {
      const full = await tfdObterViagem(editViagem.id);
      const mid = /^\d+$/.test(formViagem.motorista_id) ? Number(formViagem.motorista_id) : null;
      const salvo = await salvarViagemComConfirmacao(
        confirmar,
        (extra) =>
          tfdAtualizarViagem(editViagem.id, {
            destino: formViagem.destino.trim().toUpperCase(),
            unidade: full.unidade,
            data_viagem: formViagem.data_viagem,
            hora_saida: formViagem.hora_saida,
            hora_retorno: formViagem.hora_retorno || retornoAutomatico(formViagem.hora_saida || "05:00"),
            veiculo_id: full.veiculo_id,
            motorista_id: mid,
            motorista: formViagem.motorista,
            departamento: full.departamento,
            data_retorno: full.data_retorno,
            km_inicial: full.km_inicial,
            km_final: full.km_final,
            adiantamento: full.adiantamento,
            status: formViagem.status || full.status,
            finalidade: full.finalidade,
            observacoes: formViagem.observacoes,
            ...(extra ?? {}),
          }),
        "Erro ao atualizar viagem.",
      );
      if (!salvo.ok) {
        if (!salvo.engano) setErro(salvo.mensagem);
        return;
      }
      setEditViagem(null);
      setOk(salvo.dobrada ? "Viagem atualizada como viagem dobrada." : "Viagem atualizada.");
      await recarregar();
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Erro ao atualizar viagem.";
      setErro(typeof msg === "string" ? msg : "Erro ao atualizar viagem.");
    }
  }

  function abrirTrocaVeiculo(v: DiaViagem) {
    if (v.data_viagem < hoje && !podeEditarPassadas) {
      setErro(PASSADA_MSG);
      return;
    }
    setTrocaVeiculo(v);
    setTrocaVeiculoId(v.veiculo_id ? String(v.veiculo_id) : "");
    setTrocaMotorista(v.motorista || "");
    setTrocaMotoristaId(v.motorista_id ? String(v.motorista_id) : "");
  }

  async function confirmarTrocaVeiculo() {
    if (!trocaVeiculo) return;
    if (trocaVeiculo.data_viagem < hoje && !podeEditarPassadas) {
      setErro(PASSADA_MSG);
      return;
    }
    setErro("");
    try {
      const mid = /^\d+$/.test(trocaMotoristaId) ? Number(trocaMotoristaId) : null;
      const salvo = await salvarViagemComConfirmacao(
        confirmar,
        (extra) => {
          const payload: Record<string, unknown> = {};
          if (extra?.confirmar_sobreposicao) payload.confirmar_sobreposicao = true;
          return tfdTrocarVeiculoViagem(
            trocaVeiculo.id,
            trocaVeiculoId ? Number(trocaVeiculoId) : null,
            trocaMotorista,
            mid,
            payload,
          );
        },
        "Erro ao trocar veículo.",
      );
      if (!salvo.ok) {
        if (!salvo.engano) setErro(salvo.mensagem);
        return;
      }
      setTrocaVeiculo(null);
      setOk(salvo.dobrada ? "Veículo atualizado como viagem dobrada." : "Veículo atualizado.");
      await recarregar();
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Erro ao trocar veículo.";
      setErro(typeof msg === "string" ? msg : "Erro ao trocar veículo.");
    }
  }

  async function confirmarExclusaoViagem() {
    if (!excluirViagem) return;
    if (excluirViagem.data_viagem < hoje && !podeAlterarPassageirosPassadas) {
      setErro(PASSADA_MSG);
      return;
    }
    setErro("");
    try {
      const alvo = excluirViagem;
      const full = await tfdObterViagem(alvo.id).catch(() => null);
      const pax = [...alvo.passageiros];
      await tfdExcluirViagem(alvo.id);
      setExcluirViagem(null);
      await recarregar();
      if (full) {
        const snap = {
          destino: full.destino, unidade: full.unidade, data_viagem: full.data_viagem,
          hora_saida: full.hora_saida, hora_retorno: full.hora_retorno,
          veiculo_id: full.veiculo_id, motorista_id: full.motorista_id ?? null,
          motorista: full.motorista, departamento: full.departamento,
          data_retorno: full.data_retorno,
          km_inicial: full.km_inicial, km_final: full.km_final,
          adiantamento: full.adiantamento, status: full.status,
          finalidade: full.finalidade, observacoes: full.observacoes,
        };
        notificarUndo({
          titulo: `${nomeViagem(alvo)} excluída.`,
          descricao: `Desfazer recria a viagem com ${pax.length} passageiro(s).`,
          onUndo: async () => {
            const nova = await tfdCriarViagem({
              destino: snap.destino, unidade: snap.unidade, data_viagem: snap.data_viagem,
              hora_saida: snap.hora_saida, hora_retorno: snap.hora_retorno,
              veiculo_id: snap.veiculo_id, motorista_id: snap.motorista_id,
              motorista: snap.motorista, departamento: snap.departamento,
              data_retorno: snap.data_retorno, km_inicial: snap.km_inicial,
              km_final: snap.km_final, adiantamento: snap.adiantamento,
              status: snap.status, finalidade: snap.finalidade,
              observacoes: snap.observacoes,
            });
            for (const q of pax) {
              await tfdAddPassageiro(nova.id, {
                paciente_id: q.paciente_id,
                acompanhante: q.acompanhante,
                acompanhante_id: q.acompanhante_id ?? null,
                acompanhante_cpf: q.acompanhante_cpf ?? "",
                viagem_fila_id: q.viagem_fila_id ?? null,
                tratamento: q.tratamento,
                unidade: q.unidade,
                hora_consulta: q.hora_consulta,
              }).catch(() => null);
            }
            await recarregar();
          },
        });
      } else {
        setOk("Viagem excluída. Passageiros devolvidos à fila de espera.");
      }
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Erro ao excluir viagem.";
      setErro(msg);
    }
  }

  const pacFiltrados = buscaPac.trim().length < 2 ? [] : pacientes.filter((p) =>
    incluiBusca(`${p.nome} ${p.cpf} ${p.cns}`, buscaPac)
  ).slice(0, 10);

  const acompFiltrados = buscaAcomp.trim().length < 2 ? [] : pacientes.filter((p) =>
    incluiBusca(`${p.nome} ${p.cpf} ${p.cns}`, buscaAcomp)
    && String(p.id) !== String(formFila.paciente_id)
  ).slice(0, 10);

  const destinosFiltrados = useMemo(() => {
    const q = normalizarBusca(formFila.destino);
    if (!q) return destinos.filter((d) => d.ativo).slice(0, 10);
    return destinos.filter((d) => d.ativo && incluiBusca(d.nome_destino, formFila.destino)).slice(0, 10);
  }, [formFila.destino, destinos]);

  function viagemCompativelParaFila(f: ViagemFila): DiaViagem | null {
    const destNorm = normDest(f.destino);
    const dataF = (f.data_consulta || "").slice(0, 10);
    for (const d of semana) {
      if (dataF && d.data !== dataF) continue;
      for (const dd of d.destinos) {
        if (normDest(dd.destino) === destNorm) {
          const vLivre = dd.viagens.find((v) => !v.veiculo_id || v.vagas > 0);
          if (vLivre) return vLivre;
        }
      }
    }
    return null;
  }

  const escalaGrade = useMemo(() => {
    const modo = (ehMobile || qtdDias === 1) ? "amplo" : (qtdDias === 3 ? "medio" : "compacto");
    // Cada grupo de destino ocupa 100% da sua célula (nunca shrink-to-fit).
    // A quantidade de colunas dos cards é decidida por grupo (auto-fit), nunca
    // pela viewport: assim 1 viagem ocupa a largura toda e 2+ só dividem quando
    // há espaço real, sem espremer os cards.
    if (modo === "amplo") {
      return {
        modo,
        // Na visão de 1 dia há largura de sobra: cada destino ocupa a linha
        // inteira e as viagens ficam em 2 colunas (1 no mobile). Preferimos
        // dois cards curtos e alinhados a um card único esticado.
        multiColuna: false,
        destinosGrid: "grid min-w-0 grid-cols-1 gap-2.5",
        viagensGrid: "grid min-w-0 grid-cols-1 gap-2.5 md:grid-cols-2",
        viagensGridCols: null as string | null,
        grupoPad: "p-3",
        colunaPad: "p-3.5 sm:p-4",
        diaNome: "text-xs font-bold",
        diaNumero: "text-base font-extrabold",
        viagemPad: "p-3",
        viagemTitulo: "text-sm font-extrabold",
        viagemVeiculo: "text-xs px-2 py-0.5",
        viagemMotorista: "text-xs",
        paxPad: "px-2.5 py-2 text-xs",
        paxNome: "text-xs font-semibold",
        paxSub: "text-[11px]",
        botaoAcao: "min-h-[36px] px-2.5 py-1 text-xs",
      };
    }
    if (modo === "medio") {
      return {
        modo,
        multiColuna: false,
        destinosGrid: "grid min-w-0 grid-cols-1 gap-2",
        viagensGrid: "grid min-w-0 gap-2",
        viagensGridCols: "repeat(auto-fit, minmax(min(220px, 100%), 1fr))",
        grupoPad: "p-2.5",
        colunaPad: "p-2.5 sm:p-3",
        diaNome: "text-[11px] font-bold",
        diaNumero: "text-sm font-extrabold",
        viagemPad: "p-2.5",
        viagemTitulo: "text-xs font-extrabold",
        viagemVeiculo: "text-[11px] px-2 py-0.5",
        viagemMotorista: "text-[11px]",
        paxPad: "px-2 py-1.5 text-[11px]",
        paxNome: "text-[11px] font-semibold",
        paxSub: "text-[10px]",
        botaoAcao: "min-h-[32px] px-2 py-1 text-xs",
      };
    }
    // compacto (5 a 7 dias)
    return {
      modo,
      multiColuna: false,
      destinosGrid: "grid min-w-0 grid-cols-1 gap-2",
      viagensGrid: "grid min-w-0 gap-1.5",
      viagensGridCols: "repeat(auto-fit, minmax(min(200px, 100%), 1fr))",
      grupoPad: "p-2",
      colunaPad: "p-2",
      diaNome: "text-[10px] font-bold",
      diaNumero: "text-xs font-extrabold",
      viagemPad: "p-2",
      viagemTitulo: "text-[11px] font-bold leading-tight",
      viagemVeiculo: "text-[10px] px-1.5 py-0.5",
      viagemMotorista: "text-[10px]",
      paxPad: "px-1.5 py-1 text-[10px]",
      paxNome: "text-[10px] font-medium leading-tight",
      paxSub: "text-[9px]",
      botaoAcao: "min-h-[28px] px-1.5 py-0.5 text-[11px]",
    };
  }, [ehMobile, qtdDias]);

  const destArrasto = destinoArrastado();

  // Fila filtrada p/ exibição (backend já filtra por destino; dia filtra aqui).
  const filaFiltrada = filaAguardando.filter((f) =>
    !filtroDia || (f.data_consulta || "").slice(0, 10) === filtroDia
  );

  // Grupos da fila conforme o modo de visualização.
  const gruposFila: { chave: string; titulo: string; itens: typeof filaFiltrada }[] = (() => {
    const mapa = new Map<string, typeof filaFiltrada>();
    for (const f of filaFiltrada) {
      const chave = agrupFila === "data"
        ? ((f.data_consulta || "").slice(0, 10) || "sem-data")
        : (f.destino || "A definir");
      if (!mapa.has(chave)) mapa.set(chave, []);
      mapa.get(chave)!.push(f);
    }
    const tit = (c: string) =>
      agrupFila === "data" ? (c === "sem-data" ? "Sem data agendada" : fmtDia(c)) : c;
    return [...mapa.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([chave, itens]) => ({ chave, titulo: tit(chave), itens }));
  })();

  function destinosDoDia(d: DiaSemana): DiaDestino[] {
    const mapa = new Map<string, DiaDestino>();
    const termoCidade = buscaDestino.trim().toUpperCase();
    const termoPsf = buscaPsf.trim().toUpperCase();
    for (const x of d.destinos) {
      // Filtro cidade destino na grade (exclui PSF de origem).
      if (termoCidade && !x.destino.toUpperCase().includes(termoCidade)) continue;
      let viagens = x.viagens;
      // Filtro PSF origem na grade: casa Viagem.unidade.
      if (termoPsf) {
        viagens = viagens.filter((v) =>
          (v.unidade || "").toUpperCase().includes(termoPsf),
        );
        if (viagens.length === 0) continue;
      }
      mapa.set(x.destino, { ...x, viagens });
    }
    // Só fila com data marcada p/ este dia gera card; fila contínua usa "+ Criar Nova Viagem".
    for (const f of filaAguardando) {
      if ((f.data_consulta || "").slice(0, 10) !== d.data) continue;
      if (!mapa.has(f.destino)) {
        mapa.set(f.destino, { destino: f.destino, viagens: [], demanda_aguardando: 0 });
      }
    }
    return [...mapa.values()].sort((a, b) => a.destino.localeCompare(b.destino));
  }

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 className="flex items-center gap-2 font-display text-lg font-bold text-sus-950">
          <Bus className="h-5 w-5 text-sus-900" /> Quadro de viagens e frota
        </h2>
        <span className="rounded-full bg-teal/10 px-2.5 py-0.5 text-xs font-semibold text-teal">
          {fmtDia(dia)} a {fmtDia(somaDias(dia, (ehMobile ? 1 : qtdDias) - 1))} · {filaAguardando.length} na fila
        </span>
        {!ehMobile && (
          <div className="ml-auto inline-flex items-center gap-1 rounded-xl border border-sus-900/10 bg-white p-1" title="Dias visíveis na grade">
            <span className="px-2 text-[11px] font-bold text-ink/55">Dias:</span>
            {([1, 3, 5, 7] as const).map((n) => (
              <button
                key={n}
                onClick={() => setQtdDias(n)}
                aria-pressed={qtdDias === n}
                className={`min-h-[44px] min-w-[44px] rounded-lg px-3 py-1.5 text-xs font-bold transition ${qtdDias === n ? "bg-sus-900 text-white" : "text-sus-900 hover:bg-sand"}`}
              >
                {n}
              </button>
            ))}
          </div>
        )}
      </div>

      {ehMobile && (() => {
        const diHoje = (new Date(`${dia}T12:00:00`).getDay() + 6) % 7;
        const segunda = somaDias(dia, -diHoje);
        const semanaPills = Array.from({ length: 7 }, (_, i) => somaDias(segunda, i));
        return (
        <div className="mb-3 flex gap-1.5 overflow-x-auto pb-1" role="tablist" aria-label="Dias da semana">
          {semanaPills.map((d) => {
            const di = (new Date(`${d}T12:00:00`).getDay() + 6) % 7;
            const ativo = d === dia;
            return (
              <button
                key={d}
                role="tab"
                aria-selected={ativo}
                onClick={() => setDia(d)}
                className={`flex min-h-[44px] min-w-[52px] flex-1 flex-col items-center justify-center rounded-xl px-2 py-1.5 text-xs font-bold transition ${
                  ativo ? "bg-sus-900 text-white" : "bg-white text-sus-900 shadow-sm"
                }`}
              >
                <span className={`text-[10px] uppercase ${ativo ? "text-white/70" : "text-ink/50"}`}>{NOMES_DIA[di]}</span>
                <span>{d.slice(8, 10)}/{d.slice(5, 7)}</span>
              </button>
            );
          })}
        </div>
        );
      })()}

      {/* Navegação semanal (no mobile: dia a dia com Anterior/Próximo acima) */}
      <Card className="mb-3 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <button onClick={() => setDia(somaDias(dia, -(ehMobile ? 1 : qtdDias)))} aria-label="Período anterior" className="grid min-h-[44px] min-w-[44px] place-items-center rounded-xl bg-sus-900/10 text-sus-900 hover:bg-sus-900/15" title="Período anterior"><ChevronsLeft className="h-4 w-4" /></button>
          <button onClick={() => setDia(somaDias(dia, -1))} aria-label="Dia anterior" className="grid min-h-[44px] min-w-[44px] place-items-center rounded-xl bg-sus-900/10 text-sus-900 hover:bg-sus-900/15" title="Dia anterior"><ArrowLeft className="h-4 w-4" /></button>
          <Input type="date" value={dia} onChange={(e) => e.target.value && setDia(e.target.value)} className="!w-auto" />
          <button onClick={() => setDia(somaDias(dia, 1))} aria-label="Próximo dia" className="grid min-h-[44px] min-w-[44px] place-items-center rounded-xl bg-sus-900/10 text-sus-900 hover:bg-sus-900/15" title="Próximo dia"><ArrowRight className="h-4 w-4" /></button>
          <button onClick={() => setDia(somaDias(dia, (ehMobile ? 1 : qtdDias)))} aria-label="Próximo período" className="grid min-h-[44px] min-w-[44px] place-items-center rounded-xl bg-sus-900/10 text-sus-900 hover:bg-sus-900/15" title="Próximo período"><ChevronsRight className="h-4 w-4" /></button>
          <button onClick={() => setDia(hojeISO())} className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl bg-teal px-3 py-2 text-xs font-bold text-white hover:brightness-110">
            <CalendarDays className="h-4 w-4" /> Hoje
          </button>
          <button
            type="button"
            onClick={() => setModalRecorrentes(true)}
            className="ml-auto inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-teal/30 bg-teal/5 px-3 py-2 text-xs font-bold text-teal hover:bg-teal hover:text-white transition"
            title="Cadastrar e reutilizar modelos de viagens recorrentes"
          >
            <Repeat2 className="h-4 w-4" /> Viagens Recorrentes
          </button>
          <button
            type="button"
            onClick={() => setModalImportarWord(true)}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-teal/30 bg-teal/5 px-3 py-2 text-xs font-bold text-teal hover:bg-teal hover:text-white transition"
            title="Importar Ordens de Circulação de Veículos e Viagens a partir de documento Word (.docx)"
          >
            <FileText className="h-4 w-4" /> Importar do Word
          </button>
        </div>
      </Card>

      {erro && <p className="mb-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
      {ok && <p className="mb-3 rounded-xl bg-teal/10 px-3 py-2 text-sm text-teal">{ok}</p>}

      <div className="space-y-3">
        {/* Grade semanal primeiro; fila de espera embaixo */}
        {/* Grade semanal: N dias lado a lado (padrão 5 no desktop; 1 no mobile) */}
        <section className="overflow-x-auto pb-2">
          <div
            className={
              ehMobile
                ? "grid grid-cols-1 gap-2"
                : "grid min-w-0 gap-2"
            }
            style={
              ehMobile
                ? undefined
                : {
                    gridTemplateColumns: `repeat(${qtdDias}, minmax(0, 1fr))`,
                    // Visões compactas (5+ dias) mantêm um piso legível por dia;
                    // abaixo disso a seção rola horizontalmente em vez de espremer os cards.
                    minWidth: qtdDias >= 5 ? `${qtdDias * 180}px` : undefined,
                  }
            }
          >
            {(ehMobile ? [dia] : diasSemana).map((data) => {
              const di = (new Date(`${data}T12:00:00`).getDay() + 6) % 7;
              const diaInfo = semana.find((d) => d.data === data);
              const colunas = diaInfo ? destinosDoDia(diaInfo) : [];
              const temViagem = colunas.some((c) => c.viagens.length > 0);
              const recebendoViagem = !!viagemArrastada() && viagemArrastada()?.origem !== data;
              return (
                <div
                  key={data}
                  onDragOver={(e) => { if (viagemArrastada() && podeGerirFrota && (data >= hoje || podeEditarPassadas)) e.preventDefault(); }}
                  onDrop={(e) => {
                    e.preventDefault();
                    if (data < hoje && !podeEditarPassadas) {
                      setErro(PASSADA_MSG);
                      return;
                    }
                    soltarViagem(data, e.dataTransfer.getData("text/viagem"));
                  }}
                  className={`w-full min-w-0 rounded-2xl border ${escalaGrade.colunaPad} ${data === hojeISO() ? "border-teal bg-teal/5" : "border-sus-900/10 bg-white"} ${recebendoViagem ? "ring-2 ring-teal/50" : ""}`}
                >
                  {/* Topo do dia com data e botão de Nova Viagem alinhado à direita */}
                  <div className="mb-2.5 flex items-center justify-between gap-1 border-b border-sus-900/10 pb-1.5">
                    <div className="min-w-0">
                      <span className={`block uppercase tracking-wider text-ink/60 leading-none ${escalaGrade.diaNome}`}>
                        {NOMES_DIA[di]}
                      </span>
                      <span className={`font-display font-extrabold text-sus-950 leading-tight ${escalaGrade.diaNumero}`}>
                        {data.slice(8, 10)}/{data.slice(5, 7)}
                      </span>
                    </div>
                    {podeGerirFrota && (data >= hoje || podeEditarPassadas) && (
                      <button
                        type="button"
                        onClick={() => {
                          if (alocandoEm === `nova:${data}`) {
                            setAlocandoEm(null);
                          } else {
                            setAlocandoEm(`nova:${data}`);
                            setNovoDestino("");
                            setNovoVeiculo({
                              veiculo_id: "",
                              motorista: "",
                              motorista_id: "",
                              hora: "05:00",
                              retorno: retornoAutomatico("05:00"),
                            });
                          }
                        }}
                        className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs font-bold transition shrink-0 ${
                          alocandoEm === `nova:${data}`
                            ? "border-teal bg-teal text-white shadow-sm"
                            : "border-teal/30 bg-teal/5 text-teal hover:border-teal hover:bg-teal hover:text-white"
                        }`}
                        title={`Criar nova viagem para ${data.slice(8, 10)}/${data.slice(5, 7)}`}
                      >
                        <Plus className="h-3.5 w-3.5" />
                        <span>Viagem</span>
                      </button>
                    )}
                  </div>

                  {/* Formulário de criação de nova viagem neste dia */}
                  {podeGerirFrota && (data >= hoje || podeEditarPassadas) && alocandoEm === `nova:${data}` && (
                    <div className="mb-2.5 rounded-xl border border-teal/40 bg-white p-2.5 text-xs shadow-sm">
                      <div className="mb-1.5 flex items-center justify-between">
                        <span className="font-bold text-teal text-xs">Nova Viagem ({data.slice(8, 10)}/{data.slice(5, 7)})</span>
                        <button
                          type="button"
                          onClick={() => setAlocandoEm(null)}
                          className="rounded p-0.5 text-ink/50 hover:bg-sand/60 hover:text-ink"
                          title="Fechar formulário"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <Label>Cidade de destino *</Label>
                      <Select
                        value={destinos.some((d) => d.nome_destino === novoDestino) ? novoDestino : ""}
                        onChange={(e) => {
                          const val = e.target.value.toUpperCase();
                          setNovoDestino(val);
                          if (val) {
                            const hAuto = horarioAutomaticoLocal(data, val);
                            setNovoVeiculo((nv) => ({ ...nv, hora: hAuto.hora, retorno: hAuto.retorno }));
                          }
                        }}
                        className="!h-9 !py-1 text-xs"
                      >
                        <option value="">Selecionar destino cadastrado…</option>
                        {destinos.filter((d) => d.ativo).map((d) => (
                          <option key={d.id} value={d.nome_destino}>
                            {d.nome_destino}{d.hospital_referencia ? ` · ${d.hospital_referencia}` : ""}
                          </option>
                        ))}
                      </Select>
                      {!destinos.some((d) => d.nome_destino === novoDestino) && novoDestino && (
                        <p className="mt-1 text-[11px] text-ink/60">Destino atual: <b>{novoDestino}</b> (fora da tabela cadastrada).</p>
                      )}

                      {/* 1. SELEÇÃO PRÉVIA DE HORÁRIOS */}
                      <div className="mt-1.5 grid grid-cols-2 gap-1.5">
                        <div>
                          <Label>Saída *</Label>
                          <Input
                            type="time"
                            value={novoVeiculo.hora}
                            onChange={(e) => {
                              const h = e.target.value;
                              setNovoVeiculo({ ...novoVeiculo, hora: h, retorno: novoVeiculo.retorno || retornoAutomatico(h) });
                            }}
                            className="!py-2 text-xs"
                          />
                        </div>
                        <div>
                          <Label>Retorno (auto +9h)</Label>
                          <Input
                            type="time"
                            value={novoVeiculo.retorno}
                            onChange={(e) => setNovoVeiculo({ ...novoVeiculo, retorno: e.target.value })}
                            placeholder={retornoAutomatico(novoVeiculo.hora || "05:00")}
                            className="!py-2 text-xs"
                          />
                        </div>
                      </div>

                      {/* 2. VEÍCULOS FILTRADOS EM TEMPO REAL */}
                      <div className="mt-1.5">
                        <Label>Veículo disponível *</Label>
                        <Select
                          value={novoVeiculo.veiculo_id}
                          onChange={(e) => setNovoVeiculo({ ...novoVeiculo, veiculo_id: e.target.value })}
                          className="!h-9 !py-1 text-xs"
                        >
                          <option value="">A definir carro</option>
                          {veiculosLivresCriacao.map((f) => (
                            <option key={f.id} value={f.id}>
                              {f.placa} · {f.modelo || "Veículo"} ({f.capacidade} pax)
                            </option>
                          ))}
                        </Select>
                        <p className="mt-1 text-[10px] text-ink/60">
                          {veiculosLivresCriacao.length} veículo(s) livre(s) na janela
                          {novoVeiculo.hora ? ` ${novoVeiculo.hora}→${novoVeiculo.retorno || retornoAutomatico(novoVeiculo.hora)}` : ""}. (Manutenção e viagens simultâneas excluídos).
                        </p>
                      </div>

                      {/* 3. MOTORISTA */}
                      <div className="mt-1.5">
                        <Label>Motorista</Label>
                        <CampoMotorista
                          motoristas={motoristasLivresCriacao}
                          motoristaId={novoVeiculo.motorista_id}
                          motoristaNome={novoVeiculo.motorista}
                          onMudar={(id, nome) => setNovoVeiculo({ ...novoVeiculo, motorista_id: id, motorista: nome })}
                        />
                      </div>

                      {(() => {
                        const confVeic = novoVeiculo.veiculo_id && dispCriacao?.veiculos.find((x) => String(x.id) === String(novoVeiculo.veiculo_id) && !x.disponivel);
                        const confMot = (novoVeiculo.motorista_id && /^\d+$/.test(novoVeiculo.motorista_id))
                          ? dispCriacao?.motoristas.find((m) => String(m.id) === String(novoVeiculo.motorista_id) && !m.disponivel)
                          : null;
                        if (!confVeic && !confMot) return null;
                        return (
                          <div className="mt-2 rounded-lg border border-red-200 bg-red-50 px-2.5 py-1.5 text-[11px] font-semibold text-red-700 flex items-start gap-1.5">
                            <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5 text-red-600" />
                            <div>
                              {confVeic && <p>Veículo já alocado neste mesmo horário ({confVeic.ocupado_por || "outra viagem"}).</p>}
                              {confMot && <p>Motorista já alocado neste mesmo horário ({confMot.ocupado_por || "outra viagem"}).</p>}
                            </div>
                          </div>
                        );
                      })()}

                      <div className="mt-2 flex gap-1.5">
                        <button
                          type="button"
                          onClick={() => criarViagemDestino(data, novoDestino.trim().toUpperCase())}
                          className="flex-1 rounded-lg bg-teal px-3 py-2 text-xs font-bold text-white hover:brightness-110"
                        >
                          Confirmar
                        </button>
                        <button
                          type="button"
                          onClick={() => setAlocandoEm(null)}
                          className="rounded-lg border border-sus-900/15 px-3 py-2 text-xs font-semibold"
                        >
                          Cancelar
                        </button>
                      </div>
                    </div>
                  )}

                  {!temViagem && alocandoEm !== `nova:${data}` && (
                    <div className="py-3 text-center">
                      <p className="text-xs font-medium text-ink/40">Sem viagens</p>
                    </div>
                  )}
                  <div className={escalaGrade.destinosGrid}>
                    {colunas.map((dd) => (
                      <div
                        key={dd.destino}
                        className={`w-full min-w-0 overflow-hidden rounded-xl bg-sand/50 ${escalaGrade.grupoPad} ${escalaGrade.multiColuna && dd.viagens.length > 1 ? "md:col-span-full" : ""}`}
                      >
                        <div className="mb-1.5 flex min-w-0 items-center gap-1.5">
                          <p className="min-w-0 truncate text-xs font-extrabold text-sus-950">{dd.destino}</p>
                          {podeGerirFrota && podeEditar && dd.viagens.length === 0 && (data >= hoje || podeAlterarPassageirosPassadas) && (
                            <button
                              type="button"
                              onClick={() => gerarViagemAuto(data, dd.destino)}
                              className="ml-auto inline-flex items-center gap-1 rounded-lg bg-teal px-2.5 py-1 text-[10px] font-bold text-white hover:brightness-110"
                              title="Gerar viagem com base nos pacientes da fila e organizar passageiros"
                            >
                              <Sparkles className="h-3 w-3" /> Gerar viagem
                            </button>
                          )}
                        </div>
                        <div
                          className={escalaGrade.viagensGrid}
                          style={
                            escalaGrade.viagensGridCols
                              ? { gridTemplateColumns: escalaGrade.viagensGridCols }
                              : undefined
                          }
                        >
                          {dd.viagens.map((v) => {
                        const chave = `${v.id}`;
                        const bloqueado = !!destArrasto && !destinoCompativel(destArrasto, v.destino);
                        const arrastViag = arrastando?.startsWith("viag:") ?? false;
                        return (
                          <div
                            key={chave}
                            draggable={podeGerirFrota && (data >= hoje || podeEditarPassadas)}
                            onDragStart={(e) => {
                              if (data < hoje && !podeEditarPassadas) {
                                e.preventDefault();
                                setErro(PASSADA_MSG);
                                return;
                              }
                              if (podeGerirFrota) dragViagem(e, v, data);
                            }}
                            onDragEnd={() => setArrastando(null)}
                            onClick={(e) => {
                              e.stopPropagation();
                              if (arrastando) return;
                              abrirEditarViagem(v);
                            }}
                            onDragOver={(e) => e.preventDefault()}
                            onDrop={(e) => {
                              e.preventDefault();
                              const tv = e.dataTransfer.getData("text/viagem");
                              if (tv) {
                                e.stopPropagation();
                                if (data < hoje && !podeEditarPassadas) {
                                  setErro(PASSADA_MSG);
                                  return;
                                }
                                soltarViagem(data, tv);
                                return;
                              }
                              if (!podeEditar) { setArrastando(null); return; }
                              const f = e.dataTransfer.getData("text/fila");
                              if (f) {
                                if (data < hoje && !podeAlterarPassageirosPassadas) {
                                  setErro(PASSADA_MSG);
                                  setArrastando(null);
                                  return;
                                }
                                if (v.veiculo_id && v.vagas <= 0) { setErro(`Veículo ${v.veiculo_placa || ""} lotado.`); setArrastando(null); return; }
                                alocar(Number(f), v.id, v.destino);
                                return;
                              }
                              const d = e.dataTransfer.getData("text/pass");
                              if (d) {
                                if (data < hoje && !podeAlterarPassageirosPassadas) {
                                  setErro(PASSADA_MSG);
                                  setArrastando(null);
                                  return;
                                }
                                const [vid, pid] = d.split(":").map(Number);
                                mover(vid, pid, v.id, v.destino);
                              }
                            }}
                            className={`flex w-full min-w-0 flex-col overflow-hidden ${escalaGrade.viagemPad} rounded-xl border bg-white ${bloqueado ? "border-red-400 ring-1 ring-red-300" : arrastando ? "border-dashed border-teal" : "border-sus-900/15"} ${podeGerirFrota ? "cursor-grab active:cursor-grabbing" : ""} ${arrastViag && arrastando === `viag:${v.id}:${data}` ? "opacity-50" : ""}`}
                            title={bloqueado && destArrasto ? msgDestino(destArrasto) : nomeViagem(v)}
                          >
                            <p className={`min-w-0 truncate font-extrabold text-sus-950 ${escalaGrade.viagemTitulo}`} title={v.nome || nomeViagem(v)}>
                              {v.nome || nomeViagem(v)}
                            </p>
                            <div className="mt-1 flex min-w-0 items-center gap-1.5 text-xs">
                              <p className={`min-w-0 flex-1 truncate rounded bg-sus-900/10 font-display font-bold text-sus-900 ${escalaGrade.viagemVeiculo}`} title={v.veiculo_id ? (v.veiculo_placa ? `${v.veiculo_modelo || "Veículo"} · placa ${v.veiculo_placa}` : (v.veiculo_modelo || "Veículo")) : "Viagem sem carro definido"}>{v.veiculo_id ? (v.veiculo_modelo || "Veículo") : "Sem carro"}</p>
                              {v.veiculo_id && (
                                <span className="ml-auto shrink-0 font-extrabold text-xs" title={v.veiculo_placa ? `Placa ${v.veiculo_placa} · ${v.ocupados}/${v.capacidade || "—"} assentos` : `${v.ocupados}/${v.capacidade || "—"} assentos`}>{v.ocupados}/{v.capacidade || "—"}</span>
                              )}
                            </div>
                            {v.veiculo_placa && v.veiculo_modelo && (
                              <p className="mt-0.5 truncate text-[11px] font-medium text-ink/60" title={`Placa ${v.veiculo_placa}`}>Placa {v.veiculo_placa}</p>
                            )}
                            {!v.veiculo_id && v.passageiros.length > 0 && (
                              <p className="mt-1.5 w-full truncate text-xs font-bold text-amber-700" title={`${v.passageiros.length} passageiro(s) sem carro definido`}>
                                {v.passageiros.length} passageiro(s)
                              </p>
                            )}
                            {sugestao[`viag:${v.id}`] && (
                              <p className="mt-1 rounded-lg bg-teal/10 px-2.5 py-1 text-xs font-semibold text-teal">{sugestao[`viag:${v.id}`]}</p>
                            )}
                            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-sus-900/10">
                              <div
                                className={`h-full rounded-full ${v.capacidade && v.ocupados >= v.capacidade ? "bg-red-500" : v.capacidade && v.ocupados >= v.capacidade * 0.75 ? "bg-amber-500" : "bg-teal"}`}
                                style={{ width: v.capacidade ? `${Math.min(100, (v.ocupados / v.capacidade) * 100)}%` : "0%" }}
                              />
                            </div>
                            {v.capacidade > 0 && v.ocupados >= v.capacidade && (
                              <p className="mt-1 text-xs font-bold text-red-600">Lotado</p>
                            )}
                            {bloqueado && destArrasto && (
                              <p className="mt-1 text-xs font-bold text-red-600">Destino diferente</p>
                            )}
                            <p className={`mt-1 min-w-0 truncate font-medium text-ink/70 ${escalaGrade.viagemMotorista}`}>{v.motorista || "Motorista a definir"}{v.hora_saida ? ` · ${v.hora_saida}→${v.hora_retorno || retornoAutomatico(v.hora_saida)}` : ""}</p>
                            {v.passageiros.length > 0 && (
                              <div className="mt-1 flex flex-wrap items-center gap-1 text-[10px]">
                                <span className="inline-flex items-center gap-0.5 rounded-full bg-emerald-50 px-2 py-0.5 font-bold text-emerald-800 border border-emerald-200" title="Passageiros com presença confirmada">
                                  <CheckCircle2 className="h-2.5 w-2.5 text-emerald-600" />
                                  {v.confirmados ?? v.passageiros.filter((p) => p.status_confirmacao === "confirmado").length} confirmados
                                </span>
                                {(v.pendentes ?? v.passageiros.filter((p) => !p.status_confirmacao || p.status_confirmacao === "pendente").length) > 0 && (
                                  <span className="inline-flex items-center gap-0.5 rounded-full bg-amber-50 px-2 py-0.5 font-semibold text-amber-800 border border-amber-200" title="Aguardando confirmação do paciente">
                                    <Clock className="h-2.5 w-2.5 text-amber-600" />
                                    {v.pendentes ?? v.passageiros.filter((p) => !p.status_confirmacao || p.status_confirmacao === "pendente").length} pendentes
                                  </span>
                                )}
                                {(v.desistencias ?? v.passageiros.filter((p) => p.status_confirmacao && p.status_confirmacao !== "confirmado" && p.status_confirmacao !== "pendente").length) > 0 && (
                                  <span className="inline-flex items-center gap-0.5 rounded-full bg-red-50 px-2 py-0.5 font-semibold text-red-700 border border-red-200" title="Desistências ou faltas">
                                    <XCircle className="h-2.5 w-2.5 text-red-600" />
                                    {v.desistencias ?? v.passageiros.filter((p) => p.status_confirmacao && p.status_confirmacao !== "confirmado" && p.status_confirmacao !== "pendente").length}
                                  </span>
                                )}
                              </div>
                            )}
                            <div className="mt-auto flex flex-wrap items-center gap-x-2 gap-y-1.5 border-t border-sus-900/5 pt-2">
                              <span className="shrink-0 rounded-lg bg-sus-900/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-sus-900">
                                {rotuloStatusViagem(v.status)}
                              </span>
                              {podeVerPacientes && (
                                <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-1.5">
                                  {(v.data_viagem >= hoje || podeAlterarPassageirosPassadas) && (
                                    <button
                                      type="button"
                                      onClick={(ev) => {
                                        ev.stopPropagation();
                                        abrirModalAddPassageiro(v);
                                      }}
                                      className="inline-flex min-h-[30px] items-center justify-center gap-1 whitespace-nowrap rounded-lg bg-teal px-2.5 py-1 text-center text-[10px] font-bold leading-tight text-white transition hover:brightness-110"
                                      title="Adicionar pessoas à viagem"
                                    >
                                      <UserPlus className="h-3.5 w-3.5 shrink-0" />
                                      <span>Adicionar pessoas</span>
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    onClick={(ev) => {
                                      ev.stopPropagation();
                                      void abrirOrdem(v);
                                    }}
                                    className="inline-flex min-h-[30px] items-center justify-center gap-1 whitespace-nowrap rounded-lg bg-sus-900/10 px-2.5 py-1 text-[10px] font-bold text-sus-900 transition hover:bg-sus-900/15"
                                    title="Imprimir ordem de circulação"
                                  >
                                    <Printer className="h-3.5 w-3.5 shrink-0" /> Imprimir
                                  </button>
                                </div>
                              )}
                            </div>
                          </div>
                        );
                      })}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Fila de espera — painel inferior (restrito: só TFD vê PII) */}
        {!podeVerPacientes && (
          <p className="rounded-2xl border border-sus-900/10 bg-white p-4 text-xs text-ink/55">
            Quadro em modo gestão de frota: veículos e motoristas liberados; pacientes e fila de espera ocultos para este perfil.
          </p>
        )}
        {podeVerPacientes && (
        <section
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            const d = e.dataTransfer.getData("text/pass");
            if (d) {
              const [vid, pid] = d.split(":").map(Number);
              devolver(vid, pid);
            }
          }}
          className={`rounded-2xl border bg-white p-3 ${arrastando?.startsWith("pass:") ? "border-dashed border-teal ring-2 ring-teal/30" : "border-sus-900/10"}`}
        >
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <p className="font-display text-sm font-bold text-sus-950">Fila de espera ({filaFiltrada.length})</p>
            {podeEditar && (
              <>
                <span className="rounded-lg bg-teal/10 px-2 py-1 text-[11px] font-bold text-teal">
                  {selecionadasFila.size} selecionado(s)
                </span>
                <button
                  type="button"
                  onClick={selecionarTodasFila}
                  disabled={filaFiltrada.length === 0}
                  className="rounded-lg border border-sus-900/15 px-2 py-1 text-[11px] font-bold text-sus-900 hover:bg-sand disabled:opacity-40"
                  title="Selecionar todos os pacientes visíveis nos filtros atuais"
                >
                  Selecionar todos
                </button>
                {selecionadasFila.size > 0 && (
                  <button
                    type="button"
                    onClick={() => setSelecionadasFila(new Set())}
                    className="rounded-lg px-2 py-1 text-[11px] font-bold text-ink/60 hover:bg-sand"
                  >
                    Limpar seleção
                  </button>
                )}
              </>
            )}
            <Input
              type="date"
              value={filtroDia}
              onChange={(e) => setFiltroDia(e.target.value)}
              className="!w-auto !py-2 text-xs"
              title="Filtrar por dia específico"
            />
            <Input value={buscaDestino} onChange={(e) => setBuscaDestino(e.target.value.toUpperCase())} placeholder="Cidade destino…" title="Filtrar por cidade de destino" className="!w-44 !py-2 text-xs" />
            <Input value={buscaPsf} onChange={(e) => setBuscaPsf(e.target.value.toUpperCase())} placeholder="PSF origem…" title="Filtrar por PSF de origem" className="!w-44 !py-2 text-xs" />
            {(filtroDia || buscaDestino.trim() || buscaPsf.trim()) && (
              <button
                onClick={() => { setFiltroDia(""); setBuscaDestino(""); setBuscaPsf(""); }}
                className="rounded-xl border border-sus-900/15 px-3 py-2 text-xs font-bold text-sus-900 hover:bg-sand"
                title="Limpar filtros da fila"
              >
                <X className="h-4 w-4" />
              </button>
            )}
            <div className="inline-flex items-center gap-1 rounded-xl border border-sus-900/10 bg-sand/50 p-1" title="Modo de visualização da fila">
              <span className="px-2 text-[11px] font-bold text-ink/55">Agrupar fila por:</span>
              {(["destino", "data"] as const).map((m) => (
                <button
                  key={m}
                  onClick={() => setAgrupFila(m)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-bold transition ${agrupFila === m ? "bg-sus-900 text-white" : "text-sus-900 hover:bg-white"}`}
                >
                  {m === "destino" ? "Cidade/Destino" : "Dia/Data"}
                </button>
              ))}
            </div>
            {podeEditar && (
              <button onClick={abrirPuxar} disabled={candLoading} className="rounded-xl bg-sus-900/10 px-3 py-2 text-xs font-bold text-sus-900 hover:bg-sus-900/15 disabled:opacity-50">
                {candLoading ? "Buscando…" : "Puxar agendados para a fila"}
              </button>
            )}
            {podeEditar && (
              <button onClick={() => abrirFilaModal()} className="ml-auto rounded-lg bg-teal p-2 text-white hover:brightness-110" title="Novo na fila"><Plus className="h-4 w-4" /></button>
            )}
          </div>
          {(filtroDia || buscaDestino.trim() || buscaPsf.trim()) && (
            <p className="mb-2 text-xs text-ink/55">
              Fila filtrada{filtroDia ? ` · dia ${fmtDia(filtroDia)}` : ""}{buscaDestino.trim() ? ` · cidade “${buscaDestino.trim()}”` : ""}{buscaPsf.trim() ? ` · PSF “${buscaPsf.trim()}”` : ""} — salva no seu perfil.
            </p>
          )}
          {podeEditar && selecionadasFila.size > 0 && (
            <div className="sticky top-0 z-10 mb-2 flex flex-wrap items-center gap-2 rounded-xl border-2 border-teal bg-teal/10 px-3 py-2 shadow-sm">
              <span className="text-xs font-bold text-sus-950">
                {selecionadasFila.size} paciente(s) selecionado(s)
              </span>
              <Button
                type="button"
                onClick={() => { setErro(""); setModalLoteFila(true); }}
                className="ml-auto bg-teal text-white text-xs font-bold flex items-center gap-1.5 !h-8"
              >
                <Pencil className="h-3.5 w-3.5" /> Editar selecionados
              </Button>
              <button
                type="button"
                onClick={() => setSelecionadasFila(new Set())}
                className="rounded-lg border border-sus-900/15 bg-white px-2.5 py-1.5 text-xs font-bold text-ink/70 hover:bg-sand"
              >
                Limpar
              </button>
            </div>
          )}
          <div className="max-h-[42vh] space-y-3 overflow-y-auto pr-1">
            {gruposFila.map((g) => (
              <div key={g.chave}>
                <p className="mb-1.5 flex items-center gap-2 text-xs font-extrabold uppercase tracking-wide text-sus-900/70">
                  <span className="rounded-lg bg-sus-900/10 px-2.5 py-1">{g.titulo}</span>
                  <span className="font-semibold normal-case text-ink/45">{g.itens.length} paciente(s)</span>
                </p>
                <div className="grid gap-1.5 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 2xl:grid-cols-6">
                  {g.itens.map((f) => {
                    const viagemSugerida = viagemCompativelParaFila(f);
                    return (
                      <div
                        key={f.id}
                        draggable={podeEditar}
                        onDragStart={(e) => dragFila(e, f.id)}
                        onDragEnd={() => setArrastando(null)}
                        onClick={() => setSelFila(selFila === f.id ? null : f.id)}
                        className={`min-w-0 cursor-pointer rounded-lg border p-1.5 text-[11px] leading-tight ${selFila === f.id ? "border-teal bg-teal/5 ring-1 ring-teal" : "border-sus-900/10 bg-sand/50 hover:border-teal/40"}`}
                      >
                        <div className="flex items-center gap-1 min-w-0">
                          {podeEditar && (
                            <input
                              type="checkbox"
                              checked={selecionadasFila.has(f.id)}
                              onClick={(e) => e.stopPropagation()}
                              onChange={() => toggleSelecionadaFila(f.id)}
                              className="h-3.5 w-3.5 shrink-0 accent-teal cursor-pointer"
                              title="Selecionar para edição em lote"
                              aria-label={`Selecionar ${f.paciente_nome} para edição em lote`}
                            />
                          )}
                          <span className="truncate font-bold text-sus-950">{f.paciente_nome}</span>
                          <span className={`shrink-0 inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-bold leading-none ${f.prioridade === "urgente" ? "bg-red-100 text-red-700" : "bg-sus-900/10 text-sus-900"}`}>
                            {rotuloPrioridade(f.prioridade)}
                          </span>
                        </div>
                        <p className="truncate text-ink/55">Nasc. {fmtNasc(f.paciente_nascimento)} · {f.paciente_cpf || "sem CPF"}</p>
                        <p className="truncate font-semibold text-sus-900">{f.destino}</p>
                        <p className="truncate text-ink/55">{f.unidade || "—"}{f.hora_consulta ? ` · ${f.hora_consulta}` : ""}</p>
                        {f.acompanhante && (
                          <p className="mt-1 flex flex-wrap gap-1">
                            <span className="rounded-full bg-teal/15 px-1.5 py-px font-semibold text-teal" title={f.acompanhante_nome || f.acompanhante_cpf || "com acompanhante"}>c/ acomp.{f.acompanhante_nome ? ` · ${f.acompanhante_nome}` : ""}</span>
                          </p>
                        )}
                        {viagemSugerida && podeEditar && (
                          <button
                            type="button"
                            onClick={(ev) => {
                              ev.stopPropagation();
                              alocar(f.id, viagemSugerida.id, viagemSugerida.destino);
                            }}
                            className="mt-1 flex w-full items-center justify-center gap-1 rounded bg-teal/15 px-1.5 py-1 text-[10px] font-bold text-teal hover:bg-teal hover:text-white transition-colors"
                            title={`Alocar imediatamente na viagem para ${viagemSugerida.destino} em ${fmtDia(viagemSugerida.data_viagem)} (${viagemSugerida.vagas || '—'} vagas)`}
                          >
                            <Sparkles className="h-2.5 w-2.5" />
                            Alocar ({viagemSugerida.vagas > 0 ? `${viagemSugerida.vagas} vaga(s)` : "viagem aberta"})
                          </button>
                        )}
                        {podeEditar && (
                          <div className="mt-1 flex gap-1">
                            <button onClick={(ev) => { ev.stopPropagation(); abrirFilaModal(f); }} className="rounded-md p-1 text-sus-800 hover:bg-sus-100" title="Editar"><Pencil className="h-3 w-3" /></button>
                            <button
                              onClick={(ev) => {
                                ev.stopPropagation();
                                setFilaCancelarAlvo(f);
                              }}
                              className="rounded-md p-1 text-red-600 hover:bg-red-50"
                              title="Excluir"
                            >
                              <Trash2 className="h-3 w-3" />
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
            {gruposFila.length === 0 && <p className="py-6 text-center text-xs text-ink/45">Fila vazia. Arraste passageiros de volta para cá.</p>}
          </div>
        </section>
        )}
      </div>

      {puxarAberto && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={() => setPuxarAberto(false)}>
          <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white shadow-card" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between p-6 pb-3">
              <div>
                <p className="font-display text-base font-bold text-sus-950">Puxar agendados para a fila</p>
                <p className="mt-0.5 text-xs text-ink/55">
                  {candidatos.length} pessoa(s) agendada(s) fora da fila. Cada pessoa entra uma vez,
                  mesmo com vários procedimentos no mesmo dia. Desmarque quem <b>não</b> precisa de transporte.
                </p>
              </div>
              <button onClick={() => setPuxarAberto(false)} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar"><X className="h-4 w-4" /></button>
            </div>
            <div className="flex gap-2 px-6 pb-2">
              <button
                onClick={() => setSelCand(new Set(candidatos.map((c) => c.exame_fila_id)))}
                className="rounded-xl bg-sus-900/10 px-3 py-1.5 text-xs font-bold text-sus-900 hover:bg-sus-900/15"
              >
                Marcar todos
              </button>
              <button
                onClick={() => setSelCand(new Set())}
                className="rounded-xl border border-sus-900/15 px-3 py-1.5 text-xs font-bold text-sus-900 hover:bg-sand"
              >
                Desmarcar todos
              </button>
              <span className="ml-auto self-center text-xs font-semibold text-teal">{selCand.size} selecionado(s)</span>
            </div>
            <div className="flex-1 space-y-4 overflow-y-auto px-6 py-2">
              {(() => {
                const grupos = new Map<string, CandidatoPuxar[]>();
                for (const c of candidatos) {
                  const chave = c.data_agendada || "sem-data";
                  const arr = grupos.get(chave);
                  if (arr) arr.push(c);
                  else grupos.set(chave, [c]);
                }
                const diasOrdenados = [...grupos.keys()].sort((a, b) => {
                  if (a === "sem-data") return 1;
                  if (b === "sem-data") return -1;
                  return a.localeCompare(b);
                });
                return diasOrdenados.map((diaKey) => {
                  const itensDia = grupos.get(diaKey) || [];
                  const todosDiaMarcados = itensDia.every((c) => selCand.has(c.exame_fila_id));
                  return (
                    <div key={diaKey} className="space-y-2">
                      <div className="sticky top-0 z-10 flex items-center justify-between rounded-xl bg-sand px-3 py-1.5 text-xs border border-sus-900/10">
                        <span className="font-display font-bold text-sus-950">
                          {diaKey === "sem-data" ? "Sem data agendada" : fmtDia(diaKey)} ({itensDia.length})
                        </span>
                        <button
                          type="button"
                          onClick={() => setSelCand((s) => {
                            const n = new Set(s);
                            if (todosDiaMarcados) {
                              for (const c of itensDia) n.delete(c.exame_fila_id);
                            } else {
                              for (const c of itensDia) n.add(c.exame_fila_id);
                            }
                            return n;
                          })}
                          className="font-bold text-teal hover:underline"
                        >
                          {todosDiaMarcados ? "Desmarcar dia" : "Marcar dia"}
                        </button>
                      </div>
                      {itensDia.map((c) => {
                        const marcado = selCand.has(c.exame_fila_id);
                        return (
                          <label
                            key={c.exame_fila_id}
                            className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 text-xs transition ${marcado ? "border-teal bg-teal/5" : "border-sus-900/10 bg-sand/40 opacity-70"}`}
                          >
                            <input
                              type="checkbox"
                              checked={marcado}
                              onChange={() => setSelCand((s) => {
                                const n = new Set(s);
                                if (n.has(c.exame_fila_id)) n.delete(c.exame_fila_id);
                                else n.add(c.exame_fila_id);
                                return n;
                              })}
                              className="mt-0.5 h-4 w-4 accent-teal"
                            />
                            <div className="min-w-0 flex-1">
                              <div className="flex items-center gap-1.5 min-w-0">
                                <span className="truncate font-bold text-sus-950">{c.paciente_nome}</span>
                                <span className={`shrink-0 inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-bold leading-none ${c.prioridade === "urgente" ? "bg-red-100 text-red-700" : "bg-sus-900/10 text-sus-900"}`}>
                                  {rotuloPrioridade(c.prioridade)}
                                </span>
                              </div>
                              <p className="truncate text-ink/70">{c.exame}</p>
                              <p className="mt-0.5 text-ink/55">
                                {c.destino}{c.hora_agendada ? ` · ${c.hora_agendada}` : ""}
                              </p>
                            </div>
                          </label>
                        );
                      })}
                    </div>
                  );
                });
              })()}
              {candidatos.length === 0 && (
                <p className="py-8 text-center text-xs text-ink/45">Nenhum agendado fora da fila. Nada a puxar.</p>
              )}
            </div>
            <div className="flex flex-wrap gap-2 border-t border-sus-900/10 p-4">
              <Button onClick={confirmarPuxar} disabled={candidatos.length === 0 || selCand.size === 0 || ignorandoPuxar} className="flex-1">
                <Plus className="h-4 w-4" /> Adicionar {selCand.size} à fila
              </Button>
              <button
                type="button"
                onClick={ignorarSelecionadosPuxar}
                disabled={candidatos.length === 0 || selCand.size === 0 || ignorandoPuxar}
                className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs font-bold text-red-700 hover:bg-red-100 disabled:opacity-50"
                title="Remove permanentemente os pedidos selecionados desta lista"
              >
                {ignorandoPuxar ? "Ignorando…" : `Ignorar selecionados (${selCand.size})`}
              </button>
              <button onClick={() => setPuxarAberto(false)} className="rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-bold text-sus-900 hover:bg-sand">
                Cancelar
              </button>
            </div>
          </div>
        </div>
      )}

      {reagendar && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={() => setReagendar(null)}>
          <div className="max-h-[90vh] w-full max-w-lg overflow-auto rounded-2xl bg-white p-6 shadow-card" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between">
              <p className="font-display text-base font-bold text-sus-950">Confirmar reagendamento</p>
              <button onClick={() => setReagendar(null)} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar"><X className="h-4 w-4" /></button>
            </div>
            <div className="rounded-2xl bg-sand/60 p-4 text-sm">
              <p className="font-bold text-sus-950">{reagendar.nome}</p>
              <p className="mt-1 text-ink/70">
                De <b>{fmtDia(reagendar.origem)}</b> para <b>{fmtDia(reagendar.destino)}</b>
                {reagendar.hora_saida ? ` · saída ${reagendar.hora_saida}${reagendar.hora_retorno ? ` → ${reagendar.hora_retorno}` : ""}` : ""}
              </p>
              <p className="mt-2 rounded-xl bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">
                {reagendar.passageiros} passageiro(s) vinculado(s) serão reagendados junto.
              </p>
              {(reagendar.conflitoVeiculo || reagendar.conflitoMotorista) && (
                <div className="mt-2 space-y-1 rounded-xl bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                  <p>Conflito no novo dia/horário:</p>
                  {reagendar.conflitoVeiculo && <p>· Veículo ocupado ({reagendar.conflitoVeiculo}) — será definido como <b>A definir</b>.</p>}
                  {reagendar.conflitoMotorista && <p>· Motorista ocupado ({reagendar.conflitoMotorista}) — será definido como <b>A definir</b>.</p>}
                </div>
              )}
            </div>
            {erro && <p className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
            <div className="mt-4 flex gap-2">
              <Button onClick={confirmarReagendar} disabled={reagendando} className="flex-1">
                {reagendando ? "Reagendando…" : "Confirmar reagendamento"}
              </Button>
              <button onClick={() => setReagendar(null)} className="rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-bold text-sus-900 hover:bg-sand">
                Cancelar
              </button>
            </div>
          </div>
        </div>
      )}

      {modalFila && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={() => setModalFila(false)}>
          <div className="max-h-[90vh] w-full max-w-2xl overflow-auto rounded-2xl bg-white p-6 shadow-card" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <p className="font-display text-base font-bold text-sus-950">{editFila ? "Editar fila de viagem" : "Novo na fila de viagem"}</p>
              <button onClick={() => setModalFila(false)} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar"><X className="h-4 w-4" /></button>
            </div>
            <div className="grid gap-3 md:grid-cols-2">
              <div className="md:col-span-2">
                <BuscaPacienteAutocomplete
                  pacienteId={formFila.paciente_id}
                  onSelect={(p) => {
                    setFormFila((prev) => ({
                      ...prev,
                      paciente_id: p ? String(p.id) : "",
                    }));
                  }}
                  label="Paciente"
                  obrigatorio
                  placeholder="Buscar paciente por nome, CPF ou CNS…"
                />
              </div>

              <div className="relative">
                <Label>Cidade de destino *</Label>
                <Input
                  value={formFila.destino}
                  onFocus={() => setDestinoDropdownAberto(true)}
                  onChange={(e) => {
                    setFormFila({ ...formFila, destino: e.target.value.toUpperCase() });
                    setDestinoDropdownAberto(true);
                  }}
                  placeholder="Ex: BELO HORIZONTE"
                  autoComplete="off"
                />
                {destinoDropdownAberto && destinosFiltrados.length > 0 && (
                  <div
                    className="absolute left-0 right-0 top-full z-20 mt-1 max-h-48 overflow-y-auto rounded-xl border border-sus-900/10 bg-white shadow-lg"
                    onMouseDown={(e) => e.preventDefault()}
                  >
                    {destinosFiltrados.map((d) => (
                      <button
                        key={d.id}
                        type="button"
                        onClick={() => {
                          setFormFila((prev) => ({
                            ...prev,
                            destino: d.nome_destino,
                            unidade: (!prev.unidade && d.hospital_referencia) ? d.hospital_referencia : prev.unidade,
                          }));
                          setDestinoDropdownAberto(false);
                        }}
                        className="flex w-full items-center justify-between px-3 py-2 text-left text-xs hover:bg-teal/5 transition-colors border-b border-sus-900/5 last:border-b-0 cursor-pointer"
                      >
                        <span className="font-bold text-sus-950">{d.nome_destino}</span>
                        {d.hospital_referencia && (
                          <span className="text-[11px] text-ink/55 truncate max-w-[200px]">
                            {d.hospital_referencia}
                          </span>
                        )}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <div>
                <Label>Unidade / hospital</Label>
                <Input
                  list="lista-historico-unidades-fila"
                  value={formFila.unidade}
                  onChange={(e) => setFormFila({ ...formFila, unidade: e.target.value })}
                  placeholder="Ex: Hospital das Clínicas"
                />
                <datalist id="lista-historico-unidades-fila">
                  {historicoUnidades.map((h) => (
                    <option key={h} value={h} />
                  ))}
                </datalist>
                {historicoUnidades.length > 0 && !formFila.unidade && (
                  <div className="mt-1 flex flex-wrap gap-1">
                    <span className="text-[10px] text-ink/50 self-center mr-0.5">Sugeridos:</span>
                    {historicoUnidades.slice(0, 4).map((h) => (
                      <button
                        key={h}
                        type="button"
                        onClick={() => setFormFila((prev) => ({ ...prev, unidade: h }))}
                        className="rounded-md bg-sus-900/5 hover:bg-teal/10 hover:text-teal px-1.5 py-0.5 text-[10px] text-ink/70 transition-colors"
                        title={`Usar ${h}`}
                      >
                        + {h}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <div className="md:col-span-2">
                <Label>Tratamento / exame</Label>
                <Input
                  value={formFila.tratamento}
                  onChange={(e) => setFormFila({ ...formFila, tratamento: e.target.value })}
                  placeholder="Ex: Quimioterapia, Hemodiálise, Consulta"
                />
              </div>

              <div className="md:col-span-2">
                <button
                  type="button"
                  onClick={() => setFormFila({ ...formFila, agendar: !formFila.agendar })}
                  aria-expanded={formFila.agendar}
                  className={`flex w-full items-center justify-between rounded-xl border px-4 py-3 text-left transition ${formFila.agendar ? "border-teal bg-teal/5" : "border-sus-900/15 bg-sand/40 hover:border-teal/50"}`}
                >
                  <span>
                    <span className="block text-[11px] font-bold uppercase tracking-wide text-sus-900/55">Agendamento</span>
                    <span className="block text-xs text-ink/55">{formFila.agendar ? "Etapa 2 expandida: data e horário da consulta." : "Etapa 2: expandir para marcar data e horário."}</span>
                  </span>
                  <span className={`rounded-full px-3 py-1.5 text-xs font-bold ${formFila.agendar ? "bg-teal text-white" : "bg-sus-900/10 text-sus-900"}`}>
                    {formFila.agendar ? "Ocultar" : "Agendar Atendimento"}
                  </span>
                </button>
              </div>

              {formFila.agendar && (
                <>
                  <div>
                    <Label>Data da consulta *</Label>
                    <Input
                      type="date"
                      value={formFila.data_consulta}
                      onChange={(e) => setFormFila({ ...formFila, data_consulta: e.target.value })}
                    />
                  </div>
                  <div>
                    <Label>Horário da consulta</Label>
                    <Input
                      type="time"
                      value={formFila.hora_consulta}
                      onChange={(e) => setFormFila({ ...formFila, hora_consulta: e.target.value })}
                    />
                  </div>
                </>
              )}

              <div>
                <Label>Risco / prioridade</Label>
                <Select value={formFila.prioridade} onChange={(e) => setFormFila({ ...formFila, prioridade: e.target.value })}>
                  {PRIOS.map((p) => <option key={p.value} value={p.value}>{p.rotulo}</option>)}
                </Select>
              </div>

              <label className="flex items-end gap-2 pb-2 text-sm"><input type="checkbox" checked={formFila.acompanhante} onChange={(e) => { const v = e.target.checked; setFormFila({ ...formFila, acompanhante: v, ...(v ? {} : { acompanhante_id: "", acompanhante_nome: "", acompanhante_cpf: "" }) }); if (!v) setBuscaAcomp(""); }} className="h-4 w-4 accent-teal" /> Com acompanhante</label>
              {formFila.acompanhante && (
                <div className="grid gap-3 rounded-2xl border border-teal/30 bg-teal/5 p-3 md:col-span-2">
                  <div className="md:col-span-2">
                    <BuscaPacienteAutocomplete
                      pacienteId={formFila.acompanhante_id}
                      onSelect={(p) => {
                        if (p) {
                          setFormFila((prev) => ({
                            ...prev,
                            acompanhante_id: String(p.id),
                            acompanhante_nome: p.nome,
                            acompanhante_cpf: p.cpf || "",
                          }));
                        } else {
                          setFormFila((prev) => ({
                            ...prev,
                            acompanhante_id: "",
                          }));
                        }
                      }}
                      label="Vincular acompanhante cadastrado (opcional)"
                      obrigatorio={false}
                      placeholder="Buscar acompanhante por nome, CPF ou CNS…"
                    />
                  </div>
                  <div>
                    <Label>Nome completo do acompanhante</Label>
                    <Input
                      value={formFila.acompanhante_nome}
                      onChange={(e) => setFormFila({ ...formFila, acompanhante_nome: e.target.value })}
                      placeholder="Nome do acompanhante"
                    />
                  </div>
                  <div>
                    <Label>CPF do acompanhante</Label>
                    <Input
                      value={formFila.acompanhante_cpf}
                      onChange={(e) => setFormFila({ ...formFila, acompanhante_cpf: e.target.value.replace(/\D/g, "").slice(0, 11) })}
                      placeholder="Somente números"
                      inputMode="numeric"
                    />
                  </div>
                </div>
              )}
              <div className="md:col-span-2"><Label>Observações</Label><Input value={formFila.observacoes} onChange={(e) => setFormFila({ ...formFila, observacoes: e.target.value })} /></div>
            </div>
            {erro && <p className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
            <Button onClick={salvarFila} className="mt-4 w-full"><Plus className="h-4 w-4" />{editFila ? "Atualizar" : "Entrar na fila"}</Button>
          </div>
        </div>
      )}

      {modalLoteFila && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={() => setModalLoteFila(false)}>
          <div className="max-h-[90vh] w-full max-w-xl overflow-auto rounded-2xl bg-white p-6 shadow-card" onClick={(e) => e.stopPropagation()}>
            <div className="mb-1 flex items-center justify-between">
              <p className="font-display text-base font-bold text-sus-950">Editar selecionados</p>
              <button onClick={() => setModalLoteFila(false)} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar"><X className="h-4 w-4" /></button>
            </div>
            <p className="mb-4 text-xs text-ink/60">
              {selecionadasFila.size} registro(s) selecionado(s). Preencha apenas os campos que deseja alterar; os demais permanecem como estão.
            </p>
            <div className="grid gap-3 md:grid-cols-2">
              <div className="md:col-span-2">
                <Label>Cidade de destino</Label>
                <Input
                  value={formLoteFila.destino}
                  onChange={(e) => setFormLoteFila({ ...formLoteFila, destino: e.target.value.toUpperCase() })}
                  placeholder="Deixe em branco para manter"
                />
              </div>
              <div className="md:col-span-2">
                <Label>Unidade / hospital</Label>
                <Input
                  list="lista-historico-unidades-fila-lote"
                  value={formLoteFila.unidade}
                  onChange={(e) => setFormLoteFila({ ...formLoteFila, unidade: e.target.value })}
                  placeholder="Deixe em branco para manter"
                />
                <datalist id="lista-historico-unidades-fila-lote">
                  {historicoUnidades.map((h) => (
                    <option key={h} value={h} />
                  ))}
                </datalist>
              </div>
              <div>
                <Label>Data da consulta</Label>
                <Input
                  type="date"
                  value={formLoteFila.data_consulta}
                  onChange={(e) => setFormLoteFila({ ...formLoteFila, data_consulta: e.target.value })}
                />
              </div>
              <div>
                <Label>Prioridade</Label>
                <Select
                  value={formLoteFila.prioridade}
                  onChange={(e) => setFormLoteFila({ ...formLoteFila, prioridade: e.target.value })}
                >
                  <option value="">Manter atual</option>
                  {PRIOS.map((p) => <option key={p.value} value={p.value}>{p.rotulo}</option>)}
                </Select>
              </div>
              <div className="md:col-span-2">
                <Label>Status</Label>
                <Select
                  value={formLoteFila.status}
                  onChange={(e) => setFormLoteFila({ ...formLoteFila, status: e.target.value })}
                >
                  <option value="">Manter atual</option>
                  <option value="aguardando">Aguardando</option>
                  <option value="cancelado">Cancelado</option>
                </Select>
                <p className="mt-1 text-[11px] text-ink/55">
                  A alocação em viagem é feita no quadro, arrastando o paciente para a viagem.
                </p>
              </div>
            </div>
            {erro && <p className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
            <div className="mt-4 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => { setSelecionadasFila(new Set()); setModalLoteFila(false); }}
                className="rounded-xl border border-sus-900/15 px-3 py-2 text-xs font-bold text-ink/70 hover:bg-sand"
              >
                Limpar seleção
              </button>
              <Button
                type="button"
                onClick={salvarLoteFila}
                disabled={salvandoLoteFila}
                className="bg-teal text-white text-xs font-bold"
              >
                {salvandoLoteFila ? "Salvando…" : `Aplicar a ${selecionadasFila.size} selecionado(s)`}
              </Button>
            </div>
          </div>
        </div>
      )}

      {editViagem && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-sus-950/50 p-3 sm:p-4 md:p-6"
          onMouseDown={viagemBackdrop.onMouseDown}
          onMouseUp={viagemBackdrop.onMouseUp}
          onClick={viagemBackdrop.onClick}
        >
          <div
            className="my-auto w-full max-w-6xl overflow-hidden rounded-2xl bg-white shadow-card"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 border-b border-sus-900/10 bg-sand/30 px-5 py-4">
              <div className="min-w-0">
                <p className="truncate font-display text-base font-bold text-sus-950">
                  {nomeViagem(editViagem)}
                </p>
                <p className="mt-0.5 text-xs text-ink/55">
                  {fmtDia(editViagem.data_viagem)} · {editViagem.passageiros.length} passageiro(s)
                  {acompanhantesViagem > 0 ? ` · ${acompanhantesViagem} acompanhante(s)` : ""} · {editViagem.ocupados}/{editViagem.capacidade || "—"} assentos
                </p>
              </div>
              <button
                onClick={() => viagemBackdrop.fecharProtegido()}
                className="rounded-lg p-2 text-ink/50 hover:bg-sand"
                aria-label="Fechar"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {erro && (
              <div className="mx-5 mt-3 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-semibold text-red-800">
                {erro}
              </div>
            )}

            <div className="grid lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
              {/* Coluna esquerda: dados e edição da viagem */}
              <div className="space-y-3 border-b border-sus-900/10 p-5 lg:border-b-0 lg:border-r">
                <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-900/70">
                  Dados da viagem
                </p>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="sm:col-span-2">
                    <Label>Destino *</Label>
                    <Select value={formViagem.destino} onChange={(e) => setFormViagem({ ...formViagem, destino: e.target.value })}>
                      <option value="">Selecionar destino cadastrado…</option>
                      {destinos.filter((d) => d.ativo).map((d) => (
                        <option key={d.id} value={d.nome_destino}>
                          {d.nome_destino}{d.hospital_referencia ? ` · ${d.hospital_referencia}` : ""}
                        </option>
                      ))}
                      {formViagem.destino && !destinos.some((d) => d.nome_destino === formViagem.destino) && (
                        <option value={formViagem.destino}>{formViagem.destino} (atual)</option>
                      )}
                    </Select>
                  </div>
                  <div><Label>Data *</Label><Input type="date" value={formViagem.data_viagem} min={!podeEditarPassadas ? hoje : (retroativoBloqueado ? hoje : undefined)} onChange={(e) => setFormViagem({ ...formViagem, data_viagem: e.target.value })} /></div>
                  <div>
                    <Label>Status</Label>
                    <Select value={formViagem.status || editViagem.status || "agendada"} onChange={(e) => setFormViagem({ ...formViagem, status: e.target.value })}>
                      <option value="agendada">Agendada</option>
                      <option value="andamento">Em andamento</option>
                      <option value="concluida">Realizada</option>
                      <option value="cancelada">Cancelada</option>
                    </Select>
                  </div>
                  <div><Label>Horário de saída</Label><Input type="time" value={formViagem.hora_saida} onChange={(e) => { const h = e.target.value; setFormViagem({ ...formViagem, hora_saida: h, hora_retorno: formViagem.hora_retorno || retornoAutomatico(h) }); }} /></div>
                  <div><Label>Horário de retorno (auto +9h)</Label><Input type="time" value={formViagem.hora_retorno} onChange={(e) => setFormViagem({ ...formViagem, hora_retorno: e.target.value })} placeholder={retornoAutomatico(formViagem.hora_saida || "05:00")} /></div>
                  <div className="sm:col-span-2">
                    <Label>Veículo</Label>
                    <div className="flex items-center gap-2 rounded-xl border border-sus-900/15 bg-sand/30 px-3 py-2">
                      <Bus className="h-4 w-4 shrink-0 text-sus-900/70" />
                      <span className="min-w-0 flex-1 truncate text-sm font-semibold text-sus-950">
                        {editViagem.veiculo_modelo
                          ? `${editViagem.veiculo_modelo}${editViagem.veiculo_placa ? ` · ${editViagem.veiculo_placa}` : ""}`
                          : "A definir carro"}
                      </span>
                      {podeGerirFrota && (
                        <button
                          type="button"
                          onClick={() => { const alvo = editViagem; void sairDaViagem(() => setTrocaVeiculo(alvo)); }}
                          className="shrink-0 rounded-lg bg-sus-900/10 px-3 py-1.5 text-xs font-bold text-sus-900 hover:bg-sus-900/15"
                          title="Trocar veículo/motorista"
                        >
                          Trocar
                        </button>
                      )}
                      {!editViagem.veiculo_id && podeGerirFrota && (
                        <button
                          type="button"
                          onClick={() => { const alvo = editViagem; void sairDaViagem(() => sugerir(alvo.data_viagem, alvo.destino, alvo.id)); }}
                          className="shrink-0 rounded-lg bg-amber-100 px-3 py-1.5 text-xs font-bold text-amber-900 hover:bg-amber-200"
                          title="Sugerir veículo"
                        >
                          <Sparkles className="inline h-3.5 w-3.5" /> Sugerir
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="sm:col-span-2"><Label>Motorista</Label><CampoMotorista motoristas={motoristasLivresEdicao} motoristaId={formViagem.motorista_id} motoristaNome={formViagem.motorista} onMudar={(id, nome) => setFormViagem({ ...formViagem, motorista_id: id, motorista: nome })} /></div>
                  <div className="sm:col-span-2"><Label>Observações</Label><Input value={formViagem.observacoes} onChange={(e) => setFormViagem({ ...formViagem, observacoes: e.target.value })} placeholder="Observações da viagem" /></div>
                </div>

                {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
                <div className="flex flex-wrap gap-2 pt-1">
                  <Button onClick={salvarEdicaoViagem} className="flex-1"><Pencil className="h-4 w-4" /> Salvar alterações</Button>
                  <button onClick={() => viagemBackdrop.fecharProtegido()} className="rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-bold text-sus-900 hover:bg-sand">Cancelar</button>
                </div>
              </div>

              {/* Coluna direita: pacientes e ações da viagem */}
              <div className="flex min-h-[420px] flex-col p-5">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-900/70">
                      Passageiros ({editViagem.passageiros.length})
                    </p>
                    <p className="mt-0.5 text-[11px] text-ink/55">
                      {editViagem.ocupados}/{editViagem.capacidade || "—"} assentos ocupados
                      {acompanhantesViagem > 0 ? ` · ${acompanhantesViagem} acompanhante(s)` : ""}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {!passageirosPassadaBloqueados && (
                      <button
                        type="button"
                        onClick={() => {
                          const alvo = editViagem;
                          void sairDaViagem(() => abrirModalAddPassageiro(alvo));
                        }}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-teal px-3 py-2 text-xs font-bold text-white hover:brightness-110"
                        title="Adicionar passageiro"
                      >
                        <UserPlus className="h-4 w-4" /> Adicionar
                      </button>
                    )}
                    {podeVerPacientes && (
                      <button
                        type="button"
                        onClick={() => { const alvo = editViagem; void sairDaViagem(() => abrirOrdem(alvo)); }}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-sus-900/10 px-3 py-2 text-xs font-bold text-sus-900 hover:bg-sus-900/15"
                        title="Imprimir ordem de circulação"
                      >
                        <Printer className="h-4 w-4" /> Imprimir
                      </button>
                    )}
                  </div>
                </div>

                {passageirosPassadaBloqueados && (
                  <p className="mb-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] font-semibold text-amber-900">
                    Viagem já realizada: você pode corrigir motorista, veículo e status, mas remover
                    passageiros exige a permissão “Viagens — alterar/editar datas passadas”.
                  </p>
                )}

                <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-0.5 lg:max-h-[52vh]">
                  {editViagem.passageiros.length === 0 && (
                    <p className="rounded-xl border border-dashed border-sus-900/15 px-3 py-8 text-center text-sm text-ink/50">
                      Nenhum passageiro nesta viagem.
                    </p>
                  )}
                  {editViagem.passageiros.map((p) => {
                    const acomp = (p.acompanhante_nome || p.acompanhante || "").trim();
                    return (
                      <div key={p.id} className="rounded-xl border border-sus-900/10 bg-white px-3 py-2.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="min-w-0 flex-1 truncate text-sm font-semibold text-sus-950">
                            {p.paciente_nome}
                            {acomp ? <span className="font-normal text-ink/60"> + {acomp}</span> : null}
                          </span>
                          <select
                            value={p.status_confirmacao || "pendente"}
                            onChange={(e) => alterarStatusPresenca(editViagem.id, p.id, e.target.value)}
                            className="rounded-lg border border-sus-900/15 bg-white px-2 py-1.5 text-xs font-bold"
                            title="Status de presença"
                          >
                            <option value="pendente">Pendente</option>
                            <option value="confirmado">Confirmado</option>
                            <option value="desistiu">Desistiu</option>
                            <option value="nao_compareceu">Faltou</option>
                          </select>
                          <button
                            type="button"
                            onClick={() => enviarWhatsAppPassageiro(editViagem.id, p.id)}
                            className="rounded-lg p-2 text-teal hover:bg-teal/10"
                            title="Enviar confirmação no WhatsApp"
                          >
                            <MessageCircle className="h-4 w-4" />
                          </button>
                          {!passageirosPassadaBloqueados && (
                            <>
                              <button
                                type="button"
                                onClick={() => { const vid = editViagem.id; const pid = p.id; void sairDaViagem(() => { void devolver(vid, pid); }); }}
                                className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] font-bold text-amber-800 hover:bg-amber-100"
                                title="Excluir da viagem e devolver o pedido à fila"
                              >
                                <RotateCcw className="h-3.5 w-3.5" /> Devolver
                              </button>
                              <button
                                type="button"
                                onClick={() => { const vid = editViagem.id; const pid = p.id; void sairDaViagem(() => { void removerDaFila(vid, pid); }); }}
                                className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-red-50 px-2.5 py-1.5 text-[11px] font-bold text-red-700 hover:bg-red-100"
                                title="Excluir da viagem e cancelar/remover o pedido da fila"
                              >
                                <XCircle className="h-3.5 w-3.5" /> Excluir
                              </button>
                            </>
                          )}
                        </div>
                        {(p.tratamento || p.hora_consulta || p.unidade) && (
                          <p className="mt-1 truncate text-[11px] text-ink/55">
                            {[p.tratamento, p.unidade, p.hora_consulta].filter(Boolean).join(" · ")}
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>

                <div className="mt-3 flex flex-wrap gap-2 border-t border-sus-900/10 pt-3">
                  {podeFaturar && (
                    <button
                      type="button"
                      onClick={() => { const alvo = editViagem; void sairDaViagem(() => faturar(alvo)); }}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-teal/10 px-3 py-2 text-xs font-bold text-teal hover:bg-teal/20"
                      title="Gerar faturamento de deslocamento SIGTAP"
                    >
                      <ReceiptText className="h-4 w-4" /> Faturar viagem
                    </button>
                  )}
                  {podeEditar && !passageirosPassadaBloqueados && (
                    <button
                      type="button"
                      onClick={() => { const alvo = editViagem; void sairDaViagem(() => setExcluirViagem(alvo)); }}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-red-50 px-3 py-2 text-xs font-bold text-red-600 hover:bg-red-100"
                      title="Excluir viagem"
                    >
                      <Trash2 className="h-4 w-4" /> Excluir viagem
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {trocaVeiculo && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={() => setTrocaVeiculo(null)}>
          <div className="max-h-[90vh] w-full max-w-lg overflow-auto rounded-2xl bg-white p-6 shadow-card" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <p className="font-display text-base font-bold text-sus-950">
                Trocar veículo · {nomeViagem(trocaVeiculo)} ({fmtDia(trocaVeiculo.data_viagem)})
              </p>
              <button onClick={() => setTrocaVeiculo(null)} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar"><X className="h-4 w-4" /></button>
            </div>
            <p className="mb-3 text-xs text-ink/55">
              Atual: <b>{trocaVeiculo.veiculo_placa || "sem veículo"}</b> · {trocaVeiculo.ocupados}/{trocaVeiculo.capacidade || "—"} ocupados.
            </p>
            <div className="grid gap-3">
              <div>
                <Label>Veículo *</Label>
                <Select value={trocaVeiculoId} onChange={(e) => setTrocaVeiculoId(e.target.value)}>
                  <option value="">A definir carro (sem veículo)</option>
                  {veiculosLivresTroca.filter((f) => f.status === "disponivel").map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.placa} · {f.modelo} ({f.capacidade} pax){f.em_outra_viagem && String(f.id) !== String(trocaVeiculo.veiculo_id) ? " · em outra viagem" : ""}
                    </option>
                  ))}
                </Select>
              </div>
              <div><Label>Motorista</Label><CampoMotorista motoristas={motoristasLivresTroca} motoristaId={trocaMotoristaId} motoristaNome={trocaMotorista} onMudar={(id, nome) => { setTrocaMotoristaId(id); setTrocaMotorista(nome); }} /></div>
              {dispTroca && (
                <p className="text-xs text-ink/55">
                  Janela {trocaVeiculo?.hora_saida || "—"}→{trocaVeiculo?.hora_retorno || retornoAutomatico(trocaVeiculo?.hora_saida || "05:00")}: {veiculosLivresTroca.length} veículo(s) livre(s).
                </p>
              )}
            </div>
            {erro && <p className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
            <div className="mt-4 flex gap-2">
              <Button onClick={confirmarTrocaVeiculo} className="flex-1"><Bus className="h-4 w-4" /> Confirmar troca</Button>
              <button onClick={() => setTrocaVeiculo(null)} className="rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-bold text-sus-900 hover:bg-sand">Cancelar</button>
            </div>
          </div>
        </div>
      )}

      {excluirViagem && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={() => setExcluirViagem(null)}>
          <div className="max-h-[90vh] w-full max-w-lg overflow-auto rounded-2xl bg-white p-6 shadow-card" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between">
              <p className="font-display text-base font-bold text-sus-950">Excluir viagem</p>
              <button onClick={() => setExcluirViagem(null)} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar"><X className="h-4 w-4" /></button>
            </div>
            <p className="text-sm text-ink/70">
              Excluir <b>{nomeViagem(excluirViagem)}</b> em <b>{fmtDia(excluirViagem.data_viagem)}</b>?
            </p>
            <p className="mt-2 rounded-xl bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">
              {excluirViagem.passageiros.length} passageiro(s) retornarão automaticamente à fila de espera.
            </p>
            {erro && <p className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
            <div className="mt-4 flex gap-2">
              <button onClick={confirmarExclusaoViagem} className="flex-1 rounded-xl bg-red-600 px-4 py-2.5 text-sm font-bold text-white hover:brightness-110">
                <Trash2 className="mr-1 inline h-4 w-4" /> Excluir e devolver à fila
              </button>
              <button onClick={() => setExcluirViagem(null)} className="rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-bold text-sus-900 hover:bg-sand">Cancelar</button>
            </div>
          </div>
        </div>
      )}

      {menuPassageiro && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/50 p-4 backdrop-blur-xs" onClick={() => setMenuPassageiro(null)}>
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl space-y-4" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b border-sus-900/10 pb-3">
              <div>
                <span className="text-[10px] font-bold uppercase tracking-wider text-ink/50">Confirmação de Presença</span>
                <h3 className="font-display text-base font-bold text-sus-950">{menuPassageiro.p.paciente_nome}</h3>
                {menuPassageiro.p.paciente_cpf && <p className="text-xs text-ink/60">CPF: {menuPassageiro.p.paciente_cpf}</p>}
              </div>
              <button onClick={() => setMenuPassageiro(null)} className="rounded-lg p-1 text-ink/40 hover:bg-sand">
                <X className="h-5 w-5" />
              </button>
            </div>

            {/* Status Atual */}
            <div className="rounded-xl border border-sus-900/10 bg-sand/30 p-3 text-xs">
              <p className="text-ink/60 font-medium">Status Atual:</p>
              <div className="mt-1 flex items-center gap-2">
                {menuPassageiro.p.status_confirmacao === "confirmado" ? (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-100 px-3 py-1 text-xs font-bold text-emerald-800">
                    <Check className="h-3.5 w-3.5" /> Confirmado pelo Paciente
                  </span>
                ) : menuPassageiro.p.status_confirmacao === "desistiu" ? (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-red-100 px-3 py-1 text-xs font-bold text-red-700">
                    <XCircle className="h-3.5 w-3.5" /> Paciente Informou Desistência
                  </span>
                ) : menuPassageiro.p.status_confirmacao === "nao_compareceu" ? (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-gray-200 px-3 py-1 text-xs font-bold text-gray-800">
                    <UserX className="h-3.5 w-3.5" /> Não Compareceu / Falta
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-800">
                    <Clock className="h-3.5 w-3.5" /> Pendente de Confirmação
                  </span>
                )}
              </div>
              {menuPassageiro.p.confirmado_em && (
                <p className="mt-1 text-[11px] text-ink/50">
                  Confirmado em: {new Date(menuPassageiro.p.confirmado_em).toLocaleString("pt-BR")}
                </p>
              )}
            </div>

            {/* Alterar Status Manualmente */}
            <div>
              <p className="text-xs font-bold text-sus-950 mb-1.5">Alterar status manualmente:</p>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <button
                  type="button"
                  onClick={() => alterarStatusPresenca(menuPassageiro.vid, menuPassageiro.pid, "confirmado")}
                  className="flex items-center justify-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-2.5 py-2 font-bold text-emerald-800 hover:bg-emerald-100 transition-colors cursor-pointer"
                >
                  <Check className="h-3.5 w-3.5" /> Confirmar
                </button>
                <button
                  type="button"
                  onClick={() => alterarStatusPresenca(menuPassageiro.vid, menuPassageiro.pid, "pendente")}
                  className="flex items-center justify-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-2 font-semibold text-amber-800 hover:bg-amber-100 transition-colors cursor-pointer"
                >
                  <Clock className="h-3.5 w-3.5" /> Pendente
                </button>
                <button
                  type="button"
                  onClick={() => alterarStatusPresenca(menuPassageiro.vid, menuPassageiro.pid, "nao_compareceu")}
                  className="flex items-center justify-center gap-1.5 rounded-lg border border-gray-300 bg-gray-100 px-2.5 py-2 font-semibold text-gray-800 hover:bg-gray-200 transition-colors cursor-pointer"
                >
                  <UserX className="h-3.5 w-3.5" /> Falta
                </button>
                <button
                  type="button"
                  onClick={() => alterarStatusPresenca(menuPassageiro.vid, menuPassageiro.pid, "desistiu")}
                  className="flex items-center justify-center gap-1.5 rounded-lg border border-red-300 bg-red-50 px-2.5 py-2 font-semibold text-red-700 hover:bg-red-100 transition-colors cursor-pointer"
                >
                  <XCircle className="h-3.5 w-3.5" /> Desistência
                </button>
              </div>
            </div>

            {/* Disparo de WhatsApp */}
            <div className="rounded-xl border border-sus-900/10 p-3 space-y-2 text-xs">
              <p className="font-bold text-sus-950 flex items-center gap-1.5">
                <MessageCircle className="h-4 w-4 text-emerald-600" /> Notificação via WhatsApp
              </p>
              <p className="text-ink/65 text-[11px]">
                Envia uma mensagem no WhatsApp do paciente com o link direto e seguro para confirmação de presença no transporte.
              </p>
              <div className="flex gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => enviarWhatsAppPassageiro(menuPassageiro.vid, menuPassageiro.pid)}
                  disabled={enviandoWa}
                  className="flex-1 flex items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 font-bold text-white hover:bg-emerald-700 disabled:opacity-50 transition-colors cursor-pointer"
                >
                  <MessageCircle className="h-3.5 w-3.5" />
                  {enviandoWa ? "Enviando..." : "Enviar no WhatsApp"}
                </button>
                {(menuPassageiro.p.link_confirmacao || menuPassageiro.p.token_confirmacao) && (
                  <button
                    type="button"
                    onClick={async () => {
                      const link = menuPassageiro.p.token_confirmacao
                        ? `${window.location.origin}/confirmar-presenca/${menuPassageiro.p.token_confirmacao}`
                        : (menuPassageiro.p.link_confirmacao || "");
                      if (!link) {
                        setErro("Nenhum link ou token de confirmação disponível.");
                        return;
                      }
                      const copiou = await copiarTextoClipboard(link);
                      if (copiou) {
                        setOk("Link de confirmação copiado com sucesso para a área de transferência!");
                      } else {
                        setErro("Não foi possível copiar automaticamente. Selecione e copie o link.");
                      }
                    }}
                    className="rounded-lg border border-sus-900/15 px-3 py-2 text-ink/70 hover:bg-sand flex items-center gap-1 cursor-pointer text-xs font-semibold"
                    title="Copiar link de confirmação do paciente"
                  >
                    <Copy className="h-3.5 w-3.5" /> Copiar Link
                  </button>
                )}
              </div>
            </div>

            <div className="flex justify-end pt-2">
              <button
                type="button"
                onClick={() => setMenuPassageiro(null)}
                className="rounded-xl bg-sus-900/10 px-4 py-2 text-xs font-bold text-sus-900 hover:bg-sus-900/15 cursor-pointer"
              >
                Fechar
              </button>
            </div>
          </div>
        </div>
      )}

      {visualizarOrdem && createPortal(
        <div
          id="ordem-overlay"
          className="fixed inset-0 z-50 overflow-y-auto bg-sus-950/60 p-4 print:p-0 print:bg-white"
          onClick={() => setVisualizarOrdem(null)}
        >
          <div
            id="ordem-print"
            className="mx-auto my-4 w-full max-w-[210mm] rounded-2xl bg-white p-6 shadow-2xl print:my-0 print:max-w-none print:rounded-none print:p-0 print:shadow-none"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Barra de ações - escondida na impressão */}
            <div className="ordem-acoes mb-4 flex items-center justify-between border-b border-sus-900/10 pb-3 print:hidden">
              <div className="flex items-center gap-2">
                <Printer className="h-5 w-5 text-sus-900" />
                <h3 className="font-display text-base font-bold text-sus-950">
                  Ordem de Circulação de Veículos
                </h3>
                <span className="rounded-full bg-teal/10 px-2.5 py-0.5 text-xs font-semibold text-teal">
                  {visualizarOrdem.destino} · {fmtDia(visualizarOrdem.data_viagem)}
                </span>
                {(ordemDados?.viagens.length ?? 0) > 1 && (
                  <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-bold text-amber-900">
                    Viagem dobrada · {ordemDados?.viagens.length} blocos
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => window.print()}
                  disabled={!ordemDados}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-sus-900 px-3.5 py-2 text-xs font-bold text-white hover:bg-sus-800 shadow-sm disabled:opacity-50"
                  title="Imprimir documento oficial"
                >
                  <Printer className="h-4 w-4" />
                  Imprimir
                </button>
                <button
                  onClick={() => baixarDocx(visualizarOrdem)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-xs font-bold text-sus-900 hover:bg-sand"
                  title="Baixar em formato Word (.docx)"
                >
                  <FileDown className="h-4 w-4" />
                  Baixar DOCX
                </button>
                <button
                  onClick={() => setVisualizarOrdem(null)}
                  className="rounded-xl p-2 text-ink/50 hover:bg-sand"
                  aria-label="Fechar"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            {ordemCarregando && (
              <p className="py-10 text-center text-sm text-ink/60">Carregando a ordem de circulação…</p>
            )}
            {ordemErro && (
              <p className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">{ordemErro}</p>
            )}

            {ordemDados && (() => {
              const cab = ordemDados.cabecalho;
              const ufParaEstado: Record<string, string> = {
                AC: "Acre", AL: "Alagoas", AP: "Amapá", AM: "Amazonas", BA: "Bahia", CE: "Ceará",
                DF: "Distrito Federal", ES: "Espírito Santo", GO: "Goiás", MA: "Maranhão",
                MT: "Mato Grosso", MS: "Mato Grosso do Sul", MG: "Minas Gerais", PA: "Pará",
                PB: "Paraíba", PR: "Paraná", PE: "Pernambuco", PI: "Piauí", RJ: "Rio de Janeiro",
                RN: "Rio Grande do Norte", RS: "Rio Grande do Sul", RO: "Rondônia", RR: "Roraima",
                SC: "Santa Catarina", SP: "São Paulo", SE: "Sergipe", TO: "Tocantins",
              };
              const estado = ufParaEstado[cab.uf] || cab.uf;
              const viagens = ordemDados.viagens;
              const linhasPorViagem = Math.max(1, ordemDados.linhas_por_viagem || 5);
              const porViagem = new Map<number, typeof ordemDados.passageiros>();
              for (const ps of ordemDados.passageiros) {
                const arr = porViagem.get(ps.viagem_indice) ?? [];
                arr.push(ps);
                porViagem.set(ps.viagem_indice, arr);
              }
              const fmtData = (iso: string) => (iso && iso.length >= 10 ? fmtDia(iso) : "");
              const despesas = [
                "DIÁRIA DO MOTORISTA – ALIMENTAÇÃO (PLANEJADA)",
                "COMPLEMENTAÇÃO DE DIÁRIA – ALIMENTAÇÃO (EXTRAORDINÁRIA)",
                "HOSPEDAGEM",
                "COMBUSTÍVEL",
                "PEÇAS",
                "SERVIÇOS",
                "TÁXI / ÔNIBUS / PEDÁGIO",
                "OUTROS",
              ];
              return (
                <div className="ordem-documento font-sans text-[8px] leading-tight text-black">
                  {/* Cabeçalho de identificação (definido nas configurações da instalação) */}
                  {cab.mostrar_cabecalho && (cab.prefeitura || estado || (cab.mostrar_brasao && cab.brasao_url)) ? (
                    <table className="ordem-tabela mb-1">
                      <tbody>
                        <tr>
                          <td className="text-center align-middle" style={{ width: "13%" }}>
                            {cab.mostrar_brasao && cab.brasao_url ? (
                              <img
                                src={cab.brasao_url}
                                alt="Brasão"
                                className="mx-auto h-14 w-14 object-contain"
                              />
                            ) : null}
                          </td>
                          <td className="text-center align-middle">
                            {cab.prefeitura && (
                              <p className="text-[10px] font-bold uppercase">{cab.prefeitura}</p>
                            )}
                            {(estado || cab.uf) && (
                              <p className="text-[9px] font-bold uppercase">
                                Estado de {estado || cab.uf}
                              </p>
                            )}
                            <p className="text-[10px] font-extrabold uppercase">
                              Ordem de Circulação de Veículos e Prestação de Contas de Viagem
                            </p>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  ) : (
                    <p className="mb-1 text-center text-[10px] font-extrabold uppercase">
                      Ordem de Circulação de Veículos e Prestação de Contas de Viagem
                    </p>
                  )}

                  {/* Motorista / departamento */}
                  <table className="ordem-tabela mb-1">
                    <tbody>
                      <tr>
                        <td style={{ width: "55%" }}>
                          <span className="ordem-rotulo mr-1">MOTORISTA/FAVORECIDO:</span>
                          {ordemDados.motorista || ""}
                        </td>
                        <td>
                          <span className="ordem-rotulo mr-1">DEPARTAMENTO:</span>
                          {ordemDados.departamento || ""}
                        </td>
                      </tr>
                    </tbody>
                  </table>

                  {/* Blocos de viagem (até 3 — viagem dobrada) */}
                  {viagens.map((v) => (
                    <table key={v.viagem_id} className="ordem-tabela mb-1">
                      <tbody>
                        <tr>
                          <td
                            rowSpan={3}
                            className="ordem-rotulo text-center align-middle"
                            style={{ width: "7%" }}
                          >
                            {/* Escrita vertical como no modelo oficial: uma letra por linha */}
                            <span className="flex flex-col items-center text-[8px] font-bold leading-[1.15]">
                              <span className="text-[10px] leading-tight">{v.indice}ª</span>
                              <span>V</span>
                              <span>I</span>
                              <span>A</span>
                              <span>G</span>
                              <span>E</span>
                              <span>M</span>
                            </span>
                          </td>
                          <td style={{ width: "36%" }}>
                            <span className="ordem-rotulo mr-1">VEÍCULO:</span>
                            {v.veiculo || ""}
                          </td>
                          <td style={{ width: "19%" }}>
                            <span className="ordem-rotulo mr-1">PLACA:</span>
                            {v.placa || ""}
                          </td>
                          <td>
                            <span className="ordem-rotulo mr-1">DESTINO:</span>
                            {v.destino || ""}
                          </td>
                        </tr>
                        <tr>
                          <td>
                            <span className="ordem-rotulo mr-1">DATA SAÍDA:</span>
                            {fmtData(v.data_saida)}
                          </td>
                          <td>
                            <span className="ordem-rotulo mr-1">HORA SAÍDA:</span>
                            {v.hora_saida || ""}
                          </td>
                          <td colSpan={2}>
                            <span className="ordem-rotulo mr-1">KM INICIAL:</span>
                            {v.km_inicial || ""}
                            <span className="ordem-rotulo ml-4 mr-1">HORAS VIAGEM:</span>
                            {v.horas_viagem || ""}
                          </td>
                        </tr>
                        <tr>
                          <td>
                            <span className="ordem-rotulo mr-1">DATA RETORNO:</span>
                            {fmtData(v.data_retorno)}
                          </td>
                          <td>
                            <span className="ordem-rotulo mr-1">HORA RETORNO:</span>
                            {v.hora_retorno || ""}
                          </td>
                          <td colSpan={2}>
                            <span className="ordem-rotulo mr-1">KM FINAL:</span>
                            {v.km_final || ""}
                            <span className="ordem-rotulo ml-4 mr-1">KM RODADO:</span>
                            {v.km_rodado || ""}
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  ))}

                  {/* Despesas de viagem + vistos/empenho lado a lado */}
                  <table className="mb-1 w-full border-collapse" style={{ tableLayout: "fixed" }}>
                    <tbody>
                      <tr>
                        <td className="w-[61%] pr-1 align-top">
                          <p className="mb-0.5 text-[8px] font-bold uppercase">Despesas de Viagem</p>
                          <p className="mb-1 text-[6px] uppercase">
                            (Obs: documento fiscal eletrônico das despesas)
                          </p>
                          <table className="ordem-tabela">
                            <thead>
                              <tr>
                                <th className="text-left">Despesa</th>
                                <th className="text-center" style={{ width: "18%" }}>R$</th>
                                <th className="text-center" style={{ width: "22%" }}>Vistos</th>
                              </tr>
                            </thead>
                            <tbody>
                              {despesas.map((d) => (
                                <tr key={d} className="ordem-linha-despesa">
                                  <td className="text-[7px]">{d}</td>
                                  <td className="text-center"></td>
                                  <td className="text-center"></td>
                                </tr>
                              ))}
                              <tr className="ordem-total">
                                <td className="text-[7px]">TOTAL DAS DESPESAS</td>
                                <td className="text-center">R$</td>
                                <td className="text-center"></td>
                              </tr>
                            </tbody>
                          </table>
                        </td>
                        <td className="w-[39%] pl-1 align-top">
                          <p className="mb-0.5 text-[8px] font-bold uppercase">Vistos e Conferência</p>
                          <table className="ordem-tabela">
                            <tbody>
                              <tr>
                                <td className="ordem-rotulo text-[7px]">MOTORISTA / FAVORECIDO</td>
                                <td className="text-[7px]">{ordemDados.motorista || ""}</td>
                              </tr>
                              <tr>
                                <td className="ordem-rotulo text-[7px]">ASS./MATRÍCULA:</td>
                                <td></td>
                              </tr>
                              <tr>
                                <td className="ordem-rotulo text-[7px]">CHEFE DO DEPARTAMENTO:</td>
                                <td></td>
                              </tr>
                              <tr>
                                <td className="ordem-rotulo text-[7px]">ASS./MATRÍCULA:</td>
                                <td></td>
                              </tr>
                              <tr>
                                <td className="ordem-rotulo text-[7px]">SECRETÁRIA MUNICIPAL</td>
                                <td></td>
                              </tr>
                              <tr>
                                <td className="ordem-rotulo text-[7px]">ASS./MATRÍCULA:</td>
                                <td></td>
                              </tr>
                              {[0, 1, 2, 3].map((i) => (
                                <tr key={i} className="ordem-linha-despesa">
                                  <td className="ordem-rotulo text-[7px]">EMPENHO Nº:</td>
                                  <td className="text-[7px]">OP:</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </td>
                      </tr>
                    </tbody>
                  </table>

                  <p className="mb-1 text-[7px]">
                    ( &nbsp; ) Sem intercorrências &nbsp;&nbsp;&nbsp;
                    ( &nbsp; ) Houve alteração do planejamento / urgência / OUTROS - VERIFICAR VERSO
                  </p>

                  {/* Relação de passageiros agrupada por viagem */}
                  <table className="ordem-tabela ordem-passageiros">
                    <colgroup>
                      <col style={{ width: "8%" }} />
                      <col style={{ width: "29%" }} />
                      <col style={{ width: "23%" }} />
                      <col style={{ width: "18%" }} />
                      <col style={{ width: "9%" }} />
                      <col style={{ width: "13%" }} />
                    </colgroup>
                    <thead>
                      <tr>
                        <th colSpan={6} className="text-center text-[8px] font-bold uppercase">
                          Relação de Passageiros — Acesso restrito (dados pessoais)
                        </th>
                      </tr>
                      <tr>
                        <th className="text-center">Nº VIAGEM</th>
                        <th className="text-left">Passageiro</th>
                        <th className="text-left">Finalidade / Tratamento</th>
                        <th className="text-left">Unidade</th>
                        <th className="text-center">Horário</th>
                        <th className="text-left">Cidade</th>
                      </tr>
                    </thead>
                    <tbody>
                      {viagens.flatMap((v) => {
                        const lista = porViagem.get(v.indice) ?? [];
                        return Array.from({ length: Math.max(linhasPorViagem, lista.length) }).map((_, pos) => {
                          const ps = lista[pos];
                          const obsLimpa = (ps?.observacoes || "")
                            .replace(/obs\s*:?\s*acompanhante do paciente/gi, "")
                            .trim();
                          const finalidade = ps
                            ? [ps.tratamento, obsLimpa ? `Obs.: ${obsLimpa}` : ""].filter(Boolean).join(" - ")
                            : "";
                          return (
                            <tr key={`${v.indice}-${pos}`} className="ordem-linha-passageiro">
                              <td className="text-center font-bold">
                                {pos === 0 ? String(v.indice).padStart(2, "0") : ""}
                              </td>
                              <td>{ps?.paciente_nome || ""}</td>
                              <td>{finalidade}</td>
                              <td>{ps?.unidade || ""}</td>
                              <td className="text-center">{ps?.hora_consulta || ""}</td>
                              <td>{ps ? ps.cidade || v.destino || "" : ""}</td>
                            </tr>
                          );
                        });
                      })}
                    </tbody>
                  </table>
                </div>
              );
            })()}
          </div>
        </div>,
        document.body
      )}

      <ImportarViagensWordModal
        aberto={modalImportarWord}
        onFechar={() => setModalImportarWord(false)}
        onSucesso={() => {
          recarregar();
          setOk("Viagens e passageiros importados com sucesso a partir do arquivo Word.");
        }}
      />

      <ViagensRecorrentesModal
        aberto={modalRecorrentes}
        onFechar={() => setModalRecorrentes(false)}
        onGerou={() => {
          recarregar();
          setOk("Viagem gerada a partir de modelo recorrente.");
        }}
      />

      {orgViagem && (() => {
        const veicSelOrg = veiculosLivresOrg.find((x) => String(x.id) === String(orgViagem.veiculo_id))
          || frota.find((x) => String(x.id) === String(orgViagem.veiculo_id));
        const capOrg = veicSelOrg?.capacidade || 0;
        const assentosSel = orgViagem.candidatos
          .filter((c) => orgViagem.selecionados.has(c.id))
          .reduce((acc, c) => acc + (c.acompanhante ? 2 : 1), 0);
        const confVeicOrg = orgViagem.veiculo_id && dispOrg?.veiculos.find((x) => String(x.id) === String(orgViagem.veiculo_id) && !x.disponivel);
        const confMotOrg = (orgViagem.motorista_id && /^\d+$/.test(orgViagem.motorista_id))
          ? dispOrg?.motoristas.find((m) => String(m.id) === String(orgViagem.motorista_id) && !m.disponivel)
          : null;

        return (
          <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={() => setOrgViagem(null)}>
            <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white shadow-card" onClick={(e) => e.stopPropagation()}>
              <div className="flex items-center justify-between border-b border-sus-900/10 px-6 py-4">
                <div>
                  <h3 className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                    <Sparkles className="h-4 w-4 text-teal" />
                    {orgViagem.modo === "criar" ? "Confirmar Viagem e Organizar Pacientes" : "Organizar Pacientes da Fila na Viagem"}
                  </h3>
                  <p className="mt-0.5 text-xs text-ink/60">
                    Revise ou altere os dados da viagem e marque os pacientes que irão nesta saída.
                  </p>
                </div>
                <button type="button" onClick={() => setOrgViagem(null)} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar">
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto p-6 space-y-4 text-xs">
                {orgViagem.motivoSugestao && (
                  <p className="rounded-xl bg-teal/10 px-3 py-2 text-xs font-semibold text-teal">
                    {orgViagem.motivoSugestao}
                  </p>
                )}

                <div className="grid gap-3 md:grid-cols-2 rounded-xl border border-sus-900/10 bg-sand/30 p-3.5">
                  <div>
                    <Label>Destino *</Label>
                    <Select
                      value={destinos.some((d) => d.nome_destino === orgViagem.destino) ? orgViagem.destino : ""}
                      onChange={(e) => setOrgViagem({ ...orgViagem, destino: e.target.value.toUpperCase() })}
                    >
                      <option value="">{orgViagem.destino || "Selecionar destino…"}</option>
                      {destinos.filter((d) => d.ativo).map((d) => (
                        <option key={d.id} value={d.nome_destino}>{d.nome_destino}</option>
                      ))}
                    </Select>
                  </div>
                  <div>
                    <Label>Data da viagem *</Label>
                    <Input
                      type="date"
                      value={orgViagem.data_viagem}
                      min={!podeEditarPassadas ? hoje : undefined}
                      onChange={(e) => setOrgViagem({ ...orgViagem, data_viagem: e.target.value })}
                    />
                  </div>
                  <div>
                    <Label>Horário de saída *</Label>
                    <Input
                      type="time"
                      value={orgViagem.hora_saida}
                      onChange={(e) => {
                        const h = e.target.value;
                        setOrgViagem({ ...orgViagem, hora_saida: h, hora_retorno: retornoAutomatico(h) });
                      }}
                    />
                  </div>
                  <div>
                    <Label>Horário de retorno</Label>
                    <Input
                      type="time"
                      value={orgViagem.hora_retorno}
                      onChange={(e) => setOrgViagem({ ...orgViagem, hora_retorno: e.target.value })}
                    />
                  </div>
                  <div>
                    <Label>Veículo</Label>
                    <Select
                      value={orgViagem.veiculo_id}
                      onChange={(e) => setOrgViagem({ ...orgViagem, veiculo_id: e.target.value })}
                    >
                      <option value="">A definir carro</option>
                      {veiculosLivresOrg.map((f) => (
                        <option key={f.id} value={f.id}>
                          {f.placa} · {f.modelo || "Veículo"} ({f.capacidade} pax)
                        </option>
                      ))}
                    </Select>
                  </div>
                  <div>
                    <Label>Motorista</Label>
                    <CampoMotorista
                      motoristas={motoristasLivresOrg}
                      motoristaId={orgViagem.motorista_id}
                      motoristaNome={orgViagem.motorista}
                      onMudar={(id, nome) => setOrgViagem({ ...orgViagem, motorista_id: id, motorista: nome })}
                    />
                  </div>
                  <div className="md:col-span-2">
                    <Label>Observações</Label>
                    <Input
                      value={orgViagem.observacoes}
                      onChange={(e) => setOrgViagem({ ...orgViagem, observacoes: e.target.value })}
                      placeholder="Observações da viagem (opcional)"
                    />
                  </div>
                </div>

                {(confVeicOrg || confMotOrg) && (
                  <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700 flex items-start gap-2">
                    <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-red-600" />
                    <div>
                      {confVeicOrg && <p>Conflito de veículo no mesmo horário ({confVeicOrg.ocupado_por || "outra viagem"}).</p>}
                      {confMotOrg && <p>Conflito de motorista no mesmo horário ({confMotOrg.ocupado_por || "outra viagem"}).</p>}
                    </div>
                  </div>
                )}

                <div>
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <p className="font-display text-sm font-bold text-sus-950">
                      Pacientes na fila para {orgViagem.destino} em {fmtDia(orgViagem.data_viagem)} ({orgViagem.candidatos.length})
                    </p>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setOrgViagem({ ...orgViagem, selecionados: new Set(orgViagem.candidatos.map((c) => c.id)) })}
                        className="rounded-lg bg-sus-900/10 px-2.5 py-1 text-[11px] font-bold text-sus-900 hover:bg-sus-900/15"
                      >
                        Marcar todos
                      </button>
                      <button
                        type="button"
                        onClick={() => setOrgViagem({ ...orgViagem, selecionados: new Set() })}
                        className="rounded-lg border border-sus-900/15 px-2.5 py-1 text-[11px] font-bold text-sus-900 hover:bg-sand"
                      >
                        Desmarcar todos
                      </button>
                      <span className={`font-bold text-xs ${capOrg > 0 && assentosSel > capOrg ? "text-red-600" : "text-teal"}`}>
                        {assentosSel}{capOrg > 0 ? `/${capOrg}` : ""} assento(s)
                      </span>
                    </div>
                  </div>

                  {capOrg > 0 && assentosSel > capOrg && (
                    <p className="mb-2 rounded-lg bg-amber-50 border border-amber-200 px-3 py-1.5 text-[11px] font-semibold text-amber-800">
                      Atenção: a seleção ({assentosSel} assentos) excede a capacidade do veículo ({capOrg} vagas). Desmarque alguns pacientes ou escolha outro veículo.
                    </p>
                  )}

                  <div className="space-y-1.5 max-h-60 overflow-y-auto pr-1">
                    {orgViagem.candidatos.map((c) => {
                      const marcado = orgViagem.selecionados.has(c.id);
                      return (
                        <label
                          key={c.id}
                          className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-2.5 transition ${marcado ? "border-teal bg-teal/5" : "border-sus-900/10 bg-sand/40 opacity-75"}`}
                        >
                          <input
                            type="checkbox"
                            checked={marcado}
                            onChange={() => {
                              const next = new Set(orgViagem.selecionados);
                              if (next.has(c.id)) next.delete(c.id);
                              else next.add(c.id);
                              setOrgViagem({ ...orgViagem, selecionados: next });
                            }}
                            className="mt-0.5 h-4 w-4 accent-teal"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-bold text-sus-950">{c.paciente_nome}</span>
                              {c.prioridade && (
                                <span className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${c.prioridade === "urgente" ? "bg-red-100 text-red-700" : "bg-sus-900/10 text-sus-900"}`}>
                                  {rotuloPrioridade(c.prioridade)}
                                </span>
                              )}
                              {c.acompanhante && (
                                <span className="rounded-full bg-teal/15 px-1.5 py-0.5 text-[10px] font-bold text-teal">
                                  +1 acomp.{c.acompanhante_nome ? ` (${c.acompanhante_nome})` : ""}
                                </span>
                              )}
                              {c.hora_consulta && (
                                <span className="ml-auto font-mono text-[11px] font-bold text-sus-900">
                                  Consulta {c.hora_consulta}
                                </span>
                              )}
                            </div>
                            <p className="mt-0.5 text-[11px] text-ink/60 truncate">
                              {c.tratamento || "Tratamento não informado"}{c.unidade ? ` · ${c.unidade}` : ""}
                            </p>
                          </div>
                        </label>
                      );
                    })}
                    {orgViagem.candidatos.length === 0 && (
                      <p className="py-4 text-center text-xs text-ink/50">
                        Nenhum paciente aguardando na fila para este dia e destino.
                      </p>
                    )}
                  </div>
                </div>
              </div>

              <div className="flex gap-2 border-t border-sus-900/10 p-4">
                <Button
                  type="button"
                  onClick={confirmarOrganizacaoViagem}
                  disabled={salvandoOrg || Boolean(confVeicOrg) || Boolean(confMotOrg) || (capOrg > 0 && assentosSel > capOrg)}
                  className="flex-1"
                >
                  <Check className="h-4 w-4" />
                  {salvandoOrg
                    ? "Salvando…"
                    : orgViagem.modo === "criar"
                      ? `Confirmar viagem (${orgViagem.selecionados.size} paciente${orgViagem.selecionados.size === 1 ? "" : "s"})`
                      : `Alocar ${orgViagem.selecionados.size} paciente(s) selecionados`}
                </Button>
                <button
                  type="button"
                  onClick={() => setOrgViagem(null)}
                  className="rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-bold text-sus-900 hover:bg-sand"
                >
                  {orgViagem.modo === "vincular" ? "Organizar depois" : "Cancelar"}
                </button>
              </div>
            </div>
          </div>
        );
      })()}

      {addPaxViagem && (() => {
        const destN = normDest(addPaxViagem.destino);
        const filaCompativel = filaAguardando
          .filter((f) => normDest(f.destino) === destN)
          .sort((a, b) => {
            const aMesmoDia = (a.data_consulta || "").slice(0, 10) === addPaxViagem.data_viagem ? 0 : 1;
            const bMesmoDia = (b.data_consulta || "").slice(0, 10) === addPaxViagem.data_viagem ? 0 : 1;
            if (aMesmoDia !== bMesmoDia) return aMesmoDia - bMesmoDia;
            return (a.hora_consulta || "99:99").localeCompare(b.hora_consulta || "99:99");
          });
        const lotado = Boolean(addPaxViagem.veiculo_id && addPaxViagem.vagas <= 0);
        // Pacientes já alocados nesta viagem: avisar já na seleção (sem disparar o POST duplicado).
        const pacientesJaNaViagem = new Set((addPaxViagem.passageiros ?? []).map((p) => p.paciente_id));
        const avulsoJaNaViagem =
          !!addPaxForm.paciente_id && pacientesJaNaViagem.has(Number(addPaxForm.paciente_id));
        return (
          <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={() => setAddPaxViagem(null)}>
            <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white shadow-card" onClick={(e) => e.stopPropagation()}>
              <div className="flex items-center justify-between border-b border-sus-900/10 px-6 py-4">
                <div>
                  <h3 className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                    <UserPlus className="h-4 w-4 text-teal" />
                    Adicionar passageiro · {nomeViagem(addPaxViagem)} ({fmtDia(addPaxViagem.data_viagem)})
                  </h3>
                  <p className="mt-0.5 text-xs text-ink/60">
                    Ocupação: <b>{addPaxViagem.ocupados}/{addPaxViagem.capacidade || "sem limite"}</b>
                    {addPaxViagem.veiculo_placa ? ` · Veículo ${addPaxViagem.veiculo_placa}` : " · Sem veículo definido"}
                  </p>
                </div>
                <button type="button" onClick={() => setAddPaxViagem(null)} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar">
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto p-6 space-y-5 text-xs">
                {lotado && (
                  <p className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 font-semibold text-amber-800">
                    Este veículo já atingiu a capacidade máxima ({addPaxViagem.ocupados}/{addPaxViagem.capacidade}). Troque o veículo se precisar embarcar mais passageiros.
                  </p>
                )}

                {erro && (
                  <p className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 font-semibold text-red-700">
                    {erro}
                  </p>
                )}

                {filaCompativel.length > 0 && (() => {
                  const termoFila = buscaFilaAddPax.trim().toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
                  const filaFiltradaModal = termoFila
                    ? filaCompativel.filter((f) => {
                        const alvo = `${f.paciente_nome || ""} ${f.tratamento || ""} ${f.unidade || ""} ${f.destino || ""} ${f.data_consulta || ""}`
                          .toLowerCase()
                          .normalize("NFD")
                          .replace(/[\u0300-\u036f]/g, "");
                        return alvo.includes(termoFila);
                      })
                    : filaCompativel;
                  return (
                  <div>
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                      <p className="font-display text-sm font-bold text-sus-950">
                        Da fila de espera para {addPaxViagem.destino} ({filaFiltradaModal.length}{termoFila ? ` de ${filaCompativel.length}` : ""})
                      </p>
                      <Input
                        value={buscaFilaAddPax}
                        onChange={(e) => setBuscaFilaAddPax(e.target.value)}
                        placeholder="Pesquisar paciente na fila…"
                        className="h-8 w-full sm:w-64 text-xs"
                      />
                    </div>
                    <div className="space-y-1.5 max-h-48 overflow-y-auto pr-1">
                      {filaFiltradaModal.map((f) => {
                        const mesmoDia = (f.data_consulta || "").slice(0, 10) === addPaxViagem.data_viagem;
                        const jaNaViagem = pacientesJaNaViagem.has(f.paciente_id);
                        return (
                          <div key={f.id} className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border p-2.5 ${jaNaViagem ? "border-amber-300 bg-amber-50/70" : "border-sus-900/10 bg-sand/40"}`}>
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="font-bold text-sus-950">{f.paciente_nome}</span>
                                {jaNaViagem && (
                                  <span className="rounded bg-amber-200 px-1.5 py-0.5 text-[10px] font-bold text-amber-900">
                                    Já nesta viagem
                                  </span>
                                )}
                                {mesmoDia && (
                                  <span className="rounded bg-teal/15 px-1.5 py-0.5 text-[10px] font-bold text-teal">
                                    Mesmo dia
                                  </span>
                                )}
                                {f.acompanhante && (
                                  <span className="rounded-full bg-teal/15 px-1.5 py-0.5 text-[10px] font-bold text-teal">
                                    +1 acomp.
                                  </span>
                                )}
                              </div>
                              <p className="text-[11px] text-ink/60 truncate">
                                {f.data_consulta ? fmtDia(f.data_consulta.slice(0, 10)) : "Sem data fixa"}
                                {f.hora_consulta ? ` às ${f.hora_consulta}` : ""}
                                {f.tratamento ? ` · ${f.tratamento}` : ""}
                                {f.unidade ? ` · ${f.unidade}` : ""}
                              </p>
                            </div>
                            <button
                              type="button"
                              disabled={salvandoAddPax || lotado || jaNaViagem}
                              onClick={() => alocarFilaNoModalAddPax(f)}
                              title={jaNaViagem ? "Este paciente já está nesta viagem" : undefined}
                              className="inline-flex items-center gap-1 rounded-lg bg-teal px-3 py-1.5 text-xs font-bold text-white hover:brightness-110 disabled:opacity-50"
                            >
                              <Plus className="h-3.5 w-3.5" /> {jaNaViagem ? "Já na viagem" : "Alocar"}
                            </button>
                          </div>
                        );
                      })}
                      {filaFiltradaModal.length === 0 && (
                        <p className="py-4 text-center text-xs text-ink/45">Nenhum paciente na fila corresponde à pesquisa.</p>
                      )}
                    </div>
                  </div>
                  );
                })()}

                <div className="border-t border-sus-900/10 pt-4">
                  <p className="mb-2 font-display text-sm font-bold text-sus-950">
                    Adicionar paciente diretamente na viagem
                  </p>
                  <div className="grid gap-3 md:grid-cols-2">
                    <div className="md:col-span-2">
                      <BuscaPacienteAutocomplete
                        pacienteId={addPaxForm.paciente_id}
                        onSelect={(p) => setAddPaxForm((prev) => ({ ...prev, paciente_id: p ? String(p.id) : "" }))}
                        label="Paciente"
                        obrigatorio
                        placeholder="Buscar paciente por nome, CPF ou CNS…"
                      />
                      {avulsoJaNaViagem && (
                        <p className="mt-1.5 rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-[11px] font-bold text-amber-900">
                          Este paciente já está nesta viagem — não é necessário adicioná-lo novamente.
                        </p>
                      )}
                    </div>
                    <div>
                      <Label>Tratamento / exame</Label>
                      <Input
                        value={addPaxForm.tratamento}
                        onChange={(e) => setAddPaxForm({ ...addPaxForm, tratamento: e.target.value })}
                        placeholder="Ex: Consulta, Hemodiálise"
                      />
                    </div>
                    <div>
                      <Label>Unidade / hospital</Label>
                      <Input
                        list="lista-historico-unidades-pax"
                        value={addPaxForm.unidade}
                        onChange={(e) => setAddPaxForm({ ...addPaxForm, unidade: e.target.value })}
                        placeholder="Hospital ou clínica"
                      />
                      <datalist id="lista-historico-unidades-pax">
                        {historicoUnidades.map((h) => (
                          <option key={h} value={h} />
                        ))}
                      </datalist>
                      {historicoUnidades.length > 0 && !addPaxForm.unidade && (
                        <div className="mt-1 flex flex-wrap gap-1">
                          <span className="text-[10px] text-ink/50 self-center mr-0.5">Sugeridos:</span>
                          {historicoUnidades.slice(0, 3).map((h) => (
                            <button
                              key={h}
                              type="button"
                              onClick={() => setAddPaxForm((prev) => ({ ...prev, unidade: h }))}
                              className="rounded-md bg-sus-900/5 hover:bg-teal/10 hover:text-teal px-1.5 py-0.5 text-[10px] text-ink/70 transition-colors"
                              title={`Usar ${h}`}
                            >
                              + {h}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                    <div>
                      <Label>Horário da consulta</Label>
                      <Input
                        type="time"
                        value={addPaxForm.hora_consulta}
                        onChange={(e) => setAddPaxForm({ ...addPaxForm, hora_consulta: e.target.value })}
                      />
                    </div>
                    <label className="flex items-end gap-2 pb-2 text-xs font-semibold">
                      <input
                        type="checkbox"
                        checked={addPaxForm.acompanhante}
                        onChange={(e) => {
                          const v = e.target.checked;
                          setAddPaxForm({
                            ...addPaxForm,
                            acompanhante: v,
                            ...(v ? {} : { acompanhante_id: "", acompanhante_nome: "", acompanhante_cpf: "" }),
                          });
                        }}
                        className="h-4 w-4 accent-teal"
                      />
                      Com acompanhante
                    </label>
                    {addPaxForm.acompanhante && (
                      <div className="grid gap-3 rounded-xl border border-teal/30 bg-teal/5 p-3 md:col-span-2 md:grid-cols-2">
                        <div className="md:col-span-2">
                          <BuscaPacienteAutocomplete
                            pacienteId={addPaxForm.acompanhante_id}
                            onSelect={(p) =>
                              setAddPaxForm((prev) => ({
                                ...prev,
                                acompanhante_id: p ? String(p.id) : "",
                                acompanhante_nome: p ? p.nome : prev.acompanhante_nome,
                                acompanhante_cpf: p ? (p.cpf || "") : prev.acompanhante_cpf,
                              }))
                            }
                            label="Acompanhante cadastrado (opcional)"
                            obrigatorio={false}
                            placeholder="Buscar acompanhante por nome ou CPF…"
                          />
                        </div>
                        <div>
                          <Label>Nome do acompanhante</Label>
                          <Input
                            value={addPaxForm.acompanhante_nome}
                            onChange={(e) => setAddPaxForm({ ...addPaxForm, acompanhante_nome: e.target.value })}
                            placeholder="Nome completo"
                          />
                        </div>
                        <div>
                          <Label>CPF do acompanhante</Label>
                          <Input
                            value={addPaxForm.acompanhante_cpf}
                            onChange={(e) => setAddPaxForm({ ...addPaxForm, acompanhante_cpf: e.target.value.replace(/\D/g, "").slice(0, 11) })}
                            placeholder="Somente números"
                          />
                        </div>
                      </div>
                    )}
                    <div className="md:col-span-2">
                      <Label>Observações</Label>
                      <Input
                        value={addPaxForm.observacoes}
                        onChange={(e) => setAddPaxForm({ ...addPaxForm, observacoes: e.target.value })}
                        placeholder="Observações do embarque"
                      />
                    </div>
                  </div>
                </div>
              </div>

              <div className="flex gap-2 border-t border-sus-900/10 p-4">
                <Button
                  type="button"
                  onClick={confirmarAddPaxAvulso}
                  disabled={salvandoAddPax || lotado || !addPaxForm.paciente_id || avulsoJaNaViagem}
                  className="flex-1"
                >
                  <UserPlus className="h-4 w-4" />
                  {salvandoAddPax ? "Adicionando…" : "Adicionar passageiro na viagem"}
                </Button>
                <button
                  type="button"
                  onClick={() => setAddPaxViagem(null)}
                  className="rounded-xl border border-sus-900/15 px-4 py-2.5 text-sm font-bold text-sus-900 hover:bg-sand"
                >
                  Fechar
                </button>
              </div>
            </div>
          </div>
        );
      })()}

      <JustificativaCancelamentoModal
        aberto={!!filaCancelarAlvo}
        onClose={() => setFilaCancelarAlvo(null)}
        onConfirm={confirmarExclusaoFila}
        titulo="Remover solicitação da fila de viagens"
        pacienteNome={filaCancelarAlvo?.paciente_nome}
        identificacao={
          filaCancelarAlvo
            ? `${filaCancelarAlvo.destino}${filaCancelarAlvo.unidade ? ` · ${filaCancelarAlvo.unidade}` : ""}`
            : undefined
        }
        textoConfirmar="Remover da fila"
        processando={filaCancelando}
      />

      <JustificativaCancelamentoModal
        aberto={!!removerFilaAlvo}
        onClose={() => setRemoverFilaAlvo(null)}
        onConfirm={confirmarRemocaoDaFila}
        titulo="Remover paciente da viagem e da fila"
        pacienteNome={removerFilaAlvo?.paciente}
        identificacao="O pedido será cancelado e não voltará a aguardar na fila."
        textoConfirmar="Remover da fila"
        processando={removendoFila}
      />
    </div>
  );
}
