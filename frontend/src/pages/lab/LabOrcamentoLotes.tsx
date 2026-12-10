import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Building2,
  CalendarDays,
  Check,
  CheckCircle2,
  Coins,
  Download,
  Eye,
  FileSpreadsheet,
  FileText,
  FlaskConical,
  Layers,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Stethoscope,
  Ticket,
  Users,
  Wallet,
  X,
} from "lucide-react";
import {
  baixarPacoteComprovantesLote,
  labBaixarArtefato,
  labCalcularPreviaLote,
  labConsolidarLote,
  labDefinirOrcamento,
  labDefinirOrcamentoFila,
  labListarLotes,
  labListarFilasLiberacao,
  labObterLote,
  labObterOrcamento,
  labObterOrcamentoFila,
  labCalendarioFila,
  labLiberarVagasFila,
  labRemoverVagasFila,
  labsListar,
  labCriarMedicoSolicitante,
  listarMedicos,
  type LabFilaLiberacao,
  type LabLote,
  type LabLotePrevia,
  type LabOrcamento,
  type LabOrcamentoFila,
  type LabCalendarioFila,
  type LabCalendarioDia,
  type Laboratorio,
  type Medico,
} from "../../services/api";
import { Button, Card, Input, Label, Select } from "../../components/ui/primitives";
import MonthPicker from "../../components/MonthPicker";
import Modal from "../../components/ui/Modal";
import type { ModalHandle } from "../../components/ui/Modal";
import ComprovantesLoteModal from "../../components/lab/ComprovantesLoteModal";

function getMesAtualIso(): string {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  return `${y}-${m}`;
}

function fmtMoeda(val: number | undefined | null): string {
  if (val === undefined || val === null || isNaN(val)) return "R$ 0,00";
  return val.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
}

function fmtDataBr(iso?: string): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-");
  return y && m && d ? `${d}/${m}/${y}` : iso;
}

const DIAS_SEMANA_CABECALHO = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];

function diaDoMesIso(iso: string): number {
  return Number(iso.slice(8, 10));
}

function clampPercentual(valor: number | undefined | null): number {
  if (valor === undefined || valor === null || isNaN(valor)) return 0;
  return Math.max(0, Math.min(100, valor));
}

export default function LabOrcamentoLotes() {
  const [competencia, setCompetencia] = useState<string>(getMesAtualIso());
  const [orcamento, setOrcamento] = useState<LabOrcamento | null>(null);
  const [orcamentoFila, setOrcamentoFila] = useState<LabOrcamentoFila | null>(null);
  const [carregandoOrcamentoFila, setCarregandoOrcamentoFila] = useState<boolean>(false);
  const [lotes, setLotes] = useState<LabLote[]>([]);
  const [laboratorios, setLaboratorios] = useState<Laboratorio[]>([]);
  const [filasLiberacao, setFilasLiberacao] = useState<LabFilaLiberacao[]>([]);
  const [medicos, setMedicos] = useState<Medico[]>([]);
  const [carregando, setCarregando] = useState<boolean>(true);
  const [erroMsg, setErroMsg] = useState<string>("");

  // Modal Definir Orçamento
  const [modalOrcamentoAberto, setModalOrcamentoAberto] = useState<boolean>(false);
  const modalOrcamentoRef = useRef<ModalHandle>(null);
  const [modalOrcamentoModo, setModalOrcamentoModo] = useState<"fila" | "legado">("fila");
  const [valorTetoInput, setValorTetoInput] = useState<string>("");
  const [obsOrcamentoInput, setObsOrcamentoInput] = useState<string>("");
  const [erroOrcamento, setErroOrcamento] = useState<string>("");
  const [salvandoOrcamento, setSalvandoOrcamento] = useState<boolean>(false);

  // Modal Assistente de Lançamento em Lote (Wizard)
  const [wizardAberto, setWizardAberto] = useState<boolean>(false);
  const [etapaWizard, setEtapaWizard] = useState<1 | 2 | 3 | 4>(1);

  // Estado do Formulário do Wizard
  const [formFilaId, setFormFilaId] = useState<number | "">("");
  const [buscaFila, setBuscaFila] = useState<string>("");
  const [formLabIds, setFormLabIds] = useState<number[]>([]);
  const [formValor, setFormValor] = useState<string>("");
  const [formDatas, setFormDatas] = useState<string[]>([]);
  const [novaDataInput, setNovaDataInput] = useState<string>("");
  const [dataInicioIntervalo, setDataInicioIntervalo] = useState<string>("");
  const [dataFimIntervalo, setDataFimIntervalo] = useState<string>("");
  const [pularFinsSemana, setPularFinsSemana] = useState<boolean>(true);
  const [formHora, setFormHora] = useState<string>("07:00");
  const [formObs, setFormObs] = useState<string>("");
  const [formMedicoId, setFormMedicoId] = useState<number | "">("");
  const [modalNovoMedico, setModalNovoMedico] = useState<boolean>(false);
  const [novoMedico, setNovoMedico] = useState({ nome: "", crm: "", cbo_codigo: "", especialidade: "" });
  const [salvandoMedico, setSalvandoMedico] = useState<boolean>(false);

  // Calendário de Datas de Coleta / Liberação de Vagas
  const [calMes, setCalMes] = useState<string>(getMesAtualIso());
  const [calLabId, setCalLabId] = useState<number | "">("");
  const [calendario, setCalendario] = useState<LabCalendarioFila | null>(null);
  const [carregandoCalendario, setCarregandoCalendario] = useState<boolean>(false);
  const [erroCalendario, setErroCalendario] = useState<string>("");
  const [vagasQtdInput, setVagasQtdInput] = useState<string>("");
  const [complementarVagas, setComplementarVagas] = useState<boolean>(false);
  const [liberandoVagas, setLiberandoVagas] = useState<boolean>(false);
  const [calFeedback, setCalFeedback] = useState<{ tipo: "sucesso" | "erro"; msg: string } | null>(null);
  const [modalRemoverVagas, setModalRemoverVagas] = useState<boolean>(false);
  const [removendoVagas, setRemovendoVagas] = useState<boolean>(false);

  // Prévia e Consolidação
  const [calculandoPrevia, setCalculandoPrevia] = useState<boolean>(false);
  const [previaResultado, setPreviaResultado] = useState<LabLotePrevia | null>(null);
  const [consolidandoLote, setConsolidandoLote] = useState<boolean>(false);
  const [loteSucesso, setLoteSucesso] = useState<LabLote | null>(null);

  // Modal Visualizar Detalhes do Lote
  const [loteDetalhe, setLoteDetalhe] = useState<LabLote | null>(null);
  const [carregandoDetalhe, setCarregandoDetalhe] = useState<boolean>(false);

  // Entrega operacional: comprovantes consolidados por PSF (pós-liberação e histórico)
  const [entregaAberta, setEntregaAberta] = useState<boolean>(false);
  const [entregaLoteIds, setEntregaLoteIds] = useState<number[]>([]);
  const [entregaDescricao, setEntregaDescricao] = useState<string>("");

  // Carrega dados iniciais
  const carregarDados = async (comp: string) => {
    setCarregando(true);
    setErroMsg("");
    try {
      const [labsRes, lotesRes, medsRes, filasRes] = await Promise.all([
        labsListar(true),
        labListarLotes(comp),
        listarMedicos({ somente_ativos: true }),
        labListarFilasLiberacao(),
      ]);
      setLaboratorios(labsRes);
      setLotes(lotesRes);
      setMedicos(medsRes);
      setFilasLiberacao(filasRes);

      try {
        const orcRes = await labObterOrcamento(comp);
        setOrcamento(orcRes);
      } catch (err: any) {
        // Se 404, não há orçamento ainda
        setOrcamento(null);
      }
    } catch (e: any) {
      setErroMsg("Falha ao carregar informações de orçamento e lotes.");
    } finally {
      setCarregando(false);
    }
  };

  useEffect(() => {
    carregarDados(competencia);
  }, [competencia]);

  // Mantém sempre uma fila selecionada quando o perfil só pode liberar uma.
  useEffect(() => {
    if (filasLiberacao.length === 0) {
      if (formFilaId !== "") setFormFilaId("");
      return;
    }
    const existe = filasLiberacao.some((f) => f.fila_id === formFilaId);
    if (!existe) {
      setFormFilaId(filasLiberacao.length === 1 ? filasLiberacao[0].fila_id : "");
    }
  }, [filasLiberacao, formFilaId]);

  // Verba da fila selecionada (independe da verba compartilhada legada).
  useEffect(() => {
    if (typeof formFilaId !== "number") {
      setOrcamentoFila(null);
      return;
    }
    let vivo = true;
    setCarregandoOrcamentoFila(true);
    setOrcamentoFila(null);
    labObterOrcamentoFila({ competencia, tipo_fila_id: formFilaId })
      .then((res) => {
        if (vivo) setOrcamentoFila(res);
      })
      .catch(() => {
        if (vivo) setOrcamentoFila(null);
      })
      .finally(() => {
        if (vivo) setCarregandoOrcamentoFila(false);
      });
    return () => {
      vivo = false;
    };
  }, [competencia, formFilaId]);

  // Salvar Orçamento Mensal (verba da fila selecionada ou verba legada).
  const abrirModalOrcamento = (modo: "fila" | "legado") => {
    setModalOrcamentoModo(modo);
    setErroOrcamento("");
    if (modo === "fila") {
      setValorTetoInput(
        orcamentoFila && orcamentoFila.teto_mensal > 0 ? String(orcamentoFila.teto_mensal) : ""
      );
      setObsOrcamentoInput(orcamentoFila?.observacoes || "");
    } else {
      setValorTetoInput(orcamento?.teto_mensal ? String(orcamento.teto_mensal) : "");
      setObsOrcamentoInput(orcamento?.observacoes || "");
    }
    setModalOrcamentoAberto(true);
  };

  const handleSalvarOrcamento = async (e: React.FormEvent) => {
    e.preventDefault();
    setErroOrcamento("");
    const num = parseFloat(valorTetoInput.replace(",", "."));
    if (isNaN(num) || num < 0) {
      setErroOrcamento("Informe um valor numérico válido para o teto financeiro.");
      return;
    }
    // Centavos exatos: o backend grava Decimal(12,2); evitamos dízimas.
    const valorCentavos = Math.round(num * 100) / 100;
    if (modalOrcamentoModo === "fila" && typeof formFilaId !== "number") {
      setErroOrcamento("Selecione um tipo de fila antes de definir a verba.");
      return;
    }
    setSalvandoOrcamento(true);
    try {
      if (modalOrcamentoModo === "fila" && typeof formFilaId === "number") {
        const salvo = await labDefinirOrcamentoFila({
          competencia,
          tipo_fila_id: formFilaId,
          teto_mensal: valorCentavos,
          observacoes: obsOrcamentoInput,
        });
        setOrcamentoFila(salvo);
      } else {
        const salvo = await labDefinirOrcamento({
          competencia,
          teto_mensal: valorCentavos,
          observacoes: obsOrcamentoInput,
        });
        setOrcamento(salvo);
      }
      setModalOrcamentoAberto(false);
      setValorTetoInput("");
      setObsOrcamentoInput("");
    } catch (err: any) {
      setErroOrcamento(err?.response?.data?.detail || "Erro ao salvar teto mensal.");
    } finally {
      setSalvandoOrcamento(false);
    }
  };

  // Tipo de fila selecionado e laboratórios realmente autorizados para ele.
  const filaSelecionada = useMemo(
    () => filasLiberacao.find((f) => f.fila_id === formFilaId) ?? null,
    [filasLiberacao, formFilaId]
  );

  const filasFiltradas = useMemo(() => {
    const termo = buscaFila.trim().toLowerCase();
    if (!termo) return filasLiberacao;
    return filasLiberacao.filter(
      (f) =>
        f.nome.toLowerCase().includes(termo) ||
        (f.codigo || "").toLowerCase().includes(termo)
    );
  }, [filasLiberacao, buscaFila]);

  const labsPermitidos = useMemo(() => {
    const ativos = laboratorios.filter((l) => l.ativo);
    if (!filaSelecionada) return ativos;
    const permitidos = new Set(filaSelecionada.laboratorio_ids || []);
    return ativos.filter((l) => permitidos.has(l.id));
  }, [laboratorios, filaSelecionada]);

  // Laboratórios exibidos no calendário: apenas os autorizados para a fila.
  const labsCalendario = useMemo(() => {
    if (!filaSelecionada) return [] as Laboratorio[];
    const permitidos = new Set(filaSelecionada.laboratorio_ids || []);
    return laboratorios.filter((l) => l.ativo && permitidos.has(l.id));
  }, [laboratorios, filaSelecionada]);

  // Verba efetiva exibida (própria da fila ou a compartilhada legada).
  const verbaExibicao = orcamentoFila?.configurado ? orcamentoFila : null;
  // Sem teto próprio, o percentual continua sendo o da fila selecionada sobre o
  // teto compartilhado legado (nunca o consumo global de todas as filas).
  const percentualExibicao = clampPercentual(
    verbaExibicao?.percentual_consumido ??
      (orcamento && orcamento.teto_mensal > 0
        ? ((orcamentoFila?.valor_consumido ?? 0) / orcamento.teto_mensal) * 100
        : 0)
  );
  const saldoExibicao = verbaExibicao?.saldo_disponivel ?? orcamento?.saldo_disponivel ?? null;
  const temVerbaExibicao = Boolean(verbaExibicao || orcamento);

  const selecionarFila = (filaId: number) => {
    setFormFilaId(filaId);
    setPreviaResultado(null);
    const fila = filasLiberacao.find((f) => f.fila_id === filaId);
    if (!fila) {
      setFormLabIds([]);
      return;
    }
    const ids = new Set(fila.laboratorio_ids || []);
    setFormLabIds(laboratorios.filter((l) => l.ativo && ids.has(l.id)).map((l) => l.id));
  };

  // Abrir Wizard
  const handleAbrirWizard = () => {
    setWizardAberto(true);
    setEtapaWizard(1);
    setBuscaFila("");
    // Mantém a fila já escolhida na tela; se ainda não houver, usa a única liberada.
    const filaUnica = filasLiberacao.length === 1 ? filasLiberacao[0] : null;
    const filaAtual =
      typeof formFilaId === "number"
        ? filasLiberacao.find((f) => f.fila_id === formFilaId) ?? filaUnica
        : filaUnica;
    setFormFilaId(filaAtual ? filaAtual.fila_id : "");
    const idsPermitidos = filaAtual ? new Set(filaAtual.laboratorio_ids || []) : null;
    // Todos os laboratórios autorizados começam selecionados: a distribuição
    // automática decide qual recebe cada paciente conforme as cotas do dia.
    setFormLabIds(
      laboratorios
        .filter((l) => l.ativo && (!idsPermitidos || idsPermitidos.has(l.id)))
        .map((l) => l.id)
    );
    setFormValor("");
    setNovaDataInput("");
    setDataInicioIntervalo("");
    setDataFimIntervalo("");
    setFormHora("07:00");
    setFormObs("");
    setFormMedicoId("");
    setPreviaResultado(null);
    setLoteSucesso(null);
  };

  const handleCriarMedico = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!novoMedico.nome.trim()) {
      alert("Informe o nome do profissional.");
      return;
    }
    setSalvandoMedico(true);
    try {
      const criado = await labCriarMedicoSolicitante({
        nome: novoMedico.nome.trim(),
        crm: novoMedico.crm.trim(),
        conselho_tipo: "CRM",
        cbo_codigo: novoMedico.cbo_codigo.trim(),
        especialidade: novoMedico.especialidade.trim(),
      });
      if (!criado.existente) {
        const atualizado = await listarMedicos({ somente_ativos: true });
        setMedicos(atualizado);
      }
      setFormMedicoId(criado.id);
      setModalNovoMedico(false);
      setNovoMedico({ nome: "", crm: "", cbo_codigo: "", especialidade: "" });
    } catch (err: any) {
      alert(err?.response?.data?.detail || "Erro ao cadastrar profissional.");
    } finally {
      setSalvandoMedico(false);
    }
  };

  // Adicionar data única
  const handleAdicionarData = () => {
    if (!novaDataInput) return;
    if (formDatas.includes(novaDataInput)) {
      alert("Esta data já foi adicionada.");
      return;
    }
    const novas = [...formDatas, novaDataInput].sort();
    setFormDatas(novas);
    setNovaDataInput("");
  };

  // Adicionar intervalo de datas
  const handleAdicionarIntervalo = () => {
    if (!dataInicioIntervalo || !dataFimIntervalo) {
      alert("Selecione data de início e data de fim.");
      return;
    }
    if (dataInicioIntervalo > dataFimIntervalo) {
      alert("Data de início não pode ser posterior à data de fim.");
      return;
    }
    const inicio = new Date(dataInicioIntervalo + "T00:00:00");
    const fim = new Date(dataFimIntervalo + "T00:00:00");
    const datasGeradas: string[] = [];

    const cursor = new Date(inicio);
    while (cursor <= fim) {
      const diaSemana = cursor.getDay(); // 0 = Dom, 6 = Sáb
      if (!pularFinsSemana || (diaSemana !== 0 && diaSemana !== 6)) {
        const y = cursor.getFullYear();
        const m = String(cursor.getMonth() + 1).padStart(2, "0");
        const d = String(cursor.getDate()).padStart(2, "0");
        datasGeradas.push(`${y}-${m}-${d}`);
      }
      cursor.setDate(cursor.getDate() + 1);
    }

    const uniao = Array.from(new Set([...formDatas, ...datasGeradas])).sort();
    setFormDatas(uniao);
  };

  // Remover data selecionada
  const handleRemoverData = (dataParaRemover: string) => {
    setFormDatas(formDatas.filter((d) => d !== dataParaRemover));
  };

  // Calendário: garante laboratório válido para a fila selecionada.
  useEffect(() => {
    if (labsCalendario.length === 0) {
      if (calLabId !== "") setCalLabId("");
      return;
    }
    if (calLabId === "" || !labsCalendario.some((l) => l.id === calLabId)) {
      setCalLabId(labsCalendario[0].id);
    }
  }, [labsCalendario, calLabId]);

  // Calendário: recarrega ao mudar mês, laboratório ou fila.
  useEffect(() => {
    if (
      typeof formFilaId !== "number" ||
      calLabId === "" ||
      !labsCalendario.some((l) => l.id === calLabId)
    ) {
      setCalendario(null);
      return;
    }
    let vivo = true;
    setCarregandoCalendario(true);
    setErroCalendario("");
    setCalFeedback(null);
    labCalendarioFila({ month: calMes, laboratorio_id: calLabId, tipo_fila_id: formFilaId })
      .then((res) => {
        if (!vivo) return;
        setCalendario(res);
        setVagasQtdInput(
          res.vagas_padrao_dia !== null && res.vagas_padrao_dia !== undefined
            ? String(res.vagas_padrao_dia)
            : ""
        );
      })
      .catch((err: any) => {
        if (!vivo) return;
        setCalendario(null);
        setErroCalendario(
          err?.response?.data?.detail || "Não foi possível carregar o calendário de vagas."
        );
      })
      .finally(() => {
        if (vivo) setCarregandoCalendario(false);
      });
    return () => {
      vivo = false;
    };
  }, [calMes, calLabId, formFilaId, labsCalendario]);

  const recarregarCalendario = async () => {
    if (typeof formFilaId !== "number" || calLabId === "") return;
    try {
      const res = await labCalendarioFila({
        month: calMes,
        laboratorio_id: calLabId,
        tipo_fila_id: formFilaId,
      });
      setCalendario(res);
    } catch {
      // Mantém o calendário atual em caso de falha de refresh.
    }
  };

  const alternarDiaCalendario = (dia: LabCalendarioDia) => {
    if (!dia.valido) return;
    setFormDatas((atual) =>
      atual.includes(dia.data)
        ? atual.filter((d) => d !== dia.data)
        : [...atual, dia.data].sort()
    );
  };

  // Datas selecionadas que pertencem ao calendário visível e são válidas.
  // O wizard compartilha `formDatas`; sem este recorte, a liberação por data
  // poderia atingir dias de outro mês/laboratório selecionados no assistente.
  const datasCalendarioSelecionadas = useMemo(() => {
    if (!calendario) return [] as string[];
    const validas = new Set(
      calendario.dias.filter((d) => d.valido).map((d) => d.data)
    );
    return formDatas.filter((d) => validas.has(d));
  }, [calendario, formDatas]);

  const selecionarTodosDiasUteis = () => {
    if (!calendario) return;
    const validos = calendario.dias.filter((d) => d.valido).map((d) => d.data);
    setFormDatas((atual) => Array.from(new Set([...atual, ...validos])).sort());
  };

  const handleLiberarVagas = async () => {
    if (typeof formFilaId !== "number" || calLabId === "") {
      setCalFeedback({ tipo: "erro", msg: "Selecione a fila e o laboratório antes de liberar vagas." });
      return;
    }
    if (datasCalendarioSelecionadas.length === 0) {
      setCalFeedback({ tipo: "erro", msg: "Selecione ao menos um dia válido no calendário." });
      return;
    }
    const qtd = Number.parseInt(vagasQtdInput, 10);
    if (isNaN(qtd) || qtd < 0 || qtd > 1000) {
      setCalFeedback({ tipo: "erro", msg: "Informe uma quantidade de vagas entre 0 e 1000." });
      return;
    }
    if (!complementarVagas) {
      const diasConhecidos = calendario?.dias.filter((d) => datasCalendarioSelecionadas.includes(d.data)) ?? [];
      const maxOcupadas = diasConhecidos.reduce((max, d) => Math.max(max, d.vagas_ocupadas), 0);
      if (qtd < maxOcupadas) {
        setCalFeedback({
          tipo: "erro",
          msg: `A quantidade não pode ser menor que as vagas já ocupadas (${maxOcupadas}). Marque "Complementar vagas existentes" ou informe um valor maior.`,
        });
        return;
      }
    }
    setLiberandoVagas(true);
    setCalFeedback(null);
    try {
      const res = await labLiberarVagasFila({
        laboratorio_id: calLabId,
        tipo_fila_id: formFilaId,
        dias: datasCalendarioSelecionadas.map((data) => ({ data, vagas: qtd })),
        complementar: complementarVagas,
        observacoes: "",
      });
      const partes = [
        `${res.total_liberadas} dia(s) com cota criada`,
        `${res.total_atualizadas} atualizado(s)`,
      ];
      if (res.total_ignoradas > 0) partes.push(`${res.total_ignoradas} ignorado(s)`);
      const motivos = Array.from(
        new Set(res.dias.filter((d) => d.ignorado && d.motivo).map((d) => d.motivo))
      );
      setCalFeedback({
        tipo: res.total_ignoradas > 0 ? "erro" : "sucesso",
        msg:
          `Liberação concluída: ${partes.join(" · ")}.` +
          (motivos.length ? ` ${motivos.join(" ")}` : ""),
      });
      await recarregarCalendario();
    } catch (err: any) {
      setCalFeedback({
        tipo: "erro",
        msg: err?.response?.data?.detail || "Erro ao liberar vagas nos dias selecionados.",
      });
    } finally {
      setLiberandoVagas(false);
    }
  };

  const handleRemoverVagas = async () => {
    if (typeof formFilaId !== "number" || calLabId === "" || datasCalendarioSelecionadas.length === 0) return;
    setRemovendoVagas(true);
    try {
      const res = await labRemoverVagasFila({
        laboratorio_id: calLabId,
        tipo_fila_id: formFilaId,
        datas: datasCalendarioSelecionadas,
      });
      setCalFeedback({
        tipo: "sucesso",
        msg:
          `${res.removidas} liberação(ões) removida(s).` +
          (res.preservadas > 0
            ? ` ${res.preservadas} preservada(s) por possuírem agendamentos.`
            : ""),
      });
      setModalRemoverVagas(false);
      await recarregarCalendario();
    } catch (err: any) {
      setCalFeedback({
        tipo: "erro",
        msg: err?.response?.data?.detail || "Erro ao remover a liberação de vagas.",
      });
      setModalRemoverVagas(false);
    } finally {
      setRemovendoVagas(false);
    }
  };

  // Passo 1 -> Passo 2: Calcular Prévia do Lote
  const handleCalcularPrevia = async () => {
    if (!formFilaId) {
      alert("Selecione o tipo de fila de exames de sangue que deseja liberar.");
      return;
    }
    if (formLabIds.length === 0) {
      alert("Selecione ao menos um laboratório autorizado para o tipo de fila.");
      return;
    }
    const vLim = parseFloat(formValor.replace(",", "."));
    if (isNaN(vLim) || vLim <= 0) {
      alert("Informe um valor limite válido maior que zero.");
      return;
    }
    if (formDatas.length === 0) {
      alert("Adicione ao menos uma data de agendamento.");
      return;
    }

    setCalculandoPrevia(true);
    try {
      const res = await labCalcularPreviaLote({
        competencia,
        fila_id: Number(formFilaId),
        laboratorio_id: formLabIds[0],
        laboratorio_ids: formLabIds,
        valor_limite: vLim,
        datas_agendamento: formDatas,
        hora_padrao: formHora || "07:00",
        medico_id: formMedicoId ? Number(formMedicoId) : undefined,
      });
      setPreviaResultado(res);
      setEtapaWizard(2);
    } catch (err: any) {
      alert(err?.response?.data?.detail || "Erro ao calcular prévia do lote.");
    } finally {
      setCalculandoPrevia(false);
    }
  };

  // Abre a entrega operacional para um conjunto de lotes (consolidação ou histórico).
  const abrirEntregaOperacional = (lotesBase: LabLote[], descricao?: string) => {
    const expandidos = lotesBase.flatMap((l) =>
      l.lotes && l.lotes.length > 0 ? l.lotes : [l]
    );
    const ids = Array.from(new Set(expandidos.map((l) => l.id).filter((id) => Number.isFinite(id))));
    if (ids.length === 0) {
      alert("Nenhum lote disponível para gerar a entrega operacional.");
      return;
    }
    setEntregaLoteIds(ids);
    setEntregaDescricao(descricao || "");
    setEntregaAberta(true);
  };

  // Passo 4: Confirmar Consolidação Atômica
  const handleConfirmarConsolidacao = async () => {
    if (!previaResultado) return;
    if (!formFilaId) {
      alert("Selecione o tipo de fila antes de confirmar a liberação.");
      return;
    }
    if (!previaResultado.pacientes.length) {
      alert("Nenhum paciente selecionado. Recalcule a prévia do tipo de fila escolhido.");
      return;
    }
    if (previaResultado.bloqueado) {
      alert("Não é possível consolidar o lote enquanto houver bloqueios ou déficit de vagas.");
      return;
    }
    const filaIds = previaResultado.pacientes.map((p) => p.fila_id);
    const alocacoes = previaResultado.pacientes
      .filter((p) => p.laboratorio_id && p.data_agendada_sugerida)
      .map((p) => ({
        fila_id: p.fila_id,
        laboratorio_id: Number(p.laboratorio_id),
        data_agendada: String(p.data_agendada_sugerida),
      }));
    setConsolidandoLote(true);
    try {
      const loteCriado = await labConsolidarLote({
        competencia,
        fila_id: Number(formFilaId),
        laboratorio_id: formLabIds[0],
        laboratorio_ids: formLabIds,
        valor_solicitado: previaResultado.valor_solicitado,
        datas_agendamento: formDatas,
        hora_padrao: formHora || "07:00",
        fila_ids_confirmados: filaIds,
        alocacoes_confirmadas: alocacoes,
        observacoes: formObs,
        medico_id: formMedicoId ? Number(formMedicoId) : undefined,
      });
      setLoteSucesso(loteCriado);
      setEtapaWizard(4);
      abrirEntregaOperacional(
        loteCriado.lotes && loteCriado.lotes.length > 0 ? loteCriado.lotes : [loteCriado],
        "Entrega gerada na consolidação"
      );
      carregarDados(competencia);
    } catch (err: any) {
      alert(err?.response?.data?.detail || "Erro ao consolidar lote atômico.");
    } finally {
      setConsolidandoLote(false);
    }
  };

  // Download de artefatos
  const handleBaixarArtefato = async (loteId: number, tipo: "comprovantes_zip" | "relatorio_xlsx", nomeFallback: string) => {
    try {
      // Comprovantes são gerados na hora, no padrão oficial do sistema e
      // separados por PSF. O artefato antigo gravado na consolidação usava
      // um PDF de texto sem pastas.
      const blob =
        tipo === "comprovantes_zip"
          ? await baixarPacoteComprovantesLote({ lote_ids: [loteId] })
          : await labBaixarArtefato(loteId, tipo);
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = nomeFallback;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      alert("Falha ao baixar o arquivo.");
    }
  };

  // Abrir detalhes de um lote
  const handleVerDetalhesLote = async (id: number) => {
    setCarregandoDetalhe(true);
    try {
      const l = await labObterLote(id);
      setLoteDetalhe(l);
    } catch (e) {
      alert("Falha ao carregar detalhes do lote.");
    } finally {
      setCarregandoDetalhe(false);
    }
  };

  // Render do Card de Saldo
  const saldoCor = useMemo(() => {
    if (!orcamentoFila?.configurado && !orcamento) return "text-slate-600";
    if ((saldoExibicao ?? 0) <= 0) return "text-rose-600";
    if (percentualExibicao > 80) return "text-amber-600";
    return "text-emerald-700";
  }, [orcamentoFila, orcamento, saldoExibicao, percentualExibicao]);

  const lotesDoResultado = loteSucesso
    ? loteSucesso.lotes && loteSucesso.lotes.length > 0
      ? loteSucesso.lotes
      : [loteSucesso]
    : [];

  const gastoPorLaboratorio = useMemo(() => {
    const mapa = new Map<number, { nome: string; pacientes: number; exames: number; valor: number }>();
    for (const lote of lotes) {
      const atual = mapa.get(lote.laboratorio_id) || {
        nome: lote.laboratorio_nome,
        pacientes: 0,
        exames: 0,
        valor: 0,
      };
      atual.pacientes += lote.qtd_pacientes;
      atual.exames += lote.qtd_exames;
      atual.valor += lote.valor_consumido;
      mapa.set(lote.laboratorio_id, atual);
    }
    return Array.from(mapa.values()).sort((a, b) => b.valor - a.valor);
  }, [lotes]);

  const gastoPorDia = useMemo(() => {
    const mapa = new Map<string, { valor: number; pacientes: number }>();
    for (const lote of lotes) {
      for (const dia of lote.datas_alocacao || []) {
        const atual = mapa.get(dia.data) || { valor: 0, pacientes: 0 };
        atual.valor += dia.valor || 0;
        atual.pacientes += dia.pacientes || 0;
        mapa.set(dia.data, atual);
      }
    }
    return Array.from(mapa.entries()).sort((a, b) => a[0].localeCompare(b[0]));
  }, [lotes]);

  return (
    <div className="space-y-6">
      {/* Header com Navegação de Competência e Ações Principais */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 font-display flex items-center gap-2">
            <Coins className="h-7 w-7 text-teal" />
            Orçamento e Liberação de Exames de Sangue
          </h1>
          <p className="mt-1 text-sm text-ink/70">
            Analise o gasto, defina a verba mensal e distribua a fila de exames de sangue
            entre laboratórios e dias com cota disponível.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Seletor do Tipo de Fila (define verba, wizard e calendário) */}
          <div className="flex items-center gap-2">
            <Label htmlFor="filaHeader" className="!mb-0 whitespace-nowrap">
              Tipo de Fila
            </Label>
            <Select
              id="filaHeader"
              value={formFilaId}
              onChange={(e) => {
                if (e.target.value) selecionarFila(Number(e.target.value));
                else setFormFilaId("");
              }}
              className="h-9 w-64 text-xs"
              title="Fila de exames que define a verba, o calendário e o lote"
            >
              <option value="">
                {filasLiberacao.length ? "Selecione a fila…" : "Nenhuma fila liberada"}
              </option>
              {filasLiberacao.map((f) => (
                <option key={f.fila_id} value={f.fila_id}>
                  {f.nome} · {f.pendentes} pendente(s)
                </option>
              ))}
            </Select>
          </div>

          {/* Seletor de Competência (Mês/Ano) */}
          <MonthPicker value={competencia} onChange={setCompetencia} align="right" />

          <Button
            variant="outline"
            onClick={() => abrirModalOrcamento("fila")}
            disabled={typeof formFilaId !== "number"}
            title={
              typeof formFilaId === "number"
                ? "Definir a verba mensal da fila selecionada"
                : "Selecione um tipo de fila para definir a verba"
            }
            className="flex items-center gap-1.5"
          >
            <Wallet className="h-4 w-4 text-teal" />
            {orcamentoFila?.configurado ? "Ajustar Verba da Fila" : "Definir Verba da Fila"}
          </Button>

          <Link
            to={`/lab/tipos-marcacao?competencia=${competencia}`}
            className="inline-flex items-center gap-1.5 rounded-xl border border-teal/30 bg-teal/5 px-3 py-2 text-sm font-semibold text-teal transition hover:bg-teal/10"
            title="Configurar verbas mensais por tipo de marcação direta"
          >
            <Wallet className="h-4 w-4" />
            Tipos de Marcação Direta
          </Link>

          <Button
            onClick={handleAbrirWizard}
            className="flex items-center gap-2 bg-teal hover:bg-teal-700 text-white shadow-xs"
          >
            <Plus className="h-4 w-4" />
            Liberar Exames da Fila
          </Button>
        </div>
      </div>

      {erroMsg && (
        <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-sm text-rose-800 flex items-center gap-2">
          <AlertCircle className="h-5 w-5 text-rose-600 shrink-0" />
          <span>{erroMsg}</span>
        </div>
      )}

      {/* Cards de Indicadores do Mês — verba da fila selecionada */}
      <div>
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <h2 className="font-display text-sm font-bold text-sus-950">
            Verba da Fila {filaSelecionada ? filaSelecionada.nome : "—"}
          </h2>
          {orcamentoFila && !orcamentoFila.configurado && (
            <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
              <AlertTriangle className="h-3 w-3" />
              Sem teto próprio · usando verba compartilhada legada
            </span>
          )}
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          {/* Card 1: Teto da fila */}
          <Card className="p-5 border-sus-900/10 shadow-xs relative overflow-hidden">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-ink/60 uppercase tracking-wider">
                Verba da Fila ({competencia})
              </span>
              <div className="grid h-8 w-8 place-items-center rounded-lg bg-teal/10 text-teal">
                <Coins className="h-4 w-4" />
              </div>
            </div>
            <div className="mt-3 text-2xl font-bold font-mono text-slate-900">
              {carregandoOrcamentoFila ? (
                <Loader2 className="h-5 w-5 animate-spin text-teal" />
              ) : orcamentoFila?.configurado ? (
                fmtMoeda(orcamentoFila.teto_mensal)
              ) : (
                <span className="text-base font-semibold text-amber-700">Sem teto próprio</span>
              )}
            </div>
            <div className="mt-2 text-xs text-ink/60">
              {typeof formFilaId !== "number" ? (
                <span className="text-amber-700 font-medium">Selecione um tipo de fila para ver a verba.</span>
              ) : orcamentoFila?.configurado ? (
                <span>Atualizado por: {orcamentoFila.atualizado_por || "Secretaria de Saúde"}</span>
              ) : orcamentoFila ? (
                <span className="text-amber-700 font-medium">
                  Nenhum limite próprio definido para esta fila. A verba compartilhada legada
                  ({fmtMoeda(orcamento?.teto_mensal || 0)}) está sendo usada. Você pode definir um limite próprio.
                </span>
              ) : (
                <span className="text-amber-700 font-medium">Defina a verba da fila para controlar a liberação.</span>
              )}
            </div>
          </Card>

          {/* Card 2: Valor consumido na fila */}
          <Card className="p-5 border-sus-900/10 shadow-xs relative overflow-hidden">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-ink/60 uppercase tracking-wider">
                Gasto Realizado na Fila
              </span>
              <div className="grid h-8 w-8 place-items-center rounded-lg bg-sky-100 text-sky-800">
                <Layers className="h-4 w-4" />
              </div>
            </div>
            <div className="mt-3 text-2xl font-bold font-mono text-slate-900">
              {fmtMoeda(orcamentoFila?.valor_consumido ?? 0)}
            </div>
            <div className="mt-2">
              <div className="flex items-center justify-between text-xs text-ink/60 mb-1">
                <span>{orcamentoFila?.configurado ? "Consumo da fila" : "Consumo da fila (sem teto próprio)"}</span>
                <span className="font-semibold">{percentualExibicao.toFixed(1)}%</span>
              </div>
              <div className="h-1.5 w-full bg-slate-100 rounded-full overflow-hidden">
                <div
                  className="h-full bg-teal transition-all duration-500"
                  style={{ width: `${percentualExibicao}%` }}
                />
              </div>
              <p className="mt-2 text-[11px] text-ink/60">
                Inclui as liberações em lote e os agendamentos individuais feitos pela fila.
              </p>
            </div>
          </Card>

          {/* Card 3: Saldo da fila */}
          <Card className="p-5 border-sus-900/10 shadow-xs relative overflow-hidden">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-ink/60 uppercase tracking-wider">
                {verbaExibicao ? "Saldo da Verba da Fila" : "Saldo da Verba Compartilhada"}
              </span>
              <div className={`grid h-8 w-8 place-items-center rounded-lg ${
                (saldoExibicao ?? 0) > 0 ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"
              }`}>
                <Wallet className="h-4 w-4" />
              </div>
            </div>
            <div className={`mt-3 text-2xl font-bold font-mono ${saldoCor}`}>
              {!temVerbaExibicao ? "—" : fmtMoeda(saldoExibicao ?? 0)}
            </div>
            <div className="mt-2 text-xs text-ink/60">
              {!temVerbaExibicao ? (
                <span className="text-amber-700 font-medium">Aguardando verba mensal</span>
              ) : (saldoExibicao ?? 0) <= 0 ? (
                <span className="text-rose-600 font-semibold">Verba mensal atingida</span>
              ) : (
                <span>Disponível para novos lançamentos</span>
              )}
              {!verbaExibicao && orcamento && (
                <p className="mt-1 text-[11px] text-amber-800/90">
                  Saldo da verba compartilhada legada. Defina um teto próprio para isolar esta fila.
                </p>
              )}
            </div>
          </Card>
        </div>
      </div>

      {/* Verba compartilhada legada (mantida para gestão administrativa) */}
      <Card className="border-amber-200/70 bg-amber-50/40 p-4 shadow-xs">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-3">
            <div className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-amber-100 text-amber-800">
              <Wallet className="h-4 w-4" />
            </div>
            <div>
              <p className="font-display text-sm font-bold text-sus-950">Verba compartilhada legada</p>
              <p className="mt-0.5 text-xs text-ink/70">
                {orcamento
                  ? `Teto ${fmtMoeda(orcamento.teto_mensal)} · Consumido ${fmtMoeda(orcamento.valor_consumido)} · Saldo ${fmtMoeda(orcamento.saldo_disponivel)}`
                  : "Nenhuma verba compartilhada definida nesta competência."}
              </p>
              <p className="mt-0.5 text-[11px] text-amber-800/90">
                Usada apenas quando a fila não possui teto próprio. Não substitui a verba por fila.
              </p>
            </div>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => abrirModalOrcamento("legado")}
            className="shrink-0 border-amber-300 text-amber-900 hover:bg-amber-100"
          >
            Gerenciar verba legada
          </Button>
        </div>
      </Card>

      {/* ================================================================ */}
      {/* DATAS DE COLETA E AGENDAMENTO — calendário e liberação de vagas */}
      {/* ================================================================ */}
      <Card className="border-sus-900/10 shadow-xs">
        <div className="border-b border-sus-900/10 bg-sus-50/50 p-4">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
            <div>
              <h3 className="font-display font-semibold text-slate-900 flex items-center gap-2">
                <CalendarDays className="h-4 w-4 text-teal" />
                Datas de Coleta e Agendamento
              </h3>
              <p className="mt-0.5 text-xs text-ink/60">
                Libere as vagas por dia de coleta e selecione as datas usadas no lote. As datas
                selecionadas aqui também aparecem no assistente de lançamento.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <MonthPicker value={calMes} onChange={setCalMes} size="sm" align="right" />
              <Button
                variant="outline"
                size="sm"
                onClick={() => void recarregarCalendario()}
                className="flex items-center gap-1.5"
                title="Recarregar o calendário de vagas"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${carregandoCalendario ? "animate-spin" : ""}`} />
                Atualizar
              </Button>
            </div>
          </div>

          <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <Label htmlFor="calFila" className="text-[11px] text-ink/60">Tipo de Fila</Label>
              <Select
                id="calFila"
                value={formFilaId}
                onChange={(e) => {
                  if (e.target.value) selecionarFila(Number(e.target.value));
                  else setFormFilaId("");
                }}
                className="h-9 text-xs"
              >
                <option value="">Selecione a fila…</option>
                {filasLiberacao.map((f) => (
                  <option key={f.fila_id} value={f.fila_id}>{f.nome}</option>
                ))}
              </Select>
            </div>
            <div>
              <Label htmlFor="calLab" className="text-[11px] text-ink/60">Laboratório</Label>
              <Select
                id="calLab"
                value={calLabId}
                onChange={(e) => setCalLabId(e.target.value ? Number(e.target.value) : "")}
                className="h-9 text-xs"
                disabled={!filaSelecionada || labsCalendario.length === 0}
              >
                {labsCalendario.length === 0 ? (
                  <option value="">Nenhum laboratório autorizado</option>
                ) : (
                  labsCalendario.map((l) => (
                    <option key={l.id} value={l.id}>{l.nome}</option>
                  ))
                )}
              </Select>
            </div>
            <div className="flex items-end gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={selecionarTodosDiasUteis}
                disabled={!calendario || carregandoCalendario}
                className="h-9 flex-1 text-xs"
                title="Selecionar todos os dias válidos do mês"
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                Selecionar todos os dias úteis
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setFormDatas([])}
                disabled={formDatas.length === 0}
                className="h-9 text-xs"
                title="Limpar todas as datas selecionadas"
              >
                Limpar
              </Button>
            </div>
          </div>
        </div>

        <div className="p-4">
          {erroCalendario && (
            <div className="mb-3 flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{erroCalendario}</span>
            </div>
          )}

          {!filaSelecionada ? (
            <div className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
              Selecione um tipo de fila de exames de sangue para carregar o calendário de vagas.
            </div>
          ) : labsCalendario.length === 0 ? (
            <div className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
              Nenhum laboratório ativo está autorizado para esta fila. Ajuste a matriz de
              laboratórios do tipo de fila antes de liberar vagas.
            </div>
          ) : carregandoCalendario ? (
            <div className="flex items-center justify-center gap-2 py-10 text-sm text-ink/60">
              <Loader2 className="h-5 w-5 animate-spin text-teal" />
              Carregando calendário de vagas…
            </div>
          ) : !calendario ? (
            <div className="py-10 text-center text-sm text-ink/50">
              Selecione o mês, o laboratório e a fila para visualizar o calendário.
            </div>
          ) : (
            <>
              {/* Resumo do mês */}
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-teal/20 bg-teal/10 px-2.5 py-1 text-[11px] font-semibold text-teal">
                  <Ticket className="h-3 w-3" /> {calendario.total_liberadas} vagas liberadas
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-1 text-[11px] font-semibold text-sky-800">
                  <Users className="h-3 w-3" /> {calendario.total_ocupadas} ocupadas
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800">
                  <CheckCircle2 className="h-3 w-3" /> {calendario.total_disponiveis} disponíveis
                </span>
                <span className="ml-auto text-[11px] text-ink/55">
                  {datasCalendarioSelecionadas.length} dia(s) selecionado(s)
                </span>
              </div>

              {/* Cabeçalho dos dias da semana */}
              <div className="grid grid-cols-7 gap-1.5">
                {DIAS_SEMANA_CABECALHO.map((nome) => (
                  <div
                    key={nome}
                    className="pb-1 text-center text-[11px] font-bold uppercase tracking-wide text-ink/50"
                  >
                    {nome}
                  </div>
                ))}

                {/* Células vazias antes do dia 1 */}
                {Array.from({ length: calendario.dias[0]?.dia_semana_num ?? 0 }).map((_, i) => (
                  <div key={`vazio-${i}`} aria-hidden="true" />
                ))}

                {calendario.dias.map((dia) => {
                  const selecionado = formDatas.includes(dia.data);
                  const bloqueado = !dia.valido;
                  const numero = diaDoMesIso(dia.data);
                  return (
                    <button
                      key={dia.data}
                      type="button"
                      disabled={bloqueado}
                      aria-disabled={bloqueado}
                      aria-pressed={selecionado}
                      onClick={() => alternarDiaCalendario(dia)}
                      title={
                        bloqueado
                          ? `${fmtDataBr(dia.data)} · ${dia.motivo_bloqueio || "Dia indisponível"}`
                          : `${fmtDataBr(dia.data)} · ${dia.vagas_ocupadas} ocupadas de ${dia.vagas_totais} liberadas (${dia.vagas_disponiveis} livres)`
                      }
                      aria-label={`${fmtDataBr(dia.data)}${
                        bloqueado
                          ? ` — indisponível: ${dia.motivo_bloqueio}`
                          : ` — ${dia.vagas_disponiveis} vagas livres`
                      }`}
                      className={`relative flex min-h-[78px] flex-col rounded-xl border p-1.5 text-left transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal ${
                        bloqueado
                          ? "cursor-not-allowed border-slate-200 bg-slate-50 text-slate-400"
                          : selecionado
                          ? "border-teal bg-teal/10 text-slate-900 ring-2 ring-teal/40"
                          : "border-sus-900/10 bg-white text-slate-800 hover:border-teal/50 hover:bg-teal/5"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className={`text-sm font-bold ${bloqueado ? "text-slate-400" : "text-sus-950"}`}>
                          {numero}
                        </span>
                        {selecionado && !bloqueado && (
                          <CheckCircle2 className="h-3.5 w-3.5 text-teal" />
                        )}
                      </div>

                      {dia.feriado && (
                        <span
                          className={`mt-0.5 inline-flex max-w-full items-center gap-0.5 truncate rounded px-1 py-0.5 text-[9px] font-bold ${
                            dia.feriado_bloqueante
                              ? "bg-rose-100 text-rose-800"
                              : "bg-amber-100 text-amber-800"
                          }`}
                          title={dia.feriado_descricao || "Feriado"}
                        >
                          <AlertTriangle className="h-2.5 w-2.5 shrink-0" />
                          <span className="truncate">{dia.feriado_descricao || "Feriado"}</span>
                        </span>
                      )}

                      {bloqueado ? (
                        <span className="mt-auto block truncate text-[9px] font-medium text-slate-400">
                          {dia.fim_semana
                            ? "Fim de semana"
                            : dia.passado
                            ? "Encerrado"
                            : !dia.laboratorio_funciona
                            ? "Lab. fechado"
                            : dia.feriado_bloqueante
                            ? "Feriado"
                            : "Indisponível"}
                        </span>
                      ) : (
                        <>
                          <span className="mt-auto block text-[10px] font-semibold text-slate-700">
                            {dia.vagas_ocupadas} / {dia.vagas_totais}
                          </span>
                          <span className="block text-[10px] font-bold text-teal">
                            {dia.vagas_disponiveis} livres
                          </span>
                        </>
                      )}
                    </button>
                  );
                })}
              </div>

              {/* Painel de ações quando há dias selecionados */}
              {datasCalendarioSelecionadas.length > 0 && (
                <div className="sticky bottom-3 z-10 mt-4 rounded-xl border border-teal/40 bg-white/95 p-3 shadow-lg backdrop-blur">
                  <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
                    <div className="flex flex-wrap items-end gap-3">
                      <div>
                        <Label htmlFor="vagasQtd" className="text-[11px] text-ink/60">
                          Vagas por dia
                        </Label>
                        <Input
                          id="vagasQtd"
                          type="number"
                          min={0}
                          max={1000}
                          value={vagasQtdInput}
                          onChange={(e) => setVagasQtdInput(e.target.value)}
                          className="h-9 w-28 text-xs"
                        />
                      </div>
                      <label className="flex items-center gap-2 pb-2 text-xs font-medium text-slate-700">
                        <input
                          type="checkbox"
                          checked={complementarVagas}
                          onChange={(e) => setComplementarVagas(e.target.checked)}
                          className="h-4 w-4 rounded border-slate-300 text-teal focus:ring-teal"
                        />
                        Complementar vagas existentes
                      </label>
                      <span className="pb-2 text-[11px] text-ink/55">
                        {datasCalendarioSelecionadas.length} dia(s) selecionado(s)
                      </span>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        type="button"
                        size="sm"
                        onClick={handleLiberarVagas}
                        disabled={liberandoVagas || !calLabId}
                        className="bg-teal text-white hover:bg-teal-700"
                      >
                        {liberandoVagas ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Plus className="h-3.5 w-3.5" />
                        )}
                        Liberar vagas nos dias selecionados
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setModalRemoverVagas(true)}
                        disabled={!calLabId}
                        className="border-rose-300 text-rose-700 hover:bg-rose-50"
                        title="Remover a liberação de vagas dos dias selecionados"
                      >
                        <X className="h-3.5 w-3.5" />
                        Remover liberação
                      </Button>
                    </div>
                  </div>
                </div>
              )}

              {calFeedback && (
                <div
                  className={`mt-3 flex items-start gap-2 rounded-xl border p-3 text-xs ${
                    calFeedback.tipo === "sucesso"
                      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                      : "border-rose-200 bg-rose-50 text-rose-800"
                  }`}
                >
                  {calFeedback.tipo === "sucesso" ? (
                    <CheckCircle2 className="h-4 w-4 shrink-0" />
                  ) : (
                    <AlertCircle className="h-4 w-4 shrink-0" />
                  )}
                  <span>{calFeedback.msg}</span>
                </div>
              )}
            </>
          )}
        </div>
      </Card>

      {/* Análise de gasto da competência */}
      {lotes.length > 0 && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card className="overflow-hidden border-sus-900/10 shadow-xs">
            <div className="border-b border-sus-900/10 bg-sus-50/50 p-4">
              <h3 className="font-semibold text-slate-900 flex items-center gap-2">
                <FlaskConical className="h-4 w-4 text-teal" />
                Gasto dos lotes por laboratório
              </h3>
              <p className="text-xs text-ink/60 mt-0.5">
                Somatório das liberações em lote por prestador no mês selecionado.
              </p>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600">
                  <tr>
                    <th className="px-4 py-2.5">Laboratório</th>
                    <th className="px-4 py-2.5 text-center">Pacientes</th>
                    <th className="px-4 py-2.5 text-center">Exames</th>
                    <th className="px-4 py-2.5 text-right">Valor</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {gastoPorLaboratorio.map((lab) => (
                    <tr key={lab.nome} className="hover:bg-slate-50">
                      <td className="px-4 py-2.5 font-medium text-slate-900">{lab.nome}</td>
                      <td className="px-4 py-2.5 text-center">{lab.pacientes}</td>
                      <td className="px-4 py-2.5 text-center">{lab.exames}</td>
                      <td className="px-4 py-2.5 text-right font-mono font-bold text-teal">
                        {fmtMoeda(lab.valor)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card className="overflow-hidden border-sus-900/10 shadow-xs">
            <div className="border-b border-sus-900/10 bg-sus-50/50 p-4">
              <h3 className="font-semibold text-slate-900 flex items-center gap-2">
                <CalendarDays className="h-4 w-4 text-teal" />
                Gasto dos lotes por dia de coleta
              </h3>
              <p className="text-xs text-ink/60 mt-0.5">
                Distribuição dos pacientes e valores das liberações em lote por dia.
              </p>
            </div>
            <div className="overflow-x-auto max-h-64 overflow-y-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600 sticky top-0">
                  <tr>
                    <th className="px-4 py-2.5">Dia</th>
                    <th className="px-4 py-2.5 text-center">Pacientes</th>
                    <th className="px-4 py-2.5 text-right">Valor</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {gastoPorDia.map(([dia, dados]) => (
                    <tr key={dia} className="hover:bg-slate-50">
                      <td className="px-4 py-2.5 font-mono text-slate-900">{fmtDataBr(dia)}</td>
                      <td className="px-4 py-2.5 text-center">{dados.pacientes}</td>
                      <td className="px-4 py-2.5 text-right font-mono font-bold text-teal">
                        {fmtMoeda(dados.valor)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {/* Histórico de Lotes do Mês */}
      <Card className="overflow-hidden border-sus-900/10 shadow-xs">
        <div className="border-b border-sus-900/10 bg-sus-50/50 p-4 sm:flex sm:items-center sm:justify-between">
          <div>
            <h3 className="font-semibold text-slate-900 flex items-center gap-2">
              <FileSpreadsheet className="h-4 w-4 text-teal" />
              Liberações da Competência ({competencia})
            </h3>
            <p className="text-xs text-ink/60 mt-0.5">
              Histórico de lotes, comprovantes de agendamento e prestação de contas por laboratório.
            </p>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => carregarDados(competencia)}
            className="mt-2 sm:mt-0 flex items-center gap-1.5"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Atualizar
          </Button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm text-slate-700">
            <thead className="bg-slate-50 border-b border-slate-200 text-xs font-semibold uppercase text-slate-600">
              <tr>
                <th className="px-4 py-3">Código do Lote</th>
                <th className="px-4 py-3">Data/Hora Emissão</th>
                <th className="px-4 py-3">Laboratório</th>
                <th className="px-4 py-3 text-center">Pacientes</th>
                <th className="px-4 py-3 text-center">Exames</th>
                <th className="px-4 py-3 text-right">Valor Consumido</th>
                <th className="px-4 py-3">Criado Por</th>
                <th className="px-4 py-3 text-right">Downloads / Ações</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {carregando ? (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center text-sm text-ink/60">
                    <Loader2 className="h-6 w-6 animate-spin mx-auto text-teal mb-2" />
                    Carregando lotes de exames...
                  </td>
                </tr>
              ) : lotes.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center text-sm text-ink/50">
                    Nenhum lote liberado nesta competência. Clique em "Liberar Exames da Fila" para iniciar.
                  </td>
                </tr>
              ) : (
                lotes.map((l) => (
                  <tr key={l.id} className="hover:bg-slate-50/70 transition-colors">
                    <td className="px-4 py-3 font-mono font-bold text-sus-950">
                      <span className="bg-sus-900/10 px-2 py-0.5 rounded text-xs">
                        {l.codigo_lote}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-xs text-ink/70">
                      {new Date(l.created_at).toLocaleString("pt-BR")}
                    </td>
                    <td className="px-4 py-3 font-medium text-slate-900">
                      {l.laboratorio_nome}
                    </td>
                    <td className="px-4 py-3 text-center font-bold text-slate-900">
                      {l.qtd_pacientes}
                    </td>
                    <td className="px-4 py-3 text-center text-xs">
                      {l.qtd_exames}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-bold text-teal">
                      {fmtMoeda(l.valor_consumido)}
                    </td>
                    <td className="px-4 py-3 text-xs text-ink/60 truncate max-w-xs">
                      {l.criado_por || "—"}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-1.5">
                        {/* Download Comprovantes ZIP */}
                        <Button
                          variant="outline"
                          size="sm"
                          className="h-8 px-2 text-xs border-emerald-300 text-emerald-800 hover:bg-emerald-50"
                          title="Baixar ZIP com Comprovantes de Todos os Pacientes"
                          onClick={() => handleBaixarArtefato(l.id, "comprovantes_zip", l.arquivo_comprovantes_nome || `comprovantes_${l.codigo_lote}.zip`)}
                        >
                          <Download className="h-3.5 w-3.5 mr-1 text-emerald-700" />
                          Comprovantes (.ZIP)
                        </Button>

                        {/* Download Excel XLSX */}
                        <Button
                          variant="outline"
                          size="sm"
                          className="h-8 px-2 text-xs border-sky-300 text-sky-800 hover:bg-sky-50"
                          title="Baixar Relatório em Planilha Excel"
                          onClick={() => handleBaixarArtefato(l.id, "relatorio_xlsx", l.arquivo_excel_nome || `relatorio_${l.codigo_lote}.xlsx`)}
                        >
                          <FileSpreadsheet className="h-3.5 w-3.5 mr-1 text-sky-700" />
                          Planilha (.XLSX)
                        </Button>

                        {/* Ver Detalhes */}
                        <button
                          onClick={() => handleVerDetalhesLote(l.id)}
                          className="p-1.5 rounded-lg text-slate-600 hover:bg-slate-100 transition"
                          title="Visualizar detalhes do lote"
                        >
                          <Eye className="h-4 w-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>

      {/* ==================================================================== */}
      {/* MODAL DEFINIR ORÇAMENTO (FILA SELECIONADA OU LEGADO) */}
      {/* ==================================================================== */}
      <Modal
        ref={modalOrcamentoRef}
        aberto={modalOrcamentoAberto}
        onClose={() => setModalOrcamentoAberto(false)}
        titulo={
          <span className="flex items-center gap-2">
            <Coins className="h-5 w-5 text-teal" />
            {modalOrcamentoModo === "fila"
              ? "Definir Verba Mensal da Fila"
              : "Definir Verba Compartilhada Legada"}
          </span>
        }
        descricao={
          modalOrcamentoModo === "fila"
            ? "A verba é exclusiva da fila selecionada e controla a liberação dos exames de sangue."
            : "Verba compartilhada usada apenas por filas que ainda não possuem teto próprio."
        }
        tamanho="md"
      >
        <form onSubmit={handleSalvarOrcamento} className="space-y-4">
          {erroOrcamento && (
            <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{erroOrcamento}</span>
            </div>
          )}

          <div>
            <Label>Competência Alvo (Mês/Ano)</Label>
            <Input value={competencia} disabled className="bg-slate-100 font-mono font-bold" />
          </div>

          {modalOrcamentoModo === "fila" ? (
            <div>
              <Label>Tipo de Fila</Label>
              <Input
                value={filaSelecionada?.nome || "Nenhuma fila selecionada"}
                disabled
                className="bg-slate-100 font-semibold"
              />
            </div>
          ) : (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
              Esta verba compartilhada é o teto legado do módulo laboratorial. Sempre que
              possível, defina um teto específico por fila para um controle mais preciso.
            </div>
          )}

          <div>
            <Label htmlFor="tetoInput">Verba Mensal Máxima (R$) *</Label>
            <div className="relative mt-1">
              <span className="absolute left-3.5 top-1/2 -translate-y-1/2 text-sm font-semibold text-slate-400">
                R$
              </span>
              <Input
                id="tetoInput"
                placeholder="Ex: 5000,00"
                value={valorTetoInput}
                onChange={(e) => setValorTetoInput(e.target.value)}
                className="pl-10 font-mono font-bold text-base"
                required
                autoFocus
              />
            </div>
            <p className="mt-1 text-xs text-ink/60">
              {modalOrcamentoModo === "fila"
                ? "Valor que a Secretaria autoriza gastar nesta fila de exames de sangue no mês."
                : "Valor compartilhado usado por filas sem teto próprio no mês."}
            </p>
          </div>

          <div>
            <Label htmlFor="obsInput">Observações ou Justificativa Administrativa</Label>
            <textarea
              id="obsInput"
              rows={2}
              value={obsOrcamentoInput}
              onChange={(e) => setObsOrcamentoInput(e.target.value)}
              placeholder="Ex: Dotação orçamentária Q4 / Contrato vigente com Laboratório"
              className="w-full rounded-xl border border-sus-900/15 p-2.5 text-sm outline-none focus:border-teal"
            />
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => void modalOrcamentoRef.current?.fecharProtegido()}
              disabled={salvandoOrcamento}
            >
              Cancelar
            </Button>
            <Button type="submit" disabled={salvandoOrcamento} className="bg-teal text-white hover:bg-teal-700">
              {salvandoOrcamento ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              Salvar Verba Mensal
            </Button>
          </div>
        </form>
      </Modal>

      {/* ==================================================================== */}
      {/* MODAL CONFIRMAR REMOÇÃO DE VAGAS DOS DIAS SELECIONADOS */}
      {/* ==================================================================== */}
      <Modal
        aberto={modalRemoverVagas}
        onClose={() => setModalRemoverVagas(false)}
        titulo="Remover liberação de vagas"
        descricao="As cotas dos dias selecionados serão removidas quando não houver agendamentos."
        tamanho="sm"
      >
        <div className="space-y-4">
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
            Você está removendo a liberação de <strong>{datasCalendarioSelecionadas.length} dia(s)</strong> da fila{" "}
            <strong>{filaSelecionada?.nome || "—"}</strong> no laboratório selecionado. Dias com
            agendamentos são preservados automaticamente.
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => setModalRemoverVagas(false)}
              disabled={removendoVagas}
            >
              Cancelar
            </Button>
            <Button
              type="button"
              onClick={handleRemoverVagas}
              disabled={removendoVagas}
              className="bg-rose-600 text-white hover:bg-rose-700"
            >
              {removendoVagas ? <Loader2 className="h-4 w-4 animate-spin" /> : <X className="h-4 w-4" />}
              Remover liberação
            </Button>
          </div>
        </div>
      </Modal>

      {/* ==================================================================== */}
      {/* MODAL WIZARD: ASSISTENTE DE LANÇAMENTO EM LOTE */}
      {/* ==================================================================== */}
      {wizardAberto && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 overflow-y-auto">
          <div className="w-full max-w-4xl rounded-2xl bg-white shadow-2xl border border-slate-200 flex flex-col max-h-[90vh] my-auto">
            {/* Cabeçalho do Wizard */}
            <div className="p-5 border-b border-slate-100 flex items-center justify-between bg-slate-50/70 rounded-t-2xl">
              <div>
                <h3 className="font-bold text-lg text-slate-900 flex items-center gap-2">
                  <Sparkles className="h-5 w-5 text-teal" />
                  Assistente de Liberação de Exames de Sangue
                </h3>
                <p className="text-xs text-ink/60 mt-0.5">
                  Competência: <strong>{competencia}</strong> · Fila:{" "}
                  <strong>{filaSelecionada?.nome || "—"}</strong> · Saldo disponível:{" "}
                  <strong className={saldoCor}>{temVerbaExibicao ? fmtMoeda(saldoExibicao ?? 0) : "Sem teto"}</strong>
                </p>
              </div>
              <button
                onClick={() => setWizardAberto(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-200"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {/* Stepper Visual */}
            <div className="grid grid-cols-4 border-b border-slate-200 bg-white text-xs font-semibold text-center">
              <div className={`p-3 flex items-center justify-center gap-1.5 border-b-2 ${
                etapaWizard === 1 ? "border-teal text-teal font-bold bg-teal/5" : "border-transparent text-slate-500"
              }`}>
                <span className="grid h-5 w-5 place-items-center rounded-full bg-current text-[10px] text-white font-bold">1</span>
                Configuração
              </div>
              <div className={`p-3 flex items-center justify-center gap-1.5 border-b-2 ${
                etapaWizard === 2 ? "border-teal text-teal font-bold bg-teal/5" : "border-transparent text-slate-500"
              }`}>
                <span className="grid h-5 w-5 place-items-center rounded-full bg-current text-[10px] text-white font-bold">2</span>
                Cálculo & Fila
              </div>
              <div className={`p-3 flex items-center justify-center gap-1.5 border-b-2 ${
                etapaWizard === 3 ? "border-teal text-teal font-bold bg-teal/5" : "border-transparent text-slate-500"
              }`}>
                <span className="grid h-5 w-5 place-items-center rounded-full bg-current text-[10px] text-white font-bold">3</span>
                Cotas de Vagas
              </div>
              <div className={`p-3 flex items-center justify-center gap-1.5 border-b-2 ${
                etapaWizard === 4 ? "border-teal text-teal font-bold bg-teal/5" : "border-transparent text-slate-500"
              }`}>
                <span className="grid h-5 w-5 place-items-center rounded-full bg-current text-[10px] text-white font-bold">4</span>
                Confirmação
              </div>
            </div>

            {/* Corpo do Wizard por Etapa */}
            <div className="p-6 overflow-y-auto flex-1 space-y-5">
              {/* ETAPA 1: CONFIGURAÇÃO */}
              {etapaWizard === 1 && (
                <div className="space-y-4">
                  {/* Seletor do Tipo de Fila (RBAC + contador de pendentes) */}
                  <div className="rounded-xl border border-teal/30 bg-teal/5 p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <Label className="flex items-center gap-2 text-slate-900 font-semibold">
                        <FlaskConical className="h-4 w-4 text-teal" />
                        Tipo de Fila de Exames de Sangue *
                      </Label>
                      <span className="text-[11px] font-semibold text-teal">
                        {filasLiberacao.length} fila(s) liberada(s) para o seu perfil
                      </span>
                    </div>

                    {filasLiberacao.length === 0 ? (
                      <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
                        Nenhum tipo de fila de exames de sangue está liberado para o seu usuário.
                        Solicite ao administrador a liberação em Configurações de Usuários.
                      </div>
                    ) : (
                      <>
                        <div className="relative">
                          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                          <Input
                            value={buscaFila}
                            onChange={(e) => setBuscaFila(e.target.value)}
                            placeholder="Pesquisar tipo de fila (ex: Rotina, Hiperdia)…"
                            className="pl-9 h-9 text-xs"
                          />
                        </div>

                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                          {filasFiltradas.map((fila) => {
                            const ativa = formFilaId === fila.fila_id;
                            return (
                              <button
                                key={fila.fila_id}
                                type="button"
                                onClick={() => selecionarFila(fila.fila_id)}
                                className={`flex items-center justify-between gap-3 rounded-xl border px-3 py-2.5 text-left transition ${
                                  ativa
                                    ? "border-teal bg-white shadow-sm ring-2 ring-teal/20"
                                    : "border-slate-200 bg-white/70 hover:border-teal/40 hover:bg-white"
                                }`}
                              >
                                <span className="min-w-0">
                                  <span className="block truncate text-sm font-bold text-slate-900">
                                    {fila.nome}
                                  </span>
                                  <span className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-ink/60">
                                    <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 font-semibold text-slate-700">
                                      <Users className="h-3 w-3" />
                                      {fila.pendentes} aguardando
                                    </span>
                                    <span>
                                      {fila.laboratorio_nomes.length} laboratório(s) autorizado(s)
                                    </span>
                                  </span>
                                </span>
                                {ativa && <CheckCircle2 className="h-5 w-5 shrink-0 text-teal" />}
                              </button>
                            );
                          })}
                          {filasFiltradas.length === 0 && (
                            <p className="col-span-full rounded-lg border border-slate-200 bg-white p-3 text-xs text-ink/60">
                              Nenhum tipo de fila encontrado para “{buscaFila}”.
                            </p>
                          )}
                        </div>

                        {filaSelecionada && (
                          <p className="rounded-lg bg-white/80 px-3 py-2 text-[11px] text-ink/70">
                            <strong className="text-slate-900">{filaSelecionada.nome}</strong>:{" "}
                            {filaSelecionada.pendentes} paciente(s) aguardando na fila. A prévia
                            considerará apenas estes pedidos e os laboratórios autorizados abaixo.
                          </p>
                        )}
                      </>
                    )}
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <Label className="flex items-center gap-2">
                        <Building2 className="h-4 w-4 text-teal" />
                        Laboratórios autorizados para a fila *
                      </Label>
                      <div className="mt-1 max-h-44 overflow-y-auto rounded-xl border border-slate-200 bg-white p-2 space-y-1">
                        {!formFilaId ? (
                          <p className="text-xs text-slate-500 p-2">
                            Selecione o tipo de fila para carregar os laboratórios autorizados.
                          </p>
                        ) : labsPermitidos.length === 0 ? (
                          <p className="text-xs text-rose-600 p-2">
                            Nenhum laboratório ativo está autorizado para este tipo de fila.
                            Ajuste a matriz de laboratórios da marcação/fila antes de liberar.
                          </p>
                        ) : (
                          labsPermitidos.map((lab) => {
                              const marcado = formLabIds.includes(lab.id);
                              return (
                                <label
                                  key={lab.id}
                                  className={`flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-sm ${
                                    marcado ? "bg-teal/10 text-slate-900" : "text-slate-600 hover:bg-slate-50"
                                  }`}
                                >
                                  <input
                                    type="checkbox"
                                    checked={marcado}
                                    onChange={() =>
                                      setFormLabIds((atual) =>
                                        marcado
                                          ? atual.filter((id) => id !== lab.id)
                                          : [...atual, lab.id]
                                      )
                                    }
                                    className="h-4 w-4 rounded border-slate-300 text-teal focus:ring-teal"
                                  />
                                  <span className="font-medium">{lab.nome}</span>
                                </label>
                              );
                            })
                        )}
                      </div>
                      <p className="mt-1 text-[11px] text-ink/60">
                        O sistema escolhe o laboratório com menos pacientes no dia e respeita a cota de vagas.
                      </p>
                    </div>

                    <div>
                      <Label>Valor a Liberar neste Lote (R$) *</Label>
                      <div className="relative mt-1">
                        <span className="absolute left-3.5 top-1/2 -translate-y-1/2 text-sm font-semibold text-slate-400">
                          R$
                        </span>
                        <Input
                          placeholder="Ex: 1000,00"
                          value={formValor}
                          onChange={(e) => setFormValor(e.target.value)}
                          className="pl-10 font-mono font-bold"
                        />
                      </div>
                      {temVerbaExibicao && (
                        <p className="mt-1 text-xs text-ink/60">
                          Saldo {verbaExibicao ? "da fila" : "compartilhado legado"} disponível:{" "}
                          <strong>{fmtMoeda(saldoExibicao ?? 0)}</strong>
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Seleção de Datas de Agendamento */}
                  <div className="rounded-xl border border-sus-900/10 p-4 bg-slate-50/50 space-y-3">
                    <Label className="flex items-center gap-2 text-slate-900 font-semibold">
                      <CalendarDays className="h-4 w-4 text-teal" />
                      Datas de Coleta e Agendamento
                    </Label>
                    <p className="text-[11px] text-ink/60">
                      Os pacientes serão divididos automaticamente entre estas datas e os
                      laboratórios marcados, respeitando as cotas de cada dia.
                    </p>

                    {/* Modo 1: Intervalo de Datas */}
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 items-end">
                      <div>
                        <span className="text-xs text-slate-500 block mb-1">De:</span>
                        <Input
                          type="date"
                          value={dataInicioIntervalo}
                          onChange={(e) => setDataInicioIntervalo(e.target.value)}
                          className="h-9 text-xs"
                        />
                      </div>
                      <div>
                        <span className="text-xs text-slate-500 block mb-1">Até:</span>
                        <Input
                          type="date"
                          value={dataFimIntervalo}
                          onChange={(e) => setDataFimIntervalo(e.target.value)}
                          className="h-9 text-xs"
                        />
                      </div>
                      <div>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={handleAdicionarIntervalo}
                          className="w-full h-9 text-xs"
                        >
                          Adicionar Intervalo
                        </Button>
                      </div>
                    </div>

                    <label className="flex items-center gap-2 text-xs text-slate-600">
                      <input
                        type="checkbox"
                        checked={pularFinsSemana}
                        onChange={(e) => setPularFinsSemana(e.target.checked)}
                        className="h-4 w-4 rounded border-slate-300 text-teal focus:ring-teal"
                      />
                      Ignorar sábados e domingos ao adicionar intervalos
                    </label>

                    {/* Modo 2: Data específica avulsa */}
                    <div className="flex items-center gap-2 pt-2 border-t border-slate-200/60">
                      <div className="flex-1">
                        <span className="text-xs text-slate-500 block mb-1">Ou adicione dia específico:</span>
                        <Input
                          type="date"
                          value={novaDataInput}
                          onChange={(e) => setNovaDataInput(e.target.value)}
                          className="h-9 text-xs"
                        />
                      </div>
                      <div className="pt-5">
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          onClick={handleAdicionarData}
                          className="h-9 text-xs"
                        >
                          Adicionar Dia
                        </Button>
                      </div>
                    </div>

                    {/* Chips de datas selecionadas */}
                    <div className="pt-2">
                      <span className="text-xs font-semibold text-slate-600 block mb-1.5">
                        Datas Selecionadas ({formDatas.length}):
                      </span>
                      {formDatas.length === 0 ? (
                        <p className="text-xs text-rose-600 font-medium italic">
                          Nenhuma data adicionada ainda.
                        </p>
                      ) : (
                        <div className="flex flex-wrap gap-1.5 max-h-32 overflow-y-auto p-1 bg-white rounded-lg border border-slate-200">
                          {formDatas.map((d) => (
                            <span
                              key={d}
                              className="inline-flex items-center gap-1 rounded-md bg-teal/10 px-2 py-1 text-xs font-mono font-semibold text-teal border border-teal/20"
                            >
                              {fmtDataBr(d)}
                              <button
                                type="button"
                                onClick={() => handleRemoverData(d)}
                                className="text-teal hover:text-rose-600"
                              >
                                <X className="h-3 w-3" />
                              </button>
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-white p-4">
                    <Label>Profissional Solicitante do Lote</Label>
                    <div className="mt-1 flex flex-col gap-2 sm:flex-row">
                      <Select
                        value={formMedicoId}
                        onChange={(e) => setFormMedicoId(e.target.value ? Number(e.target.value) : "")}
                        className="flex-1"
                      >
                        <option value="">Manter profissional original de cada solicitação</option>
                        {medicos.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.nome}{m.crm ? ` · CRM ${m.crm}` : ""}{m.cbo_codigo ? ` · CBO ${m.cbo_codigo}` : ""}
                          </option>
                        ))}
                      </Select>
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => setModalNovoMedico(true)}
                        className="shrink-0"
                      >
                        <Plus className="h-4 w-4" /> Novo profissional
                      </Button>
                    </div>
                    <p className="mt-1 text-[11px] text-ink/60">
                      Quando selecionado, este profissional será registrado como solicitante de todos os pedidos do lote.
                    </p>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <Label>Horário Padrão de Recepção/Coleta</Label>
                      <Input
                        type="time"
                        value={formHora}
                        onChange={(e) => setFormHora(e.target.value)}
                        className="mt-1"
                      />
                    </div>
                    <div>
                      <Label>Observações do Lote (Opcional)</Label>
                      <Input
                        placeholder="Ex: Liberação prioritária para pacientes do PSF Centro"
                        value={formObs}
                        onChange={(e) => setFormObs(e.target.value)}
                        className="mt-1"
                      />
                    </div>
                  </div>
                </div>
              )}

              {/* ETAPA 2: PROCESSAMENTO E CÁLCULO DA FILA */}
              {etapaWizard === 2 && previaResultado && (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-center gap-2 rounded-xl border border-teal/25 bg-teal/5 px-4 py-2.5 text-xs">
                    <FlaskConical className="h-4 w-4 text-teal" />
                    <span className="font-semibold text-slate-900">
                      Tipo de fila liberado: {previaResultado.fila_nome || filaSelecionada?.nome || "—"}
                    </span>
                    {filaSelecionada && (
                      <span className="rounded-full bg-white px-2 py-0.5 font-bold text-teal">
                        {filaSelecionada.pendentes} aguardando na fila
                      </span>
                    )}
                  </div>

                  {/* Resumo Financeiro da Prévia */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 bg-slate-50 p-4 rounded-xl border border-slate-200 text-xs">
                    <div>
                      <span className="text-slate-500 block">Valor Solicitado:</span>
                      <strong className="text-sm font-mono text-slate-900">{fmtMoeda(previaResultado.valor_solicitado)}</strong>
                    </div>
                    <div>
                      <span className="text-slate-500 block">Total Calculado:</span>
                      <strong className="text-sm font-mono text-teal">{fmtMoeda(previaResultado.valor_consumido_estimado)}</strong>
                    </div>
                    <div>
                      <span className="text-slate-500 block">Pacientes Contemplados:</span>
                      <strong className="text-sm text-slate-900">{previaResultado.total_pacientes_contemplados}</strong>
                    </div>
                    <div>
                      <span className="text-slate-500 block">Total de Exames:</span>
                      <strong className="text-sm text-slate-900">{previaResultado.total_exames_contemplados}</strong>
                    </div>
                  </div>

                  {previaResultado.motivos_bloqueio.length > 0 && (
                    <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 space-y-1">
                      <div className="font-bold flex items-center gap-1.5">
                        <AlertTriangle className="h-4 w-4 text-amber-700" />
                        Avisos e Restrições Detectadas:
                      </div>
                      <ul className="list-disc pl-5 space-y-0.5">
                        {previaResultado.motivos_bloqueio.map((m, idx) => (
                          <li key={idx}>{m}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Resumo do gasto por laboratório */}
                  {(previaResultado.laboratorios || []).length > 0 && (
                    <div>
                      <h4 className="text-xs font-semibold text-slate-700 uppercase tracking-wider mb-2">
                        Gasto e distribuição por laboratório:
                      </h4>
                      <div className="overflow-x-auto border border-slate-200 rounded-xl">
                        <table className="w-full text-left text-xs">
                          <thead className="bg-slate-100 border-b border-slate-200 font-semibold text-slate-700">
                            <tr>
                              <th className="px-3 py-2">Laboratório</th>
                              <th className="px-3 py-2 text-center">Pacientes</th>
                              <th className="px-3 py-2 text-center">Exames</th>
                              <th className="px-3 py-2 text-right">Custo</th>
                              <th className="px-3 py-2">Contrato</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {(previaResultado.laboratorios || []).map((lab) => (
                              <tr key={lab.laboratorio_id} className="hover:bg-slate-50">
                                <td className="px-3 py-2 font-medium text-slate-900">{lab.laboratorio_nome}</td>
                                <td className="px-3 py-2 text-center font-bold text-teal">{lab.pacientes}</td>
                                <td className="px-3 py-2 text-center">{lab.exames}</td>
                                <td className="px-3 py-2 text-right font-mono font-bold">{fmtMoeda(lab.valor)}</td>
                                <td className="px-3 py-2 text-[11px] text-slate-600">
                                  {lab.contrato_numero ? (
                                    <span>
                                      {lab.contrato_numero}
                                      {lab.contrato_saldo !== null && lab.contrato_saldo !== undefined
                                        ? ` · saldo ${fmtMoeda(lab.contrato_saldo)}`
                                        : ""}
                                    </span>
                                  ) : (
                                    <span className="text-amber-700">Sem contrato ativo — usa valor combinado/SIGTAP</span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {/* Tabela de Pacientes Contemplados */}
                  <div>
                    <h4 className="text-xs font-semibold text-slate-700 uppercase tracking-wider mb-2">
                      Fila Prioritária Selecionada (Ordenação Cronológica e Clínica):
                    </h4>
                    <div className="max-h-72 overflow-y-auto border border-slate-200 rounded-xl">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-100 border-b border-slate-200 font-semibold text-slate-700 sticky top-0">
                          <tr>
                            <th className="px-3 py-2">Prontuário / Paciente</th>
                            <th className="px-3 py-2">Prioridade</th>
                            <th className="px-3 py-2">Data Solicitação</th>
                            <th className="px-3 py-2">Laboratório</th>
                            <th className="px-3 py-2">Dia Alocado</th>
                            <th className="px-3 py-2">Procedimentos</th>
                            <th className="px-3 py-2 text-right">Custo Total</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {previaResultado.pacientes.map((p) => (
                            <tr key={p.fila_id} className="hover:bg-slate-50">
                              <td className="px-3 py-2 font-medium">
                                <div className="font-semibold text-slate-900">{p.paciente_nome}</div>
                                <div className="text-[11px] text-slate-500 font-mono">
                                  {p.paciente_prontuario} · CPF: {p.paciente_cpf || "—"}
                                </div>
                              </td>
                              <td className="px-3 py-2">
                                <span className={`px-2 py-0.5 rounded-full font-bold text-[10px] ${
                                  p.prioridade === "urgente"
                                    ? "bg-rose-100 text-rose-800"
                                    : p.prioridade === "alta"
                                    ? "bg-amber-100 text-amber-800"
                                    : "bg-slate-100 text-slate-700"
                                }`}>
                                  {p.prioridade.toUpperCase()}
                                </span>
                              </td>
                              <td className="px-3 py-2 text-slate-600">
                                {fmtDataBr(p.data_solicitacao)}
                              </td>
                              <td className="px-3 py-2 text-[11px] font-medium text-slate-700">
                                {p.laboratorio_nome || "—"}
                              </td>
                              <td className="px-3 py-2 font-mono font-semibold text-teal">
                                {fmtDataBr(p.data_agendada_sugerida || "")}
                              </td>
                              <td
                                className="px-3 py-2 max-w-xs truncate text-[11px] text-slate-600"
                                title={p.procedimentos
                                  .map((pr) =>
                                    pr.quantidade && pr.quantidade > 1
                                      ? `${pr.quantidade}x ${pr.descricao}`
                                      : pr.descricao
                                  )
                                  .join(" | ")}
                              >
                                {p.procedimentos.map((pr) => pr.descricao).join(", ")}
                              </td>
                              <td className="px-3 py-2 text-right font-mono font-bold text-slate-900">
                                {fmtMoeda(p.valor_total)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </div>
              )}

              {/* ETAPA 3: REVISÃO E ALERTAS DE VAGAS */}
              {etapaWizard === 3 && previaResultado && (
                <div className="space-y-4">
                  <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
                    <h4 className="font-bold text-sm text-slate-900 flex items-center gap-2">
                      <Ticket className="h-4 w-4 text-teal" />
                      Cruzamento de Pacientes com Cotas de Vagas do Laboratório
                    </h4>
                    <p className="text-xs text-ink/70 mt-1">
                      O sistema distribui os {previaResultado.total_pacientes_contemplados} pacientes entre as datas selecionadas e verifica a disponibilidade de vagas.
                    </p>
                  </div>

                  {/* Alerta de Déficit de Vagas (Bloqueante) */}
                  {previaResultado.tem_deficit_vagas ? (
                    <div className="p-4 rounded-xl bg-rose-50 border border-rose-300 text-rose-900 space-y-2">
                      <div className="flex items-center gap-2 font-bold text-sm text-rose-800">
                        <AlertCircle className="h-5 w-5 text-rose-600 shrink-0" />
                        Bloqueio: Faltam vagas para alocar todos os exames selecionados
                      </div>
                      <p className="text-xs">
                        Déficit total identificado: <strong>{previaResultado.deficit_total_vagas} vaga(s)</strong>.
                        O agendamento atômico não pode ser confirmado até que haja cotas suficientes em todas as datas.
                      </p>
                      <div className="text-xs bg-white/70 p-2.5 rounded-lg border border-rose-200">
                        <strong>Ação sugerida:</strong> {previaResultado.sugestao_acao}
                      </div>
                    </div>
                  ) : (
                    <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 flex items-center gap-3">
                      <CheckCircle2 className="h-6 w-6 text-emerald-600 shrink-0" />
                      <div className="text-xs">
                        <div className="font-bold text-sm">Cotas de Vagas Validadas com Sucesso!</div>
                        Todas as datas possuem vagas suficientes para a alocação dos exames.
                      </div>
                    </div>
                  )}

                  {/* Alerta de Dias Ignorados Automaticamente por Falta de Vagas */}
                  {previaResultado.dias_ignorados_sem_vaga && previaResultado.dias_ignorados_sem_vaga.length > 0 && (
                    <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-300 text-amber-900 text-xs space-y-1.5">
                      <div className="flex items-center gap-2 font-bold text-amber-800">
                        <AlertCircle className="h-4 w-4 text-amber-600 shrink-0" />
                        Dias ignorados automaticamente (sem vagas abertas no laboratório ou bloqueados):
                      </div>
                      <p className="text-[11px] text-amber-800/90">
                        {previaResultado.motivo_dias_ignorados || "O sistema ignorou automaticamente os dias sem vagas para proteger a cota do laboratório."}
                      </p>
                      <div className="flex flex-wrap gap-1.5 pt-0.5">
                        {previaResultado.dias_ignorados_sem_vaga.map((d, i) => (
                          <span key={i} className="px-2 py-0.5 rounded-md bg-white border border-amber-300 text-amber-900 font-mono text-[11px] font-semibold">
                            {d}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Tabela de Distribuição Diária */}
                  <div className="overflow-x-auto border border-slate-200 rounded-xl">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-100 border-b border-slate-200 font-semibold text-slate-700">
                        <tr>
                          <th className="px-3 py-2.5">Laboratório</th>
                          <th className="px-3 py-2.5">Data Agendada</th>
                          <th className="px-3 py-2.5 text-center">Pacientes Alocados</th>
                          <th className="px-3 py-2.5 text-right">Custo do Dia</th>
                          <th className="px-3 py-2.5 text-center">Vagas Totais</th>
                          <th className="px-3 py-2.5 text-center">Vagas Ocupadas</th>
                          <th className="px-3 py-2.5 text-center">Vagas Livres</th>
                          <th className="px-3 py-2.5 text-center">Situação da Cota</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {previaResultado.distribuicao_dias.map((d) => (
                          <tr
                            key={`${d.laboratorio_id || 0}-${String(d.data)}`}
                            className={d.status !== "ok" ? "bg-rose-50/50" : "hover:bg-slate-50"}
                          >
                            <td className="px-3 py-2.5 font-medium text-slate-900">
                              {d.laboratorio_nome || "—"}
                            </td>
                            <td className="px-3 py-2.5 font-bold font-mono text-slate-900">
                              {fmtDataBr(String(d.data))}
                            </td>
                            <td className="px-3 py-2.5 text-center font-bold text-teal">
                              {d.pacientes_alocados}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono font-semibold">
                              {fmtMoeda(d.valor_dia)}
                            </td>
                            <td className="px-3 py-2.5 text-center text-slate-600">
                              {d.vagas_totais}
                            </td>
                            <td className="px-3 py-2.5 text-center text-slate-600">
                              {d.vagas_ocupadas}
                            </td>
                            <td className="px-3 py-2.5 text-center font-bold">
                              {d.vagas_livres}
                            </td>
                            <td className="px-3 py-2.5 text-center">
                              {d.status === "ok" ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                                  <Check className="h-3 w-3" /> Cota Suficiente
                                </span>
                              ) : d.status === "sem_vaga_cadastrada" ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                                  <AlertCircle className="h-3 w-3" /> Sem Cotas no Lab
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                                  <AlertCircle className="h-3 w-3" /> Déficit de {d.deficit} vaga(s)
                                </span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* ETAPA 4: CONFIRMAÇÃO E CELEBRAÇÃO */}
              {etapaWizard === 4 && loteSucesso && (
                <div className="py-4 space-y-5">
                  <div className="text-center space-y-2">
                    <div className="grid h-16 w-16 place-items-center rounded-2xl bg-emerald-100 text-emerald-700 mx-auto">
                      <CheckCircle2 className="h-10 w-10" />
                    </div>
                    <h3 className="text-xl font-bold text-slate-900">
                      Exames liberados com sucesso!
                    </h3>
                    <p className="text-xs text-ink/70 max-w-xl mx-auto">
                      <strong>{lotesDoResultado.reduce((s, l) => s + l.qtd_pacientes, 0)} pacientes</strong>{" "}
                      agendados em{" "}
                      <strong>{lotesDoResultado.length} laboratório(s)</strong>, totalizando{" "}
                      <strong>{lotesDoResultado.reduce((s, l) => s + l.qtd_exames, 0)} exames</strong> e{" "}
                      <strong>{fmtMoeda(lotesDoResultado.reduce((s, l) => s + l.valor_consumido, 0))}</strong>.
                    </p>
                  </div>

                  <div className="flex flex-col items-center gap-2 rounded-xl border border-teal/30 bg-teal/5 p-3 text-center sm:flex-row sm:justify-between sm:text-left">
                    <div>
                      <p className="font-display text-sm font-bold text-sus-950">
                        Entrega operacional dos comprovantes
                      </p>
                      <p className="text-[11px] text-ink/60">
                        Imprima todos os comprovantes em A4 ou gere os resumos com códigos SIGTAP por PSF.
                      </p>
                    </div>
                    <Button
                      type="button"
                      onClick={() =>
                        abrirEntregaOperacional(
                          lotesDoResultado,
                          "Confirmação da liberação"
                        )
                      }
                      className="bg-sus-900 text-white hover:bg-sus-800 flex items-center gap-1.5"
                    >
                      <FileText className="h-4 w-4" />
                      Entrega Operacional / Comprovantes por PSF
                    </Button>
                  </div>

                  <div className="space-y-3">
                    {lotesDoResultado.map((l) => (
                      <div key={l.id} className="rounded-xl border border-slate-200 bg-slate-50/60 p-3">
                        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                          <div>
                            <div className="text-sm font-bold text-slate-900">{l.laboratorio_nome}</div>
                            <div className="text-xs text-ink/60 font-mono">
                              {l.codigo_lote} · {l.qtd_pacientes} paciente(s) · {l.qtd_exames} exame(s) ·{" "}
                              {fmtMoeda(l.valor_consumido)}
                            </div>
                          </div>
                          <div className="flex flex-wrap gap-2">
                            <Button
                              size="sm"
                              onClick={() => handleBaixarArtefato(l.id, "comprovantes_zip", l.arquivo_comprovantes_nome || `comprovantes_${l.codigo_lote}.zip`)}
                              className="bg-emerald-700 hover:bg-emerald-800 text-white flex items-center gap-1.5"
                            >
                              <Download className="h-3.5 w-3.5" />
                              Comprovantes (.ZIP)
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => handleBaixarArtefato(l.id, "relatorio_xlsx", l.arquivo_excel_nome || `relatorio_${l.codigo_lote}.xlsx`)}
                              className="border-sky-300 text-sky-800 hover:bg-sky-50 flex items-center gap-1.5"
                            >
                              <FileSpreadsheet className="h-3.5 w-3.5 text-sky-600" />
                              Planilha (.XLSX)
                            </Button>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Rodapé com Navegação do Wizard */}
            <div className="p-4 border-t border-slate-100 flex items-center justify-between bg-slate-50/50 rounded-b-2xl">
              <div>
                {etapaWizard > 1 && etapaWizard < 4 && (
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setEtapaWizard((prev) => (prev - 1) as any)}
                    disabled={consolidandoLote}
                    className="flex items-center gap-1.5"
                  >
                    <ArrowLeft className="h-4 w-4" />
                    Voltar
                  </Button>
                )}
              </div>

              <div className="flex items-center gap-2">
                {etapaWizard === 1 && (
                  <Button
                    onClick={handleCalcularPrevia}
                    disabled={calculandoPrevia || !formFilaId || formLabIds.length === 0}
                    className="bg-teal hover:bg-teal-700 text-white flex items-center gap-1.5"
                  >
                    {calculandoPrevia ? <Loader2 className="h-4 w-4 animate-spin mr-1" /> : null}
                    Calcular Prévia do Lote
                    <ArrowRight className="h-4 w-4" />
                  </Button>
                )}

                {etapaWizard === 2 && (
                  <Button
                    onClick={() => setEtapaWizard(3)}
                    className="bg-teal hover:bg-teal-700 text-white flex items-center gap-1.5"
                  >
                    Revisar Cotas de Vagas
                    <ArrowRight className="h-4 w-4" />
                  </Button>
                )}

                {etapaWizard === 3 && (
                  <Button
                    onClick={handleConfirmarConsolidacao}
                    disabled={!formFilaId || previaResultado?.bloqueado || consolidandoLote}
                    className="bg-emerald-700 hover:bg-emerald-800 text-white flex items-center gap-2 shadow-xs disabled:opacity-50"
                  >
                    {consolidandoLote ? <Loader2 className="h-4 w-4 animate-spin mr-1" /> : <CheckCircle2 className="h-4 w-4" />}
                    Confirmar Agendamento Atômico
                  </Button>
                )}

                {etapaWizard === 4 && (
                  <Button
                    onClick={() => setWizardAberto(false)}
                    className="bg-teal hover:bg-teal-700 text-white"
                  >
                    Concluir e Fechar
                  </Button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ==================================================================== */}
      {/* MODAL DETALHES DO LOTE */}
      {/* ==================================================================== */}
      {loteDetalhe && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 overflow-y-auto">
          <div className="w-full max-w-3xl rounded-2xl bg-white shadow-2xl border border-slate-200 flex flex-col max-h-[85vh] my-auto">
            <div className="p-5 border-b border-slate-100 flex items-center justify-between bg-slate-50/70 rounded-t-2xl">
              <div>
                <h3 className="font-bold text-lg text-slate-900 flex items-center gap-2">
                  <FileText className="h-5 w-5 text-teal" />
                  Detalhes do Lote: {loteDetalhe.codigo_lote}
                </h3>
                <p className="text-xs text-ink/60 mt-0.5">
                  Emitido em {new Date(loteDetalhe.created_at).toLocaleString("pt-BR")} por {loteDetalhe.criado_por}
                </p>
              </div>
              <button
                onClick={() => setLoteDetalhe(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-200"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="p-6 overflow-y-auto space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 bg-slate-50 p-4 rounded-xl border border-slate-200 text-xs">
                <div>
                  <span className="text-slate-500 block">Laboratório:</span>
                  <strong className="text-slate-900">{loteDetalhe.laboratorio_nome}</strong>
                </div>
                <div>
                  <span className="text-slate-500 block">Total Consumido:</span>
                  <strong className="text-teal font-mono">{fmtMoeda(loteDetalhe.valor_consumido)}</strong>
                </div>
                <div>
                  <span className="text-slate-500 block">Pacientes:</span>
                  <strong className="text-slate-900">{loteDetalhe.qtd_pacientes}</strong>
                </div>
                <div>
                  <span className="text-slate-500 block">Total Exames:</span>
                  <strong className="text-slate-900">{loteDetalhe.qtd_exames}</strong>
                </div>
              </div>

              {/* Botões de Download */}
              <div className="flex gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => handleBaixarArtefato(loteDetalhe.id, "comprovantes_zip", loteDetalhe.arquivo_comprovantes_nome || `comprovantes_${loteDetalhe.codigo_lote}.zip`)}
                  className="text-xs text-emerald-800 border-emerald-300 hover:bg-emerald-50 flex items-center gap-1.5"
                >
                  <Download className="h-3.5 w-3.5" />
                  Baixar Comprovantes (.ZIP)
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => handleBaixarArtefato(loteDetalhe.id, "relatorio_xlsx", loteDetalhe.arquivo_excel_nome || `relatorio_${loteDetalhe.codigo_lote}.xlsx`)}
                  className="text-xs text-sky-800 border-sky-300 hover:bg-sky-50 flex items-center gap-1.5"
                >
                  <FileSpreadsheet className="h-3.5 w-3.5" />
                  Baixar Planilha (.XLSX)
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    abrirEntregaOperacional([loteDetalhe], `Lote ${loteDetalhe.codigo_lote}`)
                  }
                  className="text-xs text-teal border-teal/40 hover:bg-teal/5 flex items-center gap-1.5"
                  title="Abrir a entrega operacional com comprovantes e resumos por PSF deste lote"
                >
                  <FileText className="h-3.5 w-3.5" />
                  Entrega Operacional / Comprovantes por PSF
                </Button>
              </div>

              {/* Lista de Pacientes do Lote */}
              <div>
                <h4 className="text-xs font-semibold text-slate-700 uppercase tracking-wider mb-2">
                  Pacientes Contemplados no Lote:
                </h4>
                <div className="border border-slate-200 rounded-xl overflow-hidden max-h-64 overflow-y-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-100 border-b border-slate-200 font-semibold text-slate-700 sticky top-0">
                      <tr>
                        <th className="px-3 py-2">Ordem</th>
                        <th className="px-3 py-2">Paciente / Prontuário</th>
                        <th className="px-3 py-2">Data Agendada</th>
                        <th className="px-3 py-2">Exames</th>
                        <th className="px-3 py-2 text-right">Valor</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {(loteDetalhe.itens || []).map((it) => (
                        <tr key={it.id} className="hover:bg-slate-50">
                          <td className="px-3 py-2 font-mono text-slate-500">#{it.ordem_selecao}</td>
                          <td className="px-3 py-2">
                            <div className="font-semibold text-slate-900">{it.paciente_nome}</div>
                            <div className="text-[11px] text-slate-500 font-mono">{it.paciente_prontuario}</div>
                          </td>
                          <td className="px-3 py-2 font-mono">{fmtDataBr(it.data_agendada)}</td>
                          <td
                            className="px-3 py-2 max-w-xs truncate text-[11px] text-slate-600"
                            title={(it.exames || [])
                              .map((e: any) =>
                                e.quantidade && e.quantidade > 1
                                  ? `${e.quantidade}x ${e.descricao || e.codigo}`
                                  : e.descricao || e.codigo
                              )
                              .join(" | ")}
                          >
                            {(it.exames || []).map((e: any) => e.descricao || e.codigo).join(", ")}
                          </td>
                          <td className="px-3 py-2 text-right font-mono font-bold text-slate-900">
                            {fmtMoeda(it.valor_consumido)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div className="p-4 border-t border-slate-100 flex justify-end bg-slate-50/50 rounded-b-2xl">
              <Button onClick={() => setLoteDetalhe(null)} variant="outline">
                Fechar
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* ENTREGA OPERACIONAL: COMPROVANTES POR PSF */}
      {entregaAberta && entregaLoteIds.length > 0 && (
        <ComprovantesLoteModal
          loteIds={entregaLoteIds}
          descricao={entregaDescricao}
          onClose={() => setEntregaAberta(false)}
        />
      )}

      {/* CADASTRO RÁPIDO DE MÉDICO NO LANÇAMENTO EM LOTE */}
      {modalNovoMedico && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl border border-slate-200">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="font-bold text-base text-slate-900 flex items-center gap-2">
                <Stethoscope className="h-5 w-5 text-teal" /> Cadastrar profissional solicitante
              </h3>
              <button onClick={() => setModalNovoMedico(false)} className="p-1 rounded-lg text-slate-400 hover:bg-slate-100">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleCriarMedico} className="mt-4 space-y-3">
              <div>
                <Label>Nome completo *</Label>
                <Input
                  value={novoMedico.nome}
                  onChange={(e) => setNovoMedico({ ...novoMedico, nome: e.target.value })}
                  placeholder="Ex: Dra. Maria da Silva"
                  required
                  autoFocus
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label>CRM</Label>
                  <Input
                    value={novoMedico.crm}
                    onChange={(e) => setNovoMedico({ ...novoMedico, crm: e.target.value })}
                    placeholder="Ex: 12345"
                  />
                </div>
                <div>
                  <Label>CBO</Label>
                  <Input
                    value={novoMedico.cbo_codigo}
                    onChange={(e) => setNovoMedico({ ...novoMedico, cbo_codigo: e.target.value })}
                    placeholder="Ex: 225125"
                    maxLength={10}
                  />
                </div>
              </div>
              <div>
                <Label>Especialidade</Label>
                <Input
                  value={novoMedico.especialidade}
                  onChange={(e) => setNovoMedico({ ...novoMedico, especialidade: e.target.value })}
                  placeholder="Ex: Clínica Geral"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <Button type="button" variant="outline" onClick={() => setModalNovoMedico(false)}>
                  Cancelar
                </Button>
                <Button type="submit" disabled={salvandoMedico} className="bg-teal text-white">
                  {salvandoMedico ? <Loader2 className="h-4 w-4 animate-spin mr-1" /> : <Plus className="h-4 w-4 mr-1" />}
                  Salvar e selecionar
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
