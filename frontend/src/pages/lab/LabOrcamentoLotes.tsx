import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Building2,
  Calendar,
  CalendarDays,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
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
  User,
  Users,
  Wallet,
  X,
} from "lucide-react";
import {
  labBaixarArtefato,
  labCalcularPreviaLote,
  labConsolidarLote,
  labDefinirOrcamento,
  labListarLotes,
  labListarOrcamentos,
  labListarFilasLiberacao,
  labObterLote,
  labObterOrcamento,
  labsListar,
  labCriarMedicoSolicitante,
  listarMedicos,
  type LabFilaLiberacao,
  type LabLote,
  type LabLotePrevia,
  type LabOrcamento,
  type Laboratorio,
  type Medico,
} from "../../services/api";
import { Button, Card, Input, Label, Select } from "../../components/ui/primitives";
import MonthPicker from "../../components/MonthPicker";
import { useAuth } from "../../hooks/useAuth";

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

export default function LabOrcamentoLotes() {
  const { user } = useAuth();
  const [competencia, setCompetencia] = useState<string>(getMesAtualIso());
  const [orcamento, setOrcamento] = useState<LabOrcamento | null>(null);
  const [lotes, setLotes] = useState<LabLote[]>([]);
  const [laboratorios, setLaboratorios] = useState<Laboratorio[]>([]);
  const [filasLiberacao, setFilasLiberacao] = useState<LabFilaLiberacao[]>([]);
  const [medicos, setMedicos] = useState<Medico[]>([]);
  const [carregando, setCarregando] = useState<boolean>(true);
  const [erroMsg, setErroMsg] = useState<string>("");

  // Modal Definir Orçamento
  const [modalOrcamentoAberto, setModalOrcamentoAberto] = useState<boolean>(false);
  const [valorTetoInput, setValorTetoInput] = useState<string>("");
  const [obsOrcamentoInput, setObsOrcamentoInput] = useState<string>("");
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

  // Prévia e Consolidação
  const [calculandoPrevia, setCalculandoPrevia] = useState<boolean>(false);
  const [previaResultado, setPreviaResultado] = useState<LabLotePrevia | null>(null);
  const [consolidandoLote, setConsolidandoLote] = useState<boolean>(false);
  const [loteSucesso, setLoteSucesso] = useState<LabLote | null>(null);

  // Modal Visualizar Detalhes do Lote
  const [loteDetalhe, setLoteDetalhe] = useState<LabLote | null>(null);
  const [carregandoDetalhe, setCarregandoDetalhe] = useState<boolean>(false);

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

  // Navegação de mês
  const navegarMes = (delta: number) => {
    const [yStr, mStr] = competencia.split("-");
    const d = new Date(parseInt(yStr, 10), parseInt(mStr, 10) - 1 + delta, 1);
    const novoY = d.getFullYear();
    const novoM = String(d.getMonth() + 1).padStart(2, "0");
    setCompetencia(`${novoY}-${novoM}`);
  };

  // Salvar Orçamento Mensal
  const handleSalvarOrcamento = async (e: React.FormEvent) => {
    e.preventDefault();
    const num = parseFloat(valorTetoInput.replace(",", "."));
    if (isNaN(num) || num < 0) {
      alert("Informe um valor numérico válido para o teto financeiro.");
      return;
    }
    setSalvandoOrcamento(true);
    try {
      const salvo = await labDefinirOrcamento({
        competencia,
        teto_mensal: num,
        observacoes: obsOrcamentoInput,
      });
      setOrcamento(salvo);
      setModalOrcamentoAberto(false);
      setValorTetoInput("");
      setObsOrcamentoInput("");
    } catch (err: any) {
      alert(err?.response?.data?.detail || "Erro ao salvar teto mensal.");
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
    // Se o usuário só pode liberar uma fila, ela já vem selecionada.
    const filaUnica = filasLiberacao.length === 1 ? filasLiberacao[0] : null;
    setFormFilaId(filaUnica ? filaUnica.fila_id : "");
    const idsPermitidos = filaUnica ? new Set(filaUnica.laboratorio_ids || []) : null;
    // Todos os laboratórios autorizados começam selecionados: a distribuição
    // automática decide qual recebe cada paciente conforme as cotas do dia.
    setFormLabIds(
      laboratorios
        .filter((l) => l.ativo && (!idsPermitidos || idsPermitidos.has(l.id)))
        .map((l) => l.id)
    );
    setFormValor("");
    setFormDatas([]);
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
      const blob = await labBaixarArtefato(loteId, tipo);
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
    if (!orcamento) return "text-slate-600";
    if (orcamento.saldo_disponivel <= 0) return "text-rose-600";
    if (orcamento.percentual_consumido > 80) return "text-amber-600";
    return "text-emerald-700";
  }, [orcamento]);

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
          {/* Seletor de Competência (Mês/Ano) */}
          <MonthPicker value={competencia} onChange={setCompetencia} align="right" />

          <Button
            variant="outline"
            onClick={() => {
              setValorTetoInput(orcamento?.teto_mensal ? String(orcamento.teto_mensal) : "");
              setObsOrcamentoInput(orcamento?.observacoes || "");
              setModalOrcamentoAberto(true);
            }}
            className="flex items-center gap-1.5"
          >
            <Wallet className="h-4 w-4 text-teal" />
            {orcamento ? "Ajustar Verba Mensal" : "Definir Verba Mensal"}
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

      {/* Cards de Indicadores do Mês */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        {/* Card 1: Teto Mensal */}
        <Card className="p-5 border-sus-900/10 shadow-xs relative overflow-hidden">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-ink/60 uppercase tracking-wider">
              Verba Mensal ({competencia})
            </span>
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-teal/10 text-teal">
              <Coins className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-3 text-2xl font-bold font-mono text-slate-900">
            {orcamento ? fmtMoeda(orcamento.teto_mensal) : "Não definido"}
          </div>
          <div className="mt-2 text-xs text-ink/60 flex items-center gap-1">
            {orcamento ? (
              <span>Atualizado por: {orcamento.atualizado_por || "Secretaria de Saúde"}</span>
            ) : (
              <span className="text-amber-700 font-medium">Defina a verba mensal para controlar a liberação</span>
            )}
          </div>
        </Card>

        {/* Card 2: Valor Consumido */}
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
            {fmtMoeda(orcamento?.valor_consumido || 0)}
          </div>
          <div className="mt-2">
            <div className="flex items-center justify-between text-xs text-ink/60 mb-1">
              <span>{orcamento?.lotes_count || lotes.length} lote(s) consolidado(s)</span>
              <span className="font-semibold">{orcamento?.percentual_consumido || 0}%</span>
            </div>
            <div className="h-1.5 w-full bg-slate-100 rounded-full overflow-hidden">
              <div
                className="h-full bg-teal transition-all duration-500"
                style={{ width: `${Math.min(100, orcamento?.percentual_consumido || 0)}%` }}
              />
            </div>
            <p className="mt-2 text-[11px] text-ink/60">
              Inclui as liberações em lote e os agendamentos individuais feitos pela fila.
            </p>
          </div>
        </Card>

        {/* Card 3: Saldo Disponível */}
        <Card className="p-5 border-sus-900/10 shadow-xs relative overflow-hidden">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-ink/60 uppercase tracking-wider">
              Saldo da Verba Mensal
            </span>
            <div className={`grid h-8 w-8 place-items-center rounded-lg ${
              (orcamento?.saldo_disponivel || 0) > 0 ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"
            }`}>
              <Wallet className="h-4 w-4" />
            </div>
          </div>
          <div className={`mt-3 text-2xl font-bold font-mono ${saldoCor}`}>
            {orcamento ? fmtMoeda(orcamento.saldo_disponivel) : "—"}
          </div>
          <div className="mt-2 text-xs text-ink/60">
            {orcamento && orcamento.saldo_disponivel <= 0 ? (
              <span className="text-rose-600 font-semibold">Verba mensal atingida</span>
            ) : orcamento ? (
              <span>Disponível para novos lançamentos</span>
            ) : (
              <span>Aguardando verba mensal</span>
            )}
          </div>
        </Card>
      </div>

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
      {/* MODAL DEFINIR ORÇAMENTO MENSAL */}
      {/* ==================================================================== */}
      {modalOrcamentoAberto && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl border border-slate-200 animate-in fade-in zoom-in duration-150">
            <div className="flex items-center justify-between pb-4 border-b border-slate-100">
              <h3 className="font-bold text-lg text-slate-900 flex items-center gap-2">
                <Coins className="h-5 w-5 text-teal" />
                Definir Verba Mensal para Exames de Sangue
              </h3>
              <button
                onClick={() => setModalOrcamentoAberto(false)}
                className="p-1 rounded-lg text-slate-400 hover:bg-slate-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <form onSubmit={handleSalvarOrcamento} className="mt-4 space-y-4">
              <div>
                <Label>Competência Alvo (Mês/Ano)</Label>
                <Input value={competencia} disabled className="bg-slate-100 font-mono font-bold" />
              </div>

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
                  Valor que a Secretaria autoriza gastar na liberação dos exames de sangue da fila neste mês.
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
                  onClick={() => setModalOrcamentoAberto(false)}
                  disabled={salvandoOrcamento}
                >
                  Cancelar
                </Button>
                <Button type="submit" disabled={salvandoOrcamento} className="bg-teal hover:bg-teal-700 text-white">
                  {salvandoOrcamento ? <Loader2 className="h-4 w-4 animate-spin mr-1" /> : null}
                  Salvar Verba Mensal
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}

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
                  Competência: <strong>{competencia}</strong> · Saldo disponível:{" "}
                  <strong className={saldoCor}>{orcamento ? fmtMoeda(orcamento.saldo_disponivel) : "Sem teto"}</strong>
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
                      {orcamento && (
                        <p className="mt-1 text-xs text-ink/60">
                          Saldo mensal disponível: <strong>{fmtMoeda(orcamento.saldo_disponivel)}</strong>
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
