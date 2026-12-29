import { useEffect, useMemo, useState } from "react";
import {
  ArrowRightLeft,
  Calendar,
  CalendarDays,
  CalendarPlus,
  CheckCircle2,
  Expand,
  Minus,
  Pencil,
  Plus,
  Power,
  Trash2,
  X,
} from "lucide-react";
import {
  examesSolicitarLote,
  expandirSigtapIds,
  filaPsfListar,
  labFeriadoAtualizar,
  labFeriadoCriar,
  labFeriadoExcluir,
  labFeriadosListar,
  labFeriadosNacionaisImportar,
  labSigtap,
  labSolicitacaoAlterarStatus,
  labSolicitacaoTransferir,
  labsListar,
  labTiposMarcacaoContexto,
  mapVaga,
  pagData,
  solicitarListar,
  tfdPacientes,
  vagasAtualizar,
  vagasCriar,
  vagasExcluir,
  vagasGrade,
  vagasListar,
  vagasDiretasLivresParaTipo,
  vagasLoteMesMulti,
  resumoVagasPorTipo,
  type FilaPsfItem,
  type LabFeriado,
  type LabTipoMarcacaoDireta,
  type Laboratorio,
  type Paciente,
  type SigtapProc,
  type SolicMestre,
  type Vaga,
  type VagaDia,
} from "../../services/api";
import { Button, Card, Input, Label, Select } from "../../components/ui/primitives";
import GradeDias from "../../components/GradeDias";
import MonthPicker from "../../components/MonthPicker";
import { useConfirm } from "../../components/ConfirmDialog";
import { useAuth } from "../../hooks/useAuth";

function fmtMoedaBruto(valor: number | string | null | undefined): string | null {
  if (valor === null || valor === undefined || valor === "") return null;
  const n = Number(valor);
  if (!Number.isFinite(n)) return null;
  return n.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
}

/** Valores do teto somente para admin; usuário comum vê só o aviso genérico. */
function detalheLimiteAdmin(t: LabTipoMarcacaoDireta, ehAdmin: boolean): string {
  if (!ehAdmin) return "";
  const partes: string[] = [];
  const limite = fmtMoedaBruto(t.limite_efetivo);
  const consumido = fmtMoedaBruto(t.valor_consumido);
  const saldo = fmtMoedaBruto(t.saldo_disponivel);
  if (limite) partes.push(`Limite: ${limite}`);
  if (consumido) partes.push(`Consumido: ${consumido}`);
  if (saldo) partes.push(`Saldo: ${saldo}`);
  return partes.length > 0 ? ` ${partes.join(" | ")}.` : "";
}

type ItemLote = { sigtap: SigtapProc; quantidade: number };
type ModoDia = "agendar" | "vaga" | "agendados";

export default function VagasAgenda() {
  const { confirmar } = useConfirm();
  const { user } = useAuth();
  const ehAdmin = !!user?.is_superuser;
  const [labs, setLabs] = useState<Laboratorio[]>([]);
  const [month, setMonth] = useState(() => new Date().toISOString().slice(0, 7));
  const [labId, setLabId] = useState("");
  const [grade, setGrade] = useState<VagaDia[]>([]);
  const [vagasMes, setVagasMes] = useState<Vaga[]>([]);
  const [diaSel, setDiaSel] = useState<string | null>(null);
  const [modoDia, setModoDia] = useState<ModoDia>("agendar");
  const [buscaPac, setBuscaPac] = useState("");
  const [pacientes, setPacientes] = useState<Paciente[]>([]);
  const [pacienteId, setPacienteId] = useState("");
  const [fila, setFila] = useState<FilaPsfItem[]>([]);
  const [origemFilaId, setOrigemFilaId] = useState("");
  const [buscaSig, setBuscaSig] = useState("");
  const [sigtap, setSigtap] = useState<SigtapProc[]>([]);
  const [itens, setItens] = useState<ItemLote[]>([]);
  // Cotas diretas do dia por tipo de marcação: chave = tipo_id ("" = legada sem tipo).
  const [vagaDiretasPorTipo, setVagaDiretasPorTipo] = useState<Record<string, string>>({});
  const [tiposMarcacao, setTiposMarcacao] = useState<LabTipoMarcacaoDireta[]>([]);
  const [tipoMarcacaoId, setTipoMarcacaoId] = useState("");
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");

  // Manejo de Agendados do Dia
  const [agendadosDia, setAgendadosDia] = useState<SolicMestre[]>([]);
  const [carregandoAgendados, setCarregandoAgendados] = useState(false);
  const [solicTransferir, setSolicTransferir] = useState<SolicMestre | null>(null);
  const [transfNovaData, setTransfNovaData] = useState("");
  const [transfNovoLabId, setTransfNovoLabId] = useState("");
  const [transfMotivo, setTransfMotivo] = useState("");
  const [transferindo, setTransferindo] = useState(false);

  // Feriados & Bloqueios
  const [modalFeriados, setModalFeriados] = useState(false);
  const [feriados, setFeriados] = useState<LabFeriado[]>([]);
  const [carregandoFeriados, setCarregandoFeriados] = useState(false);
  const [novoFeriadoData, setNovoFeriadoData] = useState("");
  const [novoFeriadoDesc, setNovoFeriadoDesc] = useState("");
  const [novoFeriadoBloquear, setNovoFeriadoBloquear] = useState(true);
  const [novoFeriadoLabId, setNovoFeriadoLabId] = useState("");
  const [salvandoFeriado, setSalvandoFeriado] = useState(false);
  const [feriadoEditId, setFeriadoEditId] = useState<number | null>(null);
  const [feedbackFeriado, setFeedbackFeriado] = useState("");
  const [anoFeriadosNacionais, setAnoFeriadosNacionais] = useState(() =>
    String(new Date().getFullYear()),
  );
  const [importandoNacionais, setImportandoNacionais] = useState(false);

  // Liberação em Lote no Mês
  const [modalLote, setModalLote] = useState(false);
  const [modalAgend, setModalAgend] = useState(false);
  const [loteMes, setLoteMes] = useState(() => new Date().toISOString().slice(0, 7));
  const [loteDiretas, setLoteDiretas] = useState("0");
  const [loteTipoMarcacaoId, setLoteTipoMarcacaoId] = useState("");
  const [loteQtdPorLab, setLoteQtdPorLab] = useState<Record<string, string>>({});
  const [loteLabsSel, setLoteLabsSel] = useState<Record<string, boolean>>({});

  const [loteSemFds, setLoteSemFds] = useState(true);
  const [loteBloquearFeriados, setLoteBloquearFeriados] = useState(true);
  const [loteBusy, setLoteBusy] = useState(false);

  useEffect(() => {
    labsListar()
      .then((l) => {
        const ativos = l.filter((x) => x.ativo);
        setLabs(ativos);
        if (ativos.length && !labId) setLabId(String(ativos[0].id));
      })
      .catch(() => {});
    filaPsfListar("na_fila")
      .then((r) => setFila(pagData<FilaPsfItem>(r)))
      .catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function carregar() {
    if (!month) return;
    setCarregando(true);
    try {
      const [ano, mes] = month.split("-").map(Number);
      const ultimoDia = new Date(ano, mes, 0).getDate();
      const ateData = `${month}-${String(ultimoDia).padStart(2, "0")}`;

      const [g, v, feriadosMes] = await Promise.allSettled([
        vagasGrade(month, undefined, labId ? Number(labId) : undefined),
        vagasListar(`${month}-01`, ateData, labId ? Number(labId) : undefined),
        labFeriadosListar(labId ? Number(labId) : undefined),
      ]);
      if (g.status === "rejected") {
        throw g.reason;
      }
      setGrade(g.value);
      // Feriados são complementares ao calendário. Uma falha de permissão ou
      // indisponibilidade não pode esconder as vagas e impedir o agendamento.
      setFeriados(feriadosMes.status === "fulfilled" ? feriadosMes.value : []);
      if (v.status === "rejected") {
        throw v.reason;
      }
      const arr = pagData<any>(v.value);
      setVagasMes(arr.map(mapVaga));
      setErro("");
    } catch {
      setErro("Falha ao carregar grade de vagas.");
    } finally {
      setCarregando(false);
    }
  }

  useEffect(() => {
    carregar();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [month, labId]);

  useEffect(() => {
    labTiposMarcacaoContexto({ competencia: month })
      .then((ctx) => setTiposMarcacao(ctx.tipos))
      .catch(() => setTiposMarcacao([]));
  }, [month]);

  const tipoSelecionado = useMemo(
    () => tiposMarcacao.find((t) => String(t.id) === tipoMarcacaoId) || null,
    [tiposMarcacao, tipoMarcacaoId],
  );

  const labsFiltrados = useMemo(() => {
    if (!tipoSelecionado) return labs;
    if (!tipoSelecionado.laboratorios || tipoSelecionado.laboratorios.length === 0) return labs;
    const ids = new Set(tipoSelecionado.laboratorios_permitidos_ids ?? []);
    return labs.filter((l) => ids.has(l.id));
  }, [labs, tipoSelecionado]);

  const tipoLoteSelecionado = useMemo(
    () => tiposMarcacao.find((t) => String(t.id) === loteTipoMarcacaoId) || null,
    [tiposMarcacao, loteTipoMarcacaoId],
  );

  const labsLoteDisponiveis = useMemo(() => {
    if (!tipoLoteSelecionado) return labs;
    const ids = new Set(tipoLoteSelecionado.laboratorios_permitidos_ids ?? []);
    if (ids.size === 0) return labs;
    return labs.filter((l) => ids.has(l.id));
  }, [labs, tipoLoteSelecionado]);

  useEffect(() => {
    if (!tipoSelecionado) return;
    const ids = tipoSelecionado.laboratorios_permitidos_ids ?? [];
    if (
      tipoSelecionado.laboratorios &&
      tipoSelecionado.laboratorios.length > 0 &&
      ids.length > 0 &&
      !ids.map(String).includes(labId)
    ) {
      setLabId(String(ids[0]));
    }
  }, [tipoSelecionado, labId]);

  // Ao trocar o tipo/fila, remove exames que deixaram de ser permitidos.
  useEffect(() => {
    if (!diaSel || itens.length === 0) return;
    if (!tipoMarcacaoId && !origemFilaId) return;
    let cancelado = false;
    labSigtap(
      undefined,
      undefined,
      1,
      5000,
      true,
      undefined,
      undefined,
      undefined,
      tipoSelecionado?.nome || undefined,
      tipoMarcacaoId ? Number(tipoMarcacaoId) : undefined,
      origemFilaId ? Number(origemFilaId) : undefined,
    )
      .then((r) => {
        if (cancelado) return;
        const permitidos = new Set(pagData<SigtapProc>(r).map((p) => p.id));
        setItens((atual) => {
          const filtrados = atual.filter((i) => permitidos.has(i.sigtap.id));
          if (filtrados.length < atual.length) {
            setErro("Exames não liberados para o tipo/fila selecionado foram removidos.");
          }
          return filtrados;
        });
      })
      .catch(() => {});
    return () => {
      cancelado = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [diaSel, tipoMarcacaoId, origemFilaId, tipoSelecionado?.nome]);

  useEffect(() => {
    if (!diaSel) return;
    const t = setTimeout(() => {
      tfdPacientes(buscaPac || undefined)
        .then((r) => setPacientes(pagData<Paciente>(r)))
        .catch(() => {});
      labSigtap(
        buscaSig || undefined,
        undefined,
        undefined,
        undefined,
        true,
        undefined,
        undefined,
        undefined,
        tipoSelecionado?.nome || undefined,
        tipoMarcacaoId ? Number(tipoMarcacaoId) : undefined,
        origemFilaId ? Number(origemFilaId) : undefined,
      )
        .then((r) => setSigtap(pagData<SigtapProc>(r)))
        .catch(() => {});
    }, 250);
    return () => clearTimeout(t);
  }, [buscaPac, buscaSig, diaSel, tipoSelecionado?.nome, tipoMarcacaoId, origemFilaId]);

  async function carregarAgendadosDia(d: string) {
    setCarregandoAgendados(true);
    try {
      const res = await solicitarListar({
        data_de: d,
        data_ate: d,
        laboratorio_id: labId ? Number(labId) : undefined,
        limit: 100,
      });
      setAgendadosDia(Array.isArray(res) ? res : res.data);
    } catch {
      setAgendadosDia([]);
    } finally {
      setCarregandoAgendados(false);
    }
  }

  useEffect(() => {
    if (diaSel && modoDia === "agendados") {
      carregarAgendadosDia(diaSel);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [diaSel, modoDia, labId]);

  async function carregarFeriados() {
    setCarregandoFeriados(true);
    try {
      const res = await labFeriadosListar(labId ? Number(labId) : undefined);
      setFeriados(res);
    } catch {
      setFeriados([]);
    } finally {
      setCarregandoFeriados(false);
    }
  }

  const mapa = useMemo(() => {
    const m = new Map<string, VagaDia>();
    for (const g of grade)
      m.set(g.data.slice(0, 10), {
        ...g,
        detalhe: resumoVagasPorTipo(g.vagas_diretas_por_tipo),
      });
    return m;
  }, [grade]);

  const feriadosPorDia = useMemo(() => {
    const m = new Map<string, { id?: number | null; descricao: string; bloqueado: boolean }>();
    for (const f of feriados) {
      const d = String(f.data).slice(0, 10);
      const atual = m.get(d);
      m.set(d, {
        id: atual?.id ?? f.id,
        descricao: atual ? `${atual.descricao}; ${f.descricao}` : f.descricao,
        bloqueado: Boolean(atual?.bloqueado || f.bloquear_agendamento),
      });
    }
    return m;
  }, [feriados]);

  const vagaPorDia = useMemo(() => {
    const m = new Map<string, Vaga>();
    for (const v of vagasMes) m.set(String(v.data).slice(0, 10), v);
    return m;
  }, [vagasMes]);

  const labNome = labs.find((l) => String(l.id) === labId)?.nome ?? "";
  const sel = diaSel ? mapa.get(diaSel) : undefined;
  const vagaDiaSel = diaSel ? vagaPorDia.get(diaSel) : undefined;
  const totalItens = itens.reduce((acc, i) => acc + i.quantidade, 0);
  const idsExpandidos = useMemo(
    () => expandirSigtapIds(itens.map((i) => ({ sigtap_id: i.sigtap.id, quantidade: i.quantidade }))),
    [itens]
  );
  const resumo = useMemo(() => {
    const total = grade.reduce((s, g) => s + (g.total ?? 0), 0);
    const ocup = grade.reduce((s, g) => s + (g.ocupadas ?? 0), 0);
    const livres = grade.reduce((s, g) => s + (g.livres ?? 0), 0);
    return { total, ocup, livres };
  }, [grade]);

  function hojeISO(): string {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  function abrirDia(d: string) {
    const feriadoDia = feriadosPorDia.get(d);
    if (feriadoDia?.bloqueado) {
      setErro(
        `A data ${d.split("-").reverse().join("/")} está bloqueada: ${feriadoDia.descricao}. Use "Feriados & Bloqueios" para gerenciar o bloqueio.`,
      );
      return;
    }
    if (feriadoDia) {
      // Feriado sem bloqueio: clique abre a edição no calendário.
      const item = feriados.find((f) => f.id === feriadoDia.id) || feriados.find((f) => String(f.data).slice(0, 10) === d);
      if (item) {
        editarFeriado(item);
        return;
      }
    }
    setDiaSel(d);
    const ehPassado = d < hojeISO();
    if (ehPassado) {
      setModoDia("agendados");
    } else {
      setModoDia("agendar");
    }
    const v = vagaPorDia.get(d);
    const cotasDia: Record<string, string> = {};
    for (const cota of v?.vagas_diretas_por_tipo ?? []) {
      cotasDia[cota.tipo_marcacao_direta_id ? String(cota.tipo_marcacao_direta_id) : ""] =
        String(cota.vagas_totais ?? 0);
    }
    if (!v?.vagas_diretas_por_tipo?.length && v) {
      cotasDia[v.tipo_marcacao_direta_id ? String(v.tipo_marcacao_direta_id) : ""] = String(
        v.vagas_diretas_totais || 0,
      );
    }
    setVagaDiretasPorTipo(cotasDia);
    setErro("");
    setOk("");
  }

  function fecharModal() {
    setDiaSel(null);
    setPacienteId("");
    setOrigemFilaId("");
    setItens([]);
    setBuscaPac("");
    setBuscaSig("");
    setErro("");
    setSolicTransferir(null);
  }

  function adicionarSig(s: SigtapProc) {
    setItens((atual) => {
      const ex = atual.find((i) => i.sigtap.id === s.id);
      if (ex) {
        return atual.map((i) =>
          i.sigtap.id === s.id ? { ...i, quantidade: Math.min(99, i.quantidade + 1) } : i
        );
      }
      return [...atual, { sigtap: s, quantidade: 1 }];
    });
  }

  function setQtd(id: number, qtd: number) {
    const q = Math.min(99, Math.max(1, Math.floor(qtd) || 1));
    setItens((atual) => atual.map((i) => (i.sigtap.id === id ? { ...i, quantidade: q } : i)));
  }

  function removerItem(id: number) {
    setItens((atual) => atual.filter((i) => i.sigtap.id !== id));
  }

  function usarFila(fid: string) {
    setOrigemFilaId(fid);
    const f = fila.find((x) => String(x.id) === fid);
    if (f) {
      setPacienteId(String(f.paciente_id));
      setBuscaPac(f.paciente_nome);
    }
  }

  async function agendar() {
    setErro("");
    setOk("");
    if (diaSel && diaSel < hojeISO()) {
      setErro("Dia passado: as vagas de laboratório foram encerradas. Escolha hoje ou uma data futura.");
      return;
    }
    if (!diaSel || !pacienteId || !labId) {
      setErro("Escolha laboratório, dia e paciente.");
      return;
    }
    if (itens.length === 0) {
      setErro("Adicione ao menos um exame SIGTAP.");
      return;
    }
    if (!origemFilaId && tiposMarcacao.length > 0 && !tipoMarcacaoId) {
      setErro("Selecione o tipo de marcação direta para concluir o lançamento.");
      return;
    }
    if (!origemFilaId && tipoSelecionado?.bloqueado) {
      setErro(
        "O limite mensal foi atingido. O lançamento está bloqueado — entre em contato com a " +
          "Secretaria de Saúde." +
          detalheLimiteAdmin(tipoSelecionado, ehAdmin),
      );
      return;
    }
    if (
      !origemFilaId &&
      tipoSelecionado &&
      tipoSelecionado.laboratorios &&
      tipoSelecionado.laboratorios.length > 0 &&
      !tipoSelecionado.laboratorios_permitidos_ids.map(String).includes(labId)
    ) {
      setErro("O laboratório selecionado não está autorizado para este tipo de marcação direta.");
      return;
    }
    // A fila de espera abre a própria vaga automaticamente no backend.
    // Somente o agendamento direto depende de cota manual já existente — e
    // somente a cota do tipo de marcação escolhido pode ser consumida.
    if (!origemFilaId) {
      const livresTipo = vagasDiretasLivresParaTipo(sel, tipoMarcacaoId || null);
      if (livresTipo !== null && livresTipo <= 0) {
        const nomeTipo = tiposMarcacao.find((x) => String(x.id) === tipoMarcacaoId)?.nome;
        setErro(
          nomeTipo
            ? `Sem vaga direta livre para o tipo "${nomeTipo}" neste dia. Abra vagas deste tipo na aba Ajustar Vagas ou escolha outro dia/liberação.`
            : "Dia sem vaga direta livre. Escolha outro dia ou amplie as vagas na aba Ajustar Vagas.",
        );
        return;
      }
      if (livresTipo === null && sel && sel.total > 0 && sel.livres <= 0) {
        setErro("Dia sem vaga direta livre. Escolha outro dia ou amplie as vagas na aba Vagas.");
        return;
      }
    }
    try {
      await examesSolicitarLote({
        paciente_id: Number(pacienteId),
        data_agendada: diaSel,
        laboratorio_id: Number(labId),
        itens: itens.map((i) => ({ sigtap_id: i.sigtap.id, quantidade: i.quantidade })),
        origem_fila_id: origemFilaId ? Number(origemFilaId) : null,
        tipo_marcacao_direta_id:
          !origemFilaId && tipoMarcacaoId ? Number(tipoMarcacaoId) : undefined,
      });
      fecharModal();
      setOk(`Exames agendados (${totalItens} item(ns)), vaga abatida.`);
      await carregar();
      filaPsfListar("na_fila")
        .then((r) => setFila(pagData<FilaPsfItem>(r)))
        .catch(() => {});
    } catch (e: any) {
      setErro(e?.response?.data?.detail ?? "Erro ao agendar. Confira vagas livres no dia.");
    }
  }

  async function salvarVagaDia() {
    setErro("");
    setOk("");
    if (diaSel && diaSel < hojeISO()) {
      setErro("Dia passado: as vagas de laboratório foram encerradas. Escolha hoje ou uma data futura.");
      return;
    }
    if (!diaSel || !labId) {
      setErro("Escolha laboratório e informe um quantitativo válido de vagas diretas.");
      return;
    }
    // Cada tipo de marcação salva somente a própria cota no dia; abrir ou
    // editar um tipo nunca apaga as cotas dos demais tipos nem a da fila.
    const existentes = vagaDiaSel?.vagas_diretas_por_tipo ?? [];
    const chaves = new Set<string>([
      ...Object.keys(vagaDiretasPorTipo).filter((k) => (vagaDiretasPorTipo[k] ?? "") !== ""),
      ...existentes.map((c) => (c.tipo_marcacao_direta_id ? String(c.tipo_marcacao_direta_id) : "")),
    ]);
    if (chaves.size === 0) {
      setErro("Informe o quantitativo de vagas diretas de ao menos um tipo de marcação.");
      return;
    }
    try {
      let vagaId: number | undefined = vagaDiaSel?.id;
      for (const chave of chaves) {
        const atual = existentes.find(
          (c) => (c.tipo_marcacao_direta_id ? String(c.tipo_marcacao_direta_id) : "") === chave,
        );
        const digitado = vagaDiretasPorTipo[chave];
        const qtd =
          digitado !== undefined && digitado !== "" ? Number(digitado) : atual?.vagas_totais ?? 0;
        if (!Number.isFinite(qtd) || qtd < 0) {
          setErro("Informe quantitativos válidos (0 ou mais) para as vagas diretas.");
          return;
        }
        const payload = {
          data: diaSel,
          laboratorio_id: Number(labId),
          // Abertura manual exclusiva de agendamento direto, por tipo. A fila
          // de espera abre a própria vaga automaticamente na marcação.
          vagas_totais: qtd,
          vagas_diretas_totais: qtd,
          vagas_fila_totais: 0,
          tipo_servico: "rotina",
          tipo_marcacao_direta_id: chave ? Number(chave) : null,
        };
        if (vagaId) {
          await vagasAtualizar(vagaId, payload);
        } else {
          const criada = await vagasCriar(payload);
          vagaId = criada.id;
        }
      }
      setOk(vagaDiaSel ? "Vagas do dia atualizadas por tipo." : "Vagas do dia criadas por tipo.");
      await carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail ?? "Erro ao salvar vagas do dia.");
    }
  }

  async function excluirVagaDia() {
    if (!vagaDiaSel) return;
    const dataFmt = vagaDiaSel.data ? vagaDiaSel.data.split("-").reverse().join("/") : diaSel || "";
    const ok = await confirmar({
      titulo: `Excluir vagas de ${dataFmt}`,
      descricao: `Deseja realmente excluir as vagas configuradas para o dia ${dataFmt}?`,
      textoConfirmar: "Sim, Excluir",
      variante: "danger",
    });
    if (!ok) return;
    try {
      await vagasExcluir(vagaDiaSel.id);
      setOk("Vagas do dia excluídas.");
      await carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail ?? "Erro ao excluir.");
    }
  }

  function fecharLote() {
    setModalLote(false);
    setErro("");
  }

  function abrirModalLote() {
    setLoteMes(month);
    setLoteTipoMarcacaoId("");
    setErro("");
    const qtds: Record<string, string> = {};
    const selecionados: Record<string, boolean> = {};
    for (const l of labs) {
      qtds[String(l.id)] = loteDiretas || "0";
      selecionados[String(l.id)] = true;
    }
    setLoteQtdPorLab(qtds);
    setLoteLabsSel(selecionados);
    setModalLote(true);
  }

  function alterarTipoLote(tipoId: string) {
    setLoteTipoMarcacaoId(tipoId);
    const tipo = tiposMarcacao.find((t) => String(t.id) === tipoId) || null;
    const ids = new Set(tipo?.laboratorios_permitidos_ids ?? []);
    setLoteLabsSel((atual) => {
      const proximo = { ...atual };
      for (const l of labs) {
        const permitido = !tipo || ids.size === 0 || ids.has(l.id);
        proximo[String(l.id)] = permitido ? (atual[String(l.id)] ?? true) : false;
      }
      return proximo;
    });
    setLoteQtdPorLab((atual) => {
      const proximo = { ...atual };
      for (const l of labs) {
        if (proximo[String(l.id)] === undefined) proximo[String(l.id)] = loteDiretas || "0";
      }
      return proximo;
    });
  }

  function aplicarPadraoLote() {
    const qtd = loteDiretas;
    setLoteQtdPorLab((atual) => {
      const proximo = { ...atual };
      for (const l of labsLoteDisponiveis) {
        if (loteLabsSel[String(l.id)]) proximo[String(l.id)] = qtd;
      }
      return proximo;
    });
  }

  function alternarLabLote(id: number) {
    const chave = String(id);
    const marcar = !loteLabsSel[chave];
    setLoteLabsSel((atual) => ({ ...atual, [chave]: marcar }));
    if (marcar && loteQtdPorLab[chave] === undefined) {
      setLoteQtdPorLab((atual) => ({ ...atual, [chave]: loteDiretas || "0" }));
    }
  }

  async function salvarLote() {
    setErro("");
    setOk("");
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(loteMes)) {
      setErro("Informe um mês/ano de referência válido.");
      return;
    }
    if (tiposMarcacao.length > 0 && !loteTipoMarcacaoId) {
      setErro("Selecione o tipo de marcação direta que será liberado.");
      return;
    }
    const selecionados = labsLoteDisponiveis.filter((l) => loteLabsSel[String(l.id)]);
    if (selecionados.length === 0) {
      setErro("Selecione pelo menos um laboratório para liberar vagas.");
      return;
    }
    for (const lab of selecionados) {
      const qtd = Number(loteQtdPorLab[String(lab.id)]);
      if (!Number.isFinite(qtd) || qtd < 0 || qtd > 1000) {
        setErro(`Informe de 0 a 1000 vagas/dia para o laboratório ${lab.nome}.`);
        return;
      }
    }
    setLoteBusy(true);
    try {
      const [ano, mes] = loteMes.split("-").map(Number);
      const r = await vagasLoteMesMulti({
        ano,
        mes,
        tipo_marcacao_direta_id: loteTipoMarcacaoId ? Number(loteTipoMarcacaoId) : null,
        laboratorios: selecionados.map((lab) => {
          const qtd = Number(loteQtdPorLab[String(lab.id)]);
          return {
            laboratorio_id: lab.id,
            vagas_diarias: qtd,
            vagas_diretas_diarias: qtd,
          };
        }),
        ignorar_fins_semana: loteSemFds,
        bloquear_feriados: loteBloquearFeriados,
      });
      setModalLote(false);
      const tipo = tiposMarcacao.find((t) => String(t.id) === loteTipoMarcacaoId);
      setOk(
        `Mês ${r.mes_ref} liberado${tipo ? ` para ${tipo.nome}` : ""} em ${r.laboratorios.length} laboratório(s): ` +
          `${r.total_criadas} criadas, ${r.total_atualizadas} atualizadas` +
          (r.total_mantidas_conflito ? `, ${r.total_mantidas_conflito} mantida(s) com agendamentos` : "") +
          (r.total_mantidas_tipo ? `, ${r.total_mantidas_tipo} com tipo de outro lançamento preservado` : "") +
          (r.total_ignoradas_fim_semana ? `, ${r.total_ignoradas_fim_semana} fim de semana ignorados` : "") +
          (r.total_ignoradas_feriados ? `, ${r.total_ignoradas_feriados} feriado(s) ignorado(s)` : "") +
          (r.total_ignoradas_passado ? `, ${r.total_ignoradas_passado} dia(s) passado(s) ignorados` : "") +
          ".",
      );
      await carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail ?? "Erro ao liberar mês.");
    } finally {
      setLoteBusy(false);
    }
  }

  // Manejo de Agendamentos: Transferência
  async function executarTransferencia() {
    if (!solicTransferir || !transfNovaData) {
      setErro("Selecione a nova data para a transferência.");
      return;
    }
    setTransferindo(true);
    setErro("");
    try {
      await labSolicitacaoTransferir(solicTransferir.id, {
        nova_data: transfNovaData,
        novo_laboratorio_id: transfNovoLabId ? Number(transfNovoLabId) : undefined,
        motivo: transfMotivo.trim() || undefined,
      });
      setOk(
        `Solicitação de ${solicTransferir.paciente_nome} transferida com sucesso para ${transfNovaData
          .split("-")
          .reverse()
          .join("/")}.`
      );
      setSolicTransferir(null);
      setTransfNovaData("");
      setTransfMotivo("");
      if (diaSel) carregarAgendadosDia(diaSel);
      await carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail ?? "Erro ao transferir agendamento.");
    } finally {
      setTransferindo(false);
    }
  }

  // Manejo de Agendamentos: Ativar / Desativar
  async function alternarStatusAgendado(solic: SolicMestre, novoStatus: string) {
    const acao = novoStatus === "desativado" ? "desativar" : "reativar";
    const sim = await confirmar({
      titulo: `${acao === "desativar" ? "Desativar" : "Reativar"} Agendamento`,
      descricao: `Deseja realmente ${acao} o agendamento de ${solic.paciente_nome}? ${
        acao === "desativar"
          ? "A vaga ocupada neste dia será liberada imediatamente."
          : "Uma vaga será reocupada."
      }`,
      textoConfirmar: `Sim, ${acao}`,
      variante: acao === "desativar" ? "danger" : "primary",
    });
    if (!sim) return;
    try {
      await labSolicitacaoAlterarStatus(solic.id, {
        status: novoStatus,
        motivo: `${acao === "desativar" ? "Desativado" : "Reativado"} pelo operador na agenda`,
      });
      setOk(
        `Agendamento de ${solic.paciente_nome} ${
          novoStatus === "desativado" ? "desativado (vaga liberada)" : "reativado"
        }.`
      );
      if (diaSel) carregarAgendadosDia(diaSel);
      await carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail ?? `Erro ao ${acao} agendamento.`);
    }
  }

  function editarFeriado(f: LabFeriado) {
    setFeriadoEditId(f.id);
    setNovoFeriadoData(String(f.data).slice(0, 10));
    setNovoFeriadoDesc(f.descricao || "");
    setNovoFeriadoBloquear(Boolean(f.bloquear_agendamento));
    setNovoFeriadoLabId(f.laboratorio_id ? String(f.laboratorio_id) : "");
    setModalFeriados(true);
    setErro("");
  }

  function cancelarEdicaoFeriado() {
    setFeriadoEditId(null);
    setNovoFeriadoData("");
    setNovoFeriadoDesc("");
    setNovoFeriadoBloquear(true);
    setNovoFeriadoLabId("");
    setErro("");
  }

  // Feriados & Bloqueios: Adicionar / Editar
  async function adicionarFeriado() {
    if (!novoFeriadoData || !novoFeriadoDesc.trim()) {
      setErro("Data e descrição do feriado são obrigatórios.");
      return;
    }
    setSalvandoFeriado(true);
    setErro("");
    try {
      const payload = {
        data: novoFeriadoData,
        descricao: novoFeriadoDesc.trim(),
        bloquear_agendamento: novoFeriadoBloquear,
        laboratorio_id: novoFeriadoLabId ? Number(novoFeriadoLabId) : null,
      };
      const r = feriadoEditId
        ? await labFeriadoAtualizar(feriadoEditId, payload)
        : await labFeriadoCriar(payload);
      setFeriadoEditId(null);
      setNovoFeriadoDesc("");
      setNovoFeriadoData("");
      await carregarFeriados();
      await carregar();
      const extra = r.vagas_livres_removidas
        ? ` ${r.vagas_livres_removidas} vaga(s) livre(s) removida(s).`
        : "";
      const preservadas = r.vagas_preservadas_com_agendamento
        ? ` ${r.vagas_preservadas_com_agendamento} dia(s)/cota(s) preservada(s) por já terem agendamentos.`
        : "";
      setOk(`Feriado / bloqueio salvo com sucesso.${extra}${preservadas}`);
    } catch (e: any) {
      setErro(e?.response?.data?.detail ?? "Erro ao salvar feriado.");
    } finally {
      setSalvandoFeriado(false);
    }
  }

  async function importarFeriadosNacionais() {
    const ano = Number(anoFeriadosNacionais);
    if (!Number.isInteger(ano) || ano < 2000 || ano > 2100) {
      setErro("Informe um ano válido para importar os feriados nacionais.");
      return;
    }
    setImportandoNacionais(true);
    setErro("");
    setFeedbackFeriado("");
    try {
      const r = await labFeriadosNacionaisImportar(ano);
      setFeedbackFeriado(
        `Feriados nacionais de ${ano}: ${r.criados} novo(s), ${r.existentes} já cadastrado(s) — total ${r.total}.`,
      );
      await carregarFeriados();
      await carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail ?? "Erro ao importar feriados nacionais.");
    } finally {
      setImportandoNacionais(false);
    }
  }

  // Feriados & Bloqueios: Remover
  async function removerFeriado(id: number) {
    const sim = await confirmar({
      titulo: "Remover Bloqueio / Feriado",
      descricao: "Deseja remover este feriado da agenda laboratorial?",
      textoConfirmar: "Sim, remover",
      variante: "danger",
    });
    if (!sim) return;
    try {
      await labFeriadoExcluir(id);
      await carregarFeriados();
      await carregar();
      setOk("Feriado removido.");
    } catch (e: any) {
      setErro(e?.response?.data?.detail ?? "Erro ao remover feriado.");
    }
  }

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <h2 className="flex items-center gap-2 font-display text-lg font-bold text-sus-950">
          <CalendarDays className="h-5 w-5 text-sus-900" /> Vagas e agenda
        </h2>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {carregando && <span className="text-xs text-ink/45">Carregando grade…</span>}
          <Button
            variant="outline"
            onClick={() => {
              setModalFeriados(true);
              carregarFeriados();
            }}
            className="flex items-center gap-1.5"
          >
            <Calendar className="h-4 w-4 text-amber-600" /> Feriados & Bloqueios
          </Button>
          <Button
            onClick={abrirModalLote}
            className="!bg-teal !text-sus-950 flex items-center gap-1.5"
          >
            <CalendarPlus className="h-4 w-4" /> Liberar mês inteiro
          </Button>
        </div>
      </div>

      <Card className="mb-4 p-4">
        <div className="grid gap-3 md:grid-cols-3">
          <div>
            <Label>Mês</Label>
            <MonthPicker value={month} onChange={setMonth} />
          </div>
          <div>
            <Label>Laboratório</Label>
            <Select value={labId} onChange={(e) => setLabId(e.target.value)}>
              <option value="">Selecionar…</option>
              {labsFiltrados
                .filter((l) => l.ativo)
                .map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.nome}
                  </option>
                ))}
            </Select>
          </div>
          <div className="flex items-end gap-2">
            <div className="grid flex-1 grid-cols-3 gap-2 text-center">
              <div className="rounded-xl bg-sand/70 px-2 py-2">
                <p className="font-display text-sm font-bold text-sus-950">{resumo.total}</p>
                <p className="text-[10px] font-semibold uppercase text-sus-900/60">total</p>
              </div>
              <div className="rounded-xl bg-sand/70 px-2 py-2">
                <p className="font-display text-sm font-bold text-sus-950">{resumo.ocup}</p>
                <p className="text-[10px] font-semibold uppercase text-sus-900/60">ocupadas</p>
              </div>
              <div className="rounded-xl bg-teal/15 px-2 py-2">
                <p className="font-display text-sm font-bold text-sus-950">{resumo.livres}</p>
                <p className="text-[10px] font-semibold uppercase text-sus-900/60">livres</p>
              </div>
            </div>
          </div>
        </div>
      </Card>

      {erro && !diaSel && !modalLote && !modalFeriados && (
        <p className="mb-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>
      )}
      {ok && <p className="mb-3 rounded-xl bg-teal/10 px-3 py-2 text-sm text-teal">{ok}</p>}

      <Card className="p-4">
        <GradeDias
          month={month}
          mapa={mapa}
          diaSel={diaSel ?? ""}
          bloqueado={!labId}
          permitirSemVaga
          feriados={feriadosPorDia}
          onSelect={abrirDia}
        />
        {!labId && <p className="mt-2 text-xs text-ink/50">Selecione um laboratório para ver a disponibilidade.</p>}
        <p className="mt-2 text-xs text-ink/55">Clique num dia para agendar paciente, abrir/ajustar vagas ou gerenciar agendamentos. Dias passados abrem apenas o histórico: as vagas são encerradas automaticamente e não aceitam novas marcações. Dias em amarelo com bloqueio não abrem agendamento — use “Feriados &amp; Bloqueios” para editá-los.</p>
      </Card>

      {/* Modal de Detalhes do Dia */}
      {diaSel && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={fecharModal}>
          <div
            className="rise max-h-[90vh] w-full max-w-xl overflow-auto rounded-2xl bg-white p-6 shadow-card"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between gap-2">
              <p className="font-display text-base font-bold text-sus-950">
                {diaSel.split("-").reverse().join("/")} · {labNome}
                {diaSel < hojeISO()
                  ? " · encerrada"
                  : sel
                    ? ` · ${sel.livres} livres de ${sel.total}`
                    : " · sem vagas"}
              </p>
              <button onClick={fecharModal} className="rounded-lg p-2 text-ink/50 hover:bg-sand">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className={`mb-3 grid gap-1.5 rounded-xl bg-sand/70 p-1.5 ${diaSel < hojeISO() ? "grid-cols-1" : "grid-cols-3"}`}>
              {(
                [
                  ...(diaSel < hojeISO()
                    ? []
                    : ([
                        { id: "agendar", label: "Agendar" },
                        { id: "vaga", label: "Ajustar Vagas" },
                      ] as const)),
                  { id: "agendados", label: "Agendados" },
                ] as const
              ).map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setModoDia(m.id)}
                  className={`rounded-lg px-2.5 py-2 font-display text-xs font-bold transition ${
                    modoDia === m.id
                      ? "bg-white text-sus-950 shadow-card"
                      : "text-sus-900/60 hover:text-sus-950"
                  }`}
                >
                  {m.label}
                </button>
              ))}
            </div>

            {/* ABA 1: Ajustar Vagas */}
            {modoDia === "vaga" && (
              <div className="space-y-3">
                {diaSel < hojeISO() && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
                    <b>Data Histórica:</b> Este dia pertence a um período anterior a hoje. Consulte a aba <b>Agendados</b> para ver os exames realizados/marcados nesta data.
                  </div>
                )}
                <div>
                  <Label>Vagas diretas por tipo de marcação *</Label>
                  <p className="mb-2 text-[11px] text-ink/55">
                    Cada tipo consome somente a própria cota — abrir vagas para um
                    tipo não ocupa nem apaga as vagas dos demais tipos no mesmo dia.
                  </p>
                  <div className="space-y-2">
                    {tiposMarcacao.length > 0 ? (
                      tiposMarcacao.map((t) => {
                        const chave = String(t.id);
                        const atual = vagaDiaSel?.vagas_diretas_por_tipo?.find(
                          (c) => c.tipo_marcacao_direta_id === t.id,
                        );
                        return (
                          <div key={t.id} className="grid grid-cols-[1fr_110px] items-end gap-2">
                            <div className="min-w-0">
                              <p className="truncate text-xs font-semibold text-sus-950">
                                {t.nome} <span className="font-normal text-ink/50">({t.codigo})</span>
                              </p>
                              <p className="text-[11px] text-ink/55">
                                {atual
                                  ? `${atual.vagas_totais} abertas · ${atual.vagas_ocupadas} ocup. · ${atual.vagas_livres} livres`
                                  : "Nenhuma vaga aberta para este tipo neste dia"}
                              </p>
                            </div>
                            <Input
                              type="number"
                              min={0}
                              placeholder="0"
                              value={vagaDiretasPorTipo[chave] ?? ""}
                              onChange={(e) =>
                                setVagaDiretasPorTipo((prev) => ({ ...prev, [chave]: e.target.value }))
                              }
                              disabled={diaSel < hojeISO()}
                            />
                          </div>
                        );
                      })
                    ) : (
                      <div className="grid grid-cols-[1fr_110px] items-end gap-2">
                        <div className="min-w-0">
                          <p className="text-xs font-semibold text-sus-950">Sem tipo específico</p>
                          <p className="text-[11px] text-ink/55">Qualquer marcação direta</p>
                        </div>
                        <Input
                          type="number"
                          min={0}
                          placeholder="0"
                          value={vagaDiretasPorTipo[""] ?? ""}
                          onChange={(e) =>
                            setVagaDiretasPorTipo((prev) => ({ ...prev, "": e.target.value }))
                          }
                          disabled={diaSel < hojeISO()}
                        />
                      </div>
                    )}
                    {tiposMarcacao.length > 0 &&
                      vagaDiaSel?.vagas_diretas_por_tipo?.some(
                        (c) => c.tipo_marcacao_direta_id === null,
                      ) && (
                        <div className="grid grid-cols-[1fr_110px] items-end gap-2">
                          <div className="min-w-0">
                            <p className="text-xs font-semibold text-sus-950">Sem tipo específico (legado)</p>
                            <p className="text-[11px] text-ink/55">
                              Cota aberta sem tipo, mantida como estava.
                            </p>
                          </div>
                          <Input
                            type="number"
                            min={0}
                            placeholder="0"
                            value={vagaDiretasPorTipo[""] ?? ""}
                            onChange={(e) =>
                              setVagaDiretasPorTipo((prev) => ({ ...prev, "": e.target.value }))
                            }
                            disabled={diaSel < hojeISO()}
                          />
                        </div>
                      )}
                  </div>
                </div>
                <div className="rounded-xl border border-teal/25 bg-teal/5 p-3 text-[11px] text-ink/70">
                  <b className="text-sus-950">Vagas da fila de espera</b>
                  <p className="mt-1">
                    Abertas automaticamente pelo sistema no momento em que o pedido
                    da fila é marcado, sem necessidade de reservar cota manual — e
                    sem consumir as vagas diretas de nenhum tipo.
                  </p>
                </div>
                {vagaDiaSel && (
                  <p className="rounded-xl bg-sand/60 px-3 py-2 text-xs text-ink/65">
                    Atual:{" "}
                    {vagaDiaSel.vagas_diretas_por_tipo?.length
                      ? vagaDiaSel.vagas_diretas_por_tipo
                          .map(
                            (c) =>
                              `${c.tipo_marcacao_nome || "Sem tipo"} ${c.vagas_totais} (${c.vagas_ocupadas} ocup., ${c.vagas_livres} livres)`,
                          )
                          .join(" · ")
                      : `${vagaDiaSel.vagas_diretas_totais ?? 0} diretas (${vagaDiaSel.vagas_diretas_ocupadas ?? 0} ocup.)`}{" "}
                    · {vagaDiaSel.vagas_fila_totais ?? vagaDiaSel.vagas_totais ?? vagaDiaSel.total} fila ({vagaDiaSel.vagas_fila_ocupadas ?? vagaDiaSel.vagas_ocupadas ?? vagaDiaSel.ocupadas} ocup.) ·{" "}
                    {vagaDiaSel.vagas_livres} livres no total.
                  </p>
                )}
                {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
                <Button onClick={salvarVagaDia} disabled={diaSel < hojeISO()} className="w-full">
                  <Plus className="h-4 w-4" /> {vagaDiaSel ? "Atualizar vagas do dia" : "Abrir vagas do dia"}
                </Button>
                {vagaDiaSel && diaSel >= hojeISO() && (
                  <button
                    onClick={excluirVagaDia}
                    className="flex w-full items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold text-red-600 transition hover:bg-red-50"
                  >
                    <Trash2 className="h-4 w-4" /> Excluir vagas do dia
                  </button>
                )}
              </div>
            )}

            {/* ABA 2: Agendar Paciente */}
            {modoDia === "agendar" && (
              <div className="space-y-3">
                {diaSel < hojeISO() && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
                    <b>Data Histórica:</b> Agendamentos novos só podem ser marcados para datas futuras. Acesse a aba <b>Agendados</b> para ver os pacientes deste dia.
                  </div>
                )}
                <div>
                  <Label>Converter da fila do PSF (opcional)</Label>
                  <Select value={origemFilaId} onChange={(e) => usarFila(e.target.value)}>
                    <option value="">Agendamento direto…</option>
                    {fila.slice(0, 50).map((f) => (
                      <option key={f.id} value={f.id}>
                        {f.posicao_fila ? `${f.posicao_fila}º` : `#${f.id}`} · {f.paciente_nome} · {f.tipo_fila || f.especialidade || "Sangue"} · {f.unidade_psf}
                      </option>
                    ))}
                  </Select>
                </div>
                {!origemFilaId && tiposMarcacao.length > 0 && (
                  <div className="rounded-xl border border-teal/25 bg-teal/[0.04] p-3 space-y-2">
                    <Label className="!mb-0">Tipo de Marcação Direta *</Label>
                    <Select value={tipoMarcacaoId} onChange={(e) => setTipoMarcacaoId(e.target.value)}>
                      <option value="">Selecione o tipo de marcação…</option>
                      {tiposMarcacao.map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.nome} ({t.codigo})
                        </option>
                      ))}
                    </Select>
                    {tipoSelecionado?.bloqueado && (
                      <p className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-2 text-[11px] font-semibold text-rose-800">
                        O limite mensal foi atingido. O lançamento está bloqueado — entre em contato
                        com a Secretaria de Saúde.
                        {detalheLimiteAdmin(tipoSelecionado, ehAdmin)}
                      </p>
                    )}
                  </div>
                )}
                <div>
                  <Label>Paciente *</Label>
                  <Input placeholder="Buscar paciente…" value={buscaPac} onChange={(e) => setBuscaPac(e.target.value)} />
                  <Select value={pacienteId} onChange={(e) => setPacienteId(e.target.value)} className="mt-1">
                    <option value="">Selecionar…</option>
                    {pacientes.slice(0, 15).map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.nome}
                      </option>
                    ))}
                  </Select>
                </div>
                <div>
                  <Label>Exames SIGTAP * (buscar código ou descrição)</Label>
                  <Input
                    placeholder="Buscar código ou nome…"
                    value={buscaSig}
                    onChange={(e) => setBuscaSig(e.target.value)}
                  />
                  <div className="mt-2 max-h-44 space-y-1 overflow-auto rounded-xl border border-sus-900/10 p-2">
                    {sigtap.slice(0, 30).map((s) => (
                      <button
                        key={s.id}
                        type="button"
                        onClick={() => adicionarSig(s)}
                        className="flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-sand"
                      >
                        <Plus className="mt-0.5 h-4 w-4 shrink-0 text-teal" />
                        <span>
                          <b>{s.codigo}</b> · {s.descricao}
                        </span>
                      </button>
                    ))}
                    {sigtap.length === 0 && <p className="py-3 text-center text-xs text-ink/45">Nenhum procedimento.</p>}
                  </div>
                </div>
                <div>
                  <Label>Exames adicionados ({totalItens})</Label>
                  <div className="space-y-2">
                    {itens.map((i) => (
                      <div
                        key={i.sigtap.id}
                        className="flex items-center gap-2 rounded-xl border border-sus-900/10 p-2 text-sm"
                      >
                        <div className="min-w-0 flex-1">
                          <p className="whitespace-normal break-words font-semibold">
                            <b>{i.sigtap.codigo}</b> · {i.sigtap.descricao}
                          </p>
                        </div>
                        <div className="flex items-center gap-1">
                          <button
                            onClick={() => setQtd(i.sigtap.id, i.quantidade - 1)}
                            className="rounded-lg p-1.5 text-sus-900 hover:bg-sand"
                            title="Diminuir"
                          >
                            <Minus className="h-3.5 w-3.5" />
                          </button>
                          <input
                            type="number"
                            min={1}
                            max={99}
                            value={i.quantidade}
                            onChange={(e) => setQtd(i.sigtap.id, Number(e.target.value))}
                            className="w-14 rounded-lg border border-sus-900/15 px-2 py-1 text-center text-sm"
                          />
                          <button
                            onClick={() => setQtd(i.sigtap.id, i.quantidade + 1)}
                            className="rounded-lg p-1.5 text-sus-900 hover:bg-sand"
                            title="Aumentar"
                          >
                            <Plus className="h-3.5 w-3.5" />
                          </button>
                        </div>
                        <button
                          onClick={() => removerItem(i.sigtap.id)}
                          className="rounded-lg p-1.5 text-red-600 hover:bg-red-50"
                          title="Excluir item"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    ))}
                    {itens.length === 0 && (
                      <p className="rounded-xl bg-sand/60 px-3 py-3 text-center text-xs text-ink/50">
                        Nenhum exame adicionado.
                      </p>
                    )}
                  </div>
                  {idsExpandidos.length > 0 && (
                    <p className="mt-1 text-xs text-ink/55">
                      {itens.length} procedimento(s) · {idsExpandidos.length} amostra(s) no lote.
                    </p>
                  )}
                </div>
                {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
                <Button onClick={agendar} disabled={diaSel < hojeISO()} className="w-full">
                  <Plus className="h-4 w-4" /> Confirmar agendamento
                </Button>
              </div>
            )}

            {/* ABA 3: Manejo de Agendados (Transferir, Ativar, Desativar) */}
            {modoDia === "agendados" && (
              <div className="space-y-3">
                {carregandoAgendados ? (
                  <p className="py-6 text-center text-xs text-ink/50">Carregando pacientes agendados…</p>
                ) : agendadosDia.length === 0 ? (
                  <div className="rounded-xl bg-sand/50 p-6 text-center text-xs text-ink/60">
                    Nenhum paciente agendado para esta data.
                  </div>
                ) : (
                  <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
                    {agendadosDia.map((solic) => {
                      const desativado = solic.status === "desativado" || solic.status === "cancelado";
                      return (
                        <div
                          key={solic.id}
                          className={`rounded-xl border p-3 text-xs transition ${
                            desativado
                              ? "border-dashed border-red-200 bg-red-50/40 opacity-75"
                              : "border-sus-900/10 bg-white shadow-xs"
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <p className="font-bold text-sus-950 text-sm">{solic.paciente_nome}</p>
                              <div className="flex flex-wrap items-center gap-2 text-ink/60 mt-0.5">
                                {solic.paciente_cpf && <span>CPF: {solic.paciente_cpf}</span>}
                                {solic.paciente_prontuario && <span>Pront: {solic.paciente_prontuario}</span>}
                                {solic.paciente_telefone && (
                                  <span className="font-semibold text-teal-800">Tel.: {solic.paciente_telefone}</span>
                                )}
                                <span>· {solic.itens?.length ?? 0} exame(s)</span>
                              </div>
                              <div className="mt-1 flex items-center gap-2">
                                <span
                                  className={`inline-flex items-center rounded-md px-1.5 py-0.5 text-[10px] font-bold ${
                                    desativado
                                      ? "bg-red-100 text-red-800"
                                      : solic.status === "coletado"
                                      ? "bg-teal/15 text-teal-800"
                                      : "bg-amber-100 text-amber-800"
                                  }`}
                                >
                                  {desativado ? "DESATIVADO" : solic.status.toUpperCase()}
                                </span>
                                {solic.laboratorio_nome && (
                                  <span className="text-[10px] text-ink/50 font-medium">
                                    {solic.laboratorio_nome}
                                  </span>
                                )}
                              </div>
                            </div>

                            <div className="flex items-center gap-1.5 shrink-0">
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => {
                                  setSolicTransferir(solic);
                                  setTransfNovaData("");
                                  setTransfNovoLabId(labId || "");
                                  setTransfMotivo("");
                                }}
                                className="!h-8 !px-2 text-xs flex items-center gap-1"
                                title="Transferir agendamento para outro dia"
                              >
                                <ArrowRightLeft className="h-3.5 w-3.5 text-blue-600" />
                                Transferir
                              </Button>

                              {desativado ? (
                                <button
                                  type="button"
                                  onClick={() => alternarStatusAgendado(solic, "agendado")}
                                  className="inline-flex h-8 items-center gap-1 rounded-lg bg-teal/10 px-2 font-bold text-teal text-xs hover:bg-teal/20 transition"
                                  title="Reativar agendamento"
                                >
                                  <CheckCircle2 className="h-3.5 w-3.5" /> Reativar
                                </button>
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => alternarStatusAgendado(solic, "desativado")}
                                  className="inline-flex h-8 items-center gap-1 rounded-lg bg-red-50 px-2 font-semibold text-red-600 text-xs hover:bg-red-100 transition"
                                  title="Desativar agendamento e liberar vaga"
                                >
                                  <Power className="h-3.5 w-3.5" /> Desativar
                                </button>
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Modal de Transferir Agendamento */}
      {solicTransferir && (
        <div
          className="fixed inset-0 z-60 grid place-items-center bg-sus-950/60 p-4"
          onClick={() => setSolicTransferir(null)}
        >
          <div
            className="rise w-full max-w-md rounded-2xl bg-white p-5 shadow-card"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between border-b border-sus-900/10 pb-3">
              <p className="font-display text-base font-bold text-sus-950 flex items-center gap-1.5">
                <ArrowRightLeft className="h-4 w-4 text-blue-600" /> Transferir Agendamento
              </p>
              <button
                onClick={() => setSolicTransferir(null)}
                className="rounded-lg p-1.5 text-ink/50 hover:bg-sand"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <p className="text-xs text-ink/75 mb-3">
              Paciente: <b>{solicTransferir.paciente_nome}</b>
              <br />
              Data Atual: <b>{diaSel?.split("-").reverse().join("/")}</b>
            </p>

            <div className="space-y-3">
              <div>
                <Label>Nova Data do Agendamento *</Label>
                <Input
                  type="date"
                  min={hojeISO()}
                  value={transfNovaData}
                  onChange={(e) => setTransfNovaData(e.target.value)}
                />
              </div>

              <div>
                <Label>Laboratório Destino</Label>
                <Select value={transfNovoLabId} onChange={(e) => setTransfNovoLabId(e.target.value)}>
                  {labs
                    .filter((l) => l.ativo)
                    .map((l) => (
                      <option key={l.id} value={l.id}>
                        {l.nome}
                      </option>
                    ))}
                </Select>
              </div>

              <div>
                <Label>Justificativa / Motivo da Transferência</Label>
                <Input
                  placeholder="Ex: Pedido do paciente, indisponibilidade do profissional…"
                  value={transfMotivo}
                  onChange={(e) => setTransfMotivo(e.target.value)}
                />
              </div>

              {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-xs text-red-700">{erro}</p>}

              <div className="flex items-center justify-end gap-2 pt-2">
                <Button variant="outline" onClick={() => setSolicTransferir(null)}>
                  Cancelar
                </Button>
                <Button
                  onClick={executarTransferencia}
                  disabled={transferindo || !transfNovaData}
                  className="!bg-teal !text-sus-950 font-bold"
                >
                  {transferindo ? "Transferindo…" : "Confirmar Transferência"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal de Feriados & Bloqueios */}
      {modalFeriados && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4"
          onClick={() => setModalFeriados(false)}
        >
          <div
            className="rise flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white shadow-card"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-sus-900/10 px-5 py-4">
              <div>
                <p className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                  <Calendar className="h-5 w-5 text-amber-600" /> Feriados & Bloqueios da Agenda
                </p>
                <p className="text-xs text-ink/60 mt-0.5">
                  Cadastre feriados ou manutenções para bloquear automaticamente a geração de vagas e agendamentos.
                </p>
              </div>
              <button
                onClick={() => setModalFeriados(false)}
                className="rounded-lg p-2 text-ink/50 hover:bg-sand"
                aria-label="Fechar"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="overflow-y-auto p-5 space-y-4">
              {/* Feriados Nacionais */}
              <div className="rounded-xl border border-amber-300/60 bg-amber-50/60 p-4 space-y-3">
                <div>
                  <p className="text-xs font-bold uppercase tracking-wider text-amber-900">
                    Feriados nacionais automáticos
                  </p>
                  <p className="mt-0.5 text-[11px] text-ink/65">
                    O sistema já inclui os feriados nacionais do ano corrente e do
                    próximo. Use abaixo para importar/atualizar um ano específico
                    (inclusive Sexta-feira Santa). Você pode excluir qualquer um
                    deles na lista e ele não será recriado automaticamente.
                  </p>
                </div>
                <div className="flex flex-wrap items-end gap-2">
                  <div className="w-32">
                    <Label>Ano</Label>
                    <Input
                      type="number"
                      min={2000}
                      max={2100}
                      value={anoFeriadosNacionais}
                      onChange={(e) => setAnoFeriadosNacionais(e.target.value)}
                    />
                  </div>
                  <Button
                    onClick={importarFeriadosNacionais}
                    disabled={importandoNacionais}
                    className="!bg-amber-600 !text-white font-bold"
                  >
                    <CalendarPlus className="h-4 w-4" />
                    {importandoNacionais ? "Importando…" : "Importar feriados nacionais"}
                  </Button>
                </div>
                {feedbackFeriado && (
                  <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                    {feedbackFeriado}
                  </p>
                )}
              </div>

              {/* Formulário de Novo Feriado */}
              <div className="rounded-xl border border-sus-900/10 bg-sand/40 p-4 space-y-3">
                <p className="text-xs font-bold uppercase tracking-wider text-sus-950">
                  {feriadoEditId ? "Editar Feriado / Bloqueio" : "Adicionar Feriado / Bloqueio"}
                </p>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <Label>Data do Feriado / Bloqueio *</Label>
                    <Input
                      type="date"
                      value={novoFeriadoData}
                      onChange={(e) => setNovoFeriadoData(e.target.value)}
                    />
                  </div>
                  <div>
                    <Label>Laboratório (opcional)</Label>
                    <Select value={novoFeriadoLabId} onChange={(e) => setNovoFeriadoLabId(e.target.value)}>
                      <option value="">Todos os Laboratórios (Geral)</option>
                      {labs.map((l) => (
                        <option key={l.id} value={l.id}>
                          {l.nome}
                        </option>
                      ))}
                    </Select>
                  </div>
                </div>

                <div>
                  <Label>Descrição / Motivo do Bloqueio *</Label>
                  <Input
                    placeholder="Ex: Feriado Municipal - Padroeiro, Recesso de Fim de Ano…"
                    value={novoFeriadoDesc}
                    onChange={(e) => setNovoFeriadoDesc(e.target.value)}
                  />
                </div>

                <label className="flex cursor-pointer items-center gap-2 text-xs font-semibold text-sus-950">
                  <input
                    type="checkbox"
                    checked={novoFeriadoBloquear}
                    onChange={(e) => setNovoFeriadoBloquear(e.target.checked)}
                    className="h-4 w-4 rounded accent-teal-700"
                  />
                  Bloquear geração de vagas e agendamentos neste dia
                </label>

                {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-xs text-red-700">{erro}</p>}

                <div className="flex flex-wrap gap-2">
                  <Button
                    onClick={adicionarFeriado}
                    disabled={salvandoFeriado || !novoFeriadoData || !novoFeriadoDesc.trim()}
                    className="!bg-teal !text-sus-950 font-bold"
                  >
                    <Plus className="h-4 w-4" />
                    {salvandoFeriado
                      ? "Salvando…"
                      : feriadoEditId
                        ? "Salvar alterações"
                        : "Cadastrar Feriado / Bloqueio"}
                  </Button>
                  {feriadoEditId && (
                    <Button variant="outline" onClick={cancelarEdicaoFeriado}>
                      Cancelar edição
                    </Button>
                  )}
                </div>
              </div>

              {/* Tabela de Feriados Cadastrados */}
              <div className="rounded-xl border border-sus-900/10 overflow-hidden">
                <p className="bg-sand/60 px-4 py-2.5 text-xs font-bold text-sus-900/70 border-b border-sus-900/10">
                  Bloqueios Ativos ({feriados.length})
                </p>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-sus-900/10 bg-sand/30 text-ink/60 uppercase">
                        <th className="px-3 py-2.5">Data</th>
                        <th className="px-3 py-2.5">Descrição</th>
                        <th className="px-3 py-2.5">Escopo</th>
                        <th className="px-3 py-2.5">Bloqueio</th>
                        <th className="px-3 py-2.5 text-right">Ação</th>
                      </tr>
                    </thead>
                    <tbody>
                      {carregandoFeriados ? (
                        <tr>
                          <td colSpan={5} className="py-6 text-center text-ink/45">
                            Carregando feriados…
                          </td>
                        </tr>
                      ) : feriados.length === 0 ? (
                        <tr>
                          <td colSpan={5} className="py-6 text-center text-ink/45">
                            Nenhum feriado ou bloqueio cadastrado.
                          </td>
                        </tr>
                      ) : (
                        feriados.map((f) => (
                          <tr key={f.id} className="border-b border-sus-900/5 last:border-0 hover:bg-sand/20">
                            <td className="px-3 py-2.5 font-bold font-mono">
                              {f.data.split("-").reverse().join("/")}
                            </td>
                            <td className="px-3 py-2.5 font-medium">{f.descricao}</td>
                            <td className="px-3 py-2.5 text-ink/65">
                              {f.laboratorio_nome || "Geral (Todos)"}
                            </td>
                            <td className="px-3 py-2.5">
                              <span
                                className={`inline-flex rounded px-1.5 py-0.5 text-[10px] font-bold ${
                                  f.bloquear_agendamento
                                    ? "bg-red-100 text-red-800"
                                    : "bg-amber-100 text-amber-800"
                                }`}
                              >
                                {f.bloquear_agendamento ? "Bloqueado" : "Apenas Informativo"}
                              </span>
                            </td>
                            <td className="px-3 py-2.5 text-right">
                              <div className="flex items-center justify-end gap-1">
                                <button
                                  onClick={() => editarFeriado(f)}
                                  className="rounded p-1 text-sus-900 hover:bg-sand"
                                  title="Editar feriado"
                                >
                                  <Pencil className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  onClick={() => removerFeriado(f.id)}
                                  className="rounded p-1 text-red-600 hover:bg-red-50"
                                  title="Remover feriado"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal Liberar Mês Inteiro */}
      {modalLote && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={fecharLote}>
          <div
            className="rise w-full max-w-lg rounded-2xl bg-white p-6 shadow-card"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between">
              <p className="font-display text-base font-bold text-sus-950">Liberar mês inteiro</p>
              <button onClick={fecharLote} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="max-h-[75vh] space-y-3 overflow-y-auto pr-1">
              <div>
                <Label>Tipo de marcação direta liberado *</Label>
                <Select
                  value={loteTipoMarcacaoId}
                  onChange={(e) => alterarTipoLote(e.target.value)}
                >
                  <option value="">
                    {tiposMarcacao.length ? "Selecionar tipo…" : "Nenhum tipo configurado — liberar sem tipo"}
                  </option>
                  {tiposMarcacao.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.nome}
                      {t.codigo ? ` (${t.codigo})` : ""}
                    </option>
                  ))}
                </Select>
                <p className="mt-1 text-[11px] text-ink/60">
                  As vagas liberadas só poderão ser usadas por este tipo. Os
                  laboratórios permitidos são definidos no cadastro do tipo.
                </p>
              </div>
              <div>
                <Label>Mês/ano de referência *</Label>
                <MonthPicker value={loteMes} onChange={setLoteMes} />
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <Label>Vagas diretas/dia (padrão)</Label>
                  <Input
                    type="number"
                    min={0}
                    max={1000}
                    placeholder="Ex: 5"
                    value={loteDiretas}
                    onChange={(e) => setLoteDiretas(e.target.value)}
                  />
                  <button
                    type="button"
                    onClick={aplicarPadraoLote}
                    className="mt-1 text-[11px] font-semibold text-teal-700 underline"
                  >
                    Aplicar a todos os selecionados
                  </button>
                </div>
                <div className="rounded-xl border border-teal/25 bg-teal/5 p-3 text-[11px] text-ink/70">
                  <b className="text-sus-950">Fila de espera</b>
                  <p className="mt-1">
                    Sem cota manual. As vagas são abertas e preenchidas
                    automaticamente na marcação dos pedidos da fila.
                  </p>
                </div>
              </div>
              <div>
                <Label>Laboratórios e vagas por dia *</Label>
                <div className="mt-1 divide-y divide-sus-900/10 rounded-xl border border-sus-900/15">
                  {labsLoteDisponiveis.length === 0 && (
                    <p className="p-3 text-xs text-ink/60">
                      Nenhum laboratório permitido para o tipo selecionado.
                    </p>
                  )}
                  {labsLoteDisponiveis.map((l) => (
                    <div key={l.id} className="flex items-center gap-3 px-3 py-2">
                      <input
                        type="checkbox"
                        checked={Boolean(loteLabsSel[String(l.id)])}
                        onChange={() => alternarLabLote(l.id)}
                        className="h-4 w-4 accent-teal-700"
                        aria-label={`Selecionar ${l.nome}`}
                      />
                      <span className="min-w-0 flex-1 truncate text-sm font-medium text-sus-950">
                        {l.nome}
                      </span>
                      <Input
                        type="number"
                        min={0}
                        max={1000}
                        value={loteQtdPorLab[String(l.id)] ?? loteDiretas}
                        onChange={(e) =>
                          setLoteQtdPorLab((atual) => ({
                            ...atual,
                            [String(l.id)]: e.target.value,
                          }))
                        }
                        disabled={!loteLabsSel[String(l.id)]}
                        className="!w-24"
                        aria-label={`Vagas por dia em ${l.nome}`}
                      />
                    </div>
                  ))}
                </div>
              </div>
              <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-sus-900/10 px-3 py-2.5 text-sm">
                <input
                  type="checkbox"
                  checked={loteSemFds}
                  onChange={(e) => setLoteSemFds(e.target.checked)}
                  className="h-4 w-4 accent-teal-700"
                />
                Ignorar fins de semana (Sáb / Dom)
              </label>
              <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-sus-900/10 px-3 py-2.5 text-sm">
                <input
                  type="checkbox"
                  checked={loteBloquearFeriados}
                  onChange={(e) => setLoteBloquearFeriados(e.target.checked)}
                  className="h-4 w-4 accent-teal-700"
                />
                Bloquear dias com Feriados / Bloqueios cadastrados
              </label>
              {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
              <Button onClick={salvarLote} disabled={loteBusy} className="w-full">
                <CalendarPlus className="h-4 w-4" /> {loteBusy ? "Liberando…" : "Confirmar liberação"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Tabela de Vagas no Mês */}
      {vagasMes.length > 0 && (
        <Card className="mt-4 overflow-hidden">
          <div className="flex items-center justify-between gap-2 border-b border-sus-900/10 bg-sand px-4 py-2.5">
            <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-900/70">
              Agendamentos do mês · {vagasMes.length} dia(s) com vaga
            </p>
            <Button onClick={() => setModalAgend(true)} className="!w-auto !px-3 !py-1.5 text-xs">
              <Expand className="h-3.5 w-3.5" /> Expandir agendamentos
            </Button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-sus-900/10 bg-sand/60 text-xs uppercase text-sus-900/60">
                  <th className="px-4 py-3">Data</th>
                  <th className="px-4 py-3">Tipo de Serviço</th>
                  <th className="px-4 py-3">Total</th>
                  <th className="px-4 py-3">Ocupadas</th>
                  <th className="px-4 py-3">Livres</th>
                  <th className="px-4 py-3 text-right">Ações</th>
                </tr>
              </thead>
              <tbody>
                {vagasMes.slice(0, 10).map((v) => (
                  <tr key={v.id} className="border-b border-sus-900/5 last:border-0">
                    <td className="px-4 py-3 font-semibold">
                      {String(v.data).slice(0, 10).split("-").reverse().join("/")}
                    </td>
                    <td className="px-4 py-3 font-medium capitalize text-teal">
                      {v.tipo_marcacao_nome || v.tipo_servico || "Rotina"}
                      {v.vagas_diretas_por_tipo && v.vagas_diretas_por_tipo.length > 0 && (
                        <span className="mt-0.5 block text-[11px] font-normal normal-case text-ink/55">
                          {v.vagas_diretas_por_tipo
                            .map(
                              (c) =>
                                `${c.tipo_marcacao_nome || "Sem tipo"}: ${c.vagas_livres}/${c.vagas_totais} livres`,
                            )
                            .join(" · ")}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">{v.vagas_totais ?? v.total}</td>
                    <td className="px-4 py-3">{v.vagas_ocupadas ?? v.ocupadas}</td>
                    <td className="px-4 py-3 font-semibold text-sus-950">
                      {v.vagas_livres ??
                        Math.max(0, (v.vagas_totais ?? v.total ?? 0) - (v.vagas_ocupadas ?? v.ocupadas ?? 0))}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-1">
                        <button
                          onClick={() => abrirDia(String(v.data).slice(0, 10))}
                          className="rounded-lg p-2 text-sus-800 hover:bg-sus-100"
                          title="Abrir dia"
                        >
                          <Pencil className="h-4 w-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {vagasMes.length > 5 && (
            <button
              onClick={() => setModalAgend(true)}
              className="w-full bg-sand/50 px-4 py-2 text-center text-xs font-semibold text-sus-900/70 transition hover:bg-sand"
            >
              + {vagasMes.length - 5} dia(s) · clique para expandir
            </button>
          )}
        </Card>
      )}

      {/* Modal Expandido de Agendamentos */}
      {modalAgend && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4"
          onClick={() => setModalAgend(false)}
        >
          <div
            className="rise flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl bg-white shadow-card"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-2 border-b border-sus-900/10 px-5 py-4">
              <p className="font-display text-base font-bold text-sus-950">
                Agendamentos · {labNome || "todos"} · {vagasMes.length} dia(s)
              </p>
              <button onClick={() => setModalAgend(false)} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="overflow-auto">
              <table className="w-full text-left text-sm">
                <thead className="sticky top-0 bg-sand">
                  <tr className="border-b border-sus-900/10 text-xs uppercase text-sus-900/60">
                    <th className="px-4 py-3">Data</th>
                    <th className="px-4 py-3">Total</th>
                    <th className="px-4 py-3">Ocupadas</th>
                    <th className="px-4 py-3">Livres</th>
                    <th className="px-4 py-3 text-right">Ações</th>
                  </tr>
                </thead>
                <tbody>
                  {vagasMes.map((v) => (
                    <tr key={v.id} className="border-b border-sus-900/5 last:border-0 hover:bg-sand/40">
                      <td className="px-4 py-3 font-semibold">
                        {String(v.data).slice(0, 10).split("-").reverse().join("/")}
                      </td>
                      <td className="px-4 py-3">{v.vagas_totais ?? v.total}</td>
                      <td className="px-4 py-3">{v.vagas_ocupadas ?? v.ocupadas}</td>
                      <td className="px-4 py-3 font-semibold text-sus-950">
                        {v.vagas_livres ??
                          Math.max(0, (v.vagas_totais ?? v.total ?? 0) - (v.vagas_ocupadas ?? v.ocupadas ?? 0))}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                          <button
                            onClick={() => {
                              setModalAgend(false);
                              abrirDia(String(v.data).slice(0, 10));
                            }}
                            className="rounded-lg p-2 text-sus-800 hover:bg-sus-100"
                            title="Abrir dia"
                          >
                            <Pencil className="h-4 w-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
