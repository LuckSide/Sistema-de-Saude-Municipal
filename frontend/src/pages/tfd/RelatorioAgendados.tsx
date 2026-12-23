import { useEffect, useMemo, useRef, useState } from "react";
import {
  BarChart3,
  Calendar,
  CheckCircle2,
  Clock,
  Pencil,
  Printer,
  RefreshCw,
  UserCheck,
  UserX,
  X,
  XCircle,
} from "lucide-react";
import {
  fetchMedicos,
  fetchUnidadesSaude,
  tfdAtualizarExame,
  tfdCatalogoExames,
  tfdExameDetalhe,
  tfdMarcarPedidoFisicoRecebido,
  tfdRelatorioAgendados,
  tfdTipos,
  pagData,
  type CatalogoProc,
  type ItemAgendadoRelatorio,
  type Medico,
  type MetricasAgendados,
  type TipoFila,
  type UnidadeSaude,
} from "../../services/api";
import { useAuth } from "../../hooks/useAuth";
import { Button, Card, Input, Label } from "../../components/ui/primitives";
import { Combobox } from "../../components/ui/combobox";
import ExportarExcel from "../../components/ExportarExcel";
import { printDocumentIsolated } from "../../utils/printDocument";
import { acoesEfetivas, concedida, type Acao } from "../../permissoes";

function hojeISO(): string {
  return new Date().toISOString().slice(0, 10);
}

function somaDias(iso: string, n: number): string {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + n);
  return d.toISOString().slice(0, 10);
}

function getPrimeiroDiaMes(iso: string): string {
  return `${iso.slice(0, 7)}-01`;
}

function getUltimoDiaMes(iso: string): string {
  const [y, m] = iso.slice(0, 7).split("-").map(Number);
  const ultimo = new Date(y, m, 0).getDate();
  return `${iso.slice(0, 7)}-${String(ultimo).padStart(2, "0")}`;
}

const STATUS_ROTULOS: Record<string, { label: string; badge: string }> = {
  aguardando: { label: "Aguardando na Fila", badge: "bg-amber-100 text-amber-800 border-amber-300" },
  pendente_conferencia: { label: "Pendente Conferência", badge: "bg-yellow-100 text-yellow-800 border-yellow-300" },
  regulado: { label: "Regulado", badge: "bg-sky-100 text-sky-800 border-sky-300" },
  agendado: { label: "Agendado", badge: "bg-blue-100 text-blue-800 border-blue-200" },
  recepcionado: { label: "Recepcionado", badge: "bg-teal/15 text-teal border-teal/30" },
  realizado: { label: "Compareceu / Realizado", badge: "bg-emerald-100 text-emerald-800 border-emerald-300" },
  faltou: { label: "Faltou", badge: "bg-amber-100 text-amber-800 border-amber-300" },
  desistiu: { label: "Desistência", badge: "bg-purple-100 text-purple-800 border-purple-300" },
  cancelado: { label: "Cancelado", badge: "bg-red-100 text-red-800 border-red-200" },
};

function fmtDataHora(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const d = iso.slice(0, 10).split("-");
  const h = iso.slice(11, 16);
  return d.length === 3 ? `${d[2]}/${d[1]}/${d[0]}${h ? ` ${h}` : ""}` : iso;
}

export default function RelatorioAgendados() {
  const hoje = hojeISO();
  const { user } = useAuth();
  // Botão "pedido físico recebido" só para usuário TFD (mesmo critério do backend).
  const ehTfd =
    !!user?.is_superuser ||
    (user?.telas ?? []).some((t) => t === "tfd" || t.startsWith("tfd_"));

  // Editar pedido lançado (corrigir lançamento do PSF): apenas profissional
  // TFD, espelhando _exigir_perm_editar_exame_tfd do backend
  // (PUT /api/tfd/exames/{id}): superuser, ou tfd_exames+editar, ou
  // gerenciar lançamentos de terceiros com tfd_exames/tfd_fila_lancamento.
  const podeEditarPedido = !!user && (
    !!user.is_superuser ||
    (concedida(user.telas ?? [], "tfd_exames") &&
      acoesEfetivas((user.acoes ?? {}) as Record<string, Acao[]>, "tfd_exames").includes("editar")) ||
    (!!user.gerenciar_lancamentos_terceiros &&
      (concedida(user.telas ?? [], "tfd_exames") || concedida(user.telas ?? [], "tfd_fila_lancamento")))
  );

  const printRef = useRef<HTMLDivElement>(null);
  const [okMsg, setOkMsg] = useState("");
  const [editando, setEditando] = useState<ItemAgendadoRelatorio | null>(null);
  const [editForm, setEditForm] = useState<Record<string, string>>({});
  const [editErro, setEditErro] = useState("");
  const [salvandoEdicao, setSalvandoEdicao] = useState(false);

  async function abrirEdicao(it: ItemAgendadoRelatorio) {
    setEditErro("");
    setOkMsg("");
    setEditando(it);
    // Pré-preenche com o item da listagem e completa com o detalhe do pedido.
    setEditForm({
      paciente_id: String(it.paciente_id),
      exame: it.exame || "",
      codigo_procedimento: it.codigo_procedimento || "",
      tipo_fila: it.tipo_fila || "",
      especialidade: it.especialidade || "",
      nome_especialidade: it.nome_especialidade || it.especialidade || "",
      codigo_especialidade: it.codigo_especialidade || "",
      justificativa: it.justificativa || "",
      data_pedido: (it.data_pedido || "").slice(0, 10),
      data_agendada: (it.data_agendada || "").slice(0, 10),
      hora_agendada: it.hora_agendada || "",
      medico_id: it.medico_id ? String(it.medico_id) : "",
      medico_nome: it.medico_id ? "" : it.medico_nome || "",
      unidade_saude_id: it.unidade_saude_id ? String(it.unidade_saude_id) : "",
      destino: it.destino || "",
      observacoes: it.observacoes || "",
      prioridade: it.prioridade || "rotina",
      status: it.status || "aguardando",
    });
    try {
      const d = await tfdExameDetalhe(it.id);
      setEditForm({
        paciente_id: String(d.paciente_id),
        exame: d.exame || "",
        codigo_procedimento: (d as { codigo_procedimento?: string }).codigo_procedimento || "",
        tipo_fila: d.tipo_fila || "",
        especialidade: d.especialidade || "",
        nome_especialidade: (d as { nome_especialidade?: string }).nome_especialidade || d.especialidade || "",
        codigo_especialidade: (d as { codigo_especialidade?: string }).codigo_especialidade || "",
        justificativa: d.justificativa || "",
        data_pedido: (d.data_pedido || "").slice(0, 10),
        data_agendada: (d.data_agendada || "").slice(0, 10),
        hora_agendada: d.hora_agendada || "",
        medico_id: d.medico_id ? String(d.medico_id) : "",
        medico_nome: d.medico_id ? "" : d.medico_nome || "",
        unidade_saude_id: d.unidade_saude_id ? String(d.unidade_saude_id) : "",
        destino: d.destino || "",
        observacoes: d.observacoes || "",
        prioridade: d.prioridade || "rotina",
        status: d.status || "aguardando",
      });
    } catch {
      // Mantém os dados da listagem; o salvamento valida no servidor.
    }
  }

  async function salvarEdicao() {
    if (!editando) return;
    setEditErro("");
    if (!editForm.exame?.trim() || !editForm.data_pedido) {
      setEditErro("Procedimento e data do pedido são obrigatórios.");
      return;
    }
    if (!editForm.justificativa || editForm.justificativa.trim().length < 12) {
      setEditErro("A justificativa é obrigatória e deve ter pelo menos 12 caracteres.");
      return;
    }
    if (editForm.data_agendada && (!editForm.unidade_saude_id || (!editForm.medico_id && !editForm.medico_nome?.trim()))) {
      setEditErro("Com data agendada, informe também a unidade e o profissional executante.");
      return;
    }
    setSalvandoEdicao(true);
    try {
      const medicoNomeLivre = (editForm.medico_nome || "").trim();
      await tfdAtualizarExame(editando.id, {
        paciente_id: Number(editForm.paciente_id || editando.paciente_id),
        exame: editForm.exame.trim(),
        codigo_procedimento: (editForm.codigo_procedimento || "").trim(),
        tipo_fila: (editForm.tipo_fila || "").trim(),
        fila_id: editando.fila_id ?? undefined,
        especialidade: (editForm.nome_especialidade || editForm.especialidade || "").trim(),
        nome_especialidade: (editForm.nome_especialidade || editForm.especialidade || "").trim(),
        codigo_especialidade: (editForm.codigo_especialidade || "").replace(/\D/g, "").slice(0, 6),
        justificativa: editForm.justificativa.trim(),
        data_pedido: editForm.data_pedido,
        data_agendada: editForm.data_agendada || null,
        hora_agendada: editForm.hora_agendada || "",
        medico_id: medicoNomeLivre ? null : editForm.medico_id ? Number(editForm.medico_id) : null,
        medico_nome: medicoNomeLivre,
        unidade_saude_id: editForm.unidade_saude_id ? Number(editForm.unidade_saude_id) : null,
        destino: (editForm.destino || "").trim(),
        observacoes: (editForm.observacoes || "").trim(),
        prioridade: editForm.prioridade || editando.prioridade || "rotina",
        status: editForm.status || editando.status,
      });
      setEditando(null);
      setOkMsg("Pedido atualizado com sucesso.");
      await carregarRelatorio(page);
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? "Erro ao salvar a correção.";
      setEditErro(String(msg));
    } finally {
      setSalvandoEdicao(false);
    }
  }

  async function imprimirRelatorio() {
    // Imprime TODOS os registros dos filtros (não só a página atual de 100).
    setErro("");
    setItensPrint(null);
    try {
      const res = await tfdRelatorioAgendados({
        data_de: dataDe || undefined,
        data_ate: dataAte || undefined,
        unidade_id: unidadeId ? Number(unidadeId) : undefined,
        medico_id: medicoId ? Number(medicoId) : undefined,
        status: statusFiltro || undefined,
        tipo_fila: tipoFila || undefined,
        procedimento: procedimentoFiltro || undefined,
        segmentacao: segmentacao || undefined,
        escopo: escopo || undefined,
        pedido_fisico: pedidoFisicoFiltro || undefined,
        page: 1,
        limit: 100000,
      });
      setItensPrint(res.itens);
      setTotal(res.total);
      setMetricas(res.metricas);
    } catch (e: unknown) {
      const detalhe = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
      setErro(
        typeof detalhe === "string" && detalhe.trim()
          ? detalhe
          : "Falha ao carregar todos os registros para impressão. Tente novamente."
      );
      return;
    }
    window.setTimeout(() => {
      const ok = printDocumentIsolated(printRef.current, {
      title: `Relatorio_Solicitacoes_TFD_${dataDe || "geral"}_${dataAte || "geral"}`,
      extraCss: `
        @page { size: A4 landscape; margin: 7mm 8mm; }
        #relatorio-tfd-print { display: block !important; width: 100% !important; }
        #relatorio-tfd-print table { table-layout: fixed !important; width: 100% !important; }
        #relatorio-tfd-print th, #relatorio-tfd-print td {
          white-space: normal !important; overflow-wrap: anywhere !important;
          word-break: break-word !important; vertical-align: top !important;
        }
        #relatorio-tfd-print thead { display: table-header-group !important; }
        #relatorio-tfd-print tr { break-inside: avoid !important; page-break-inside: avoid !important; }
      `,
      });
      if (!ok) window.print();
    }, 120);
  }

  // Filtros de período (padrão: mês corrente)
  const [dataDe, setDataDe] = useState<string>(getPrimeiroDiaMes(hoje));
  const [dataAte, setDataAte] = useState<string>(getUltimoDiaMes(hoje));

  // Filtros secundários e segmentação (Item 6)
  const [unidadeId, setUnidadeId] = useState<string>("");
  const [medicoId, setMedicoId] = useState<string>("");
  const [statusFiltro, setStatusFiltro] = useState<string>("");
  const [tipoFila, setTipoFila] = useState<string>("");
  const [procedimentoFiltro, setProcedimentoFiltro] = useState<string>("");
  const [segmentacao, setSegmentacao] = useState<string>("");
  const [escopo, setEscopo] = useState<string>("fila");
  const [pedidoFisicoFiltro, setPedidoFisicoFiltro] = useState<string>("");
  const [marcandoFisicoId, setMarcandoFisicoId] = useState<number | null>(null);

  // Catálogos
  const [unidades, setUnidades] = useState<UnidadeSaude[]>([]);
  const [medicos, setMedicos] = useState<Medico[]>([]);
  const [tiposFila, setTiposFila] = useState<TipoFila[]>([]);
  const [catalogoProcs, setCatalogoProcs] = useState<CatalogoProc[]>([]);

  // Opções para Combobox pesquisáveis
  const opcoesUnidades = useMemo(
    () =>
      unidades.map((u) => ({
        value: String(u.id),
        label: u.nome,
        keywords: `${u.nome} ${u.cnes || ""}`,
      })),
    [unidades],
  );

  const opcoesMedicos = useMemo(
    () =>
      medicos.map((m) => ({
        value: String(m.id),
        label: m.nome,
        sub: m.crm ? `CRM ${m.crm}` : undefined,
        keywords: `${m.nome} ${m.crm || ""}`,
      })),
    [medicos],
  );

  const opcoesTipos = useMemo(
    () =>
      tiposFila.map((t) => ({
        value: t.nome,
        label: t.nome,
        keywords: t.nome,
      })),
    [tiposFila],
  );

  const opcoesProcedimentos = useMemo(() => {
    let procs = catalogoProcs;
    if (tipoFila) {
      const tfNorm = tipoFila.trim().toLowerCase();
      const filtrados = catalogoProcs.filter(
        (p) => (p.tipo_fila || "").toLowerCase() === tfNorm || (p.tipo_fila || "").toLowerCase().includes(tfNorm),
      );
      if (filtrados.length > 0) procs = filtrados;
    }
    return procs.map((p) => ({
      value: p.exame || p.nome_procedimento || "",
      label: p.exame || p.nome_procedimento || "",
      sub: p.codigo_procedimento ? `SIGTAP ${p.codigo_procedimento}` : p.especialidade || undefined,
      keywords: `${p.codigo_curto || ""} ${p.codigo_procedimento || ""} ${p.exame || ""} ${p.especialidade || ""}`,
    }));
  }, [catalogoProcs, tipoFila]);

  const opcoesStatus = useMemo(
    () => [
      { value: "aguardando", label: "Aguardando na Fila", keywords: "aguardando fila espera" },
      { value: "pendente_conferencia", label: "Pendente Conferência", keywords: "pendente conferencia" },
      { value: "regulado", label: "Regulado", keywords: "regulado" },
      { value: "agendado", label: "Agendado (Aguardando Data)", keywords: "agendado agenda" },
      { value: "recepcionado", label: "Recepcionado (Check-in)", keywords: "recepcionado checkin presenca" },
      { value: "realizado", label: "Compareceu / Realizado", keywords: "realizado compareceu" },
      { value: "faltou", label: "Faltou (Absenteísmo)", keywords: "faltou falta absenteismo" },
      { value: "desistiu", label: "Desistência", keywords: "desistiu desistencia" },
      { value: "cancelado", label: "Cancelado", keywords: "cancelado cancelamento" },
    ],
    [],
  );

  // Dados do Relatório
  const [metricas, setMetricas] = useState<MetricasAgendados>({
    total: 0,
    agendados: 0,
    recepcionados: 0,
    realizados: 0,
    faltaram: 0,
    cancelados: 0,
    taxa_comparecimento: 0,
    taxa_absenteismo: 0,
  });
  const [itens, setItens] = useState<ItemAgendadoRelatorio[]>([]);
  const [itensPrint, setItensPrint] = useState<ItemAgendadoRelatorio[] | null>(null);
  const printItens = itensPrint ?? itens;
  const unidadeNome = unidades.find((u) => String(u.id) === unidadeId)?.nome || "";
  const medicoNome = medicos.find((m) => String(m.id) === medicoId)?.nome || "";
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");

  // Carrega catálogos na montagem
  useEffect(() => {
    fetchUnidadesSaude().then((u) => setUnidades(u.filter((x) => x.ativo))).catch(() => {});
    fetchMedicos().then((m) => setMedicos(m.filter((x) => x.ativo))).catch(() => {});
    tfdTipos()
      .then((t) =>
        setTiposFila(
          pagData<TipoFila>(t).filter(
            (x) => x.ativo && (x.tipo_fila || "").toUpperCase() !== "MARCACAO_DIRETA"
          )
        )
      )
      .catch(() => {});
    tfdCatalogoExames().then((c) => setCatalogoProcs(c || [])).catch(() => {});
  }, []);

  async function carregarRelatorio(p = page) {
    setCarregando(true);
    setErro("");
    try {
      const res = await tfdRelatorioAgendados({
        data_de: dataDe || undefined,
        data_ate: dataAte || undefined,
        unidade_id: unidadeId ? Number(unidadeId) : undefined,
        medico_id: medicoId ? Number(medicoId) : undefined,
        status: statusFiltro || undefined,
        tipo_fila: tipoFila || undefined,
        procedimento: procedimentoFiltro || undefined,
        segmentacao: segmentacao || undefined,
        escopo: escopo || undefined,
        pedido_fisico: pedidoFisicoFiltro || undefined,
        page: p,
        limit: 100,
      });
      setMetricas(res.metricas);
      setItens(res.itens);
      setTotal(res.total);
      setPage(res.page);
      setPages(res.pages);
    } catch {
      setErro("Falha ao carregar dados do relatório. Tente novamente.");
    } finally {
      setCarregando(false);
    }
  }

  // Recarrega quando os filtros alterarem
  useEffect(() => {
    setPage(1);
    carregarRelatorio(1).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataDe, dataAte, unidadeId, medicoId, statusFiltro, tipoFila, procedimentoFiltro, segmentacao, escopo, pedidoFisicoFiltro]);

  async function alternarPedidoFisico(it: ItemAgendadoRelatorio) {
    const recebido = !it.pedido_fisico_recebido_em;
    setMarcandoFisicoId(it.id);
    setErro("");
    try {
      const r = await tfdMarcarPedidoFisicoRecebido(it.id, recebido);
      const emFmt = fmtDataHora(r.pedido_fisico_recebido_em ?? null);
      setItens((atual) =>
        atual.map((x) =>
          x.id === it.id
            ? { ...x, pedido_fisico_recebido_em: emFmt, pedido_fisico_recebido_por: r.pedido_fisico_recebido_por ?? "" }
            : x,
        ),
      );
      setMetricas((m) => ({
        ...m,
        pedido_fisico_recebidos: Math.max(0, (m.pedido_fisico_recebidos ?? 0) + (recebido ? 1 : -1)),
        pedido_fisico_pendentes: Math.max(0, (m.pedido_fisico_pendentes ?? 0) + (recebido ? -1 : 1)),
      }));
    } catch {
      setErro("Falha ao marcar o recebimento do pedido físico. Tente novamente.");
    } finally {
      setMarcandoFisicoId(null);
    }
  }

  function aplicarPeriodoPredefinido(tipo: "hoje" | "esta_semana" | "semana_passada" | "este_mes" | "mes_anterior") {
    const h = hojeISO();
    if (tipo === "hoje") {
      setDataDe(h);
      setDataAte(h);
    } else if (tipo === "esta_semana") {
      const diRef = (new Date(`${h}T12:00:00`).getDay() + 6) % 7;
      const seg = somaDias(h, -diRef);
      const dom = somaDias(seg, 6);
      setDataDe(seg);
      setDataAte(dom);
    } else if (tipo === "semana_passada") {
      const diRef = (new Date(`${h}T12:00:00`).getDay() + 6) % 7;
      const seg = somaDias(h, -diRef - 7);
      const dom = somaDias(seg, 6);
      setDataDe(seg);
      setDataAte(dom);
    } else if (tipo === "este_mes") {
      setDataDe(getPrimeiroDiaMes(h));
      setDataAte(getUltimoDiaMes(h));
    } else if (tipo === "mes_anterior") {
      const [y, m] = h.slice(0, 7).split("-").map(Number);
      const mAnt = m === 1 ? 12 : m - 1;
      const yAnt = m === 1 ? y - 1 : y;
      const isoAnt = `${yAnt}-${String(mAnt).padStart(2, "0")}-01`;
      setDataDe(getPrimeiroDiaMes(isoAnt));
      setDataAte(getUltimoDiaMes(isoAnt));
    }
  }

  return (
    <div className="w-full space-y-6">
      {/* Cabeçalho */}
      <div className="flex flex-wrap items-center justify-between gap-3 print:hidden">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight text-sus-950 flex items-center gap-2">
            <BarChart3 className="h-6 w-6 text-teal" />
            Relatório de Solicitações e Fila por Período
          </h1>
          <p className="text-xs text-ink/60">
            Acompanhe as solicitações inseridas na fila de espera e o fluxo consolidado por período, unidade solicitante e especialidade.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <ExportarExcel
            url="/api/tfd/relatorios/agendados/exportar"
            arquivo={`relatorio_solicitacoes_fila_${dataDe}_${dataAte}`}
            rotulo="Exportar Excel"
            params={{
              data_de: dataDe || undefined,
              data_ate: dataAte || undefined,
              unidade_id: unidadeId ? Number(unidadeId) : undefined,
              medico_id: medicoId ? Number(medicoId) : undefined,
              status: statusFiltro || undefined,
              tipo_fila: tipoFila || undefined,
              procedimento: procedimentoFiltro || undefined,
              segmentacao: segmentacao || undefined,
              escopo: escopo || undefined,
              pedido_fisico: pedidoFisicoFiltro || undefined,
            }}
          />

          <Button
            variant="outline"
            onClick={imprimirRelatorio}
            className="text-xs flex items-center gap-1.5 shadow-xs"
            title="Imprime somente os registros dos filtros ativos, em A4 horizontal (paisagem)"
          >
            <Printer className="h-4 w-4" /> Imprimir Relatório
          </Button>

          <Button
            variant="outline"
            onClick={() => carregarRelatorio(page)}
            disabled={carregando}
            className="text-xs shadow-xs"
            title="Atualizar dados"
          >
            <RefreshCw className={`h-4 w-4 ${carregando ? "animate-spin" : ""}`} />
          </Button>
        </div>
      </div>

      {okMsg && (
        <p className="mb-1 rounded-xl bg-teal/10 px-3 py-2 text-sm text-teal print:hidden">{okMsg}</p>
      )}
      {erro && (
        <p className="mb-1 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700 print:hidden">{erro}</p>
      )}

      {/* Cards de Métricas e Indicadores de Atendimento */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 print:hidden">
        <Card className="p-3.5 shadow-xs border-sus-900/10">
          <p className="text-[11px] font-bold uppercase tracking-wider text-ink/60">Total Agendados</p>
          <p className="font-display text-2xl font-black text-sus-950 mt-1">{metricas.total}</p>
          <p className="text-[10px] text-ink/50 mt-0.5">no período selecionado</p>
        </Card>

        <Card className="p-3.5 shadow-xs border-emerald-300 bg-emerald-50/40">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-bold uppercase tracking-wider text-emerald-800">Compareceram</p>
            <UserCheck className="h-4 w-4 text-emerald-600" />
          </div>
          <p className="font-display text-2xl font-black text-emerald-950 mt-1">
            {metricas.realizados + metricas.recepcionados}
          </p>
          <p className="text-[10px] font-bold text-emerald-700 mt-0.5">
            {metricas.taxa_comparecimento}% de adesão
          </p>
        </Card>

        <Card className="p-3.5 shadow-xs border-amber-300 bg-amber-50/40">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-bold uppercase tracking-wider text-amber-800">Faltas</p>
            <UserX className="h-4 w-4 text-amber-600" />
          </div>
          <p className="font-display text-2xl font-black text-amber-950 mt-1">{metricas.faltaram}</p>
          <p className="text-[10px] font-bold text-amber-700 mt-0.5">
            {metricas.taxa_absenteismo}% absenteísmo
          </p>
        </Card>

        <Card className="p-3.5 shadow-xs border-blue-200 bg-blue-50/30">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-bold uppercase tracking-wider text-blue-800">Aguardando</p>
            <Clock className="h-4 w-4 text-blue-600" />
          </div>
          <p className="font-display text-2xl font-black text-blue-950 mt-1">{metricas.agendados}</p>
          <p className="text-[10px] text-blue-700 mt-0.5">agendados futuros</p>
        </Card>

        <Card className="p-3.5 shadow-xs border-teal/20 bg-teal/5">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-bold uppercase tracking-wider text-teal">Recepcionados</p>
            <CheckCircle2 className="h-4 w-4 text-teal" />
          </div>
          <p className="font-display text-2xl font-black text-sus-950 mt-1">{metricas.recepcionados}</p>
          <p className="text-[10px] text-teal mt-0.5">check-in na unidade</p>
        </Card>

        <Card className="p-3.5 shadow-xs border-red-200 bg-red-50/30">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-bold uppercase tracking-wider text-red-800">Cancelados</p>
            <XCircle className="h-4 w-4 text-red-600" />
          </div>
          <p className="font-display text-2xl font-black text-red-950 mt-1">{metricas.cancelados}</p>
          <p className="text-[10px] text-red-700 mt-0.5">desmarcados</p>
        </Card>
      </div>

      {/* Painel de Filtros Dinâmicos */}
      <Card className="p-4 shadow-xs print:hidden space-y-3">
        {/* Linha 0: Segmentação e Escopo da Demanda */}
        <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-sus-900/10">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] font-bold text-ink/70">Escopo:</span>
            <div className="inline-flex rounded-xl border border-sus-900/15 bg-sand/50 p-1">
              {[
                { id: "fila", rotulo: "Fila de Espera (Adicionados no Período)" },
                { id: "agendados", rotulo: "Agendados (Agenda)" },
                { id: "todos", rotulo: "Todos (Fila + Agendados)" },
              ].map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setEscopo(opt.id)}
                  className={`rounded-lg px-3 py-1 text-xs font-bold transition ${
                    escopo === opt.id
                      ? "bg-sus-900 text-white shadow-xs"
                      : "text-sus-900 hover:bg-white"
                  }`}
                >
                  {opt.rotulo}
                </button>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] font-bold text-ink/70">Segmentação:</span>
            <div className="inline-flex rounded-xl border border-sus-900/15 bg-sand/50 p-1">
              {[
                { id: "", rotulo: "Todos os Serviços" },
                { id: "consultas", rotulo: "Consultas Especializadas" },
                { id: "exames", rotulo: "Exames Especializados" },
              ].map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setSegmentacao(opt.id)}
                  className={`rounded-lg px-3 py-1 text-xs font-bold transition ${
                    segmentacao === opt.id
                      ? "bg-teal text-white shadow-xs"
                      : "text-sus-900 hover:bg-white"
                  }`}
                >
                  {opt.rotulo}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[11px] font-bold text-ink/70">Pedido físico:</span>
              <div className="inline-flex rounded-xl border border-sus-900/15 bg-sand/50 p-1">
                {[
                  { id: "", rotulo: "Todos" },
                  { id: "recebido", rotulo: "Já no TFD" },
                  { id: "pendente", rotulo: "Ainda no PSF" },
                ].map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setPedidoFisicoFiltro(opt.id)}
                    className={`rounded-lg px-3 py-1 text-xs font-bold transition ${
                      pedidoFisicoFiltro === opt.id
                        ? "bg-teal text-white shadow-xs"
                        : "text-sus-900 hover:bg-white"
                    }`}
                  >
                    {opt.rotulo}
                  </button>
                ))}
              </div>
            </div>

            {(unidadeId || medicoId || statusFiltro || tipoFila || procedimentoFiltro || segmentacao || pedidoFisicoFiltro || escopo !== "fila") && (
              <Button
                variant="outline"
                onClick={() => {
                  setUnidadeId("");
                  setMedicoId("");
                  setStatusFiltro("");
                  setTipoFila("");
                  setProcedimentoFiltro("");
                  setSegmentacao("");
                  setPedidoFisicoFiltro("");
                  setEscopo("fila");
                }}
                className="text-xs h-7 ml-2 border-sus-900/20 text-sus-900 hover:bg-sand"
              >
                Limpar Filtros
              </Button>
            )}
          </div>
        </div>

        {/* Linha 1: Seletores de Período e Atalhos Rápidos */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-bold text-sus-950 flex items-center gap-1.5">
              <Calendar className="h-4 w-4 text-teal" /> Intervalo:
            </span>
            <Input
              type="date"
              value={dataDe}
              onChange={(e) => setDataDe(e.target.value)}
              className="!w-auto !min-h-[36px] text-xs font-semibold"
            />
            <span className="text-xs text-ink/60 font-medium">até</span>
            <Input
              type="date"
              value={dataAte}
              onChange={(e) => setDataAte(e.target.value)}
              className="!w-auto !min-h-[36px] text-xs font-semibold"
            />
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] font-semibold text-ink/50 mr-1">Atalhos:</span>
            <button
              type="button"
              onClick={() => aplicarPeriodoPredefinido("hoje")}
              className="rounded-lg border border-sus-900/10 bg-white px-2.5 py-1 text-[11px] font-bold text-sus-900 hover:bg-sand transition"
            >
              Hoje
            </button>
            <button
              type="button"
              onClick={() => aplicarPeriodoPredefinido("esta_semana")}
              className="rounded-lg border border-sus-900/10 bg-white px-2.5 py-1 text-[11px] font-bold text-sus-900 hover:bg-sand transition"
            >
              Esta Semana
            </button>
            <button
              type="button"
              onClick={() => aplicarPeriodoPredefinido("semana_passada")}
              className="rounded-lg border border-sus-900/10 bg-white px-2.5 py-1 text-[11px] font-bold text-sus-900 hover:bg-sand transition"
            >
              Semana Passada
            </button>
            <button
              type="button"
              onClick={() => aplicarPeriodoPredefinido("este_mes")}
              className="rounded-lg border border-sus-900/10 bg-white px-2.5 py-1 text-[11px] font-bold text-sus-900 hover:bg-sand transition"
            >
              Este Mês
            </button>
            <button
              type="button"
              onClick={() => aplicarPeriodoPredefinido("mes_anterior")}
              className="rounded-lg border border-sus-900/10 bg-white px-2.5 py-1 text-[11px] font-bold text-sus-900 hover:bg-sand transition"
            >
              Mês Anterior
            </button>
          </div>
        </div>

        {/* Linha 2: Filtros de Unidade, Status, Médico, Tipo e Procedimento com busca por digitação */}
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-2.5 pt-2 border-t border-sus-900/10">
          <div>
            <Label className="text-[11px] text-ink/70">Unidade Solicitante / PSF</Label>
            <div className="mt-1">
              <Combobox
                value={unidadeId}
                onChange={setUnidadeId}
                options={opcoesUnidades}
                placeholder="Todas as unidades"
                searchPlaceholder="Digitar unidade…"
                allLabel="Todas as unidades"
                emptyText="Nenhuma unidade encontrada"
              />
            </div>
          </div>

          <div>
            <Label className="text-[11px] text-ink/70">Status da Solicitação</Label>
            <div className="mt-1">
              <Combobox
                value={statusFiltro}
                onChange={setStatusFiltro}
                options={opcoesStatus}
                placeholder="Todos os status"
                searchPlaceholder="Digitar status…"
                allLabel="Todos os status"
                emptyText="Nenhum status encontrado"
              />
            </div>
          </div>

          <div>
            <Label className="text-[11px] text-ink/70">Profissional</Label>
            <div className="mt-1">
              <Combobox
                value={medicoId}
                onChange={setMedicoId}
                options={opcoesMedicos}
                placeholder="Todos os profissionais"
                searchPlaceholder="Digitar profissional ou CRM…"
                allLabel="Todos os profissionais"
                emptyText="Nenhum profissional encontrado"
              />
            </div>
          </div>

          <div>
            <Label className="text-[11px] text-ink/70">Tipo de Fila / Serviço</Label>
            <div className="mt-1">
              <Combobox
                value={tipoFila}
                onChange={setTipoFila}
                options={opcoesTipos}
                placeholder="Todos os tipos"
                searchPlaceholder="Digitar tipo de serviço…"
                allLabel="Todos os tipos"
                emptyText="Nenhum tipo encontrado"
              />
            </div>
          </div>

          <div>
            <Label className="text-[11px] text-ink/70">Procedimento Específico</Label>
            <div className="mt-1">
              <Combobox
                value={procedimentoFiltro}
                onChange={setProcedimentoFiltro}
                options={opcoesProcedimentos}
                placeholder="Todos os procedimentos"
                searchPlaceholder="Digitar código ou exame…"
                allLabel="Todos os procedimentos"
                emptyText="Nenhum procedimento encontrado"
              />
            </div>
          </div>
        </div>
      </Card>

      {/* Tabela de Resultados do Relatório */}
      <Card className="overflow-hidden shadow-xs print:hidden">
        <div className="border-b border-sus-900/10 bg-sand/30 px-4 py-3 flex items-center justify-between">
          <span className="font-display text-xs font-bold text-sus-950">
            Registros Encontrados: {total} registro(s) no período
            {metricas.pedido_fisico_recebidos !== undefined && (
              <span className="font-medium text-ink/60">
                {" "}· {metricas.pedido_fisico_recebidos} pedido(s) físico(s) já no TFD ·{" "}
                {metricas.pedido_fisico_pendentes ?? 0} ainda no PSF
              </span>
            )}
          </span>
          <span className="text-[11px] text-ink/60">
            Página {page} de {pages}
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-sus-900/10 bg-sand/60 text-[11px] uppercase font-bold text-sus-900/70 tracking-wider">
                <th className="px-3 py-2.5">Data Pedido / Agenda</th>
                <th className="px-3 py-2.5">ID Pedido</th>
                <th className="px-3 py-2.5">Paciente</th>
                <th className="px-3 py-2.5">Procedimento / Serviço</th>
                <th className="px-3 py-2.5">Especialidade / CBO</th>
                <th className="px-3 py-2.5">Unidade (PSF)</th>
                <th className="px-3 py-2.5">Profissional</th>
                <th className="px-3 py-2.5">Usuário que Marcou</th>
                <th className="px-3 py-2.5 text-center">Status</th>
                <th className="px-3 py-2.5">Resultado / Desfecho</th>
                <th className="px-3 py-2.5">Recepção / Check-in</th>
                <th className="px-3 py-2.5">Pedido Físico (TFD)</th>
                {podeEditarPedido && <th className="px-3 py-2.5 text-center print:hidden">Ações</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-sus-900/5">
              {itens.map((it) => {
                const sConf = STATUS_ROTULOS[it.status] || {
                  label: it.status,
                  badge: "bg-gray-100 text-gray-800",
                };
                return (
                  <tr key={it.id} className="hover:bg-sand/20 transition">
                    <td className="px-3 py-2.5 font-semibold text-sus-950 whitespace-nowrap">
                      {it.data_pedido && (
                        <p className="text-xs text-sus-950 font-bold">
                          Ped: {it.data_pedido.split("-").reverse().join("/")}
                        </p>
                      )}
                      {it.data_agendada ? (
                        <p className="text-[11px] text-teal font-medium">
                          Ag: {it.data_agendada.split("-").reverse().join("/")}
                          {it.hora_agendada ? ` · ${it.hora_agendada}` : ""}
                        </p>
                      ) : (
                        <p className="text-[10px] text-ink/40">Fila (não agendado)</p>
                      )}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-ink/80">{it.codigo_curto}</td>
                    <td className="px-3 py-2.5">
                      <p className="font-bold text-sus-950">{it.paciente_nome}</p>
                      {it.paciente_cpf && (
                        <p className="text-[10px] text-ink/60 font-mono">CPF: {it.paciente_cpf}</p>
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      <p className="font-semibold text-sus-950">{it.exame}</p>
                      <p className="text-[10px] text-ink/60">{it.tipo_fila || "—"}</p>
                      {it.codigo_procedimento && (
                        <p className="text-[10px] text-ink/50 font-mono">SIGTAP {it.codigo_procedimento}</p>
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      <p className="font-semibold text-sus-950">
                        {it.nome_especialidade || it.especialidade || "—"}
                      </p>
                      {it.codigo_especialidade ? (
                        <p className="mt-0.5 inline-block rounded bg-sus-900/10 px-1.5 py-0.5 text-[10px] font-mono font-bold text-sus-900">
                          CBO {it.codigo_especialidade}
                        </p>
                      ) : (
                        <p className="mt-0.5 text-[10px] font-semibold text-amber-700">CBO não informado</p>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-ink/80">{it.unidade_nome || "—"}</td>
                    <td className="px-3 py-2.5 text-ink/80">{it.medico_nome || "—"}</td>
                    <td className="px-3 py-2.5 text-ink/80">
                      {it.criado_por ? (
                        <span className="font-medium text-sus-950" title={`Marcado por: ${it.criado_por}`}>
                          {it.criado_por}
                        </span>
                      ) : (
                        <span className="text-ink/40 italic">Importação / Sistema</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-center whitespace-nowrap">
                      <span
                        className={`inline-block rounded-full border px-2 py-0.5 text-[10px] font-bold ${sConf.badge}`}
                      >
                        {sConf.label}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-ink/80 max-w-xs whitespace-normal break-words" title={it.resultado}>
                      {it.resultado ? (
                        <span className="font-medium text-emerald-950">{it.resultado}</span>
                      ) : (
                        <span className="text-ink/40 italic">Sem resultado registrado</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-[11px] text-ink/70 whitespace-nowrap">
                      {it.recepcionado_em ? (
                        <div>
                          <p className="font-semibold text-teal">{it.recepcionado_em}</p>
                          {it.recepcionado_por && (
                            <p className="text-[10px] text-ink/50">por {it.recepcionado_por}</p>
                          )}
                        </div>
                      ) : (
                        <span className="text-ink/40">—</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-[11px] whitespace-nowrap print:hidden">
                      {it.pedido_fisico_recebido_em ? (
                        <div>
                          <p className="font-semibold text-teal flex items-center gap-1">
                            <CheckCircle2 className="h-3.5 w-3.5 shrink-0" /> Já no TFD
                          </p>
                          <p className="text-[10px] text-ink/50">
                            {it.pedido_fisico_recebido_em}
                            {it.pedido_fisico_recebido_por ? ` · por ${it.pedido_fisico_recebido_por}` : ""}
                          </p>
                          {ehTfd && (
                            <button
                              type="button"
                              onClick={() => alternarPedidoFisico(it)}
                              disabled={marcandoFisicoId === it.id}
                              className="mt-0.5 text-[10px] font-semibold text-red-600 hover:underline disabled:opacity-50"
                              title="Desfazer a marcação (pedido ainda está no PSF)"
                            >
                              {marcandoFisicoId === it.id ? "Desfazendo…" : "Desfazer marcação"}
                            </button>
                          )}
                        </div>
                      ) : ehTfd ? (
                        <button
                          type="button"
                          onClick={() => alternarPedidoFisico(it)}
                          disabled={marcandoFisicoId === it.id}
                          className="inline-flex items-center gap-1 rounded-lg border border-teal/40 bg-teal/5 px-2 py-1 text-[11px] font-bold text-teal hover:bg-teal/15 disabled:opacity-50 transition"
                          title="Indicar que o pedido em papel já chegou à sala do TFD"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                          {marcandoFisicoId === it.id ? "Marcando…" : "Marcar recebido no TFD"}
                        </button>
                      ) : (
                        <span className="text-ink/40 italic">Ainda no PSF</span>
                      )}
                    </td>
                    {podeEditarPedido && (
                      <td className="px-3 py-2.5 text-center whitespace-nowrap print:hidden">
                        <button
                          type="button"
                          onClick={() => abrirEdicao(it)}
                          className="inline-flex items-center gap-1 rounded-lg border border-sus-900/20 bg-white px-2 py-1 text-[11px] font-bold text-sus-900 hover:bg-sand transition"
                          title="Corrigir este lançamento (somente profissional TFD)"
                        >
                          <Pencil className="h-3.5 w-3.5" /> Editar
                        </button>
                      </td>
                    )}
                  </tr>
                );
              })}

              {itens.length === 0 && !carregando && (
                <tr>
                  <td colSpan={podeEditarPedido ? 13 : 12} className="py-12 text-center text-xs text-ink/60">
                    Nenhum registro encontrado para os filtros selecionados.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* Paginação */}
        {pages > 1 && (
          <div className="flex items-center justify-between border-t border-sus-900/10 px-4 py-3 print:hidden">
            <Button
              variant="outline"
              onClick={() => carregarRelatorio(page - 1)}
              disabled={page <= 1}
              className="text-xs"
            >
              Anterior
            </Button>
            <span className="text-xs text-ink/70">
              Página <strong>{page}</strong> de <strong>{pages}</strong>
            </span>
            <Button
              variant="outline"
              onClick={() => carregarRelatorio(page + 1)}
              disabled={page >= pages}
              className="text-xs"
            >
              Próxima
            </Button>
          </div>
        )}
      </Card>

      {/* Documento formal para impressão em A4 horizontal (paisagem).
          Usa exatamente os filtros aplicados na tela; o cabeçalho se repete a
          cada página e as linhas têm separadores para leitura uniforme. */}
      <div
        ref={printRef}
        id="relatorio-tfd-print"
        className="hidden print:block"
        style={{ fontFamily: "Georgia, 'Times New Roman', serif", color: "#111", background: "#fff", fontSize: 9 }}
      >
        <div style={{ textAlign: "center", borderBottom: "1.5px solid #111", paddingBottom: 4, marginBottom: 6 }}>
          <p style={{ fontSize: 7.5, letterSpacing: 0.8, margin: 0 }}>REPÚBLICA FEDERATIVA DO BRASIL · SISTEMA ÚNICO DE SAÚDE</p>
          <h1 style={{ fontSize: 13, margin: "2px 0 1px", textTransform: "uppercase" }}>
            Prefeitura Municipal de Guapé — Secretaria Municipal de Saúde
          </h1>
          <p style={{ fontSize: 11, fontWeight: 700, margin: 0 }}>
            Relatório de Solicitações — Fila de Espera e Agendados
          </p>
          <p style={{ fontSize: 8, margin: "3px 0 0" }}>
            Período: <strong>{dataDe ? dataDe.split("-").reverse().join("/") : "—"}</strong> a{" "}
            <strong>{dataAte ? dataAte.split("-").reverse().join("/") : "—"}</strong>
            {" · "}Escopo: <strong>{escopo === "fila" ? "Fila de espera" : escopo === "agendados" ? "Agendados" : "Fila + Agendados"}</strong>
            {segmentacao ? <> · Segmentação: <strong>{segmentacao === "consultas" ? "Consultas especializadas" : "Exames especializados"}</strong></> : null}
            {tipoFila ? <> · Serviço: <strong>{tipoFila}</strong></> : null}
            {unidadeNome ? <> · Unidade: <strong>{unidadeNome}</strong></> : null}
            {medicoNome ? <> · Profissional: <strong>{medicoNome}</strong></> : null}
            {statusFiltro ? <> · Situação: <strong>{STATUS_ROTULOS[statusFiltro]?.label || statusFiltro}</strong></> : null}
            {procedimentoFiltro ? <> · Procedimento: <strong>{procedimentoFiltro}</strong></> : null}
            {pedidoFisicoFiltro ? <> · Pedido físico: <strong>{pedidoFisicoFiltro === "recebido" ? "já no TFD" : "ainda no PSF"}</strong></> : null}
            {" · "}Emissão: {new Date().toLocaleDateString("pt-BR")} às {new Date().toLocaleTimeString("pt-BR")}
            {" · "}{total} registro(s)
          </p>
        </div>

        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 8, marginBottom: 5 }}>
          <tbody>
            <tr>
              {[
                ["Total no período", metricas.total],
                ["Aguardando agendamento", metricas.agendados],
                ["Recepcionados", metricas.recepcionados],
                ["Realizados", metricas.realizados],
                ["Faltaram", metricas.faltaram],
                ["Cancelados", metricas.cancelados],
              ].map(([rotulo, valor]) => (
                <td key={String(rotulo)} style={{ border: "1px solid #999", padding: "2px 4px", textAlign: "center" }}>
                  <div style={{ fontSize: 7, textTransform: "uppercase", letterSpacing: 0.3 }}>{rotulo}</div>
                  <div style={{ fontSize: 11, fontWeight: 700 }}>{valor}</div>
                </td>
              ))}
            </tr>
          </tbody>
        </table>
        <p style={{ fontSize: 8, margin: "0 0 5px" }}>
          Comparecimento: <strong>{metricas.taxa_comparecimento}%</strong> · Absenteísmo:{" "}
          <strong>{metricas.taxa_absenteismo}%</strong>
          {" · "}Pedido físico já no TFD: <strong>{metricas.pedido_fisico_recebidos ?? 0}</strong>
          {" · "}Ainda no PSF: <strong>{metricas.pedido_fisico_pendentes ?? 0}</strong>
        </p>

        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 8, lineHeight: 1.15, tableLayout: "fixed" }}>
          <colgroup>
            <col style={{ width: "4%" }} />
            <col style={{ width: "19%" }} />
            <col style={{ width: "31%" }} />
            <col style={{ width: "17%" }} />
            <col style={{ width: "14%" }} />
            <col style={{ width: "15%" }} />
          </colgroup>
          <thead>
            <tr>
              <th style={PRINT_TH}>Nº</th>
              <th style={PRINT_TH}>Paciente</th>
              <th style={PRINT_TH}>Procedimento · Especialidade / CBO</th>
              <th style={PRINT_TH}>Unidade · Profissional</th>
              <th style={PRINT_TH}>Pedido / Agenda</th>
              <th style={PRINT_TH}>Situação · Lançado por</th>
            </tr>
          </thead>
          <tbody>
            {printItens.map((it, idx) => {
              const pedidoFmt = fmtDataHora(it.data_pedido) || "—";
              const agendaFmt = fmtDataHora(it.data_agendada) || "—";
              return (
                <tr key={it.id}>
                  <td style={PRINT_TD}>{idx + 1}</td>
                  <td style={PRINT_TD}>
                    <strong>{it.paciente_nome}</strong>
                    {(it.paciente_cpf || it.paciente_cns) && (
                      <div style={{ fontSize: 7.5 }}>
                        {it.paciente_cpf ? `CPF ${it.paciente_cpf}` : ""}
                        {it.paciente_cpf && it.paciente_cns ? " · " : ""}
                        {it.paciente_cns ? `CNS ${it.paciente_cns}` : ""}
                      </div>
                    )}
                  </td>
                  <td style={PRINT_TD}>
                    <div>{it.exame || "—"}</div>
                    <div style={{ fontSize: 7.5 }}>
                      {[it.tipo_fila, it.codigo_procedimento ? `SIGTAP ${it.codigo_procedimento}` : ""]
                        .filter(Boolean)
                        .join(" · ") || "—"}
                    </div>
                    <div style={{ fontSize: 7.5 }}>
                      {[it.nome_especialidade || it.especialidade, it.codigo_especialidade ? `CBO ${it.codigo_especialidade}` : ""]
                        .filter(Boolean)
                        .join(" · ") || "—"}
                    </div>
                  </td>
                  <td style={PRINT_TD}>
                    <div>{it.unidade_nome || "—"}</div>
                    <div style={{ fontSize: 7.5 }}>{it.medico_nome || "—"}</div>
                  </td>
                  <td style={PRINT_TD}>
                    <div>Pedido {pedidoFmt}</div>
                    <div style={{ fontSize: 7.5 }}>
                      Agenda {agendaFmt}
                      {it.hora_agendada ? ` · ${it.hora_agendada}` : ""}
                    </div>
                  </td>
                  <td style={PRINT_TD}>
                    <div><strong>{STATUS_ROTULOS[it.status]?.label || it.status || "—"}</strong></div>
                    <div style={{ fontSize: 7.5 }}>por {it.criado_por || "Importação / Sistema"}</div>
                    {it.resultado ? <div style={{ fontSize: 7.5 }}>{it.resultado}</div> : null}
                  </td>
                </tr>
              );
            })}
            {printItens.length === 0 && (
              <tr>
                <td colSpan={6} style={{ ...PRINT_TD, textAlign: "center", padding: 12 }}>
                  Nenhum registro encontrado para os filtros selecionados.
                </td>
              </tr>
            )}
          </tbody>
        </table>

        <p style={{ fontSize: 7.5, marginTop: 8, borderTop: "1px solid #444", paddingTop: 4 }}>
          Documento gerado pelo Sistema Municipal de Regulação de Saúde de Guapé em{" "}
          {new Date().toLocaleDateString("pt-BR")} às {new Date().toLocaleTimeString("pt-BR")}. Conferir a
          especialidade e o CBO de cada lançamento antes do agendamento; correções devem ser feitas pelo
          profissional TFD na tela do relatório.
        </p>
      </div>

      {/* Modal de correção do lançamento — somente profissional TFD (podeEditarPedido). */}
      {editando && podeEditarPedido && (
        <div
          className="fixed inset-0 z-50 grid place-items-center overflow-y-auto bg-sus-950/50 p-4 print:hidden"
          onClick={() => !salvandoEdicao && setEditando(null)}
        >
          <div
            className="max-h-[90vh] w-full max-w-full sm:max-w-2xl overflow-auto rounded-2xl bg-white p-6 shadow-card md:p-8 transition-all duration-200"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-5 flex items-start justify-between gap-3 border-b border-sus-900/10 pb-4">
              <div className="flex items-start gap-3">
                <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-teal/10 text-teal">
                  <Pencil className="h-5 w-5" />
                </div>
                <div>
                  <p className="text-[11px] font-bold uppercase tracking-wide text-ink/50">
                    Correção de lançamento · TFD
                  </p>
                  <h3 className="font-display text-lg font-bold text-sus-950">Corrigir pedido lançado</h3>
                  <p className="mt-1 text-xs text-ink/60">
                    {editando.paciente_nome} · Pedido {editando.codigo_curto} · Lançado por{" "}
                    {editando.criado_por || "Importação / Sistema"} em{" "}
                    {editando.data_pedido ? editando.data_pedido.split("-").reverse().join("/") : "—"}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => !salvandoEdicao && setEditando(null)}
                className="rounded-lg p-2 text-ink/50 hover:bg-sand"
                aria-label="Fechar"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {editErro && (
              <p className="mb-4 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{editErro}</p>
            )}

            <div className="space-y-5">
              <section className="rounded-2xl border border-sus-900/10 p-4">
                <h4 className="border-b border-sus-900/10 pb-2.5 font-display text-sm font-bold text-sus-950">
                  1. Procedimento, tipo de serviço e especialidade/CBO
                </h4>
                <div className="mt-4 grid gap-4 sm:grid-cols-2">
                  <div className="sm:col-span-2">
                    <Label>Procedimento / Exame *</Label>
                    <Input
                      value={editForm.exame || ""}
                      onChange={(e) => setEditForm({ ...editForm, exame: e.target.value })}
                      placeholder="Ex.: 0301010072 - CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA"
                    />
                  </div>
                  <div>
                    <Label>Código SIGTAP / Local</Label>
                    <Input
                      value={editForm.codigo_procedimento || ""}
                      onChange={(e) => setEditForm({ ...editForm, codigo_procedimento: e.target.value })}
                      placeholder="Ex.: 0301010072"
                    />
                  </div>
                  <div>
                    <Label>Tipo de Serviço</Label>
                    <Combobox
                      value={editForm.tipo_fila || ""}
                      onChange={(v) => setEditForm({ ...editForm, tipo_fila: v })}
                      options={opcoesTipos}
                      placeholder="Selecione o tipo de serviço"
                      searchPlaceholder="Digitar tipo de serviço…"
                    />
                  </div>
                  <div>
                    <Label>Nome da Especialidade</Label>
                    <Input
                      value={editForm.nome_especialidade || ""}
                      onChange={(e) => setEditForm({ ...editForm, nome_especialidade: e.target.value })}
                      placeholder="Ex.: Médico Cardiologista"
                    />
                  </div>
                  <div>
                    <Label>CBO da Especialidade</Label>
                    <Input
                      value={editForm.codigo_especialidade || ""}
                      onChange={(e) => setEditForm({ ...editForm, codigo_especialidade: e.target.value.replace(/\D/g, "").slice(0, 6) })}
                      placeholder="Ex.: 225120"
                      inputMode="numeric"
                    />
                    <p className="mt-1 text-[11px] text-ink/50">
                      Confira se o CBO corresponde à especialidade do período agendado.
                    </p>
                  </div>
                </div>
              </section>

              <section className="rounded-2xl border border-sus-900/10 p-4">
                <h4 className="border-b border-sus-900/10 pb-2.5 font-display text-sm font-bold text-sus-950">
                  2. Datas, unidade solicitante e profissional
                </h4>
                <div className="mt-4 grid gap-4 sm:grid-cols-2">
                  <div>
                    <Label>Data do Pedido *</Label>
                    <Input
                      type="date"
                      value={editForm.data_pedido || ""}
                      onChange={(e) => setEditForm({ ...editForm, data_pedido: e.target.value })}
                    />
                  </div>
                  <div>
                    <Label>Situação</Label>
                    <Combobox
                      value={editForm.status || ""}
                      onChange={(v) => setEditForm({ ...editForm, status: v })}
                      options={opcoesStatus.filter((o) => o.value !== "cancelado")}
                      placeholder="Selecione a situação"
                      searchPlaceholder="Digitar situação…"
                    />
                  </div>
                  <div>
                    <Label>Data Agendada</Label>
                    <Input
                      type="date"
                      value={editForm.data_agendada || ""}
                      onChange={(e) => setEditForm({ ...editForm, data_agendada: e.target.value })}
                    />
                  </div>
                  <div>
                    <Label>Horário Agendado</Label>
                    <Input
                      type="time"
                      value={editForm.hora_agendada || ""}
                      onChange={(e) => setEditForm({ ...editForm, hora_agendada: e.target.value })}
                    />
                  </div>
                  <div>
                    <Label>Unidade Solicitante / PSF</Label>
                    <Combobox
                      value={editForm.unidade_saude_id || ""}
                      onChange={(v) => setEditForm({ ...editForm, unidade_saude_id: v })}
                      options={opcoesUnidades}
                      placeholder="Selecione a unidade"
                      searchPlaceholder="Digitar unidade…"
                    />
                  </div>
                  <div>
                    <Label>Profissional Executante</Label>
                    <Combobox
                      value={editForm.medico_id || ""}
                      onChange={(v) => setEditForm({ ...editForm, medico_id: v, medico_nome: "" })}
                      options={opcoesMedicos}
                      placeholder="Selecione o profissional"
                      searchPlaceholder="Digitar profissional ou CRM…"
                    />
                    <Input
                      className="mt-2"
                      value={editForm.medico_nome || ""}
                      onChange={(e) => setEditForm({ ...editForm, medico_nome: e.target.value })}
                      placeholder="Ou nome livre do profissional (sem cadastro)"
                    />
                  </div>
                </div>
              </section>

              <section className="rounded-2xl border border-sus-900/10 p-4">
                <h4 className="border-b border-sus-900/10 pb-2.5 font-display text-sm font-bold text-sus-950">
                  3. Justificativa e observações
                </h4>
                <div className="mt-4 grid gap-4">
                  <div>
                    <Label>Justificativa clínica *</Label>
                    <textarea
                      value={editForm.justificativa || ""}
                      onChange={(e) => setEditForm({ ...editForm, justificativa: e.target.value })}
                      rows={3}
                      className="w-full rounded-xl border border-sus-900/15 bg-white px-3 py-2 text-sm text-sus-950 shadow-xs outline-none focus:border-teal focus:ring-2 focus:ring-teal/30"
                      placeholder="Mínimo de 12 caracteres — registre também o motivo da correção, se houver."
                    />
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                      <Label>Destino / Encaminhamento</Label>
                      <Input
                        value={editForm.destino || ""}
                        onChange={(e) => setEditForm({ ...editForm, destino: e.target.value })}
                      />
                    </div>
                    <div>
                      <Label>Observações</Label>
                      <Input
                        value={editForm.observacoes || ""}
                        onChange={(e) => setEditForm({ ...editForm, observacoes: e.target.value })}
                      />
                    </div>
                  </div>
                  <p className="text-[11px] text-ink/50">
                    Prioridade atual: <strong>{editForm.prioridade || "rotina"}</strong> (alteração de
                    prioridade segue pelo fluxo da Fila de Exames, com justificativa do médico regulador).
                  </p>
                </div>
              </section>
            </div>

            <div className="mt-6 flex flex-wrap items-center justify-end gap-2 border-t border-sus-900/10 pt-4">
              <Button
                variant="outline"
                onClick={() => !salvandoEdicao && setEditando(null)}
                disabled={salvandoEdicao}
                className="text-xs"
              >
                Cancelar
              </Button>
              <Button
                onClick={salvarEdicao}
                disabled={salvandoEdicao}
                className="text-xs"
              >
                {salvandoEdicao ? "Salvando…" : "Salvar correção"}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

const PRINT_TH: React.CSSProperties = {
  borderTop: "1.2px solid #333",
  borderBottom: "1.2px solid #333",
  background: "#ececec",
  padding: "3px 4px",
  textAlign: "left",
  fontSize: 7.5,
  textTransform: "uppercase",
  letterSpacing: 0.3,
};

const PRINT_TD: React.CSSProperties = {
  borderBottom: "1px solid #bbb",
  padding: "2.5px 4px",
  verticalAlign: "top",
  overflowWrap: "anywhere",
};
