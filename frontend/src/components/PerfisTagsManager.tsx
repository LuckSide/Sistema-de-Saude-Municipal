import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import {
  CheckCircle2,
  Copy,
  Lock,
  Pencil,
  Plus,
  Power,
  Search,
  ShieldCheck,
  Sparkles,
  Tag,
  UserCheck,
  X,
} from "lucide-react";
import {
  createPerfilTag,
  fetchMedicos,
  fetchPerfisTags,
  fetchUsers,
  fetchUsuarioConfiguracaoBase,
  labTiposMarcacaoPainel,
  pagData,
  tfdEspecialidades,
  tfdTipos,
  togglePerfilTagAtivo,
  updatePerfilTag,
  type EspecialidadeCat,
  type LabTipoMarcacaoDireta,
  type Medico,
  type PerfilUsuarioTemplate,
  type PerfilUsuarioTemplateIn,
  type TipoFila,
  type Usuario,
} from "../services/api";
import { Badge, Button, Card, Input, Label, Select, cn } from "./ui/primitives";
import { Combobox, type ComboOption } from "./ui/combobox";
import PermissoesTree from "./PermissoesTree";
import BuscaMultiplaMedicos from "./BuscaMultiplaMedicos";
import BuscaMultipla, { type ItemBuscaMultipla } from "./BuscaMultipla";
import { useBackdropClose } from "../hooks/useBackdropClose";
import { ACOES, MODULOS, concedida, type Acao } from "../permissoes";

export interface PerfisTagsManagerProps {
  onAlterado?: () => void;
}

const ACAO_SET = new Set(ACOES.map((a) => a.id));

function sanitizarAcoes(raw: unknown): Record<string, Acao[]> {
  if (!raw || typeof raw !== "object") return {};
  const out: Record<string, Acao[]> = {};
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    if (!Array.isArray(v)) continue;
    const validas = v.filter((a): a is Acao => typeof a === "string" && ACAO_SET.has(a as Acao));
    if (validas.length > 0) out[k] = validas;
  }
  return out;
}

function apenasDigitos(valor: string): string {
  return (valor || "").replace(/\D/g, "");
}

function resumirModulos(telas: string[]): { rotulo: string; qtd: number }[] {
  const resumo: { rotulo: string; qtd: number }[] = [];
  for (const m of MODULOS) {
    const filhos = m.filhos ?? [];
    if (filhos.length === 0) {
      if (telas.includes(m.codigo)) resumo.push({ rotulo: m.rotulo, qtd: 1 });
      continue;
    }
    const marcadas = filhos.filter((f) => concedida(telas, f.codigo)).length;
    if (marcadas > 0 || (!m.apenasGrupo && telas.includes(m.codigo))) {
      resumo.push({ rotulo: m.rotulo, qtd: marcadas || 1 });
    }
  }
  return resumo;
}

const CORES_PALETA: { nome: string; hex: string }[] = [
  { nome: "Teal Saúde", hex: "#0d9488" },
  { nome: "Azul SUS", hex: "#0a3d62" },
  { nome: "Azul Cobalto", hex: "#2563eb" },
  { nome: "Índigo", hex: "#4f46e5" },
  { nome: "Roxo", hex: "#7c3aed" },
  { nome: "Rosa", hex: "#db2777" },
  { nome: "Âmbar", hex: "#d97706" },
  { nome: "Esmeralda", hex: "#059669" },
  { nome: "Rubi", hex: "#dc2626" },
  { nome: "Grafite", hex: "#475569" },
];

type TagForm = {
  nome: string;
  descricao: string;
  cor: string;
  area: "painel" | "ferramentas";
  telas: string[];
  acoes: Record<string, Acao[]>;
  permite_retroativo: boolean;
  gerenciar_lancamentos_terceiros: boolean;
  restringir_psf_unidade_medico: boolean;
  restringir_medicos_especificos: boolean;
  medicos_autorizados_ids: number[];
  restringir_cbos: boolean;
  cbos_bloqueados: string[];
  restringir_tipos_marcacao_direta: boolean;
  tipos_marcacao_direta_ids: number[];
  restringir_tipos_fila_tfd: boolean;
  tipos_fila_tfd_ids: number[];
  restringir_tipos_fila_lab: boolean;
  tipos_fila_lab_ids: number[];
  ativo: boolean;
};

const FORM_VAZIO: TagForm = {
  nome: "",
  descricao: "",
  cor: CORES_PALETA[0].hex,
  area: "painel",
  telas: ["dashboard"],
  acoes: {},
  permite_retroativo: true,
  gerenciar_lancamentos_terceiros: false,
  restringir_psf_unidade_medico: false,
  restringir_medicos_especificos: false,
  medicos_autorizados_ids: [],
  restringir_cbos: false,
  cbos_bloqueados: [],
  restringir_tipos_marcacao_direta: false,
  tipos_marcacao_direta_ids: [],
  restringir_tipos_fila_tfd: false,
  tipos_fila_tfd_ids: [],
  restringir_tipos_fila_lab: false,
  tipos_fila_lab_ids: [],
  ativo: true,
};

function tagParaForm(tag: PerfilUsuarioTemplate, duplicar = false): TagForm {
  return {
    nome: duplicar ? `${tag.nome} (Cópia)` : tag.nome,
    descricao: tag.descricao || "",
    cor: tag.cor || CORES_PALETA[0].hex,
    area: tag.area === "ferramentas" ? "ferramentas" : "painel",
    telas: Array.isArray(tag.telas) ? [...tag.telas] : [],
    acoes: sanitizarAcoes(tag.acoes),
    permite_retroativo: Boolean(tag.permite_retroativo),
    gerenciar_lancamentos_terceiros: Boolean(tag.gerenciar_lancamentos_terceiros),
    restringir_psf_unidade_medico: Boolean(tag.restringir_psf_unidade_medico),
    restringir_medicos_especificos: Boolean(tag.restringir_medicos_especificos),
    medicos_autorizados_ids: Array.isArray(tag.medicos_autorizados_ids)
      ? [...tag.medicos_autorizados_ids]
      : [],
    restringir_cbos: Boolean(tag.restringir_cbos),
    cbos_bloqueados: Array.isArray(tag.cbos_bloqueados) ? [...tag.cbos_bloqueados] : [],
    restringir_tipos_marcacao_direta: Boolean(tag.restringir_tipos_marcacao_direta),
    tipos_marcacao_direta_ids: Array.isArray(tag.tipos_marcacao_direta_ids)
      ? [...tag.tipos_marcacao_direta_ids]
      : [],
    restringir_tipos_fila_tfd: Boolean(tag.restringir_tipos_fila_tfd),
    tipos_fila_tfd_ids: Array.isArray(tag.tipos_fila_tfd_ids) ? [...tag.tipos_fila_tfd_ids] : [],
    restringir_tipos_fila_lab: Boolean(tag.restringir_tipos_fila_lab),
    tipos_fila_lab_ids: Array.isArray(tag.tipos_fila_lab_ids) ? [...tag.tipos_fila_lab_ids] : [],
    ativo: duplicar ? true : Boolean(tag.ativo),
  };
}

function resumirTravas(t: PerfilUsuarioTemplate): string[] {
  const travas: string[] = [];
  if (t.restringir_psf_unidade_medico) travas.push("PSF/Unidade");
  if (t.restringir_medicos_especificos) {
    travas.push(`Profissionais (${t.medicos_autorizados_ids?.length || 0})`);
  }
  if (t.restringir_cbos) travas.push(`CBOs (${t.cbos_bloqueados?.length || 0})`);
  if (t.restringir_tipos_marcacao_direta) {
    travas.push(`Marcação Direta (${t.tipos_marcacao_direta_ids?.length || 0})`);
  }
  if (t.restringir_tipos_fila_tfd) {
    travas.push(`Filas TFD (${t.tipos_fila_tfd_ids?.length || 0})`);
  }
  if (t.restringir_tipos_fila_lab) {
    travas.push(`Filas Lab (${t.tipos_fila_lab_ids?.length || 0})`);
  }
  return travas;
}

export default function PerfisTagsManager({ onAlterado }: PerfisTagsManagerProps) {
  const [tags, setTags] = useState<PerfilUsuarioTemplate[]>([]);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");

  const [busca, setBusca] = useState("");
  const [filtroStatus, setFiltroStatus] = useState<"todos" | "ativos" | "inativos">("todos");
  const [filtroOrigem, setFiltroOrigem] = useState<"todos" | "sistema" | "customizadas">("todos");
  const [alternandoId, setAlternandoId] = useState<number | null>(null);

  // Catálogos auxiliares para travas e seletor de usuário base
  const [medicos, setMedicos] = useState<Medico[]>([]);
  const [tiposMarcacao, setTiposMarcacao] = useState<LabTipoMarcacaoDireta[]>([]);
  const [tiposFila, setTiposFila] = useState<TipoFila[]>([]);
  const [especialidadesCbo, setEspecialidadesCbo] = useState<EspecialidadeCat[]>([]);
  const [usuariosLista, setUsuariosLista] = useState<Usuario[]>([]);
  const [carregandoUsuarios, setCarregandoUsuarios] = useState(false);

  // Modal de criação/edição
  const [modalAberto, setModalAberto] = useState(false);
  const [editId, setEditId] = useState<number | null>(null);
  const [abaModal, setAbaModal] = useState<"geral" | "modulos" | "travas">("geral");
  const [form, setForm] = useState<TagForm>(FORM_VAZIO);
  const [formSnapshot, setFormSnapshot] = useState<TagForm>(FORM_VAZIO);
  const [salvando, setSalvando] = useState(false);
  const [erroModal, setErroModal] = useState("");

  // Seletor "Criar a partir de usuário existente"
  const [usuarioBaseId, setUsuarioBaseId] = useState("");
  const [carregandoBase, setCarregandoBase] = useState(false);
  const [avisoBaseCarregada, setAvisoBaseCarregada] = useState("");

  const isDirty = useMemo(
    () => modalAberto && JSON.stringify(form) !== JSON.stringify(formSnapshot),
    [modalAberto, form, formSnapshot]
  );

  function fecharModal() {
    setModalAberto(false);
    setEditId(null);
    setErroModal("");
    setUsuarioBaseId("");
    setAvisoBaseCarregada("");
  }

  const modalBackdrop = useBackdropClose({
    onClose: fecharModal,
    aberto: modalAberto,
    isDirty,
  });

  useEffect(() => {
    if (modalAberto) {
      document.body.style.overflow = "hidden";
      return () => {
        document.body.style.overflow = "";
      };
    }
  }, [modalAberto]);

  async function carregarTags() {
    setCarregando(true);
    setErro("");
    try {
      const lista = await fetchPerfisTags();
      setTags(lista);
    } catch {
      setErro("Falha ao carregar os perfis de acesso (tags).");
    } finally {
      setCarregando(false);
    }
  }

  useEffect(() => {
    carregarTags();
    fetchMedicos().then(setMedicos).catch(() => {});
    labTiposMarcacaoPainel()
      .then((r) => setTiposMarcacao(r.tipos))
      .catch(() => setTiposMarcacao([]));
    tfdTipos({ limit: 500 })
      .then((r) => setTiposFila(pagData<TipoFila>(r)))
      .catch(() => setTiposFila([]));
    tfdEspecialidades({ limit: 1000, ativos: true })
      .then((r) => setEspecialidadesCbo(pagData<EspecialidadeCat>(r)))
      .catch(() => setEspecialidadesCbo([]));
  }, []);

  async function garantirUsuariosCarregados() {
    if (usuariosLista.length > 0 || carregandoUsuarios) return;
    setCarregandoUsuarios(true);
    try {
      const resp = await fetchUsers(1, 500);
      setUsuariosLista(pagData<Usuario>(resp));
    } catch {
      // Silencioso: combobox fica vazio se falhar
    } finally {
      setCarregandoUsuarios(false);
    }
  }

  function abrirNovo() {
    setEditId(null);
    setForm(FORM_VAZIO);
    setFormSnapshot(FORM_VAZIO);
    setAbaModal("geral");
    setErroModal("");
    setUsuarioBaseId("");
    setAvisoBaseCarregada("");
    setModalAberto(true);
    garantirUsuariosCarregados();
  }

  function abrirEditar(tag: PerfilUsuarioTemplate) {
    const inicial = tagParaForm(tag, false);
    setEditId(tag.id);
    setForm(inicial);
    setFormSnapshot(inicial);
    setAbaModal("geral");
    setErroModal("");
    setUsuarioBaseId("");
    setAvisoBaseCarregada("");
    setModalAberto(true);
    garantirUsuariosCarregados();
  }

  function abrirDuplicar(tag: PerfilUsuarioTemplate) {
    const inicial = tagParaForm(tag, true);
    setEditId(null);
    setForm(inicial);
    setFormSnapshot(inicial);
    setAbaModal("geral");
    setErroModal("");
    setUsuarioBaseId("");
    setAvisoBaseCarregada("");
    setModalAberto(true);
    garantirUsuariosCarregados();
  }

  async function handleSelecionarUsuarioBase(val: string) {
    setUsuarioBaseId(val);
    setAvisoBaseCarregada("");
    setErroModal("");
    if (!val) return;
    const uid = Number(val);
    if (!Number.isFinite(uid) || uid <= 0) return;

    setCarregandoBase(true);
    try {
      const cfg = await fetchUsuarioConfiguracaoBase(uid);
      const userObj = usuariosLista.find((u) => u.id === uid);
      const rotuloUser = userObj
        ? `${userObj.nome} (@${userObj.username})`
        : cfg.nome || cfg.username || `Usuário #${uid}`;

      setForm((prev) => ({
        ...prev,
        area: cfg.area === "ferramentas" ? "ferramentas" : "painel",
        telas: Array.isArray(cfg.telas) ? [...cfg.telas] : [],
        acoes: sanitizarAcoes(cfg.acoes),
        permite_retroativo: Boolean(cfg.permite_retroativo),
        gerenciar_lancamentos_terceiros: Boolean(cfg.gerenciar_lancamentos_terceiros),
        restringir_psf_unidade_medico: Boolean(cfg.restringir_psf_unidade_medico),
        restringir_medicos_especificos: Boolean(cfg.restringir_medicos_especificos),
        medicos_autorizados_ids: Array.isArray(cfg.medicos_autorizados_ids)
          ? [...cfg.medicos_autorizados_ids]
          : [],
        restringir_cbos: Boolean(cfg.restringir_cbos),
        cbos_bloqueados: Array.isArray(cfg.cbos_bloqueados) ? [...cfg.cbos_bloqueados] : [],
        restringir_tipos_marcacao_direta: Boolean(cfg.restringir_tipos_marcacao_direta),
        tipos_marcacao_direta_ids: Array.isArray(cfg.tipos_marcacao_direta_ids)
          ? [...cfg.tipos_marcacao_direta_ids]
          : [],
        restringir_tipos_fila_tfd: Boolean(cfg.restringir_tipos_fila_tfd),
        tipos_fila_tfd_ids: Array.isArray(cfg.tipos_fila_tfd_ids)
          ? [...cfg.tipos_fila_tfd_ids]
          : [],
        restringir_tipos_fila_lab: Boolean(cfg.restringir_tipos_fila_lab),
        tipos_fila_lab_ids: Array.isArray(cfg.tipos_fila_lab_ids)
          ? [...cfg.tipos_fila_lab_ids]
          : [],
      }));
      setAvisoBaseCarregada(
        `Configurações carregadas de ${rotuloUser}. Você pode editar livremente antes de salvar.`
      );
    } catch {
      setErroModal("Não foi possível carregar a configuração base do usuário selecionado.");
    } finally {
      setCarregandoBase(false);
    }
  }

  async function alternarAtivo(tag: PerfilUsuarioTemplate) {
    setAlternandoId(tag.id);
    setErro("");
    setOk("");
    try {
      const atualizado = await togglePerfilTagAtivo(tag.id, !tag.ativo);
      setTags((prev) => prev.map((t) => (t.id === tag.id ? atualizado : t)));
      setOk(`Tag "${atualizado.nome}" ${atualizado.ativo ? "ativada" : "desativada"} com sucesso.`);
      onAlterado?.();
    } catch {
      setErro("Falha ao alterar o status da tag.");
    } finally {
      setAlternandoId(null);
    }
  }

  async function salvar() {
    setErroModal("");
    if (!form.nome.trim()) {
      setAbaModal("geral");
      setErroModal("Informe o nome do perfil/tag.");
      return;
    }
    if (form.telas.length === 0) {
      setAbaModal("modulos");
      setErroModal("Selecione pelo menos uma tela/módulo para este perfil.");
      return;
    }
    if (form.restringir_medicos_especificos && form.medicos_autorizados_ids.length === 0) {
      setAbaModal("travas");
      setErroModal("Selecione ao menos um profissional autorizado ou desative a trava de profissionais.");
      return;
    }
    if (form.restringir_cbos && form.cbos_bloqueados.length === 0) {
      setAbaModal("travas");
      setErroModal("Selecione ao menos um CBO bloqueado ou desative o bloqueio por CBO.");
      return;
    }
    if (form.restringir_tipos_marcacao_direta && form.tipos_marcacao_direta_ids.length === 0) {
      setAbaModal("travas");
      setErroModal("Selecione ao menos um tipo de marcação direta ou desative essa restrição.");
      return;
    }
    if (form.restringir_tipos_fila_tfd && form.tipos_fila_tfd_ids.length === 0) {
      setAbaModal("travas");
      setErroModal("Selecione ao menos uma fila TFD ou desative essa restrição.");
      return;
    }
    if (form.restringir_tipos_fila_lab && form.tipos_fila_lab_ids.length === 0) {
      setAbaModal("travas");
      setErroModal("Selecione ao menos uma fila de laboratório ou desative essa restrição.");
      return;
    }

    const payload: PerfilUsuarioTemplateIn = {
      nome: form.nome.trim(),
      descricao: form.descricao.trim() || null,
      cor: form.cor || CORES_PALETA[0].hex,
      area: form.area,
      telas: form.telas,
      acoes: form.acoes,
      permite_retroativo: form.permite_retroativo,
      gerenciar_lancamentos_terceiros: form.gerenciar_lancamentos_terceiros,
      restringir_psf_unidade_medico: form.restringir_psf_unidade_medico,
      restringir_medicos_especificos: form.restringir_medicos_especificos,
      medicos_autorizados_ids: form.restringir_medicos_especificos
        ? form.medicos_autorizados_ids
        : [],
      restringir_cbos: form.restringir_cbos,
      cbos_bloqueados: form.restringir_cbos ? form.cbos_bloqueados : [],
      restringir_tipos_marcacao_direta: form.restringir_tipos_marcacao_direta,
      tipos_marcacao_direta_ids: form.restringir_tipos_marcacao_direta
        ? form.tipos_marcacao_direta_ids
        : [],
      restringir_tipos_fila_tfd: form.restringir_tipos_fila_tfd,
      tipos_fila_tfd_ids: form.restringir_tipos_fila_tfd ? form.tipos_fila_tfd_ids : [],
      restringir_tipos_fila_lab: form.restringir_tipos_fila_lab,
      tipos_fila_lab_ids: form.restringir_tipos_fila_lab ? form.tipos_fila_lab_ids : [],
      ativo: form.ativo,
    };

    setSalvando(true);
    try {
      if (editId !== null) {
        await updatePerfilTag(editId, payload);
        setOk(`Perfil "${payload.nome}" atualizado com sucesso.`);
      } else {
        await createPerfilTag(payload);
        setOk(`Perfil "${payload.nome}" criado com sucesso.`);
      }
      fecharModal();
      await carregarTags();
      onAlterado?.();
    } catch (err: unknown) {
      const msg =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        "Não foi possível salvar o perfil/tag.";
      setErroModal(typeof msg === "string" ? msg : "Não foi possível salvar o perfil/tag.");
    } finally {
      setSalvando(false);
    }
  }

  // Opções para Combobox de usuário base
  const usuarioOptions = useMemo<ComboOption[]>(
    () =>
      usuariosLista.map((u) => ({
        value: String(u.id),
        label: u.nome,
        sub: `@${u.username} · ${u.area === "ferramentas" ? "Ferramentas" : "Painel"}${
          u.is_active ? "" : " · inativo"
        }`,
        keywords: `${u.username} ${u.nome} ${u.area}`,
      })),
    [usuariosLista]
  );

  // Opções para travas
  const tiposMarcacaoOptions = useMemo<ItemBuscaMultipla[]>(
    () =>
      tiposMarcacao.map((t) => ({
        id: t.id,
        titulo: t.nome,
        subtitulo: [
          t.codigo,
          t.unidade_saude_nome ? `Unidade: ${t.unidade_saude_nome}` : "Sem unidade vinculada",
          t.ativo ? "" : "inativo",
        ]
          .filter(Boolean)
          .join(" · "),
        subtituloChip: t.codigo,
        busca: [t.codigo, t.unidade_saude_nome, t.observacoes].filter(Boolean).join(" "),
      })),
    [tiposMarcacao]
  );
  const tiposMarcacaoAtivos = useMemo(
    () =>
      tiposMarcacaoOptions.filter((o) => {
        const orig = tiposMarcacao.find((t) => t.id === o.id);
        return orig?.ativo !== false;
      }),
    [tiposMarcacaoOptions, tiposMarcacao]
  );

  const tiposFilaTfd = useMemo(
    () => tiposFila.filter((t) => (t.tipo_fila || "").toUpperCase() !== "EXAME_LABORATORIAL"),
    [tiposFila]
  );
  const tiposFilaLab = useMemo(
    () => tiposFila.filter((t) => (t.tipo_fila || "").toUpperCase() === "EXAME_LABORATORIAL"),
    [tiposFila]
  );

  const tiposFilaTfdOptions = useMemo<ItemBuscaMultipla[]>(
    () =>
      tiposFilaTfd.map((t) => ({
        id: t.id,
        titulo: t.nome,
        subtitulo: [t.codigo ? `Cód. ${t.codigo}` : "", t.tipo_fila, t.ativo ? "" : "inativo"]
          .filter(Boolean)
          .join(" · "),
        subtituloChip: t.codigo || undefined,
        busca: [t.codigo, t.tipo_fila, t.sinonimos].filter(Boolean).join(" "),
      })),
    [tiposFilaTfd]
  );
  const tiposFilaTfdAtivos = useMemo(
    () =>
      tiposFilaTfdOptions.filter((o) => {
        const orig = tiposFilaTfd.find((t) => t.id === o.id);
        return orig?.ativo !== false;
      }),
    [tiposFilaTfdOptions, tiposFilaTfd]
  );

  const tiposFilaLabOptions = useMemo<ItemBuscaMultipla[]>(
    () =>
      tiposFilaLab.map((t) => ({
        id: t.id,
        titulo: t.nome,
        subtitulo: [t.codigo ? `Cód. ${t.codigo}` : "", t.ativo ? "" : "inativo"]
          .filter(Boolean)
          .join(" · "),
        subtituloChip: t.codigo || undefined,
        busca: [t.codigo, t.sinonimos].filter(Boolean).join(" "),
      })),
    [tiposFilaLab]
  );
  const tiposFilaLabAtivos = useMemo(
    () =>
      tiposFilaLabOptions.filter((o) => {
        const orig = tiposFilaLab.find((t) => t.id === o.id);
        return orig?.ativo !== false;
      }),
    [tiposFilaLabOptions, tiposFilaLab]
  );

  const cbosCatalogo = useMemo(() => {
    const mapa = new Map<string, string>();
    for (const esp of especialidadesCbo) {
      const codigo = apenasDigitos(esp.codigo_cbo);
      if (!codigo) continue;
      if (!mapa.has(codigo)) mapa.set(codigo, esp.nome || "");
    }
    for (const bruto of form.cbos_bloqueados) {
      const codigo = apenasDigitos(bruto);
      if (codigo && !mapa.has(codigo)) mapa.set(codigo, "CBO bloqueado");
    }
    return Array.from(mapa.entries()).sort(([a], [b]) => a.localeCompare(b));
  }, [especialidadesCbo, form.cbos_bloqueados]);

  const cbosOptions = useMemo<ItemBuscaMultipla[]>(
    () =>
      cbosCatalogo.map(([codigo, nome], idx) => ({
        id: idx + 1,
        titulo: codigo,
        subtitulo: nome,
        subtituloChip: codigo,
        busca: nome,
      })),
    [cbosCatalogo]
  );

  const cboCodigoPorId = useMemo(
    () => new Map(cbosCatalogo.map(([codigo], idx) => [idx + 1, codigo])),
    [cbosCatalogo]
  );

  const cbosSelecionadosIds = useMemo(() => {
    const idsPorCodigo = new Map(
      Array.from(cboCodigoPorId.entries()).map(([id, codigo]) => [codigo, id])
    );
    return form.cbos_bloqueados
      .map((codigo) => idsPorCodigo.get(apenasDigitos(codigo)))
      .filter((id): id is number => typeof id === "number");
  }, [form.cbos_bloqueados, cboCodigoPorId]);

  const qtdTravasAtivasModal =
    (form.restringir_psf_unidade_medico ? 1 : 0) +
    (form.restringir_medicos_especificos ? 1 : 0) +
    (form.restringir_cbos ? 1 : 0) +
    (form.restringir_tipos_marcacao_direta ? 1 : 0) +
    (form.restringir_tipos_fila_tfd ? 1 : 0) +
    (form.restringir_tipos_fila_lab ? 1 : 0);

  // Filtragem local da lista
  const tagsFiltradas = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    return tags.filter((t) => {
      if (filtroStatus === "ativos" && !t.ativo) return false;
      if (filtroStatus === "inativos" && t.ativo) return false;
      if (filtroOrigem === "sistema" && !t.eh_sistema) return false;
      if (filtroOrigem === "customizadas" && t.eh_sistema) return false;
      if (!termo) return true;
      const texto = `${t.nome} ${t.descricao || ""} ${t.slug || ""}`.toLowerCase();
      return texto.includes(termo);
    });
  }, [tags, busca, filtroStatus, filtroOrigem]);

  return (
    <div className="space-y-4">
      {/* Cabeçalho do Gerenciador */}
      <Card className="p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal/10 text-teal">
                <Tag className="h-5 w-5" />
              </div>
              <div>
                <h2 className="font-display text-lg font-bold text-sus-900">
                  Perfis de Acesso (Tags)
                </h2>
                <p className="text-xs text-ink/60">
                  Crie modelos reutilizáveis de permissões e travas para agilizar o cadastro de
                  usuários.
                </p>
              </div>
            </div>
          </div>

          <Button onClick={abrirNovo}>
            <Plus className="h-4 w-4" />
            Nova Tag / Perfil
          </Button>
        </div>

        {/* Barra de busca e filtros */}
        <div className="mt-4 grid gap-3 sm:grid-cols-12">
          <div className="relative sm:col-span-6">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/45" />
            <Input
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              placeholder="Buscar tag por nome ou descrição…"
              className="pl-10"
            />
          </div>
          <div className="sm:col-span-3">
            <Select
              value={filtroStatus}
              onChange={(e) =>
                setFiltroStatus(e.target.value as "todos" | "ativos" | "inativos")
              }
            >
              <option value="todos">Todos os status</option>
              <option value="ativos">Somente ativas</option>
              <option value="inativos">Somente inativas</option>
            </Select>
          </div>
          <div className="sm:col-span-3">
            <Select
              value={filtroOrigem}
              onChange={(e) =>
                setFiltroOrigem(e.target.value as "todos" | "sistema" | "customizadas")
              }
            >
              <option value="todos">Todas as origens</option>
              <option value="customizadas">Somente customizadas</option>
              <option value="sistema">Padrão do Sistema</option>
            </Select>
          </div>
        </div>
      </Card>

      {erro && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm font-medium text-red-700">
          {erro}
        </div>
      )}
      {ok && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
          {ok}
        </div>
      )}

      {/* Listagem */}
      {carregando ? (
        <Card className="p-8 text-center text-sm text-ink/60">
          Carregando perfis de acesso…
        </Card>
      ) : tagsFiltradas.length === 0 ? (
        <Card className="p-8 text-center space-y-2">
          <p className="font-display text-sm font-semibold text-sus-900">
            Nenhum perfil/tag encontrado
          </p>
          <p className="text-xs text-ink/60">
            Ajuste os filtros ou clique em &ldquo;Nova Tag / Perfil&rdquo; para criar o primeiro.
          </p>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {tagsFiltradas.map((tag) => {
            const modulosResumo = resumirModulos(tag.telas || []);
            const travasResumo = resumirTravas(tag);
            const corTag = tag.cor || CORES_PALETA[0].hex;

            return (
              <Card
                key={tag.id}
                className={cn(
                  "flex flex-col justify-between p-5 transition",
                  !tag.ativo && "opacity-70 bg-sand/30"
                )}
              >
                <div className="space-y-3">
                  {/* Topo do card */}
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className="inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-display text-xs font-bold"
                        style={{
                          backgroundColor: `${corTag}16`,
                          color: corTag,
                          borderColor: `${corTag}45`,
                        }}
                      >
                        <span
                          className="h-2.5 w-2.5 rounded-full"
                          style={{ backgroundColor: corTag }}
                        />
                        {tag.nome}
                      </span>

                      {tag.eh_sistema ? (
                        <Badge variant="outline" className="gap-1">
                          <ShieldCheck className="h-3 w-3" />
                          Padrão do Sistema
                        </Badge>
                      ) : (
                        <Badge variant="default" className="gap-1">
                          <Sparkles className="h-3 w-3" />
                          Customizada
                        </Badge>
                      )}
                    </div>

                    <Badge variant={tag.ativo ? "success" : "danger"}>
                      {tag.ativo ? "Ativa" : "Inativa"}
                    </Badge>
                  </div>

                  {tag.descricao && (
                    <p className="text-xs leading-relaxed text-ink/75">{tag.descricao}</p>
                  )}

                  {/* Meta: Área e Retroativo */}
                  <div className="flex flex-wrap items-center gap-2 text-[11px] text-ink/65">
                    <span className="rounded-lg bg-sand/70 px-2 py-0.5 font-medium text-sus-900">
                      Área: {tag.area === "ferramentas" ? "Ferramentas" : "Painel"}
                    </span>
                    <span className="rounded-lg bg-sand/70 px-2 py-0.5 font-medium text-sus-900">
                      Retroativo: {tag.permite_retroativo ? "Permitido" : "Bloqueado"}
                    </span>
                    <span className="rounded-lg bg-sand/70 px-2 py-0.5 font-medium text-sus-900">
                      {tag.telas?.length || 0} tela(s)
                    </span>
                  </div>

                  {/* Resumo de módulos */}
                  <div className="space-y-1">
                    <p className="font-display text-[11px] font-bold uppercase tracking-wide text-sus-900/60">
                      Módulos liberados
                    </p>
                    {modulosResumo.length === 0 ? (
                      <p className="text-xs text-ink/50">Nenhum módulo selecionado</p>
                    ) : (
                      <div className="flex flex-wrap gap-1.5">
                        {modulosResumo.slice(0, 6).map((m) => (
                          <span
                            key={m.rotulo}
                            className="rounded-md border border-sus-900/10 bg-white px-2 py-0.5 text-[11px] font-medium text-sus-900"
                          >
                            {m.rotulo} ({m.qtd})
                          </span>
                        ))}
                        {modulosResumo.length > 6 && (
                          <span className="rounded-md bg-sus-900/5 px-2 py-0.5 text-[11px] font-medium text-sus-900/70">
                            +{modulosResumo.length - 6} módulo(s)
                          </span>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Resumo de travas */}
                  {travasResumo.length > 0 && (
                    <div className="space-y-1">
                      <p className="font-display text-[11px] font-bold uppercase tracking-wide text-amber-800/80">
                        Travas ativas
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {travasResumo.map((tr) => (
                          <span
                            key={tr}
                            className="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-900"
                          >
                            <Lock className="h-3 w-3" />
                            {tr}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>

                {/* Ações do card */}
                <div className="mt-4 flex flex-wrap items-center justify-end gap-2 border-t border-sus-900/10 pt-3">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => abrirDuplicar(tag)}
                  >
                    <Copy className="h-3.5 w-3.5" />
                    Duplicar
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => abrirEditar(tag)}
                  >
                    <Pencil className="h-3.5 w-3.5" />
                    Editar
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant={tag.ativo ? "ghost" : "secondary"}
                    disabled={alternandoId === tag.id}
                    onClick={() => alternarAtivo(tag)}
                  >
                    <Power className="h-3.5 w-3.5" />
                    {alternandoId === tag.id
                      ? "Atualizando…"
                      : tag.ativo
                        ? "Desativar"
                        : "Ativar"}
                  </Button>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {/* Modal de Criação / Edição */}
      {modalAberto &&
        createPortal(
          <div
            onMouseDown={modalBackdrop.onMouseDown}
            onMouseUp={modalBackdrop.onMouseUp}
            onClick={modalBackdrop.onClick}
            className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/55 p-4 backdrop-blur-xs"
          >
            <div className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-sus-900/15 bg-white shadow-2xl">
              {/* Cabeçalho do modal */}
              <div className="flex items-center justify-between gap-3 border-b border-sus-900/10 bg-sand/35 px-6 py-4 shrink-0">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal/15 text-teal">
                    <Tag className="h-5 w-5" />
                  </div>
                  <div>
                    <h3 className="font-display text-base font-bold text-sus-900">
                      {editId !== null ? "Editar Perfil / Tag" : "Novo Perfil / Tag de Acesso"}
                    </h3>
                    <p className="text-xs text-ink/60">
                      Defina permissões, ações e travas padrão deste modelo.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => modalBackdrop.fecharProtegido()}
                  className="rounded-lg p-1.5 text-ink/60 transition hover:bg-sus-900/10 hover:text-sus-900"
                  aria-label="Fechar modal"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              {/* Abas do modal */}
              <div className="flex flex-wrap gap-1.5 border-b border-sus-900/10 bg-white px-6 py-2.5 shrink-0">
                <button
                  type="button"
                  onClick={() => setAbaModal("geral")}
                  className={cn(
                    "rounded-xl px-3.5 py-1.5 font-display text-xs font-semibold transition",
                    abaModal === "geral"
                      ? "bg-sus-900 text-white"
                      : "text-sus-900/70 hover:bg-sand/60"
                  )}
                >
                  1. Identificação & Origem
                </button>
                <button
                  type="button"
                  onClick={() => setAbaModal("modulos")}
                  className={cn(
                    "rounded-xl px-3.5 py-1.5 font-display text-xs font-semibold transition",
                    abaModal === "modulos"
                      ? "bg-sus-900 text-white"
                      : "text-sus-900/70 hover:bg-sand/60"
                  )}
                >
                  2. Módulos & Ações ({form.telas.length})
                </button>
                <button
                  type="button"
                  onClick={() => setAbaModal("travas")}
                  className={cn(
                    "rounded-xl px-3.5 py-1.5 font-display text-xs font-semibold transition",
                    abaModal === "travas"
                      ? "bg-sus-900 text-white"
                      : "text-sus-900/70 hover:bg-sand/60"
                  )}
                >
                  3. Travas & Restrições ({qtdTravasAtivasModal})
                </button>
              </div>

              {/* Corpo rolável */}
              <div className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
                {abaModal === "geral" && (
                  <div className="space-y-5">
                    {/* Seletor "Criar a partir de usuário existente" */}
                    <div className="rounded-2xl border border-teal/25 bg-teal/5 p-4 space-y-2.5">
                      <div className="flex items-center gap-2">
                        <UserCheck className="h-4 w-4 text-teal" />
                        <p className="font-display text-xs font-bold uppercase tracking-wide text-teal-900">
                          Criar a partir de usuário existente (opcional)
                        </p>
                      </div>
                      <p className="text-xs text-ink/70">
                        Selecione um usuário para importar automaticamente todas as suas telas,
                        ações e travas como ponto de partida.
                      </p>
                      <Combobox
                        value={usuarioBaseId}
                        onChange={handleSelecionarUsuarioBase}
                        options={usuarioOptions}
                        placeholder={
                          carregandoUsuarios
                            ? "Carregando usuários…"
                            : "Selecionar usuário existente…"
                        }
                        allLabel="Nenhum (preenchimento manual)"
                        searchPlaceholder="Buscar por nome ou @username…"
                        emptyText="Nenhum usuário encontrado"
                        disabled={carregandoBase}
                      />
                      {carregandoBase && (
                        <p className="text-xs font-medium text-teal-800">
                          Carregando configurações do usuário…
                        </p>
                      )}
                      {avisoBaseCarregada && (
                        <div className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">
                          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                          <span>{avisoBaseCarregada}</span>
                        </div>
                      )}
                    </div>

                    {/* Campos principais */}
                    <div className="grid gap-4 sm:grid-cols-2">
                      <div>
                        <Label>Nome da Tag / Perfil *</Label>
                        <Input
                          value={form.nome}
                          onChange={(e) => setForm({ ...form, nome: e.target.value })}
                          placeholder="Ex: Recepção PSF, Médico Regulador…"
                        />
                      </div>
                      <div>
                        <Label>Área padrão *</Label>
                        <Select
                          value={form.area}
                          onChange={(e) =>
                            setForm({
                              ...form,
                              area: e.target.value === "ferramentas" ? "ferramentas" : "painel",
                            })
                          }
                        >
                          <option value="painel">Painel (Operação SUS)</option>
                          <option value="ferramentas">Ferramentas (Configurações/Admin)</option>
                        </Select>
                      </div>
                    </div>

                    <div>
                      <Label>Descrição (opcional)</Label>
                      <Input
                        value={form.descricao}
                        onChange={(e) => setForm({ ...form, descricao: e.target.value })}
                        placeholder="Breve resumo de quem deve receber este perfil…"
                      />
                    </div>

                    {/* Paleta de cores */}
                    <div className="space-y-2">
                      <Label>Cor de identificação da Tag</Label>
                      <div className="flex flex-wrap items-center gap-2.5">
                        {CORES_PALETA.map((c) => {
                          const selecionada = form.cor.toLowerCase() === c.hex.toLowerCase();
                          return (
                            <button
                              key={c.hex}
                              type="button"
                              onClick={() => setForm({ ...form, cor: c.hex })}
                              title={c.nome}
                              className={cn(
                                "flex h-8 w-8 items-center justify-center rounded-full border-2 transition",
                                selecionada
                                  ? "scale-110 border-sus-900 ring-2 ring-sus-900/20"
                                  : "border-white shadow-xs hover:scale-105"
                              )}
                              style={{ backgroundColor: c.hex }}
                            />
                          );
                        })}
                        <span
                          className="ml-2 inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-display text-xs font-bold"
                          style={{
                            backgroundColor: `${form.cor}16`,
                            color: form.cor,
                            borderColor: `${form.cor}45`,
                          }}
                        >
                          <span
                            className="h-2.5 w-2.5 rounded-full"
                            style={{ backgroundColor: form.cor }}
                          />
                          {form.nome.trim() || "Pré-visualização"}
                        </span>
                      </div>
                    </div>

                    {/* Opções gerais */}
                    <div className="rounded-2xl border border-sus-900/10 bg-sand/20 p-4 space-y-2.5">
                      <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-900/70">
                        Comportamento padrão
                      </p>
                      <label className="flex cursor-pointer items-center gap-2 text-sm text-ink">
                        <input
                          type="checkbox"
                          checked={form.permite_retroativo}
                          onChange={(e) =>
                            setForm({ ...form, permite_retroativo: e.target.checked })
                          }
                          className="h-4 w-4 accent-teal"
                        />
                        Permitir lançamentos retroativos por padrão
                      </label>
                      <label className="flex cursor-pointer items-center gap-2 text-sm text-ink">
                        <input
                          type="checkbox"
                          checked={form.gerenciar_lancamentos_terceiros}
                          onChange={(e) =>
                            setForm({ ...form, gerenciar_lancamentos_terceiros: e.target.checked })
                          }
                          className="h-4 w-4 accent-teal"
                        />
                        Permitir editar/excluir lançamentos de terceiros
                      </label>
                    </div>
                  </div>
                )}

                {abaModal === "modulos" && (
                  <div className="space-y-3">
                    <div>
                      <Label className="mb-0">Permissões — módulos, telas e ações *</Label>
                      <p className="text-xs text-ink/60">
                        {form.telas.length} permissão(ões) selecionada(s).
                      </p>
                    </div>
                    <div className="max-h-[54vh] overflow-y-auto rounded-2xl border border-sus-900/10 bg-sand/20 p-3">
                      <PermissoesTree
                        telas={form.telas}
                        acoes={form.acoes}
                        onChange={(telas, acoes) => setForm({ ...form, telas, acoes })}
                      />
                    </div>
                  </div>
                )}

                {abaModal === "travas" && (
                  <div className="space-y-4">
                    {/* Card 1: Unidade / PSF & Profissionais */}
                    <div className="rounded-2xl border border-indigo-200 bg-indigo-50/40 p-4 space-y-3">
                      <p className="font-display text-xs font-bold uppercase tracking-wide text-indigo-950">
                        Unidade / PSF & Profissionais Autorizados
                      </p>

                      <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-indigo-950">
                        <input
                          type="checkbox"
                          checked={form.restringir_psf_unidade_medico}
                          onChange={(e) =>
                            setForm((prev) => ({
                              ...prev,
                              restringir_psf_unidade_medico: e.target.checked,
                            }))
                          }
                          className="mt-0.5 h-4 w-4 accent-teal shrink-0"
                        />
                        <span>Bloquear lançamento somente na Unidade/PSF do usuário</span>
                      </label>
                      <p className="pl-6 text-[11px] text-indigo-900/80">
                        Quando aplicada a um usuário com PSF vinculado, restringe lançamentos à
                        respectiva unidade de saúde.
                      </p>

                      <div className="space-y-2 pt-1">
                        <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-indigo-950">
                          <input
                            type="checkbox"
                            checked={form.restringir_medicos_especificos}
                            onChange={(e) =>
                              setForm((prev) => ({
                                ...prev,
                                restringir_medicos_especificos: e.target.checked,
                                medicos_autorizados_ids: e.target.checked
                                  ? prev.medicos_autorizados_ids
                                  : [],
                              }))
                            }
                            className="mt-0.5 h-4 w-4 accent-teal shrink-0"
                          />
                          <span>Restringir lançamentos aos profissionais selecionados</span>
                        </label>
                        {form.restringir_medicos_especificos && (
                          <BuscaMultiplaMedicos
                            medicos={medicos}
                            selecionados={form.medicos_autorizados_ids}
                            onChange={(ids) =>
                              setForm((prev) => ({ ...prev, medicos_autorizados_ids: ids }))
                            }
                          />
                        )}
                      </div>
                    </div>

                    {/* Card 2: Bloqueio por CBO */}
                    <div className="rounded-2xl border border-rose-200 bg-rose-50/40 p-4 space-y-3">
                      <p className="font-display text-xs font-bold uppercase tracking-wide text-rose-950">
                        Bloqueio por CBO
                      </p>
                      <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-rose-950">
                        <input
                          type="checkbox"
                          checked={form.restringir_cbos}
                          onChange={(e) =>
                            setForm((prev) => ({
                              ...prev,
                              restringir_cbos: e.target.checked,
                              cbos_bloqueados: e.target.checked ? prev.cbos_bloqueados : [],
                            }))
                          }
                          className="mt-0.5 h-4 w-4 accent-teal shrink-0"
                        />
                        <span>Bloquear lançamentos com CBOs específicos</span>
                      </label>
                      {form.restringir_cbos && (
                        <BuscaMultipla
                          itens={cbosOptions}
                          selecionados={cbosSelecionadosIds}
                          onChange={(ids) =>
                            setForm((prev) => ({
                              ...prev,
                              cbos_bloqueados: ids
                                .map((id) => cboCodigoPorId.get(id))
                                .filter((codigo): codigo is string => Boolean(codigo)),
                            }))
                          }
                          placeholder="Buscar CBO por código ou descrição…"
                          contagemLabel="CBO(s) bloqueado(s)"
                          vazioTexto="Nenhum CBO encontrado"
                          dicaBusca="A busca considera código e descrição do CBO."
                        />
                      )}
                    </div>

                    {/* Card 3: Tipos de Marcação Direta */}
                    <div className="rounded-2xl border border-emerald-200 bg-emerald-50/40 p-4 space-y-3">
                      <p className="font-display text-xs font-bold uppercase tracking-wide text-emerald-950">
                        Tipos de Marcação Direta (Laboratório)
                      </p>
                      <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-emerald-950">
                        <input
                          type="checkbox"
                          checked={form.restringir_tipos_marcacao_direta}
                          onChange={(e) =>
                            setForm((prev) => ({
                              ...prev,
                              restringir_tipos_marcacao_direta: e.target.checked,
                              tipos_marcacao_direta_ids: e.target.checked
                                ? prev.tipos_marcacao_direta_ids
                                : [],
                            }))
                          }
                          className="mt-0.5 h-4 w-4 accent-teal shrink-0"
                        />
                        <span>Restringir marcação direta somente aos tipos selecionados</span>
                      </label>
                      {form.restringir_tipos_marcacao_direta && (
                        <BuscaMultipla
                          itens={tiposMarcacaoOptions}
                          disponiveis={tiposMarcacaoAtivos}
                          selecionados={form.tipos_marcacao_direta_ids}
                          onChange={(ids) =>
                            setForm((prev) => ({ ...prev, tipos_marcacao_direta_ids: ids }))
                          }
                          placeholder="Buscar tipo de marcação por nome, código ou unidade…"
                          contagemLabel="tipo(s) de marcação autorizado(s)"
                          vazioTexto="Nenhum tipo de marcação encontrado"
                          dicaBusca="A busca considera nome, código e unidade."
                        />
                      )}
                    </div>

                    {/* Card 4: Filas de Procedimentos / TFD */}
                    <div className="rounded-2xl border border-amber-200 bg-amber-50/40 p-4 space-y-3">
                      <p className="font-display text-xs font-bold uppercase tracking-wide text-amber-950">
                        Filas de Procedimentos / TFD
                      </p>
                      <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-amber-950">
                        <input
                          type="checkbox"
                          checked={form.restringir_tipos_fila_tfd}
                          onChange={(e) =>
                            setForm((prev) => ({
                              ...prev,
                              restringir_tipos_fila_tfd: e.target.checked,
                              tipos_fila_tfd_ids: e.target.checked ? prev.tipos_fila_tfd_ids : [],
                            }))
                          }
                          className="mt-0.5 h-4 w-4 accent-teal shrink-0"
                        />
                        <span>Restringir filas de procedimentos/TFD somente às selecionadas</span>
                      </label>
                      {form.restringir_tipos_fila_tfd && (
                        <BuscaMultipla
                          itens={tiposFilaTfdOptions}
                          disponiveis={tiposFilaTfdAtivos}
                          selecionados={form.tipos_fila_tfd_ids}
                          onChange={(ids) =>
                            setForm((prev) => ({ ...prev, tipos_fila_tfd_ids: ids }))
                          }
                          placeholder="Buscar fila de procedimento por nome ou código…"
                          contagemLabel="fila(s) TFD autorizada(s)"
                          vazioTexto="Nenhuma fila de procedimento encontrada"
                          dicaBusca="A busca considera nome, código e sinônimos."
                        />
                      )}
                    </div>

                    {/* Card 5: Filas de Exames de Sangue / Lab */}
                    <div className="rounded-2xl border border-cyan-200 bg-cyan-50/40 p-4 space-y-3">
                      <p className="font-display text-xs font-bold uppercase tracking-wide text-cyan-950">
                        Filas de Exames de Sangue / Laboratório
                      </p>
                      <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-cyan-950">
                        <input
                          type="checkbox"
                          checked={form.restringir_tipos_fila_lab}
                          onChange={(e) =>
                            setForm((prev) => ({
                              ...prev,
                              restringir_tipos_fila_lab: e.target.checked,
                              tipos_fila_lab_ids: e.target.checked ? prev.tipos_fila_lab_ids : [],
                            }))
                          }
                          className="mt-0.5 h-4 w-4 accent-teal shrink-0"
                        />
                        <span>
                          Restringir filas de exames de sangue/lab somente às selecionadas
                        </span>
                      </label>
                      {form.restringir_tipos_fila_lab && (
                        <BuscaMultipla
                          itens={tiposFilaLabOptions}
                          disponiveis={tiposFilaLabAtivos}
                          selecionados={form.tipos_fila_lab_ids}
                          onChange={(ids) =>
                            setForm((prev) => ({ ...prev, tipos_fila_lab_ids: ids }))
                          }
                          placeholder="Buscar fila de laboratório por nome ou código…"
                          contagemLabel="fila(s) de laboratório autorizada(s)"
                          vazioTexto="Nenhuma fila de laboratório encontrada"
                          dicaBusca="A busca considera nome, código e sinônimos."
                        />
                      )}
                    </div>
                  </div>
                )}
              </div>

              {/* Rodapé do modal */}
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-sus-900/10 bg-sand/30 px-6 py-4 shrink-0">
                <div className="min-w-0 flex-1">
                  {erroModal && (
                    <p className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
                      {erroModal}
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => modalBackdrop.fecharProtegido()}
                    disabled={salvando}
                  >
                    Cancelar
                  </Button>
                  <Button type="button" onClick={salvar} disabled={salvando}>
                    {editId !== null ? (
                      <Pencil className="h-4 w-4" />
                    ) : (
                      <Plus className="h-4 w-4" />
                    )}
                    {salvando
                      ? "Salvando…"
                      : editId !== null
                        ? "Salvar Alterações"
                        : "Criar Tag / Perfil"}
                  </Button>
                </div>
              </div>
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
