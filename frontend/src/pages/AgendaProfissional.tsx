import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CalendarCheck,
  CalendarDays,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  Clock,
  Layers,
  ListOrdered,
  Plus,
  RefreshCw,
  Search,
  Settings,
  Stethoscope,
  Trash2,
  UserCheck,
  X,
  XCircle,
} from "lucide-react";
import api, {
  alterarStatusAgendamentoProfissional,
  criarAgendaProfissional,
  excluirAgendaProfissional,
  fetchMedicos,
  fetchUnidadesSaude,
  horariosAgendaProfissional,
  listarAgendasProfissionais,
  listarAgendamentosProfissionais,
  marcarAgendamentoProfissional,
  msgErro,
  recepcionarAgendamentoProfissional,
  type AgendaProfissionalConfig,
  type AgendamentoProfissional,
  type HorarioAgenda,
  type Medico,
  type Paciente,
  type ProcedimentoSigtapItem,
  type UnidadeSaude,
} from "../services/api";
import { useAuth } from "../hooks/useAuth";
import { useConfirm } from "../components/ConfirmDialog";
import Modal from "../components/ui/Modal";
import BuscaPacienteAutocomplete from "../components/BuscaPacienteAutocomplete";
import AgendaProfissionalCalendario, {
  hojeISO,
  somaDias,
  type VisaoCalendario,
} from "../components/AgendaProfissionalCalendario";
import { Button, Card, Input, Label, Select } from "../components/ui/primitives";

type FormatoTela = "lista" | "calendario" | "config";

const DIAS_SEMANA = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"];

const COR_STATUS: Record<string, string> = {
  agendado: "bg-blue-100 text-blue-800 border-blue-200",
  recepcionado: "bg-teal/15 text-teal border-teal/30",
  realizado: "bg-emerald-100 text-emerald-800 border-emerald-300",
  faltou: "bg-amber-100 text-amber-800 border-amber-300",
  cancelado: "bg-red-100 text-red-700 border-red-200",
};

const ROTULO_STATUS: Record<string, string> = {
  agendado: "Agendado",
  recepcionado: "Recepcionado",
  realizado: "Realizado",
  faltou: "Faltou",
  cancelado: "Cancelado",
};

function fmtData(iso?: string): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-");
  return y && m && d ? `${d}/${m}/${y}` : iso;
}

async function buscarProcedimentosPorCbo(
  termo: string,
  cbo?: string,
  medicoId?: number | string,
): Promise<ProcedimentoSigtapItem[]> {
  const { data } = await api.get<ProcedimentoSigtapItem[]>(
    "/api/v1/producoes-ambulatoriais/procedimentos-sigtap",
    {
      params: {
        termo,
        cbo: cbo?.trim() || undefined,
        medico_id: medicoId ? Number(medicoId) : undefined,
        limit: 30,
      },
    },
  );
  return data;
}

export default function AgendaProfissional() {
  const { user } = useAuth();
  const { confirmar } = useConfirm();

  const profissionalVinculadoId = user?.medico_id ? String(user.medico_id) : "";
  const isProfissionalLogado = Boolean(profissionalVinculadoId);

  // Modo de exibição: Lista vs Calendário vs Configurações
  const [formato, setFormato] = useState<FormatoTela>("calendario");
  const [visao, setVisao] = useState<VisaoCalendario>("semana");
  const [qtdDias, setQtdDias] = useState<number>(5);
  const [dia, setDia] = useState(hojeISO());
  const [dataInicio, setDataInicio] = useState(hojeISO());
  const [dataFim, setDataFim] = useState(hojeISO());

  // Auxiliares e Filtros
  const [medicos, setMedicos] = useState<Medico[]>([]);
  const [unidades, setUnidades] = useState<UnidadeSaude[]>([]);
  const [medicoId, setMedicoId] = useState<string>(profissionalVinculadoId);
  const [unidadeFiltro, setUnidadeFiltro] = useState<string>(
    user?.unidade_saude_id ? String(user.unidade_saude_id) : "",
  );
  const [statusFiltro, setStatusFiltro] = useState<string>("");
  const [buscaTexto, setBuscaTexto] = useState<string>("");

  // Dados carregados
  const [agendas, setAgendas] = useState<AgendaProfissionalConfig[]>([]);
  const [agendamentosBrutos, setAgendamentosBrutos] = useState<AgendamentoProfissional[]>([]);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");

  // Seleção múltipla em lista e Lote
  const [selMulti, setSelMulti] = useState<number[]>([]);
  const [modalLote, setModalLote] = useState(false);
  const [loteProcCodigo, setLoteProcCodigo] = useState("");
  const [loteCidCodigo, setLoteCidCodigo] = useState("");
  const [loteQuantidade, setLoteQuantidade] = useState("1");
  const [loteObs, setLoteObs] = useState("");
  const [salvandoLote, setSalvandoLote] = useState(false);
  const [erroLote, setErroLote] = useState("");

  // Modal de Ação Rápida Individual (ao clicar no calendário ou detalhes)
  const [agendamentoSel, setAgendamentoSel] = useState<AgendamentoProfissional | null>(null);
  const [recepcionandoId, setRecepcionandoId] = useState<number | null>(null);

  // Modal Configurar Agenda
  const [modalAgenda, setModalAgenda] = useState(false);
  const [agMedico, setAgMedico] = useState("");
  const [agUnidade, setAgUnidade] = useState("");
  const [agDia, setAgDia] = useState("0");
  const [agInicio, setAgInicio] = useState("08:00");
  const [agFim, setAgFim] = useState("12:00");
  const [agDuracao, setAgDuracao] = useState("30");
  const [agCbo, setAgCbo] = useState("");
  const [agProc, setAgProc] = useState<ProcedimentoSigtapItem | null>(null);
  const [buscaAgProc, setBuscaAgProc] = useState("");
  const [sugestoesAgProc, setSugestoesAgProc] = useState<ProcedimentoSigtapItem[]>([]);
  const [erroAgProc, setErroAgProc] = useState("");
  const [erroModalAgenda, setErroModalAgenda] = useState("");
  const [salvandoAgenda, setSalvandoAgenda] = useState(false);

  // Modal Marcar Consulta
  const [modalMarcar, setModalMarcar] = useState(false);
  const [agendasModal, setAgendasModal] = useState<AgendaProfissionalConfig[]>([]);
  const [marcMedico, setMarcMedico] = useState("");
  const [marcUnidade, setMarcUnidade] = useState("");
  const [marcData, setMarcData] = useState(hojeISO());
  const [marcCbo, setMarcCbo] = useState("");
  const [horarios, setHorarios] = useState<HorarioAgenda[]>([]);
  const [horaSel, setHoraSel] = useState("");
  const [pacienteSel, setPacienteSel] = useState<Paciente | null>(null);
  const [pacienteId, setPacienteId] = useState("");
  const [procMarc, setProcMarc] = useState<ProcedimentoSigtapItem | null>(null);
  const [buscaProcMarc, setBuscaProcMarc] = useState("");
  const [sugestoesProcMarc, setSugestoesProcMarc] = useState<ProcedimentoSigtapItem[]>([]);
  const [erroProcMarc, setErroProcMarc] = useState("");
  const [cid10, setCid10] = useState("");
  const [servicoCodigo, setServicoCodigo] = useState("");
  const [classificacaoCodigo, setClassificacaoCodigo] = useState("");
  const [obsMarc, setObsMarc] = useState("");
  const [erroModalMarcar, setErroModalMarcar] = useState("");
  const [salvandoMarc, setSalvandoMarc] = useState(false);

  const profissionalLogadoObj = useMemo(
    () => medicos.find((m) => String(m.id) === profissionalVinculadoId) ?? null,
    [medicos, profissionalVinculadoId],
  );

  // Sincroniza usuário vinculado caso `user` carregue depois
  useEffect(() => {
    if (user?.medico_id) {
      setMedicoId(String(user.medico_id));
    }
    if (user?.unidade_saude_id && !unidadeFiltro) {
      setUnidadeFiltro(String(user.unidade_saude_id));
    }
  }, [user, unidadeFiltro]);

  useEffect(() => {
    Promise.all([fetchMedicos({ somente_ativos: true }), fetchUnidadesSaude({ somente_ativas: true })])
      .then(([m, u]) => {
        setMedicos(m);
        setUnidades(u);
      })
      .catch(() => {});
  }, []);

  // Dias visíveis no calendário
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

  const periodoBusca = useMemo(() => {
    if (formato === "lista") {
      const ini = dataInicio || hojeISO();
      const fim = dataFim && dataFim >= ini ? dataFim : ini;
      return { de: ini, ate: fim };
    }
    return {
      de: semanaPills[0] || dia,
      ate: semanaPills[semanaPills.length - 1] || dia,
    };
  }, [formato, dataInicio, dataFim, semanaPills, dia]);

  const carregar = useCallback(async () => {
    setCarregando(true);
    setErro("");
    try {
      const medParam = medicoId ? Number(medicoId) : undefined;
      const unidParam = unidadeFiltro ? Number(unidadeFiltro) : undefined;
      const [ags, lista] = await Promise.all([
        listarAgendasProfissionais({
          medico_id: medParam,
          unidade_saude_id: unidParam,
        }),
        listarAgendamentosProfissionais({
          data_de: periodoBusca.de,
          data_ate: periodoBusca.ate,
          medico_id: medParam,
          unidade_saude_id: unidParam,
        }),
      ]);
      setAgendas(ags);
      setAgendamentosBrutos(lista);
      setSelMulti((prev) =>
        prev.filter((id) => lista.some((a) => a.id === id && a.status === "agendado" && !a.producao_id)),
      );
    } catch (e) {
      setErro(msgErro(e, "Falha ao carregar agenda do profissional."));
    } finally {
      setCarregando(false);
    }
  }, [periodoBusca.de, periodoBusca.ate, medicoId, unidadeFiltro]);

  useEffect(() => {
    carregar();
  }, [carregar]);

  // Lista filtrada localmente por status e busca textual
  const agendamentosFiltrados = useMemo(() => {
    const q = buscaTexto.trim().toLowerCase();
    return agendamentosBrutos.filter((a) => {
      if (statusFiltro && a.status !== statusFiltro) return false;
      if (q) {
        const alvo = `${a.paciente_nome || ""} ${a.paciente_cpf || ""} ${a.paciente_cns || ""} ${a.procedimento_codigo || ""} ${a.procedimento_nome || ""} ${a.medico_nome || ""}`.toLowerCase();
        if (!alvo.includes(q)) return false;
      }
      return true;
    });
  }, [agendamentosBrutos, statusFiltro, buscaTexto]);

  const elegiveisLote = useMemo(
    () => agendamentosFiltrados.filter((a) => a.status === "agendado" && !a.producao_id),
    [agendamentosFiltrados],
  );

  // Atualiza CBO automaticamente quando o profissional da agenda muda
  useEffect(() => {
    if (!agMedico) return;
    const med = medicos.find((m) => String(m.id) === String(agMedico));
    if (med?.cbo_codigo) {
      setAgCbo(med.cbo_codigo);
    }
    setAgProc(null);
    setBuscaAgProc("");
    setSugestoesAgProc([]);
  }, [agMedico, medicos]);

  // Busca de procedimentos SIGTAP na configuração de agenda (restrita por CBO)
  useEffect(() => {
    if (!buscaAgProc.trim() || buscaAgProc.trim().length < 2) {
      setSugestoesAgProc([]);
      setErroAgProc("");
      return;
    }
    if (!agCbo.trim() && !agMedico) {
      setSugestoesAgProc([]);
      setErroAgProc("Selecione o profissional ou informe o CBO para buscar procedimentos permitidos.");
      return;
    }
    const t = setTimeout(() => {
      setErroAgProc("");
      buscarProcedimentosPorCbo(buscaAgProc.trim(), agCbo, agMedico)
        .then(setSugestoesAgProc)
        .catch((err) => {
          setSugestoesAgProc([]);
          setErroAgProc(msgErro(err, "Erro ao buscar procedimentos SIGTAP para este CBO."));
        });
    }, 250);
    return () => clearTimeout(t);
  }, [buscaAgProc, agCbo, agMedico]);

  // Atualiza CBO automaticamente quando o profissional da marcação muda
  useEffect(() => {
    if (!marcMedico) {
      setMarcCbo("");
      return;
    }
    const med = medicos.find((m) => String(m.id) === String(marcMedico));
    setMarcCbo(med?.cbo_codigo || "");
    setProcMarc(null);
    setBuscaProcMarc("");
    setSugestoesProcMarc([]);
    setErroProcMarc("");
  }, [marcMedico, medicos]);

  const agendasDoDia = useMemo(() => {
    if (!marcMedico) return [];
    const semana = new Date(`${marcData}T12:00:00`).getDay();
    const diaSemana = (semana + 6) % 7;
    return agendasModal.filter(
      (a) =>
        String(a.medico_id) === String(marcMedico) &&
        (!marcUnidade || String(a.unidade_saude_id) === String(marcUnidade)) &&
        a.dia_semana === diaSemana &&
        a.ativo,
    );
  }, [agendasModal, marcMedico, marcData, marcUnidade]);

  const cboEfetivoMarc = useMemo(() => {
    const agendaAtual = agendasDoDia.find((a) => a.hora_inicio <= horaSel && a.hora_fim > horaSel) || agendasDoDia[0];
    return agendaAtual?.cbo_codigo || marcCbo;
  }, [agendasDoDia, horaSel, marcCbo]);

  // Busca de procedimentos SIGTAP na marcação (restrita estritamente por CBO)
  useEffect(() => {
    if (!buscaProcMarc.trim() || buscaProcMarc.trim().length < 2) {
      setSugestoesProcMarc([]);
      setErroProcMarc("");
      return;
    }
    if (!cboEfetivoMarc.trim() && !marcMedico) {
      setSugestoesProcMarc([]);
      setErroProcMarc("Selecione um profissional com CBO cadastrado para listar os procedimentos permitidos.");
      return;
    }
    const t = setTimeout(() => {
      setErroProcMarc("");
      buscarProcedimentosPorCbo(buscaProcMarc.trim(), cboEfetivoMarc, marcMedico)
        .then(setSugestoesProcMarc)
        .catch((err) => {
          setSugestoesProcMarc([]);
          setErroProcMarc(msgErro(err, "Procedimento não permitido para o CBO do profissional."));
        });
    }, 250);
    return () => clearTimeout(t);
  }, [buscaProcMarc, cboEfetivoMarc, marcMedico]);

  // Carrega agendas e horários livres no modal de marcação
  useEffect(() => {
    if (!modalMarcar || !marcMedico) {
      setAgendasModal([]);
      setHorarios([]);
      return;
    }
    listarAgendasProfissionais({
      medico_id: Number(marcMedico),
      unidade_saude_id: marcUnidade ? Number(marcUnidade) : undefined,
      somente_ativas: true,
    })
      .then(setAgendasModal)
      .catch(() => setAgendasModal([]));

    horariosAgendaProfissional(
      Number(marcMedico),
      marcData,
      marcUnidade ? Number(marcUnidade) : undefined,
    )
      .then((h) => {
        setHorarios(h);
        setHoraSel((prev) => (h.some((x) => x.hora === prev) ? prev : h[0]?.hora || ""));
      })
      .catch(() => {
        setHorarios([]);
        setHoraSel("");
      });
  }, [modalMarcar, marcMedico, marcData, marcUnidade]);

  function abrirNovaAgenda() {
    const medPadrao = profissionalVinculadoId || medicoId || (medicos[0]?.id ? String(medicos[0].id) : "");
    const medObj = medicos.find((m) => String(m.id) === medPadrao);
    setAgMedico(medPadrao);
    setAgUnidade(
      unidadeFiltro ||
        (user?.unidade_saude_id ? String(user.unidade_saude_id) : "") ||
        (unidades[0]?.id ? String(unidades[0].id) : ""),
    );
    setAgDia("0");
    setAgInicio("08:00");
    setAgFim("12:00");
    setAgDuracao("30");
    setAgCbo(medObj?.cbo_codigo || "");
    setAgProc(null);
    setBuscaAgProc("");
    setSugestoesAgProc([]);
    setErroAgProc("");
    setErroModalAgenda("");
    setModalAgenda(true);
  }

  async function salvarAgenda() {
    if (!agMedico || !agUnidade) {
      setErroModalAgenda("Selecione profissional e unidade.");
      return;
    }
    if (agFim <= agInicio) {
      setErroModalAgenda("Horário final deve ser maior que o inicial.");
      return;
    }
    setSalvandoAgenda(true);
    setErroModalAgenda("");
    try {
      await criarAgendaProfissional({
        medico_id: Number(agMedico),
        unidade_saude_id: Number(agUnidade),
        dia_semana: Number(agDia),
        hora_inicio: agInicio,
        hora_fim: agFim,
        duracao_minutos: Number(agDuracao) || 30,
        procedimento_id: agProc?.id ?? null,
        cbo_codigo: agCbo.trim(),
        ativo: true,
        observacoes: "",
      });
      setModalAgenda(false);
      setOk("Agenda configurada com sucesso.");
      await carregar();
    } catch (e) {
      setErroModalAgenda(msgErro(e, "Falha ao criar agenda."));
    } finally {
      setSalvandoAgenda(false);
    }
  }

  async function removerAgenda(a: AgendaProfissionalConfig) {
    const okConf = await confirmar({
      titulo: "Desativar agenda?",
      descricao: `Desativar a agenda de ${a.medico_nome || "profissional"} (${DIAS_SEMANA[a.dia_semana]} ${a.hora_inicio}-${a.hora_fim})?`,
      textoConfirmar: "Desativar",
      variante: "danger",
    });
    if (!okConf) return;
    try {
      await excluirAgendaProfissional(a.id);
      setOk("Agenda desativada.");
      await carregar();
    } catch (e) {
      setErro(msgErro(e, "Falha ao desativar agenda."));
    }
  }

  function abrirMarcacao(dataInicial?: string) {
    const med = profissionalVinculadoId || medicoId || (medicos[0]?.id ? String(medicos[0].id) : "");
    const medObj = medicos.find((m) => String(m.id) === med);
    const dataAlvo = dataInicial && dataInicial >= hojeISO() ? dataInicial : hojeISO();
    setMarcMedico(med);
    setMarcUnidade(
      unidadeFiltro ||
        (user?.unidade_saude_id ? String(user.unidade_saude_id) : "") ||
        (unidades[0]?.id ? String(unidades[0].id) : ""),
    );
    setMarcData(dataAlvo);
    setMarcCbo(medObj?.cbo_codigo || "");
    setHoraSel("");
    setPacienteSel(null);
    setPacienteId("");
    setProcMarc(null);
    setBuscaProcMarc("");
    setSugestoesProcMarc([]);
    setErroProcMarc("");
    setCid10("");
    setServicoCodigo("");
    setClassificacaoCodigo("");
    setObsMarc("");
    setErroModalMarcar("");
    setModalMarcar(true);
  }

  async function salvarMarcacao() {
    if (!marcMedico || !marcUnidade || !pacienteId || !marcData || !horaSel) {
      setErroModalMarcar("Profissional, unidade, paciente, data e horário são obrigatórios.");
      return;
    }
    const procPadraoAgenda = agendasDoDia.find((a) => a.procedimento_id)?.procedimento_id;
    const procIdFinal = procMarc?.id ?? procPadraoAgenda ?? null;
    if (!procIdFinal) {
      setErroModalMarcar("Selecione um procedimento SIGTAP permitido para o CBO do profissional.");
      return;
    }
    const agenda =
      agendasDoDia.find((a) => a.hora_inicio <= horaSel && a.hora_fim > horaSel) || agendasDoDia[0];

    setSalvandoMarc(true);
    setErroModalMarcar("");
    try {
      await marcarAgendamentoProfissional({
        agenda_id: agenda?.id ?? null,
        medico_id: Number(marcMedico),
        unidade_saude_id: Number(marcUnidade),
        paciente_id: Number(pacienteId),
        data: marcData,
        hora: horaSel,
        procedimento_id: procIdFinal,
        cbo_codigo: cboEfetivoMarc,
        cid10: cid10.trim(),
        servico_codigo: servicoCodigo.trim(),
        classificacao_codigo: classificacaoCodigo.trim(),
        observacoes: obsMarc.trim(),
      });
      setModalMarcar(false);
      setOk("Atendimento agendado com sucesso.");
      setDia(marcData);
      if (formato === "lista" && (marcData < dataInicio || marcData > dataFim)) {
        setDataInicio(marcData);
        setDataFim(marcData);
      }
      await carregar();
    } catch (e) {
      setErroModalMarcar(msgErro(e, "Falha ao agendar atendimento."));
    } finally {
      setSalvandoMarc(false);
    }
  }

  async function recepcionar(a: AgendamentoProfissional) {
    setRecepcionandoId(a.id);
    setErro("");
    setOk("");
    try {
      const r = await recepcionarAgendamentoProfissional(a.id);
      setOk(
        r.ja_faturado
          ? `Atendimento de ${a.paciente_nome} já estava faturado (BPA #${r.producao_id}).`
          : `Paciente ${a.paciente_nome} recepcionado e BPA lançado automaticamente (produção #${r.producao_id}).`,
      );
      setAgendamentoSel(null);
      await carregar();
    } catch (e) {
      setErro(msgErro(e, "Falha ao recepcionar e faturar o atendimento."));
    } finally {
      setRecepcionandoId(null);
    }
  }

  async function mudarStatus(a: AgendamentoProfissional, status: "faltou" | "cancelado") {
    const okConf = await confirmar({
      titulo: status === "faltou" ? "Registrar falta?" : "Cancelar atendimento?",
      descricao: `Marcar o agendamento de ${a.paciente_nome} como ${status === "faltou" ? "Faltou" : "Cancelado"}?`,
      textoConfirmar: status === "faltou" ? "Registrar Falta" : "Cancelar Atendimento",
      variante: status === "faltou" ? "warning" : "danger",
    });
    if (!okConf) return;
    try {
      await alterarStatusAgendamentoProfissional(a.id, status);
      setOk(`Status de ${a.paciente_nome} atualizado para ${ROTULO_STATUS[status]}.`);
      setAgendamentoSel(null);
      await carregar();
    } catch (e) {
      setErro(msgErro(e, "Falha ao atualizar status."));
    }
  }

  function toggleSel(id: number) {
    setSelMulti((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  function toggleTodosElegiveis() {
    if (selMulti.length === elegiveisLote.length && elegiveisLote.length > 0) {
      setSelMulti([]);
    } else {
      setSelMulti(elegiveisLote.map((a) => a.id));
    }
  }

  function abrirModalLote() {
    setLoteProcCodigo("");
    setLoteCidCodigo("");
    setLoteQuantidade("1");
    setLoteObs("");
    setErroLote("");
    setModalLote(true);
  }

  async function confirmarRecepcaoLote() {
    if (selMulti.length === 0) return;
    setSalvandoLote(true);
    setErroLote("");
    try {
      const payload: {
        agendamento_ids: number[];
        procedimento_codigo?: string;
        cid_codigo?: string;
        quantidade?: number;
        observacoes?: string;
      } = {
        agendamento_ids: selMulti,
      };
      if (loteProcCodigo.trim()) payload.procedimento_codigo = loteProcCodigo.trim();
      if (loteCidCodigo.trim()) payload.cid_codigo = loteCidCodigo.trim().toUpperCase();
      const qtd = Number(loteQuantidade);
      if (qtd > 0) payload.quantidade = qtd;
      if (loteObs.trim()) payload.observacoes = loteObs.trim();

      try {
        const resp = await api.post<{
          ok?: boolean;
          total_processados?: number;
          total_recepcionados?: number;
          processados?: number;
          atualizados?: number;
          total?: number;
        }>("/api/v1/producoes-ambulatoriais/agendamentos-profissionais/recepcionar-lote", payload);
        const totalProc =
          resp.data?.total_recepcionados ??
          resp.data?.total_processados ??
          resp.data?.processados ??
          resp.data?.atualizados ??
          selMulti.length;
        setOk(`${totalProc} atendimento(s) recepcionado(s) e lançado(s) no BPA em lote.`);
      } catch (err: unknown) {
        const status = (err as { response?: { status?: number } })?.response?.status;
        if (status === 404 || status === 405) {
          // Fallback sequencial caso o endpoint de lote ainda não esteja disponível
          let sucessos = 0;
          let falhas = 0;
          for (const id of selMulti) {
            try {
              await recepcionarAgendamentoProfissional(id);
              sucessos += 1;
            } catch {
              falhas += 1;
            }
          }
          if (sucessos === 0 && falhas > 0) {
            throw new Error("Nenhum atendimento pôde ser recepcionado.");
          }
          setOk(
            falhas > 0
              ? `${sucessos} atendimento(s) recepcionado(s) no BPA (${falhas} falha(s)).`
              : `${sucessos} atendimento(s) recepcionado(s) e lançado(s) no BPA.`,
          );
        } else {
          throw err;
        }
      }

      setSelMulti([]);
      setModalLote(false);
      await carregar();
    } catch (e) {
      setErroLote(msgErro(e, "Falha ao recepcionar atendimentos em lote."));
    } finally {
      setSalvandoLote(false);
    }
  }

  const isDirtyAgenda = Boolean(buscaAgProc.trim() || agProc);
  const isDirtyMarcar = Boolean(pacienteId || buscaProcMarc.trim() || procMarc || cid10.trim() || obsMarc.trim());

  return (
    <div className="space-y-4">
      {/* Cabeçalho TFD-style */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="flex items-center gap-2 font-display text-xl font-bold text-sus-950">
              <CalendarCheck className="h-5 w-5 text-teal" /> Agenda &amp; Atendimentos do Profissional
            </h2>
            {isProfissionalLogado && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-teal/30 bg-teal/10 px-3 py-0.5 text-xs font-bold text-teal">
                <Stethoscope className="h-3.5 w-3.5" />
                {profissionalLogadoObj?.nome || user?.nome || "Profissional"}
                {profissionalLogadoObj?.cbo_codigo ? ` · CBO ${profissionalLogadoObj.cbo_codigo}` : ""}
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-ink/60">
            Alterne entre lista e calendário, agende pelo cadastro unificado do PEC e gere o BPA automaticamente.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Segmented control: Lista / Calendário / Configurações */}
          <div className="inline-flex rounded-xl border border-sus-900/15 bg-sand/50 p-1">
            <button
              type="button"
              onClick={() => setFormato("lista")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                formato === "lista"
                  ? "bg-sus-900 text-white shadow-xs"
                  : "text-sus-900/70 hover:bg-white"
              }`}
            >
              <ListOrdered className="h-3.5 w-3.5" /> Lista
            </button>
            <button
              type="button"
              onClick={() => setFormato("calendario")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                formato === "calendario"
                  ? "bg-sus-900 text-white shadow-xs"
                  : "text-sus-900/70 hover:bg-white"
              }`}
            >
              <CalendarDays className="h-3.5 w-3.5" /> Calendário
            </button>
            <button
              type="button"
              onClick={() => setFormato("config")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                formato === "config"
                  ? "bg-sus-900 text-white shadow-xs"
                  : "text-sus-900/70 hover:bg-white"
              }`}
            >
              <Settings className="h-3.5 w-3.5" /> Configurações
            </button>
          </div>

          <Button variant="outline" onClick={abrirNovaAgenda}>
            <CalendarDays className="h-4 w-4" /> Configurar agenda
          </Button>
          <Button onClick={() => abrirMarcacao(dia)} className="!bg-teal !text-sus-950 font-bold">
            <Plus className="h-4 w-4" /> Marcar consulta
          </Button>
        </div>
      </div>

      {/* Barra de Navegação Temporal e Filtros */}
      <Card className="p-3.5 space-y-3 shadow-xs">
        {formato === "calendario" && (
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex items-center gap-1 rounded-xl border border-sus-900/10 bg-sand/50 p-1">
                {(["mes", "semana", "dia"] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setVisao(m)}
                    className={`min-h-[34px] rounded-lg px-3 py-1 text-xs font-bold transition ${
                      visao === m ? "bg-sus-900 text-white shadow-xs" : "text-sus-900 hover:bg-white"
                    }`}
                  >
                    {m === "mes" ? "Mês" : m === "semana" ? "Semana" : "Dia"}
                  </button>
                ))}
              </div>

              <div className="inline-flex items-center gap-1 rounded-xl border border-sus-900/10 bg-white p-1 shadow-2xs">
                <span className="px-2 text-[11px] font-bold text-ink/55">Dias:</span>
                {([1, 3, 5, 7] as const).map((n) => (
                  <button
                    key={n}
                    type="button"
                    onClick={() => {
                      setQtdDias(n);
                      setVisao(n === 1 ? "dia" : "semana");
                    }}
                    className={`min-h-[30px] rounded-lg px-2.5 py-1 text-xs font-bold transition ${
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

            <div className="flex flex-wrap items-center gap-1.5">
              {carregando && (
                <span className="mr-1 text-[11px] font-semibold text-teal">Atualizando…</span>
              )}
              <button
                type="button"
                onClick={() =>
                  setDia(somaDias(dia, -(visao === "semana" ? qtdDias : visao === "mes" ? 30 : 1)))
                }
                title="Período anterior"
                className="grid min-h-[36px] min-w-[36px] place-items-center rounded-xl border border-sus-900/10 bg-white text-sus-900 shadow-2xs hover:bg-sand transition"
              >
                <ChevronsLeft className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setDia(somaDias(dia, -1))}
                title="Dia anterior"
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
                title="Próximo dia"
                className="grid min-h-[36px] min-w-[36px] place-items-center rounded-xl border border-sus-900/10 bg-white text-sus-900 shadow-2xs hover:bg-sand transition"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() =>
                  setDia(somaDias(dia, visao === "semana" ? qtdDias : visao === "mes" ? 30 : 1))
                }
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
        )}

        {formato === "lista" && (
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
            <Button variant="outline" onClick={carregar} disabled={carregando} className="!min-h-[36px] text-xs">
              <RefreshCw className={`h-3.5 w-3.5 ${carregando ? "animate-spin" : ""}`} /> Atualizar
            </Button>
          </div>
        )}

        {/* Filtros por Profissional, Unidade, Status e Busca */}
        <div className="grid grid-cols-1 gap-2.5 pt-2 border-t border-sus-900/10 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <Label className="text-[11px] font-bold text-ink/70">Profissional</Label>
            {isProfissionalLogado ? (
              <div className="mt-1 flex min-h-[40px] items-center justify-between rounded-xl border border-teal/30 bg-teal/5 px-3 text-xs font-bold text-sus-950">
                <span className="truncate">{profissionalLogadoObj?.nome || user?.nome || "Profissional"}</span>
                {profissionalLogadoObj?.cbo_codigo && (
                  <span className="ml-2 shrink-0 rounded bg-teal/15 px-1.5 py-0.5 font-mono text-[10px] text-teal">
                    CBO {profissionalLogadoObj.cbo_codigo}
                  </span>
                )}
              </div>
            ) : (
              <Select
                value={medicoId}
                onChange={(e) => setMedicoId(e.target.value)}
                className="mt-1 !h-10 text-xs font-medium"
              >
                <option value="">Todos os profissionais</option>
                {medicos.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.nome} {m.cbo_codigo ? `(CBO ${m.cbo_codigo})` : ""}
                  </option>
                ))}
              </Select>
            )}
          </div>

          <div>
            <Label className="text-[11px] font-bold text-ink/70">Unidade de Saúde</Label>
            <Select
              value={unidadeFiltro}
              onChange={(e) => setUnidadeFiltro(e.target.value)}
              className="mt-1 !h-10 text-xs font-medium"
            >
              <option value="">Todas as unidades</option>
              {unidades.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.nome}
                </option>
              ))}
            </Select>
          </div>

          <div>
            <Label className="text-[11px] font-bold text-ink/70">Status</Label>
            <Select
              value={statusFiltro}
              onChange={(e) => setStatusFiltro(e.target.value)}
              className="mt-1 !h-10 text-xs font-medium"
            >
              <option value="">Todos os status</option>
              <option value="agendado">Agendado</option>
              <option value="recepcionado">Recepcionado (BPA gerado)</option>
              <option value="faltou">Faltou</option>
              <option value="cancelado">Cancelado</option>
            </Select>
          </div>

          <div>
            <Label className="text-[11px] font-bold text-ink/70">Busca Rápida</Label>
            <div className="relative mt-1">
              <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-ink/40" />
              <input
                type="text"
                value={buscaTexto}
                onChange={(e) => setBuscaTexto(e.target.value)}
                placeholder="Paciente, CPF/CNS ou procedimento…"
                className="w-full rounded-xl border border-sus-900/15 bg-white pl-8 pr-3 py-2 text-xs outline-none transition focus:border-teal"
              />
            </div>
          </div>
        </div>
      </Card>

      {erro && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-semibold text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{erro}</span>
        </div>
      )}
      {ok && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-semibold text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
          <span>{ok}</span>
        </div>
      )}

      {/* VISÃO 1: LISTA DE ATENDIMENTOS COM SELEÇÃO EM LOTE */}
      {formato === "lista" && (
        <Card className="overflow-hidden shadow-xs">
          {selMulti.length > 0 && (
            <div className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 border-b border-sus-900/10 bg-sus-900 px-4 py-2.5 text-xs text-white shadow-md">
              <div className="flex items-center gap-2">
                <Layers className="h-4 w-4 text-teal" />
                <span className="font-bold">
                  {selMulti.length} atendimento(s) selecionado(s)
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  onClick={abrirModalLote}
                  className="!bg-teal !text-sus-950 font-bold text-xs"
                >
                  <UserCheck className="h-3.5 w-3.5" /> Recepcionar / Lançar BPA em Lote
                </Button>
                <button
                  type="button"
                  onClick={() => setSelMulti([])}
                  className="rounded-lg px-2.5 py-1 text-xs font-semibold text-white/80 hover:bg-white/10"
                >
                  Limpar seleção
                </button>
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sus-900/10 px-4 py-3">
            <p className="font-display text-sm font-bold text-sus-950">
              Atendimentos de {fmtData(periodoBusca.de)}
              {periodoBusca.ate !== periodoBusca.de ? ` até ${fmtData(periodoBusca.ate)}` : ""} ·{" "}
              {agendamentosFiltrados.length}
            </p>
            <span className="text-xs text-ink/55">
              Selecione atendimentos agendados para recepcionar em lote e gerar o BPA.
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[1020px] text-left text-sm">
              <thead>
                <tr className="border-b border-sus-900/10 bg-sand/50 text-[11px] uppercase text-sus-900/60">
                  <th className="w-10 px-3 py-2.5 text-center">
                    <input
                      type="checkbox"
                      checked={
                        elegiveisLote.length > 0 && selMulti.length === elegiveisLote.length
                      }
                      onChange={toggleTodosElegiveis}
                      disabled={elegiveisLote.length === 0}
                      title="Selecionar todos os atendimentos elegíveis para BPA"
                      className="h-4 w-4 rounded border-sus-900/30 text-teal focus:ring-teal"
                    />
                  </th>
                  <th className="px-3 py-2.5">Data / Hora</th>
                  <th className="px-3 py-2.5">Paciente</th>
                  <th className="px-3 py-2.5">Contato</th>
                  <th className="px-3 py-2.5">Profissional / Unidade</th>
                  <th className="px-3 py-2.5">Procedimento SIGTAP</th>
                  <th className="px-3 py-2.5">Status &amp; BPA</th>
                  <th className="px-4 py-2.5 text-right">Ações</th>
                </tr>
              </thead>
              <tbody>
                {carregando ? (
                  <tr>
                    <td colSpan={8} className="px-4 py-10 text-center text-xs text-ink/50">
                      Carregando atendimentos…
                    </td>
                  </tr>
                ) : agendamentosFiltrados.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="px-4 py-10 text-center text-xs text-ink/50">
                      Nenhum atendimento encontrado para o período e filtros selecionados.
                    </td>
                  </tr>
                ) : (
                  agendamentosFiltrados.map((a) => {
                    const elegivel = a.status === "agendado" && !a.producao_id;
                    const marcado = selMulti.includes(a.id);
                    return (
                      <tr
                        key={a.id}
                        className={`border-b border-sus-900/5 last:border-0 transition ${
                          marcado ? "bg-teal/5" : "hover:bg-sand/20"
                        }`}
                      >
                        <td className="px-3 py-3 text-center">
                          <input
                            type="checkbox"
                            checked={marcado}
                            disabled={!elegivel}
                            onChange={() => toggleSel(a.id)}
                            title={
                              elegivel
                                ? "Selecionar para recepção em lote"
                                : "Atendimento já faturado ou encerrado"
                            }
                            className="h-4 w-4 rounded border-sus-900/30 text-teal focus:ring-teal disabled:opacity-30"
                          />
                        </td>
                        <td className="px-3 py-3 whitespace-nowrap">
                          <span className="font-mono font-bold text-sus-950">{a.hora}</span>
                          <span className="block text-[10px] text-ink/55">{fmtData(a.data)}</span>
                        </td>
                        <td className="px-3 py-3">
                          <p className="font-semibold text-sus-950">{a.paciente_nome}</p>
                          <p className="text-[11px] text-ink/55">
                            {a.paciente_cpf || a.paciente_cns || "Sem CPF/CNS"}
                          </p>
                        </td>
                        <td className="px-3 py-3 text-xs font-semibold text-teal-800">
                          {a.paciente_telefone || "—"}
                        </td>
                        <td className="px-3 py-3">
                          <p className="font-semibold text-sus-950">
                            {a.medico_nome || "—"}
                            {a.cbo_codigo && (
                              <span className="ml-1.5 rounded bg-sus-900/10 px-1.5 py-0.5 font-mono text-[10px] text-sus-900">
                                CBO {a.cbo_codigo}
                              </span>
                            )}
                          </p>
                          <p className="text-[11px] text-ink/55">{a.unidade_nome || "—"}</p>
                        </td>
                        <td className="px-3 py-3">
                          <p className="font-mono text-xs font-bold text-sus-900">
                            {a.procedimento_codigo || "—"}
                          </p>
                          <p
                            className="max-w-xs truncate text-[11px] text-ink/60"
                            title={a.procedimento_nome}
                          >
                            {a.procedimento_nome || "—"}
                          </p>
                        </td>
                        <td className="px-3 py-3">
                          <div className="flex flex-col items-start gap-1">
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase ${
                                COR_STATUS[a.status] ?? "bg-sus-900/10 text-sus-900 border-sus-900/15"
                              }`}
                            >
                              {ROTULO_STATUS[a.status] ?? a.status}
                            </span>
                            {a.producao_id ? (
                              <span className="inline-flex items-center gap-1 rounded-md bg-emerald-100 px-1.5 py-0.5 text-[10px] font-bold text-emerald-800">
                                <CheckCircle2 className="h-3 w-3" /> BPA #{a.producao_id}
                              </span>
                            ) : a.status === "agendado" && a.procedimento_codigo ? (
                              <span className="inline-flex items-center gap-1 rounded-md bg-teal/10 px-1.5 py-0.5 text-[10px] font-bold text-teal">
                                <Clock className="h-3 w-3" /> Pronto p/ BPA
                              </span>
                            ) : a.status === "agendado" ? (
                              <span className="rounded-md bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800">
                                Pendente
                              </span>
                            ) : null}
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex items-center justify-end gap-1.5">
                            {(a.status === "agendado" || a.status === "recepcionado") && (
                              <Button
                                size="sm"
                                onClick={() => recepcionar(a)}
                                disabled={recepcionandoId === a.id || Boolean(a.producao_id)}
                                className="!bg-teal !text-sus-950 text-xs font-bold"
                                title={
                                  a.producao_id
                                    ? "Atendimento já faturado no BPA"
                                    : "Recepcionar / Atender e lançar BPA"
                                }
                              >
                                <UserCheck className="h-3.5 w-3.5" />
                                {a.producao_id
                                  ? "Faturado"
                                  : recepcionandoId === a.id
                                  ? "Processando…"
                                  : "Recepcionar / Atender"}
                              </Button>
                            )}
                            {!a.producao_id && a.status === "agendado" && (
                              <>
                                <button
                                  type="button"
                                  onClick={() => mudarStatus(a, "faltou")}
                                  className="rounded-lg p-1.5 text-amber-700 hover:bg-amber-50"
                                  title="Registrar falta"
                                >
                                  <XCircle className="h-4 w-4" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => mudarStatus(a, "cancelado")}
                                  className="rounded-lg p-1.5 text-red-600 hover:bg-red-50"
                                  title="Cancelar atendimento"
                                >
                                  <X className="h-4 w-4" />
                                </button>
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* VISÃO 2: CALENDÁRIO */}
      {formato === "calendario" && (
        <AgendaProfissionalCalendario
          visao={visao}
          qtdDias={qtdDias}
          dia={dia}
          diasVisiveis={semanaPills}
          agendamentos={agendamentosFiltrados}
          onSelecionarDia={(d) => {
            setDia(d);
            if (visao === "mes") setVisao("dia");
          }}
          onAgendarNoDia={(d) => abrirMarcacao(d)}
          onSelecionarAgendamento={(a) => setAgendamentoSel(a)}
        />
      )}

      {/* VISÃO 3: CONFIGURAÇÕES DE AGENDA */}
      {formato === "config" && (
        <Card className="overflow-hidden shadow-xs">
          <div className="border-b border-sus-900/10 px-4 py-3">
            <p className="font-display text-sm font-bold text-sus-950">
              Agendas configuradas · {agendas.length}
            </p>
            <p className="text-xs text-ink/55">
              Cada faixa gera horários disponíveis automaticamente conforme a duração e o CBO do profissional.
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-left text-sm">
              <thead>
                <tr className="border-b border-sus-900/10 bg-sand/50 text-[11px] uppercase text-sus-900/60">
                  <th className="px-4 py-2.5">Profissional</th>
                  <th className="px-4 py-2.5">CBO</th>
                  <th className="px-4 py-2.5">Unidade</th>
                  <th className="px-4 py-2.5">Dia</th>
                  <th className="px-4 py-2.5">Faixa</th>
                  <th className="px-4 py-2.5">Duração</th>
                  <th className="px-4 py-2.5">Procedimento padrão</th>
                  <th className="px-4 py-2.5 text-right">Ação</th>
                </tr>
              </thead>
              <tbody>
                {agendas.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="px-4 py-10 text-center text-xs text-ink/50">
                      Nenhuma agenda configurada.
                    </td>
                  </tr>
                ) : (
                  agendas.map((a) => (
                    <tr key={a.id} className="border-b border-sus-900/5 last:border-0 hover:bg-sand/20">
                      <td className="px-4 py-3 font-semibold">{a.medico_nome || `#${a.medico_id}`}</td>
                      <td className="px-4 py-3 font-mono text-xs">{a.cbo_codigo || "—"}</td>
                      <td className="px-4 py-3">{a.unidade_nome || `#${a.unidade_saude_id}`}</td>
                      <td className="px-4 py-3">{DIAS_SEMANA[a.dia_semana]}</td>
                      <td className="px-4 py-3 font-mono">
                        {a.hora_inicio}–{a.hora_fim}
                      </td>
                      <td className="px-4 py-3">{a.duracao_minutos} min</td>
                      <td className="px-4 py-3">
                        {a.procedimento_codigo ? (
                          <span className="text-xs">
                            <b className="font-mono">{a.procedimento_codigo}</b> · {a.procedimento_nome}
                          </span>
                        ) : (
                          <span className="text-xs text-ink/45">Definido na marcação</span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <button
                          type="button"
                          onClick={() => removerAgenda(a)}
                          className="rounded-lg p-1.5 text-red-600 hover:bg-red-50"
                          title="Desativar agenda"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* MODAL 1: AÇÃO RÁPIDA DO ATENDIMENTO (CALENDÁRIO) */}
      <Modal
        aberto={Boolean(agendamentoSel)}
        onClose={() => setAgendamentoSel(null)}
        titulo={agendamentoSel ? agendamentoSel.paciente_nome : "Atendimento"}
        descricao={
          agendamentoSel
            ? `${fmtData(agendamentoSel.data)} às ${agendamentoSel.hora} · ${agendamentoSel.medico_nome || "Profissional"}`
            : undefined
        }
        tamanho="lg"
      >
        {agendamentoSel && (
          <div className="space-y-4 text-xs">
            <div className="grid gap-2 rounded-xl border border-sus-900/10 bg-sand/30 p-3.5 sm:grid-cols-2">
              <div>
                <span className="text-ink/55">Documento:</span>{" "}
                <strong>{agendamentoSel.paciente_cpf || agendamentoSel.paciente_cns || "Não informado"}</strong>
              </div>
              <div>
                <span className="text-ink/55">Telefone:</span>{" "}
                <strong>{agendamentoSel.paciente_telefone || "—"}</strong>
              </div>
              <div>
                <span className="text-ink/55">Unidade:</span>{" "}
                <strong>{agendamentoSel.unidade_nome || "—"}</strong>
              </div>
              <div>
                <span className="text-ink/55">CBO:</span>{" "}
                <strong className="font-mono">{agendamentoSel.cbo_codigo || "—"}</strong>
              </div>
              <div className="sm:col-span-2">
                <span className="text-ink/55">Procedimento SIGTAP:</span>{" "}
                <strong className="font-mono">{agendamentoSel.procedimento_codigo || "—"}</strong>{" "}
                {agendamentoSel.procedimento_nome && `· ${agendamentoSel.procedimento_nome}`}
              </div>
              <div className="sm:col-span-2 flex flex-wrap items-center gap-2 pt-1">
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[10px] font-bold uppercase ${
                    COR_STATUS[agendamentoSel.status] ?? "bg-sus-900/10 text-sus-900 border-sus-900/15"
                  }`}
                >
                  {ROTULO_STATUS[agendamentoSel.status] ?? agendamentoSel.status}
                </span>
                {agendamentoSel.producao_id ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-bold text-emerald-800">
                    <CheckCircle2 className="h-3 w-3" /> BPA Gerado (#{agendamentoSel.producao_id})
                  </span>
                ) : agendamentoSel.status === "agendado" ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-teal/15 px-2.5 py-0.5 text-[10px] font-bold text-teal">
                    <Clock className="h-3 w-3" /> Pronto p/ BPA
                  </span>
                ) : null}
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2 pt-2 border-t border-sus-900/10">
              {!agendamentoSel.producao_id && agendamentoSel.status === "agendado" && (
                <>
                  <Button
                    variant="outline"
                    onClick={() => mudarStatus(agendamentoSel, "faltou")}
                    className="!text-amber-700 !border-amber-200 hover:!bg-amber-50 text-xs"
                  >
                    <XCircle className="h-3.5 w-3.5" /> Faltou
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => mudarStatus(agendamentoSel, "cancelado")}
                    className="!text-red-600 !border-red-200 hover:!bg-red-50 text-xs"
                  >
                    <X className="h-3.5 w-3.5" /> Cancelar
                  </Button>
                </>
              )}
              {(agendamentoSel.status === "agendado" || agendamentoSel.status === "recepcionado") && (
                <Button
                  onClick={() => recepcionar(agendamentoSel)}
                  disabled={recepcionandoId === agendamentoSel.id || Boolean(agendamentoSel.producao_id)}
                  className="!bg-teal !text-sus-950 font-bold text-xs"
                >
                  <UserCheck className="h-4 w-4" />
                  {agendamentoSel.producao_id
                    ? "BPA já faturado"
                    : recepcionandoId === agendamentoSel.id
                    ? "Recepcionando…"
                    : "Recepcionar / Atender & Gerar BPA"}
                </Button>
              )}
            </div>
          </div>
        )}
      </Modal>

      {/* MODAL 2: RECEPÇÃO E PRODUÇÃO EM LOTE */}
      <Modal
        aberto={modalLote}
        onClose={() => setModalLote(false)}
        titulo="Recepcionar / Lançar Produção em Lote"
        descricao={`${selMulti.length} atendimento(s) selecionado(s) serão recepcionados e enviados para o faturamento BPA.`}
        tamanho="lg"
        isDirty={Boolean(loteProcCodigo || loteCidCodigo || loteObs)}
      >
        <div className="space-y-4">
          {erroLote && (
            <p className="rounded-xl bg-red-50 px-3 py-2 text-xs font-semibold text-red-700">{erroLote}</p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <Label>Procedimento SIGTAP (opcional, sobrescreve)</Label>
              <Input
                value={loteProcCodigo}
                onChange={(e) => setLoteProcCodigo(e.target.value)}
                placeholder="Ex: 0301010072"
                maxLength={10}
              />
            </div>
            <div>
              <Label>CID-10 (opcional)</Label>
              <Input
                value={loteCidCodigo}
                onChange={(e) => setLoteCidCodigo(e.target.value.toUpperCase())}
                placeholder="Ex: Z000"
                maxLength={10}
              />
            </div>
            <div>
              <Label>Quantidade por atendimento</Label>
              <Input
                type="number"
                min={1}
                max={99}
                value={loteQuantidade}
                onChange={(e) => setLoteQuantidade(e.target.value)}
              />
            </div>
            <div>
              <Label>Observações (opcional)</Label>
              <Input
                value={loteObs}
                onChange={(e) => setLoteObs(e.target.value)}
                placeholder="Observação do lote"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2 border-t border-sus-900/10">
            <Button variant="outline" onClick={() => setModalLote(false)}>
              Cancelar
            </Button>
            <Button
              onClick={confirmarRecepcaoLote}
              disabled={salvandoLote}
              className="!bg-teal !text-sus-950 font-bold"
            >
              <UserCheck className="h-4 w-4" />
              {salvandoLote ? "Processando lote…" : "Confirmar Recepção em Lote"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* MODAL 3: CONFIGURAR AGENDA */}
      <Modal
        aberto={modalAgenda}
        onClose={() => setModalAgenda(false)}
        titulo={
          <span className="flex items-center gap-2">
            <CalendarDays className="h-4 w-4 text-teal" /> Nova agenda de profissional
          </span>
        }
        tamanho="3xl"
        isDirty={isDirtyAgenda}
      >
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <Label>Profissional *</Label>
              {isProfissionalLogado ? (
                <div className="flex min-h-[42px] items-center rounded-xl border border-teal/30 bg-teal/5 px-3 text-xs font-bold text-sus-950">
                  {profissionalLogadoObj?.nome || user?.nome || "Profissional"}
                </div>
              ) : (
                <Select value={agMedico} onChange={(e) => setAgMedico(e.target.value)}>
                  <option value="">Selecionar…</option>
                  {medicos.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.nome} {m.cbo_codigo ? `(CBO ${m.cbo_codigo})` : ""}
                    </option>
                  ))}
                </Select>
              )}
            </div>
            <div>
              <Label>Unidade *</Label>
              <Select value={agUnidade} onChange={(e) => setAgUnidade(e.target.value)}>
                <option value="">Selecionar…</option>
                {unidades.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.nome}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <Label>Dia da semana *</Label>
              <Select value={agDia} onChange={(e) => setAgDia(e.target.value)}>
                {DIAS_SEMANA.map((d, i) => (
                  <option key={d} value={i}>
                    {d}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <Label>Duração de cada atendimento (min) *</Label>
              <Input
                type="number"
                min={5}
                max={480}
                value={agDuracao}
                onChange={(e) => setAgDuracao(e.target.value)}
              />
            </div>
            <div>
              <Label>Início *</Label>
              <Input type="time" value={agInicio} onChange={(e) => setAgInicio(e.target.value)} />
            </div>
            <div>
              <Label>Fim *</Label>
              <Input type="time" value={agFim} onChange={(e) => setAgFim(e.target.value)} />
            </div>
            <div className="md:col-span-2">
              <Label>CBO do profissional</Label>
              <Input
                value={agCbo}
                onChange={(e) => setAgCbo(e.target.value)}
                placeholder="Ex: 225125"
                maxLength={10}
              />
            </div>
            <div className="md:col-span-2">
              <Label>Procedimento SIGTAP padrão (filtrado pelo CBO)</Label>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-sus-900/40" />
                <Input
                  value={buscaAgProc}
                  onChange={(e) => {
                    setBuscaAgProc(e.target.value);
                    setAgProc(null);
                  }}
                  placeholder="Buscar por código ou descrição…"
                  className="pl-9"
                />
              </div>
              {erroAgProc && <p className="mt-1 text-[11px] font-semibold text-red-600">{erroAgProc}</p>}
              {sugestoesAgProc.length > 0 && (
                <div className="mt-1 max-h-40 overflow-y-auto rounded-xl border border-sus-900/10 bg-white shadow-sm">
                  {sugestoesAgProc.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => {
                        setAgProc(p);
                        setBuscaAgProc(`${p.codigo} - ${p.descricao}`);
                        setSugestoesAgProc([]);
                      }}
                      className="block w-full border-b border-sus-900/5 px-3 py-2 text-left text-xs last:border-0 hover:bg-sand"
                    >
                      <b className="font-mono">{p.codigo}</b> · {p.descricao}
                      <span className="ml-1 rounded bg-sus-900/10 px-1 text-[9px] font-bold">
                        {p.instrumento}
                      </span>
                    </button>
                  ))}
                </div>
              )}
              {agProc && (
                <p className="mt-1 text-[11px] font-semibold text-teal">
                  Selecionado: {agProc.codigo} · {agProc.descricao}
                </p>
              )}
            </div>
          </div>

          {erroModalAgenda && (
            <p className="rounded-xl bg-red-50 px-3 py-2 text-xs font-semibold text-red-700">
              {erroModalAgenda}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-2 border-t border-sus-900/10">
            <Button variant="outline" onClick={() => setModalAgenda(false)}>
              Cancelar
            </Button>
            <Button
              onClick={salvarAgenda}
              disabled={salvandoAgenda}
              className="!bg-teal !text-sus-950 font-bold"
            >
              {salvandoAgenda ? "Salvando…" : "Criar agenda"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* MODAL 4: MARCAR CONSULTA / ATENDIMENTO */}
      <Modal
        aberto={modalMarcar}
        onClose={() => setModalMarcar(false)}
        titulo={
          <span className="flex items-center gap-2">
            <Stethoscope className="h-4 w-4 text-teal" /> Marcar atendimento na agenda
          </span>
        }
        tamanho="3xl"
        isDirty={isDirtyMarcar}
      >
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-3">
            <div>
              <Label>Profissional *</Label>
              {isProfissionalLogado ? (
                <div className="flex min-h-[42px] items-center justify-between rounded-xl border border-teal/30 bg-teal/5 px-3 text-xs font-bold text-sus-950">
                  <span className="truncate">{profissionalLogadoObj?.nome || user?.nome || "Profissional"}</span>
                  {cboEfetivoMarc && (
                    <span className="ml-1 shrink-0 font-mono text-[10px] text-teal">
                      CBO {cboEfetivoMarc}
                    </span>
                  )}
                </div>
              ) : (
                <Select value={marcMedico} onChange={(e) => setMarcMedico(e.target.value)}>
                  <option value="">Selecionar…</option>
                  {medicos.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.nome} {m.cbo_codigo ? `(CBO ${m.cbo_codigo})` : ""}
                    </option>
                  ))}
                </Select>
              )}
            </div>
            <div>
              <Label>Unidade *</Label>
              <Select value={marcUnidade} onChange={(e) => setMarcUnidade(e.target.value)}>
                <option value="">Selecionar…</option>
                {unidades.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.nome}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <Label>Data *</Label>
              <Input
                type="date"
                min={hojeISO()}
                value={marcData}
                onChange={(e) => setMarcData(e.target.value)}
              />
            </div>
          </div>

          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <Label>Horário disponível *</Label>
              <div className="mt-1 flex max-h-32 flex-wrap gap-1.5 overflow-y-auto rounded-xl border border-sus-900/10 p-2">
                {horarios.length === 0 ? (
                  <p className="w-full py-2 text-center text-xs text-ink/45">
                    Nenhum horário livre. Configure a agenda do profissional para este dia.
                  </p>
                ) : (
                  horarios.map((h) => (
                    <button
                      key={h.hora}
                      type="button"
                      onClick={() => setHoraSel(h.hora)}
                      className={`rounded-lg px-2.5 py-1 text-xs font-bold transition ${
                        horaSel === h.hora
                          ? "bg-sus-900 text-white"
                          : "bg-sand text-sus-900 hover:bg-sus-900/10"
                      }`}
                    >
                      {h.hora}
                    </button>
                  ))
                )}
              </div>
            </div>

            <div>
              <BuscaPacienteAutocomplete
                pacienteId={pacienteId}
                pacienteInicial={pacienteSel}
                onSelect={(p) => {
                  setPacienteSel(p);
                  setPacienteId(p ? String(p.id) : "");
                }}
                label="Paciente (Cadastro Unificado PEC)"
                obrigatorio
              />
            </div>
          </div>

          <div className="grid gap-3 md:grid-cols-2">
            <div className="md:col-span-2">
              <Label>
                Procedimento SIGTAP *{" "}
                {cboEfetivoMarc && (
                  <span className="ml-1 font-mono text-[10px] font-bold text-teal">
                    (restrito ao CBO {cboEfetivoMarc})
                  </span>
                )}
              </Label>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-sus-900/40" />
                <Input
                  value={buscaProcMarc}
                  onChange={(e) => {
                    setBuscaProcMarc(e.target.value);
                    setProcMarc(null);
                  }}
                  placeholder="Buscar procedimento permitido por código ou descrição…"
                  className="pl-9"
                />
              </div>
              {erroProcMarc && (
                <p className="mt-1 text-[11px] font-semibold text-red-600">{erroProcMarc}</p>
              )}
              {sugestoesProcMarc.length > 0 && (
                <div className="mt-1 max-h-44 overflow-y-auto rounded-xl border border-sus-900/10 bg-white shadow-sm">
                  {sugestoesProcMarc.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => {
                        setProcMarc(p);
                        setBuscaProcMarc(`${p.codigo} - ${p.descricao}`);
                        setSugestoesProcMarc([]);
                      }}
                      className="block w-full border-b border-sus-900/5 px-3 py-2 text-left text-xs last:border-0 hover:bg-sand"
                    >
                      <b className="font-mono">{p.codigo}</b> · {p.descricao}
                      <span className="ml-1 rounded bg-sus-900/10 px-1 text-[9px] font-bold">
                        {p.instrumento}
                      </span>
                    </button>
                  ))}
                </div>
              )}
              {procMarc && (
                <p className="mt-1 text-[11px] font-semibold text-teal">
                  Selecionado: {procMarc.codigo} · {procMarc.descricao}
                </p>
              )}
            </div>

            <div>
              <Label>CID-10 (se exigido)</Label>
              <Input
                value={cid10}
                onChange={(e) => setCid10(e.target.value.toUpperCase())}
                placeholder="Ex: Z00.0"
                maxLength={10}
              />
            </div>
            <div>
              <Label>Observações</Label>
              <Input
                value={obsMarc}
                onChange={(e) => setObsMarc(e.target.value)}
                placeholder="Opcional"
              />
            </div>
            <div>
              <Label>Serviço CNES (se exigido)</Label>
              <Input
                value={servicoCodigo}
                onChange={(e) => setServicoCodigo(e.target.value)}
                maxLength={10}
              />
            </div>
            <div>
              <Label>Classificação CNES (se exigido)</Label>
              <Input
                value={classificacaoCodigo}
                onChange={(e) => setClassificacaoCodigo(e.target.value)}
                maxLength={10}
              />
            </div>
          </div>

          {erroModalMarcar && (
            <p className="rounded-xl bg-red-50 px-3 py-2 text-xs font-semibold text-red-700">
              {erroModalMarcar}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-2 border-t border-sus-900/10">
            <Button variant="outline" onClick={() => setModalMarcar(false)}>
              Cancelar
            </Button>
            <Button
              onClick={salvarMarcacao}
              disabled={salvandoMarc}
              className="!bg-teal !text-sus-950 font-bold"
            >
              <CheckCircle2 className="h-4 w-4" />
              {salvandoMarc ? "Agendando…" : "Confirmar agendamento"}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
