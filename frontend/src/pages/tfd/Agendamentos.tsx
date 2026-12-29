import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  CalendarDays,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  ClipboardList,
  Clock,
  FileSpreadsheet,
  FileText,
  Layers,
  ListOrdered,
  Pencil,
  Plus,
  Printer,
  QrCode,
  RotateCcw,
  Search,
  Sparkles,
  Undo2,
  UserCheck,
  UserMinus,
  UserX,
  X,
  XCircle,
} from "lucide-react";
import {
  fetchMedicos,
  fetchUnidadesSaude,
  msgErro,
  pagData,
  tfdAtendimentoStatus,
  tfdAtendimentoStatusLote,
  tfdAtualizarExame,
  tfdAtualizarExamesLote,
  tfdEstornarRecepcaoExame,
  tfdExames,
  tfdProcedimentosRealizadosDia,
  tfdRecepcionarExame,
  type ProcedimentosRealizadosDia,
  tfdRecepcionarLote,
  tfdBuscarCids,
  type SigtapCidItem,
  type Exame,
  type Medico,
  type UnidadeSaude,
} from "../../services/api";
import { useAuth } from "../../hooks/useAuth";
import { useUndo } from "../../components/UndoToast";
import { Button, Card, Input, Label, Select } from "../../components/ui/primitives";
import { rotuloPrioridade } from "../../utils/rotulos";
import { incluiBusca, normalizarBusca } from "../../utils/busca";
import ExportarExcel from "../../components/ExportarExcel";
import BotaoWhatsApp from "../../components/BotaoWhatsApp";
import ModalLeituraRapidaQR from "../../components/ModalLeituraRapidaQR";
import ComprovanteExameModal from "../../components/ComprovanteExameModal";
import JustificativaCancelamentoModal, {
  comporJustificativaCancelamento,
  type JustificativaCancelamentoValor,
} from "../../components/JustificativaCancelamentoModal";
import { useBackdropClose } from "../../hooks/useBackdropClose";
import { Combobox, type ComboOption } from "../../components/ui/combobox";
import { formatarSubMedico, isMedicoGenericoNome, keywordsMedico } from "../../utils/medicos";

type Visao = "mes" | "semana" | "dia";
type Formato = "calendario" | "lista";

const STATUS_AGENDA = ["agendado", "recepcionado", "realizado", "faltou", "cancelado"];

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

const NOMES_DIA = ["SEG", "TER", "QUA", "QUI", "SEX", "SÁB", "DOM"];

const COR_STATUS: Record<string, string> = {
  agendado: "bg-blue-100 text-blue-800 border-blue-200",
  recepcionado: "bg-teal/15 text-teal border-teal/30",
  realizado: "bg-emerald-100 text-emerald-800 border-emerald-300",
  faltou: "bg-amber-100 text-amber-800 border-amber-300",
  cancelado: "bg-red-100 text-red-700 border-red-200",
  desistiu: "bg-purple-100 text-purple-800 border-purple-300",
};

const ROTULO_STATUS: Record<string, string> = {
  agendado: "Agendado",
  recepcionado: "Recepcionado",
  realizado: "Realizado",
  faltou: "Faltou",
  cancelado: "Cancelado",
  desistiu: "Desistência",
};

export default function Agendamentos() {
  const { user, retroativoBloqueado } = useAuth();
  const { notificarUndo } = useUndo();

  // Modo de exibição: Calendário vs Lista de Atendimento / Recepção
  const [formato, setFormato] = useState<Formato>("calendario");
  const [visao, setVisao] = useState<Visao>("semana");
  const [qtdDias, setQtdDias] = useState<number>(5);
  const [dia, setDia] = useState(hojeISO());
  const [dataInicio, setDataInicio] = useState(hojeISO());
  const [dataFim, setDataFim] = useState(() => somaDias(hojeISO(), 6));
  const [listaBruta, setListaBruta] = useState<Exame[]>([]);
  const [carregando, setCarregando] = useState(false);
  const [diaDialogo, setDiaDialogo] = useState<string | null>(null);
  const [modalPrestador, setModalPrestador] = useState(false);
  const [dataPrestador, setDataPrestador] = useState(hojeISO());
  const [incluirRecepcionadosPrestador, setIncluirRecepcionadosPrestador] = useState(true);
  const [resumoPrestador, setResumoPrestador] = useState<ProcedimentosRealizadosDia | null>(null);
  const [carregandoPrestador, setCarregandoPrestador] = useState(false);
  const [erroPrestador, setErroPrestador] = useState("");
  const reqSeqRef = useRef(0);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");

  // Filtros avançados
  const [fTipo, setFTipo] = useState("");
  const [fStatus, setFStatus] = useState("");
  const [fUnidade, setFUnidade] = useState("");
  const [fMedico, setFMedico] = useState("");
  const [fBusca, setFBusca] = useState("");
  const [medicos, setMedicos] = useState<Medico[]>([]);
  const [unidades, setUnidades] = useState<UnidadeSaude[]>([]);

  // Seleção Múltipla para Recepção e Desfecho em Lote
  const [selMulti, setSelMulti] = useState<number[]>([]);
  const [recepcionandoLote, setRecepcionandoLote] = useState(false);
  const [modalLoteStatus, setModalLoteStatus] = useState<"realizado" | "faltou" | "cancelado" | "desistiu" | null>(null);
  const [cancelamentoJust, setCancelamentoJust] = useState<
    { tipo: "individual" | "lote"; devolverFila?: boolean } | null
  >(null);
  const [cancelandoJust, setCancelandoJust] = useState(false);
  const [resultadoLote, setResultadoLote] = useState("");
  const [salvandoLote, setSalvandoLote] = useState(false);

  // Modal de Ação Individual por agendamento
  const [sel, setSel] = useState<Exame | null>(null);
  const [resultado, setResultado] = useState("");
  const [confirmandoFalta, setConfirmandoFalta] = useState(false);
  const [justificativaFalta, setJustificativaFalta] = useState("");
  const [agindo, setAgindo] = useState(false);
  const [erroModal, setErroModal] = useState("");
  const [modalLeituraQR, setModalLeituraQR] = useState(false);
  const [comprovanteExameId, setComprovanteExameId] = useState<number | null>(null);

  // Edição individual de data / horário do agendamento
  const [editando, setEditando] = useState<Exame | null>(null);
  const [editData, setEditData] = useState("");
  const [editHora, setEditHora] = useState("");
  const [editMedicoId, setEditMedicoId] = useState("");
  const [editUnidadeId, setEditUnidadeId] = useState("");
  const [salvandoEdicao, setSalvandoEdicao] = useState(false);
  const [erroEdicao, setErroEdicao] = useState("");

  // Alteração de horário em lote
  const [modalLoteHorario, setModalLoteHorario] = useState(false);
  const [loteHora, setLoteHora] = useState("08:00");
  const [salvandoLoteHorario, setSalvandoLoteHorario] = useState(false);
  const [erroLoteHorario, setErroLoteHorario] = useState("");

  // CID opcional na recepção (individual)
  const [cidIndividual, setCidIndividual] = useState<{ codigo: string; descricao: string } | null>(null);
  const [buscaCidIndiv, setBuscaCidIndiv] = useState("");
  const [cidsSugestoes, setCidsSugestoes] = useState<SigtapCidItem[]>([]);

  // Modal de Marcação Direta da Fila de Espera
  const [modalAgendarFila, setModalAgendarFila] = useState(false);
  const [buscaFila, setBuscaFila] = useState("");
  const [candidatosFila, setCandidatosFila] = useState<Exame[]>([]);
  const [buscandoFila, setBuscandoFila] = useState(false);
  const [alvoFila, setAlvoFila] = useState<Exame | null>(null);
  const [dataMarca, setDataMarca] = useState(dia);
  const [horaMarca, setHoraMarca] = useState("08:00");
  const [medicoIdMarca, setMedicoIdMarca] = useState("");
  const [medicoNomeMarca, setMedicoNomeMarca] = useState("");
  const [unidadeIdMarca, setUnidadeIdMarca] = useState("");
  const [salvandoMarca, setSalvandoMarca] = useState(false);

  const opcoesMedicosMarca = useMemo<ComboOption[]>(() => {
    const opts: ComboOption[] = [];
    medicos
      .filter((m) => m.ativo && !isMedicoGenericoNome(m.nome))
      .forEach((m) => {
        opts.push({
          value: String(m.id),
          label: m.nome,
          sub: formatarSubMedico(m) || undefined,
          keywords: keywordsMedico(m),
        });
      });
    return opts;
  }, [medicos]);

  const selBackdrop = useBackdropClose(() => setSel(null), !!sel);
  const diaDialogoBackdrop = useBackdropClose(() => setDiaDialogo(null), !!diaDialogo);
  const prestadorBackdrop = useBackdropClose(() => setModalPrestador(false), modalPrestador);
  const loteStatusBackdrop = useBackdropClose(() => setModalLoteStatus(null), !!modalLoteStatus);
  const edicaoBackdrop = useBackdropClose(() => setEditando(null), !!editando);
  const loteHorarioBackdrop = useBackdropClose(() => setModalLoteHorario(false), modalLoteHorario);
  const agendarFilaBackdrop = useBackdropClose(() => setModalAgendarFila(false), modalAgendarFila);
  const faltaBackdrop = useBackdropClose(() => setConfirmandoFalta(false), confirmandoFalta);

  // Cálculo dos dias visíveis em torno da data de referência
  const semanaPills = useMemo(() => {
    if (visao === "dia") return [dia];
    if (visao === "semana") return Array.from({ length: qtdDias }, (_, i) => somaDias(dia, i));
    const [y, m] = dia.slice(0, 7).split("-").map(Number);
    const primeiro = new Date(y, m - 1, 1);
    const desloc = (primeiro.getDay() + 6) % 7;
    const nDias = new Date(y, m, 0).getDate();
    const ini = somaDias(`${y}-${String(m).padStart(2, "0")}-01`, -desloc);
    const totalCells = Math.ceil((desloc + nDias) / 7) * 7;
    return Array.from({ length: totalCells }, (_, i) => somaDias(ini, i));
  }, [dia, visao, qtdDias]);

  const diasVisiveis = useMemo(() => {
    if (visao === "dia") return [dia];
    if (visao === "semana") return semanaPills;
    // Mês: grade completa do mês da referência
    const [y, m] = dia.slice(0, 7).split("-").map(Number);
    const primeiro = new Date(y, m - 1, 1);
    const desloc = (primeiro.getDay() + 6) % 7;
    const nDias = new Date(y, m, 0).getDate();
    const ini = somaDias(`${y}-${String(m).padStart(2, "0")}-01`, -desloc);
    const totalCells = Math.ceil((desloc + nDias) / 7) * 7;
    return Array.from({ length: totalCells }, (_, i) => somaDias(ini, i));
  }, [dia, visao, semanaPills]);

  const periodoBusca = useMemo(() => {
    if (formato === "lista") {
      const ini = dataInicio || hojeISO();
      const fim = dataFim && dataFim >= ini ? dataFim : ini;
      return { de: ini, ate: fim };
    }
    const de = visao === "mes" ? diasVisiveis[0] : semanaPills[0];
    const ate = visao === "mes" ? diasVisiveis[diasVisiveis.length - 1] : semanaPills[semanaPills.length - 1];
    return { de, ate };
  }, [formato, dataInicio, dataFim, visao, diasVisiveis, semanaPills]);

  const carregar = useCallback(async () => {
    const seq = ++reqSeqRef.current;
    setErro("");
    setCarregando(true);
    try {
      const { de, ate } = periodoBusca;
      const r = await tfdExames({
        agendada_de: de,
        agendada_ate: ate,
        apenas_agendados: true,
        page: 1,
        limit: 1000,
      });
      if (seq !== reqSeqRef.current) return;
      const itens = pagData<Exame>(r).filter((e) => {
        const d = (e.data_agendada || "").slice(0, 10);
        return Boolean(d && d >= de && d <= ate);
      });
      itens.sort((a, b) =>
        `${a.data_agendada}${a.hora_agendada}`.localeCompare(`${b.data_agendada}${b.hora_agendada}`),
      );
      setListaBruta(itens);
    } catch {
      if (seq === reqSeqRef.current) setErro("Falha ao carregar agendamentos.");
    } finally {
      if (seq === reqSeqRef.current) setCarregando(false);
    }
  }, [periodoBusca]);

  const lista = useMemo(() => {
    const termo = normalizarBusca(fBusca);
    return listaBruta.filter((e) => {
      if (fStatus && e.status !== fStatus) return false;
      if (fTipo && !incluiBusca(`${e.tipo_fila} ${e.exame}`, fTipo)) return false;
      if (fUnidade && String(e.unidade_saude_id ?? "") !== fUnidade && (e.unidade_nome || "") !== fUnidade) return false;
      if (fMedico && String(e.medico_id ?? "") !== fMedico) return false;
      if (termo) {
        const matchPac = incluiBusca(e.paciente_nome, termo);
        const matchProc = incluiBusca(e.exame, termo);
        const matchCod = incluiBusca(`${e.numero_pedido || ""} ${e.codigo_curto || ""}`, termo);
        if (!matchPac && !matchProc && !matchCod) return false;
      }
      return true;
    });
  }, [listaBruta, fStatus, fTipo, fUnidade, fMedico, fBusca]);

  useEffect(() => {
    carregar().catch(() => setErro("Falha ao carregar agendamentos."));
  }, [carregar]);

  useEffect(() => {
    fetchMedicos({ somente_ativos: true }).then(setMedicos).catch(() => {});
    fetchUnidadesSaude().then(setUnidades).catch(() => {});
  }, []);

  useEffect(() => {
    if (!modalPrestador) return;
    if (!dataPrestador) {
      setResumoPrestador(null);
      setCarregandoPrestador(false);
      return;
    }
    let cancelado = false;
    const timer = setTimeout(() => {
      setCarregandoPrestador(true);
      setErroPrestador("");
      tfdProcedimentosRealizadosDia({
        dia: dataPrestador,
        incluir_recepcionados: incluirRecepcionadosPrestador,
      })
        .then((r) => {
          if (!cancelado) {
            setResumoPrestador(r);
            setErroPrestador("");
          }
        })
        .catch(() => {
          if (!cancelado) {
            setResumoPrestador(null);
            setErroPrestador("Falha ao calcular os procedimentos do dia.");
          }
        })
        .finally(() => {
          if (!cancelado) setCarregandoPrestador(false);
        });
    }, 200);
    return () => {
      cancelado = true;
      clearTimeout(timer);
    };
  }, [modalPrestador, dataPrestador, incluirRecepcionadosPrestador]);

  // Busca pacientes na fila de espera para agendamento direto
  useEffect(() => {
    if (!modalAgendarFila || buscaFila.trim().length < 2) {
      setCandidatosFila([]);
      return;
    }
    const t = setTimeout(() => {
      setBuscandoFila(true);
      tfdExames({ status: "aguardando", q: buscaFila.trim(), page: 1, limit: 15 })
        .then((r) => setCandidatosFila(pagData<Exame>(r)))
        .catch(() => setCandidatosFila([]))
        .finally(() => setBuscandoFila(false));
    }, 300);
    return () => clearTimeout(t);
  }, [buscaFila, modalAgendarFila]);

  const porDia = useMemo(() => {
    const map = new Map<string, Exame[]>();
    for (const e of lista) {
      const d = (e.data_agendada || "").slice(0, 10);
      if (!d) continue;
      if (!map.has(d)) map.set(d, []);
      map.get(d)!.push(e);
    }
    return map;
  }, [lista]);

  // Lista linear de itens para a visualização em formato de Lista
  const itensListaExibicao = useMemo(() => {
    if (formato === "lista") return lista;
    if (visao === "dia") {
      return porDia.get(dia) ?? [];
    }
    return lista;
  }, [formato, visao, dia, porDia, lista]);

  // Seleção Múltipla
  const todosSelecionados = useMemo(() => {
    if (itensListaExibicao.length === 0) return false;
    return itensListaExibicao.every((it) => selMulti.includes(it.id));
  }, [itensListaExibicao, selMulti]);

  function toggleSel(id: number) {
    setSelMulti((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  function toggleTodos() {
    if (todosSelecionados) {
      setSelMulti([]);
    } else {
      setSelMulti(itensListaExibicao.map((x) => x.id));
    }
  }

  useEffect(() => {
    if (!buscaCidIndiv || buscaCidIndiv.trim().length < 1) {
      setCidsSugestoes([]);
      return;
    }
    const t = setTimeout(() => {
      tfdBuscarCids(buscaCidIndiv.trim())
        .then(setCidsSugestoes)
        .catch(() => setCidsSugestoes([]));
    }, 250);
    return () => clearTimeout(t);
  }, [buscaCidIndiv]);

  // Ação de Recepção em Lote (CID é opcional)
  function iniciarRecepcaoLote() {
    if (selMulti.length === 0) return;
    executarRecepcaoLote();
  }

  async function executarRecepcaoLote() {
    if (selMulti.length === 0) return;
    setRecepcionandoLote(true);
    setErro("");
    setOk("");
    try {
      const res = await tfdRecepcionarLote(selMulti);
      setOk(`${res.atualizados} paciente(s) recepcionado(s) com sucesso na unidade!`);
      setSelMulti([]);
      await carregar();
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao recepcionar pacientes em lote. Verifique as permissões."));
    } finally {
      setRecepcionandoLote(false);
    }
  }

  // Ação de Status / Desfecho em Lote
  async function executarStatusLote(
    status: "realizado" | "faltou" | "cancelado" | "desistiu",
    motivoCancelamento?: string,
    devolverParaFila = false,
  ) {
    if (selMulti.length === 0) return;
    if (status === "cancelado" && !motivoCancelamento) {
      setCancelamentoJust({ tipo: "lote", devolverFila: devolverParaFila });
      return;
    }
    setSalvandoLote(true);
    setErro("");
    setOk("");
    try {
      const res = await tfdAtendimentoStatusLote(
        selMulti,
        status,
        resultadoLote,
        motivoCancelamento,
        devolverParaFila,
      );
      const rotulo =
        status === "realizado"
          ? "concluído(s) como realizado"
          : status === "faltou"
            ? "marcado(s) como falta"
            : status === "desistiu"
              ? "registrado(s) como desistência"
              : devolverParaFila
                ? "devolvido(s) à fila de espera"
                : "cancelado(s)";
      setOk(`${res.atualizados} atendimento(s) ${rotulo} com sucesso!`);
      setSelMulti([]);
      setModalLoteStatus(null);
      setResultadoLote("");
      await carregar();
    } catch (e: unknown) {
      setErro(msgErro(e, "Falha ao atualizar status em lote."));
    } finally {
      setSalvandoLote(false);
    }
  }

  // Ações Individuais (Modal rápido)
  function abrirAcao(e: Exame) {
    setSel(e);
    setResultado(e.resultado ?? "");
    setJustificativaFalta("");
    setConfirmandoFalta(false);
    setErroModal("");
    setCidIndividual(e.cid_codigo ? { codigo: e.cid_codigo, descricao: e.cid_descricao || "" } : null);
    setBuscaCidIndiv("");
    setCidsSugestoes([]);
  }

  // Edição individual de data / horário (mantém paciente, exame e demais dados)
  function abrirEdicao(e: Exame) {
    setEditando(e);
    setEditData((e.data_agendada || "").slice(0, 10));
    setEditHora(e.hora_agendada || "07:00");
    setEditMedicoId(e.medico_id ? String(e.medico_id) : "");
    setEditUnidadeId(e.unidade_saude_id ? String(e.unidade_saude_id) : "");
    setErroEdicao("");
  }

  function horarioValido(hora: string): boolean {
    return /^([01]\d|2[0-3]):[0-5]\d$/.test(hora.trim());
  }

  async function salvarEdicao() {
    if (!editando) return;
    const e = editando;
    const dataAtual = (e.data_agendada || "").slice(0, 10);
    const data = editData;
    const hora = editHora.trim();
    if (!data) {
      setErroEdicao("Informe a data do agendamento.");
      return;
    }
    if (!horarioValido(hora)) {
      setErroEdicao("Informe o horário no formato HH:MM.");
      return;
    }
    const mudouData = data !== dataAtual;
    if (mudouData && retroativoBloqueado && data < hojeISO()) {
      setErroEdicao("Seu perfil não possui permissão para realizar agendamentos retroativos.");
      return;
    }
    const unidadeId = editUnidadeId ? Number(editUnidadeId) : (e.unidade_saude_id ?? null);
    const medicoId = editMedicoId ? Number(editMedicoId) : (e.medico_id ?? null);
    const medicoNomeLivre = !editMedicoId && !medicoId ? (e.medico_nome || "") : "";
    if (mudouData && !unidadeId) {
      setErroEdicao("Selecione a unidade (PSF) para alterar a data do agendamento.");
      return;
    }
    if (mudouData && !medicoId && !medicoNomeLivre.trim()) {
      setErroEdicao("Selecione o profissional executante para alterar a data do agendamento.");
      return;
    }

    const unidadeMudou = editUnidadeId !== "" && Number(editUnidadeId) !== (e.unidade_saude_id ?? null);
    const medicoMudou = editMedicoId !== "" && Number(editMedicoId) !== (e.medico_id ?? null);

    setSalvandoEdicao(true);
    setErroEdicao("");
    try {
      await tfdAtualizarExamesLote({
        ids: [e.id],
        hora_agendada: hora,
        ...(mudouData ? { data_agendada: data, enviar_whatsapp: true } : {}),
        ...(mudouData || unidadeMudou ? { unidade_saude_id: unidadeId ?? undefined } : {}),
        ...(mudouData || medicoMudou ? { medico_id: medicoId ?? undefined } : {}),
        ...(mudouData && medicoNomeLivre ? { medico_nome: medicoNomeLivre } : {}),
      });
      setEditando(null);
      setOk(`Agendamento de ${e.paciente_nome} atualizado para ${fmtDia(data)} às ${hora}.`);
      await carregar();
    } catch (err: unknown) {
      const msg = (err as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao atualizar o agendamento.";
      setErroEdicao(msg);
    } finally {
      setSalvandoEdicao(false);
    }
  }

  function abrirLoteHorario() {
    const primeiro = lista.find((x) => x.id === selMulti[0]);
    setLoteHora(primeiro?.hora_agendada || "08:00");
    setErroLoteHorario("");
    setModalLoteHorario(true);
  }

  async function aplicarHorarioLote() {
    const hora = loteHora.trim();
    if (!horarioValido(hora)) {
      setErroLoteHorario("Informe um horário válido no formato HH:MM.");
      return;
    }
    setSalvandoLoteHorario(true);
    setErroLoteHorario("");
    try {
      const res = await tfdAtualizarExamesLote({ ids: selMulti, hora_agendada: hora });
      setOk(`${res.atualizados} agendamento(s) alterado(s) para ${hora}.`);
      setModalLoteHorario(false);
      setSelMulti([]);
      await carregar();
    } catch (err: unknown) {
      setErroLoteHorario(msgErro(err, "Falha ao alterar o horário em lote."));
    } finally {
      setSalvandoLoteHorario(false);
    }
  }

  // Sem argumento: usa o paciente do modal (com CID digitado no modal).
  // Com argumento (botão inline da lista): recepciona esse paciente direto —
  // chamar setSel()+acaoRecepcionar() usava o sel anterior (estado assíncrono).
  async function acaoRecepcionar(alvoArg?: Exame) {
    const alvo = alvoArg ?? sel;
    if (!alvo) return;
    const doModal = !alvoArg;
    setAgindo(true);
    setErroModal("");
    setErro("");
    try {
      await tfdRecepcionarExame(
        alvo.id,
        doModal ? cidIndividual?.codigo : undefined,
        doModal ? cidIndividual?.descricao : undefined,
      );
      if (doModal) setSel(null);
      setOk(`Recepção confirmada para ${alvo.paciente_nome}.`);
      await carregar();
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao recepcionar.";
      if (doModal) setErroModal(msg);
      else setErro(msg);
    } finally {
      setAgindo(false);
    }
  }

  async function acaoEstornar() {
    if (!sel) return;
    setAgindo(true);
    setErroModal("");
    try {
      await tfdEstornarRecepcaoExame(sel.id);
      setSel(null);
      setOk(`Recepção estornada para ${sel.paciente_nome}.`);
      await carregar();
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao estornar.";
      setErroModal(msg);
    } finally {
      setAgindo(false);
    }
  }

  async function acaoStatus(
    status: "faltou" | "realizado" | "cancelado" | "desistiu",
    motivoCancelamento?: string,
    devolverParaFila = false,
    justificativaFalta?: string,
  ) {
    if (!sel) return;
    if (status === "cancelado" && !motivoCancelamento) {
      setCancelamentoJust({ tipo: "individual", devolverFila: devolverParaFila });
      return;
    }
    const alvo = sel;
    const statusAntes = alvo.status;
    setAgindo(true);
    setErroModal("");
    try {
      // realizado: laudo (campo do modal); faltou: justificativa do diálogo de confirmação.
      const textoDesfecho = status === "faltou" ? (justificativaFalta ?? resultado) : resultado;
      await tfdAtendimentoStatus(
        alvo.id,
        status,
        (status === "realizado" || status === "faltou") && textoDesfecho.trim()
          ? textoDesfecho.trim()
          : undefined,
        motivoCancelamento,
        devolverParaFila,
      );
      setSel(null);
      setOk(
        status === "faltou"
          ? `${alvo.paciente_nome} marcado como faltou.`
          : status === "realizado"
          ? `Atendimento realizado registrado p/ ${alvo.paciente_nome}.`
          : status === "desistiu"
          ? `Desistência registrada p/ ${alvo.paciente_nome}.`
          : devolverParaFila
          ? `Agendamento de ${alvo.paciente_nome} cancelado e pedido devolvido à fila de espera.`
          : `Agendamento de ${alvo.paciente_nome} cancelado.`,
      );
      await carregar();
      if (status === "cancelado") {
        notificarUndo({
          titulo: devolverParaFila
            ? `Agendamento de ${alvo.paciente_nome} devolvido à fila.`
            : `Agendamento de ${alvo.paciente_nome} cancelado.`,
          descricao: "Desfazer restaura o status anterior em 5s.",
          onUndo: async () => {
            await tfdAtualizarExame(alvo.id, {
              paciente_id: alvo.paciente_id,
              exame: alvo.exame,
              especialidade: alvo.especialidade,
              tipo_fila: alvo.tipo_fila,
              codigo_procedimento: alvo.codigo_procedimento,
              codigo_especialidade: alvo.codigo_especialidade,
              nome_especialidade: alvo.nome_especialidade,
              prioridade: alvo.prioridade,
              justificativa_prioridade: alvo.justificativa_prioridade ?? "",
              justificativa: alvo.justificativa ?? "Restaurado via desfazer cancelamento.",
              status: statusAntes,
              data_pedido: (alvo.data_pedido || "").slice(0, 10),
              data_agendada: (alvo.data_agendada || "").slice(0, 10) || null,
              hora_agendada: alvo.hora_agendada ?? "",
              medico_id: alvo.medico_id ?? null,
              unidade_saude_id: alvo.unidade_saude_id ?? null,
              destino: alvo.destino,
              observacoes: alvo.observacoes,
              resultado: alvo.resultado ?? "",
              codigo_curto: alvo.codigo_curto ?? "",
              numero_pedido: alvo.numero_pedido ?? "",
            });
            await carregar();
          },
        });
      }
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao atualizar status.";
      setErroModal(msg);
    } finally {
      setAgindo(false);
    }
  }

  // Desfaz uma falta lançada por engano: faltou -> agendado (limpa a justificativa).
  async function acaoDesfazerFalta() {
    if (!sel || sel.status !== "faltou") return;
    const alvo = sel;
    setAgindo(true);
    setErroModal("");
    try {
      await tfdAtendimentoStatus(alvo.id, "agendado");
      setSel(null);
      setOk(`Falta desfeita para ${alvo.paciente_nome} — atendimento voltou para agendado.`);
      await carregar();
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Falha ao desfazer a falta.";
      setErroModal(msg);
    } finally {
      setAgindo(false);
    }
  }

  async function confirmarJustificativaCancelamento(
    valor: JustificativaCancelamentoValor,
  ) {
    const modo = cancelamentoJust;
    if (!modo) return;
    const motivo = comporJustificativaCancelamento(valor);
    setCancelandoJust(true);
    try {
      if (modo.tipo === "lote") {
        await executarStatusLote("cancelado", motivo, !!modo.devolverFila);
      } else {
        await acaoStatus("cancelado", motivo, !!modo.devolverFila);
      }
      setCancelamentoJust(null);
    } finally {
      setCancelandoJust(false);
    }
  }

  // Agendamento Direto da Fila
  function abrirModalMarcacao() {
    setBuscaFila("");
    setCandidatosFila([]);
    setAlvoFila(null);
    setDataMarca(dia);
    setHoraMarca("08:00");
    setMedicoIdMarca("");
    setUnidadeIdMarca(user?.unidade_saude_id ? String(user.unidade_saude_id) : "");
    setErroModal("");
    setModalAgendarFila(true);
  }

  async function confirmarMarcacaoFila() {
    if (!alvoFila) {
      setErroModal("Selecione um paciente da fila de espera.");
      return;
    }
    if (!dataMarca) {
      setErroModal("Informe a data do agendamento.");
      return;
    }
    if (retroativoBloqueado && dataMarca < hojeISO()) {
      setErroModal("Seu perfil não possui permissão para realizar agendamentos retroativos.");
      return;
    }
    if ((!medicoIdMarca && !medicoNomeMarca.trim()) || !unidadeIdMarca) {
      setErroModal("Agendamento exige profissional executante (selecionado ou digitado) e unidade de atendimento.");
      return;
    }

    setSalvandoMarca(true);
    try {
      await tfdAtualizarExame(alvoFila.id, {
        paciente_id: alvoFila.paciente_id,
        exame: alvoFila.exame,
        especialidade: alvoFila.especialidade,
        tipo_fila: alvoFila.tipo_fila,
        codigo_procedimento: alvoFila.codigo_procedimento,
        codigo_especialidade: alvoFila.codigo_especialidade,
        nome_especialidade: alvoFila.nome_especialidade,
        prioridade: alvoFila.prioridade,
        justificativa_prioridade: alvoFila.justificativa_prioridade ?? "",
        justificativa: alvoFila.justificativa || "Agendado diretamente via Agenda.",
        status: "agendado",
        data_pedido: (alvoFila.data_pedido || "").slice(0, 10),
        data_agendada: dataMarca,
        hora_agendada: horaMarca,
        medico_id: medicoIdMarca ? Number(medicoIdMarca) : null,
        medico_nome: medicoIdMarca ? "" : medicoNomeMarca.trim(),
        unidade_saude_id: Number(unidadeIdMarca),
        destino: alvoFila.destino,
        observacoes: alvoFila.observacoes,
        codigo_curto: alvoFila.codigo_curto ?? "",
      });
      setOk(`Agendamento de ${alvoFila.paciente_nome} confirmado para ${fmtDia(dataMarca)} às ${horaMarca}!`);
      setModalAgendarFila(false);
      setAlvoFila(null);
      setMedicoIdMarca("");
      setMedicoNomeMarca("");
      setDia(dataMarca);
      await carregar();
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Erro ao agendar paciente.";
      setErroModal(msg);
    } finally {
      setSalvandoMarca(false);
    }
  }

  const tiposUnicos = useMemo(() => {
    const s = new Set(listaBruta.map((e) => (e.tipo_fila || "—").trim() || "—"));
    return [...s].sort();
  }, [listaBruta]);

  const totalVisivel = useMemo(() => {
    if (formato === "lista") return lista.length;
    return diasVisiveis.reduce((acc, d) => acc + (porDia.get(d)?.length ?? 0), 0);
  }, [formato, lista.length, diasVisiveis, porDia]);

  const periodoRotulo = useMemo(() => {
    if (formato === "lista") {
      return periodoBusca.de === periodoBusca.ate
        ? fmtDia(periodoBusca.de)
        : `${fmtDia(periodoBusca.de)} a ${fmtDia(periodoBusca.ate)}`;
    }
    if (visao === "dia") return fmtDia(dia);
    if (visao === "semana") return `${fmtDia(semanaPills[0])} a ${fmtDia(semanaPills[semanaPills.length - 1])}`;
    return `${fmtDia(diasVisiveis[0])} a ${fmtDia(diasVisiveis[diasVisiveis.length - 1])}`;
  }, [formato, periodoBusca, visao, dia, semanaPills, diasVisiveis]);

  return (
    <div className="space-y-4">
      {/* Topo: Título, Modo de Visão e Ações Principais */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="font-display text-xl font-bold text-sus-950 flex items-center gap-2">
              <CalendarDays className="h-5 w-5 text-teal" />
              Agenda e Recepção
            </h1>
            <span className="rounded-full bg-teal/10 px-2.5 py-0.5 text-xs font-semibold text-teal">
              {periodoRotulo} · {totalVisivel} atendimento(s)
            </span>
          </div>
          <p className="mt-0.5 text-xs text-ink/60">
            Gerencie agendamentos, recepção com check-in em lote, registro de comparecimentos e desfechos clínicos.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Alternância de Visão: Calendário vs Lista (Requisito 5) */}
          <div className="inline-flex rounded-xl border border-sus-900/15 bg-sand/60 p-1 shadow-2xs">
            <button
              type="button"
              onClick={() => setFormato("calendario")}
              className={`rounded-lg px-3 py-1.5 text-xs font-bold transition flex items-center gap-1.5 ${
                formato === "calendario"
                  ? "bg-sus-900 text-white shadow-xs"
                  : "text-sus-900 hover:bg-white"
              }`}
            >
              <CalendarDays className="h-3.5 w-3.5" /> Calendário
            </button>
            <button
              type="button"
              onClick={() => setFormato("lista")}
              className={`rounded-lg px-3 py-1.5 text-xs font-bold transition flex items-center gap-1.5 ${
                formato === "lista"
                  ? "bg-sus-900 text-white shadow-xs"
                  : "text-sus-900 hover:bg-white"
              }`}
            >
              <ClipboardList className="h-3.5 w-3.5" /> Lista de Atendimento / Recepção
            </button>
          </div>

          <Button
            type="button"
            onClick={() => setModalLeituraQR(true)}
            className="border border-teal/40 bg-teal/5 text-teal hover:bg-teal/15 text-xs font-bold flex items-center gap-1.5 !h-9"
          >
            <QrCode className="h-4 w-4" /> Leitura Rápida QR
          </Button>

          <Button
            onClick={abrirModalMarcacao}
            className="bg-teal text-white hover:brightness-110 shadow-xs text-xs font-bold flex items-center gap-1.5"
          >
            <Plus className="h-4 w-4" /> Marcar da Fila
          </Button>

          <Link to="/tfd/relatorio-agendados">
            <Button variant="outline" className="text-xs shadow-xs">
              <FileText className="h-4 w-4 text-ink/70" /> Relatório Gerencial
            </Button>
          </Link>

          <ExportarExcel
            url="/api/tfd/agenda/exportar"
            arquivo="agendamentos"
            rotulo="Exportar Excel"
            params={
              formato === "lista"
                ? { data_de: periodoBusca.de, data_ate: periodoBusca.ate }
                : { dia }
            }
          />

          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setDataPrestador(dia);
              setResumoPrestador(null);
              setErroPrestador("");
              setModalPrestador(true);
            }}
            className="text-xs shadow-xs"
            title="Resumo dos procedimentos realizados no dia para enviar ao prestador"
          >
            <FileSpreadsheet className="h-4 w-4 text-ink/70" /> Relatório do prestador
          </Button>
        </div>
      </div>

      {erro && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs font-semibold text-red-800">
          {erro}
        </div>
      )}
      {ok && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs font-semibold text-emerald-800">
          {ok}
        </div>
      )}

      {/* Barra de Filtros e Navegação Temporal */}
      <Card className="p-3.5 space-y-3 shadow-xs">
        {formato === "calendario" ? (
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            {/* Seletor Mês / Semana / Dia e Dias Flexíveis */}
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex items-center gap-1 rounded-xl border border-sus-900/10 bg-sand/50 p-1" title="Período de visualização">
                {(["mes", "semana", "dia"] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setVisao(m)}
                    className={`min-h-[36px] rounded-lg px-3.5 py-1 text-xs font-bold transition ${
                      visao === m ? "bg-sus-900 text-white shadow-xs" : "text-sus-900 hover:bg-white"
                    }`}
                  >
                    {m === "mes" ? "Mês" : m === "semana" ? "Semana" : "Dia"}
                  </button>
                ))}
              </div>

              {/* Seletor dinâmico de quantidade de dias (1, 3, 5, 7) */}
              <div className="inline-flex items-center gap-1 rounded-xl border border-sus-900/10 bg-white p-1 shadow-2xs" title="Dias visíveis na grade">
                <span className="px-2 text-[11px] font-bold text-ink/55">Dias:</span>
                {([1, 3, 5, 7] as const).map((n) => (
                  <button
                    key={n}
                    type="button"
                    onClick={() => {
                      setQtdDias(n);
                      if (n === 1) setVisao("dia");
                      else setVisao("semana");
                    }}
                    aria-pressed={(visao === "dia" && n === 1) || (visao === "semana" && qtdDias === n)}
                    className={`min-h-[32px] rounded-lg px-2.5 py-1 text-xs font-bold transition ${
                      (visao === "dia" && n === 1) || (visao === "semana" && qtdDias === n)
                        ? "bg-sus-900 text-white shadow-xs"
                        : "text-sus-900 hover:bg-sand"
                    }`}
                  >
                    {n}d
                  </button>
                ))}
              </div>
            </div>

            {/* Navegação de Datas */}
            <div className="flex flex-wrap items-center gap-1.5">
              {carregando && (
                <span className="mr-1 text-[11px] font-semibold text-teal">Atualizando…</span>
              )}
              <button
                type="button"
                onClick={() => setDia(somaDias(dia, -(visao === "semana" ? qtdDias : visao === "mes" ? 30 : 1)))}
                title="Período anterior"
                className="grid min-h-[36px] min-w-[36px] place-items-center rounded-xl border border-sus-900/10 bg-white text-sus-900 shadow-2xs hover:bg-sand transition"
              >
                <ChevronsLeft className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setDia(somaDias(dia, -1))}
                title="Dia anterior (-1 dia)"
                className="grid min-h-[36px] min-w-[36px] place-items-center rounded-xl border border-sus-900/10 bg-white text-sus-900 shadow-2xs hover:bg-sand transition"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>

              <Input
                type="date"
                value={dia}
                onChange={(e) => e.target.value && setDia(e.target.value)}
                className="!w-auto !min-h-[36px] text-xs font-semibold"
              />

              <button
                type="button"
                onClick={() => setDia(somaDias(dia, 1))}
                title="Próximo dia (+1 dia)"
                className="grid min-h-[36px] min-w-[36px] place-items-center rounded-xl border border-sus-900/10 bg-white text-sus-900 shadow-2xs hover:bg-sand transition"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setDia(somaDias(dia, (visao === "semana" ? qtdDias : visao === "mes" ? 30 : 1)))}
                title="Próximo período"
                className="grid min-h-[36px] min-w-[36px] place-items-center rounded-xl border border-sus-900/10 bg-white text-sus-900 shadow-2xs hover:bg-sand transition"
              >
                <ChevronsRight className="h-4 w-4" />
              </button>

              <button
                type="button"
                onClick={() => setDia(hojeISO())}
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-xl bg-teal px-3 py-1 text-xs font-bold text-white shadow-2xs hover:brightness-110 transition"
              >
                <CalendarDays className="h-3.5 w-3.5" /> Hoje
              </button>
            </div>
          </div>
        ) : (
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <Label className="text-[11px] font-bold text-ink/70">Data Inicial</Label>
                <Input
                  type="date"
                  value={dataInicio}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (!v) return;
                    setDataInicio(v);
                    if (dataFim && v > dataFim) setDataFim(v);
                  }}
                  className="mt-1 !w-auto !min-h-[36px] text-xs font-semibold"
                />
              </div>
              <div>
                <Label className="text-[11px] font-bold text-ink/70">Data Final</Label>
                <Input
                  type="date"
                  value={dataFim}
                  min={dataInicio}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (!v) return;
                    setDataFim(v);
                    if (dataInicio && v < dataInicio) setDataInicio(v);
                  }}
                  className="mt-1 !w-auto !min-h-[36px] text-xs font-semibold"
                />
              </div>
              <button
                type="button"
                onClick={() => {
                  const h = hojeISO();
                  setDataInicio(h);
                  setDataFim(h);
                }}
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-xl bg-teal px-3 py-1 text-xs font-bold text-white shadow-2xs hover:brightness-110 transition"
              >
                <CalendarDays className="h-3.5 w-3.5" /> Hoje
              </button>
            </div>
            {carregando && (
              <span className="text-[11px] font-semibold text-teal">Carregando atendimentos…</span>
            )}
          </div>
        )}

        {/* Linha 3: Filtros Avançados (Unidade, Status, Médico, Tipo, Busca) */}
        <div className="grid grid-cols-1 gap-2.5 pt-2 border-t border-sus-900/10 sm:grid-cols-2 lg:grid-cols-5">
          {/* Filtro de Unidade (Requisito 4) */}
          <div>
            <Label className="text-[11px] font-bold text-ink/70">Unidade de Saúde (PSF)</Label>
            <Select
              value={fUnidade}
              onChange={(e) => setFUnidade(e.target.value)}
              className="mt-1 !h-10 text-xs font-medium"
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
            <Label className="text-[11px] font-bold text-ink/70">Status do Atendimento</Label>
            <Select
              value={fStatus}
              onChange={(e) => setFStatus(e.target.value)}
              className="mt-1 !h-10 text-xs font-medium"
            >
              <option value="">Todos os status</option>
              {STATUS_AGENDA.map((s) => (
                <option key={s} value={s}>
                  {ROTULO_STATUS[s]}
                </option>
              ))}
            </Select>
          </div>

          <div>
            <Label className="text-[11px] font-bold text-ink/70">Profissional</Label>
            <Select
              value={fMedico}
              onChange={(e) => setFMedico(e.target.value)}
              className="mt-1 !h-10 text-xs font-medium"
            >
              <option value="">Todos os profissionais</option>
              {medicos.map((m) => (
                <option key={m.id} value={String(m.id)}>
                  {m.nome}
                </option>
              ))}
            </Select>
          </div>

          <div>
            <Label className="text-[11px] font-bold text-ink/70">Tipo de Procedimento</Label>
            <Select
              value={fTipo}
              onChange={(e) => setFTipo(e.target.value)}
              className="mt-1 !h-10 text-xs font-medium"
            >
              <option value="">Todos os tipos</option>
              {tiposUnicos.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </Select>
          </div>

          <div>
            <Label className="text-[11px] font-bold text-ink/70">Busca Textual</Label>
            <div className="relative mt-1">
              <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-ink/40" />
              <input
                type="text"
                value={fBusca}
                onChange={(e) => setFBusca(e.target.value)}
                placeholder="Paciente ou exame…"
                className="w-full rounded-xl border border-sus-900/15 bg-white pl-8 pr-3 py-2 text-xs outline-none transition focus:border-teal"
              />
            </div>
          </div>
        </div>
      </Card>

      {/* ========================================================================= */}
      {/* FORMATO 1: LISTA DE ATENDIMENTO E RECEPÇÃO COM MULTI-SELEÇÃO EM LOTE     */}
      {/* ========================================================================= */}
      {formato === "lista" && (
        <Card className="overflow-hidden shadow-xs">
          {/* Barra Flutuante de Ações em Lote para Recepção (Requisito 5) */}
          {selMulti.length > 0 && (
            <div className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 border-b border-sus-900/10 bg-sus-900 px-4 py-2.5 text-xs text-white shadow-md">
              <div className="flex items-center gap-2">
                <span className="font-bold">{selMulti.length} paciente(s) selecionado(s)</span>
                <button
                  type="button"
                  onClick={() => setSelMulti([])}
                  className="rounded-lg bg-white/10 px-2 py-0.5 text-[11px] text-white hover:bg-white/20 transition"
                >
                  Limpar
                </button>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={iniciarRecepcaoLote}
                  disabled={recepcionandoLote}
                  className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-teal px-3 text-xs font-bold text-white shadow-xs hover:brightness-110 transition disabled:opacity-50"
                >
                  <UserCheck className="h-4 w-4" />
                  {recepcionandoLote ? "Recepcionando…" : "Recepcionar em Lote"}
                </button>

                <button
                  type="button"
                  onClick={() => { setResultadoLote(""); setModalLoteStatus("realizado"); }}
                  className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-emerald-600 px-3 text-xs font-bold text-white shadow-xs hover:bg-emerald-700 transition"
                >
                  <CheckCircle2 className="h-4 w-4" /> Marcar Realizado
                </button>

                <button
                  type="button"
                  onClick={() => { setResultadoLote(""); setModalLoteStatus("faltou"); }}
                  className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-amber-600 px-3 text-xs font-bold text-white shadow-xs hover:bg-amber-700 transition"
                >
                  <UserX className="h-4 w-4" /> Marcar Faltou
                </button>

                <button
                  type="button"
                  onClick={() => setModalLoteStatus("desistiu")}
                  className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-purple-600 px-3 text-xs font-bold text-white shadow-xs hover:bg-purple-700 transition"
                >
                  <UserMinus className="h-4 w-4" /> Desistência
                </button>

                <button
                  type="button"
                  onClick={() => setCancelamentoJust({ tipo: "lote", devolverFila: true })}
                  title="Cancela os agendamentos selecionados e devolve todos à fila de espera"
                  className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-sky-600 px-3 text-xs font-bold text-white shadow-xs hover:bg-sky-700 transition"
                >
                  <Undo2 className="h-4 w-4" /> Devolver à fila
                </button>

                <button
                  type="button"
                  onClick={abrirLoteHorario}
                  className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-sky-600 px-3 text-xs font-bold text-white shadow-xs hover:bg-sky-700 transition"
                >
                  <Clock className="h-4 w-4" /> Alterar horário
                </button>
              </div>
            </div>
          )}

          {/* Cabeçalho da Lista */}
          <div className="border-b border-sus-900/10 bg-sand/30 px-4 py-2.5 flex items-center justify-between text-xs">
            <span className="font-display font-bold text-sus-950">
              Pacientes Agendados no Período ({itensListaExibicao.length} registros)
            </span>
            <span className="text-ink/60 text-[11px]">
              Dica: Selecione as caixas para recolher e recepcionar em lote.
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-sus-900/10 bg-sand/60 text-[11px] uppercase font-bold text-sus-900/70">
                  <th className="w-10 px-3 py-2.5">
                    <input
                      type="checkbox"
                      checked={todosSelecionados}
                      onChange={toggleTodos}
                      aria-label="Selecionar todos os atendimentos visíveis"
                      className="h-4 w-4 accent-teal rounded cursor-pointer"
                    />
                  </th>
                  <th className="px-3 py-2.5">Horário / Data</th>
                  <th className="px-3 py-2.5">ID Pedido</th>
                  <th className="px-3 py-2.5">Paciente</th>
                  <th className="px-3 py-2.5">Procedimento / Tipo</th>
                  <th className="px-3 py-2.5">Unidade (PSF)</th>
                  <th className="px-3 py-2.5">Profissional</th>
                  <th className="px-3 py-2.5 text-center">Status</th>
                  <th className="px-3 py-2.5 text-right">Ações Rápidas</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-sus-900/5">
                {itensListaExibicao.map((it) => {
                  const marcada = selMulti.includes(it.id);
                  const isPriorizado = it.prioridade && it.prioridade !== "rotina";
                  return (
                    <tr
                      key={it.id}
                      className={`transition ${marcada ? "bg-teal/5 font-medium" : "hover:bg-sand/20"}`}
                    >
                      <td className="px-3 py-2.5">
                        <input
                          type="checkbox"
                          checked={marcada}
                          onChange={() => toggleSel(it.id)}
                          className="h-4 w-4 accent-teal rounded cursor-pointer"
                        />
                      </td>
                      <td className="px-3 py-2.5 whitespace-nowrap">
                        <span className="font-bold text-sus-950">
                          {it.hora_agendada || "--:--"}
                        </span>
                        <span className="block text-[10px] text-ink/50">
                          {fmtDia((it.data_agendada || "").slice(0, 10))}
                        </span>
                      </td>
                      <td className="px-3.5 py-3 font-mono text-xs text-ink/70">
                        {it.numero_pedido || it.codigo_curto || `EX-${String(it.id).padStart(6, "0")}`}
                      </td>
                      <td className="px-3.5 py-3">
                        <div className="flex items-center gap-2">
                          <p className="font-bold text-sm text-sus-950">{it.paciente_nome}</p>
                          {isPriorizado && (
                            <span className="rounded bg-red-100 px-1.5 py-0.5 text-[10px] font-bold text-red-700 leading-tight">
                              Urgente
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-3.5 py-3">
                        <p className="font-semibold text-xs text-sus-950">{it.exame}</p>
                        <p className="text-[11px] text-ink/60">{it.tipo_fila || "Eletivo"}</p>
                      </td>
                      <td className="px-3.5 py-3 text-xs text-ink/80">{it.unidade_nome || it.destino || "—"}</td>
                      <td className="px-3.5 py-3 text-xs text-ink/80">{it.medico_nome || "—"}</td>
                      <td className="px-3.5 py-3 text-center whitespace-nowrap">
                        <span
                          className={`inline-block rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${
                            COR_STATUS[it.status] || "bg-gray-100 text-gray-800"
                          }`}
                        >
                          {ROTULO_STATUS[it.status] || it.status}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap">
                        <div className="flex items-center justify-end gap-1.5">
                          {it.status === "agendado" && (
                            <button
                              type="button"
                              onClick={() => acaoRecepcionar(it)}
                              className="rounded-lg bg-teal/15 px-2.5 py-1 text-[11px] font-bold text-teal hover:bg-teal/25 transition"
                              title="Confirmar recepção / check-in do paciente"
                            >
                              Recepcionar
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => setComprovanteExameId(it.id)}
                            className="rounded-lg p-1.5 text-teal hover:bg-teal/10 transition"
                            title="Comprovante Unificado / QR Code"
                          >
                            <Printer className="h-4 w-4" />
                          </button>
                          <BotaoWhatsApp exameId={it.id} exame={it} tipo="agendamento" variante="compacto" />
                          <button
                            type="button"
                            onClick={() => abrirEdicao(it)}
                            className="rounded-lg p-1.5 text-sus-900 hover:bg-sus-900/10 transition"
                            title="Editar data e horário do agendamento"
                          >
                            <Pencil className="h-4 w-4" />
                          </button>
                          <Button
                            variant="outline"
                            onClick={() => abrirAcao(it)}
                            className="!px-2 !py-1 text-[11px]"
                          >
                            Opções…
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}

                {itensListaExibicao.length === 0 && (
                  <tr>
                    <td colSpan={9} className="py-12 text-center text-xs text-ink/60">
                      Nenhum agendamento encontrado para os filtros selecionados neste período.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* ========================================================================= */}
      {/* FORMATO 2: VISÃO EM CALENDÁRIO (MÊS / SEMANA / DIA)                       */}
      {/* ========================================================================= */}
      {formato === "calendario" && visao === "mes" && (
        <section className="overflow-x-auto pb-2">
          <div className="mb-1.5 grid grid-cols-7 gap-1.5">
            {NOMES_DIA.map((s) => (
              <p key={s} className="py-1 text-center font-display text-[11px] font-bold uppercase tracking-wide text-sus-900/60">
                {s}
              </p>
            ))}
          </div>
          <div className="grid grid-cols-7 gap-1.5">
            {diasVisiveis.map((d) => {
              const itens = porDia.get(d) ?? [];
              const qtdAgendados = itens.filter((e) => e.status === "agendado").length;
              const qtdRecepcionados = itens.filter((e) => e.status === "recepcionado").length;
              const qtdCancelados = itens.filter((e) => e.status === "cancelado").length;
              const ehHoje = d === hojeISO();
              const foraMes = d.slice(0, 7) !== dia.slice(0, 7);
              const selecionado = d === dia;
              return (
                <button
                  key={d}
                  type="button"
                  onClick={() => {
                    setDia(d);
                    setDiaDialogo(d);
                  }}
                  className={`min-h-[104px] rounded-xl border p-2 text-left transition cursor-pointer flex flex-col justify-between ${
                    selecionado
                      ? "border-sus-900 ring-2 ring-sus-900/20 bg-sus-900/[0.02]"
                      : ehHoje
                      ? "border-teal bg-teal/5"
                      : "border-sus-900/10 bg-white hover:border-sus-900/25"
                  } ${foraMes ? "opacity-40" : ""}`}
                >
                  <div className="flex items-center justify-between w-full mb-1.5">
                    <span className={`font-display text-xs font-extrabold ${ehHoje ? "text-teal" : "text-sus-950"}`}>
                      {d.slice(8, 10)}
                    </span>
                    {itens.length > 0 && (
                      <span className="rounded-full bg-sus-900/10 px-1.5 py-0.5 text-[9px] font-bold text-sus-900">
                        {itens.length}
                      </span>
                    )}
                  </div>
                  {itens.length > 0 ? (
                    <div className="space-y-1 w-full">
                      <div className="flex items-center justify-between rounded-md bg-blue-50 px-1.5 py-0.5 text-[10px] font-semibold text-blue-800">
                        <span>Agendados</span>
                        <span className="font-bold">{qtdAgendados}</span>
                      </div>
                      <div className="flex items-center justify-between rounded-md bg-teal/10 px-1.5 py-0.5 text-[10px] font-semibold text-teal">
                        <span>Recepcionados</span>
                        <span className="font-bold">{qtdRecepcionados}</span>
                      </div>
                      <div className="flex items-center justify-between rounded-md bg-red-50 px-1.5 py-0.5 text-[10px] font-semibold text-red-700">
                        <span>Cancelados</span>
                        <span className="font-bold">{qtdCancelados}</span>
                      </div>
                    </div>
                  ) : (
                    <span className="text-[10px] text-ink/35">Sem registros</span>
                  )}
                </button>
              );
            })}
          </div>
        </section>
      )}

      {formato === "calendario" && visao !== "mes" && (
        <section
          className={`grid gap-2.5 ${
            visao === "dia" || qtdDias === 1
              ? "grid-cols-1 max-w-2xl mx-auto"
              : qtdDias === 3
              ? "grid-cols-1 md:grid-cols-3"
              : qtdDias === 5
              ? "grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5"
              : "grid-cols-1 sm:grid-cols-2 md:grid-cols-4 lg:grid-cols-7"
          }`}
          style={
            visao === "semana" && qtdDias > 1
              ? { gridTemplateColumns: `repeat(${qtdDias}, minmax(0, 1fr))` }
              : undefined
          }
        >
          {diasVisiveis.map((d) => {
            const itens = porDia.get(d) ?? [];
            const di = (new Date(`${d}T12:00:00`).getDay() + 6) % 7;
            const ehHoje = d === hojeISO();
            const selecionado = d === dia;
            return (
              <div
                key={d}
                className={`flex flex-col rounded-2xl border p-2.5 transition ${
                  selecionado && visao === "semana"
                    ? "border-sus-900 ring-2 ring-sus-900/20 bg-sus-900/[0.02] shadow-sm"
                    : ehHoje
                    ? "border-teal/60 bg-teal/5 hover:border-teal"
                    : "border-sus-900/10 bg-white hover:border-sus-900/25"
                }`}
              >
                {/* Topo do dia */}
                <div className="mb-2 flex items-center justify-between gap-1.5 border-b border-sus-900/10 pb-1.5">
                  <div className="min-w-0">
                    <span
                      className={`block text-[10px] font-bold uppercase tracking-wider leading-none ${
                        selecionado ? "text-sus-900 font-extrabold" : ehHoje ? "text-teal-700" : "text-ink/60"
                      }`}
                    >
                      {NOMES_DIA[di]}
                    </span>
                    <span className="font-display text-sm font-extrabold text-sus-950 leading-tight">
                      {d.slice(8, 10)}/{d.slice(5, 7)}
                    </span>
                  </div>
                  <div className="flex items-center gap-1">
                    {ehHoje && (
                      <span className="rounded-full bg-teal/15 px-1.5 py-0.5 text-[9px] font-bold text-teal uppercase">
                        Hoje
                      </span>
                    )}
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                        selecionado
                          ? "bg-sus-900 text-white"
                          : itens.length > 0
                          ? ehHoje
                            ? "bg-teal text-white"
                            : "bg-sus-900/10 text-sus-900"
                          : "bg-sand text-ink/40"
                      }`}
                    >
                      {itens.length}
                    </span>
                  </div>
                </div>

                {/* Cards de Pacientes */}
                <div className="flex-1 space-y-2">
                  {itens.map((e) => {
                    const isPriorizado = e.prioridade && e.prioridade !== "rotina";
                    return (
                      <button
                        key={e.id}
                        type="button"
                        onClick={(ev) => {
                          ev.stopPropagation();
                          abrirAcao(e);
                        }}
                        className="group block w-full rounded-xl border border-sus-900/15 bg-white p-2.5 sm:p-3 text-left transition-all hover:border-teal hover:shadow-md"
                      >
                        <div className="flex items-start justify-between gap-1.5">
                          <p className="flex items-center gap-1.5 sm:gap-2 min-w-0 text-xs sm:text-sm font-bold text-sus-950">
                            <span className="shrink-0 text-sus-900 font-mono text-xs font-bold">
                              {e.hora_agendada || "--:--"}
                            </span>
                            <span className="truncate font-bold group-hover:text-teal transition">
                              {e.paciente_nome}
                            </span>
                          </p>
                          <span className="shrink-0 rounded bg-sus-900/10 px-1.5 py-0.5 text-[10px] font-mono font-bold text-sus-900">
                            {e.numero_pedido || e.codigo_curto || `EX-${String(e.id).padStart(6, "0")}`}
                          </span>
                        </div>

                        <p className="mt-1 truncate text-xs text-ink/75 font-semibold" title={e.exame}>
                          {e.exame}
                        </p>

                        <div className="mt-2 flex flex-wrap items-center gap-1.5">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold leading-none ${
                              COR_STATUS[e.status] ?? "bg-sus-900/10 text-sus-900"
                            }`}
                          >
                            {ROTULO_STATUS[e.status] ?? e.status}
                          </span>

                          {isPriorizado && (
                            <span className="rounded-full bg-red-100 px-2 py-0.5 text-[10px] font-bold text-red-700 leading-none">
                              Urgente
                            </span>
                          )}

                          <span className="truncate text-[11px] text-ink/60 font-medium flex-1 min-w-0">
                            {e.unidade_nome || e.destino || "—"}
                          </span>
                        </div>
                      </button>
                    );
                  })}

                  {itens.length === 0 && (
                    <div className="grid place-items-center py-6 text-center">
                      <span className="text-[11px] font-medium text-ink/35">Sem atendimentos</span>
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </section>
      )}

      {/* ========================================================================= */}
      {/* MODAL 1: AÇÃO RÁPIDA INDIVIDUAL DO ATENDIMENTO                             */}
      {/* ========================================================================= */}
      {sel && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-sus-950/40 p-4"
          {...selBackdrop}
        >
          <div
            className="w-full max-w-lg rounded-2xl bg-white p-5 shadow-2xl"
            onClick={(ev) => ev.stopPropagation()}
          >
            <div className="mb-3 flex items-start justify-between gap-2 border-b border-sus-900/10 pb-2.5">
              <div>
                <p className="text-[11px] font-bold uppercase tracking-wide text-ink/50">
                  Gestão do Atendimento
                </p>
                <h3 className="font-display text-base font-bold text-sus-950">{sel.paciente_nome}</h3>
                <p className="text-xs text-ink/70">
                  {sel.exame} · {fmtDia((sel.data_agendada || "").slice(0, 10))} às {sel.hora_agendada || "s/ horário"}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSel(null)}
                className="rounded-lg p-1 text-ink/50 hover:bg-sand"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {erroModal && (
              <p className="mb-3 rounded-lg bg-red-50 p-2 text-xs font-semibold text-red-700">{erroModal}</p>
            )}

            <div className="mb-4 space-y-1.5 text-xs">
              <p>
                <span className="text-ink/60">Status atual:</span>{" "}
                <strong className="uppercase">{ROTULO_STATUS[sel.status] ?? sel.status}</strong>
              </p>
              <p>
                <span className="text-ink/60">Unidade:</span>{" "}
                <strong>{sel.unidade_nome || sel.destino || "Não informada"}</strong>
              </p>
              {sel.medico_nome && (
                <p>
                  <span className="text-ink/60">Profissional:</span> <strong>{sel.medico_nome}</strong>
                </p>
              )}
            </div>

            {/* CID opcional na recepção */}
            <div className="mb-4 rounded-xl border border-sus-900/10 bg-sand/30 p-3">
              <div className="flex items-center justify-between mb-1">
                <Label className="text-xs font-bold text-sus-950 flex items-center gap-1.5 !mb-0">
                  <ClipboardList className="h-3.5 w-3.5 text-teal" /> Diagnóstico / CID-10 (opcional)
                </Label>
                {cidIndividual && (
                  <button
                    type="button"
                    onClick={() => {
                      setCidIndividual(null);
                      setBuscaCidIndiv("");
                    }}
                    className="text-[10px] text-red-600 hover:underline"
                  >
                    Alterar CID
                  </button>
                )}
              </div>
              {cidIndividual ? (
                <div className="mt-1 flex items-center gap-2 rounded-lg bg-teal/10 px-2.5 py-1.5 text-xs text-teal">
                  <span className="font-mono font-bold">{cidIndividual.codigo}</span>
                  <span className="truncate text-ink/80">{cidIndividual.descricao}</span>
                </div>
              ) : (
                <div className="relative mt-1">
                  <p className="mb-1 text-[11px] font-medium text-ink/60">
                    Informe o CID-10 se desejar registrá-lo neste atendimento.
                  </p>
                  <div className="relative">
                    <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink/40" />
                    <Input
                      value={buscaCidIndiv}
                      onChange={(e) => setBuscaCidIndiv(e.target.value)}
                      placeholder="Pesquise por código ou nome (ex: I10, diabetes)…"
                      className="pl-8 text-xs !h-8 bg-white"
                    />
                  </div>
                  {cidsSugestoes.length > 0 && (
                    <div className="absolute left-0 right-0 top-full z-30 mt-1 max-h-40 overflow-y-auto rounded-xl border border-sus-900/15 bg-white shadow-lg">
                      {cidsSugestoes.map((c) => (
                        <button
                          key={c.codigo}
                          type="button"
                          onClick={() => {
                            setCidIndividual({ codigo: c.codigo, descricao: c.descricao });
                            setBuscaCidIndiv("");
                            setCidsSugestoes([]);
                          }}
                          className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs hover:bg-teal/10 transition"
                        >
                          <span className="font-mono font-bold text-teal">{c.codigo}</span>
                          <span className="truncate text-ink/80">{c.descricao}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="mb-4 space-y-2">
              <BotaoWhatsApp exameId={sel.id} exame={sel} tipo="agendamento" variante="completo" />
              <Button
                type="button"
                onClick={() => setComprovanteExameId(sel.id)}
                variant="outline"
                className="w-full text-xs font-semibold flex items-center justify-center gap-1.5 border-teal/40 text-teal hover:bg-teal/5 !h-9"
              >
                <Printer className="h-4 w-4" /> Comprovante Unificado / QR Code
              </Button>
              <Button
                type="button"
                onClick={() => {
                  const alvo = sel;
                  setSel(null);
                  abrirEdicao(alvo);
                }}
                variant="outline"
                className="w-full text-xs font-semibold flex items-center justify-center gap-1.5 border-sus-900/20 text-sus-900 hover:bg-sand/60 !h-9"
              >
                <Pencil className="h-4 w-4" /> Editar data / horário
              </Button>
            </div>

            <div className="mb-4 space-y-1.5">
              <Label className="text-xs font-bold text-sus-950">
                Resultado / Observações do Atendimento (ao marcar realizado, opcional):
              </Label>
              <textarea
                value={resultado}
                onChange={(e) => setResultado(e.target.value)}
                rows={3}
                placeholder="Descreva o resultado ou laudo emitido..."
                className="w-full rounded-xl border border-sus-900/15 p-2 text-xs outline-none focus:border-teal"
              />
            </div>

            <div className="flex flex-wrap gap-2 pt-2 border-t border-sus-900/10">
              <button
                type="button"
                onClick={() => acaoRecepcionar()}
                disabled={agindo || sel.status !== "agendado"}
                className="inline-flex min-h-[38px] items-center justify-center gap-1.5 rounded-xl bg-teal/15 px-3 py-1.5 text-xs font-bold text-teal hover:bg-teal/25 disabled:opacity-40 transition"
              >
                <UserCheck className="h-4 w-4" /> Recepcionar / Check-in
              </button>

              <button
                type="button"
                onClick={acaoEstornar}
                disabled={agindo || (sel.status !== "recepcionado" && !sel.recepcionado_em)}
                title={
                  sel.recepcionado_em
                    ? `Recepção registrada em ${String(sel.recepcionado_em).slice(0, 10).split("-").reverse().join("/")} — estornar volta o atendimento para agendado`
                    : "Disponível após recepcionar o paciente"
                }
                className="inline-flex min-h-[38px] items-center justify-center gap-1.5 rounded-xl bg-sus-900/10 px-3 py-1.5 text-xs font-bold text-sus-900 hover:bg-sus-900/15 disabled:opacity-40 transition"
              >
                <RotateCcw className="h-4 w-4" /> Estornar Recepção
              </button>

              <button
                type="button"
                onClick={() => acaoStatus("realizado")}
                disabled={agindo || (sel.status !== "agendado" && sel.status !== "recepcionado")}
                className="inline-flex min-h-[38px] items-center justify-center gap-1.5 rounded-xl bg-emerald-100 px-3 py-1.5 text-xs font-bold text-emerald-800 hover:bg-emerald-200 disabled:opacity-40 transition"
              >
                <CheckCircle2 className="h-4 w-4" /> Marcar Realizado
              </button>

              <button
                type="button"
                onClick={() => {
                  setJustificativaFalta("");
                  setConfirmandoFalta(true);
                }}
                disabled={agindo || (sel.status !== "agendado" && sel.status !== "recepcionado")}
                className="inline-flex min-h-[38px] items-center justify-center gap-1.5 rounded-xl bg-amber-100 px-3 py-1.5 text-xs font-bold text-amber-800 hover:bg-amber-200 disabled:opacity-40 transition"
              >
                <UserX className="h-4 w-4" /> Marcar como Faltou
              </button>

              {sel.status === "faltou" && (
                <button
                  type="button"
                  onClick={acaoDesfazerFalta}
                  disabled={agindo}
                  title={
                    sel.resultado
                      ? `Falta registrada: "${sel.resultado}". Desfazer volta o atendimento para agendado.`
                      : "Desfazer a falta lançada por engano e voltar para agendado"
                  }
                  className="inline-flex min-h-[38px] items-center justify-center gap-1.5 rounded-xl bg-sky-50 px-3 py-1.5 text-xs font-bold text-sky-800 hover:bg-sky-100 disabled:opacity-40 transition"
                >
                  <Undo2 className="h-4 w-4" /> Desfazer falta (voltar p/ agendado)
                </button>
              )}

              <button
                type="button"
                onClick={() => acaoStatus("desistiu")}
                disabled={agindo || (sel.status !== "agendado" && sel.status !== "recepcionado")}
                className="inline-flex min-h-[38px] items-center justify-center gap-1.5 rounded-xl bg-purple-100 px-3 py-1.5 text-xs font-bold text-purple-800 hover:bg-purple-200 disabled:opacity-40 transition"
              >
                <UserMinus className="h-4 w-4" /> Desistência
              </button>

              <button
                type="button"
                onClick={() => acaoStatus("cancelado")}
                disabled={agindo || (sel.status !== "agendado" && sel.status !== "recepcionado")}
                className="inline-flex min-h-[38px] items-center justify-center gap-1.5 rounded-xl bg-red-50 px-3 py-1.5 text-xs font-bold text-red-700 hover:bg-red-100 disabled:opacity-40 transition"
              >
                <XCircle className="h-4 w-4" /> Cancelar
              </button>

              <button
                type="button"
                onClick={() => acaoStatus("cancelado", undefined, true)}
                disabled={agindo || (sel.status !== "agendado" && sel.status !== "recepcionado")}
                title="Cancela o agendamento e devolve o pedido à fila de espera (aguardando), sem perder a solicitação"
                className="inline-flex min-h-[38px] items-center justify-center gap-1.5 rounded-xl bg-sky-50 px-3 py-1.5 text-xs font-bold text-sky-800 hover:bg-sky-100 disabled:opacity-40 transition"
              >
                <Undo2 className="h-4 w-4" /> Cancelar e devolver à fila
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL 2: CONFIRMAÇÃO DE DESFECHO EM LOTE (REALIZADO / FALTOU / DESISTÊNCIA) */}
      {/* ========================================================================= */}
      {modalLoteStatus && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-sus-950/40 p-4"
          {...loteStatusBackdrop}
        >
          <div
            className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl"
            onClick={(ev) => ev.stopPropagation()}
          >
            <div className="mb-3 flex items-start justify-between gap-2 border-b border-sus-900/10 pb-2.5">
              <h3 className="font-display text-base font-bold text-sus-950">
                {modalLoteStatus === "realizado"
                  ? `Marcar ${selMulti.length} paciente(s) como Realizado`
                  : modalLoteStatus === "faltou"
                    ? `Marcar ${selMulti.length} paciente(s) como Faltou`
                    : modalLoteStatus === "desistiu"
                      ? `Registrar Desistência para ${selMulti.length} paciente(s)`
                      : `Cancelar ${selMulti.length} agendamento(s)`}
              </h3>
              <button
                type="button"
                onClick={() => setModalLoteStatus(null)}
                className="rounded-lg p-1 text-ink/50 hover:bg-sand"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <p className="text-xs text-ink/70 mb-3">
              Confirma a alteração de status em lote para os <strong>{selMulti.length}</strong> pacientes selecionados?
            </p>

            {(modalLoteStatus === "realizado" || modalLoteStatus === "faltou") && (
              <div className="mb-4">
                <Label className="text-xs font-bold text-sus-950">
                  {modalLoteStatus === "faltou"
                    ? "Justificativa da falta (opcional, aplicada a todos):"
                    : "Resultado padrão (opcional):"}
                </Label>
                <textarea
                  value={resultadoLote}
                  onChange={(e) => setResultadoLote(e.target.value)}
                  placeholder={
                    modalLoteStatus === "faltou"
                      ? "Ex: Transporte não compareceu ao local de embarque..."
                      : "Ex: Exame realizado sem intercorrências..."
                  }
                  rows={2}
                  className="mt-1 w-full rounded-xl border border-sus-900/15 p-2 text-xs outline-none focus:border-teal"
                />
              </div>
            )}

            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setModalLoteStatus(null)} className="text-xs">
                Cancelar
              </Button>
              <Button
                onClick={() => executarStatusLote(modalLoteStatus)}
                disabled={salvandoLote}
                className="bg-teal text-white text-xs font-bold"
              >
                {salvandoLote ? "Salvando…" : "Confirmar Alteração em Lote"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL 2B: EDIÇÃO INDIVIDUAL DE DATA / HORÁRIO                              */}
      {/* ========================================================================= */}
      {editando && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-sus-950/40 p-4"
          {...edicaoBackdrop}
        >
          <div
            className="w-full max-w-lg rounded-2xl bg-white p-5 shadow-2xl"
            onClick={(ev) => ev.stopPropagation()}
          >
            <div className="mb-3 flex items-start justify-between gap-2 border-b border-sus-900/10 pb-2.5">
              <div>
                <p className="text-[11px] font-bold uppercase tracking-wide text-ink/50">
                  Editar agendamento
                </p>
                <h3 className="font-display text-base font-bold text-sus-950">
                  {editando.paciente_nome}
                </h3>
                <p className="text-xs text-ink/70">{editando.exame}</p>
              </div>
              <button
                type="button"
                onClick={() => setEditando(null)}
                className="rounded-lg p-1 text-ink/50 hover:bg-sand"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {erroEdicao && (
              <p className="mb-3 rounded-lg bg-red-50 p-2 text-xs font-semibold text-red-700">
                {erroEdicao}
              </p>
            )}

            <div className="grid grid-cols-2 gap-3">
              <div>
                <Label className="text-xs font-bold text-sus-950">Data do atendimento</Label>
                <Input
                  type="date"
                  value={editData}
                  onChange={(e) => setEditData(e.target.value)}
                  className="mt-1 text-xs"
                  required
                />
              </div>
              <div>
                <Label className="text-xs font-bold text-sus-950">Horário</Label>
                <Input
                  type="time"
                  value={editHora}
                  onChange={(e) => setEditHora(e.target.value)}
                  className="mt-1 text-xs"
                  required
                />
              </div>
            </div>

            <div className="mt-3">
              <Label className="text-xs font-bold text-sus-950">Unidade (PSF)</Label>
              <Select
                value={editUnidadeId}
                onChange={(e) => setEditUnidadeId(e.target.value)}
                className="mt-1 !h-10 text-xs font-medium text-sus-950"
              >
                <option value="">Manter unidade atual</option>
                {editUnidadeId &&
                  !unidades.some((u) => String(u.id) === editUnidadeId) && (
                    <option value={editUnidadeId}>
                      {editando.unidade_nome || "Unidade atual"}
                    </option>
                  )}
                {unidades.map((u) => (
                  <option key={u.id} value={String(u.id)}>
                    {u.nome}
                  </option>
                ))}
              </Select>
            </div>

            <div className="mt-3">
              <Label className="text-xs font-bold text-sus-950">Profissional executante</Label>
              <div className="mt-1">
                <Combobox
                  value={editMedicoId}
                  onChange={setEditMedicoId}
                  options={opcoesMedicosMarca}
                  placeholder={
                    editando.medico_nome
                      ? `Manter: ${editando.medico_nome}`
                      : "Selecionar profissional cadastrado…"
                  }
                  searchPlaceholder="Digite o nome, CRM, CBO ou especialidade…"
                  emptyText="Nenhum profissional cadastrado encontrado"
                  showAll={false}
                />
              </div>
              {!editMedicoId && editando.medico_nome && (
                <p className="mt-1 text-[11px] text-ink/55">
                  Profissional atual: <strong>{editando.medico_nome}</strong>
                </p>
              )}
            </div>

            <p className="mt-3 rounded-xl bg-sand/60 px-3 py-2 text-[11px] text-ink/65">
              Para alterar apenas o horário, não é necessário trocar unidade ou profissional.
              Ao mudar a data, a unidade e o profissional selecionados serão mantidos no agendamento.
            </p>

            <div className="mt-4 flex justify-end gap-2 border-t border-sus-900/10 pt-3">
              <Button variant="outline" onClick={() => setEditando(null)} className="text-xs">
                Cancelar
              </Button>
              <Button
                onClick={salvarEdicao}
                disabled={salvandoEdicao}
                className="bg-teal text-white text-xs font-bold"
              >
                {salvandoEdicao ? "Salvando…" : "Salvar alteração"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL 2C: ALTERAÇÃO DE HORÁRIO EM LOTE                                     */}
      {/* ========================================================================= */}
      {modalLoteHorario && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-sus-950/40 p-4"
          {...loteHorarioBackdrop}
        >
          <div
            className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl"
            onClick={(ev) => ev.stopPropagation()}
          >
            <div className="mb-3 flex items-start justify-between gap-2 border-b border-sus-900/10 pb-2.5">
              <h3 className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                <Clock className="h-5 w-5 text-teal" /> Alterar horário em lote
              </h3>
              <button
                type="button"
                onClick={() => setModalLoteHorario(false)}
                className="rounded-lg p-1 text-ink/50 hover:bg-sand"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {erroLoteHorario && (
              <p className="mb-3 rounded-lg bg-red-50 p-2 text-xs font-semibold text-red-700">
                {erroLoteHorario}
              </p>
            )}

            <p className="mb-3 text-xs text-ink/70">
              O novo horário será aplicado aos <strong>{selMulti.length}</strong> agendamento(s)
              selecionado(s). A data, o paciente e o procedimento não são alterados.
            </p>

            <div>
              <Label className="text-xs font-bold text-sus-950">Novo horário</Label>
              <Input
                type="time"
                value={loteHora}
                onChange={(e) => setLoteHora(e.target.value)}
                className="mt-1 text-xs"
                required
              />
            </div>

            <div className="mt-4 flex justify-end gap-2 border-t border-sus-900/10 pt-3">
              <Button
                variant="outline"
                onClick={() => setModalLoteHorario(false)}
                className="text-xs"
              >
                Cancelar
              </Button>
              <Button
                onClick={aplicarHorarioLote}
                disabled={salvandoLoteHorario}
                className="bg-teal text-white text-xs font-bold"
              >
                {salvandoLoteHorario ? "Salvando…" : "Aplicar horário"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL 3: AGENDAMENTO DIRETO DA FILA DE ESPERA                              */}
      {/* ========================================================================= */}
      {modalAgendarFila && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-sus-950/40 p-4"
          {...agendarFilaBackdrop}
        >
          <div
            className="w-full max-w-full sm:max-w-lg md:max-w-xl rounded-2xl bg-white p-6 shadow-2xl space-y-4 max-h-[90vh] overflow-y-auto"
            onClick={(ev) => ev.stopPropagation()}
          >
            <div className="flex items-start justify-between border-b border-sus-900/10 pb-3">
              <div>
                <h3 className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                  <Plus className="h-5 w-5 text-teal" /> Agendar Paciente da Fila de Espera
                </h3>
                <p className="text-xs text-ink/60">
                  Aloque um paciente aguardando na fila diretamente para uma vaga da agenda.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setModalAgendarFila(false)}
                className="rounded-lg p-1 text-ink/50 hover:bg-sand"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {erroModal && (
              <p className="rounded-lg bg-red-50 p-2 text-xs font-semibold text-red-700">{erroModal}</p>
            )}

            {/* Passo 1: Busca do Paciente na Fila */}
            <div>
              <Label className="text-xs font-bold text-sus-950">
                1. Buscar Paciente na Fila de Espera <span className="text-red-500">*</span>
              </Label>
              <div className="relative mt-1">
                <Search className="absolute left-3 top-2.5 h-4 w-4 text-ink/40" />
                <input
                  type="text"
                  value={buscaFila}
                  onChange={(e) => setBuscaFila(e.target.value)}
                  placeholder="Digite o nome do paciente aguardando na fila…"
                  className="w-full rounded-xl border border-sus-900/15 bg-white pl-9 pr-3 py-2 text-xs outline-none focus:border-teal"
                />
              </div>

              {buscandoFila && (
                <p className="mt-1 text-[11px] text-ink/50">Pesquisando na fila de espera…</p>
              )}

              {candidatosFila.length > 0 && !alvoFila && (
                <div className="mt-2 max-h-40 overflow-y-auto rounded-xl border border-sus-900/15 divide-y bg-white">
                  {candidatosFila.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => {
                        setAlvoFila(c);
                        setCandidatosFila([]);
                      }}
                      className="block w-full text-left p-2.5 hover:bg-teal/5 transition text-xs"
                    >
                      <p className="font-bold text-sus-950">{c.paciente_nome}</p>
                      <p className="text-[10px] text-ink/60">
                        {c.exame} · {c.tipo_fila} · Pedido em {fmtDia((c.data_pedido || "").slice(0, 10))}
                      </p>
                    </button>
                  ))}
                </div>
              )}

              {alvoFila && (
                <div className="mt-2 rounded-xl border border-teal/30 bg-teal/5 p-3 flex items-center justify-between text-xs">
                  <div>
                    <p className="font-bold text-sus-950">{alvoFila.paciente_nome}</p>
                    <p className="text-[11px] text-teal">
                      Procedimento: <strong>{alvoFila.exame}</strong>
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setAlvoFila(null)}
                    className="text-[11px] font-bold text-red-600 hover:underline"
                  >
                    Trocar paciente
                  </button>
                </div>
              )}
            </div>

            {/* Passo 2: Data e Horário */}
            <div className="grid grid-cols-2 gap-3">
              <div>
                <Label className="text-xs font-bold text-sus-950">Data do Atendimento</Label>
                <Input
                  type="date"
                  value={dataMarca}
                  onChange={(e) => setDataMarca(e.target.value)}
                  className="mt-1 text-xs"
                  required
                />
              </div>
              <div>
                <Label className="text-xs font-bold text-sus-950">Horário</Label>
                <Input
                  type="time"
                  value={horaMarca}
                  onChange={(e) => setHoraMarca(e.target.value)}
                  className="mt-1 text-xs"
                  required
                />
              </div>
            </div>

            {/* Passo 3: Unidade e Médico */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <Label className="text-xs font-bold text-sus-950">Unidade (PSF)</Label>
                <Select
                  value={unidadeIdMarca}
                  onChange={(e) => setUnidadeIdMarca(e.target.value)}
                  className="mt-1 !h-10 text-xs font-medium text-sus-950"
                  required
                >
                  <option value="">Selecione a unidade…</option>
                  {unidades.map((u) => (
                    <option key={u.id} value={String(u.id)}>
                      {u.nome}
                    </option>
                  ))}
                </Select>
              </div>

              <div>
                <Label className="text-xs font-bold text-sus-950">Profissional Executante *</Label>
                <div className="mt-1">
                  <Combobox
                    value={medicoIdMarca}
                    onChange={(val) => {
                      setMedicoIdMarca(val);
                      if (val) setMedicoNomeMarca("");
                    }}
                    options={opcoesMedicosMarca}
                    placeholder="Selecionar profissional cadastrado…"
                    searchPlaceholder="Digite o nome, CRM, CBO ou especialidade…"
                    emptyText="Nenhum profissional cadastrado encontrado"
                    showAll={false}
                  />
                </div>
                <Input
                  value={medicoNomeMarca}
                  onChange={(e) => {
                    setMedicoNomeMarca(e.target.value);
                    if (e.target.value.trim()) setMedicoIdMarca("");
                  }}
                  placeholder="Ou digite o nome do profissional executante (se não cadastrado)…"
                  className="mt-1.5 text-xs"
                  maxLength={150}
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-sus-900/10">
              <Button variant="outline" onClick={() => setModalAgendarFila(false)} className="text-xs">
                Cancelar
              </Button>
              <Button
                onClick={confirmarMarcacaoFila}
                disabled={salvandoMarca || !alvoFila}
                className="bg-teal text-white text-xs font-bold"
              >
                {salvandoMarca ? "Agendando…" : "Confirmar Agendamento"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {modalLeituraQR && (
        <ModalLeituraRapidaQR
          onClose={() => setModalLeituraQR(false)}
          onRecepcaoSucesso={() => carregar()}
        />
      )}

      {comprovanteExameId && (
        <ComprovanteExameModal
          exameId={comprovanteExameId}
          onClose={() => setComprovanteExameId(null)}
        />
      )}

      {/* Modal do Relatório de Procedimentos Realizados (envio ao prestador) */}
      {modalPrestador && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/60 p-4"
          {...prestadorBackdrop}
          role="dialog"
          aria-modal="true"
          aria-labelledby="prestador-modal-titulo"
        >
          <div
            className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-sus-900/10 bg-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 border-b border-sus-900/10 bg-sand/30 px-5 py-4">
              <div className="flex items-center gap-2.5">
                <div className="rounded-xl bg-teal/10 p-2 text-teal">
                  <FileSpreadsheet className="h-5 w-5" />
                </div>
                <div>
                  <h2
                    id="prestador-modal-titulo"
                    className="font-display text-base font-bold text-sus-950"
                  >
                    Procedimentos realizados — relatório para o prestador
                  </h2>
                  <p className="text-xs text-ink/60">
                    Quantidade de pessoas atendidas e total de procedimentos realizados no dia.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setModalPrestador(false)}
                className="rounded-lg p-1.5 text-ink/50 transition hover:bg-sand hover:text-sus-950"
                aria-label="Fechar"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto p-5">
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <Label>Dia dos procedimentos</Label>
                  <Input
                    type="date"
                    value={dataPrestador}
                    onChange={(e) => setDataPrestador(e.target.value)}
                  />
                </div>
                <label className="flex cursor-pointer items-start gap-2 rounded-xl border border-sus-900/10 bg-sand/30 p-3 text-xs text-ink/75 sm:mt-6">
                  <input
                    type="checkbox"
                    checked={incluirRecepcionadosPrestador}
                    onChange={(e) => setIncluirRecepcionadosPrestador(e.target.checked)}
                    className="mt-0.5 h-4 w-4 shrink-0 accent-teal"
                  />
                  <span>
                    <b className="block text-sus-950">Incluir pacientes recepcionados</b>
                    Considera também quem fez check-in na recepção e ainda não foi marcado como
                    realizado.
                  </span>
                </label>
              </div>

              {erroPrestador && (
                <p className="rounded-xl bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                  {erroPrestador}
                </p>
              )}

              {carregandoPrestador && !resumoPrestador ? (
                <p className="py-8 text-center text-xs text-ink/55">
                  Calculando procedimentos do dia…
                </p>
              ) : resumoPrestador ? (
                <>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                    <div className="rounded-xl border border-teal/25 bg-teal/5 p-3">
                      <p className="text-[10px] font-bold uppercase tracking-wide text-teal">
                        Pessoas atendidas
                      </p>
                      <p className="font-display text-2xl font-extrabold text-sus-950">
                        {resumoPrestador.total_pessoas}
                      </p>
                    </div>
                    <div className="rounded-xl border border-sus-900/10 bg-sand/40 p-3">
                      <p className="text-[10px] font-bold uppercase tracking-wide text-ink/60">
                        Total de procedimentos
                      </p>
                      <p className="font-display text-2xl font-extrabold text-sus-950">
                        {resumoPrestador.total_procedimentos}
                      </p>
                    </div>
                    <div className="rounded-xl border border-sus-900/10 bg-white p-3">
                      <p className="text-[10px] font-bold uppercase tracking-wide text-ink/60">
                        Atendimentos no dia
                      </p>
                      <p className="font-display text-2xl font-extrabold text-sus-950">
                        {resumoPrestador.total_atendimentos}
                      </p>
                    </div>
                  </div>

                  <p className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">
                    Procedimentos de ambos os lados (ex.: raio X de ambos os braços, bilaterais)
                    contam como 2 procedimentos para 1 pessoa.
                  </p>

                  <div className="overflow-hidden rounded-xl border border-sus-900/10">
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead>
                          <tr className="border-b border-sus-900/10 bg-sand/60 text-[10px] uppercase tracking-wide text-sus-900/70">
                            <th className="px-3 py-2.5">Procedimento</th>
                            <th className="px-3 py-2.5">Código</th>
                            <th className="px-3 py-2.5 text-right">Pessoas</th>
                            <th className="px-3 py-2.5 text-right">Total proc.</th>
                            <th className="px-3 py-2.5">Observações</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-sus-900/5">
                          {resumoPrestador.procedimentos.map((p) => (
                            <tr key={`${p.procedimento}-${p.codigo}`}>
                              <td className="px-3 py-2.5 font-semibold text-sus-950">
                                {p.procedimento}
                              </td>
                              <td className="px-3 py-2.5 font-mono text-[11px] text-ink/60">
                                {p.codigo || "—"}
                              </td>
                              <td className="px-3 py-2.5 text-right font-bold text-sus-950">
                                {p.pessoas}
                              </td>
                              <td className="px-3 py-2.5 text-right font-bold text-teal">
                                {p.total_procedimentos}
                              </td>
                              <td className="px-3 py-2.5 text-[11px] text-ink/60">
                                {p.observacoes || "—"}
                              </td>
                            </tr>
                          ))}
                          {resumoPrestador.procedimentos.length === 0 && (
                            <tr>
                              <td colSpan={5} className="px-3 py-8 text-center text-ink/50">
                                Nenhum procedimento realizado neste dia.
                              </td>
                            </tr>
                          )}
                        </tbody>
                        <tfoot>
                          <tr className="border-t border-sus-900/10 bg-sand/40 font-bold text-sus-950">
                            <td className="px-3 py-2.5" colSpan={2}>
                              TOTAL GERAL
                            </td>
                            <td className="px-3 py-2.5 text-right">
                              {resumoPrestador.total_pessoas}
                            </td>
                            <td className="px-3 py-2.5 text-right text-teal">
                              {resumoPrestador.total_procedimentos}
                            </td>
                            <td className="px-3 py-2.5" />
                          </tr>
                        </tfoot>
                      </table>
                    </div>
                  </div>
                </>
              ) : null}
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-sus-900/10 bg-sand/30 px-5 py-3">
              <Button
                type="button"
                variant="outline"
                onClick={() => setModalPrestador(false)}
                className="text-xs"
              >
                Fechar
              </Button>
              {dataPrestador && (
                <ExportarExcel
                  url="/api/tfd/agenda/procedimentos-realizados/exportar"
                  params={{
                    dia: dataPrestador,
                    incluir_recepcionados: incluirRecepcionadosPrestador,
                  }}
                  arquivo={`procedimentos_realizados_${dataPrestador}`}
                  rotulo="Exportar Excel"
                  className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-xs font-bold text-sus-900 hover:bg-sand disabled:opacity-50"
                />
              )}
            </div>
          </div>
        </div>
      )}

      {/* Modal de Pacientes do Dia (ao clicar em um dia na visão Mensal) */}
      {diaDialogo && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          {...diaDialogoBackdrop}
        >
          <div
            className="w-full max-w-3xl max-h-[85vh] flex flex-col rounded-2xl bg-white shadow-2xl border border-sus-900/10 overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-sus-900/10 bg-sand/40 px-5 py-3.5">
              <div>
                <h2 className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                  <CalendarDays className="h-4 w-4 text-teal" />
                  Atendimentos de {fmtDia(diaDialogo)}
                </h2>
                <p className="text-[11px] text-ink/60">
                  {(porDia.get(diaDialogo) ?? []).length} paciente(s) encontrado(s) para esta data
                </p>
              </div>
              <button
                type="button"
                onClick={() => setDiaDialogo(null)}
                className="rounded-lg p-1.5 text-ink/50 hover:bg-sus-900/10 hover:text-sus-950 transition"
                aria-label="Fechar"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-4 space-y-2.5">
              {(porDia.get(diaDialogo) ?? []).length === 0 ? (
                <p className="py-10 text-center text-xs text-ink/55">
                  Nenhum paciente agendado neste dia para os filtros atuais.
                </p>
              ) : (
                (porDia.get(diaDialogo) ?? []).map((it) => (
                  <div
                    key={it.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-sus-900/10 bg-white p-3 hover:border-teal/40 transition"
                  >
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-xs font-bold text-sus-900">
                          {it.hora_agendada || "--:--"}
                        </span>
                        <span className="font-bold text-sm text-sus-950">
                          {it.paciente_nome}
                        </span>
                        <span className="rounded bg-sus-900/10 px-1.5 py-0.5 text-[10px] font-mono font-bold text-sus-900">
                          {it.numero_pedido || it.codigo_curto || `EX-${String(it.id).padStart(6, "0")}`}
                        </span>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${
                            COR_STATUS[it.status] || "bg-gray-100 text-gray-800"
                          }`}
                        >
                          {ROTULO_STATUS[it.status] || it.status}
                        </span>
                      </div>
                      <p className="text-xs font-semibold text-ink/75">
                        {it.exame}
                        {it.tipo_fila ? ` · ${it.tipo_fila}` : ""}
                      </p>
                      <p className="text-[11px] text-ink/55">
                        {it.unidade_nome || it.destino || "—"} · {it.medico_nome || "—"}
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                      <button
                        type="button"
                        onClick={() => setComprovanteExameId(it.id)}
                        className="rounded-lg p-1.5 text-teal hover:bg-teal/10 transition"
                        title="Comprovante Unificado / QR Code"
                      >
                        <Printer className="h-4 w-4" />
                      </button>
                      <BotaoWhatsApp exameId={it.id} exame={it} tipo="agendamento" variante="compacto" />
                      <button
                        type="button"
                        onClick={() => {
                          setDiaDialogo(null);
                          abrirEdicao(it);
                        }}
                        className="rounded-lg p-1.5 text-sus-900 hover:bg-sus-900/10 transition"
                        title="Editar data e horário do agendamento"
                      >
                        <Pencil className="h-4 w-4" />
                      </button>
                      <Button
                        variant="outline"
                        onClick={() => {
                          setDiaDialogo(null);
                          abrirAcao(it);
                        }}
                        className="!px-2.5 !py-1 text-xs"
                      >
                        Opções…
                      </Button>
                    </div>
                  </div>
                ))
              )}
            </div>

            <div className="flex items-center justify-end gap-2 border-t border-sus-900/10 bg-sand/30 px-5 py-3">
              <Button variant="outline" onClick={() => setDiaDialogo(null)} className="text-xs">
                Fechar
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: CONFIRMAR FALTA (individual) — com justificativa opcional */}
      {confirmandoFalta && sel && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-sus-950/40 p-4"
          {...faltaBackdrop}
        >
          <div
            className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl"
            onClick={(ev) => ev.stopPropagation()}
          >
            <div className="mb-3 flex items-start justify-between gap-2 border-b border-sus-900/10 pb-2.5">
              <h3 className="font-display text-base font-bold text-sus-950 flex items-center gap-1.5">
                <UserX className="h-4 w-4 text-amber-600" /> Marcar como faltou
              </h3>
              <button
                type="button"
                onClick={() => setConfirmandoFalta(false)}
                className="rounded-lg p-1 text-ink/50 hover:bg-sand"
                aria-label="Fechar"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <p className="text-xs text-ink/70 mb-3">
              Confirma que <strong>{sel.paciente_nome}</strong> faltou
              {sel.exame ? <> — <strong>{sel.exame}</strong></> : ""}?
              Se foi erro, dá para desfazer depois (volta para agendado).
            </p>

            <div className="mb-4">
              <Label className="text-xs font-bold text-sus-950">
                Justificativa da falta (opcional):
              </Label>
              <textarea
                value={justificativaFalta}
                onChange={(e) => setJustificativaFalta(e.target.value)}
                placeholder="Ex: Transporte não compareceu, paciente avisou que está enfermo, houve atraso na outra consulta..."
                rows={3}
                autoFocus
                className="mt-1 w-full rounded-xl border border-sus-900/15 p-2 text-xs outline-none focus:border-teal"
              />
            </div>

            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setConfirmandoFalta(false)} className="text-xs">
                Voltar
              </Button>
              <Button
                onClick={() => {
                  setConfirmandoFalta(false);
                  void acaoStatus("faltou", undefined, false, justificativaFalta);
                }}
                disabled={agindo}
                className="bg-amber-600 text-white text-xs font-bold hover:bg-amber-700"
              >
                {agindo ? "Salvando…" : "Confirmar falta"}
              </Button>
            </div>
          </div>
        </div>
      )}

      <JustificativaCancelamentoModal
        aberto={!!cancelamentoJust}
        onClose={() => setCancelamentoJust(null)}
        onConfirm={confirmarJustificativaCancelamento}
        titulo={
          cancelamentoJust?.devolverFila
            ? cancelamentoJust?.tipo === "lote"
              ? "Cancelar e devolver à fila"
              : "Cancelar e devolver à fila"
            : cancelamentoJust?.tipo === "lote"
              ? "Cancelar agendamentos selecionados"
              : "Cancelar agendamento"
        }
        pacienteNome={
          cancelamentoJust?.tipo === "individual" ? sel?.paciente_nome : undefined
        }
        identificacao={
          cancelamentoJust?.tipo === "individual"
            ? sel
              ? `${sel.codigo_curto || `#${sel.id}`} · ${sel.exame}`
              : undefined
            : `${selMulti.length} agendamento(s) selecionado(s)`
        }
        textoConfirmar={
          cancelamentoJust?.devolverFila ? "Cancelar e devolver à fila" : "Cancelar agendamento"
        }
        processando={cancelandoJust}
      />
    </div>
  );
}
