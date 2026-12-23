import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  Calendar,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Coins,
  Edit3,
  FileCheck,
  FileText,
  Filter,
  Layers,
  Plus,
  Printer,
  RefreshCw,
  Search,
  Stethoscope,
  Trash2,
  UserCheck,
  Users,
  X,
} from "lucide-react";
import BuscaPacienteAutocomplete from "../components/BuscaPacienteAutocomplete";
import MonthPicker from "../components/MonthPicker";
import ComprovanteProducaoFormal from "../components/ComprovanteProducaoFormal";
import { Combobox } from "../components/ui/combobox";
import Modal from "../components/ui/Modal";
import type { ModalHandle } from "../components/ui/Modal";
import { Button, Input, Label, Select } from "../components/ui/primitives";
import { useUndo } from "../components/UndoToast";
import { useAuth } from "../hooks/useAuth";
import api, {
  atualizarProducaoAmbulatorial,
  buscarCidsSigtapProducao,
  buscarProcedimentosSigtapProducao,
  criarProducaoAmbulatorial,
  criarProducoesAmbulatoriaisEmLote,
  criarProducoesAmbulatoriaisLote,
  criarGrupoProducao,
  atualizarGrupoProducao,
  excluirGrupoProducao,
  lancarProducaoEmGrupo,
  listarGruposProducao,
  excluirProducaoAmbulatorial,
  listarEquipesSaudeProducao,
  listarMedicos,
  listarProducoesAmbulatoriais,
  listarUnidades,
  msgErro,
  obterComprovanteProducaoProfissional,
  obterResumoProducaoAmbulatorial,
  sigtapCbos,
  type Cid10Item,
  type EquipeSaude,
  type Medico,
  type Paciente,
  type ProcedimentoSigtapItem,
  type ProducaoAmbulatorial,
  type ProducaoAmbulatorialIn,
  type ProducaoComprovanteParams,
  type ProducaoComprovanteProfissional,
  type ProducaoGrupo,
  type ProducaoGrupoLancamentoIn,
  type ProducaoGrupoPaciente,
  type ProducaoLotePaciente,
  type ResumoCompetenciaProducao,
  type SigtapCbo,
  type UnidadeSaude,
} from "../services/api";

function formatarMoeda(val: number | null | undefined): string {
  const n = Number(val) || 0;
  return n.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
}

function formatarDataBr(isoDate: string | null | undefined): string {
  if (!isoDate) return "—";
  const parts = isoDate.split("-");
  if (parts.length === 3) {
    return `${parts[2]}/${parts[1]}/${parts[0]}`;
  }
  return isoDate;
}

function calcularIdadeAnos(nasc: string | null | undefined, ref: string): number {
  if (!nasc) return 0;
  const dNasc = new Date(nasc);
  const dRef = new Date(ref || new Date().toISOString().split("T")[0]);
  let anos = dRef.getFullYear() - dNasc.getFullYear();
  const m = dRef.getMonth() - dNasc.getMonth();
  if (m < 0 || (m === 0 && dRef.getDate() < dNasc.getDate())) {
    anos--;
  }
  return Math.max(0, anos);
}

const IDADE_SIGTAP_NAO_SE_APLICA = 999;

/** Faixa etária do SIGTAP em anos; 0 = sem restrição (999 = não se aplica). */
function faixaEtariaSigtap(idadeMin: number, idadeMax: number): [number, number] {
  const normalizar = (valor: number) => {
    const n = Number(valor || 0);
    if (!Number.isFinite(n) || n <= 0 || n === IDADE_SIGTAP_NAO_SE_APLICA) return 0;
    return n;
  };
  let min = normalizar(idadeMin);
  let max = normalizar(idadeMax);
  if (max > 150) {
    max = Math.floor(max / 12);
    min = Math.floor(min / 12);
  } else if (min > 150) {
    min = Math.floor(min / 12);
  }
  return [min, max];
}

function getCompetenciaAtual(): string {
  const h = new Date();
  const ano = h.getFullYear();
  const mes = String(h.getMonth() + 1).padStart(2, "0");
  return `${ano}${mes}`;
}

function formatarCompetenciaVisual(comp: string): string {
  if (comp.length === 6) {
    return `${comp.substring(4, 6)}/${comp.substring(0, 4)}`;
  }
  return comp;
}

/** Primeiro e último dia (ISO) da competência AAAAMM. */
function intervaloCompetencia(comp: string): { inicio: string; fim: string } {
  const agora = new Date();
  const ano = parseInt(comp.substring(0, 4), 10) || agora.getFullYear();
  const mes = parseInt(comp.substring(4, 6), 10) || agora.getMonth() + 1;
  const mesStr = String(mes).padStart(2, "0");
  const ultimoDia = new Date(ano, mes, 0).getDate();
  return {
    inicio: `${ano}-${mesStr}-01`,
    fim: `${ano}-${mesStr}-${String(ultimoDia).padStart(2, "0")}`,
  };
}

const MESES_CALENDARIO = [
  "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
  "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
];

function isoDeAnoMesDia(ano: number, mes: number, dia: number): string {
  return `${ano}-${String(mes).padStart(2, "0")}-${String(dia).padStart(2, "0")}`;
}

/** Células da grade do calendário de um mês (null = espaço antes do dia 1). */
function gradeCalendario(anoMes: string): (string | null)[] {
  const [ano, mes] = anoMes.split("-").map(Number);
  const primeiroDiaSemana = new Date(ano, mes - 1, 1).getDay();
  const diasNoMes = new Date(ano, mes, 0).getDate();
  const celulas: (string | null)[] = Array(primeiroDiaSemana).fill(null);
  for (let d = 1; d <= diasNoMes; d++) celulas.push(isoDeAnoMesDia(ano, mes, d));
  return celulas;
}

/** Converte o resumo de um membro do grupo para o tipo Paciente usado na busca. */
function grupoPacienteParaPaciente(g: ProducaoGrupoPaciente): Paciente {
  return {
    id: g.paciente_id,
    nome: g.nome || "",
    cpf: g.cpf || "",
    cns: g.cns || "",
    sexo: g.sexo || "",
    nascimento: g.nascimento,
    telefone: "",
    endereco: "",
    endereco_numero: "",
    complemento: "",
    bairro: "",
    municipio: "",
    cep: "",
    unidade_saude_id: null,
    equipe_esf: "",
    acs_nome: "",
    observacoes: "",
  };
}

export default function ProducaoProfissional() {
  const { user, can } = useAuth();
  const { notificarUndo } = useUndo();
  const modalRef = useRef<ModalHandle>(null);

  // Competência selecionada (AAAAMM)
  const [competencia, setCompetencia] = useState<string>(getCompetenciaAtual());

  // Dados auxiliares para selects
  const [medicos, setMedicos] = useState<Medico[]>([]);
  const [unidades, setUnidades] = useState<UnidadeSaude[]>([]);
  const [equipes, setEquipes] = useState<EquipeSaude[]>([]);
  const [cbosCatalogo, setCbosCatalogo] = useState<SigtapCbo[]>([]);
  const [carregandoCbos, setCarregandoCbos] = useState<boolean>(false);

  // Filtros ativos da tabela
  const [medicoFiltroId, setMedicoFiltroId] = useState<number | "">("");
  const [unidadeFiltroId, setUnidadeFiltroId] = useState<number | "">("");
  const [instrumentoFiltro, setInstrumentoFiltro] = useState<string>("");
  const [termoFiltro, setTermoFiltro] = useState<string>("");

  // Lista e Resumo da produção
  const [producoes, setProducoes] = useState<ProducaoAmbulatorial[]>([]);
  const [totalRegistros, setTotalRegistros] = useState<number>(0);
  const [somenteProprios, setSomenteProprios] = useState<boolean>(false);
  const [resumo, setResumo] = useState<ResumoCompetenciaProducao | null>(null);
  const [carregando, setCarregando] = useState<boolean>(false);
  const [erroCarregamento, setErroCarregamento] = useState<string>("");

  // Controle do Formulário Modal / Drawer de Lançamento
  const [modalAberto, setModalAberto] = useState<boolean>(false);
  const [editandoId, setEditandoId] = useState<number | null>(null);
  const [salvando, setSalvando] = useState<boolean>(false);
  const [mensagemSucesso, setMensagemSucesso] = useState<string>("");
  const [erroForm, setErroForm] = useState<string>("");

  // Estado dos campos do formulário
  const [formMedicoId, setFormMedicoId] = useState<number | "">("");
  const [formUnidadeId, setFormUnidadeId] = useState<number | "">("");
  const [formEquipeId, setFormEquipeId] = useState<number | "">("");
  const [formDataAtendimento, setFormDataAtendimento] = useState<string>(
    new Date().toISOString().split("T")[0]
  );
  const [formQuantidade, setFormQuantidade] = useState<number>(1);
  // Distribuição dos atendimentos em dias diferentes (calendário de seleção
  // múltipla): com N atendimentos, o usuário marca N dias e cada dia vira um
  // lançamento de quantidade 1, em vez de tudo na mesma data.
  const [distribuirEmDias, setDistribuirEmDias] = useState<boolean>(false);
  const [diasSelecionados, setDiasSelecionados] = useState<string[]>([]);
  const [calendarioMes, setCalendarioMes] = useState<string>(
    new Date().toISOString().slice(0, 7)
  );
  const [modoLancamento, setModoLancamento] = useState<"individual" | "grupo" | "lote">("individual");
  const [formCbo, setFormCbo] = useState<string>("");
  const [instrumentoSelecionado, setInstrumentoSelecionado] = useState<string>("BPA-C");
  const [idadePacienteInformada, setIdadePacienteInformada] = useState<string>("");

  // Lançamento em lote de pacientes (mesmo procedimento BPA-I para vários pacientes)
  const [lotePacientes, setLotePacientes] = useState<Paciente[]>([]);
  const [loteBuscaId, setLoteBuscaId] = useState<string | number>("");
  const [loteBuscaObj, setLoteBuscaObj] = useState<Paciente | null>(null);
  const [loteBuscaKey, setLoteBuscaKey] = useState<number>(0);

  // Grupos de pacientes para lançamento coletivo BPA-C
  const [gruposProducao, setGruposProducao] = useState<ProducaoGrupo[]>([]);
  const [grupoSelecionadoId, setGrupoSelecionadoId] = useState<number | "">("");
  const [gerenciandoGrupo, setGerenciandoGrupo] = useState<boolean>(false);
  const [grupoEditandoId, setGrupoEditandoId] = useState<number | null>(null);
  const [grupoNome, setGrupoNome] = useState<string>("");
  const [grupoDescricao, setGrupoDescricao] = useState<string>("");
  const [grupoPacientes, setGrupoPacientes] = useState<Paciente[]>([]);
  const [grupoBuscaId, setGrupoBuscaId] = useState<string | number>("");
  const [grupoBuscaObj, setGrupoBuscaObj] = useState<Paciente | null>(null);
  const [grupoBuscaKey, setGrupoBuscaKey] = useState<number>(0);
  const [salvandoGrupo, setSalvandoGrupo] = useState<boolean>(false);
  const [erroGrupo, setErroGrupo] = useState<string>("");

  // Autocomplete Procedimento SIGTAP
  const [buscaProcTexto, setBuscaProcTexto] = useState<string>("");
  const [sugestoesProc, setSugestoesProc] = useState<ProcedimentoSigtapItem[]>([]);
  const [buscandoProc, setBuscandoProc] = useState<boolean>(false);
  const [erroBuscaProc, setErroBuscaProc] = useState<string>("");
  const [procSelecionado, setProcSelecionado] = useState<ProcedimentoSigtapItem | null>(null);
  const [dropdownProcAberto, setDropdownProcAberto] = useState<boolean>(false);
  const procContainerRef = useRef<HTMLDivElement>(null);

  // Campos específicos BPA-I
  const [pacienteId, setPacienteId] = useState<string | number>("");
  const [pacienteObj, setPacienteObj] = useState<Paciente | null>(null);
  const [pacienteNome, setPacienteNome] = useState<string>("");
  const [pacienteCpf, setPacienteCpf] = useState<string>("");
  const [pacienteSemCpf, setPacienteSemCpf] = useState<boolean>(false);
  const [pacienteCns, setPacienteCns] = useState<string>("");
  const [pacienteSexo, setPacienteSexo] = useState<string>("M");
  const [pacienteNasc, setPacienteNasc] = useState<string>("");
  const [pacienteRacaCor, setPacienteRacaCor] = useState<string>("01");
  const [pacienteEtnia, setPacienteEtnia] = useState<string>("");
  const [pacienteNacionalidade, setPacienteNacionalidade] = useState<string>("010");
  const [caraterAtendimento, setCaraterAtendimento] = useState<string>("01");
  const [pacienteSituacaoRua, setPacienteSituacaoRua] = useState<boolean>(false);
  const [pacienteCep, setPacienteCep] = useState<string>("");
  const [pacienteMunicipioIbge, setPacienteMunicipioIbge] = useState<string>("");
  const [pacienteLogradouro, setPacienteLogradouro] = useState<string>("");
  const [pacienteNumero, setPacienteNumero] = useState<string>("");
  const [pacienteComplemento, setPacienteComplemento] = useState<string>("");
  const [pacienteBairro, setPacienteBairro] = useState<string>("");
  const [pacienteTelefone, setPacienteTelefone] = useState<string>("");
  const [numeroAutorizacao, setNumeroAutorizacao] = useState<string>("");
  const [servicoCodigo, setServicoCodigo] = useState<string>("");
  const [classificacaoCodigo, setClassificacaoCodigo] = useState<string>("");

  // Autocomplete CID-10
  const [buscaCidTexto, setBuscaCidTexto] = useState<string>("");
  const [sugestoesCid, setSugestoesCid] = useState<Cid10Item[]>([]);
  const [buscandoCid, setBuscandoCid] = useState<boolean>(false);
  const [cidSelecionado, setCidSelecionado] = useState<string>("");
  const [dropdownCidAberto, setDropdownCidAberto] = useState<boolean>(false);
  const cidContainerRef = useRef<HTMLDivElement>(null);

  // Exclusão modal
  const [excluindoId, setExcluindoId] = useState<number | null>(null);

  // Comprovante Formal de Produção (impressão / PDF institucional)
  const [comprovanteProducao, setComprovanteProducao] =
    useState<ProducaoComprovanteProfissional | null>(null);
  const [carregandoComprovante, setCarregandoComprovante] = useState<boolean>(false);
  const [erroComprovante, setErroComprovante] = useState<string>("");
  const [ultimaEmissao, setUltimaEmissao] = useState<{ ids: number[]; data?: string } | null>(null);
  const [modalRelatorio, setModalRelatorio] = useState<boolean>(false);
  const [relatorioModo, setRelatorioModo] = useState<"competencia" | "dia" | "intervalo">("competencia");
  const [relatorioData, setRelatorioData] = useState<string>(new Date().toISOString().split("T")[0]);
  const [relatorioInicio, setRelatorioInicio] = useState<string>("");
  const [relatorioFim, setRelatorioFim] = useState<string>("");
  const [relatorioMedicoId, setRelatorioMedicoId] = useState<number | "">("");
  const [relatorioUnidadeId, setRelatorioUnidadeId] = useState<number | "">("");

  // 1. Carrega listas iniciais de Médicos, Unidades e Equipes
  useEffect(() => {
    async function carregarAuxiliares() {
      try {
        const [listaM, listaU, listaEq] = await Promise.all([
          listarMedicos({ somente_ativos: true }),
          listarUnidades({ somente_ativas: true }),
          listarEquipesSaudeProducao(),
        ]);
        setMedicos(listaM);
        setUnidades(listaU);
        setEquipes(listaEq);

        // Se o usuário logado tiver médico vinculado, auto-seleciona
        if (user?.medico_id) {
          setMedicoFiltroId(user.medico_id);
          setFormMedicoId(user.medico_id);
        }
        if (user?.unidade_saude_id) {
          setUnidadeFiltroId(user.unidade_saude_id);
          setFormUnidadeId(user.unidade_saude_id);
        }
      } catch (e) {
        console.error("Erro ao carregar dados auxiliares:", e);
      }
    }
    carregarAuxiliares();
  }, [user]);

  // Grupos de pacientes reutilizáveis no lançamento coletivo BPA-C.
  useEffect(() => {
    let vivo = true;
    listarGruposProducao()
      .then((lista) => {
        if (vivo) setGruposProducao(lista);
      })
      .catch(() => {
        if (vivo) setGruposProducao([]);
      });
    return () => {
      vivo = false;
    };
  }, []);

  // Catálogo de ocupações CBO (SIGTAP) para o seletor pesquisável do lançamento.
  // Carregado sob demanda (ao abrir o modal) e uma única vez.
  const cbosTentouCarregarRef = useRef(false);
  useEffect(() => {
    if (!modalAberto || cbosTentouCarregarRef.current || cbosCatalogo.length > 0) return;
    cbosTentouCarregarRef.current = true;
    let vivo = true;
    setCarregandoCbos(true);
    sigtapCbos("", undefined, undefined, undefined, 5000, false)
      .then((lista) => {
        if (vivo) setCbosCatalogo(lista);
      })
      .catch(() => {
        if (vivo) setCbosCatalogo([]);
      })
      .finally(() => {
        if (vivo) setCarregandoCbos(false);
      });
    return () => {
      vivo = false;
    };
  }, [modalAberto, cbosCatalogo.length]);

  // Se o médico do formulário mudar, atualiza o CBO padrão
  useEffect(() => {
    if (formMedicoId) {
      const m = medicos.find((it) => it.id === Number(formMedicoId));
      if (m?.cbo_codigo) {
        setFormCbo(m.cbo_codigo);
      }
    }
  }, [formMedicoId, medicos]);

  // A API /medicos já aplica a restrição por médicos específicos da conta.
  // A trava apenas de unidade/PSF não limita os profissionais disponíveis.
  const medicosFormulario = medicos;
  const isProfissionalLogado = Boolean(user?.medico_id);
  const ehAdminProducao = Boolean(
    user?.is_superuser || can("usuarios") || can("cfg_geral")
  );
  // Emissão do relatório formal: próprio profissional ou gestão de faturamento.
  const podeEmitirRelatorioProducao = Boolean(
    isProfissionalLogado ||
      ehAdminProducao ||
      can("faturamento_bpa") ||
      can("tfd_faturamento") ||
      can("lab_faturamento")
  );
  const podeEscolherProfissionalRelatorio = Boolean(
    !isProfissionalLogado ||
      ehAdminProducao ||
      can("faturamento_bpa") ||
      can("tfd_faturamento") ||
      can("lab_faturamento")
  );
  // Qualquer usuário sem permissão administrativa não vê valores financeiros,
  // inclusive digitadores/profissionais sem vínculo de medico_id.
  const ocultarValores = !ehAdminProducao;
  const profissionalLogadoObj = useMemo(
    () => medicos.find((m) => m.id === Number(user?.medico_id)) ?? null,
    [medicos, user?.medico_id]
  );

  // Se a unidade do formulário mudar, carrega equipes daquela unidade se necessário
  const equipesDisponiveisForm = useMemo(() => {
    if (!formUnidadeId) return equipes;
    return equipes.filter((eq) => eq.unidade_saude_id === Number(formUnidadeId));
  }, [equipes, formUnidadeId]);

  const grupoSelecionado = useMemo(
    () => gruposProducao.find((g) => g.id === Number(grupoSelecionadoId)) ?? null,
    [gruposProducao, grupoSelecionadoId]
  );

  // Total de procedimentos que o lançamento vai gerar, por modo.
  const quantidadePrevistaLancamento = useMemo(() => {
    if (modoLancamento === "grupo") {
      return grupoSelecionado ? grupoSelecionado.total_pacientes : Number(formQuantidade || 0);
    }
    if (modoLancamento === "lote") {
      return lotePacientes.length * Number(formQuantidade || 0);
    }
    return Number(formQuantidade || 0);
  }, [modoLancamento, grupoSelecionado, lotePacientes.length, formQuantidade]);

  // Atendimentos por paciente/registro que o calendário precisa distribuir.
  // No grupo já selecionado cada participante recebe 1 atendimento (quantidade
  // exibida é o total de participantes), então o calendário não se aplica.
  const totalAtendimentosCalendario = useMemo(() => {
    if (modoLancamento === "grupo" && grupoSelecionado) return 1;
    return Number(formQuantidade || 0);
  }, [modoLancamento, grupoSelecionado, formQuantidade]);

  const mostrarCalendarioAtendimentos = !editandoId && totalAtendimentosCalendario > 1;
  const usandoCalendario = mostrarCalendarioAtendimentos && distribuirEmDias;
  const diasParaGravar = useMemo(
    () => (usandoCalendario ? [...diasSelecionados].sort() : []),
    [usandoCalendario, diasSelecionados]
  );

  const celulasCalendario = useMemo(() => gradeCalendario(calendarioMes), [calendarioMes]);
  const [anoCalendario, mesCalendario] = calendarioMes.split("-").map(Number);
  const hojeIso = new Date().toISOString().split("T")[0];

  function alternarDiaCalendario(iso: string) {
    const atual = diasSelecionados;
    const proxima = atual.includes(iso)
      ? atual.filter((d) => d !== iso)
      : atual.length >= totalAtendimentosCalendario
        ? atual
        : [...atual, iso];
    setDiasSelecionados(proxima);
    const ordenada = [...proxima].sort();
    if (ordenada.length > 0) setFormDataAtendimento(ordenada[0]);
  }

  function navegarMesCalendario(delta: number) {
    const base = new Date(anoCalendario, mesCalendario - 1 + delta, 1);
    setCalendarioMes(isoDeAnoMesDia(base.getFullYear(), base.getMonth() + 1, 1).slice(0, 7));
  }

  // Se a quantidade diminuir, mantém apenas os primeiros dias marcados.
  useEffect(() => {
    if (diasSelecionados.length > totalAtendimentosCalendario) {
      setDiasSelecionados([...diasSelecionados].sort().slice(0, totalAtendimentosCalendario));
    }
  }, [diasSelecionados, totalAtendimentosCalendario]);

  // Ao trocar de unidade, limpa a equipe vinculada que não pertence à nova unidade.
  useEffect(() => {
    if (!formEquipeId || equipes.length === 0) return;
    if (!equipesDisponiveisForm.some((eq) => eq.id === Number(formEquipeId))) {
      setFormEquipeId("");
    }
  }, [equipes, equipesDisponiveisForm, formEquipeId]);

  // Opções pesquisáveis dos campos do lançamento (padrão Combobox do sistema)
  const opcoesMedicoForm = useMemo(
    () =>
      medicosFormulario.map((m) => ({
        value: String(m.id),
        label: m.nome,
        sub: m.crm
          ? `${m.conselho_tipo || "CRM"} ${m.crm}${m.cbo_codigo ? ` · CBO ${m.cbo_codigo}` : ""}`
          : m.cbo_codigo
            ? `CBO ${m.cbo_codigo}${m.cbo_descricao ? ` · ${m.cbo_descricao}` : ""}`
            : undefined,
        keywords: `${m.nome} ${m.crm || ""} ${m.cbo_codigo || ""} ${m.cbo_descricao || ""} ${m.especialidades || ""}`,
      })),
    [medicosFormulario]
  );

  const opcoesCboForm = useMemo(() => {
    const mapa = new Map<string, string>();
    for (const c of cbosCatalogo) {
      const codigo = (c.cbo || "").trim();
      if (codigo && !mapa.has(codigo)) mapa.set(codigo, c.descricao || "");
    }
    for (const m of medicosFormulario) {
      const codigo = (m.cbo_codigo || "").trim();
      if (codigo && !mapa.has(codigo)) mapa.set(codigo, m.cbo_descricao || "");
    }
    const atual = (formCbo || "").trim();
    if (atual && !mapa.has(atual)) mapa.set(atual, "");
    return Array.from(mapa.entries())
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([codigo, descricao]) => ({
        value: codigo,
        label: descricao ? `${codigo} — ${descricao}` : `CBO ${codigo}`,
        keywords: `${codigo} ${descricao}`,
      }));
  }, [cbosCatalogo, medicosFormulario, formCbo]);

  const opcoesUnidadeForm = useMemo(
    () =>
      unidades.map((u) => ({
        value: String(u.id),
        label: u.nome,
        sub: u.cnes ? `CNES ${u.cnes}` : undefined,
        keywords: `${u.nome} ${u.cnes || ""} ${u.bairro || ""}`,
      })),
    [unidades]
  );

  const opcoesEquipeForm = useMemo(
    () =>
      equipesDisponiveisForm.map((eq) => ({
        value: String(eq.id),
        label: eq.nome_equipe,
        sub: eq.ine ? `INE ${eq.ine}` : undefined,
        keywords: `${eq.nome_equipe} ${eq.ine || ""} ${eq.tipo_equipe || ""} ${eq.area || ""}`,
      })),
    [equipesDisponiveisForm]
  );

  // 2. Busca lista de produções e resumo quando mudam os filtros
  const recarregarDados = async () => {
    setCarregando(true);
    setErroCarregamento("");
    try {
      const pMed = medicoFiltroId ? Number(medicoFiltroId) : undefined;
      const pUnid = unidadeFiltroId ? Number(unidadeFiltroId) : undefined;
      const pInst = instrumentoFiltro || undefined;
      const pTermo = termoFiltro || undefined;

      const [respLista, respResumo] = await Promise.all([
        listarProducoesAmbulatoriais({
          competencia,
          medico_id: pMed,
          unidade_saude_id: pUnid,
          instrumento: pInst,
          termo: pTermo,
          limit: 200,
        }),
        obterResumoProducaoAmbulatorial(competencia, pMed, pUnid),
      ]);

      setProducoes(respLista.itens);
      setTotalRegistros(respLista.total);
      setSomenteProprios(Boolean(respLista.somente_proprios));
      setResumo(respResumo);
    } catch (err) {
      setErroCarregamento(msgErro(err, "Falha ao carregar a produção ambulatorial."));
    } finally {
      setCarregando(false);
    }
  };

  useEffect(() => {
    recarregarDados();
  }, [competencia, medicoFiltroId, unidadeFiltroId, instrumentoFiltro, termoFiltro]);

  // Navegação de Competência
  const alterarMes = (delta: number) => {
    const ano = parseInt(competencia.substring(0, 4), 10);
    const mes = parseInt(competencia.substring(4, 6), 10);
    const d = new Date(ano, mes - 1 + delta, 1);
    const novoAno = d.getFullYear();
    const novoMes = String(d.getMonth() + 1).padStart(2, "0");
    setCompetencia(`${novoAno}${novoMes}`);
  };

  // Carrega o comprovante formal de produção a partir dos filtros informados.
  const abrirComprovante = async (params: ProducaoComprovanteParams) => {
    setCarregandoComprovante(true);
    setErroComprovante("");
    try {
      const dados = await obterComprovanteProducaoProfissional(params);
      setComprovanteProducao(dados);
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      setErroComprovante(
        status === 403
          ? "Sem permissão para emitir a produção de outro profissional."
          : msgErro(err, "Falha ao gerar o comprovante formal da produção.")
      );
    } finally {
      setCarregandoComprovante(false);
    }
  };

  // Abre o modal de opções do Relatório Formal.
  const abrirRelatorioFormal = () => {
    setErroComprovante("");
    const { inicio, fim } = intervaloCompetencia(competencia);
    setRelatorioModo("competencia");
    setRelatorioData(formDataAtendimento || new Date().toISOString().split("T")[0]);
    setRelatorioInicio(inicio);
    setRelatorioFim(fim);
    setRelatorioMedicoId(isProfissionalLogado ? (user?.medico_id ?? "") : medicoFiltroId);
    setRelatorioUnidadeId(unidadeFiltroId);
    setModalRelatorio(true);
  };

  // Gera o comprovante conforme o modo de período escolhido.
  const gerarRelatorioFormal = () => {
    const params: ProducaoComprovanteParams = {};
    if (relatorioModo === "competencia") {
      params.competencia = competencia;
    } else if (relatorioModo === "dia") {
      params.data = relatorioData;
    } else {
      const inicio = relatorioInicio <= relatorioFim ? relatorioInicio : relatorioFim;
      const fim = relatorioInicio <= relatorioFim ? relatorioFim : relatorioInicio;
      params.data_inicio = inicio;
      params.data_fim = fim;
    }
    if (podeEscolherProfissionalRelatorio && relatorioMedicoId) {
      params.medico_id = Number(relatorioMedicoId);
    }
    if (relatorioUnidadeId) {
      params.unidade_saude_id = Number(relatorioUnidadeId);
    }
    setModalRelatorio(false);
    void abrirComprovante(params);
  };

  // Autocomplete SIGTAP com debounce (restrito estritamente ao CBO do profissional)
  useEffect(() => {
    if (!buscaProcTexto || buscaProcTexto.trim().length < 2) {
      setSugestoesProc([]);
      setErroBuscaProc("");
      setDropdownProcAberto(false);
      return;
    }
    if (!formCbo.trim() && !formMedicoId) {
      setSugestoesProc([]);
      setErroBuscaProc("Selecione o profissional ou informe o CBO executante para buscar procedimentos permitidos.");
      setDropdownProcAberto(false);
      return;
    }
    const timer = setTimeout(async () => {
      setBuscandoProc(true);
      setErroBuscaProc("");
      try {
        const { data: itens } = await api.get<ProcedimentoSigtapItem[]>(
          "/api/v1/producoes-ambulatoriais/procedimentos-sigtap",
          {
            params: {
              termo: buscaProcTexto.trim(),
              cbo: formCbo.trim() || undefined,
              medico_id: formMedicoId ? Number(formMedicoId) : undefined,
              limit: 30,
            },
          }
        );
        setSugestoesProc(itens);
        setDropdownProcAberto(true);
      } catch (err) {
        setSugestoesProc([]);
        setErroBuscaProc(msgErro(err, "Procedimento não permitido para o CBO informado."));
      } finally {
        setBuscandoProc(false);
      }
    }, 280);
    return () => clearTimeout(timer);
  }, [buscaProcTexto, formCbo, formMedicoId]);

  // Autocomplete CID com debounce
  useEffect(() => {
    if (!buscaCidTexto || buscaCidTexto.trim().length < 1) {
      setSugestoesCid([]);
      setDropdownCidAberto(false);
      return;
    }
    const timer = setTimeout(async () => {
      setBuscandoCid(true);
      try {
        const itens = await buscarCidsSigtapProducao(buscaCidTexto, procSelecionado?.codigo);
        setSugestoesCid(itens);
        setDropdownCidAberto(true);
      } catch (err) {
        console.error(err);
      } finally {
        setBuscandoCid(false);
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [buscaCidTexto, procSelecionado?.codigo]);

  // Fecha dropdowns se clicar fora
  useEffect(() => {
    function handleClickFora(evt: MouseEvent) {
      if (procContainerRef.current && !procContainerRef.current.contains(evt.target as Node)) {
        setDropdownProcAberto(false);
      }
      if (cidContainerRef.current && !cidContainerRef.current.contains(evt.target as Node)) {
        setDropdownCidAberto(false);
      }
    }
    document.addEventListener("mousedown", handleClickFora);
    return () => document.removeEventListener("mousedown", handleClickFora);
  }, []);

  // Seleciona paciente do BuscaPacienteAutocomplete
  const handleSelectPaciente = (p: Paciente | null) => {
    setPacienteObj(p);
    if (p) {
      setPacienteId(p.id ?? "");
      setPacienteNome(p.nome || "");
      setPacienteCpf(p.cpf || "");
      setPacienteSemCpf(!(p.cpf || "").replace(/\D/g, ""));
      setPacienteCns(p.cns || "");
      setPacienteSexo(p.sexo ? (p.sexo.toUpperCase().startsWith("F") ? "F" : "M") : "M");
      setPacienteNasc(p.nascimento || "");
      setPacienteCep(p.cep || "");
      setPacienteMunicipioIbge(p.municipio || "");
      setPacienteLogradouro(p.endereco || "");
      setPacienteNumero(p.endereco_numero || "");
      setPacienteComplemento(p.complemento || "");
      setPacienteBairro(p.bairro || "");
      setPacienteTelefone(p.telefone || "");
    } else {
      setPacienteId("");
      setPacienteNome("");
      setPacienteCpf("");
      setPacienteSemCpf(false);
      setPacienteCns("");
      setPacienteNasc("");
      setPacienteCep("");
      setPacienteMunicipioIbge("");
      setPacienteLogradouro("");
      setPacienteNumero("");
      setPacienteComplemento("");
      setPacienteBairro("");
      setPacienteTelefone("");
    }
  };

  function adicionarPacienteLote(p: Paciente | null) {
    if (!p) return;
    if (lotePacientes.some((x) => x.id === p.id)) {
      setErroForm(`O paciente ${p.nome} já foi adicionado ao lote.`);
    } else {
      setLotePacientes((atual) => [...atual, p]);
      setErroForm("");
    }
    setLoteBuscaId("");
    setLoteBuscaObj(null);
    setLoteBuscaKey((k) => k + 1);
  }

  function removerPacienteLote(id: number) {
    setLotePacientes((atual) => atual.filter((p) => p.id !== id));
  }

  // Ajusta o instrumento conforme o modo: grupo sempre BPA-C quando o
  // procedimento permitir; lote sempre BPA-I quando permitir.
  function instrumentoDoModo(
    proc: { instrumento?: string | null; instrumentos_permitidos?: string | null } | null,
    modo: "individual" | "grupo" | "lote",
    atual: string,
  ): string {
    if (!proc || modo === "individual") return atual;
    const permitidos = (proc.instrumentos_permitidos || proc.instrumento || "")
      .toUpperCase()
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const tem = (i: string) => permitidos.includes(i);
    if (modo === "grupo" && tem("BPA-C")) return "BPA-C";
    if (modo === "lote" && tem("BPA-I")) return "BPA-I";
    return atual;
  }

  function trocarModoLancamento(modo: "individual" | "grupo" | "lote") {
    setModoLancamento(modo);
    setInstrumentoSelecionado((atual) =>
      instrumentoDoModo(procSelecionado, modo, atual),
    );
  }

  async function recarregarGrupos(selecionar?: number | "") {
    try {
      const lista = await listarGruposProducao();
      setGruposProducao(lista);
      if (selecionar !== undefined) setGrupoSelecionadoId(selecionar);
    } catch (e) {
      setErroGrupo(msgErro(e, "Falha ao carregar os grupos de pacientes."));
    }
  }

  function iniciarNovoGrupo() {
    setGerenciandoGrupo(true);
    setGrupoEditandoId(null);
    setGrupoNome("");
    setGrupoDescricao("");
    setGrupoPacientes([]);
    setGrupoBuscaId("");
    setGrupoBuscaObj(null);
    setGrupoBuscaKey((k) => k + 1);
    setErroGrupo("");
  }

  function iniciarEdicaoGrupo() {
    if (!grupoSelecionado) return;
    setGerenciandoGrupo(true);
    setGrupoEditandoId(grupoSelecionado.id);
    setGrupoNome(grupoSelecionado.nome);
    setGrupoDescricao(grupoSelecionado.descricao || "");
    setGrupoPacientes(grupoSelecionado.pacientes.map(grupoPacienteParaPaciente));
    setGrupoBuscaId("");
    setGrupoBuscaObj(null);
    setGrupoBuscaKey((k) => k + 1);
    setErroGrupo("");
  }

  function adicionarPacienteGrupo(p: Paciente | null) {
    if (!p) return;
    if (grupoPacientes.some((x) => x.id === p.id)) {
      setErroGrupo(`${p.nome} já está neste grupo.`);
    } else {
      setGrupoPacientes((atual) => [...atual, p]);
      setErroGrupo("");
    }
    setGrupoBuscaId("");
    setGrupoBuscaObj(null);
    setGrupoBuscaKey((k) => k + 1);
  }

  function removerPacienteGrupo(id: number) {
    setGrupoPacientes((atual) => atual.filter((p) => p.id !== id));
  }

  async function salvarGrupo() {
    const nome = grupoNome.trim();
    if (!nome) {
      setErroGrupo("Informe um nome para o grupo.");
      return;
    }
    if (grupoPacientes.length === 0) {
      setErroGrupo("Adicione ao menos um paciente ao grupo.");
      return;
    }

    setSalvandoGrupo(true);
    setErroGrupo("");
    try {
      const payload = {
        nome,
        descricao: grupoDescricao.trim(),
        paciente_ids: grupoPacientes.map((p) => p.id),
      };
      const salvo = grupoEditandoId
        ? await atualizarGrupoProducao(grupoEditandoId, payload)
        : await criarGrupoProducao(payload);
      await recarregarGrupos(salvo.id);
      setGerenciandoGrupo(false);
      setGrupoEditandoId(null);
      setMensagemSucesso(`Grupo "${salvo.nome}" salvo com ${salvo.total_pacientes} paciente(s).`);
      setTimeout(() => setMensagemSucesso(""), 4000);
    } catch (e) {
      setErroGrupo(msgErro(e, "Falha ao salvar o grupo de pacientes."));
    } finally {
      setSalvandoGrupo(false);
    }
  }

  async function excluirGrupoSelecionado() {
    if (!grupoSelecionado) return;
    const confirmar = window.confirm(
      `Remover o grupo "${grupoSelecionado.nome}"? A produção já lançada não será apagada.`,
    );
    if (!confirmar) return;
    try {
      await excluirGrupoProducao(grupoSelecionado.id);
      setGrupoSelecionadoId("");
      setGerenciandoGrupo(false);
      setGrupoEditandoId(null);
      await recarregarGrupos("");
    } catch (e) {
      setErroGrupo(msgErro(e, "Falha ao remover o grupo de pacientes."));
    }
  }

  function pacienteLotePayload(p: Paciente): ProducaoLotePaciente {
    const cpf = (p.cpf || "").replace(/\D/g, "");
    const cns = (p.cns || "").replace(/\D/g, "");
    const sexo = (p.sexo || "").toUpperCase().startsWith("F")
      ? "F"
      : (p.sexo || "").trim()
        ? "M"
        : "";
    return {
      paciente_id: p.id,
      paciente_nome: p.nome || "",
      paciente_cpf: cpf,
      paciente_cns: cns,
      paciente_sexo: sexo,
      paciente_data_nascimento: p.nascimento || null,
      paciente_municipio_ibge: p.municipio || "",
      paciente_raca_cor: pacienteRacaCor || "01",
      paciente_etnia: pacienteRacaCor === "05" ? pacienteEtnia.trim() : "",
      paciente_nacionalidade: pacienteNacionalidade.trim() || "010",
      carater_atendimento: caraterAtendimento || "01",
      paciente_cep: (p.cep || "").replace(/\D/g, ""),
      paciente_logradouro: p.endereco || "",
      paciente_numero: p.endereco_numero || "",
      paciente_complemento: p.complemento || "",
      paciente_bairro: p.bairro || "",
      paciente_telefone: (p.telefone || "").replace(/\D/g, ""),
      paciente_situacao_rua: pacienteSituacaoRua ? "S" : "N",
      paciente_sem_cpf: cpf ? "N" : "S",
    };
  }

  const abrirNovoLancamento = () => {
    setEditandoId(null);
    setErroForm("");
    setUltimaEmissao(null);
    setProcSelecionado(null);
    setBuscaProcTexto("");
    setSugestoesProc([]);
    setInstrumentoSelecionado("BPA-C");
    setIdadePacienteInformada("");
    setFormQuantidade(1);
    setDistribuirEmDias(false);
    setDiasSelecionados([]);
    setCalendarioMes(new Date().toISOString().slice(0, 7));
    setModoLancamento("individual");
    setPacienteId("");
    setPacienteObj(null);
    setPacienteNome("");
    setPacienteCpf("");
    setPacienteSemCpf(false);
    setPacienteCns("");
    setPacienteSexo("M");
    setPacienteNasc("");
    setPacienteRacaCor("01");
    setPacienteEtnia("");
    setPacienteNacionalidade("010");
    setCaraterAtendimento("01");
    setPacienteSituacaoRua(false);
    setPacienteCep("");
    setPacienteMunicipioIbge("");
    setPacienteLogradouro("");
    setPacienteNumero("");
    setPacienteComplemento("");
    setPacienteBairro("");
    setPacienteTelefone("");
    setCidSelecionado("");
    setBuscaCidTexto("");
    setNumeroAutorizacao("");
    setServicoCodigo("");
    setClassificacaoCodigo("");
    setLotePacientes([]);
    setLoteBuscaId("");
    setLoteBuscaObj(null);
    setGrupoSelecionadoId("");
    setGerenciandoGrupo(false);
    setGrupoEditandoId(null);
    setGrupoPacientes([]);
    setGrupoBuscaId("");
    setGrupoBuscaObj(null);
    setErroGrupo("");

    // Mantém médico e unidade atuais ou do user
    if (!formMedicoId && user?.medico_id) setFormMedicoId(user.medico_id);
    else if (!formMedicoId && medicos.length > 0) setFormMedicoId(medicos[0].id);

    if (!formUnidadeId && user?.unidade_saude_id) setFormUnidadeId(user.unidade_saude_id);
    else if (!formUnidadeId && unidades.length > 0) setFormUnidadeId(unidades[0].id);

    setFormDataAtendimento(new Date().toISOString().split("T")[0]);
    setModalAberto(true);
  };

  // Abre Modal para Edição
  const abrirEdicao = (prod: ProducaoAmbulatorial) => {
    setEditandoId(prod.id);
    setErroForm("");
    setUltimaEmissao(null);
    setFormMedicoId(prod.medico_id);
    setFormUnidadeId(prod.unidade_saude_id);
    setFormEquipeId(prod.equipe_id || "");
    setFormDataAtendimento(prod.data_atendimento);
    setFormQuantidade(prod.quantidade);
    setDistribuirEmDias(false);
    setDiasSelecionados([]);
    setCalendarioMes(prod.data_atendimento.slice(0, 7));
    setModoLancamento(
      (prod.origem || "").toUpperCase().includes("GRUPO") ? "grupo" : "individual",
    );
    setLotePacientes([]);
    setLoteBuscaId("");
    setLoteBuscaObj(null);
    setGrupoSelecionadoId("");
    setGerenciandoGrupo(false);
    setGrupoEditandoId(null);
    setGrupoPacientes([]);
    setGrupoBuscaId("");
    setGrupoBuscaObj(null);
    setErroGrupo("");
    setFormCbo(prod.cbo_codigo);
    setInstrumentoSelecionado(prod.instrumento_registro || "BPA-C");
    setIdadePacienteInformada(
      prod.idade_paciente_informada !== null && prod.idade_paciente_informada !== undefined
        ? String(prod.idade_paciente_informada)
        : ""
    );

    setProcSelecionado({
      id: prod.procedimento_id,
      codigo: prod.procedimento_codigo,
      descricao: prod.procedimento_nome,
      complexidade: "AB",
      instrumento: prod.instrumento_registro,
      instrumentos_permitidos: prod.instrumento_registro,
      sexo: "I",
      idade_min: 0,
      idade_max: 0,
      qtd_maxima: 0,
      pontos: 0,
      valor_sa: 0,
      valor_sp: 0,
      valor_total: prod.valor_unitario,
    });
    setBuscaProcTexto(`${prod.procedimento_codigo} - ${prod.procedimento_nome}`);

    // Recarrega regras completas do SIGTAP para o procedimento editado
    buscarProcedimentosSigtapProducao(prod.procedimento_codigo)
      .then((lista) => {
        const match = lista.find((it) => it.codigo === prod.procedimento_codigo);
        if (match) setProcSelecionado(match);
      })
      .catch(() => {});

    setPacienteId(prod.paciente_id || "");
    setPacienteObj(null);
    setPacienteNome(prod.paciente_nome || "");
    setPacienteCpf(prod.paciente_cpf || "");
    setPacienteSemCpf((prod.paciente_sem_cpf || "N").toUpperCase() === "S");
    setPacienteCns(prod.paciente_cns || "");
    setPacienteSexo(prod.paciente_sexo || "M");
    setPacienteNasc(prod.paciente_data_nascimento || "");
    setPacienteRacaCor(prod.paciente_raca_cor || "01");
    setPacienteEtnia(prod.paciente_etnia || "");
    setPacienteNacionalidade(prod.paciente_nacionalidade || "010");
    setCaraterAtendimento(prod.carater_atendimento || "01");
    setPacienteSituacaoRua((prod.paciente_situacao_rua || "N").toUpperCase() === "S");
    setPacienteCep(prod.paciente_cep || "");
    setPacienteMunicipioIbge(prod.paciente_municipio_ibge || "");
    setPacienteLogradouro(prod.paciente_logradouro || "");
    setPacienteNumero(prod.paciente_numero || "");
    setPacienteComplemento(prod.paciente_complemento || "");
    setPacienteBairro(prod.paciente_bairro || "");
    setPacienteTelefone(prod.paciente_telefone || "");
    setCidSelecionado(prod.cid10 || "");
    setBuscaCidTexto(prod.cid10 || "");
    setNumeroAutorizacao(prod.numero_autorizacao || "");
    setServicoCodigo(prod.servico_codigo || "");
    setClassificacaoCodigo(prod.classificacao_codigo || "");

    setModalAberto(true);
  };

  // Submissão do Formulário
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErroForm("");

    if (!formMedicoId) {
      setErroForm("Selecione o profissional executante.");
      return;
    }
    if (!formUnidadeId) {
      setErroForm("Selecione a unidade de saúde.");
      return;
    }
    if (!formCbo.trim()) {
      setErroForm("Informe o CBO executante.");
      return;
    }
    if (!procSelecionado) {
      setErroForm("Selecione um procedimento do SIGTAP.");
      return;
    }
    if (!formDataAtendimento) {
      setErroForm("Informe a data do atendimento.");
      return;
    }
    if (formQuantidade < 1) {
      setErroForm("A quantidade deve ser de no mínimo 1.");
      return;
    }
    if (usandoCalendario && diasParaGravar.length !== totalAtendimentosCalendario) {
      setErroForm(
        `Marque exatamente ${totalAtendimentosCalendario} dia(s) no calendário para os ${totalAtendimentosCalendario} atendimento(s) (${diasParaGravar.length} dia(s) marcado(s) até agora) ou desmarque a distribuição em dias.`
      );
      return;
    }

    const instrEfetivo = (instrumentoSelecionado || procSelecionado.instrumento || "BPA-C").toUpperCase();
    const ehBpaI = instrEfetivo === "BPA-I";

    if (modoLancamento === "grupo" && ehBpaI) {
      setErroForm(
        "Lançamento em grupo/coletivo é exclusivo de procedimentos BPA-C (produção consolidada). Selecione outro procedimento ou volte ao modo individual.",
      );
      return;
    }

    if (modoLancamento === "grupo" && !editandoId && grupoSelecionadoId) {
      if (!grupoSelecionado) {
        setErroForm("O grupo selecionado não foi encontrado. Atualize a lista de grupos.");
        return;
      }
      if (grupoSelecionado.total_pacientes === 0) {
        setErroForm("O grupo selecionado não possui participantes. Edite o grupo e adicione pacientes.");
        return;
      }
    }

    if (modoLancamento === "lote") {
      if (!ehBpaI) {
        setErroForm(
          "O lançamento em lote de pacientes é exclusivo de procedimentos BPA-I (individualizados). Selecione outro procedimento.",
        );
        return;
      }
      if (lotePacientes.length === 0) {
        setErroForm("Adicione ao menos um paciente ao lote.");
        return;
      }
      if (pacienteRacaCor === "05" && !pacienteEtnia.trim()) {
        setErroForm("Código da Etnia Indígena é obrigatório quando Raça/Cor é 05 (Indígena).");
        return;
      }
      if (procSelecionado.exige_cid && !cidSelecionado.trim()) {
        setErroForm("Este procedimento exige a informação do CID-10.");
        return;
      }
      if (procSelecionado.exige_servico && (!servicoCodigo.trim() || !classificacaoCodigo.trim())) {
        setErroForm("Este procedimento exige a seleção de Serviço e Classificação (CNES).");
        return;
      }

      const problemas: string[] = [];
      const sexoProc = (procSelecionado.sexo || "").toUpperCase();
      const [idadeMin, idadeMax] = faixaEtariaSigtap(
        procSelecionado.idade_min,
        procSelecionado.idade_max,
      );
      for (const p of lotePacientes) {
        const nome = (p.nome || "").trim();
        const cpf = (p.cpf || "").replace(/\D/g, "");
        const cns = (p.cns || "").replace(/\D/g, "");
        const sexo = (p.sexo || "").toUpperCase().startsWith("F")
          ? "F"
          : (p.sexo || "").trim()
            ? "M"
            : "";
        if (!nome) {
          problemas.push(`Paciente #${p.id || "?"}: nome não informado.`);
          continue;
        }
        if (!p.nascimento) {
          problemas.push(`${nome}: data de nascimento não informada.`);
          continue;
        }
        if (!cpf && !cns) {
          problemas.push(`${nome}: informe CPF ou CNS.`);
          continue;
        }
        if (procSelecionado.exige_cpf && !cpf && cns.length !== 15) {
          problemas.push(`${nome}: o procedimento exige CPF válido ou CNS de 15 dígitos.`);
          continue;
        }
        if (sexo !== "M" && sexo !== "F") {
          problemas.push(`${nome}: sexo não informado no cadastro.`);
          continue;
        }
        if (sexoProc === "M" && sexo !== "M") {
          problemas.push(`${nome}: procedimento exclusivo do sexo masculino.`);
          continue;
        }
        if (sexoProc === "F" && sexo !== "F") {
          problemas.push(`${nome}: procedimento exclusivo do sexo feminino.`);
          continue;
        }
        const datasValidacao = usandoCalendario ? diasParaGravar : [formDataAtendimento];
        for (const dataValidacao of datasValidacao) {
          const idade = calcularIdadeAnos(p.nascimento, dataValidacao);
          if (
            (idadeMin > 0 || idadeMax > 0) &&
            ((idadeMin > 0 && idade < idadeMin) || (idadeMax > 0 && idade > idadeMax))
          ) {
            problemas.push(
              `${nome}: idade ${idade} anos fora da faixa permitida (${idadeMin} a ${idadeMax} anos) em ${formatarDataBr(dataValidacao)}.`,
            );
            break;
          }
        }
      }
      if (problemas.length > 0) {
        setErroForm(
          problemas.slice(0, 4).join(" ") +
            (problemas.length > 4 ? ` E mais ${problemas.length - 4} paciente(s) com pendência.` : ""),
        );
        return;
      }

      setSalvando(true);
      try {
        const resultado = await criarProducoesAmbulatoriaisLote({
          medico_id: Number(formMedicoId),
          unidade_saude_id: Number(formUnidadeId),
          equipe_id: formEquipeId ? Number(formEquipeId) : null,
          procedimento_id: procSelecionado.id,
          procedimento_codigo: procSelecionado.codigo,
          procedimento_nome: procSelecionado.descricao,
          cbo_codigo: formCbo,
          competencia,
          data_atendimento: formDataAtendimento,
          instrumento_registro: "BPA-I",
          quantidade: Number(formQuantidade),
          cid10: cidSelecionado.trim(),
          numero_autorizacao: numeroAutorizacao.trim(),
          servico_codigo: servicoCodigo.trim(),
          classificacao_codigo: classificacaoCodigo.trim(),
          origem: "LANCAMENTO_LOTE",
          ...(usandoCalendario ? { datas_atendimento: diasParaGravar } : {}),
          pacientes: lotePacientes.map(pacienteLotePayload),
        });
        setMensagemSucesso(
          usandoCalendario
            ? `${resultado.total} produção(ões) lançada(s) em lote: 1 atendimento por paciente em cada um dos ${diasParaGravar.length} dia(s) do calendário (${formatarDataBr(diasParaGravar[0])} a ${formatarDataBr(diasParaGravar[diasParaGravar.length - 1])}).`
            : `${resultado.total} produção(ões) lançada(s) em lote para o procedimento ${procSelecionado.codigo}.`,
        );
        if (resultado.ids?.length) {
          setUltimaEmissao({ ids: resultado.ids, data: formDataAtendimento });
          notificarUndo({
            titulo: `${resultado.total} produções lançadas em lote`,
            descricao: "Clique em Desfazer para remover todos os lançamentos deste lote.",
            onUndo: async () => {
              for (const id of resultado.ids) {
                await excluirProducaoAmbulatorial(id);
              }
              await recarregarDados();
            },
          });
        }
        setLotePacientes([]);
        setModalAberto(false);
        setTimeout(() => setMensagemSucesso(""), 4000);
        await recarregarDados();
      } catch (err) {
        setErroForm(msgErro(err, "Falha ao salvar o lote de produção ambulatorial."));
      } finally {
        setSalvando(false);
      }
      return;
    }

    if (
      modoLancamento === "grupo" &&
      grupoSelecionadoId &&
      grupoSelecionado?.total_pacientes
    ) {
      // A idade do BPA-C é apurada individualmente por participante no servidor.
      // O usuário não informa uma idade única para o grupo.
    } else if (!ehBpaI && procSelecionado.exige_idade_bpa && idadePacienteInformada.trim() === "") {
      setErroForm("Este procedimento exige a informação da idade do paciente no BPA-C.");
      return;
    }

    if (ehBpaI) {
      if (!pacienteNome.trim()) {
        setErroForm("Nome do paciente é obrigatório para procedimentos BPA-I.");
        return;
      }
      const cpfNum = pacienteCpf.replace(/\D/g, "");
      const cnsNum = pacienteCns.replace(/\D/g, "");
      if (procSelecionado.exige_cpf && !pacienteSemCpf && cpfNum.length !== 11) {
        setErroForm("Este procedimento exige o CPF válido (11 dígitos) do paciente (ou marque 'Sem CPF').");
        return;
      }
      if (!pacienteSemCpf && cpfNum.length !== 11 && cnsNum.length !== 15) {
        setErroForm("Informe um CPF válido (11 dígitos) ou Cartão Nacional de Saúde (15 dígitos) do paciente.");
        return;
      }
      if (pacienteSemCpf && cnsNum.length !== 15) {
        setErroForm("Paciente marcado como 'Sem CPF' precisa informar o CNS de 15 dígitos.");
        return;
      }
      if (!pacienteNasc) {
        setErroForm("Data de nascimento do paciente é obrigatória para apuração de idade.");
        return;
      }
      if (pacienteRacaCor === "05" && !pacienteEtnia.trim()) {
        setErroForm("Código da Etnia Indígena é obrigatório quando Raça/Cor é 05 (Indígena).");
        return;
      }
      if (procSelecionado.exige_cid && !cidSelecionado.trim()) {
        setErroForm("Este procedimento exige a informação do CID-10.");
        return;
      }
      if (procSelecionado.exige_servico && (!servicoCodigo.trim() || !classificacaoCodigo.trim())) {
        setErroForm("Este procedimento exige a seleção de Serviço e Classificação (CNES).");
        return;
      }
    }

    setSalvando(true);
    try {
      // No lançamento por grupo, cada participante recebe 1 procedimento.
      // A quantidade total do BPA-C é a soma dos participantes.
      const quantidadeEfetiva =
        modoLancamento === "grupo" && grupoSelecionadoId
          ? 1
          : Number(formQuantidade);
      const payload: ProducaoAmbulatorialIn = {
        medico_id: Number(formMedicoId),
        unidade_saude_id: Number(formUnidadeId),
        equipe_id: formEquipeId ? Number(formEquipeId) : null,
        procedimento_id: procSelecionado.id,
        procedimento_codigo: procSelecionado.codigo,
        procedimento_nome: procSelecionado.descricao,
        cbo_codigo: formCbo,
        competencia,
        data_atendimento: formDataAtendimento,
        instrumento_registro: instrEfetivo,
        quantidade: quantidadeEfetiva,
        idade_paciente_informada:
          !ehBpaI && idadePacienteInformada.trim() !== "" ? Number(idadePacienteInformada) : null,
        paciente_id: ehBpaI && pacienteId ? Number(pacienteId) : null,
        paciente_nome: ehBpaI ? pacienteNome.trim() : "",
        paciente_cpf: ehBpaI && !pacienteSemCpf ? pacienteCpf.replace(/\D/g, "") : "",
        paciente_sem_cpf: ehBpaI && pacienteSemCpf ? "S" : "N",
        paciente_cns: ehBpaI ? pacienteCns.replace(/\D/g, "") : "",
        paciente_sexo: ehBpaI ? pacienteSexo : "I",
        paciente_data_nascimento: ehBpaI ? pacienteNasc || null : null,
        paciente_raca_cor: ehBpaI ? pacienteRacaCor : "01",
        paciente_etnia: ehBpaI && pacienteRacaCor === "05" ? pacienteEtnia.trim() : "",
        paciente_nacionalidade: ehBpaI ? pacienteNacionalidade.trim() || "010" : "010",
        carater_atendimento: ehBpaI ? caraterAtendimento : "01",
        paciente_situacao_rua: ehBpaI && pacienteSituacaoRua ? "S" : "N",
        paciente_cep: ehBpaI ? pacienteCep.replace(/\D/g, "") : "",
        paciente_municipio_ibge: ehBpaI ? pacienteMunicipioIbge.replace(/\D/g, "") : "",
        paciente_logradouro: ehBpaI ? pacienteLogradouro.trim() : "",
        paciente_numero: ehBpaI ? pacienteNumero.trim() : "",
        paciente_complemento: ehBpaI ? pacienteComplemento.trim() : "",
        paciente_bairro: ehBpaI ? pacienteBairro.trim() : "",
        paciente_telefone: ehBpaI ? pacienteTelefone.replace(/\D/g, "") : "",
        cid10: ehBpaI ? cidSelecionado.trim() : "",
        numero_autorizacao: ehBpaI ? numeroAutorizacao.trim() : "",
        servico_codigo: ehBpaI ? servicoCodigo.trim() : "",
        classificacao_codigo: ehBpaI ? classificacaoCodigo.trim() : "",
        origem:
          modoLancamento === "grupo"
            ? "LANCAMENTO_GRUPO"
            : "DIGITACAO_PROFISSIONAL",
      };

      if (editandoId) {
        await atualizarProducaoAmbulatorial(editandoId, payload);
        setMensagemSucesso("Lançamento atualizado com sucesso!");
        setUltimaEmissao(null);
      } else if (modoLancamento === "grupo" && grupoSelecionadoId) {
        const resultado = await lancarProducaoEmGrupo({
          ...payload,
          grupo_id: Number(grupoSelecionadoId),
        });
        setMensagemSucesso(
          `${resultado.total} produção(ões) lançada(s) para o grupo "${grupoSelecionado?.nome || ""}".`,
        );
        if (resultado.ids.length > 0) {
          setUltimaEmissao({ ids: resultado.ids, data: payload.data_atendimento });
          notificarUndo({
            titulo: `Grupo "${grupoSelecionado?.nome || ""}" lançado`,
            descricao: `Clique em Desfazer para remover as ${resultado.total} produções deste grupo.`,
            onUndo: async () => {
              await Promise.all(
                resultado.ids.map((id) => excluirProducaoAmbulatorial(id)),
              );
              await recarregarDados();
            },
          });
        }
      } else if (usandoCalendario) {
        // Um lançamento de quantidade 1 para cada dia marcado no calendário,
        // gravados em uma única transação (endpoint genérico de lote).
        const itens = diasParaGravar.map((dia) => ({
          ...payload,
          quantidade: 1,
          data_atendimento: dia,
          competencia: `${dia.slice(0, 4)}${dia.slice(5, 7)}`,
        }));
        const resultado = await criarProducoesAmbulatoriaisEmLote(itens);
        setMensagemSucesso(
          `${resultado.total} atendimento(s) lançado(s), um em cada dia do calendário (${formatarDataBr(diasParaGravar[0])} a ${formatarDataBr(diasParaGravar[diasParaGravar.length - 1])}).`,
        );
        if (resultado.ids.length > 0) {
          setUltimaEmissao({ ids: resultado.ids, data: diasParaGravar[0] });
          notificarUndo({
            titulo: `${resultado.total} atendimentos lançados em dias diferentes`,
            descricao: "Clique em Desfazer para remover todos os lançamentos do calendário.",
            onUndo: async () => {
              await Promise.all(
                resultado.ids.map((id) => excluirProducaoAmbulatorial(id)),
              );
              await recarregarDados();
            },
          });
        }
      } else {
        const criado = await criarProducaoAmbulatorial(payload);
        setMensagemSucesso("Produção lançada e validada com sucesso no SIA/SUS!");
        if (criado?.id) {
          setUltimaEmissao({ ids: [criado.id], data: payload.data_atendimento });
          notificarUndo({
            titulo: `Produção ${payload.procedimento_codigo} lançada`,
            descricao: "Clique em Desfazer para remover este lançamento.",
            onUndo: async () => {
              await excluirProducaoAmbulatorial(criado.id);
              await recarregarDados();
            },
          });
        }
      }

      setModalAberto(false);
      setTimeout(() => setMensagemSucesso(""), 4000);
      await recarregarDados();
    } catch (err) {
      setErroForm(msgErro(err, "Falha ao salvar a produção ambulatorial."));
    } finally {
      setSalvando(false);
    }
  };

  // Exclusão de Registro
  const handleConfirmarExclusao = async () => {
    if (!excluindoId) return;
    const itemAlvo = producoes.find((p) => p.id === excluindoId);
    try {
      await excluirProducaoAmbulatorial(excluindoId);
      setMensagemSucesso("Lançamento removido com sucesso.");
      setTimeout(() => setMensagemSucesso(""), 4000);
      setExcluindoId(null);
      await recarregarDados();
      if (itemAlvo) {
        notificarUndo({
          titulo: `Produção ${itemAlvo.procedimento_codigo} excluída`,
          descricao: "Clique em Desfazer para restaurar este lançamento.",
          onUndo: async () => {
            await criarProducaoAmbulatorial({
              competencia: itemAlvo.competencia,
              data_atendimento: itemAlvo.data_atendimento,
              medico_id: itemAlvo.medico_id,
              unidade_saude_id: itemAlvo.unidade_saude_id,
              equipe_id: itemAlvo.equipe_id ?? null,
              cbo_codigo: itemAlvo.cbo_codigo,
              procedimento_codigo: itemAlvo.procedimento_codigo,
              quantidade: itemAlvo.quantidade,
              paciente_id: itemAlvo.paciente_id ?? null,
              paciente_nome: itemAlvo.paciente_nome || "",
              paciente_cns: itemAlvo.paciente_cns || "",
              paciente_cpf: itemAlvo.paciente_cpf || "",
              paciente_sexo: itemAlvo.paciente_sexo || "I",
              paciente_data_nascimento: itemAlvo.paciente_data_nascimento ?? null,
              paciente_raca_cor: itemAlvo.paciente_raca_cor || "01",
              paciente_etnia: itemAlvo.paciente_etnia || "",
              paciente_nacionalidade: itemAlvo.paciente_nacionalidade || "010",
              carater_atendimento: itemAlvo.carater_atendimento || "01",
              paciente_situacao_rua: itemAlvo.paciente_situacao_rua || "N",
              paciente_cep: itemAlvo.paciente_cep || "",
              paciente_municipio_ibge: itemAlvo.paciente_municipio_ibge || "",
              paciente_logradouro: itemAlvo.paciente_logradouro || "",
              paciente_numero: itemAlvo.paciente_numero || "",
              paciente_complemento: itemAlvo.paciente_complemento || "",
              paciente_bairro: itemAlvo.paciente_bairro || "",
              paciente_telefone: itemAlvo.paciente_telefone || "",
              cid10: itemAlvo.cid10 || "",
              numero_autorizacao: itemAlvo.numero_autorizacao || "",
              servico_codigo: itemAlvo.servico_codigo || "",
              classificacao_codigo: itemAlvo.classificacao_codigo || "",
              origem: itemAlvo.origem || "DIGITACAO_PROFISSIONAL",
            });
            await recarregarDados();
          },
        });
      }
    } catch (err) {
      alert(msgErro(err, "Falha ao excluir o lançamento."));
    }
  };

  // Verificação em tempo real de idade/sexo do paciente para aviso visual no form
  const avisoCompatibilidade = useMemo(() => {
    if (!procSelecionado || instrumentoSelecionado !== "BPA-I") return null;
    const avisos: string[] = [];

    if (procSelecionado.sexo && procSelecionado.sexo !== "I") {
      if (procSelecionado.sexo === "M" && pacienteSexo !== "M") {
        avisos.push("Procedimento exclusivo para o sexo Masculino.");
      } else if (procSelecionado.sexo === "F" && pacienteSexo !== "F") {
        avisos.push("Procedimento exclusivo para o sexo Feminino.");
      }
    }

    const [minA, maxA] = faixaEtariaSigtap(
      procSelecionado.idade_min,
      procSelecionado.idade_max,
    );
    if (pacienteNasc && (minA > 0 || maxA > 0)) {
      const idade = calcularIdadeAnos(pacienteNasc, formDataAtendimento);
      if ((minA > 0 && idade < minA) || (maxA > 0 && idade > maxA)) {
        avisos.push(`Idade do paciente (${idade} anos) fora da faixa permitida (${minA} a ${maxA} anos).`);
      }
    }
    return avisos.length > 0 ? avisos : null;
  }, [procSelecionado, pacienteSexo, pacienteNasc, formDataAtendimento]);

  const [faixaIdadeMin, faixaIdadeMax] = procSelecionado
    ? faixaEtariaSigtap(procSelecionado.idade_min, procSelecionado.idade_max)
    : [0, 0];

  return (
    <div className="space-y-6 p-4 md:p-6 max-w-7xl mx-auto">
      {/* Mensagem de Sucesso Flutuante + Impressão do Comprovante Formal */}
      {(mensagemSucesso || (ultimaEmissao?.ids.length ?? 0) > 0) && (
        <div className="flex flex-wrap items-center gap-3 bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-3 rounded-xl shadow-sm animate-fade-in">
          <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0" />
          <div className="min-w-[180px] flex-1">
            <p className="text-sm font-medium">
              {mensagemSucesso || "Lançamento salvo com sucesso."}
            </p>
            {ultimaEmissao?.ids.length ? (
              <p className="text-[11px] text-emerald-700/80">
                Período:{" "}
                {ultimaEmissao.data
                  ? formatarDataBr(ultimaEmissao.data)
                  : formatarCompetenciaVisual(competencia)}
                {" · "}
                {ultimaEmissao.ids.length} lançamento(s) pronto(s) para o comprovante formal.
              </p>
            ) : null}
          </div>
          {ultimaEmissao?.ids.length ? (
            <div className="flex items-center gap-2">
              <Button
                type="button"
                onClick={() => void abrirComprovante({ ids: ultimaEmissao.ids })}
                disabled={carregandoComprovante}
                className="!h-9 gap-1.5 text-xs"
              >
                <Printer className="h-4 w-4" />
                {carregandoComprovante ? "Gerando…" : "Imprimir Comprovante Formal da Produção"}
              </Button>
              <button
                type="button"
                onClick={() => setUltimaEmissao(null)}
                className="rounded-lg p-1.5 text-emerald-700/60 hover:bg-emerald-600/10"
                title="Dispensar"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          ) : null}
        </div>
      )}

      {/* Feedback do carregamento do comprovante formal */}
      {carregandoComprovante && (
        <div className="flex items-center gap-2 rounded-xl border border-teal/30 bg-teal/5 px-4 py-2.5 text-xs font-semibold text-teal">
          <RefreshCw className="h-4 w-4 animate-spin" />
          Gerando o comprovante formal da produção…
        </div>
      )}
      {erroComprovante && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs font-semibold text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span className="flex-1">{erroComprovante}</span>
          <button
            type="button"
            onClick={() => setErroComprovante("")}
            className="rounded-lg p-1 hover:bg-red-600/10"
            title="Dispensar"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Topo: Título + Navegação de Competência + Botão Novo */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 bg-white p-5 rounded-2xl border border-sus-900/10 shadow-xs">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="p-2.5 bg-teal/10 rounded-xl text-teal">
              <Activity className="h-6 w-6" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-xl md:text-2xl font-bold text-sus-950 tracking-tight font-display">
                  Lançamento da Produção
                </h1>
                {isProfissionalLogado && (
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-teal/30 bg-teal/10 px-3 py-0.5 text-xs font-bold text-teal">
                    <Stethoscope className="h-3.5 w-3.5" />
                    {profissionalLogadoObj?.nome || user?.nome || "Profissional"}
                    {profissionalLogadoObj?.cbo_codigo ? ` · CBO ${profissionalLogadoObj.cbo_codigo}` : ""}
                  </span>
                )}
              </div>
              <p className="text-xs md:text-sm text-sus-900/60 font-medium">
                Digitação e validação de procedimentos dos profissionais de saúde (BPA-C e BPA-I / SIA-SUS)
              </p>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={abrirRelatorioFormal}
            disabled={!podeEmitirRelatorioProducao || carregandoComprovante}
            title={
              !podeEmitirRelatorioProducao
                ? "Seu usuário não está vinculado a um profissional nem possui permissão de faturamento."
                : "Imprimir relatório formal da produção ambulatorial"
            }
            className="!h-9 gap-1.5 text-xs"
          >
            <FileText className="h-4 w-4" />
            <span>Imprimir Relatório Formal</span>
          </Button>

          {/* Seletor de Competência */}
          <MonthPicker
            value={`${competencia.substring(0, 4)}-${competencia.substring(4, 6)}`}
            onChange={(ym) => {
              if (/^\d{4}-\d{2}$/.test(ym)) setCompetencia(ym.replace("-", ""));
            }}
            size="sm"
            align="right"
          />

          <button
            onClick={() => setCompetencia(getCompetenciaAtual())}
            className="text-xs font-semibold px-2.5 py-2 bg-sus-900/5 hover:bg-sus-900/10 text-sus-900 rounded-xl transition-colors"
          >
            Mês Atual
          </button>

          <button
            onClick={abrirNovoLancamento}
            className="flex items-center gap-2 bg-teal hover:bg-teal/90 text-white font-semibold text-sm px-4 py-2.5 rounded-xl shadow-xs transition-all active:scale-95"
          >
            <Plus className="h-4 w-4" />
            <span>Novo Lançamento</span>
          </button>
        </div>
      </div>

      {/* Cards de Resumo da Competência (ocultos para usuários não-admin) */}
      {!ocultarValores && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 lg:grid-cols-4">
          <div className="bg-white p-4 rounded-2xl border border-sus-900/10 shadow-xs flex items-center gap-3.5">
            <div className="p-3 bg-sky-50 text-sky-600 rounded-xl">
              <FileText className="h-5 w-5" />
            </div>
            <div>
              <p className="text-xs text-sus-900/60 font-semibold uppercase tracking-wider">
                Total de Atos
              </p>
              <p className="text-xl font-bold text-sus-950">
                {resumo?.total_procedimentos ?? 0}{" "}
                <span className="text-xs font-normal text-sus-900/50">procedimentos</span>
              </p>
              <p className="text-[11px] text-sus-900/50">
                {resumo?.total_lancamentos ?? 0} registros gravados
              </p>
            </div>
          </div>

          <div className="bg-white p-4 rounded-2xl border border-sus-900/10 shadow-xs flex items-center gap-3.5">
            <div className="p-3 bg-emerald-50 text-emerald-600 rounded-xl">
              <Coins className="h-5 w-5" />
            </div>
            <div>
              <p className="text-xs text-sus-900/60 font-semibold uppercase tracking-wider">
                Valor Faturado Estimado
              </p>
              <p className="text-xl font-bold text-emerald-700">
                {formatarMoeda(resumo?.valor_total)}
              </p>
              <p className="text-[11px] text-sus-900/50">Tabela Unificada DATASUS</p>
            </div>
          </div>

          <div className="bg-white p-4 rounded-2xl border border-sus-900/10 shadow-xs flex items-center gap-3.5">
            <div className="p-3 bg-indigo-50 text-indigo-600 rounded-xl">
              <Layers className="h-5 w-5" />
            </div>
            <div className="flex-1">
              <p className="text-xs text-sus-900/60 font-semibold uppercase tracking-wider">
                Distribuição BPA
              </p>
              <div className="flex items-center justify-between text-xs mt-1">
                <span className="font-medium text-sus-900">BPA-C: {resumo?.total_bpac ?? 0}</span>
                <span className="text-sus-900/60">{formatarMoeda(resumo?.valor_bpac)}</span>
              </div>
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-teal">BPA-I: {resumo?.total_bpai ?? 0}</span>
                <span className="text-sus-900/60">{formatarMoeda(resumo?.valor_bpai)}</span>
              </div>
            </div>
          </div>

          <div className="bg-white p-4 rounded-2xl border border-sus-900/10 shadow-xs flex items-center gap-3.5">
            <div className="p-3 bg-amber-50 text-amber-600 rounded-xl">
              <UserCheck className="h-5 w-5" />
            </div>
            <div>
              <p className="text-xs text-sus-900/60 font-semibold uppercase tracking-wider">
                Cobertura
              </p>
              <p className="text-xl font-bold text-sus-950">
                {resumo?.total_profissionais ?? 0}{" "}
                <span className="text-xs font-normal text-sus-900/50">profissionais</span>
              </p>
              <p className="text-[11px] text-sus-900/50">
                em {resumo?.total_unidades ?? 0} unidades de atendimento
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Barra de Filtros da Produção */}
      <div className="bg-white p-4 rounded-2xl border border-sus-900/10 shadow-xs space-y-3">
        <div className="flex items-center gap-2 pb-2 border-b border-sus-900/5 text-xs font-semibold text-sus-900/70 uppercase">
          <Filter className="h-3.5 w-3.5 text-teal" />
          <span>Filtros de Consulta</span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-3">
          {/* Filtro Profissional */}
          <div>
            <label className="block text-xs font-medium text-sus-900/70 mb-1">
              Profissional Executante
            </label>
            {isProfissionalLogado ? (
              <div className="flex items-center justify-between rounded-xl border border-teal/30 bg-teal/5 px-3 py-2 text-xs font-bold text-sus-950">
                <span className="truncate">{profissionalLogadoObj?.nome || user?.nome || "Profissional"}</span>
                {profissionalLogadoObj?.cbo_codigo && (
                  <span className="ml-2 shrink-0 rounded bg-teal/15 px-1.5 py-0.5 font-mono text-[10px] text-teal">
                    CBO {profissionalLogadoObj.cbo_codigo}
                  </span>
                )}
              </div>
            ) : (
              <select
                value={medicoFiltroId}
                onChange={(e) => setMedicoFiltroId(e.target.value ? Number(e.target.value) : "")}
                className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-sus-900/5 px-3 py-2 text-sus-950 focus:bg-white focus:outline-none focus:ring-2 focus:ring-teal/30"
              >
                <option value="">Todos os Profissionais</option>
                {medicos.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.nome} ({m.crm ? `CRM ${m.crm}` : m.cbo_codigo || "Profissional"})
                  </option>
                ))}
              </select>
            )}
          </div>

          {/* Filtro Unidade */}
          <div>
            <label className="block text-xs font-medium text-sus-900/70 mb-1">
              Unidade de Saúde
            </label>
            <select
              value={unidadeFiltroId}
              onChange={(e) => setUnidadeFiltroId(e.target.value ? Number(e.target.value) : "")}
              className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-sus-900/5 px-3 py-2 text-sus-950 focus:bg-white focus:outline-none focus:ring-2 focus:ring-teal/30"
            >
              <option value="">Todas as Unidades</option>
              {unidades.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.nome} {u.cnes ? `(CNES ${u.cnes})` : ""}
                </option>
              ))}
            </select>
          </div>

          {/* Filtro Instrumento */}
          <div>
            <label className="block text-xs font-medium text-sus-900/70 mb-1">
              Instrumento (BPA)
            </label>
            <select
              value={instrumentoFiltro}
              onChange={(e) => setInstrumentoFiltro(e.target.value)}
              className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-sus-900/5 px-3 py-2 text-sus-950 focus:bg-white focus:outline-none focus:ring-2 focus:ring-teal/30"
            >
              <option value="">Todos os Instrumentos</option>
              <option value="BPA-C">BPA-C (Consolidado)</option>
              <option value="BPA-I">BPA-I (Individualizado)</option>
            </select>
          </div>

          {/* Busca Textual */}
          <div>
            <label className="block text-xs font-medium text-sus-900/70 mb-1">
              Busca Rápida
            </label>
            <div className="relative">
              <Search className="absolute left-3 top-2.5 h-3.5 w-3.5 text-sus-900/40" />
              <input
                type="text"
                placeholder="Código, procedimento ou paciente…"
                value={termoFiltro}
                onChange={(e) => setTermoFiltro(e.target.value)}
                className="w-full text-xs rounded-xl border border-sus-900/20 bg-sus-900/5 pl-8 pr-3 py-2 text-sus-950 focus:bg-white focus:outline-none focus:ring-2 focus:ring-teal/30"
              />
            </div>
          </div>
        </div>
      </div>

      {/* Tabela de Lançamentos */}
      <div className="bg-white rounded-2xl border border-sus-900/10 shadow-xs overflow-hidden">
        <div className="p-4 border-b border-sus-900/10 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-bold text-sus-950">
              Registros da Competência {formatarCompetenciaVisual(competencia)}
            </h2>
            <span className="text-xs bg-sus-900/5 px-2 py-0.5 rounded-full text-sus-900/70 font-semibold">
              {totalRegistros} itens
            </span>
            <span
              className={`text-[11px] px-2 py-0.5 rounded-full font-semibold ${
                somenteProprios ? "bg-amber-50 text-amber-800" : "bg-sky-50 text-sky-800"
              }`}
              title={
                somenteProprios
                  ? "Por perfil de acesso, são exibidos apenas os lançamentos digitados pelo seu usuário."
                  : "Visualização administrativa completa com lançamentos de todos os digitadores."
              }
            >
              {somenteProprios ? "Meus Lançamentos" : "Visão Admin (Todos)"}
            </span>
          </div>

          <button
            onClick={recarregarDados}
            title="Atualizar lista"
            className="p-1.5 hover:bg-sus-900/5 rounded-lg text-sus-900/60 transition-colors"
          >
            <RefreshCw className={`h-4 w-4 ${carregando ? "animate-spin text-teal" : ""}`} />
          </button>
        </div>

        {erroCarregamento && (
          <div className="p-4 bg-red-50 text-red-700 text-xs flex items-center gap-2 border-b border-red-100">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{erroCarregamento}</span>
          </div>
        )}

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="bg-sus-900/5 text-sus-900/70 font-semibold border-b border-sus-900/10">
                <th className="py-3 px-4">Data</th>
                <th className="py-3 px-4">Profissional / CBO</th>
                <th className="py-3 px-4">Unidade / Equipe</th>
                <th className="py-3 px-4">Procedimento SIGTAP</th>
                <th className="py-3 px-3 text-center">Tipo</th>
                <th className="py-3 px-4">Paciente (BPA-I)</th>
                <th className="py-3 px-4">Digitado por</th>
                <th className="py-3 px-3 text-right">Qtd</th>
                {!ocultarValores && (
                  <>
                    <th className="py-3 px-3 text-right">Unitário</th>
                    <th className="py-3 px-4 text-right">Total</th>
                  </>
                )}
                <th className="py-3 px-4 text-center">Ações</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-sus-900/5">
              {producoes.length === 0 ? (
                <tr>
                  <td colSpan={ocultarValores ? 9 : 11} className="py-12 text-center text-sus-900/40">
                    {carregando ? (
                      <div className="flex flex-col items-center gap-2">
                        <RefreshCw className="h-6 w-6 animate-spin text-teal" />
                        <span>Carregando produção ambulatorial…</span>
                      </div>
                    ) : (
                      <div className="space-y-1">
                        <p className="font-medium text-sus-900/60">
                          Nenhum lançamento encontrado para os filtros selecionados.
                        </p>
                        <p className="text-[11px]">
                          Clique em &quot;Novo Lançamento&quot; acima para registrar os atendimentos.
                        </p>
                      </div>
                    )}
                  </td>
                </tr>
              ) : (
                producoes.map((p) => {
                  const ehBpaI = p.instrumento_registro === "BPA-I";
                  return (
                    <tr key={p.id} className="hover:bg-sus-900/5 transition-colors">
                      <td className="py-3 px-4 font-medium text-sus-950 whitespace-nowrap">
                        {formatarDataBr(p.data_atendimento)}
                      </td>
                      <td className="py-3 px-4">
                        <p className="font-semibold text-sus-950">{p.medico_nome}</p>
                        <p className="text-[10px] text-sus-900/60">CBO: {p.cbo_codigo}</p>
                      </td>
                      <td className="py-3 px-4">
                        <p className="text-sus-900">{p.unidade_saude_nome}</p>
                        {p.equipe_nome && (
                          <p className="text-[10px] text-teal font-medium">
                            {p.equipe_nome} {p.equipe_ine ? `(INE ${p.equipe_ine})` : ""}
                          </p>
                        )}
                      </td>
                      <td className="py-3 px-4 max-w-xs">
                        <span className="font-mono text-[11px] font-semibold text-sus-950 bg-sus-900/5 px-1.5 py-0.5 rounded">
                          {p.procedimento_codigo}
                        </span>
                        <p className="text-[11px] text-sus-900/80 truncate mt-0.5" title={p.procedimento_nome}>
                          {p.procedimento_nome}
                        </p>
                      </td>
                      <td className="py-3 px-3 text-center whitespace-nowrap">
                        <span
                          className={`inline-flex px-2 py-0.5 rounded-full text-[10px] font-bold ${
                            ehBpaI
                              ? "bg-teal/15 text-teal"
                              : "bg-indigo-50 text-indigo-700"
                          }`}
                        >
                          {p.instrumento_registro}
                        </span>
                      </td>
                      <td className="py-3 px-4 max-w-xs">
                        {ehBpaI ? (
                          <div>
                            <p className="font-medium text-sus-950 truncate">{p.paciente_nome}</p>
                            <p className="text-[10px] text-sus-900/60">
                              {p.paciente_cpf ? `CPF: ${p.paciente_cpf}` : `CNS: ${p.paciente_cns || "—"}`} • Sexo: {p.paciente_sexo}
                              {p.paciente_idade !== null && ` • ${p.paciente_idade} anos`}
                            </p>
                            {p.cid10 && (
                              <p className="text-[10px] text-sus-900/70 font-semibold">
                                CID: {p.cid10}
                              </p>
                            )}
                          </div>
                        ) : (
                          <span className="text-sus-900/40 text-[11px] italic">
                            Consolidado{p.idade_paciente_informada !== null && p.idade_paciente_informada !== undefined ? ` (${p.idade_paciente_informada} anos)` : " (sem identificação)"}
                          </span>
                        )}
                      </td>
                      <td className="py-3 px-4 text-[11px] text-sus-900/70 whitespace-nowrap">
                        {p.usuario_nome || (p.usuario_id ? `Usuário #${p.usuario_id}` : "—")}
                      </td>
                      <td className="py-3 px-3 text-right font-bold text-sus-950 whitespace-nowrap">
                        {p.quantidade}
                      </td>
                      {!ocultarValores && (
                        <>
                          <td className="py-3 px-3 text-right text-sus-900/70 whitespace-nowrap">
                            {formatarMoeda(p.valor_unitario)}
                          </td>
                          <td className="py-3 px-4 text-right font-bold text-emerald-700 whitespace-nowrap">
                            {formatarMoeda(p.valor_total)}
                          </td>
                        </>
                      )}
                      <td className="py-3 px-4 text-center whitespace-nowrap">
                        <div className="flex items-center justify-center gap-1.5">
                          <button
                            onClick={() => abrirEdicao(p)}
                            title="Editar lançamento"
                            className="p-1 text-sus-900/60 hover:text-teal hover:bg-teal/10 rounded-lg transition-colors"
                          >
                            <Edit3 className="h-4 w-4" />
                          </button>
                          <button
                            onClick={() => setExcluindoId(p.id)}
                            title="Excluir lançamento"
                            className="p-1 text-sus-900/60 hover:text-red-600 hover:bg-red-50 rounded-lg transition-colors"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* MODAL DE NOVO LANÇAMENTO / EDIÇÃO */}
      <Modal
        ref={modalRef}
        aberto={modalAberto}
        onClose={() => setModalAberto(false)}
        titulo={
          <span className="flex items-center gap-2">
            {editandoId ? <Edit3 className="h-4 w-4 text-teal" /> : <Plus className="h-4 w-4 text-teal" />}
            {editandoId ? "Editar Lançamento Ambulatorial" : "Novo Lançamento Ambulatorial"}
          </span>
        }
        descricao={`Competência Ativa: ${formatarCompetenciaVisual(competencia)}`}
        tamanho="full"
        isDirty={Boolean(
          buscaProcTexto ||
            procSelecionado ||
            pacienteId ||
            pacienteNome ||
            pacienteCpf ||
            pacienteCns ||
            cidSelecionado ||
            lotePacientes.length ||
            loteBuscaObj ||
            formQuantidade !== 1 ||
            distribuirEmDias ||
            diasSelecionados.length > 0 ||
            formDataAtendimento !== new Date().toISOString().split("T")[0] ||
            formEquipeId ||
            idadePacienteInformada.trim() ||
            numeroAutorizacao.trim() ||
            servicoCodigo.trim() ||
            classificacaoCodigo.trim() ||
            pacienteRacaCor !== "01" ||
            pacienteEtnia.trim() ||
            pacienteNacionalidade !== "010" ||
            caraterAtendimento !== "01" ||
            pacienteSituacaoRua,
        )}
      >
            {/* Formulário */}
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-sus-900/10 bg-sand/40 px-3.5 py-2.5">
                <div>
                  <p className="text-xs font-bold text-sus-950">Modo de lançamento</p>
                  <p className="text-[11px] text-ink/60">
                    Grupo/coletivo é destinado a procedimentos BPA-C da Tabela SIGTAP.
                  </p>
                </div>
                <div className="inline-flex rounded-xl border border-sus-900/15 bg-white p-0.5">
                  {(([
                    { id: "individual", label: "Individual" },
                    { id: "grupo", label: "Grupo / Coletivo" },
                    ...(editandoId ? [] : [{ id: "lote", label: "Lote de Pacientes" }]),
                  ]) as { id: "individual" | "grupo" | "lote"; label: string }[]).map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => trocarModoLancamento(m.id)}
                      className={`rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                        modoLancamento === m.id
                          ? "bg-sus-900 text-white"
                          : "text-sus-900/65 hover:text-sus-950"
                      }`}
                    >
                      {m.label}
                    </button>
                  ))}
                </div>
              </div>
              {modoLancamento === "grupo" && (
                <div className="space-y-3 rounded-xl border border-teal/30 bg-teal/5 px-3.5 py-3 text-xs text-teal-950">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="font-bold">Grupo de pacientes (BPA-C)</p>
                      <p className="mt-0.5 text-[11px]">
                        Selecione um grupo salvo para lançar o procedimento para todos os participantes.
                        A quantidade do BPA-C é calculada pela quantidade de membros.
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        onClick={iniciarNovoGrupo}
                        className="rounded-lg bg-teal px-2.5 py-1.5 text-[11px] font-bold text-white hover:bg-teal-700"
                      >
                        + Novo grupo
                      </button>
                      {grupoSelecionado && (
                        <>
                          <button
                            type="button"
                            onClick={iniciarEdicaoGrupo}
                            className="rounded-lg border border-teal/40 bg-white px-2.5 py-1.5 text-[11px] font-bold text-teal-950 hover:bg-teal/10"
                          >
                            Editar grupo
                          </button>
                          <button
                            type="button"
                            onClick={excluirGrupoSelecionado}
                            className="rounded-lg border border-red-200 bg-white px-2.5 py-1.5 text-[11px] font-bold text-red-600 hover:bg-red-50"
                          >
                            Excluir
                          </button>
                        </>
                      )}
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_auto]">
                    <select
                      value={grupoSelecionadoId}
                      onChange={(e) => setGrupoSelecionadoId(e.target.value ? Number(e.target.value) : "")}
                      disabled={Boolean(editandoId)}
                      className="w-full rounded-xl border border-teal/30 bg-white px-3 py-2 text-xs font-semibold text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30 disabled:bg-sus-900/5"
                    >
                      <option value="">
                        {gruposProducao.length === 0
                          ? "Nenhum grupo cadastrado — crie o primeiro"
                          : "Selecione um grupo de pacientes…"}
                      </option>
                      {gruposProducao.map((g) => (
                        <option key={g.id} value={g.id}>
                          {g.nome} ({g.total_pacientes} paciente{g.total_pacientes === 1 ? "" : "s"})
                        </option>
                      ))}
                    </select>
                    {!grupoSelecionado && (
                      <span className="self-center rounded-lg bg-white/70 px-2.5 py-2 text-[11px] font-semibold text-ink/60">
                        Sem grupo: usa a quantidade manual
                      </span>
                    )}
                  </div>

                  {grupoSelecionado && (
                    <div className="overflow-hidden rounded-xl border border-teal/20 bg-white">
                      <div className="flex items-center justify-between border-b border-sus-900/10 bg-teal/5 px-3 py-2">
                        <span className="font-bold text-sus-950">
                          {grupoSelecionado.total_pacientes} participante(s)
                        </span>
                        {grupoSelecionado.descricao && (
                          <span className="truncate pl-2 text-[11px] text-ink/60">{grupoSelecionado.descricao}</span>
                        )}
                      </div>
                      <div className="max-h-44 divide-y divide-sus-900/5 overflow-y-auto">
                        {grupoSelecionado.pacientes.map((p) => (
                          <div key={p.paciente_id} className="flex items-center justify-between gap-2 px-3 py-1.5">
                            <span className="truncate text-xs font-semibold text-sus-950">{p.nome}</span>
                            <span className="shrink-0 text-[10px] text-ink/60">
                              {p.idade != null ? `${p.idade} ano(s)` : "idade não informada"}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {gerenciandoGrupo && (
                    <div className="space-y-3 rounded-xl border border-teal/40 bg-white p-3">
                      <div className="flex items-center justify-between">
                        <p className="font-bold text-sus-950">
                          {grupoEditandoId ? "Editar grupo de pacientes" : "Novo grupo de pacientes"}
                        </p>
                        <button
                          type="button"
                          onClick={() => {
                            setGerenciandoGrupo(false);
                            setErroGrupo("");
                          }}
                          className="rounded-lg p-1 text-ink/50 hover:bg-sus-900/5 hover:text-sus-950"
                          title="Fechar"
                        >
                          <X className="h-4 w-4" />
                        </button>
                      </div>
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        <div>
                          <label className="mb-1 block text-[11px] font-semibold text-sus-950">
                            Nome do grupo *
                          </label>
                          <input
                            type="text"
                            value={grupoNome}
                            onChange={(e) => setGrupoNome(e.target.value)}
                            placeholder="Ex.: Grupo de Hipertensos da UBS Centro"
                            maxLength={120}
                            className="w-full rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-xs text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                          />
                        </div>
                        <div>
                          <label className="mb-1 block text-[11px] font-semibold text-sus-950">
                            Descrição (opcional)
                          </label>
                          <input
                            type="text"
                            value={grupoDescricao}
                            onChange={(e) => setGrupoDescricao(e.target.value)}
                            placeholder="Ex.: Atendimento mensal na UBS"
                            maxLength={250}
                            className="w-full rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-xs text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                          />
                        </div>
                      </div>

                      <BuscaPacienteAutocomplete
                        key={grupoBuscaKey}
                        pacienteId={grupoBuscaId}
                        pacienteInicial={grupoBuscaObj}
                        onSelect={adicionarPacienteGrupo}
                        label="Adicionar paciente ao grupo"
                        placeholder="Digite nome, CPF ou CNS e clique no paciente…"
                        obrigatorio={false}
                      />

                      {grupoPacientes.length > 0 ? (
                        <div className="overflow-hidden rounded-xl border border-sus-900/10">
                          <div className="flex items-center justify-between border-b border-sus-900/10 bg-sus-900/5 px-3 py-1.5 text-[11px] font-bold text-sus-950">
                            <span>{grupoPacientes.length} paciente(s) no grupo</span>
                            <button
                              type="button"
                              onClick={() => setGrupoPacientes([])}
                              className="text-red-600 hover:text-red-700"
                            >
                              Limpar lista
                            </button>
                          </div>
                          <div className="max-h-44 divide-y divide-sus-900/5 overflow-y-auto">
                            {grupoPacientes.map((p) => (
                              <div key={p.id} className="flex items-center justify-between gap-2 px-3 py-1.5 text-xs">
                                <span className="truncate font-semibold text-sus-950">{p.nome}</span>
                                <button
                                  type="button"
                                  onClick={() => removerPacienteGrupo(p.id)}
                                  className="rounded p-1 text-ink/50 hover:bg-red-50 hover:text-red-600"
                                  title={`Remover ${p.nome}`}
                                >
                                  <X className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            ))}
                          </div>
                        </div>
                      ) : (
                        <p className="rounded-xl border border-dashed border-sus-900/15 px-3 py-3 text-center text-[11px] text-ink/50">
                          Nenhum paciente adicionado ao grupo ainda.
                        </p>
                      )}

                      {erroGrupo && (
                        <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[11px] text-red-700">
                          {erroGrupo}
                        </p>
                      )}

                      <div className="flex items-center justify-end gap-2">
                        <button
                          type="button"
                          onClick={() => {
                            setGerenciandoGrupo(false);
                            setErroGrupo("");
                          }}
                          className="rounded-lg border border-sus-900/15 bg-white px-3 py-1.5 text-[11px] font-bold text-sus-900 hover:bg-sus-900/5"
                        >
                          Cancelar
                        </button>
                        <button
                          type="button"
                          onClick={salvarGrupo}
                          disabled={salvandoGrupo}
                          className="rounded-lg bg-teal px-3 py-1.5 text-[11px] font-bold text-white hover:bg-teal-700 disabled:opacity-60"
                        >
                          {salvandoGrupo ? "Salvando…" : grupoEditandoId ? "Salvar alterações" : "Criar grupo"}
                        </button>
                      </div>
                    </div>
                  )}

                  {!gerenciandoGrupo && erroGrupo && (
                    <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[11px] text-red-700">
                      {erroGrupo}
                    </p>
                  )}
                </div>
              )}
              {modoLancamento === "lote" && (
                <div className="rounded-xl border border-teal/30 bg-teal/5 px-3.5 py-2.5 text-xs text-teal-950">
                  <p className="font-bold">Lançamento em lote de pacientes ativo</p>
                  <p className="mt-0.5 text-[11px]">
                    O mesmo procedimento BPA-I será gravado para cada paciente adicionado.
                    Todos passam pelas mesmas validações do SIGTAP/SIA e, se um falhar,
                    o lote inteiro é cancelado. A quantidade informada vale para cada paciente.
                  </p>
                </div>
              )}
              {modoLancamento === "lote" && instrumentoSelecionado !== "BPA-I" && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
                  O lote de pacientes exige um procedimento <strong>BPA-I</strong> (individualizado).
                  Selecione um procedimento compatível e confirme o instrumento BPA-I.
                </div>
              )}
              {erroForm && (
                <div className="p-3 bg-red-50 border border-red-200 text-red-800 text-xs rounded-xl flex items-center gap-2">
                  <AlertCircle className="h-4 w-4 shrink-0 text-red-600" />
                  <span>{erroForm}</span>
                </div>
              )}

              {/* Linha 1: Profissional e CBO */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <div className="md:col-span-2">
                  <label className="block text-xs font-semibold text-sus-950 mb-1">
                    Profissional de Saúde Executante *
                  </label>
                  {isProfissionalLogado ? (
                    <div className="flex items-center justify-between rounded-xl border border-teal/30 bg-teal/5 px-3 py-2.5 text-xs font-bold text-sus-950">
                      <span>{profissionalLogadoObj?.nome || user?.nome || "Profissional"}</span>
                      {profissionalLogadoObj?.cbo_codigo && (
                        <span className="rounded bg-teal/15 px-1.5 py-0.5 font-mono text-[10px] text-teal">
                          CBO {profissionalLogadoObj.cbo_codigo}
                        </span>
                      )}
                    </div>
                  ) : (
                    <Combobox
                      value={formMedicoId ? String(formMedicoId) : ""}
                      onChange={(v) => setFormMedicoId(v ? Number(v) : "")}
                      options={opcoesMedicoForm}
                      placeholder="Selecione ou pesquise o profissional…"
                      searchPlaceholder="Buscar por nome, CRM, CBO ou especialidade…"
                      emptyText="Nenhum profissional encontrado"
                      showAll={false}
                      inputClassName="h-[38px] py-2 text-xs border-sus-900/20"
                    />
                  )}
                </div>

                <div>
                  <label className="block text-xs font-semibold text-sus-950 mb-1">
                    CBO Executante *
                  </label>
                  <Combobox
                    value={formCbo}
                    onChange={(v) => setFormCbo(v)}
                    options={opcoesCboForm}
                    placeholder={carregandoCbos ? "Carregando ocupações CBO…" : "Selecione ou pesquise a ocupação…"}
                    searchPlaceholder="Buscar CBO por código ou ocupação…"
                    emptyText="Nenhum CBO encontrado"
                    showAll={false}
                    disabled={carregandoCbos && opcoesCboForm.length === 0}
                    inputClassName="h-[38px] py-2 text-xs border-sus-900/20"
                  />
                </div>
              </div>

              {/* Linha 2: Unidade de Saúde e Equipe (INE) */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-sus-950 mb-1">
                    Unidade de Saúde (CNES) *
                  </label>
                  <Combobox
                    value={formUnidadeId ? String(formUnidadeId) : ""}
                    onChange={(v) => setFormUnidadeId(v ? Number(v) : "")}
                    options={opcoesUnidadeForm}
                    placeholder="Selecione ou pesquise a unidade…"
                    searchPlaceholder="Buscar por nome ou CNES…"
                    emptyText="Nenhuma unidade encontrada"
                    showAll={false}
                    inputClassName="h-[38px] py-2 text-xs border-sus-900/20"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-sus-950 mb-1">
                    Equipe de Saúde (INE Opcional)
                  </label>
                  <Combobox
                    value={formEquipeId ? String(formEquipeId) : ""}
                    onChange={(v) => setFormEquipeId(v ? Number(v) : "")}
                    options={opcoesEquipeForm}
                    placeholder="Sem vínculo de equipe (UBS Geral)"
                    searchPlaceholder="Buscar por nome da equipe ou INE…"
                    emptyText="Nenhuma equipe encontrada para a unidade"
                    showAll={true}
                    allLabel="Sem vínculo de equipe (UBS Geral)"
                    inputClassName="h-[38px] py-2 text-xs border-sus-900/20"
                  />
                </div>
              </div>

              {/* Linha 3: Procedimento SIGTAP Autocomplete */}
              <div ref={procContainerRef} className="relative">
                <label className="block text-xs font-semibold text-sus-950 mb-1">
                  Procedimento do SIGTAP (Tabela Unificada) *
                </label>
                <div className="relative">
                  <Search className="absolute left-3 top-3 h-4 w-4 text-sus-900/40" />
                  <input
                    type="text"
                    value={buscaProcTexto}
                    onChange={(e) => {
                      setBuscaProcTexto(e.target.value);
                      if (procSelecionado && e.target.value !== `${procSelecionado.codigo} - ${procSelecionado.descricao}`) {
                        setProcSelecionado(null);
                      }
                    }}
                    onFocus={() => {
                      if (sugestoesProc.length > 0) setDropdownProcAberto(true);
                    }}
                    placeholder="Digite o código (com ou sem o zero inicial) ou nome do procedimento…"
                    className="w-full text-xs rounded-xl border border-sus-900/20 bg-white pl-9 pr-8 py-2.5 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                    required
                  />
                  {buscandoProc && (
                    <RefreshCw className="absolute right-3 top-3 h-4 w-4 animate-spin text-teal" />
                  )}
                </div>
                {erroBuscaProc && (
                  <p className="mt-1 text-[11px] font-semibold text-red-600">{erroBuscaProc}</p>
                )}

                {/* Dropdown de sugestões do SIGTAP */}
                {dropdownProcAberto && sugestoesProc.length > 0 && (
                  <div className="absolute z-20 left-0 right-0 mt-1 max-h-60 overflow-y-auto bg-white rounded-xl shadow-lg border border-sus-900/10 divide-y divide-sus-900/5">
                    {sugestoesProc.map((item) => {
                      const listaInstrItem = (item.instrumentos_permitidos || item.instrumento || "BPA-C")
                        .split(",")
                        .map((s) => s.trim().toUpperCase())
                        .filter((s) => s === "BPA-C" || s === "BPA-I");
                      return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => {
                          setProcSelecionado(item);
                          setBuscaProcTexto(`${item.codigo} - ${item.descricao}`);
                          const padrao = (item.instrumento || "BPA-C").toUpperCase();
                          setInstrumentoSelecionado(
                            instrumentoDoModo(item, modoLancamento, padrao),
                          );
                          if (item.servicos_permitidos && item.servicos_permitidos.length === 1) {
                            setServicoCodigo(item.servicos_permitidos[0].servico_codigo);
                            setClassificacaoCodigo(item.servicos_permitidos[0].classificacao_codigo);
                          }
                          setDropdownProcAberto(false);
                        }}
                        className="w-full text-left p-3 hover:bg-sus-900/5 transition-colors flex items-start justify-between gap-3 text-xs"
                      >
                        <div>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono font-bold text-sus-950">{item.codigo}</span>
                            <span
                              className={`px-1.5 py-0.2 rounded text-[10px] font-bold ${
                                item.instrumento === "BPA-I"
                                  ? "bg-teal/15 text-teal"
                                  : "bg-indigo-50 text-indigo-700"
                              }`}
                            >
                              {listaInstrItem.length > 1
                                ? listaInstrItem.join(" / ")
                                : item.instrumento}
                            </span>
                            {item.exige_cpf && (
                              <span className="px-1.5 py-0.2 rounded text-[10px] font-semibold bg-rose-50 text-rose-700">
                                Exige CPF
                              </span>
                            )}
                            {item.exige_cid && (
                              <span className="px-1.5 py-0.2 rounded text-[10px] font-semibold bg-purple-50 text-purple-700">
                                Exige CID
                              </span>
                            )}
                            {item.exige_idade_bpa && (
                              <span className="px-1.5 py-0.2 rounded text-[10px] font-semibold bg-amber-50 text-amber-800">
                                Exige Idade
                              </span>
                            )}
                          </div>
                          <p className="text-sus-900 mt-0.5">{item.descricao}</p>
                        </div>
                        <div className="text-right whitespace-nowrap shrink-0">
                          {!ocultarValores && (
                            <p className="font-bold text-emerald-700">{formatarMoeda(item.valor_total)}</p>
                          )}
                          <p className="text-[10px] text-sus-900/50">{item.pontos} pts</p>
                        </div>
                      </button>
                    );
                    })}
                  </div>
                )}

                {/* Card de Detalhes do Procedimento Selecionado */}
                {procSelecionado && (() => {
                  const instrPermitidosProc = (procSelecionado.instrumentos_permitidos || procSelecionado.instrumento || "BPA-C")
                    .split(",")
                    .map((s) => s.trim().toUpperCase())
                    .filter((s) => s === "BPA-C" || s === "BPA-I");
                  return (
                  <div className="mt-2 p-3 bg-sus-900/5 rounded-xl border border-sus-900/10 space-y-2 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-sus-950">Instrumento:</span>
                        {instrPermitidosProc.length > 1 ? (
                          <div className="inline-flex rounded-lg bg-white p-0.5 border border-sus-900/15">
                            {instrPermitidosProc.map((inst) => (
                              <button
                                key={inst}
                                type="button"
                                onClick={() => setInstrumentoSelecionado(inst)}
                                className={`px-2.5 py-0.5 rounded-md text-[11px] font-bold transition-colors ${
                                  instrumentoSelecionado === inst
                                    ? inst === "BPA-I"
                                      ? "bg-teal text-white"
                                      : "bg-indigo-600 text-white"
                                    : "text-sus-900/70 hover:bg-sus-900/5"
                                }`}
                              >
                                {inst}
                              </button>
                            ))}
                          </div>
                        ) : (
                          <span
                            className={`px-2 py-0.5 rounded-full font-bold ${
                              instrumentoSelecionado === "BPA-I"
                                ? "bg-teal text-white"
                                : "bg-indigo-600 text-white"
                            }`}
                          >
                            {instrumentoSelecionado}
                          </span>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-4 text-sus-900/80">
                        {!ocultarValores && (
                          <span>
                            Valor SUS: <strong className="text-emerald-700">{formatarMoeda(procSelecionado.valor_total)}</strong>
                          </span>
                        )}
                        <span>
                          Sexo: <strong>{procSelecionado.sexo === "I" ? "Ambos" : procSelecionado.sexo}</strong>
                        </span>
                        {(faixaIdadeMin > 0 || faixaIdadeMax > 0) && (
                          <span>
                            Faixa etária:{" "}
                            <strong>
                              {faixaIdadeMin > 0 && faixaIdadeMax > 0
                                ? `${faixaIdadeMin} a ${faixaIdadeMax} anos`
                                : faixaIdadeMin > 0
                                  ? `a partir de ${faixaIdadeMin} anos`
                                  : `até ${faixaIdadeMax} anos`}
                            </strong>
                          </span>
                        )}
                      </div>
                    </div>

                    {(procSelecionado.exige_cpf ||
                      procSelecionado.exige_cns ||
                      procSelecionado.exige_cid ||
                      procSelecionado.exige_idade_bpa ||
                      procSelecionado.exige_servico) && (
                      <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-sus-900/10">
                        <span className="text-[11px] font-semibold text-sus-900/70">Exigências BPA/SIGTAP:</span>
                        {procSelecionado.exige_idade_bpa && instrumentoSelecionado !== "BPA-I" && (
                          <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 text-[10px] font-bold">
                            Idade obrigatória no BPA-C
                          </span>
                        )}
                        {procSelecionado.exige_cpf && (
                          <span className="px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 text-[10px] font-bold">
                            CPF do paciente obrigatório
                          </span>
                        )}
                        {procSelecionado.exige_cns && (
                          <span className="px-2 py-0.5 rounded-full bg-sky-100 text-sky-800 text-[10px] font-bold">
                            CNS obrigatório
                          </span>
                        )}
                        {procSelecionado.exige_cid && (
                          <span className="px-2 py-0.5 rounded-full bg-purple-100 text-purple-800 text-[10px] font-bold">
                            CID-10 compatível obrigatório
                          </span>
                        )}
                        {procSelecionado.exige_servico && (
                          <span className="px-2 py-0.5 rounded-full bg-indigo-100 text-indigo-800 text-[10px] font-bold">
                            Serviço / Classificação obrigatório
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                );
                })()}
              </div>

              {/* Linha 4: Data Atendimento e Quantidade */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-sus-950 mb-1">
                    Data do Atendimento *
                  </label>
                  <input
                    type="date"
                    value={formDataAtendimento}
                    onChange={(e) => setFormDataAtendimento(e.target.value)}
                    className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2.5 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                    required
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-sus-950 mb-1">
                    {modoLancamento === "grupo" && grupoSelecionadoId
                      ? "Participantes do grupo (calculado automaticamente)"
                      : modoLancamento === "grupo"
                        ? "Quantidade de participantes / atendimentos do grupo *"
                        : modoLancamento === "lote"
                          ? "Quantidade por paciente *"
                          : "Quantidade de Procedimentos *"}
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="number"
                      min={1}
                      max={procSelecionado?.qtd_maxima ? procSelecionado.qtd_maxima : 9999}
                      value={
                        modoLancamento === "grupo" && grupoSelecionado
                          ? grupoSelecionado.total_pacientes
                          : formQuantidade
                      }
                      disabled={modoLancamento === "grupo" && Boolean(grupoSelecionado)}
                      onChange={(e) => setFormQuantidade(Math.max(1, parseInt(e.target.value, 10) || 1))}
                      className="w-full text-xs font-bold rounded-xl border border-sus-900/20 bg-white px-3 py-2.5 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30 disabled:bg-sus-900/5"
                      required
                    />
                    {!(modoLancamento === "grupo" && grupoSelecionado) && (
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => setFormQuantidade((q) => q + 1)}
                          className="px-2.5 py-2 bg-sus-900/5 hover:bg-sus-900/10 rounded-lg text-xs font-bold text-sus-900"
                        >
                          +1
                        </button>
                        <button
                          type="button"
                          onClick={() => setFormQuantidade((q) => q + 5)}
                          className="px-2.5 py-2 bg-sus-900/5 hover:bg-sus-900/10 rounded-lg text-xs font-bold text-sus-900"
                        >
                          +5
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Distribuição dos atendimentos em dias diferentes (calendário) */}
              {mostrarCalendarioAtendimentos && (
                <div className="rounded-2xl border border-teal/30 bg-teal/5 px-3.5 py-3 space-y-3">
                  <label className="flex items-start gap-2 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={distribuirEmDias}
                      onChange={(e) => setDistribuirEmDias(e.target.checked)}
                      className="mt-0.5 rounded border-sus-900/20 text-teal"
                    />
                    <span>
                      <span className="block text-xs font-bold text-sus-950">
                        Distribuir os atendimentos em dias diferentes
                      </span>
                      <span className="block text-[11px] text-ink/70">
                        Com {totalAtendimentosCalendario} atendimento(s),
                        marque {totalAtendimentosCalendario} dia(s) no calendário — cada dia vira um
                        lançamento de 1 atendimento, em vez de todos ficarem em um dia só.
                        {modoLancamento === "lote"
                          ? " Os mesmos dias valem para cada paciente do lote."
                          : ""}
                      </span>
                    </span>
                  </label>

                  {distribuirEmDias && (
                    <div className="grid grid-cols-1 lg:grid-cols-[300px_1fr] gap-4">
                      {/* Calendário de seleção múltipla */}
                      <div className="rounded-xl border border-teal/20 bg-white p-3">
                        <div className="flex items-center justify-between mb-2">
                          <button
                            type="button"
                            onClick={() => navegarMesCalendario(-1)}
                            className="rounded-lg p-1.5 text-sus-900/70 hover:bg-sus-900/5"
                            title="Mês anterior"
                          >
                            <ChevronLeft className="h-4 w-4" />
                          </button>
                          <span className="text-xs font-bold text-sus-950">
                            {MESES_CALENDARIO[mesCalendario - 1]} {anoCalendario}
                          </span>
                          <button
                            type="button"
                            onClick={() => navegarMesCalendario(1)}
                            className="rounded-lg p-1.5 text-sus-900/70 hover:bg-sus-900/5"
                            title="Próximo mês"
                          >
                            <ChevronRight className="h-4 w-4" />
                          </button>
                        </div>
                        <div className="grid grid-cols-7 gap-1 text-center text-[10px] font-bold text-sus-900/50 mb-1">
                          {["D", "S", "T", "Q", "Q", "S", "S"].map((d, i) => (
                            <span key={i}>{d}</span>
                          ))}
                        </div>
                        <div className="grid grid-cols-7 gap-1">
                          {celulasCalendario.map((iso, i) => {
                            if (!iso) return <span key={`v-${i}`} />;
                            const selecionado = diasSelecionados.includes(iso);
                            const limiteAtingido =
                              !selecionado &&
                              diasSelecionados.length >= totalAtendimentosCalendario;
                            return (
                              <button
                                key={iso}
                                type="button"
                                aria-pressed={selecionado}
                                title={
                                  selecionado
                                    ? `${formatarDataBr(iso)} — clique para desmarcar`
                                    : limiteAtingido
                                      ? `Limite de ${totalAtendimentosCalendario} dia(s) atingido — desmarque um dia para trocar`
                                      : formatarDataBr(iso)
                                }
                                onClick={() => alternarDiaCalendario(iso)}
                                className={`h-9 rounded-lg text-xs transition-colors ${
                                  selecionado
                                    ? "bg-teal text-white font-bold shadow-xs"
                                    : limiteAtingido
                                      ? "text-sus-900/35 cursor-not-allowed"
                                      : "text-sus-950 hover:bg-teal/10 font-medium"
                                } ${iso === hojeIso && !selecionado ? "ring-1 ring-teal/50" : ""}`}
                              >
                                {Number(iso.slice(8, 10))}
                              </button>
                            );
                          })}
                        </div>
                        <div className="flex items-center justify-between mt-2.5 pt-2 border-t border-sus-900/10">
                          <span className="text-[11px] font-semibold text-sus-900/70">
                            {diasSelecionados.length} de {totalAtendimentosCalendario} dia(s)
                          </span>
                          {diasSelecionados.length > 0 && (
                            <button
                              type="button"
                              onClick={() => setDiasSelecionados([])}
                              className="text-[11px] font-bold text-red-600 hover:text-red-700"
                            >
                              Limpar dias
                            </button>
                          )}
                        </div>
                        <div className="h-1.5 rounded-full bg-sus-900/10 overflow-hidden mt-1.5">
                          <div
                            className="h-full bg-teal transition-all"
                            style={{
                              width: `${Math.min(
                                100,
                                (diasSelecionados.length / Math.max(1, totalAtendimentosCalendario)) * 100
                              )}%`,
                            }}
                          />
                        </div>
                      </div>

                      {/* Dias marcados, um por atendimento */}
                      <div className="rounded-xl border border-teal/20 bg-white p-3">
                        <p className="text-[11px] font-bold text-sus-950 uppercase tracking-wide flex items-center gap-1.5">
                          <Calendar className="h-3.5 w-3.5 text-teal" />
                          Dias em que os atendimentos foram feitos
                        </p>
                        {diasParaGravar.length === 0 ? (
                          <p className="mt-2 text-[11px] text-ink/60">
                            Nenhum dia marcado ainda. Clique nos dias do calendário ao lado —
                            você poderá marcar até {totalAtendimentosCalendario} dia(s).
                          </p>
                        ) : (
                          <ol className="mt-2 space-y-1.5">
                            {diasParaGravar.map((iso, idx) => (
                              <li
                                key={iso}
                                className="flex items-center justify-between gap-2 rounded-lg bg-teal/5 px-2.5 py-1.5 text-xs"
                              >
                                <span className="font-medium text-sus-950">
                                  {idx + 1}º atendimento —{" "}
                                  {new Date(`${iso}T12:00:00`).toLocaleDateString("pt-BR", {
                                    weekday: "short",
                                  })}
                                  , {formatarDataBr(iso)}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => alternarDiaCalendario(iso)}
                                  className="rounded p-1 text-ink/50 hover:bg-red-50 hover:text-red-600"
                                  title={`Desmarcar ${formatarDataBr(iso)}`}
                                >
                                  <X className="h-3.5 w-3.5" />
                                </button>
                              </li>
                            ))}
                          </ol>
                        )}
                        {diasParaGravar.length < totalAtendimentosCalendario ? (
                          <p className="mt-2 text-[11px] font-semibold text-amber-700">
                            Faltam {totalAtendimentosCalendario - diasParaGravar.length} dia(s)
                            para completar os {totalAtendimentosCalendario} atendimento(s).
                          </p>
                        ) : (
                          <p className="mt-2 text-[11px] font-semibold text-emerald-700">
                            Pronto: serão gravados {totalAtendimentosCalendario} lançamento(s),
                            um em cada dia marcado
                            {modoLancamento === "lote"
                              ? `, para cada um dos ${lotePacientes.length} paciente(s) do lote`
                              : ""}
                            .
                          </p>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* BLOCO CONDICIONAL BPA-C COM EXIGÊNCIA DE IDADE */}
              {procSelecionado &&
                instrumentoSelecionado !== "BPA-I" &&
                (modoLancamento === "grupo" && grupoSelecionado ? (
                  <div className="rounded-2xl border border-indigo-200 bg-indigo-50/70 p-3.5 text-xs text-indigo-900">
                    <p className="font-bold">Idade no BPA-C calculada por participante</p>
                    <p className="mt-0.5 text-[11px] text-indigo-800/80">
                      A idade de cada membro do grupo é apurada a partir da data de nascimento
                      no momento do lançamento. Não é necessário informar uma idade única.
                    </p>
                  </div>
                ) : null)}
              {procSelecionado &&
                instrumentoSelecionado !== "BPA-I" &&
                !(modoLancamento === "grupo" && grupoSelecionado) &&
                (procSelecionado.exige_idade_bpa || idadePacienteInformada !== "") && (
                <div className="p-3.5 bg-indigo-50/70 border border-indigo-200 rounded-2xl grid grid-cols-1 sm:grid-cols-2 gap-3 items-center">
                  <div>
                    <p className="text-xs font-bold text-indigo-900">
                      Faixa Etária no BPA Consolidado (BPA-C) {procSelecionado.exige_idade_bpa ? "*" : ""}
                    </p>
                    <p className="text-[11px] text-indigo-800/80">
                      Este procedimento SIGTAP exige a idade em anos no registro 02 do BPA-C.
                    </p>
                  </div>
                  <div>
                    <input
                      type="number"
                      min={0}
                      max={130}
                      value={idadePacienteInformada}
                      onChange={(e) => setIdadePacienteInformada(e.target.value)}
                      placeholder="Idade em anos (0 a 130)"
                      required={Boolean(procSelecionado.exige_idade_bpa)}
                      className="w-full text-xs font-bold rounded-xl border border-indigo-200 bg-white px-3 py-2 text-sus-950 focus:outline-none focus:ring-2 focus:ring-indigo-300"
                    />
                  </div>
                </div>
              )}

              {/* BLOCO CONDICIONAL BPA-I (INDIVIDUALIZADO) */}
              {procSelecionado && instrumentoSelecionado === "BPA-I" && (
                <div className="p-4 bg-teal/5 border border-teal/20 rounded-2xl space-y-3.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-teal font-bold text-xs uppercase tracking-wide">
                      <Users className="h-4 w-4" />
                      <span>{modoLancamento === "lote" ? "Pacientes do Lote (BPA-I)" : "Identificação Obrigatória do Paciente (BPA-I)"}</span>
                    </div>
                    <label className="flex items-center gap-1.5 text-xs font-semibold text-sus-900 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={pacienteSituacaoRua}
                        onChange={(e) => setPacienteSituacaoRua(e.target.checked)}
                        className="rounded border-sus-900/20 text-teal"
                      />
                      <span>População em Situação de Rua</span>
                    </label>
                  </div>

                  {modoLancamento === "lote" ? (
                    <div className="space-y-3">
                      <BuscaPacienteAutocomplete
                        key={loteBuscaKey}
                        pacienteId={loteBuscaId}
                        pacienteInicial={loteBuscaObj}
                        onSelect={adicionarPacienteLote}
                        label="Adicionar paciente ao lote"
                        placeholder="Digite nome, CPF ou CNS e clique no paciente para adicionar…"
                        obrigatorio={false}
                      />
                      <p className="text-[11px] text-ink/60">
                        Selecione quantos pacientes precisar. O mesmo procedimento, data, unidade,
                        CBO, CID e serviço serão aplicados a todos.
                      </p>
                      {lotePacientes.length > 0 ? (
                        <div className="overflow-hidden rounded-xl border border-teal/20 bg-white">
                          <div className="flex items-center justify-between border-b border-sus-900/10 bg-teal/5 px-3 py-2 text-xs">
                            <span className="font-bold text-sus-950">
                              {lotePacientes.length} paciente(s) no lote
                            </span>
                            <button
                              type="button"
                              onClick={() => setLotePacientes([])}
                              className="font-semibold text-red-600 hover:text-red-700"
                            >
                              Limpar lista
                            </button>
                          </div>
                          <div className="max-h-56 divide-y divide-sus-900/5 overflow-y-auto">
                            {lotePacientes.map((p) => {
                              const cpf = (p.cpf || "").replace(/\D/g, "");
                              const cns = (p.cns || "").replace(/\D/g, "");
                              const sexo = (p.sexo || "").toUpperCase().startsWith("F") ? "F" : p.sexo || "—";
                              return (
                                <div key={p.id} className="flex items-center justify-between gap-3 px-3 py-2 text-xs">
                                  <div className="min-w-0">
                                    <p className="truncate font-bold text-sus-950">{p.nome}</p>
                                    <p className="text-[10px] text-ink/60">
                                      {cpf ? `CPF ${cpf}` : cns ? `CNS ${cns}` : "Sem CPF/CNS"}
                                      {p.nascimento ? ` · Nasc. ${p.nascimento.split("-").reverse().join("/")}` : ""}
                                      {` · Sexo ${sexo}`}
                                    </p>
                                  </div>
                                  <button
                                    type="button"
                                    onClick={() => removerPacienteLote(p.id)}
                                    className="rounded-lg p-1.5 text-ink/50 hover:bg-red-50 hover:text-red-600"
                                    title={`Remover ${p.nome}`}
                                  >
                                    <X className="h-4 w-4" />
                                  </button>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      ) : (
                        <p className="rounded-xl border border-dashed border-sus-900/15 bg-white/60 px-3 py-4 text-center text-xs text-ink/50">
                          Nenhum paciente adicionado ao lote ainda.
                        </p>
                      )}
                    </div>
                  ) : (
                    <>
                  {/* Busca Paciente Unificada do PEC */}
                  <BuscaPacienteAutocomplete
                    pacienteId={pacienteId}
                    pacienteInicial={pacienteObj}
                    onSelect={handleSelectPaciente}
                    label="Selecionar Paciente Cadastrado *"
                    placeholder="Digite nome, CPF ou CNS do paciente…"
                    obrigatorio={true}
                  />

                  {/* Dados Documentais, Sexo e Nascimento */}
                  <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
                    <div>
                      <div className="flex items-center justify-between mb-1">
                        <label className="text-xs font-semibold text-sus-950">
                          CPF {procSelecionado.exige_cpf && !pacienteSemCpf ? "*" : ""}
                        </label>
                        <label className="flex items-center gap-1 text-[10px] font-semibold text-sus-900/75 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={pacienteSemCpf}
                            onChange={(e) => {
                              setPacienteSemCpf(e.target.checked);
                              if (e.target.checked) setPacienteCpf("");
                            }}
                            className="rounded border-sus-900/20 text-teal"
                          />
                          Sem CPF
                        </label>
                      </div>
                      <input
                        type="text"
                        value={pacienteCpf}
                        disabled={pacienteSemCpf}
                        onChange={(e) => setPacienteCpf(e.target.value)}
                        placeholder={pacienteSemCpf ? "Sem CPF (usar CNS)" : "11 dígitos"}
                        maxLength={14}
                        className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950 disabled:bg-sus-900/5 focus:outline-none focus:ring-2 focus:ring-teal/30"
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-semibold text-sus-950 mb-1">
                        CNS (15 dígitos) {pacienteSemCpf || procSelecionado.exige_cns ? "*" : ""}
                      </label>
                      <input
                        type="text"
                        value={pacienteCns}
                        onChange={(e) => setPacienteCns(e.target.value)}
                        placeholder="Cartão Nacional de Saúde"
                        maxLength={15}
                        className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-semibold text-sus-950 mb-1">
                        Sexo *
                      </label>
                      <select
                        value={pacienteSexo}
                        onChange={(e) => setPacienteSexo(e.target.value)}
                        className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                      >
                        <option value="M">M - Masculino</option>
                        <option value="F">F - Feminino</option>
                      </select>
                    </div>

                    <div>
                      <label className="block text-xs font-semibold text-sus-950 mb-1">
                        Data de Nascimento *
                      </label>
                      <input
                        type="date"
                        value={pacienteNasc}
                        onChange={(e) => setPacienteNasc(e.target.value)}
                        className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                        required
                      />
                    </div>
                  </div>

                    </>
                  )}

                  {/* Raça/Cor, Etnia, Nacionalidade e Caráter de Atendimento */}
                  <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-sus-950 mb-1">
                        Raça / Cor *
                      </label>
                      <select
                        value={pacienteRacaCor}
                        onChange={(e) => setPacienteRacaCor(e.target.value)}
                        className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                      >
                        <option value="01">01 - Branca</option>
                        <option value="02">02 - Preta</option>
                        <option value="03">03 - Parda</option>
                        <option value="04">04 - Amarela</option>
                        <option value="05">05 - Indígena</option>
                        <option value="99">99 - Sem informação</option>
                      </select>
                    </div>

                    {pacienteRacaCor === "05" && (
                      <div>
                        <label className="block text-xs font-semibold text-sus-950 mb-1">
                          Etnia Indígena *
                        </label>
                        <input
                          type="text"
                          value={pacienteEtnia}
                          onChange={(e) => setPacienteEtnia(e.target.value)}
                          placeholder="Código IBGE 4 dígitos"
                          maxLength={4}
                          className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                          required
                        />
                      </div>
                    )}

                    <div>
                      <label className="block text-xs font-semibold text-sus-950 mb-1">
                        Nacionalidade
                      </label>
                      <input
                        type="text"
                        value={pacienteNacionalidade}
                        onChange={(e) => setPacienteNacionalidade(e.target.value)}
                        placeholder="010 = Brasil"
                        maxLength={3}
                        className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                      />
                    </div>

                    <div className={pacienteRacaCor === "05" ? "" : "sm:col-span-2"}>
                      <label className="block text-xs font-semibold text-sus-950 mb-1">
                        Caráter do Atendimento *
                      </label>
                      <select
                        value={caraterAtendimento}
                        onChange={(e) => setCaraterAtendimento(e.target.value)}
                        className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                      >
                        <option value="01">01 - Eletivo</option>
                        <option value="02">02 - Urgência</option>
                        <option value="03">03 - Acidente no local de trabalho</option>
                        <option value="04">04 - Acidente no trajeto para o trabalho</option>
                        <option value="05">05 - Outros tipos de acidente de trânsito</option>
                        <option value="06">06 - Outros tipos de lesões e envenenamentos</option>
                      </select>
                    </div>
                  </div>

                  {/* Alerta de Incompatibilidade Visual */}
                  {avisoCompatibilidade && (
                    <div className="p-3 bg-amber-50 border border-amber-200 text-amber-800 text-xs rounded-xl flex items-start gap-2">
                      <AlertCircle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                      <div>
                        <p className="font-bold">Atenção às regras do SIGTAP:</p>
                        {avisoCompatibilidade.map((a, i) => (
                          <p key={i}>• {a}</p>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* CID-10 e Autorização */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                    <div ref={cidContainerRef} className="relative">
                      <label className="block text-xs font-semibold text-sus-950 mb-1">
                        CID-10 Principal {procSelecionado.exige_cid ? "*" : ""}
                      </label>
                      <input
                        type="text"
                        value={buscaCidTexto}
                        onChange={(e) => {
                          setBuscaCidTexto(e.target.value);
                          setCidSelecionado(e.target.value.toUpperCase());
                        }}
                        onFocus={() => {
                          if (sugestoesCid.length > 0) setDropdownCidAberto(true);
                        }}
                        placeholder={
                          procSelecionado.exige_cid
                            ? "Obrigatório — buscar CID compatível…"
                            : "Buscar por código ou diagnóstico…"
                        }
                        required={Boolean(procSelecionado.exige_cid)}
                        className="w-full text-xs rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950 uppercase focus:outline-none focus:ring-2 focus:ring-teal/30"
                      />

                      {dropdownCidAberto && sugestoesCid.length > 0 && (
                        <div className="absolute z-20 left-0 right-0 mt-1 max-h-48 overflow-y-auto bg-white rounded-xl shadow-lg border border-sus-900/10 divide-y divide-sus-900/5">
                          {sugestoesCid.map((c) => (
                            <button
                              key={c.codigo}
                              type="button"
                              onClick={() => {
                                setCidSelecionado(c.codigo);
                                setBuscaCidTexto(`${c.codigo} - ${c.descricao}`);
                                setDropdownCidAberto(false);
                              }}
                              className="w-full text-left p-2.5 hover:bg-sus-900/5 text-xs transition-colors flex items-center justify-between"
                            >
                              <span className="font-mono font-bold text-sus-950">{c.codigo}</span>
                              <span className="text-sus-900/80 truncate ml-2 text-right">
                                {c.descricao}
                              </span>
                            </button>
                          ))}
                        </div>
                      )}
                    </div>

                    <div>
                      <label className="block text-xs font-semibold text-sus-950 mb-1">
                        Nº Autorização (APAC / APAC-SIA)
                      </label>
                      <input
                        type="text"
                        value={numeroAutorizacao}
                        onChange={(e) => setNumeroAutorizacao(e.target.value)}
                        placeholder="Opcional (13 dígitos)"
                        maxLength={20}
                        className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                      />
                    </div>
                  </div>

                  {/* Serviço / Classificação CNES */}
                  {(procSelecionado.exige_servico ||
                    (procSelecionado.servicos_permitidos && procSelecionado.servicos_permitidos.length > 0) ||
                    servicoCodigo) && (
                    <div className="pt-1">
                      <label className="block text-xs font-semibold text-sus-950 mb-1">
                        Serviço / Classificação (CNES/SIGTAP) {procSelecionado.exige_servico ? "*" : ""}
                      </label>
                      {procSelecionado.servicos_permitidos && procSelecionado.servicos_permitidos.length > 0 ? (
                        <select
                          value={servicoCodigo && classificacaoCodigo ? `${servicoCodigo}-${classificacaoCodigo}` : ""}
                          onChange={(e) => {
                            const [srv, cls] = e.target.value.split("-");
                            setServicoCodigo(srv || "");
                            setClassificacaoCodigo(cls || "");
                          }}
                          required={Boolean(procSelecionado.exige_servico)}
                          className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950 focus:outline-none focus:ring-2 focus:ring-teal/30"
                        >
                          <option value="">Selecione o Serviço e Classificação…</option>
                          {procSelecionado.servicos_permitidos.map((sc) => (
                            <option
                              key={`${sc.servico_codigo}-${sc.classificacao_codigo}`}
                              value={`${sc.servico_codigo}-${sc.classificacao_codigo}`}
                            >
                              {sc.servico_codigo}/{sc.classificacao_codigo} — {sc.servico_nome || "Serviço"}{" "}
                              {sc.classificacao_nome ? `(${sc.classificacao_nome})` : ""}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <div className="grid grid-cols-2 gap-3">
                          <input
                            type="text"
                            value={servicoCodigo}
                            onChange={(e) => setServicoCodigo(e.target.value)}
                            placeholder="Cód. Serviço (3 dígitos)"
                            maxLength={4}
                            required={Boolean(procSelecionado.exige_servico)}
                            className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950"
                          />
                          <input
                            type="text"
                            value={classificacaoCodigo}
                            onChange={(e) => setClassificacaoCodigo(e.target.value)}
                            placeholder="Cód. Classificação (3 dígitos)"
                            maxLength={4}
                            required={Boolean(procSelecionado.exige_servico)}
                            className="w-full text-xs font-medium rounded-xl border border-sus-900/20 bg-white px-3 py-2 text-sus-950"
                          />
                        </div>
                      )}
                    </div>
                  )}

                  {/* Endereço e Contato para BPA-I (apenas lançamento individual) */}
                  {modoLancamento !== "lote" && (
                  <div className="pt-1 border-t border-teal/15 space-y-2.5">
                    <p className="text-[11px] font-bold text-sus-900/75 uppercase tracking-wide">
                      Endereço e Contato do Paciente (Layout BPA-I)
                    </p>
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                      <input
                        type="text"
                        value={pacienteCep}
                        onChange={(e) => setPacienteCep(e.target.value)}
                        placeholder="CEP (8 dígitos)"
                        maxLength={9}
                        className="w-full text-xs rounded-xl border border-sus-900/20 bg-white px-3 py-1.5 text-sus-950"
                      />
                      <input
                        type="text"
                        value={pacienteMunicipioIbge}
                        onChange={(e) => setPacienteMunicipioIbge(e.target.value)}
                        placeholder="Cód. IBGE Município (6 dígitos)"
                        maxLength={7}
                        className="w-full text-xs rounded-xl border border-sus-900/20 bg-white px-3 py-1.5 text-sus-950"
                      />
                      <input
                        type="text"
                        value={pacienteTelefone}
                        onChange={(e) => setPacienteTelefone(e.target.value)}
                        placeholder="Telefone com DDD"
                        maxLength={15}
                        className="w-full text-xs rounded-xl border border-sus-900/20 bg-white px-3 py-1.5 text-sus-950"
                      />
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-6 gap-2.5">
                      <input
                        type="text"
                        value={pacienteLogradouro}
                        onChange={(e) => setPacienteLogradouro(e.target.value)}
                        placeholder="Logradouro / Rua"
                        maxLength={80}
                        className="sm:col-span-3 w-full text-xs rounded-xl border border-sus-900/20 bg-white px-3 py-1.5 text-sus-950"
                      />
                      <input
                        type="text"
                        value={pacienteNumero}
                        onChange={(e) => setPacienteNumero(e.target.value)}
                        placeholder="Nº"
                        maxLength={10}
                        className="sm:col-span-1 w-full text-xs rounded-xl border border-sus-900/20 bg-white px-3 py-1.5 text-sus-950"
                      />
                      <input
                        type="text"
                        value={pacienteBairro}
                        onChange={(e) => setPacienteBairro(e.target.value)}
                        placeholder="Bairro"
                        maxLength={50}
                        className="sm:col-span-2 w-full text-xs rounded-xl border border-sus-900/20 bg-white px-3 py-1.5 text-sus-950"
                      />
                    </div>
                  </div>
                  )}
                </div>
              )}

              {/* Rodapé com Cálculo Total e Botões */}
              <div className="pt-3 border-t border-sus-900/10 flex items-center justify-between">
                {ocultarValores ? (
                  <div>
                    <p className="text-[11px] text-sus-900/50">
                      {modoLancamento === "grupo"
                        ? grupoSelecionado
                          ? "Participantes do grupo"
                          : "Procedimentos"
                        : modoLancamento === "lote"
                          ? "Pacientes no lote"
                          : "Procedimentos"}
                    </p>
                    <p className="text-lg font-bold text-sus-950">
                      {modoLancamento === "grupo"
                        ? grupoSelecionado
                          ? grupoSelecionado.total_pacientes
                          : formQuantidade
                        : modoLancamento === "lote"
                          ? lotePacientes.length
                          : formQuantidade}
                    </p>
                  </div>
                ) : (
                  <div>
                    <p className="text-[11px] text-sus-900/50">
                      Valor Financeiro Total Previsto
                      {modoLancamento === "grupo" && grupoSelecionado
                        ? ` (${grupoSelecionado.total_pacientes} participante(s))`
                        : ""}
                      :
                    </p>
                    <p className="text-lg font-bold text-emerald-700">
                      {formatarMoeda((procSelecionado?.valor_total || 0) * quantidadePrevistaLancamento)}
                    </p>
                  </div>
                )}

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => modalRef.current?.fecharProtegido()}
                    className="px-4 py-2 text-xs font-semibold rounded-xl text-sus-900/70 hover:bg-sus-900/5 transition-colors"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={
                      salvando ||
                      (usandoCalendario &&
                        diasParaGravar.length !== totalAtendimentosCalendario)
                    }
                    title={
                      usandoCalendario &&
                      diasParaGravar.length !== totalAtendimentosCalendario
                        ? `Marque ${totalAtendimentosCalendario} dia(s) no calendário para gravar`
                        : undefined
                    }
                    className="flex items-center gap-1.5 px-5 py-2.5 text-xs font-bold rounded-xl bg-teal hover:bg-teal/90 text-white shadow-xs transition-all active:scale-95 disabled:opacity-50"
                  >
                    {salvando ? (
                      <>
                        <RefreshCw className="h-4 w-4 animate-spin" />
                        <span>Validando…</span>
                      </>
                    ) : (
                      <>
                        <FileCheck className="h-4 w-4" />
                        <span>Gravar Lançamento</span>
                      </>
                    )}
                  </button>
                </div>
              </div>
            </form>
      </Modal>

      {/* MODAL DE CONFIRMAÇÃO DE EXCLUSÃO */}
      <Modal
        aberto={Boolean(excluindoId)}
        onClose={() => setExcluindoId(null)}
        tamanho="sm"
        esconderBotaoFechar
      >
          <div className="text-center space-y-4">
            <div className="p-3 bg-red-50 text-red-600 rounded-full w-12 h-12 flex items-center justify-center mx-auto">
              <Trash2 className="h-6 w-6" />
            </div>
            <div>
              <h3 className="text-base font-bold text-sus-950">Excluir Lançamento?</h3>
              <p className="text-xs text-sus-900/60 mt-1">
                Esta ação removerá permanentemente o lançamento da competência ativa.
              </p>
            </div>
            <div className="flex items-center justify-center gap-2 pt-2">
              <button
                type="button"
                onClick={() => setExcluindoId(null)}
                className="px-4 py-2 text-xs font-semibold rounded-xl text-sus-900/70 hover:bg-sus-900/5 transition-colors"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleConfirmarExclusao}
                className="px-4 py-2 text-xs font-bold rounded-xl bg-red-600 hover:bg-red-700 text-white shadow-xs transition-colors"
              >
                Confirmar Exclusão
              </button>
            </div>
          </div>
      </Modal>

      {/* MODAL DE OPÇÕES DO RELATÓRIO FORMAL DE PRODUÇÃO */}
      <Modal
        aberto={modalRelatorio}
        onClose={() => setModalRelatorio(false)}
        titulo={
          <span className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-teal" />
            Relatório Formal de Produção
          </span>
        }
        descricao="Escolha o período e o profissional para gerar o comprovante institucional em A4 paisagem."
        tamanho="lg"
      >
        <div className="space-y-4">
          <div>
            <Label>Profissional</Label>
            {!podeEscolherProfissionalRelatorio ? (
              <div className="flex items-center justify-between rounded-xl border border-teal/30 bg-teal/5 px-3 py-2.5 text-xs font-bold text-sus-950">
                <span className="truncate">{profissionalLogadoObj?.nome || user?.nome || "Profissional"}</span>
                {profissionalLogadoObj?.cbo_codigo && (
                  <span className="ml-2 shrink-0 rounded bg-teal/15 px-1.5 py-0.5 font-mono text-[10px] text-teal">
                    CBO {profissionalLogadoObj.cbo_codigo}
                  </span>
                )}
              </div>
            ) : (
              <Select
                value={relatorioMedicoId}
                onChange={(e) => setRelatorioMedicoId(e.target.value ? Number(e.target.value) : "")}
              >
                <option value="">Selecione o profissional…</option>
                {medicos.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.nome}
                    {m.cbo_codigo ? ` (CBO ${m.cbo_codigo})` : ""}
                  </option>
                ))}
              </Select>
            )}
          </div>

          <div>
            <Label>Período</Label>
            <div className="inline-flex rounded-xl border border-sus-900/15 bg-white p-0.5">
              {(
                [
                  { id: "competencia", label: "Competência" },
                  { id: "dia", label: "Dia" },
                  { id: "intervalo", label: "Intervalo" },
                ] as { id: "competencia" | "dia" | "intervalo"; label: string }[]
              ).map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setRelatorioModo(m.id)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                    relatorioModo === m.id
                      ? "bg-sus-900 text-white"
                      : "text-sus-900/65 hover:text-sus-950"
                  }`}
                >
                  {m.label}
                </button>
              ))}
            </div>
          </div>

          {relatorioModo === "competencia" && (
            <div className="rounded-xl border border-sus-900/10 bg-sand/40 px-3.5 py-2.5 text-sm font-bold text-sus-950">
              {formatarCompetenciaVisual(competencia)}
              <span className="ml-2 text-[11px] font-normal text-ink/60">
                Competência selecionada na tela
              </span>
            </div>
          )}

          {relatorioModo === "dia" && (
            <div>
              <Label>Dia do atendimento</Label>
              <Input
                type="date"
                value={relatorioData}
                max={new Date().toISOString().split("T")[0]}
                onChange={(e) => setRelatorioData(e.target.value)}
              />
            </div>
          )}

          {relatorioModo === "intervalo" && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <Label>Data inicial</Label>
                <Input
                  type="date"
                  value={relatorioInicio}
                  onChange={(e) => setRelatorioInicio(e.target.value)}
                />
              </div>
              <div>
                <Label>Data final</Label>
                <Input
                  type="date"
                  value={relatorioFim}
                  min={relatorioInicio}
                  onChange={(e) => setRelatorioFim(e.target.value)}
                />
              </div>
            </div>
          )}

          <div>
            <Label>Unidade de saúde (opcional)</Label>
            <Select
              value={relatorioUnidadeId}
              onChange={(e) => setRelatorioUnidadeId(e.target.value ? Number(e.target.value) : "")}
            >
              <option value="">Todas as unidades</option>
              {unidades.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.nome}
                  {u.cnes ? ` (CNES ${u.cnes})` : ""}
                </option>
              ))}
            </Select>
          </div>

          {erroComprovante && (
            <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700">
              {erroComprovante}
            </div>
          )}

          <div className="flex justify-end gap-2 border-t border-sus-900/10 pt-2">
            <Button type="button" variant="outline" onClick={() => setModalRelatorio(false)}>
              Cancelar
            </Button>
            <Button
              type="button"
              onClick={gerarRelatorioFormal}
              disabled={
                carregandoComprovante ||
                (podeEscolherProfissionalRelatorio && !relatorioMedicoId) ||
                (relatorioModo === "dia" && !relatorioData) ||
                (relatorioModo === "intervalo" && (!relatorioInicio || !relatorioFim))
              }
            >
              <FileText className="h-4 w-4" /> Gerar e Visualizar
            </Button>
          </div>
        </div>
      </Modal>

      {comprovanteProducao && (
        <ComprovanteProducaoFormal
          dados={comprovanteProducao}
          onClose={() => setComprovanteProducao(null)}
        />
      )}
    </div>
  );
}
