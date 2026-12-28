import { Fragment, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Building2,
  Calendar,
  Check,
  CheckCircle2,
  Clock,
  DollarSign,
  Download,
  FileCheck,
  FileSpreadsheet,
  FileText,
  Filter,
  FlaskConical,
  Layers,
  Lock,
  Plus,
  Printer,
  RefreshCw,
  Search,
  Tag,
  Trash2,
  TrendingUp,
  UserCheck,
  Users,
  Wallet,
  X,
} from "lucide-react";
import {
  labBiGastosPaciente,
  labBiGastosRanking,
  labBpaConsolidado,
  labBpaExportarCsv,
  labContratoAtualizar,
  labContratoCriar,
  labContratoPrecoDefinir,
  labContratoPrecoRemover,
  labContratoPrecosListar,
  labContratosPainel,
  labFaturamentoAprovar,
  labFaturamentoRecalcularPrecos,
  labFaturamentoRelatorio,
  labFpoCriar,
  labFpoExportarSia,
  labFpoItemAdicionar,
  labFpoListar,
  labMarcarFaturado,
  labProntos,
  labsListar,
  labSigtap,
  pagData,
  pagMeta,
  type BpaResumo,
  type LabContrato,
  type LabContratoPreco,
  type LabContratosPainel,
  type LabFaturamentoRelatorio,
  type LabFPO,
  type Laboratorio,
  type LabSol,
  type PacienteGastosGeraisItem,
  type PacienteGastosResumo,
  type SigtapProc,
} from "../../services/api";
import { Badge, Button, Card, Input, Label, Select } from "../../components/ui/primitives";
import Paginacao from "../../components/Paginacao";
import ExportarExcel from "../../components/ExportarExcel";
import RelatorioLaboratorioFormalPrint from "../../components/RelatorioLaboratorioFormalPrint";
import MonthPicker from "../../components/MonthPicker";
import { useAuth } from "../../hooks/useAuth";
import { useConfirm } from "../../components/ConfirmDialog";

type AbaFaturamento = "contratos" | "espelho" | "fpo" | "bi_pacientes" | "consolidado" | "nominal";

/** "2026-12" -> "12/2026". */
function formatarCompetencia(comp: string): string {
  const [ano, mes] = (comp || "").split("-");
  return ano && mes ? `${mes}/${ano}` : comp;
}

/** "2026-12-20" -> "20/12/2026" (sem deslocamento de fuso). */
function formatarDataCurta(iso: string): string {
  const [ano, mes, dia] = (iso || "").split("-");
  return dia && mes && ano ? `${dia}/${mes}/${ano}` : iso;
}

/** "2026-12-20" -> "sáb, 20/12". */
function formatarDiaSemana(iso: string): string {
  try {
    return new Date(`${iso}T12:00:00`).toLocaleDateString("pt-BR", {
      weekday: "short",
      day: "2-digit",
      month: "2-digit",
    });
  } catch {
    return iso;
  }
}

/** Último dia do mês de uma competência ``AAAA-MM``. */
function ultimoDiaDoMes(comp: string): number {
  const [ano, mes] = (comp || "").split("-").map(Number);
  if (!ano || !mes) return 31;
  return new Date(ano, mes, 0).getDate();
}

/** Agrupa os itens do extrato por dia, do mais recente para o mais antigo. */
function agruparGastosPorDia(itens: PacienteGastosResumo["itens"]) {
  const mapa = new Map<string, PacienteGastosResumo["itens"]>();
  for (const it of itens || []) {
    const dia = it.data_agendada;
    const lista = mapa.get(dia) || [];
    lista.push(it);
    mapa.set(dia, lista);
  }
  return Array.from(mapa.entries())
    .sort((a, b) => (a[0] < b[0] ? 1 : -1))
    .map(([dia, lista]) => ({
      dia,
      itens: lista,
      total: lista.reduce((s, i) => s + i.valor_unitario, 0),
    }));
}

export default function LabFaturamento() {
  const { user } = useAuth();
  const { confirmar } = useConfirm();
  const [comp, setComp] = useState(() => new Date().toISOString().slice(0, 7));
  const [aba, setAba] = useState<AbaFaturamento>("contratos");
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  const [busy, setBusy] = useState(false);
  const [aprovando, setAprovando] = useState(false);
  /** Resumo visível da homologação recém-concluída (painel junto ao botão). */
  const [homologacaoConcluida, setHomologacaoConcluida] = useState<{
    competencia: string;
    laboratorioNome: string;
    valorTotal: number;
    totalExames: number;
    liberado: boolean;
    quando: string;
  } | null>(null);
  const governancaRef = useRef<HTMLDivElement | null>(null);

  // Laboratórios disponíveis
  const [labs, setLabs] = useState<Laboratorio[]>([]);
  const [labSelecionadoId, setLabSelecionadoId] = useState<string>("");

  // ABA 1: CONTRATOS & METAS
  const [painelContratos, setPainelContratos] = useState<LabContratosPainel | null>(null);
  const [modalContratoAberto, setModalContratoAberto] = useState(false);
  const [contratoEditando, setContratoEditando] = useState<LabContrato | null>(null);
  const [formContrato, setFormContrato] = useState({
    laboratorio_id: "",
    numero_contrato: "",
    processo_licitatorio: "",
    objeto: "Prestação de serviços de análises clínicas e laboratoriais",
    data_inicio: new Date().getFullYear() + "-01-01",
    data_fim: new Date().getFullYear() + "-12-31",
    valor_total_contrato: "100000",
    valor_mensal_teto: "8000",
    base_limite_mensal: "anual" as "anual" | "mensal",
    cota_exames_mensal: "1200",
    gestor_contrato: "Secretaria Municipal de Saúde",
    observacoes: "",
  });

  // PREÇOS CUSTOMIZADOS DO CONTRATO
  const [modalPrecosAberto, setModalPrecosAberto] = useState(false);
  const [contratoPrecoSel, setContratoPrecoSel] = useState<LabContrato | null>(null);
  const [precosContrato, setPrecosContrato] = useState<LabContratoPreco[]>([]);
  const [buscaProcSigtap, setBuscaProcSigtap] = useState("");
  const [procsSigtapEncontrados, setProcsSigtapEncontrados] = useState<SigtapProc[]>([]);
  const [procSelecionadoPreco, setProcSelecionadoPreco] = useState<SigtapProc | null>(null);
  const [novoValorCustom, setNovoValorCustom] = useState("");
  const [justificativaPreco, setJustificativaPreco] = useState("");

  // ABA 2: ESPELHO DO PRESTADOR
  const [visaoFaturamento, setVisaoFaturamento] = useState<"concluidos" | "projetado">("concluidos");
  const [relatorioPrestador, setRelatorioPrestador] = useState<LabFaturamentoRelatorio | null>(null);
  const [parecerAprovacao, setParecerAprovacao] = useState("");
  const [liberarVisualizacaoLab, setLiberarVisualizacaoLab] = useState(true);

  // ABA 3: FPO & SIA/SUS
  const [fpos, setFpos] = useState<LabFPO[]>([]);
  const [modalFpoAberto, setModalFpoAberto] = useState(false);
  const [formFpo, setFormFpo] = useState({
    laboratorio_id: "",
    cnes_prestador: "",
    numero_fpo: "",
    teto_fisico_programado: "1000",
    teto_financeiro_programado: "10000",
  });

  // ABA 4: BI DE GASTOS POR PACIENTE
  const [buscaPacienteBi, setBuscaPacienteBi] = useState("");
  const [rankingBi, setRankingBi] = useState<PacienteGastosGeraisItem[]>([]);
  const [totalBi, setTotalBi] = useState(0);
  const [pageBi, setPageBi] = useState(1);
  const [pagesBi, setPagesBi] = useState(1);
  const [tamanhoPaginaBi, setTamanhoPaginaBi] = useState(50);
  // Os laudos retornam do laboratório separados por dia; o dia selecionado
  // filtra o ranking para conferência do lote diário. Vazio = mês inteiro.
  const [diaBi, setDiaBi] = useState("");
  const [extratoPacienteBi, setExtratoPacienteBi] = useState<PacienteGastosResumo | null>(null);
  const [modalExtratoAberto, setModalExtratoAberto] = useState(false);

  // ABA 5 e 6: BPA CONSOLIDADO E NOMINAL (LEGADO COMPATÍVEL)
  const [resumoBpa, setResumoBpa] = useState<BpaResumo | null>(null);
  const [carregandoBpa, setCarregandoBpa] = useState(false);
  const [listaNominal, setListaNominal] = useState<LabSol[]>([]);
  const [selNominal, setSelNominal] = useState<number[]>([]);
  const [pageNominal, setPageNominal] = useState(1);
  const [totalNominal, setTotalNominal] = useState(0);
  const [pagesNominal, setPagesNominal] = useState(1);

  // Carrega lista inicial de laboratórios
  useEffect(() => {
    labsListar(false)
      .then((l) => {
        setLabs(l);
        if (l.length > 0 && !labSelecionadoId) {
          // Se for perfil laboratório restrito, seleciona o dele
          if (user?.laboratorio_id) {
            setLabSelecionadoId(String(user.laboratorio_id));
          } else {
            const ativo = l.find((x) => x.ativo) || l[0];
            setLabSelecionadoId(String(ativo.id));
          }
        }
      })
      .catch(() => {});
  }, [user]);

  // Carregamentos conforme aba ativa
  useEffect(() => {
    // Trocar laboratório/competência/aba limpa o painel de "homologado agora"
    // (o estado homologado continua visível pelos selos do espelho).
    setHomologacaoConcluida(null);
    if (aba === "contratos") {
      carregarPainelContratos();
    } else if (aba === "espelho") {
      // O alerta de limite mensal do prestador depende das métricas do contrato.
      carregarPainelContratos();
      carregarEspelhoPrestador();
    } else if (aba === "fpo") {
      carregarFpos();
    } else if (aba === "bi_pacientes") {
      // Um dia de outra competência não deve filtrar o mês selecionado.
      if (diaBi && !diaBi.startsWith(`${comp}-`)) {
        setDiaBi("");
        return;
      }
      carregarBiRanking(1);
    } else if (aba === "consolidado") {
      carregarConsolidadoBpa();
    } else if (aba === "nominal") {
      carregarNominal(1);
    }
  }, [aba, comp, labSelecionadoId, visaoFaturamento, diaBi]);

  async function carregarPainelContratos() {
    try {
      const p = await labContratosPainel();
      setPainelContratos(p);
    } catch {
      setPainelContratos(null);
    }
  }

  async function carregarEspelhoPrestador() {
    if (!labSelecionadoId || !comp) return;
    setBusy(true);
    setErro("");
    try {
      const rel = await labFaturamentoRelatorio(Number(labSelecionadoId), comp, visaoFaturamento);
      setRelatorioPrestador(rel);
      setParecerAprovacao(rel.parecer_secretaria || "");
      setLiberarVisualizacaoLab(rel.liberado_visualizacao_lab);
    } catch (e: any) {
      const msg = e?.response?.data?.detail || "Falha ao carregar espelho de faturamento.";
      setErro(msg);
      setRelatorioPrestador(null);
    } finally {
      setBusy(false);
    }
  }

  async function recalcularPrecosEspelho() {
    if (!labSelecionadoId || !comp) return;
    const conf = await confirmar({
      titulo: "Recalcular preços da competência",
      descricao: `Recalcula os preços dos exames da competência ${comp} usando o contrato vigente e a tabela SIGTAP da própria competência?`,
      textoConfirmar: "Sim, Recalcular",
    });
    if (!conf) return;
    setBusy(true);
    setErro("");
    setOk("");
    try {
      const res = await labFaturamentoRecalcularPrecos(Number(labSelecionadoId), comp);
      setOk(
        `Preços recalculados (${res.itens_atualizados} de ${res.itens_analisados} item(ns) atualizado(s)).`
      );
      await carregarEspelhoPrestador();
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Falha ao recalcular preços da competência.");
    } finally {
      setBusy(false);
    }
  }

  async function carregarFpos() {
    try {
      const data = await labFpoListar(comp || undefined, labSelecionadoId ? Number(labSelecionadoId) : undefined);
      setFpos(data);
    } catch {
      setFpos([]);
    }
  }

  async function carregarBiRanking(pagina: number = pageBi, dia: string = diaBi) {
    try {
      const r = await labBiGastosRanking(
        buscaPacienteBi,
        pagina,
        tamanhoPaginaBi,
        dia || undefined,
        comp || undefined,
        labSelecionadoId ? Number(labSelecionadoId) : undefined,
      );
      setRankingBi(pagData<PacienteGastosGeraisItem>(r));
      const meta = pagMeta(r);
      setTotalBi(meta.total);
      setPageBi(meta.page);
      setPagesBi(meta.pages);
    } catch {
      setRankingBi([]);
      setTotalBi(0);
      setPageBi(1);
      setPagesBi(1);
    }
  }

  function selecionarDiaBi(dia: string) {
    // O efeito da aba recarrega o ranking quando o dia muda.
    setDiaBi(dia);
    setPageBi(1);
  }

  /** Troca a competência e descarta o dia quando ele não pertence ao novo mês. */
  function mudarCompetencia(novo: string) {
    setComp(novo);
    if (diaBi && !diaBi.startsWith(`${novo}-`)) setDiaBi("");
  }

  async function verExtratoPaciente(pacienteId: number) {
    setBusy(true);
    try {
      const res = await labBiGastosPaciente(pacienteId);
      setExtratoPacienteBi(res);
      setModalExtratoAberto(true);
    } catch {
      setErro("Falha ao carregar extrato do paciente.");
    } finally {
      setBusy(false);
    }
  }

  async function carregarConsolidadoBpa() {
    if (!comp) return;
    setCarregandoBpa(true);
    try {
      const data = await labBpaConsolidado(comp);
      setResumoBpa(data);
    } catch {
      setResumoBpa(null);
    } finally {
      setCarregandoBpa(false);
    }
  }

  async function carregarNominal(p = pageNominal) {
    try {
      const r = await labProntos(comp || undefined, p, 100);
      setListaNominal(pagData<LabSol>(r));
      const m = pagMeta(r);
      setTotalNominal(m.total);
      setPageNominal(m.page);
      setPagesNominal(m.pages);
      setSelNominal([]);
    } catch {
      setErro("Falha ao carregar prontos.");
    }
  }

  // --- Handlers Contrato ---
  async function salvarContrato() {
    setErro("");
    setOk("");
    if (!formContrato.laboratorio_id || !formContrato.numero_contrato) {
      setErro("Preencha o laboratório e o número do contrato.");
      return;
    }
    setBusy(true);
    try {
      const valorAnual = Number(formContrato.valor_total_contrato) || 0;
      const valorMensalInformado = Number(formContrato.valor_mensal_teto) || 0;
      // Base anual: o limite mensal é sempre a verba anual dividida em 12.
      const valorMensal =
        formContrato.base_limite_mensal === "anual"
          ? Math.round((valorAnual / 12) * 100) / 100
          : valorMensalInformado;
      const payload = {
        laboratorio_id: Number(formContrato.laboratorio_id),
        numero_contrato: formContrato.numero_contrato.trim(),
        processo_licitatorio: formContrato.processo_licitatorio.trim(),
        objeto: formContrato.objeto.trim(),
        data_inicio: formContrato.data_inicio,
        data_fim: formContrato.data_fim,
        valor_total_contrato: valorAnual,
        valor_mensal_teto: valorMensal,
        base_limite_mensal: formContrato.base_limite_mensal,
        cota_exames_mensal: Number(formContrato.cota_exames_mensal) || 0,
        gestor_contrato: formContrato.gestor_contrato.trim(),
        observacoes: formContrato.observacoes.trim(),
      };
      if (contratoEditando) {
        await labContratoAtualizar(contratoEditando.id, payload);
        setOk(`Contrato ${contratoEditando.numero_contrato} atualizado.`);
      } else {
        await labContratoCriar(payload);
        setOk("Novo contrato cadastrado com sucesso.");
      }
      setModalContratoAberto(false);
      setContratoEditando(null);
      await carregarPainelContratos();
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Erro ao salvar contrato.");
    } finally {
      setBusy(false);
    }
  }

  // --- Handlers Preços Customizados ---
  async function abrirPrecosContrato(c: LabContrato) {
    setContratoPrecoSel(c);
    setBusy(true);
    try {
      const precos = await labContratoPrecosListar(c.id);
      setPrecosContrato(precos);
      setProcSelecionadoPreco(null);
      setNovoValorCustom("");
      setJustificativaPreco("");
      setModalPrecosAberto(true);
    } catch {
      setErro("Falha ao carregar tabela de preços do contrato.");
    } finally {
      setBusy(false);
    }
  }

  async function pesquisarProcedimentosSigtap(termo: string) {
    setBuscaProcSigtap(termo);
    if (termo.trim().length < 2) {
      setProcsSigtapEncontrados([]);
      return;
    }
    try {
      const res = await labSigtap(termo.trim(), undefined, 1, 10, false);
      setProcsSigtapEncontrados(pagData<SigtapProc>(res));
    } catch {
      setProcsSigtapEncontrados([]);
    }
  }

  async function salvarPrecoCustomizado() {
    if (!contratoPrecoSel || !procSelecionadoPreco) {
      setErro("Selecione um procedimento para customizar o preço.");
      return;
    }
    const val = parseFloat(novoValorCustom.replace(",", "."));
    if (isNaN(val) || val <= 0) {
      setErro("Informe um valor customizado válido.");
      return;
    }
    setBusy(true);
    setErro("");
    try {
      await labContratoPrecoDefinir(contratoPrecoSel.id, {
        contrato_id: contratoPrecoSel.id,
        sigtap_id: procSelecionadoPreco.id,
        valor_customizado: val,
        vigencia_inicio: contratoPrecoSel.data_inicio,
        vigencia_fim: contratoPrecoSel.data_fim,
        justificativa: justificativaPreco.trim() || "Valor negociado em contrato",
      });
      setOk(`Preço de ${procSelecionadoPreco.descricao} customizado para R$ ${val.toFixed(2)}.`);
      const precos = await labContratoPrecosListar(contratoPrecoSel.id);
      setPrecosContrato(precos);
      setProcSelecionadoPreco(null);
      setNovoValorCustom("");
      setJustificativaPreco("");
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Erro ao salvar preço.");
    } finally {
      setBusy(false);
    }
  }

  async function removerPrecoCustomizado(precoId: number) {
    if (!contratoPrecoSel) return;
    setBusy(true);
    try {
      await labContratoPrecoRemover(contratoPrecoSel.id, precoId);
      const precos = await labContratoPrecosListar(contratoPrecoSel.id);
      setPrecosContrato(precos);
      setOk("Preço customizado removido. O procedimento voltou ao Valor SIGTAP/SUS padrão.");
    } catch {
      setErro("Erro ao remover preço customizado.");
    } finally {
      setBusy(false);
    }
  }

  // --- Handlers Aprovação de Faturamento Secretaria ---
  async function aprovarFaturamento() {
    const rel = relatorioPrestador;
    if (!rel) return;
    const valorTotal = Number(rel.valor_total_contrato ?? rel.valor_total ?? 0);
    const jaHomologado = Boolean(rel.congelado_em);
    const conf = await confirmar({
      titulo: jaHomologado
        ? "Atualizar homologação da produção mensal?"
        : "Homologar produção mensal?",
      descricao: (
        <span className="block space-y-1.5 text-left">
          <span className="block font-semibold text-sus-950">
            {rel.laboratorio_nome} · Competência {formatarCompetencia(rel.competencia)}
          </span>
          <span className="block">
            Valor:{" "}
            <b>{valorTotal.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}</b>{" "}
            · {rel.total_exames} exame(s)
          </span>
          <span className="block">
            {jaHomologado
              ? "Esta competência já foi homologada: salvar de novo só atualiza o parecer e a liberação do portal — os exames e valores homologados não mudam."
              : "Ao confirmar, os exames e valores desta competência ficam congelados (homologados). Laudos concluídos depois entram automaticamente na próxima competência."}
          </span>
          <span className="block">
            Portal do prestador:{" "}
            <b>{liberarVisualizacaoLab ? "será LIBERADO" : "NÃO será liberado"}</b>
          </span>
        </span>
      ),
      textoConfirmar: jaHomologado ? "Atualizar homologação" : "Sim, homologar produção",
    });
    if (!conf) return;
    setBusy(true);
    setAprovando(true);
    setErro("");
    setOk("");
    setHomologacaoConcluida(null);
    try {
      const res = await labFaturamentoAprovar({
        laboratorio_id: rel.laboratorio_id,
        competencia: rel.competencia,
        liberado_visualizacao_lab: liberarVisualizacaoLab,
        parecer_secretaria: parecerAprovacao.trim(),
      });
      const quando = res?.congelado_em || res?.aprovado_em || new Date().toISOString();
      setHomologacaoConcluida({
        competencia: rel.competencia,
        laboratorioNome: rel.laboratorio_nome,
        valorTotal,
        totalExames: rel.total_exames,
        liberado: liberarVisualizacaoLab,
        quando,
      });
      setOk(
        `Produção mensal de ${formatarCompetencia(rel.competencia)} HOMOLOGADA com sucesso para ${rel.laboratorio_nome}: ${valorTotal.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })} (${rel.total_exames} exame(s)).`
      );
      await carregarEspelhoPrestador();
      // A mensagem do topo ficava fora da viewport (o botão está no fim da
      // página) e parecia que nada tinha acontecido: rola até o painel de
      // homologação recém-concluído, logo acima do botão.
      window.setTimeout(() => {
        governancaRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 80);
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Erro ao aprovar faturamento.");
    } finally {
      setBusy(false);
      setAprovando(false);
    }
  }

  // --- Handlers FPO ---
  async function salvarFpo() {
    if (!formFpo.laboratorio_id || !formFpo.numero_fpo) {
      setErro("Informe o laboratório e o número da FPO.");
      return;
    }
    setBusy(true);
    try {
      await labFpoCriar({
        laboratorio_id: Number(formFpo.laboratorio_id),
        competencia: comp,
        cnes_prestador: formFpo.cnes_prestador.trim(),
        numero_fpo: formFpo.numero_fpo.trim(),
        teto_fisico_programado: Number(formFpo.teto_fisico_programado) || 0,
        teto_financeiro_programado: Number(formFpo.teto_financeiro_programado) || 0,
      });
      setOk("Programação Orçamentária (FPO) cadastrada com sucesso.");
      setModalFpoAberto(false);
      await carregarFpos();
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Erro ao criar FPO.");
    } finally {
      setBusy(false);
    }
  }

  async function exportarSia(fpoId: number) {
    setBusy(true);
    try {
      const blob = await labFpoExportarSia(fpoId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `FPO_SIA_${comp}_LAB_${labSelecionadoId}.txt`;
      a.click();
      URL.revokeObjectURL(url);
      setOk("Arquivo SIA/SUS gerado e baixado com sucesso.");
    } catch {
      setErro("Erro ao exportar arquivo SIA/SUS.");
    } finally {
      setBusy(false);
    }
  }

  // --- Handlers Legados (BPA e Nominal) ---
  function toggleNominal(id: number) {
    setSelNominal((s) => (s.includes(id) ? s.filter((i) => i !== id) : [...s, id]));
  }

  function todosNominal() {
    setSelNominal((s) => (s.length === listaNominal.length ? [] : listaNominal.map((i) => i.id)));
  }

  async function faturarNominal() {
    setErro("");
    setOk("");
    if (selNominal.length === 0) {
      setErro("Selecione ao menos um exame realizado.");
      return;
    }
    setBusy(true);
    try {
      const r = await labMarcarFaturado(selNominal);
      setOk(`${r.atualizados ?? selNominal.length} exame(s) marcado(s) como faturado.`);
      await carregarNominal();
      await carregarConsolidadoBpa();
    } catch {
      setErro("Erro ao marcar como faturado.");
    } finally {
      setBusy(false);
    }
  }

  async function exportarBpaCsv() {
    setErro("");
    setOk("");
    if (!comp) {
      setErro("Informe a competência AAAA-MM.");
      return;
    }
    setBusy(true);
    try {
      const blob = await labBpaExportarCsv(comp);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `bpa_consolidado_${comp}.csv`;
      a.click();
      URL.revokeObjectURL(url);
      setOk("Lote BPA consolidado exportado com sucesso.");
    } catch {
      setErro("Erro ao exportar lote BPA.");
    } finally {
      setBusy(false);
    }
  }

  const ehPerfilLaboratorio = Boolean(user && !user.is_superuser && user.laboratorio_id);
  const nomeLaboratorioSelecionado =
    labs.find((l) => String(l.id) === String(labSelecionadoId))?.nome || "";

  return (
    <div className="space-y-5">
      {/* Barra de Título e Controles */}
      <div className="flex flex-wrap items-center justify-between gap-3 print:hidden">
        <div>
          <div className="flex items-center gap-2">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal/10 text-teal border border-teal/20">
              <FileSpreadsheet className="h-5 w-5" />
            </span>
            <h2 className="font-display text-xl font-bold text-sus-950">Faturamento de Prestadores</h2>
          </div>
          <p className="text-xs text-ink/65">
            Gestão integrada de contratos de prestadores, limites orçamentários, preços pactuados, apuração mensal e exportação SIA/SUS.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 ml-auto">
          {/* Seletor de Laboratório (se não for restrito ao próprio) */}
          {!ehPerfilLaboratorio && (
            <div className="flex items-center gap-1.5 bg-white border border-sus-900/15 rounded-xl px-3 py-1.5 shadow-xs">
              <span className="text-xs font-semibold text-ink/60">Prestador:</span>
              <select
                value={labSelecionadoId}
                onChange={(e) => setLabSelecionadoId(e.target.value)}
                className="text-xs font-bold text-sus-950 outline-none bg-transparent"
              >
                {labs.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.nome} {!l.ativo ? "(Inativo)" : ""}
                  </option>
                ))}
              </select>
            </div>
          )}

          {/* Seletor de Competência */}
          <MonthPicker value={comp} onChange={mudarCompetencia} size="sm" align="right" />
        </div>
      </div>

      {/* Navegação entre Abas */}
      <div className="flex flex-wrap items-center gap-1.5 print:hidden">
        <div className="inline-flex flex-wrap items-center gap-1 rounded-xl border border-sus-900/10 bg-sand/50 p-1">
        <button
          onClick={() => setAba("contratos")}
          className={`flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-bold transition ${
            aba === "contratos"
              ? "bg-sus-900 text-white shadow-xs"
              : "text-ink/70 hover:bg-white hover:text-sus-950"
          }`}
        >
          <Layers className="h-4 w-4" /> Gestão de Contratos & Metas
        </button>

        <button
          onClick={() => setAba("espelho")}
          className={`flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-bold transition ${
            aba === "espelho"
              ? "bg-sus-900 text-white shadow-xs"
              : "text-ink/70 hover:bg-white hover:text-sus-950"
          }`}
        >
          <FileCheck className="h-4 w-4" /> Espelho do Prestador (Faturamento)
        </button>

        <button
          onClick={() => setAba("fpo")}
          className={`flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-bold transition ${
            aba === "fpo"
              ? "bg-sus-900 text-white shadow-xs"
              : "text-ink/70 hover:bg-white hover:text-sus-950"
          }`}
        >
          <Building2 className="h-4 w-4" /> Programação FPO & SIA/SUS
        </button>

        <button
          onClick={() => setAba("bi_pacientes")}
          className={`flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-bold transition ${
            aba === "bi_pacientes"
              ? "bg-sus-900 text-white shadow-xs"
              : "text-ink/70 hover:bg-white hover:text-sus-950"
          }`}
        >
          <Users className="h-4 w-4" /> Auditoria & Gastos por Cidadão
        </button>

        <button
          onClick={() => setAba("consolidado")}
          className={`flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-bold transition ${
            aba === "consolidado"
              ? "bg-sus-900 text-white shadow-xs"
              : "text-ink/70 hover:bg-white hover:text-sus-950"
          }`}
        >
          <FlaskConical className="h-4 w-4" /> BPA Consolidado
        </button>

        <button
          onClick={() => setAba("nominal")}
          className={`flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-bold transition ${
            aba === "nominal"
              ? "bg-sus-900 text-white shadow-xs"
              : "text-ink/70 hover:bg-white hover:text-sus-950"
          }`}
        >
          <CheckCircle2 className="h-4 w-4" /> Relação Nominal Prontos
        </button>
        </div>
      </div>

      {erro && (
        <div className="flex items-center gap-2 p-3 bg-red-50 border border-red-200 text-red-700 rounded-xl text-xs font-semibold print:hidden">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{erro}</span>
        </div>
      )}

      {ok && (
        <div
          role="status"
          className="flex items-center gap-2.5 p-3.5 bg-emerald-50 border-2 border-emerald-400 text-emerald-900 rounded-xl text-sm font-bold shadow-sm print:hidden"
        >
          <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" />
          <span>{ok}</span>
        </div>
      )}

      {/* ========================================================================= */}
      {/* ABA 1: GESTÃO DE CONTRATOS & METAS                                        */}
      {/* ========================================================================= */}
      {aba === "contratos" && (
        <div className="space-y-4">
          {/* KPI CARDS CONTRATOS */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <Card className="p-4 border-sus-900/10 shadow-xs flex items-center justify-between">
              <div>
                <p className="text-[11px] font-bold uppercase text-ink/50">Total Contratos Ativos</p>
                <p className="text-xl font-display font-bold text-sus-950 mt-1">
                  {painelContratos?.total_contratos_ativos ?? 0}
                </p>
                <p className="text-[11px] text-ink/50 mt-0.5">Prestadores conveniados</p>
              </div>
              <div className="p-2.5 bg-teal/10 text-teal rounded-xl">
                <Building2 className="h-5 w-5" />
              </div>
            </Card>

            <Card className="p-4 border-sus-900/10 shadow-xs flex items-center justify-between">
              <div>
                <p className="text-[11px] font-bold uppercase text-ink/50">Valor Anual Contratado</p>
                <p className="text-xl font-display font-bold text-teal mt-1">
                  {(painelContratos?.valor_total_todos_contratos ?? 0).toLocaleString("pt-BR", {
                    style: "currency",
                    currency: "BRL",
                  })}
                </p>
                <p className="text-[11px] text-ink/50 mt-0.5">Verba anual dos contratos</p>
              </div>
              <div className="p-2.5 bg-teal/10 text-teal rounded-xl">
                <DollarSign className="h-5 w-5" />
              </div>
            </Card>

            <Card className="p-4 border-sus-900/10 shadow-xs flex items-center justify-between">
              <div>
                <p className="text-[11px] font-bold uppercase text-ink/50">Gasto Global Acumulado</p>
                <p className="text-xl font-display font-bold text-sus-950 mt-1">
                  {(painelContratos?.valor_total_gasto_global ?? 0).toLocaleString("pt-BR", {
                    style: "currency",
                    currency: "BRL",
                  })}
                </p>
                <p className="text-[11px] text-ink/50 mt-0.5">Execução contratual total</p>
              </div>
              <div className="p-2.5 bg-teal/10 text-teal rounded-xl">
                <TrendingUp className="h-5 w-5" />
              </div>
            </Card>

            <Card className="p-4 border-sus-900/10 shadow-xs flex items-center justify-between">
              <div>
                <p className="text-[11px] font-bold uppercase text-ink/50">Consumo Mês Vigente</p>
                <p className="text-xl font-display font-bold text-sus-950 mt-1">
                  {(painelContratos?.valor_gasto_mes_atual_global ?? 0).toLocaleString("pt-BR", {
                    style: "currency",
                    currency: "BRL",
                  })}
                </p>
                <p className="text-[11px] text-ink/50 mt-0.5">
                  de{" "}
                  {(painelContratos?.contratos ?? [])
                    .reduce((soma, c) => soma + (c.valor_mensal_teto || 0), 0)
                    .toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}{" "}
                  em limites mensais
                </p>
              </div>
              <div className="p-2.5 bg-teal/10 text-teal rounded-xl">
                <Calendar className="h-5 w-5" />
              </div>
            </Card>
          </div>

          {/* BARRA DE AÇÃO */}
          {!ehPerfilLaboratorio && (
            <div className="flex justify-end">
              <Button
                type="button"
                onClick={() => {
                  setContratoEditando(null);
                  setFormContrato({
                    laboratorio_id: labSelecionadoId || (labs[0] ? String(labs[0].id) : ""),
                    numero_contrato: "",
                    processo_licitatorio: "",
                    objeto: "Prestação de serviços de análises clínicas e laboratoriais",
                    data_inicio: new Date().getFullYear() + "-01-01",
                    data_fim: new Date().getFullYear() + "-12-31",
                    valor_total_contrato: "100000",
                    valor_mensal_teto: "8000",
                    base_limite_mensal: "anual",
                    cota_exames_mensal: "1200",
                    gestor_contrato: "Secretaria Municipal de Saúde",
                    observacoes: "",
                  });
                  setModalContratoAberto(true);
                }}
                className="bg-teal hover:bg-teal/90 text-white font-bold text-xs flex items-center gap-1.5"
              >
                <Plus className="h-4 w-4" /> Novo Contrato de Prestador
              </Button>
            </div>
          )}

          {/* ALERTAS DE LIMITE MENSAL */}
          {(() => {
            const lista = painelContratos?.contratos ?? [];
            const atingidos = lista.filter((c) => c.limite_mensal_atingido);
            const proximos = lista.filter((c) => c.limite_mensal_alerta);
            if (atingidos.length === 0 && proximos.length === 0) return null;
            return (
              <div className="space-y-2">
                {atingidos.length > 0 && (
                  <div className="flex items-start gap-2 rounded-xl border border-red-300 bg-red-50 p-3 text-xs text-red-800">
                    <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
                    <div>
                      <p className="font-bold">Limite mensal atingido</p>
                      <p className="mt-0.5">
                        {atingidos
                          .map(
                            (c) =>
                              `${c.laboratorio_nome}: ${c.valor_gasto_mes_atual.toLocaleString("pt-BR", {
                                style: "currency",
                                currency: "BRL",
                              })} de ${c.valor_mensal_teto.toLocaleString("pt-BR", {
                                style: "currency",
                                currency: "BRL",
                              })}`
                          )
                          .join(" · ")}
                      </p>
                    </div>
                  </div>
                )}
                {proximos.length > 0 && (
                  <div className="flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
                    <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                    <div>
                      <p className="font-bold">Limite mensal próximo de ser atingido (90%)</p>
                      <p className="mt-0.5">
                        {proximos.map((c) => c.laboratorio_nome).join(" · ")}
                      </p>
                    </div>
                  </div>
                )}
              </div>
            );
          })()}

          {/* TABELA DE CONTRATOS */}
          <Card className="overflow-hidden border-sus-900/10 shadow-xs">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-sus-900/10 bg-sand text-xs uppercase text-sus-900/60">
                    <th className="px-4 py-3 font-semibold">Nº Contrato</th>
                    <th className="px-4 py-3 font-semibold">Prestador</th>
                    <th className="px-4 py-3 font-semibold">Vigência</th>
                    <th className="px-4 py-3 font-semibold text-right">Valor Anual</th>
                    <th className="px-4 py-3 font-semibold text-right">Gasto no Ano</th>
                    <th className="px-4 py-3 font-semibold text-right">Limite Mensal</th>
                    <th className="px-4 py-3 font-semibold text-right">Ações</th>
                  </tr>
                </thead>
                <tbody>
                  {painelContratos?.contratos.map((c) => {
                    const pctAno = Math.min(100, Math.round(c.percentual_consumido_ano));
                    const pctMes = Math.min(100, Math.round(c.percentual_consumido_mes));
                    const corAno = pctAno > 90 ? "bg-red-500" : pctAno > 70 ? "bg-amber-500" : "bg-teal";
                    const corMes = c.limite_mensal_atingido
                      ? "bg-red-500"
                      : c.limite_mensal_alerta
                        ? "bg-amber-500"
                        : "bg-teal";
                    const diasRestantes = Math.max(
                      0,
                      Math.ceil(
                        (new Date(`${c.data_fim}T00:00:00`).getTime() - Date.now()) / 86400000
                      )
                    );
                    return (
                      <tr key={c.id} className="border-b border-sus-900/5 last:border-0 hover:bg-sand/30">
                        <td className="px-4 py-3">
                          <span className="font-mono font-bold text-sus-950">{c.numero_contrato}</span>
                          {c.processo_licitatorio && (
                            <p className="text-[11px] text-ink/50">{c.processo_licitatorio}</p>
                          )}
                        </td>
                        <td className="px-4 py-3 font-semibold text-sus-950">
                          {c.laboratorio_nome}
                          <p className="text-[11px] font-normal text-ink/50">{c.gestor_contrato}</p>
                          {c.limite_mensal_atingido ? (
                            <span className="mt-1 inline-flex items-center gap-1 rounded-full bg-red-100 px-2 py-0.5 text-[10px] font-bold text-red-800">
                              <AlertTriangle className="h-3 w-3" /> Limite mensal atingido
                            </span>
                          ) : c.limite_mensal_alerta ? (
                            <span className="mt-1 inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800">
                              <AlertCircle className="h-3 w-3" /> 90% do limite mensal
                            </span>
                          ) : null}
                        </td>
                        <td className="px-4 py-3 text-xs text-ink/75">
                          {c.data_inicio} até {c.data_fim}
                          <p className="text-[11px] text-ink/50">{diasRestantes} dias restantes</p>
                        </td>
                        <td className="px-4 py-3 text-right font-mono font-bold text-sus-950">
                          {c.valor_total_contrato.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                          <p className="text-[10px] font-sans font-normal text-ink/50">
                            Saldo anual: {c.saldo_ano_atual.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                          </p>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <span className="font-mono text-sus-950">
                            {c.valor_gasto_ano_atual.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                          </span>
                          <div className="mt-1 flex items-center justify-end gap-1.5">
                            <div className="w-20 bg-sus-900/10 rounded-full h-1.5 overflow-hidden">
                              <div className={`h-full ${corAno}`} style={{ width: `${pctAno}%` }} />
                            </div>
                            <span className="text-[10px] font-bold text-ink/60">{pctAno}%</span>
                          </div>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <span className="font-mono text-sus-950">
                            {c.valor_gasto_mes_atual.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                          </span>
                          <p className="text-[10px] text-ink/50">
                            de {c.valor_mensal_teto.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                            {c.base_limite_mensal === "anual" ? " (anual ÷ 12)" : ""}
                          </p>
                          <div className="mt-1 flex items-center justify-end gap-1.5">
                            <div className="w-20 bg-sus-900/10 rounded-full h-1.5 overflow-hidden">
                              <div className={`h-full ${corMes}`} style={{ width: `${pctMes}%` }} />
                            </div>
                            <span className="text-[10px] font-bold text-ink/60">{pctMes}%</span>
                          </div>
                        </td>
                        <td className="px-4 py-3 text-right space-x-1.5 whitespace-nowrap">
                          <Button
                            type="button"
                            onClick={() => abrirPrecosContrato(c)}
                            className="!h-7 text-[11px] bg-white border border-sus-900/15 hover:bg-sand text-sus-950"
                          >
                            <Tag className="h-3 w-3 mr-1 text-teal" /> Preços
                          </Button>
                          {!ehPerfilLaboratorio && (
                            <Button
                              type="button"
                              onClick={() => {
                                setContratoEditando(c);
                                setFormContrato({
                                  laboratorio_id: String(c.laboratorio_id),
                                  numero_contrato: c.numero_contrato,
                                  processo_licitatorio: c.processo_licitatorio,
                                  objeto: c.objeto,
                                  data_inicio: c.data_inicio,
                                  data_fim: c.data_fim,
                                  valor_total_contrato: String(c.valor_total_contrato),
                                  valor_mensal_teto: String(c.valor_mensal_teto),
                                  base_limite_mensal: c.base_limite_mensal || "mensal",
                                  cota_exames_mensal: String(c.cota_exames_mensal),
                                  gestor_contrato: c.gestor_contrato,
                                  observacoes: c.observacoes,
                                });
                                setModalContratoAberto(true);
                              }}
                              className="!h-7 text-[11px] bg-white border border-sus-900/15 hover:bg-sand text-sus-950"
                            >
                              Editar
                            </Button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  {(!painelContratos || painelContratos.contratos.length === 0) && (
                    <tr>
                      <td colSpan={7} className="px-4 py-8 text-center text-ink/45 text-xs">
                        Nenhum contrato cadastrado até o momento.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {/* ========================================================================= */}
      {/* ABA 2: ESPELHO DO PRESTADOR (RELATÓRIO DISCRIMINADO)                      */}
      {/* ========================================================================= */}
      {aba === "espelho" && (
        <div className="space-y-4">
          {/* Limite mensal do prestador selecionado (verba do contrato) */}
          {(() => {
            const contrato = painelContratos?.contratos.find(
              (c) => c.laboratorio_id === Number(labSelecionadoId) && c.status === "ativo"
            );
            if (!contrato || contrato.valor_mensal_teto <= 0) return null;
            const pct = Math.min(100, Math.max(0, Math.round(contrato.percentual_consumido_mes)));
            const atingido = contrato.limite_mensal_atingido;
            const alerta = contrato.limite_mensal_alerta;
            return (
              <div
                className={`rounded-xl border p-3 print:hidden ${
                  atingido
                    ? "border-red-300 bg-red-50"
                    : alerta
                      ? "border-amber-300 bg-amber-50"
                      : "border-sus-900/15 bg-white"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs">
                    {atingido || alerta ? (
                      <AlertTriangle
                        className={`h-4 w-4 ${atingido ? "text-red-600" : "text-amber-600"}`}
                      />
                    ) : (
                      <Wallet className="h-4 w-4 text-teal" />
                    )}
                    <span className="font-bold text-sus-950">
                      {atingido
                        ? "Limite mensal do laboratório atingido"
                        : alerta
                          ? "Limite mensal próximo de ser atingido"
                          : "Limite mensal do laboratório"}
                    </span>
                    <span className="text-ink/60">· contrato {contrato.numero_contrato}</span>
                  </div>
                  <span className="font-mono text-xs font-bold text-sus-950">
                    {contrato.valor_gasto_mes_atual.toLocaleString("pt-BR", {
                      style: "currency",
                      currency: "BRL",
                    })}{" "}
                    <span className="font-normal text-ink/50">
                      de{" "}
                      {contrato.valor_mensal_teto.toLocaleString("pt-BR", {
                        style: "currency",
                        currency: "BRL",
                      })}{" "}
                      ({pct}%)
                    </span>
                  </span>
                </div>
                <div className="mt-2 h-1.5 w-full rounded-full bg-sus-900/10 overflow-hidden">
                  <div
                    className={`h-full ${
                      atingido ? "bg-red-500" : alerta ? "bg-amber-500" : "bg-teal"
                    }`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
                {atingido && (
                  <p className="mt-1.5 text-[11px] font-semibold text-red-700">
                    Novos lançamentos que ultrapassarem este limite serão bloqueados até a
                    suplementação da verba ou a virada da competência.
                  </p>
                )}
              </div>
            );
          })()}

          {/* Seletor de Visão de Faturamento (Concluídos vs Projetado) */}
          <div className="flex flex-wrap items-center justify-between gap-3 bg-white p-3.5 rounded-xl border border-sus-900/15 shadow-2xs print:hidden">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold text-sus-950 flex items-center gap-1.5">
                <Filter className="h-3.5 w-3.5 text-teal" /> Visão de Faturamento:
              </span>
              <div className="inline-flex rounded-lg border border-sus-900/15 bg-sand/50 p-0.5">
                <button
                  type="button"
                  onClick={() => setVisaoFaturamento("concluidos")}
                  className={`px-3 py-1.5 text-xs font-bold rounded-md transition ${
                    visaoFaturamento === "concluidos"
                      ? "bg-teal text-white shadow-2xs"
                      : "text-ink/65 hover:text-sus-950"
                  }`}
                >
                  Faturamento Final (Apenas Concluídos com PDF)
                </button>
                <button
                  type="button"
                  onClick={() => setVisaoFaturamento("projetado")}
                  className={`px-3 py-1.5 text-xs font-bold rounded-md transition ${
                    visaoFaturamento === "projetado"
                      ? "bg-teal text-white shadow-2xs"
                      : "text-ink/65 hover:text-sus-950"
                  }`}
                >
                  Faturamento Possível (Projeção Total Agendado)
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 text-[11px] text-ink/65">
              {visaoFaturamento === "concluidos" ? (
                <span className="text-emerald-700 font-medium">
                  ● Liquidação Oficial: pedidos recepcionados com laudo PDF conferido concluídos nesta competência (inclusive pendentes de meses anteriores).
                </span>
              ) : (
                <span className="text-amber-800 font-medium">
                  ● Projeção Financeira: simulação dos exames agendados no mês; os pendentes entram no faturamento final quando forem recepcionados e tiverem laudo conferido.
                </span>
              )}
              {!user?.laboratorio_id && (
                <Button
                  type="button"
                  variant="secondary"
                  disabled={busy || !labSelecionadoId || !comp}
                  onClick={recalcularPrecosEspelho}
                  className="text-xs py-1.5 px-3 flex items-center gap-1.5"
                  title="Atualiza os valores dos exames desta competência pelo contrato vigente e pela tabela SIGTAP da própria competência"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
                  Recalcular Preços
                </Button>
              )}
            </div>
          </div>

          {relatorioPrestador ? (
            <>
            <RelatorioLaboratorioFormalPrint
              competencia={relatorioPrestador.competencia || comp}
              laboratorioId={relatorioPrestador.laboratorio_id}
              laboratorioNome={relatorioPrestador.laboratorio_nome}
              cnes={relatorioPrestador.cnes_laboratorio}
              numeroContrato={relatorioPrestador.numero_contrato}
              responsavelTecnico={relatorioPrestador.responsavel_tecnico}
              itens={(Array.isArray(relatorioPrestador.itens)
                ? relatorioPrestador.itens
                : Array.isArray((relatorioPrestador as any).itens_agrupados)
                ? (relatorioPrestador as any).itens_agrupados
                : []
              ).map((it: any) => ({
                codigo_procedimento: it.codigo_procedimento || "",
                descricao_procedimento: it.descricao_procedimento || "",
                quantidade: Number(it.quantidade ?? it.quantidade_executada ?? 0),
                valor_unitario_sigtap: Number(it.valor_unitario_sigtap ?? 0),
                valor_unitario_contrato: Number(it.valor_unitario_contrato ?? it.valor_unitario ?? 0),
                valor_total_contrato: Number(
                  it.valor_total_contrato ??
                    it.valor_total ??
                    Number(it.valor_unitario_contrato ?? it.valor_unitario ?? 0) *
                      Number(it.quantidade ?? it.quantidade_executada ?? 1)
                ),
                origem_preco: it.origem_preco,
              }))}
              totalProcedimentos={Number(
                relatorioPrestador.total_exames ?? (relatorioPrestador as any).qtd_exames_total ?? 0
              )}
              valorTotalSigtap={Number(relatorioPrestador.valor_total_sigtap ?? 0)}
              valorTotalContrato={Number(
                relatorioPrestador.valor_total_contrato ?? relatorioPrestador.valor_total ?? 0
              )}
            />
            <Card className="p-6 border-sus-900/15 shadow-sm space-y-6 print:hidden">
              {/* CABEÇALHO DO ESPELHO */}
              <div className="border-b border-sus-900/10 pb-4 flex flex-wrap items-start justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-display font-bold text-lg text-sus-950">
                      {relatorioPrestador.laboratorio_nome}
                    </span>
                    <Badge
                      variant={
                        relatorioPrestador.congelado_em || relatorioPrestador.liberado_visualizacao_lab
                          ? "success"
                          : "warning"
                      }
                    >
                      {relatorioPrestador.congelado_em
                        ? "✓ Homologado pela Secretaria"
                        : relatorioPrestador.liberado_visualizacao_lab
                          ? "Liberado pela Secretaria"
                          : "Pendente Homologação"}
                    </Badge>
                    <Badge variant={visaoFaturamento === "concluidos" ? "default" : "outline"}>
                      {visaoFaturamento === "concluidos" ? "Faturamento Final" : "Faturamento Projetado"}
                    </Badge>
                    {relatorioPrestador.congelado_em && (
                      <Badge variant="success">
                        Homologado/Congelado em {new Date(relatorioPrestador.congelado_em).toLocaleString("pt-BR")}
                      </Badge>
                    )}
                  </div>
                  {relatorioPrestador.congelado_em && (
                    <p className="text-xs text-emerald-900 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2 mt-2">
                      <b className="font-bold">Produção mensal HOMOLOGADA</b> em{" "}
                      {new Date(relatorioPrestador.congelado_em).toLocaleString("pt-BR")} — esta
                      competência foi definida no momento da aprovação e não muda mais. Portal do
                      prestador:{" "}
                      <b>{relatorioPrestador.liberado_visualizacao_lab ? "LIBERADO" : "não liberado"}</b>.
                      {Number(relatorioPrestador.qtd_solicitacoes_pos_congelamento ?? 0) > 0 ? (
                        <>
                          {" "}Exames concluídos depois disso já estão anotados para a próxima
                          competência: <b>{relatorioPrestador.qtd_solicitacoes_pos_congelamento}</b> pedido(s),{" "}
                          <b>{relatorioPrestador.qtd_exames_pos_congelamento}</b> exame(s) (
                          {Number(relatorioPrestador.valor_pos_congelamento ?? 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}).
                        </>
                      ) : (
                        " Novos laudos passam a valer na competência seguinte."
                      )}
                    </p>
                  )}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-6 gap-y-1 text-xs text-ink/65 mt-2">
                    <p><span className="font-semibold text-sus-950">CNES:</span> {relatorioPrestador.cnes_laboratorio || "—"}</p>
                    <p><span className="font-semibold text-sus-950">Responsável:</span> {relatorioPrestador.responsavel_tecnico || "—"}</p>
                    <p><span className="font-semibold text-sus-950">Horário:</span> {relatorioPrestador.horario_funcionamento || "—"}</p>
                    <p><span className="font-semibold text-sus-950">Contrato:</span> {relatorioPrestador.numero_contrato || "Geral"}</p>
                  </div>
                </div>

                <div className="flex items-center gap-2 print:hidden">
                  <Button
                    type="button"
                    onClick={() => window.print()}
                    className="bg-white border border-sus-900/15 hover:bg-sand text-sus-950 text-xs font-bold flex items-center gap-1.5"
                  >
                    <Printer className="h-4 w-4 text-teal" /> Imprimir Relatório
                  </Button>
                </div>
              </div>

              {/* CARDS COMPARATIVOS DE FATURAMENTO (DOIS VALORES E PROJEÇÃO) */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 print:grid-cols-4">
                {/* CARD 1: VALOR CONTRATO (VALOR PRATICADO) */}
                <div className="p-3.5 bg-teal/5 border border-teal/20 rounded-xl">
                  <div className="flex items-center justify-between text-ink/60 text-xs mb-1">
                    <span className="font-bold text-teal flex items-center gap-1">
                      <DollarSign className="h-3.5 w-3.5" /> Total Contrato (Pactuado)
                    </span>
                    <span className="font-mono text-[10px] bg-teal/10 text-teal px-1.5 py-0.2 rounded font-bold">
                      {relatorioPrestador.total_exames ?? 0} exames
                    </span>
                  </div>
                  <div className="text-xl font-bold font-mono text-teal">
                    {(Number(relatorioPrestador.valor_total_contrato ?? relatorioPrestador.valor_total) || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                  </div>
                  <p className="text-[10px] text-ink/60 mt-1">
                    {visaoFaturamento === "concluidos" ? "Apenas exames com laudo homologado" : "Inclui projeção dos agendados"}
                  </p>
                </div>

                {/* CARD 2: VALOR TABELA SUS (SIGTAP) */}
                <div className="p-3.5 bg-sand/50 border border-sus-900/15 rounded-xl">
                  <div className="flex items-center justify-between text-ink/60 text-xs mb-1">
                    <span className="font-bold text-sus-900 flex items-center gap-1">
                      <FileSpreadsheet className="h-3.5 w-3.5 text-sus-900" /> Tabela SUS (SIGTAP)
                    </span>
                    <span className="font-mono text-[10px] bg-sus-900/10 text-sus-900 px-1.5 py-0.2 rounded font-bold">
                      Federal
                    </span>
                  </div>
                  <div className="text-xl font-bold font-mono text-sus-950">
                    {(Number(relatorioPrestador.valor_total_sigtap) || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                  </div>
                  <p className="text-[10px] text-ink/60 mt-1">
                    Repasse federal base SIGTAP para SIA-SUS
                  </p>
                </div>

                {/* CARD 3: APORTE / COMPLEMENTO MUNICIPAL */}
                <div className="p-3.5 bg-sand/50 border border-sus-900/15 rounded-xl">
                  <div className="flex items-center justify-between text-ink/60 text-xs mb-1">
                    <span className="font-bold text-sus-900 flex items-center gap-1">
                      <TrendingUp className="h-3.5 w-3.5 text-teal" /> Complemento Municipal
                    </span>
                    <span className="font-mono text-[10px] bg-sus-900/10 text-sus-900 px-1.5 py-0.2 rounded font-bold">
                      Prefeitura
                    </span>
                  </div>
                  <div className="text-xl font-bold font-mono text-sus-950">
                    {Math.max(
                      0,
                      (Number(relatorioPrestador.valor_total_contrato ?? relatorioPrestador.valor_total) || 0) -
                        (Number(relatorioPrestador.valor_total_sigtap) || 0)
                    ).toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                  </div>
                  <p className="text-[10px] text-teal/70 mt-1">
                    Diferença entre Contrato e Tabela SUS
                  </p>
                </div>

                {/* CARD 4: PENDENTES / PROJEÇÃO RESTANTE */}
                <div className="p-3.5 bg-amber-50/50 border border-amber-200 rounded-xl">
                  <div className="flex items-center justify-between text-ink/60 text-xs mb-1">
                    <span className="font-bold text-amber-900 flex items-center gap-1">
                      <Clock className="h-3.5 w-3.5 text-amber-700" /> Pendentes / Em Aberto
                    </span>
                    <span className="font-mono text-[10px] bg-amber-100 text-amber-800 px-1.5 py-0.2 rounded font-bold">
                      {relatorioPrestador.qtd_exames_pendentes ?? 0} agendados
                    </span>
                  </div>
                  <div className="text-xl font-bold font-mono text-amber-900">
                    {(Number(relatorioPrestador.valor_pendente_contrato) || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                  </div>
                  <p className="text-[10px] text-amber-700 mt-1">
                    Valor a faturar se concluírem coleta e laudo
                  </p>
                </div>
              </div>

              {/* TABELA DE ITENS EXECUTADOS COM OS 2 VALORES */}
              {(() => {
                const itensPrestador = Array.isArray(relatorioPrestador.itens)
                  ? relatorioPrestador.itens
                  : Array.isArray((relatorioPrestador as any).itens_agrupados)
                  ? (relatorioPrestador as any).itens_agrupados
                  : [];
                return (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-sus-900/15 bg-sand/60 font-semibold uppercase text-sus-900/70">
                          <th className="px-3 py-2.5">Código SIGTAP</th>
                          <th className="px-3 py-2.5">Procedimento / Exame</th>
                          <th className="px-3 py-2.5 text-center">Origem Preço</th>
                          <th className="px-3 py-2.5 text-center">Qtd</th>
                          <th className="px-3 py-2.5 text-right">Unit. SUS</th>
                          <th className="px-3 py-2.5 text-right">Total SUS</th>
                          <th className="px-3 py-2.5 text-right">Unit. Contrato</th>
                          <th className="px-3 py-2.5 text-right">Total Contrato</th>
                        </tr>
                      </thead>
                      <tbody>
                        {itensPrestador.map((it: any) => {
                          const vlrUnitSigtap = Number(it.valor_unitario_sigtap ?? 0);
                          const vlrTotalSigtap = Number(it.valor_total_sigtap ?? (vlrUnitSigtap * (it.quantidade ?? 1)));
                          const vlrUnitContrato = Number(it.valor_unitario_contrato ?? it.valor_unitario ?? 0);
                          const vlrTotalContrato = Number(it.valor_total_contrato ?? it.valor_total ?? (vlrUnitContrato * (it.quantidade ?? 1)));

                          return (
                            <tr key={it.sigtap_id} className="border-b border-sus-900/5 hover:bg-sand/20">
                              <td className="px-3 py-2 font-mono text-ink/70">{it.codigo_procedimento}</td>
                              <td className="px-3 py-2 font-medium text-sus-950">{it.descricao_procedimento}</td>
                              <td className="px-3 py-2 text-center">
                                {it.origem_preco === "contrato_custom" || it.origem_preco === "contrato_customizado" ? (
                                  <span className="inline-flex items-center px-2 py-0.5 rounded text-[10px] font-bold bg-purple-50 text-purple-700 border border-purple-200">
                                    Tabela Contrato
                                  </span>
                                ) : it.origem_preco === "combinado_local" ? (
                                  <span className="inline-flex items-center px-2 py-0.5 rounded text-[10px] font-bold bg-teal/10 text-teal border border-teal/25">
                                    Contrato Local
                                  </span>
                                ) : (
                                  <span className="inline-flex items-center px-2 py-0.5 rounded text-[10px] font-bold bg-slate-50 text-slate-600 border border-slate-200">
                                    SIGTAP SUS
                                  </span>
                                )}
                              </td>
                              <td className="px-3 py-2 text-center font-bold text-sus-950">
                                {it.quantidade ?? it.quantidade_executada ?? 0}
                              </td>
                              <td className="px-3 py-2 text-right font-mono text-ink/70">
                                {vlrUnitSigtap.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                              </td>
                              <td className="px-3 py-2 text-right font-mono text-sus-900 font-medium">
                                {vlrTotalSigtap.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                              </td>
                              <td className="px-3 py-2 text-right font-mono text-ink/80">
                                {vlrUnitContrato.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                              </td>
                              <td className="px-3 py-2 text-right font-mono font-bold text-teal">
                                {vlrTotalContrato.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                              </td>
                            </tr>
                          );
                        })}
                        {itensPrestador.length === 0 && (
                          <tr>
                            <td colSpan={8} className="px-3 py-8 text-center text-ink/40">
                              Nenhum exame apurado nesta competência para a visão selecionada ({visaoFaturamento === "concluidos" ? "Concluídos" : "Projetado"}).
                            </td>
                          </tr>
                        )}
                      </tbody>
                      {/* TOTALIZADOR COM OS DOIS VALORES LADO A LADO */}
                      <tfoot>
                        <tr className="bg-sand/60 font-bold border-t-2 border-sus-900/15">
                          <td colSpan={3} className="px-3 py-3 uppercase text-sus-950">
                            Total Geral ({relatorioPrestador.competencia}) · {visaoFaturamento === "concluidos" ? "Concluídos" : "Projetados"}
                          </td>
                          <td className="px-3 py-3 text-center text-sm text-sus-950">
                            {relatorioPrestador.total_exames ?? (relatorioPrestador as any).qtd_exames_total ?? 0}
                          </td>
                          <td className="px-3 py-3 text-right text-xs text-ink/50">—</td>
                          <td className="px-3 py-3 text-right font-mono text-sm text-sus-900">
                            {(Number(relatorioPrestador.valor_total_sigtap) || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                          </td>
                          <td className="px-3 py-3 text-right text-xs text-ink/50">—</td>
                          <td className="px-3 py-3 text-right font-mono text-base text-teal">
                            {(Number(relatorioPrestador.valor_total_contrato ?? relatorioPrestador.valor_total) || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                          </td>
                        </tr>
                      </tfoot>
                    </table>
                  </div>
                );
              })()}

              {/* BLOCO DE GOVERNANÇA E APROVAÇÃO SECRETARIA */}
              {!ehPerfilLaboratorio && (
                <div ref={governancaRef} className="p-4 bg-sand/30 border border-sus-900/10 rounded-xl space-y-3 print:hidden scroll-mt-24">
                  <div className="flex items-center justify-between">
                    <p className="text-xs font-bold text-sus-950 flex items-center gap-1.5">
                      <FileCheck className="h-4 w-4 text-teal" /> Parecer e Homologação da Secretaria Municipal de Saúde
                    </p>
                    <label className="flex items-center gap-2 text-xs font-semibold text-sus-950 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={liberarVisualizacaoLab}
                        onChange={(e) => setLiberarVisualizacaoLab(e.target.checked)}
                        className="rounded border-sus-900/20 text-teal"
                      />
                      Liberar visualização imediata no Portal do Prestador
                    </label>
                  </div>

                  {relatorioPrestador.congelado_em ? (
                    <p className="text-xs font-semibold text-emerald-900 bg-emerald-50 border-2 border-emerald-300 rounded-lg px-3 py-2 flex items-start gap-2">
                      <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0 mt-px" />
                      <span>
                        <b>✓ Produção mensal já HOMOLOGADA</b> em{" "}
                        {new Date(relatorioPrestador.congelado_em).toLocaleString("pt-BR")}
                        {relatorioPrestador.aprovado_por
                          ? ` por ${relatorioPrestador.aprovado_por}`
                          : ""}
                        . Salvar de novo só atualiza a liberação do portal/parecer — os exames e
                        valores homologados não são recapturados. Laudos novos entram na
                        competência seguinte.
                      </span>
                    </p>
                  ) : (
                    <p className="text-xs text-ink/60">
                      Ao aprovar, os exames e valores desta competência são congelados: laudos
                      concluídos depois entram automaticamente na próxima competência.
                    </p>
                  )}

                  <Input
                    type="text"
                    placeholder="Parecer da auditoria/conferência da Secretaria de Saúde..."
                    value={parecerAprovacao}
                    onChange={(e) => setParecerAprovacao(e.target.value)}
                    className="text-xs bg-white"
                  />

                  {homologacaoConcluida && (
                    <div
                      role="status"
                      className="rounded-xl border-2 border-emerald-500 bg-emerald-50 px-4 py-3.5 text-emerald-950 flex items-start gap-3 shadow-sm"
                    >
                      <CheckCircle2 className="h-9 w-9 text-emerald-600 shrink-0" />
                      <div className="space-y-1">
                        <p className="font-display text-base font-bold">
                          ✓ Produção mensal HOMOLOGADA com sucesso!
                        </p>
                        <p className="text-xs">
                          <b>{homologacaoConcluida.laboratorioNome}</b> · Competência{" "}
                          {formatarCompetencia(homologacaoConcluida.competencia)} ·{" "}
                          {homologacaoConcluida.valorTotal.toLocaleString("pt-BR", {
                            style: "currency",
                            currency: "BRL",
                          })}{" "}
                          · {homologacaoConcluida.totalExames} exame(s) homologado(s).
                        </p>
                        <p className="text-xs">
                          Homologado em {new Date(homologacaoConcluida.quando).toLocaleString("pt-BR")}.{" "}
                          {homologacaoConcluida.liberado
                            ? "O laboratório já consegue visualizar esta produção no portal do prestador."
                            : "O portal do prestador NÃO foi liberado — marque “Liberar visualização” acima e clique novamente em atualizar se desejar liberar."}
                        </p>
                        <p className="text-xs text-emerald-900/80">
                          Os exames e valores desta competência estão congelados: laudos concluídos
                          a partir de agora entram automaticamente na próxima competência.
                        </p>
                      </div>
                    </div>
                  )}

                  <div className="flex flex-wrap items-center justify-end gap-3">
                    {relatorioPrestador.congelado_em && !homologacaoConcluida && (
                      <span className="text-xs font-bold text-emerald-700 flex items-center gap-1.5 mr-auto">
                        <CheckCircle2 className="h-4 w-4" /> Homologação concluída — abaixo só
                        atualiza parecer/liberação
                      </span>
                    )}
                    <Button
                      type="button"
                      disabled={busy || aprovando}
                      onClick={aprovarFaturamento}
                      className={
                        homologacaoConcluida || relatorioPrestador.congelado_em
                          ? "bg-white border-2 border-emerald-600 text-emerald-800 hover:bg-emerald-50 font-bold text-xs"
                          : "bg-teal hover:bg-teal/90 text-white font-bold text-xs"
                      }
                    >
                      <CheckCircle2 className="h-4 w-4 mr-1.5" />
                      {aprovando
                        ? "Homologando..."
                        : homologacaoConcluida
                          ? "Homologado ✓ — Atualizar parecer/liberação"
                          : relatorioPrestador.congelado_em
                            ? "Atualizar Homologação (parecer/liberação)"
                            : "Aprovar e Homologar Produção Mensal"}
                    </Button>
                  </div>
                </div>
              )}
            </Card>
            </>
          ) : (
            <Card className="p-8 text-center border-sus-900/10 text-ink/50 text-xs">
              Selecione o laboratório e a competência para visualizar o espelho do faturamento.
            </Card>
          )}
        </div>
      )}

      {/* ========================================================================= */}
      {/* ABA 3: FPO & SIA/SUS                                                      */}
      {/* ========================================================================= */}
      {aba === "fpo" && (
        <div className="space-y-4">
          {!ehPerfilLaboratorio && (
            <div className="flex justify-end">
              <Button
                type="button"
                onClick={() => {
                  setFormFpo({
                    laboratorio_id: labSelecionadoId || (labs[0] ? String(labs[0].id) : ""),
                    cnes_prestador: "",
                    numero_fpo: `FPO-${comp.replace("-", "")}`,
                    teto_fisico_programado: "1000",
                    teto_financeiro_programado: "10000",
                  });
                  setModalFpoAberto(true);
                }}
                className="bg-teal hover:bg-teal/90 text-white font-bold text-xs flex items-center gap-1.5"
              >
                <Plus className="h-4 w-4" /> Cadastrar Programação FPO
              </Button>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {fpos.map((f) => (
              <Card key={f.id} className="p-5 border-sus-900/10 shadow-xs space-y-3">
                <div className="flex items-center justify-between border-b border-sus-900/10 pb-2">
                  <div>
                    <span className="font-mono font-bold text-sm text-sus-950">{f.numero_fpo}</span>
                    <p className="text-xs text-ink/60">{f.laboratorio_nome} · Competência {f.competencia}</p>
                  </div>
                  <Badge variant="outline">{f.status}</Badge>
                </div>

                <div className="grid grid-cols-2 gap-2 text-xs">
                  <div className="p-2 bg-sand/30 rounded-lg">
                    <p className="text-[10px] text-ink/50 font-bold uppercase">Teto Físico Programado</p>
                    <p className="font-bold text-sus-950 text-sm mt-0.5">{f.teto_fisico_programado} exames</p>
                    <p className="text-[10px] text-ink/50">Executado: {f.total_fisico_executado}</p>
                  </div>
                  <div className="p-2 bg-sand/30 rounded-lg">
                    <p className="text-[10px] text-ink/50 font-bold uppercase">Teto Financeiro</p>
                    <p className="font-bold text-teal text-sm mt-0.5">
                      {f.teto_financeiro_programado.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                    </p>
                    <p className="text-[10px] text-ink/50">
                      Executado: {f.total_financeiro_executado.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                    </p>
                  </div>
                </div>

                <div className="flex justify-end pt-2 border-t border-sus-900/5">
                  <Button
                    type="button"
                    onClick={() => exportarSia(f.id)}
                    className="bg-white border border-sus-900/15 hover:bg-sand text-sus-950 text-xs font-bold flex items-center gap-1.5"
                  >
                    <Download className="h-4 w-4 text-teal" /> Exportar Layout SIA/SUS (.txt)
                  </Button>
                </div>
              </Card>
            ))}

            {fpos.length === 0 && (
              <div className="col-span-2 p-8 text-center text-xs text-ink/45 bg-white rounded-xl border border-dashed border-sus-900/15">
                Nenhuma FPO programada para a competência selecionada.
              </div>
            )}
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* ABA 4: AUDITORIA & GASTOS POR CIDADÃO (BI)                                */}
      {/* ========================================================================= */}
      {aba === "bi_pacientes" && (
        <div className="space-y-4">
          <Card className="p-4 border-sus-900/10 shadow-xs space-y-3 print:hidden">
            <div className="flex items-center gap-2">
              <Search className="h-4 w-4 text-ink/40" />
              <Input
                type="text"
                placeholder="Buscar paciente por nome ou CPF..."
                value={buscaPacienteBi}
                onChange={(e) => setBuscaPacienteBi(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && carregarBiRanking(1)}
                className="text-xs"
              />
              <Button
                type="button"
                onClick={() => carregarBiRanking(1)}
                className="text-xs font-bold bg-teal text-white"
              >
                Pesquisar
              </Button>
            </div>

            <div className="flex flex-wrap items-end gap-3 border-t border-sus-900/10 pt-3">
              <div className="w-[190px]">
                <Label>Dia dos exames (opcional)</Label>
                <div className="flex items-center gap-2">
                  <Calendar className="h-4 w-4 text-ink/40" />
                  <Input
                    type="date"
                    value={diaBi}
                    min={`${comp}-01`}
                    max={`${comp}-${String(ultimoDiaDoMes(comp)).padStart(2, "0")}`}
                    onChange={(e) => selecionarDiaBi(e.target.value)}
                    className="text-xs"
                  />
                </div>
              </div>
              <Button
                type="button"
                onClick={() => selecionarDiaBi("")}
                disabled={!diaBi}
                className={
                  diaBi === ""
                    ? "!h-8 text-xs font-bold bg-teal text-white"
                    : "!h-8 text-xs bg-white border border-sus-900/15 hover:bg-sand text-sus-950"
                }
              >
                Mês inteiro
              </Button>
              <p className="text-[11px] text-ink/55 ml-auto">
                {diaBi
                  ? `Conferindo o lote de ${formatarDataCurta(diaBi)}`
                  : "Conferindo todos os dias da competência selecionada"}
              </p>
            </div>
          </Card>

          <Card className="overflow-hidden border-sus-900/10 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sus-900/10 bg-sand/40 px-4 py-2.5">
              <span className="text-xs font-bold uppercase tracking-wide text-sus-900/60">
                Cidadãos{" "}
                {diaBi
                  ? `de ${formatarDataCurta(diaBi)}`
                  : `da competência ${comp.slice(5, 7)}/${comp.slice(0, 4)}`}
                {nomeLaboratorioSelecionado ? ` · ${nomeLaboratorioSelecionado}` : ""}
              </span>
              <span className="text-xs text-ink/60">
                {totalBi} cidadão(s) ·{" "}
                <strong className="font-mono text-teal">
                  {rankingBi
                    .reduce((s, p) => s + p.total_gasto, 0)
                    .toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                </strong>{" "}
                nesta página
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-sus-900/10 bg-sand text-xs uppercase text-sus-900/60">
                    <th className="px-4 py-3 font-semibold">Cidadão / Paciente</th>
                    <th className="px-4 py-3 font-semibold">CPF</th>
                    <th className="px-4 py-3 font-semibold">CNS</th>
                    <th className="px-4 py-3 font-semibold text-center">Qtd Exames</th>
                    <th className="px-4 py-3 font-semibold text-right">Recursos Investidos</th>
                    <th className="px-4 py-3 font-semibold text-right">Extrato</th>
                  </tr>
                </thead>
                <tbody>
                  {rankingBi.map((p) => (
                    <tr key={p.paciente_id} className="border-b border-sus-900/5 last:border-0 hover:bg-sand/30">
                      <td className="px-4 py-3 font-semibold text-sus-950">{p.paciente_nome}</td>
                      <td className="px-4 py-3 font-mono text-xs">{p.paciente_cpf || "—"}</td>
                      <td className="px-4 py-3 font-mono text-xs">{p.paciente_cns || "—"}</td>
                      <td className="px-4 py-3 text-center font-bold text-sus-950">{p.qtd_exames}</td>
                      <td className="px-4 py-3 text-right font-mono font-bold text-teal">
                        {p.total_gasto.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <Button
                          type="button"
                          onClick={() => verExtratoPaciente(p.paciente_id)}
                          className="!h-7 text-xs bg-white border border-sus-900/15 hover:bg-sand text-sus-950"
                        >
                          Ver Histórico Completo
                        </Button>
                      </td>
                    </tr>
                  ))}
                  {rankingBi.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-4 py-8 text-center text-ink/45 text-xs">
                        Nenhum registro encontrado.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <Paginacao
              page={pageBi}
              pages={pagesBi}
              total={totalBi}
              pageSize={tamanhoPaginaBi}
              onPageSize={(n) => {
                setTamanhoPaginaBi(n);
                carregarBiRanking(1);
              }}
              opcoesPageSize={[25, 50, 100, 200]}
              onPage={(p) => carregarBiRanking(p)}
            />
          </Card>
        </div>
      )}

      {/* ========================================================================= */}
      {/* ABA 5: BPA CONSOLIDADO (LEGADO COMPATÍVEL)                                */}
      {/* ========================================================================= */}
      {aba === "consolidado" && (
        <Card className="overflow-hidden border-sus-900/10 shadow-xs">
          <div className="p-3 bg-sand/30 border-b border-sus-900/10 flex items-center justify-between">
            <span className="text-xs font-semibold text-ink/65">
              Boletim de Produção Ambulatorial Consolidado (BPA-C)
            </span>
            <Button
              type="button"
              onClick={exportarBpaCsv}
              disabled={busy || !resumoBpa || resumoBpa.total_procedimentos === 0}
              className="!h-8 text-xs bg-teal hover:bg-teal/90 text-white font-bold"
            >
              <Download className="h-3.5 w-3.5 mr-1" /> Baixar CSV BPA
            </Button>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-sus-900/10 bg-sand text-xs uppercase text-sus-900/60">
                  <th className="px-4 py-3 font-semibold">Código</th>
                  <th className="px-4 py-3 font-semibold">Procedimento SIGTAP</th>
                  <th className="px-4 py-3 font-semibold text-center">Quantidade</th>
                  <th className="px-4 py-3 font-semibold text-right">Valor Unitário</th>
                  <th className="px-4 py-3 font-semibold text-right">Valor Total</th>
                </tr>
              </thead>
              <tbody>
                {(resumoBpa?.itens || []).map((it) => (
                  <tr key={it.codigo} className="border-b border-sus-900/5 hover:bg-sand/20">
                    <td className="px-4 py-3 font-mono text-xs">{it.codigo}</td>
                    <td className="px-4 py-3 text-xs font-medium text-sus-950">{it.descricao}</td>
                    <td className="px-4 py-3 text-center font-bold text-sus-950">{it.quantidade}</td>
                    <td className="px-4 py-3 text-right font-mono text-xs">
                      {it.valor_unitario.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-bold text-teal text-xs">
                      {it.valor_total.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                    </td>
                  </tr>
                ))}
                {(!resumoBpa || (resumoBpa.itens || []).length === 0) && (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-ink/45 text-xs">
                      Nenhum procedimento no consolidado BPA desta competência.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* ========================================================================= */}
      {/* ABA 6: NOMINAL EXAMES PRONTOS (LEGADO COMPATÍVEL)                         */}
      {/* ========================================================================= */}
      {aba === "nominal" && (
        <Card className="overflow-hidden border-sus-900/10 shadow-xs">
          <div className="p-3 bg-sand/30 border-b border-sus-900/10 flex items-center justify-between">
            <span className="text-xs font-semibold text-ink/65">
              Exames coletados aguardando faturamento:
            </span>
            <Button
              type="button"
              onClick={faturarNominal}
              disabled={busy || selNominal.length === 0}
              className="!h-8 text-xs bg-teal hover:bg-teal/90 text-white font-bold"
            >
              <CheckCircle2 className="h-3.5 w-3.5 mr-1" /> Marcar {selNominal.length} como Faturados
            </Button>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-sus-900/10 bg-sand text-xs uppercase text-sus-900/60">
                  <th className="px-4 py-3 w-10 text-center">
                    <input
                      type="checkbox"
                      checked={selNominal.length > 0 && selNominal.length === listaNominal.length}
                      onChange={todosNominal}
                      className="h-4 w-4 rounded border-sus-900/20 text-teal"
                    />
                  </th>
                  <th className="px-4 py-3 font-semibold">Paciente</th>
                  <th className="px-4 py-3 font-semibold">Procedimento</th>
                  <th className="px-4 py-3 font-semibold">Competência</th>
                  <th className="px-4 py-3 font-semibold">Laboratório</th>
                </tr>
              </thead>
              <tbody>
                {listaNominal.map((s) => (
                  <tr key={s.id} className="border-b border-sus-900/5 last:border-0 hover:bg-sand/30">
                    <td className="px-4 py-3 text-center">
                      <input
                        type="checkbox"
                        checked={selNominal.includes(s.id)}
                        onChange={() => toggleNominal(s.id)}
                        className="h-4 w-4 rounded border-sus-900/20 text-teal"
                      />
                    </td>
                    <td className="px-4 py-3 font-semibold text-sus-950">{s.paciente_nome}</td>
                    <td className="px-4 py-3 text-xs">
                      {s.procedimento_descricao}
                      <p className="text-[11px] font-mono text-ink/50">{s.procedimento_codigo}</p>
                    </td>
                    <td className="px-4 py-3 text-xs">{s.competencia}</td>
                    <td className="px-4 py-3 text-xs text-ink/75">{s.laboratorio}</td>
                  </tr>
                ))}
                {listaNominal.length === 0 && (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-ink/45 text-xs">
                      Nenhum exame realizado pronto para faturar nesta competência.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <Paginacao
            page={pageNominal}
            pages={pagesNominal}
            total={totalNominal}
            onPage={(p) => carregarNominal(p)}
          />
        </Card>
      )}

      {/* ========================================================================= */}
      {/* MODAL: NOVO / EDITAR CONTRATO                                             */}
      {/* ========================================================================= */}
      {modalContratoAberto && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-xs p-4">
          <div className="w-full max-w-xl rounded-2xl bg-white p-6 shadow-xl border border-sus-900/10 space-y-4">
            <div className="flex items-center justify-between border-b border-sus-900/10 pb-3">
              <h3 className="font-display font-bold text-base text-sus-950">
                {contratoEditando ? "Editar Contrato de Prestador" : "Novo Contrato de Prestador"}
              </h3>
              <button onClick={() => setModalContratoAberto(false)} className="text-ink/40 hover:text-ink">
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="grid grid-cols-2 gap-3 text-xs">
              <div className="col-span-2">
                <Label>Laboratório Conveniado *</Label>
                <Select
                  value={formContrato.laboratorio_id}
                  onChange={(e) => setFormContrato({ ...formContrato, laboratorio_id: e.target.value })}
                >
                  <option value="">Selecione...</option>
                  {labs.map((l) => (
                    <option key={l.id} value={l.id}>{l.nome}</option>
                  ))}
                </Select>
              </div>

              <div>
                <Label>Número do Contrato *</Label>
                <Input
                  value={formContrato.numero_contrato}
                  onChange={(e) => setFormContrato({ ...formContrato, numero_contrato: e.target.value })}
                  placeholder="Ex: 042/2026"
                />
              </div>

              <div>
                <Label>Processo Licitatório</Label>
                <Input
                  value={formContrato.processo_licitatorio}
                  onChange={(e) => setFormContrato({ ...formContrato, processo_licitatorio: e.target.value })}
                  placeholder="Ex: Pregão 015/2026"
                />
              </div>

              <div>
                <Label>Data Início *</Label>
                <Input
                  type="date"
                  value={formContrato.data_inicio}
                  onChange={(e) => setFormContrato({ ...formContrato, data_inicio: e.target.value })}
                />
              </div>

              <div>
                <Label>Data Fim / Término *</Label>
                <Input
                  type="date"
                  value={formContrato.data_fim}
                  onChange={(e) => setFormContrato({ ...formContrato, data_fim: e.target.value })}
                />
              </div>

              <div>
                <Label>Valor Anual do Contrato (R$) *</Label>
                <Input
                  type="number"
                  value={formContrato.valor_total_contrato}
                  onChange={(e) => setFormContrato({ ...formContrato, valor_total_contrato: e.target.value })}
                />
              </div>

              <div>
                <Label>Base do Limite Mensal</Label>
                <div className="mt-1 inline-flex w-full rounded-lg border border-sus-900/15 bg-sand/50 p-0.5">
                  <button
                    type="button"
                    onClick={() => setFormContrato({ ...formContrato, base_limite_mensal: "anual" })}
                    className={`flex-1 rounded-md px-2 py-1.5 text-[11px] font-bold transition ${
                      formContrato.base_limite_mensal === "anual"
                        ? "bg-teal text-white shadow-2xs"
                        : "text-ink/65 hover:text-sus-950"
                    }`}
                  >
                    Anual ÷ 12
                  </button>
                  <button
                    type="button"
                    onClick={() => setFormContrato({ ...formContrato, base_limite_mensal: "mensal" })}
                    className={`flex-1 rounded-md px-2 py-1.5 text-[11px] font-bold transition ${
                      formContrato.base_limite_mensal === "mensal"
                        ? "bg-teal text-white shadow-2xs"
                        : "text-ink/65 hover:text-sus-950"
                    }`}
                  >
                    Mensal
                  </button>
                </div>
              </div>

              <div>
                <Label>Teto Mensal (R$)</Label>
                <Input
                  type="number"
                  value={
                    formContrato.base_limite_mensal === "anual"
                      ? String(Math.round(((Number(formContrato.valor_total_contrato) || 0) / 12) * 100) / 100)
                      : formContrato.valor_mensal_teto
                  }
                  readOnly={formContrato.base_limite_mensal === "anual"}
                  onChange={(e) => setFormContrato({ ...formContrato, valor_mensal_teto: e.target.value })}
                  className={formContrato.base_limite_mensal === "anual" ? "bg-sand/60 font-mono" : "font-mono"}
                />
                <p className="mt-1 text-[10px] text-ink/55">
                  {formContrato.base_limite_mensal === "anual"
                    ? "Calculado automaticamente: valor anual ÷ 12."
                    : "Valor mensal individual deste laboratório."}
                </p>
              </div>

              <div>
                <Label>Cota Exames / Mês</Label>
                <Input
                  type="number"
                  value={formContrato.cota_exames_mensal}
                  onChange={(e) => setFormContrato({ ...formContrato, cota_exames_mensal: e.target.value })}
                />
              </div>

              <div>
                <Label>Gestor / Fiscal do Contrato</Label>
                <Input
                  value={formContrato.gestor_contrato}
                  onChange={(e) => setFormContrato({ ...formContrato, gestor_contrato: e.target.value })}
                />
              </div>

              <div className="col-span-2">
                <Label>Objeto do Contrato</Label>
                <Input
                  value={formContrato.objeto}
                  onChange={(e) => setFormContrato({ ...formContrato, objeto: e.target.value })}
                />
              </div>
            </div>

            <div className="rounded-xl border border-teal/25 bg-teal/5 p-3 text-[11px] text-ink/75">
              <strong className="text-sus-950">Como funciona:</strong> com a base{" "}
              <strong>Anual ÷ 12</strong>, o sistema divide a verba anual em 12 meses e usa esse valor como
              limite mensal do laboratório. Na base <strong>Mensal</strong>, você informa o limite de cada
              laboratório. Ao lançar exames, o sistema bloqueia o lote que ultrapassar o limite mensal e
              exibe o alerta na tela de faturamento.
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-sus-900/10">
              <Button type="button" onClick={() => setModalContratoAberto(false)} className="bg-white border text-ink">
                Cancelar
              </Button>
              <Button type="button" disabled={busy} onClick={salvarContrato} className="bg-teal text-white font-bold">
                {busy ? "Salvando..." : "Salvar Contrato"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL: PREÇOS CUSTOMIZADOS DO CONTRATO                                    */}
      {/* ========================================================================= */}
      {modalPrecosAberto && contratoPrecoSel && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-xs p-4">
          <div className="w-full max-w-2xl rounded-2xl bg-white p-6 shadow-xl border border-sus-900/10 space-y-4 max-h-[90vh] flex flex-col">
            <div className="flex items-center justify-between border-b border-sus-900/10 pb-3">
              <div>
                <h3 className="font-display font-bold text-base text-sus-950 flex items-center gap-1.5">
                  <Tag className="h-4 w-4 text-teal" /> Preços Customizados · Contrato {contratoPrecoSel.numero_contrato}
                </h3>
                <p className="text-xs text-ink/60">{contratoPrecoSel.laboratorio_nome}</p>
              </div>
              <button onClick={() => setModalPrecosAberto(false)} className="text-ink/40 hover:text-ink">
                <X className="h-5 w-5" />
              </button>
            </div>

            {/* ADICIONAR NOVO PREÇO */}
            <div className="p-3 bg-sand/30 border border-sus-900/10 rounded-xl space-y-2">
              <p className="text-xs font-bold text-sus-950">Pactuar Preço Diferenciado de Procedimento</p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                <div className="sm:col-span-2 relative">
                  <Input
                    placeholder="Buscar exame SIGTAP por nome ou código..."
                    value={buscaProcSigtap}
                    onChange={(e) => pesquisarProcedimentosSigtap(e.target.value)}
                    className="text-xs"
                  />
                  {procsSigtapEncontrados.length > 0 && (
                    <div className="absolute top-full left-0 right-0 z-20 mt-1 max-h-48 overflow-y-auto bg-white border border-sus-900/15 rounded-xl shadow-lg">
                      {procsSigtapEncontrados.map((pr) => (
                        <button
                          key={pr.id}
                          type="button"
                          onClick={() => {
                            setProcSelecionadoPreco(pr);
                            setBuscaProcSigtap(`${pr.codigo} - ${pr.descricao}`);
                            setNovoValorCustom(String(pr.valor_sa || "0.00"));
                            setProcsSigtapEncontrados([]);
                          }}
                          className="w-full text-left px-3 py-1.5 hover:bg-sand text-xs border-b border-sus-900/5 last:border-0"
                        >
                          <span className="font-mono text-ink/50">{pr.codigo}</span> · <span className="font-medium text-sus-950">{pr.descricao}</span>
                          <span className="float-right font-mono text-teal">R$ {pr.valor_sa?.toFixed(2)}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                <div>
                  <Input
                    placeholder="Valor R$ (ex: 8.50)"
                    value={novoValorCustom}
                    onChange={(e) => setNovoValorCustom(e.target.value)}
                    className="text-xs font-mono font-bold"
                  />
                </div>
              </div>

              {procSelecionadoPreco && (
                <div className="flex items-center justify-between text-xs pt-1">
                  <span className="text-ink/65">
                    Valor SIGTAP/SUS oficial: <strong className="font-mono">R$ {procSelecionadoPreco.valor_sa?.toFixed(2)}</strong>
                  </span>
                  <Button
                    type="button"
                    disabled={busy}
                    onClick={salvarPrecoCustomizado}
                    className="!h-7 bg-teal text-white text-xs font-bold"
                  >
                    Salvar Preço Negociado
                  </Button>
                </div>
              )}
            </div>

            {/* LISTA DE PREÇOS ATIVOS */}
            <div className="overflow-y-auto flex-1 border border-sus-900/10 rounded-xl">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="bg-sand text-[11px] uppercase text-sus-900/60 sticky top-0">
                    <th className="px-3 py-2 font-semibold">Código</th>
                    <th className="px-3 py-2 font-semibold">Procedimento</th>
                    <th className="px-3 py-2 font-semibold text-right">Valor SIGTAP/SUS</th>
                    <th className="px-3 py-2 font-semibold text-right">Valor Contrato Local</th>
                    <th className="px-3 py-2 font-semibold text-center">Ações</th>
                  </tr>
                </thead>
                <tbody>
                  {precosContrato.map((p) => (
                    <tr key={p.id} className="border-b border-sus-900/5 hover:bg-sand/20">
                      <td className="px-3 py-2 font-mono">{p.codigo_sigtap}</td>
                      <td className="px-3 py-2 font-medium text-sus-950">{p.descricao_procedimento}</td>
                      <td className="px-3 py-2 text-right font-mono text-ink/50">
                        {p.valor_sigtap_padrao.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                      </td>
                      <td className="px-3 py-2 text-right font-mono font-bold text-teal">
                        {p.valor_customizado.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                      </td>
                      <td className="px-3 py-2 text-center">
                        <button
                          type="button"
                          onClick={() => removerPrecoCustomizado(p.id)}
                          className="text-red-600 hover:text-red-800 p-1"
                          title="Remover preço contratual (restaura Valor SIGTAP/SUS)"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </td>
                    </tr>
                  ))}
                  {precosContrato.length === 0 && (
                    <tr>
                      <td colSpan={5} className="px-3 py-6 text-center text-ink/40">
                        Nenhum procedimento com preço diferenciado. Todos seguem o Valor SIGTAP/SUS oficial.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL: EXTRATO COMPLETO DE PACIENTE (BI)                                  */}
      {/* ========================================================================= */}
      {modalExtratoAberto && extratoPacienteBi && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-xs p-4 print:hidden">
          <div className="w-full max-w-2xl rounded-2xl bg-white p-6 shadow-xl border border-sus-900/10 space-y-4 max-h-[90vh] flex flex-col">
            <div className="flex items-center justify-between border-b border-sus-900/10 pb-3">
              <div>
                <h3 className="font-display font-bold text-base text-sus-950">
                  {extratoPacienteBi.paciente_nome}
                </h3>
                <p className="text-xs text-ink/60">
                  CPF: {extratoPacienteBi.paciente_cpf || "—"} · CNS: {extratoPacienteBi.paciente_cns || "—"}
                </p>
              </div>
              <button onClick={() => setModalExtratoAberto(false)} className="text-ink/40 hover:text-ink">
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="flex items-center justify-between p-3 bg-teal/10 border border-teal/20 rounded-xl">
              <div>
                <p className="text-[11px] font-bold uppercase text-teal">Recursos Municipais Consumidos</p>
                <p className="text-lg font-bold font-mono text-teal">
                  {extratoPacienteBi.total_gasto.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                </p>
              </div>
              <div className="text-right">
                <p className="text-[11px] font-bold uppercase text-ink/50">Total de Exames</p>
                <p className="text-lg font-bold text-sus-950">{extratoPacienteBi.qtd_exames}</p>
              </div>
            </div>

            <div className="overflow-y-auto flex-1 border border-sus-900/10 rounded-xl">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="bg-sand text-[11px] uppercase text-sus-900/60 sticky top-0">
                    <th className="px-3 py-2 font-semibold">Data</th>
                    <th className="px-3 py-2 font-semibold">Laboratório</th>
                    <th className="px-3 py-2 font-semibold">Exame / Procedimento</th>
                    <th className="px-3 py-2 font-semibold text-right">Valor Unitário</th>
                  </tr>
                </thead>
                <tbody>
                  {agruparGastosPorDia(extratoPacienteBi.itens).map((grupo) => (
                    <Fragment key={grupo.dia}>
                      <tr className="border-b border-sus-900/10 bg-sand/70">
                        <td colSpan={3} className="px-3 py-1.5 text-[11px] font-bold uppercase text-sus-900/70">
                          {formatarDiaSemana(grupo.dia)} · {formatarDataCurta(grupo.dia)} ·{" "}
                          {grupo.itens.length} exame(s)
                        </td>
                        <td className="px-3 py-1.5 text-right font-mono text-[11px] font-bold text-teal">
                          {grupo.total.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                        </td>
                      </tr>
                      {grupo.itens.map((it, idx) => (
                        <tr key={`${grupo.dia}-${idx}`} className="border-b border-sus-900/5 hover:bg-sand/20">
                          <td className="px-3 py-2 font-mono whitespace-nowrap">{it.data_agendada}</td>
                          <td className="px-3 py-2 text-ink/75">{it.laboratorio_nome}</td>
                          <td className="px-3 py-2 font-medium text-sus-950">
                            {it.procedimento_descricao}
                            <span className="block text-[10px] font-mono text-ink/40">{it.procedimento_codigo}</span>
                          </td>
                          <td className="px-3 py-2 text-right font-mono font-bold text-teal">
                            {it.valor_unitario.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}
                          </td>
                        </tr>
                      ))}
                    </Fragment>
                  ))}
                  {(extratoPacienteBi.itens || []).length === 0 && (
                    <tr>
                      <td colSpan={4} className="px-3 py-6 text-center text-ink/45 text-xs">
                        Nenhum exame registrado para este cidadão.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL: PROGRAMAÇÃO FPO                                                    */}
      {/* ========================================================================= */}
      {modalFpoAberto && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-xs p-4">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl border border-sus-900/10 space-y-4">
            <div className="flex items-center justify-between border-b border-sus-900/10 pb-3">
              <h3 className="font-display font-bold text-base text-sus-950">Cadastrar Programação FPO</h3>
              <button onClick={() => setModalFpoAberto(false)} className="text-ink/40 hover:text-ink">
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <Label>Laboratório / Prestador</Label>
                <Select
                  value={formFpo.laboratorio_id}
                  onChange={(e) => setFormFpo({ ...formFpo, laboratorio_id: e.target.value })}
                >
                  <option value="">Selecione...</option>
                  {labs.map((l) => (
                    <option key={l.id} value={l.id}>{l.nome}</option>
                  ))}
                </Select>
              </div>

              <div>
                <Label>CNES do Prestador</Label>
                <Input
                  value={formFpo.cnes_prestador}
                  onChange={(e) => setFormFpo({ ...formFpo, cnes_prestador: e.target.value })}
                  placeholder="Ex: 2760814"
                />
              </div>

              <div>
                <Label>Número da FPO</Label>
                <Input
                  value={formFpo.numero_fpo}
                  onChange={(e) => setFormFpo({ ...formFpo, numero_fpo: e.target.value })}
                />
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <Label>Teto Físico (Qtd)</Label>
                  <Input
                    type="number"
                    value={formFpo.teto_fisico_programado}
                    onChange={(e) => setFormFpo({ ...formFpo, teto_fisico_programado: e.target.value })}
                  />
                </div>
                <div>
                  <Label>Teto Financeiro (R$)</Label>
                  <Input
                    type="number"
                    value={formFpo.teto_financeiro_programado}
                    onChange={(e) => setFormFpo({ ...formFpo, teto_financeiro_programado: e.target.value })}
                  />
                </div>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-sus-900/10">
              <Button type="button" onClick={() => setModalFpoAberto(false)} className="bg-white border text-ink">
                Cancelar
              </Button>
              <Button type="button" disabled={busy} onClick={salvarFpo} className="bg-teal text-white font-bold">
                {busy ? "Salvando..." : "Salvar FPO"}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
