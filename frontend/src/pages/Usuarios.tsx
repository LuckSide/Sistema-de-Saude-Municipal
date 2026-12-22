import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  AlertTriangle,
  BookmarkPlus,
  Building2,
  Copy,
  FlaskConical,
  KeyRound,
  Link2,
  Lock,
  Pencil,
  Plus,
  Search,
  Settings2,
  ShieldCheck,
  Stethoscope,
  Tags,
  Trash2,
  UserCheck,
  UserCog,
  Users,
  X,
} from "lucide-react";
import {
  createPerfilTag,
  createUsuario,
  deleteUsuario,
  fetchMedicos,
  fetchPerfisTags,
  fetchUnidadesSaude,
  fetchUsuarioConfiguracaoBase,
  fetchUsuarios,
  fetchUsuariosResumo,
  labsListar,
  labTiposMarcacaoPainel,
  resetSenhaUsuario,
  tfdEspecialidades,
  tfdTipos,
  updateUsuario,
  pagData,
  pagMeta,
  type EspecialidadeCat,
  type Laboratorio,
  type LabTipoMarcacaoDireta,
  type Medico,
  type Paciente,
  type PerfilTag,
  type PerfilTagConfiguracao,
  type TipoFila,
  type UnidadeSaude,
  type Usuario,
  type UsuariosResumo,
} from "../services/api";
import { Badge, Button, Card, Input, Label, Select, cn } from "../components/ui/primitives";
import { Combobox, type ComboOption } from "../components/ui/combobox";
import Paginacao from "../components/Paginacao";
import ExportarExcel from "../components/ExportarExcel";
import PermissoesTree from "../components/PermissoesTree";
import PerfisTagsManager from "../components/PerfisTagsManager";
import BuscaPacienteAutocomplete from "../components/BuscaPacienteAutocomplete";
import BuscaMultiplaMedicos from "../components/BuscaMultiplaMedicos";
import BuscaMultipla, { type ItemBuscaMultipla } from "../components/BuscaMultipla";
import { useConfirm } from "../components/ConfirmDialog";
import { useBackdropClose } from "../hooks/useBackdropClose";
import { ACOES, MODULOS, concedida, type Acao } from "../permissoes";

const ACAO_SET = new Set(ACOES.map((a) => a.id));

function sanitizarAcoes(raw: unknown): Record<string, Acao[]> {
  if (!raw || typeof raw !== "object") return {};
  const out: Record<string, Acao[]> = {};
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    if (!Array.isArray(v)) continue;
    out[k] = v.filter((a): a is Acao => typeof a === "string" && ACAO_SET.has(a as Acao));
  }
  return out;
}

function apenasDigitos(valor: string): string {
  return (valor || "").replace(/\D/g, "");
}

function sugerirUsername(nome: string): string {
  const limpo = nome
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (limpo.length === 0) return "";
  if (limpo.length === 1) return limpo[0].slice(0, 30);
  return `${limpo[0]}.${limpo[limpo.length - 1]}`.slice(0, 45);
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

const CORES_TAG_PADRAO = [
  "#0d9488",
  "#0284c7",
  "#4f46e5",
  "#7c3aed",
  "#db2777",
  "#d97706",
  "#059669",
  "#475569",
];

type Form = {
  username: string;
  nome: string;
  area: string;
  telas: string[];
  acoes: Record<string, Acao[]>;
  medico_id: string;
  unidade_saude_id: string;
  restringir_psf_unidade_medico: boolean;
  unidades_autorizadas_ids: number[];
  restringir_medicos_especificos: boolean;
  medicos_especificos_ids: number[];
  restringir_cbos: boolean;
  cbos_bloqueados: string[];
  restringir_tipos_marcacao_direta: boolean;
  tipos_marcacao_direta_ids: number[];
  restringir_tipos_fila_tfd: boolean;
  tipos_fila_tfd_ids: number[];
  restringir_tipos_fila_lab: boolean;
  tipos_fila_lab_ids: number[];
  laboratorio_id: string;
  paciente_id: string;
  permite_retroativo: boolean;
  gerenciar_lancamentos_terceiros: boolean;
  is_superuser: boolean;
  is_active: boolean;
};

function extrairConfiguracaoForm(f: Form): PerfilTagConfiguracao {
  return {
    area: (f.area === "ferramentas" ? "ferramentas" : "painel") as "painel" | "ferramentas",
    telas: [...f.telas],
    acoes: sanitizarAcoes(f.acoes),
    permite_retroativo: f.permite_retroativo,
    gerenciar_lancamentos_terceiros: f.gerenciar_lancamentos_terceiros,
    restringir_psf_unidade_medico: f.restringir_psf_unidade_medico,
    restringir_medicos_especificos: f.restringir_medicos_especificos,
    medicos_autorizados_ids: [...f.medicos_especificos_ids],
    restringir_cbos: f.restringir_cbos,
    cbos_bloqueados: Array.from(new Set(f.cbos_bloqueados.map(apenasDigitos).filter(Boolean))),
    restringir_tipos_marcacao_direta: f.restringir_tipos_marcacao_direta,
    tipos_marcacao_direta_ids: [...f.tipos_marcacao_direta_ids],
    restringir_tipos_fila_tfd: f.restringir_tipos_fila_tfd,
    tipos_fila_tfd_ids: [...f.tipos_fila_tfd_ids],
    restringir_tipos_fila_lab: f.restringir_tipos_fila_lab,
    tipos_fila_lab_ids: [...f.tipos_fila_lab_ids],
  };
}

function permissoesForamAlteradas(a: Form, b: Form): boolean {
  return JSON.stringify(extrairConfiguracaoForm(a)) !== JSON.stringify(extrairConfiguracaoForm(b));
}

const vazio: Form = {
  username: "",
  nome: "",
  area: "painel",
  telas: ["dashboard"],
  acoes: {},
  medico_id: "",
  unidade_saude_id: "",
  restringir_psf_unidade_medico: false,
  unidades_autorizadas_ids: [],
  restringir_medicos_especificos: false,
  medicos_especificos_ids: [],
  restringir_cbos: false,
  cbos_bloqueados: [],
  restringir_tipos_marcacao_direta: false,
  tipos_marcacao_direta_ids: [],
  restringir_tipos_fila_tfd: false,
  tipos_fila_tfd_ids: [],
  restringir_tipos_fila_lab: false,
  tipos_fila_lab_ids: [],
  laboratorio_id: "",
  paciente_id: "",
  permite_retroativo: true,
  gerenciar_lancamentos_terceiros: false,
  is_superuser: false,
  is_active: true,
};

function usuarioParaPaciente(u: Usuario): Paciente | null {
  if (!u.paciente_id) return null;
  return {
    id: u.paciente_id,
    nome: u.paciente_nome || u.nome || u.username,
    cpf: u.paciente_cpf || "",
    cns: u.paciente_cns || "",
    nascimento: u.paciente_nascimento ?? null,
    telefone: u.paciente_telefone || "",
    endereco: "",
    endereco_numero: "",
    bairro: "",
    cep: "",
    unidade_saude_id: u.unidade_saude_id ?? null,
    equipe_esf: "",
    acs_nome: "",
    observacoes: "",
  };
}

/** Interruptor liga/desliga no padrão dos demais cadastros do sistema. */
function ToggleRow({
  checked,
  onChange,
  label,
  hint,
  isSuperuserToggle = false,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  hint?: string;
  isSuperuserToggle?: boolean;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-2.5">
      <span className="relative mt-0.5 inline-flex shrink-0">
        <input
          type="checkbox"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
          className="peer sr-only"
        />
        <span
          className={cn(
            "block h-5 w-9 rounded-full transition",
            checked ? (isSuperuserToggle ? "bg-sus-900" : "bg-teal") : "bg-sus-900/20"
          )}
        />
        <span
          className={cn(
            "absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all",
            checked && "translate-x-4"
          )}
        />
      </span>
      <span className="min-w-0">
        <span className="block text-xs font-semibold text-sus-950">{label}</span>
        {hint && <span className="mt-0.5 block text-[11px] leading-snug text-ink/55">{hint}</span>}
      </span>
    </label>
  );
}

export default function Usuarios() {
  const { confirmar } = useConfirm();
  const [abaPagina, setAbaPagina] = useState<"usuarios" | "perfis">("usuarios");
  const [lista, setLista] = useState<Usuario[]>([]);
  const [usuariosBase, setUsuariosBase] = useState<Usuario[]>([]);
  const [resumo, setResumo] = useState<UsuariosResumo | null>(null);
  const [carregando, setCarregando] = useState(false);

  // Busca e filtros
  const [busca, setBusca] = useState("");
  const [filtroArea, setFiltroArea] = useState("");
  const [filtroPerfil, setFiltroPerfil] = useState("");
  const [filtroUnidade, setFiltroUnidade] = useState("");

  // Tags de perfil e clonagem de usuário base
  const [perfisTags, setPerfisTags] = useState<PerfilTag[]>([]);
  const [carregandoTags, setCarregandoTags] = useState(false);
  const [usuarioBaseId, setUsuarioBaseId] = useState("");
  const [carregandoBase, setCarregandoBase] = useState(false);
  const [tagAplicadaFeedback, setTagAplicadaFeedback] = useState("");

  // Mini-modal "Salvar como Nova Tag"
  const [modalNovaTag, setModalNovaTag] = useState(false);
  const [novaTagNome, setNovaTagNome] = useState("");
  const [novaTagDescricao, setNovaTagDescricao] = useState("");
  const [novaTagCor, setNovaTagCor] = useState("#0d9488");
  const [salvandoNovaTag, setSalvandoNovaTag] = useState(false);
  const [erroNovaTag, setErroNovaTag] = useState("");

  // Modal e formulário
  const [form, setForm] = useState<Form>(vazio);
  const [formSnapshot, setFormSnapshot] = useState<Form>(vazio);
  const [editId, setEditId] = useState<number | null>(null);
  const [editUserObj, setEditUserObj] = useState<Usuario | null>(null);
  const [pacienteVinculado, setPacienteVinculado] = useState<Paciente | null>(null);
  const [usernameEditadoManual, setUsernameEditadoManual] = useState(false);
  const [modal, setModal] = useState(false);
  const [abaModal, setAbaModal] = useState<"dados" | "modulos" | "restricoes">("dados");
  const [salvando, setSalvando] = useState(false);

  const modalDirty = useMemo(
    () => modal && JSON.stringify(form) !== JSON.stringify(formSnapshot),
    [modal, form, formSnapshot]
  );
  const modalBackdrop = useBackdropClose({
    onClose: () => fecharModal(),
    aberto: modal,
    isDirty: modalDirty,
  });

  const novaTagDirty = useMemo(
    () => modalNovaTag && (novaTagNome.trim() !== "" || novaTagDescricao.trim() !== ""),
    [modalNovaTag, novaTagNome, novaTagDescricao]
  );
  const novaTagBackdrop = useBackdropClose({
    onClose: () => fecharModalNovaTag(),
    aberto: modalNovaTag,
    isDirty: novaTagDirty,
  });

  useEffect(() => {
    if (modal || modalNovaTag) {
      document.body.style.overflow = "hidden";
      return () => {
        document.body.style.overflow = "";
      };
    }
  }, [modal, modalNovaTag]);

  const [erro, setErro] = useState("");
  const [erroModal, setErroModal] = useState("");
  const [ok, setOk] = useState("");
  const [temporaria, setTemporaria] = useState<{ user: string; senha: string } | null>(null);
  const [resetando, setResetando] = useState<number | null>(null);

  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [pages, setPages] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  const [medicos, setMedicos] = useState<Medico[]>([]);
  const [unidades, setUnidades] = useState<UnidadeSaude[]>([]);
  const [labs, setLabs] = useState<Laboratorio[]>([]);
  const [tiposMarcacao, setTiposMarcacao] = useState<LabTipoMarcacaoDireta[]>([]);
  const [tiposFila, setTiposFila] = useState<TipoFila[]>([]);
  const [especialidadesCbo, setEspecialidadesCbo] = useState<EspecialidadeCat[]>([]);

  async function carregarPerfisTags() {
    setCarregandoTags(true);
    try {
      const res = await fetchPerfisTags({ somente_ativos: true });
      const itens = Array.isArray(res) ? res : (res as { items?: PerfilTag[] })?.items ?? [];
      setPerfisTags(itens);
    } catch {
      setPerfisTags([]);
    } finally {
      setCarregandoTags(false);
    }
  }

  async function carregarUsuariosBase() {
    try {
      const res = await fetchUsuarios(1, 500);
      setUsuariosBase(pagData<Usuario>(res));
    } catch {
      // Fallback: mantém lista atual se falhar
    }
  }

  async function carregar(
    p = page,
    limite = pageSize,
    qVal = busca,
    areaVal = filtroArea,
    filtroVal = filtroPerfil,
    unidadeVal = filtroUnidade
  ) {
    setCarregando(true);
    try {
      const [r, res] = await Promise.all([
        fetchUsuarios(p, limite, {
          q: qVal.trim() || undefined,
          area: areaVal || undefined,
          filtro: filtroVal || undefined,
          unidade_id: unidadeVal ? Number(unidadeVal) : undefined,
        }),
        fetchUsuariosResumo().catch(() => null),
      ]);
      setLista(pagData<Usuario>(r));
      const m = pagMeta(r);
      setTotal(m.total);
      setPage(m.page);
      setPages(m.pages);
      if (res) setResumo(res);
    } catch {
      setErro("Falha ao carregar usuários.");
    } finally {
      setCarregando(false);
    }
  }

  useEffect(() => {
    carregar(1, pageSize, "", "", "", "").catch(() => setErro("Falha ao carregar usuários."));
    carregarPerfisTags();
    carregarUsuariosBase();
    fetchMedicos().then(setMedicos).catch(() => {});
    fetchUnidadesSaude().then(setUnidades).catch(() => {});
    labsListar().then(setLabs).catch(() => {});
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

  // Debounce na busca e filtros server-side
  const buscaMountRef = useRef(true);
  useEffect(() => {
    if (buscaMountRef.current) {
      buscaMountRef.current = false;
      return;
    }
    const t = setTimeout(() => {
      carregar(1, pageSize, busca, filtroArea, filtroPerfil, filtroUnidade);
    }, 250);
    return () => clearTimeout(t);
  }, [busca, filtroArea, filtroPerfil, filtroUnidade]);

  function selecionarPessoa(pac: Paciente | null) {
    setPacienteVinculado(pac);
    if (!pac) {
      setForm((f) => ({ ...f, paciente_id: "" }));
      return;
    }
    setForm((f) => {
      const proximoNome = !f.nome.trim() || (!editId && pacienteVinculado?.nome === f.nome)
        ? pac.nome
        : f.nome;
      const proximoUsername =
        !editId && !usernameEditadoManual
          ? sugerirUsername(pac.nome) || f.username
          : f.username;
      const proximaUnidade =
        !f.unidade_saude_id && pac.unidade_saude_id
          ? String(pac.unidade_saude_id)
          : f.unidade_saude_id;
      return {
        ...f,
        paciente_id: String(pac.id),
        nome: proximoNome,
        username: proximoUsername,
        unidade_saude_id: proximaUnidade,
      };
    });
  }

  async function salvar() {
    setErroModal("");
    setOk("");
    setTemporaria(null);

    if (!editId && !form.paciente_id) {
      setErroModal("Selecione a pessoa do município na lista de pacientes para vincular ao novo usuário.");
      return;
    }
    if (!form.username.trim()) {
      setErroModal("Usuário (login) é obrigatório.");
      return;
    }
    if (form.username.trim().length < 3) {
      setErroModal("Usuário (login) deve ter ao menos 3 caracteres.");
      return;
    }
    if (form.telas.length === 0) {
      setErroModal("Selecione ao menos 1 tela permitida.");
      return;
    }
    if (form.restringir_medicos_especificos && form.medicos_especificos_ids.length === 0) {
      setErroModal("Selecione ao menos um profissional autorizado para ativar a restrição por profissionais específicos.");
      setAbaModal("restricoes");
      return;
    }
    if (form.restringir_cbos && form.cbos_bloqueados.length === 0) {
      setErroModal("Selecione ao menos um CBO bloqueado para ativar a trava por CBO.");
      setAbaModal("restricoes");
      return;
    }
    if (form.restringir_tipos_marcacao_direta && form.tipos_marcacao_direta_ids.length === 0) {
      setErroModal("Selecione ao menos um tipo de marcação direta autorizado para ativar a restrição.");
      setAbaModal("restricoes");
      return;
    }
    if (form.restringir_tipos_fila_tfd && form.tipos_fila_tfd_ids.length === 0) {
      setErroModal("Selecione ao menos um tipo de fila de procedimentos/TFD autorizado para ativar a restrição.");
      setAbaModal("restricoes");
      return;
    }
    if (form.restringir_tipos_fila_lab && form.tipos_fila_lab_ids.length === 0) {
      setErroModal("Selecione ao menos um tipo de fila de laboratório autorizado para ativar a restrição.");
      setAbaModal("restricoes");
      return;
    }
    if (form.restringir_psf_unidade_medico && form.unidades_autorizadas_ids.length === 0 && !form.unidade_saude_id) {
      setErroModal("Selecione ao menos uma unidade de saúde (PSF) para ativar o bloqueio por unidade.");
      setAbaModal("restricoes");
      return;
    }

    const unidadesAutorizadasFinal = form.restringir_psf_unidade_medico
      ? (form.unidades_autorizadas_ids.length > 0
          ? form.unidades_autorizadas_ids
          : form.unidade_saude_id
          ? [Number(form.unidade_saude_id)]
          : [])
      : [];

    const cbosBloqueadosFinal = Array.from(
      new Set(form.cbos_bloqueados.map(apenasDigitos).filter(Boolean))
    );

    setSalvando(true);
    try {
      if (editId) {
        await updateUsuario(editId, {
          username: form.username.trim().toLowerCase(),
          nome: form.nome,
          area: form.area,
          telas: form.telas,
          acoes: sanitizarAcoes(form.acoes),
          medico_id: form.medico_id ? Number(form.medico_id) : null,
          unidade_saude_id: form.unidade_saude_id
            ? Number(form.unidade_saude_id)
            : (unidadesAutorizadasFinal[0] ?? null),
          restringir_psf_unidade_medico: Boolean(form.restringir_psf_unidade_medico && unidadesAutorizadasFinal.length > 0),
          unidades_autorizadas_ids: unidadesAutorizadasFinal,
          restringir_medicos_especificos: form.restringir_medicos_especificos,
          medicos_especificos_ids: form.medicos_especificos_ids,
          restringir_cbos: form.restringir_cbos,
          cbos_bloqueados: cbosBloqueadosFinal,
          restringir_tipos_marcacao_direta: form.restringir_tipos_marcacao_direta,
          tipos_marcacao_direta_ids: form.tipos_marcacao_direta_ids,
          restringir_tipos_fila_tfd: form.restringir_tipos_fila_tfd,
          tipos_fila_tfd_ids: form.tipos_fila_tfd_ids,
          restringir_tipos_fila_lab: form.restringir_tipos_fila_lab,
          tipos_fila_lab_ids: form.tipos_fila_lab_ids,
          laboratorio_id: form.laboratorio_id ? Number(form.laboratorio_id) : null,
          paciente_id: form.paciente_id ? Number(form.paciente_id) : null,
          permite_retroativo: form.permite_retroativo,
          gerenciar_lancamentos_terceiros: form.gerenciar_lancamentos_terceiros,
          is_superuser: form.is_superuser,
          is_active: form.is_active,
        });
        setOk(`Usuário ${form.username} atualizado com sucesso.`);
        fecharModal();
      } else {
        const { medico_id, unidade_saude_id, laboratorio_id, paciente_id, ...resto } = form;
        const r = await createUsuario({
          ...resto,
          restringir_cbos: form.restringir_cbos,
          cbos_bloqueados: cbosBloqueadosFinal,
          medico_id: medico_id ? Number(medico_id) : null,
          unidade_saude_id: unidade_saude_id
            ? Number(unidade_saude_id)
            : (unidadesAutorizadasFinal[0] ?? null),
          restringir_psf_unidade_medico: Boolean(resto.restringir_psf_unidade_medico && unidadesAutorizadasFinal.length > 0),
          unidades_autorizadas_ids: unidadesAutorizadasFinal,
          laboratorio_id: laboratorio_id ? Number(laboratorio_id) : null,
          paciente_id: paciente_id ? Number(paciente_id) : null,
          gerar_temporaria: true,
        });
        const senha = (r as unknown as { senha_temporaria?: string }).senha_temporaria ?? "";
        setTemporaria({ user: form.username.trim(), senha });
        setOk(`Conta ${form.username.trim()} criada e vinculada com senha temporária.`);
        fecharModal();
      }
      await Promise.all([
        carregar(page, pageSize, busca, filtroArea, filtroPerfil, filtroUnidade),
        carregarUsuariosBase(),
      ]);
    } catch (e: unknown) {
      const msg =
        (e as { response?: { data?: { detail?: string } } }).response?.data
          ?.detail ?? "Erro ao salvar.";
      setErroModal(msg);
    } finally {
      setSalvando(false);
    }
  }

  /**
   * Aplica exclusivamente permissões e travas operacionais no formulário,
   * preservando integralmente os campos pessoais e de vínculo do usuário.
   */
  function aplicarConfiguracaoNoForm(cfg: PerfilTagConfiguracao) {
    setForm((f) => ({
      ...f,
      area: cfg.area || f.area,
      telas: Array.isArray(cfg.telas) ? [...cfg.telas] : f.telas,
      acoes: sanitizarAcoes(cfg.acoes),
      permite_retroativo:
        cfg.permite_retroativo !== undefined ? Boolean(cfg.permite_retroativo) : f.permite_retroativo,
      gerenciar_lancamentos_terceiros:
        cfg.gerenciar_lancamentos_terceiros !== undefined
          ? Boolean(cfg.gerenciar_lancamentos_terceiros)
          : f.gerenciar_lancamentos_terceiros,
      restringir_psf_unidade_medico: Boolean(cfg.restringir_psf_unidade_medico),
      restringir_medicos_especificos: Boolean(cfg.restringir_medicos_especificos),
      medicos_especificos_ids: [...(cfg.medicos_autorizados_ids ?? [])],
      restringir_cbos: Boolean(cfg.restringir_cbos),
      cbos_bloqueados: [...(cfg.cbos_bloqueados ?? [])],
      restringir_tipos_marcacao_direta: Boolean(cfg.restringir_tipos_marcacao_direta),
      tipos_marcacao_direta_ids: [...(cfg.tipos_marcacao_direta_ids ?? [])],
      restringir_tipos_fila_tfd: Boolean(cfg.restringir_tipos_fila_tfd),
      tipos_fila_tfd_ids: [...(cfg.tipos_fila_tfd_ids ?? [])],
      restringir_tipos_fila_lab: Boolean(cfg.restringir_tipos_fila_lab),
      tipos_fila_lab_ids: [...(cfg.tipos_fila_lab_ids ?? [])],
    }));
  }

  function aplicarPerfilTag(tag: PerfilTag) {
    setErroModal("");
    aplicarConfiguracaoNoForm(tag);
    setTagAplicadaFeedback(
      `Tag "${tag.nome}" aplicada: permissões e restrições preenchidas (ajuste livremente antes de salvar).`
    );
  }

  async function selecionarUsuarioBase(novoId: string) {
    setErroModal("");
    if (!novoId) {
      setUsuarioBaseId("");
      return;
    }

    if (permissoesForamAlteradas(form, formSnapshot)) {
      const confirmado = await confirmar({
        titulo: "Sobrescrever permissões e restrições?",
        descricao:
          "Você já alterou permissões ou travas manualmente neste formulário. Deseja substituí-las pela configuração do usuário selecionado? (Dados pessoais e vínculos serão mantidos.)",
        textoConfirmar: "Sobrescrever",
        variante: "warning",
      });
      if (!confirmado) return;
    }

    setCarregandoBase(true);
    try {
      const cfg = await fetchUsuarioConfiguracaoBase(Number(novoId));
      aplicarConfiguracaoNoForm(cfg);
      setUsuarioBaseId(novoId);
      const baseUser = usuariosBase.find((u) => String(u.id) === novoId) || lista.find((u) => String(u.id) === novoId);
      const nomeBase = baseUser ? baseUser.nome || baseUser.username : `#${novoId}`;
      setTagAplicadaFeedback(
        `Configuração de acesso copiada de "${nomeBase}" (campos pessoais e vínculos preservados).`
      );
    } catch (e: unknown) {
      const msg =
        (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ??
        "Falha ao carregar configuração base do usuário selecionado.";
      setErroModal(msg);
    } finally {
      setCarregandoBase(false);
    }
  }

  function abrirModalNovaTag() {
    setErroNovaTag("");
    setNovaTagNome("");
    setNovaTagDescricao("");
    setNovaTagCor("#0d9488");
    setModalNovaTag(true);
  }

  function fecharModalNovaTag() {
    setModalNovaTag(false);
    setNovaTagNome("");
    setNovaTagDescricao("");
    setNovaTagCor("#0d9488");
    setErroNovaTag("");
  }

  async function salvarNovaTag() {
    setErroNovaTag("");
    if (!novaTagNome.trim()) {
      setErroNovaTag("Informe um nome para a nova tag.");
      return;
    }
    if (form.telas.length === 0) {
      setErroNovaTag("Selecione ao menos 1 tela permitida antes de salvar como tag.");
      return;
    }
    setSalvandoNovaTag(true);
    try {
      const criada = await createPerfilTag({
        nome: novaTagNome.trim(),
        descricao: novaTagDescricao.trim() || undefined,
        cor: novaTagCor || "#0d9488",
        ativo: true,
        ...extrairConfiguracaoForm(form),
      });
      await carregarPerfisTags();
      setTagAplicadaFeedback(`Nova tag "${criada?.nome || novaTagNome.trim()}" salva e adicionada à lista.`);
      fecharModalNovaTag();
    } catch (e: unknown) {
      const msg =
        (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ??
        "Erro ao salvar nova tag.";
      setErroNovaTag(msg);
    } finally {
      setSalvandoNovaTag(false);
    }
  }

  function abrirModal(u?: Usuario) {
    setErroModal("");
    setOk("");
    setTemporaria(null);
    setUsuarioBaseId("");
    setTagAplicadaFeedback("");
    carregarPerfisTags();
    let proximoForm: Form = vazio;
    if (u) {
      setEditId(u.id);
      setEditUserObj(u);
      setPacienteVinculado(usuarioParaPaciente(u));
      setUsernameEditadoManual(true);
      proximoForm = {
        username: u.username,
        nome: u.nome,
        area: u.area,
        telas: u.telas,
        acoes: sanitizarAcoes(u.acoes),
        medico_id: u.medico_id ? String(u.medico_id) : "",
        unidade_saude_id: u.unidade_saude_id ? String(u.unidade_saude_id) : "",
        restringir_psf_unidade_medico: Boolean(u.restringir_psf_unidade_medico),
        unidades_autorizadas_ids:
          (u.unidades_autorizadas_ids && u.unidades_autorizadas_ids.length > 0)
            ? u.unidades_autorizadas_ids
            : (u.unidade_saude_id && u.restringir_psf_unidade_medico ? [u.unidade_saude_id] : []),
        restringir_medicos_especificos: Boolean(u.restringir_medicos_especificos),
        medicos_especificos_ids: u.medicos_especificos_ids ?? [],
        restringir_cbos: Boolean(u.restringir_cbos),
        cbos_bloqueados: u.cbos_bloqueados ?? [],
        restringir_tipos_marcacao_direta: Boolean(u.restringir_tipos_marcacao_direta),
        tipos_marcacao_direta_ids: u.tipos_marcacao_direta_ids ?? [],
        restringir_tipos_fila_tfd: Boolean(u.restringir_tipos_fila_tfd),
        tipos_fila_tfd_ids: u.tipos_fila_tfd_ids ?? [],
        restringir_tipos_fila_lab: Boolean(u.restringir_tipos_fila_lab),
        tipos_fila_lab_ids: u.tipos_fila_lab_ids ?? [],
        laboratorio_id: u.laboratorio_id ? String(u.laboratorio_id) : "",
        paciente_id: u.paciente_id ? String(u.paciente_id) : "",
        permite_retroativo: u.permite_retroativo !== false,
        gerenciar_lancamentos_terceiros: Boolean(u.gerenciar_lancamentos_terceiros),
        is_superuser: u.is_superuser,
        is_active: u.is_active,
      };
    } else {
      setEditId(null);
      setEditUserObj(null);
      setPacienteVinculado(null);
      setUsernameEditadoManual(false);
    }
    setForm(proximoForm);
    setFormSnapshot(proximoForm);
    setAbaModal("dados");
    setModal(true);
  }

  function fecharModal() {
    setModal(false);
    setEditId(null);
    setEditUserObj(null);
    setPacienteVinculado(null);
    setUsernameEditadoManual(false);
    setUsuarioBaseId("");
    setTagAplicadaFeedback("");
    fecharModalNovaTag();
    setForm(vazio);
    setFormSnapshot(vazio);
    setErroModal("");
  }

  async function resetar(u: Usuario) {
    const confirmado = await confirmar({
      titulo: `Resetar senha de ${u.username}`,
      descricao: `Deseja gerar uma senha temporária para o usuário ${u.username}? O usuário deverá alterá-la no próximo login.`,
      textoConfirmar: "Gerar Senha Temporária",
      variante: "warning",
    });
    if (!confirmado) return;
    setResetando(u.id);
    setErro("");
    setOk("");
    setTemporaria(null);
    try {
      const r = await resetSenhaUsuario(u.id);
      setTemporaria({ user: u.username, senha: r.senha_temporaria });
      setOk(`Senha de ${u.username} resetada. Entregue a senha temporária ao operador.`);
      await carregar(page, pageSize, busca, filtroArea, filtroPerfil, filtroUnidade);
    } catch (e: unknown) {
      const msg =
        (e as { response?: { data?: { detail?: string } } }).response?.data
          ?.detail ?? "Erro ao resetar senha.";
      setErro(msg);
    } finally {
      setResetando(null);
    }
  }

  function copiar(s: string) {
    navigator.clipboard?.writeText(s).catch(() => {});
  }

  async function excluir(id: number) {
    const userObj = lista.find((x) => x.id === id);
    const confirmado = await confirmar({
      titulo: "Excluir usuário",
      descricao: `Deseja realmente excluir permanentemente a conta de ${userObj?.username || "usuário"}?`,
      textoConfirmar: "Sim, Excluir",
      variante: "danger",
    });
    if (!confirmado) return;
    try {
      await deleteUsuario(id);
      if (editId === id) fecharModal();
      setOk("Usuário excluído.");
      await carregar(page, pageSize, busca, filtroArea, filtroPerfil, filtroUnidade);
    } catch (e: unknown) {
      const msg =
        (e as { response?: { data?: { detail?: string } } }).response?.data
          ?.detail ?? "Erro ao excluir.";
      setErro(msg);
    }
  }

  const temFiltroAtivo = !!(busca.trim() || filtroArea || filtroPerfil || filtroUnidade);
  const unidadesPorId = useMemo(
    () => new Map(unidades.map((u) => [u.id, u.nome])),
    [unidades]
  );
  const filtroUnidadeOptions = useMemo<ComboOption[]>(
    () =>
      unidades.map((u) => ({
        value: String(u.id),
        label: u.nome,
        sub: [u.cnes ? `CNES ${u.cnes}` : "", u.municipio, u.ativo === false ? "inativa" : ""]
          .filter(Boolean)
          .join(" · "),
        keywords: [u.cnes, u.municipio, u.bairro].filter(Boolean).join(" "),
      })),
    [unidades]
  );
  const labsPorId = useMemo(
    () => new Map(labs.map((l) => [l.id, l.nome])),
    [labs]
  );
  const medicosPorId = useMemo(
    () => new Map(medicos.map((m) => [m.id, m.nome])),
    [medicos]
  );
  const tiposMarcacaoPorId = useMemo(
    () => new Map(tiposMarcacao.map((t) => [t.id, t.nome])),
    [tiposMarcacao]
  );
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
      tiposMarcacaoOptions.filter((opcao) => {
        const original = tiposMarcacao.find((t) => t.id === opcao.id);
        return original?.ativo !== false;
      }),
    [tiposMarcacaoOptions, tiposMarcacao]
  );

  const tiposFilaTfd = useMemo(
    () =>
      tiposFila.filter((t) => {
        const c = (t.tipo_fila || "").toUpperCase();
        // Espelhos de marcação direta (SECRETARIA, Pré-Natal, CAPS) não são
        // filas TFD: a restrição deles é o card de Marcação Direta abaixo.
        return c !== "EXAME_LABORATORIAL" && c !== "MARCACAO_DIRETA";
      }),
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
      tiposFilaTfdOptions.filter((opcao) => {
        const orig = tiposFilaTfd.find((t) => t.id === opcao.id);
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
      tiposFilaLabOptions.filter((opcao) => {
        const orig = tiposFilaLab.find((t) => t.id === opcao.id);
        return orig?.ativo !== false;
      }),
    [tiposFilaLabOptions, tiposFilaLab]
  );

  // Catálogo de CBOs para seleção (códigos de 6 dígitos, sem duplicatas).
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

  const qtdRestricoesAtivas =
    (form.restringir_psf_unidade_medico ? 1 : 0) +
    (form.restringir_medicos_especificos ? 1 : 0) +
    (form.restringir_cbos ? 1 : 0) +
    (form.restringir_tipos_marcacao_direta ? 1 : 0) +
    (form.restringir_tipos_fila_tfd ? 1 : 0) +
    (form.restringir_tipos_fila_lab ? 1 : 0);

  // Telas de lançamento que usam tipo de marcação direta.
  const usaMarcacaoDireta = useMemo(
    () =>
      ["lab_marcacao", "lab_agenda", "lab_vagas"].some((tela) =>
        form.telas.includes(tela)
      ),
    [form.telas]
  );
  const mostraRestricaoTipos =
    usaMarcacaoDireta ||
    form.restringir_tipos_marcacao_direta ||
    form.tipos_marcacao_direta_ids.length > 0;

  const medicoOptions = useMemo<ComboOption[]>(
    () =>
      medicos
        .filter((m) => m.ativo || String(m.id) === form.medico_id)
        .map((m) => ({
          value: String(m.id),
          label: m.nome,
          sub: [m.crm ? `CRM ${m.crm}` : "", m.especialidade].filter(Boolean).join(" · "),
          keywords: [m.crm, m.especialidade, m.especialidades, m.cbo_descricao]
            .filter(Boolean)
            .join(" "),
        })),
    [medicos, form.medico_id]
  );
  const unidadeOptions = useMemo<ComboOption[]>(
    () =>
      unidades
        .filter((u) => u.ativo || String(u.id) === form.unidade_saude_id)
        .map((u) => ({
          value: String(u.id),
          label: u.nome,
          sub: [u.cnes ? `CNES ${u.cnes}` : "", u.municipio].filter(Boolean).join(" · "),
          keywords: [u.cnes, u.municipio, u.bairro].filter(Boolean).join(" "),
        })),
    [unidades, form.unidade_saude_id]
  );
  const unidadesBuscaItens = useMemo<ItemBuscaMultipla[]>(
    () =>
      unidades
        .filter((u) => u.ativo || form.unidades_autorizadas_ids.includes(u.id))
        .map((u) => ({
          id: u.id,
          titulo: u.nome,
          subtitulo: [u.cnes ? `CNES ${u.cnes}` : "", u.municipio].filter(Boolean).join(" · "),
          busca: [u.cnes, u.municipio, u.bairro].filter(Boolean).join(" "),
        })),
    [unidades, form.unidades_autorizadas_ids]
  );
  const labOptions = useMemo<ComboOption[]>(
    () =>
      labs
        .filter((l) => l.ativo || String(l.id) === form.laboratorio_id)
        .map((l) => ({
          value: String(l.id),
          label: l.nome,
          sub: l.cnpj ? `CNPJ ${l.cnpj}` : "",
          keywords: l.cnpj || "",
        })),
    [labs, form.laboratorio_id]
  );
  const usuarioBaseOptions = useMemo<ComboOption[]>(() => {
    const fonte = usuariosBase.length > 0 ? usuariosBase : lista;
    return fonte
      .filter((u) => u.id !== editId)
      .map((u) => ({
        value: String(u.id),
        label: u.nome ? `${u.nome} (${u.username})` : u.username,
        sub: `${u.area} · ${u.is_superuser ? "Superuser" : `${u.telas?.length ?? 0} tela(s)`}`,
        keywords: [u.username, u.nome, u.area].filter(Boolean).join(" "),
      }));
  }, [usuariosBase, lista, editId]);

  return (
    <div className="space-y-5">
      {/* Cabeçalho alinhado à identidade visual do sistema */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="rounded-xl bg-teal/10 p-2.5 text-teal">
            <UserCog className="h-6 w-6" />
          </div>
          <div>
            <h1 className="font-display text-2xl font-extrabold text-sus-950">
              Usuários e Acessos
            </h1>
            <p className="mt-0.5 text-sm text-ink/60">
              Contas vinculadas a moradores cadastrados no município, lotação operacional e permissões granulares por tela.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-xl border border-sus-900/10 bg-sand/50 p-1">
            <button
              type="button"
              onClick={() => {
                setAbaPagina("usuarios");
                carregarPerfisTags();
              }}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition",
                abaPagina === "usuarios"
                  ? "bg-sus-900 text-white shadow-xs"
                  : "text-ink/70 hover:text-sus-950"
              )}
            >
              <Users className="h-3.5 w-3.5" />
              Usuários
            </button>
            <button
              type="button"
              onClick={() => setAbaPagina("perfis")}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition",
                abaPagina === "perfis"
                  ? "bg-sus-900 text-white shadow-xs"
                  : "text-ink/70 hover:text-sus-950"
              )}
            >
              <Tags className="h-3.5 w-3.5" />
              Perfis / Tags de Acesso
            </button>
          </div>
          {abaPagina === "usuarios" && (
            <>
              <ExportarExcel url="/api/usuarios/exportar" arquivo="usuarios" />
              <Button onClick={() => abrirModal()}>
                <Plus className="h-4 w-4" /> Novo Usuário
              </Button>
            </>
          )}
        </div>
      </div>

      {abaPagina === "perfis" ? (
        <PerfisTagsManager />
      ) : (
        <>
      {/* Cards de resumo ocupando toda a largura */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Card
          onClick={() => setFiltroPerfil("")}
          className={cn(
            "cursor-pointer p-4 transition hover:border-sus-700/30",
            filtroPerfil === "" && "ring-2 ring-sus-900/15"
          )}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-ink/55">Total de Contas</span>
            <Users className="h-4 w-4 text-sus-800" />
          </div>
          <p className="mt-1.5 font-display text-2xl font-extrabold text-sus-950">
            {resumo ? resumo.total : total}
          </p>
          <p className="mt-0.5 text-xs text-ink/55">
            {resumo ? `${resumo.ativos} ativas · ${resumo.inativos} inativas` : "Cadastradas no sistema"}
          </p>
        </Card>

        <Card
          onClick={() => setFiltroPerfil(filtroPerfil === "superuser" ? "" : "superuser")}
          className={cn(
            "cursor-pointer p-4 transition hover:border-sus-700/30",
            filtroPerfil === "superuser" && "border-sus-900 ring-2 ring-sus-900/15"
          )}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-ink/55">Superusuários</span>
            <ShieldCheck className="h-4 w-4 text-sus-900" />
          </div>
          <p className="mt-1.5 font-display text-2xl font-extrabold text-sus-950">
            {resumo ? resumo.superusers : "—"}
          </p>
          <p className="mt-0.5 text-xs text-ink/55">Acesso administrativo total</p>
        </Card>

        <Card
          onClick={() => setFiltroPerfil(filtroPerfil === "com_vinculo" ? "" : "com_vinculo")}
          className={cn(
            "cursor-pointer p-4 transition hover:border-teal/40",
            filtroPerfil === "com_vinculo" && "border-teal ring-2 ring-teal/20"
          )}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-ink/55">Pessoa Vinculada</span>
            <UserCheck className="h-4 w-4 text-teal" />
          </div>
          <p className="mt-1.5 font-display text-2xl font-extrabold text-teal">
            {resumo ? resumo.com_vinculo : "—"}
          </p>
          <p className="mt-0.5 text-xs text-ink/55">Ligadas ao cadastro municipal</p>
        </Card>

        <Card
          onClick={() => setFiltroPerfil(filtroPerfil === "sem_vinculo" ? "" : "sem_vinculo")}
          className={cn(
            "cursor-pointer p-4 transition hover:border-amber-400/60",
            filtroPerfil === "sem_vinculo" && "border-amber-400 bg-amber-50/40 ring-2 ring-amber-400/20"
          )}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-ink/55">Sem Vínculo</span>
            <Link2 className="h-4 w-4 text-amber-600" />
          </div>
          <p className="mt-1.5 font-display text-2xl font-extrabold text-amber-700">
            {resumo ? resumo.sem_vinculo : "—"}
          </p>
          <p className="mt-0.5 text-xs text-ink/55">Clique para filtrar e vincular</p>
        </Card>
      </div>

      {erro && !modal && (
        <div className="flex items-center justify-between rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm font-medium text-red-800">
          <span>{erro}</span>
          <button onClick={() => setErro("")} className="text-red-500 hover:text-red-700">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {ok && (
        <div className="flex items-center justify-between rounded-xl border border-teal/25 bg-teal/10 px-4 py-3 text-sm font-medium text-sus-950">
          <span>{ok}</span>
          <button onClick={() => setOk("")} className="text-sus-800/60 hover:text-sus-950">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {temporaria && (
        <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm shadow-sm">
          <KeyRound className="h-4 w-4 text-amber-700" />
          <span className="font-semibold text-amber-900">
            Senha temporária de {temporaria.user}:
          </span>
          <code className="rounded-lg bg-white px-2.5 py-1 font-mono text-sm font-bold text-sus-950 ring-1 ring-amber-200">
            {temporaria.senha}
          </code>
          <button
            onClick={() => copiar(temporaria.senha)}
            className="inline-flex items-center gap-1 rounded-lg bg-amber-100 px-2.5 py-1 text-xs font-bold text-amber-900 hover:bg-amber-200"
          >
            <Copy className="h-3.5 w-3.5" /> Copiar
          </button>
          <button
            onClick={() => setTemporaria(null)}
            className="ml-auto rounded-lg px-2 py-1 text-xs font-semibold text-amber-700 hover:bg-amber-100"
          >
            Ocultar (não exibe novamente)
          </button>
        </div>
      )}

      {/* Barra de busca e filtros ocupando toda a largura */}
      <Card className="p-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[260px] flex-1">
            <Label>Buscar conta ou pessoa</Label>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/45" />
              <Input
                value={busca}
                onChange={(e) => setBusca(e.target.value)}
                placeholder="Buscar por usuário (login), nome, CPF ou CNS da pessoa…"
                className="pl-10 pr-9"
              />
              {busca && (
                <button
                  type="button"
                  onClick={() => setBusca("")}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-ink/45 hover:text-ink"
                  aria-label="Limpar busca"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>
          </div>

          <div className="w-full sm:w-52">
            <Label>Perfil / Vínculo</Label>
            <Select value={filtroPerfil} onChange={(e) => setFiltroPerfil(e.target.value)}>
              <option value="">Todos os usuários</option>
              <option value="com_vinculo">Com pessoa vinculada</option>
              <option value="sem_vinculo">Sem vínculo (pendente)</option>
              <option value="ativos">Apenas ativos</option>
              <option value="inativos">Apenas inativos</option>
              <option value="superuser">Superusuários</option>
              <option value="medicos">Profissionais vinculados</option>
            </Select>
          </div>

          <div className="w-full sm:w-64">
            <Label>PSF / Unidade</Label>
            <Combobox
              value={filtroUnidade}
              onChange={setFiltroUnidade}
              options={filtroUnidadeOptions}
              placeholder="Todas as unidades"
              allLabel="Todas as unidades"
              searchPlaceholder="Buscar PSF por nome, CNES ou município…"
              emptyText="Nenhuma unidade encontrada"
            />
            <p className="mt-1 text-[11px] text-ink/50">
              Contas lotadas ou autorizadas nesta unidade.
            </p>
          </div>

          {temFiltroAtivo && (
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                setBusca("");
                setFiltroArea("");
                setFiltroPerfil("");
                setFiltroUnidade("");
              }}
            >
              <X className="h-4 w-4" /> Limpar
            </Button>
          )}
        </div>
      </Card>

      {/* Tabela ampla de contas */}
      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-sus-900/10 bg-sand text-xs uppercase tracking-wide text-sus-900/65">
                <th className="px-4 py-3.5">Usuário</th>
                <th className="px-4 py-3.5">Pessoa do Município (Cadastro)</th>
                <th className="px-4 py-3.5">Lotação / Vínculos</th>
                <th className="px-4 py-3.5">Módulos e Permissões</th>
                <th className="px-4 py-3.5">Status</th>
                <th className="px-4 py-3.5 text-right">Ações</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-sus-900/5">
              {lista.map((u) => {
                const unidadeNome =
                  u.unidade_saude_nome || (u.unidade_saude_id ? unidadesPorId.get(u.unidade_saude_id) : undefined);
                const labNome =
                  u.laboratorio_nome || (u.laboratorio_id ? labsPorId.get(u.laboratorio_id) : undefined);
                const medicoNome = u.medico_id ? medicosPorId.get(u.medico_id) : undefined;
                const medicosEspNomes = u.restringir_medicos_especificos
                  ? (u.medicos_especificos_nomes?.length
                      ? u.medicos_especificos_nomes
                      : (u.medicos_especificos_ids ?? []).map(
                          (id) => medicosPorId.get(id) || `Profissional #${id}`
                        ))
                  : [];
                const tiposEspNomes = u.restringir_tipos_marcacao_direta
                  ? (u.tipos_marcacao_direta_nomes?.length
                      ? u.tipos_marcacao_direta_nomes
                      : (u.tipos_marcacao_direta_ids ?? []).map(
                          (id) => tiposMarcacaoPorId.get(id) || `Tipo #${id}`
                        ))
                  : [];
                const modulosResumo = u.is_superuser ? [] : resumirModulos(u.telas);

                return (
                  <tr key={u.id} className="transition hover:bg-sand/35">
                    <td className="px-4 py-3.5 align-top">
                      <div className="flex items-start gap-3">
                        <div
                          className={cn(
                            "grid h-9 w-9 shrink-0 place-items-center rounded-full font-display text-sm font-bold",
                            u.is_superuser
                              ? "bg-sus-900 text-white"
                              : u.is_active
                                ? "bg-teal/15 text-teal"
                                : "bg-slate-200 text-slate-600"
                          )}
                        >
                          {(u.nome || u.username || "?").slice(0, 1).toUpperCase()}
                        </div>
                        <div className="min-w-0">
                          <p className="font-semibold text-sus-950">{u.username}</p>
                          <p className="text-xs text-ink/60">{u.nome || "Sem nome informado"}</p>
                        </div>
                      </div>
                    </td>

                    <td className="px-4 py-3.5 align-top">
                      {u.paciente_id ? (
                        <div className="space-y-0.5">
                          <div className="flex items-center gap-1.5">
                            <UserCheck className="h-3.5 w-3.5 shrink-0 text-teal" />
                            <span className="font-semibold text-sus-950">
                              {u.paciente_nome || `Pessoa #${u.paciente_id}`}
                            </span>
                          </div>
                          <p className="font-mono text-[11px] text-ink/55">
                            {u.paciente_cpf ? `CPF: ${u.paciente_cpf}` : "Sem CPF"}
                            {u.paciente_cns ? ` · CNS: ${u.paciente_cns}` : ""}
                          </p>
                        </div>
                      ) : (
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant="warning">Sem vínculo com pessoa</Badge>
                          <button
                            type="button"
                            onClick={() => abrirModal(u)}
                            className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-white px-2 py-0.5 text-[11px] font-semibold text-amber-800 hover:bg-amber-50"
                          >
                            <Link2 className="h-3 w-3" /> Vincular
                          </button>
                        </div>
                      )}
                    </td>

                    <td className="px-4 py-3.5 align-top">
                      <div className="flex flex-wrap gap-1.5">
                        {unidadeNome && (
                          <span className="inline-flex items-center rounded-md bg-teal/10 px-2 py-0.5 text-[11px] font-semibold text-teal">
                            <Building2 className="h-3 w-3 shrink-0" /> {unidadeNome}
                          </span>
                        )}
                        {(u.unidades_autorizadas_nomes?.length ?? 0) > 0 && (
                          <span
                            className="inline-flex items-center gap-1 rounded-md border border-sus-900/10 bg-sand px-2 py-0.5 text-[11px] font-semibold text-sus-900"
                            title={(u.unidades_autorizadas_nomes ?? []).join(", ")}
                          >
                            <Lock className="h-3 w-3" />
                            {(u.unidades_autorizadas_nomes ?? []).length} unidade(s) autorizada(s)
                          </span>
                        )}
                        {labNome && (
                          <span className="inline-flex items-center rounded-md border border-purple-200 bg-purple-50 px-2 py-0.5 text-[11px] font-semibold text-purple-700">
                            <FlaskConical className="h-3 w-3 shrink-0" /> {labNome}
                          </span>
                        )}
                        {u.medico_id && (
                          <span className="inline-flex items-center rounded-md border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] font-semibold text-sky-800">
                            <Stethoscope className="h-3 w-3 shrink-0" /> {medicoNome || `Profissional #${u.medico_id}`}
                          </span>
                        )}
                        {u.restringir_medicos_especificos && (
                          <span
                            className="inline-flex items-center gap-1 rounded-md border border-sus-900/10 bg-sand px-2 py-0.5 text-[11px] font-semibold text-sus-900"
                            title={medicosEspNomes.join(", ") || "Profissionais autorizados"}
                          >
                            <Lock className="h-3 w-3" />
                            {medicosEspNomes.length} profissional(is) autorizado(s)
                          </span>
                        )}
                        {u.restringir_cbos && (
                          <span
                            className="inline-flex items-center gap-1 rounded-md border border-sus-900/10 bg-sand px-2 py-0.5 text-[11px] font-semibold text-sus-900"
                            title={(u.cbos_bloqueados ?? []).join(", ") || "CBOs bloqueados"}
                          >
                            <Lock className="h-3 w-3" />
                            {(u.cbos_bloqueados ?? []).length} CBO(s) bloqueado(s)
                          </span>
                        )}
                        {u.restringir_tipos_marcacao_direta && (
                          <span
                            className="inline-flex items-center gap-1 rounded-md border border-sus-900/10 bg-sand px-2 py-0.5 text-[11px] font-semibold text-sus-900"
                            title={tiposEspNomes.join(", ") || "Tipos de marcação direta autorizados"}
                          >
                            <Lock className="h-3 w-3" />
                            {tiposEspNomes.length} tipo(s) de marcação autorizado(s)
                          </span>
                        )}
                        {u.restringir_tipos_fila_tfd && (
                          <span
                            className="inline-flex items-center gap-1 rounded-md border border-sus-900/10 bg-sand px-2 py-0.5 text-[11px] font-semibold text-sus-900"
                            title={(u.tipos_fila_tfd_nomes ?? []).join(", ") || "Filas TFD autorizadas"}
                          >
                            <Lock className="h-3 w-3" />
                            {(u.tipos_fila_tfd_ids ?? []).length} fila(s) TFD
                          </span>
                        )}
                        {u.restringir_tipos_fila_lab && (
                          <span
                            className="inline-flex items-center gap-1 rounded-md border border-sus-900/10 bg-sand px-2 py-0.5 text-[11px] font-semibold text-sus-900"
                            title={(u.tipos_fila_lab_nomes ?? []).join(", ") || "Filas Lab autorizadas"}
                          >
                            <Lock className="h-3 w-3" />
                            {(u.tipos_fila_lab_ids ?? []).length} fila(s) Lab
                          </span>
                        )}
                      </div>
                    </td>

                    <td className="px-4 py-3.5 align-top">
                      {u.is_superuser ? (
                        <Badge>Acesso Total (Superuser)</Badge>
                      ) : modulosResumo.length > 0 ? (
                        <div className="flex max-w-md flex-wrap gap-1" title={u.telas.join(", ")}>
                          {modulosResumo.slice(0, 5).map((m) => (
                            <span
                              key={m.rotulo}
                              className="rounded-md bg-sus-900/5 px-2 py-0.5 text-[11px] font-medium text-sus-900"
                            >
                              {m.rotulo} ({m.qtd})
                            </span>
                          ))}
                          {modulosResumo.length > 5 && (
                            <span className="rounded-md bg-sand px-2 py-0.5 text-[11px] font-semibold text-ink/60">
                              +{modulosResumo.length - 5} módulos
                            </span>
                          )}
                        </div>
                      ) : (
                        <span className="text-xs text-ink/45">—</span>
                      )}
                    </td>

                    <td className="px-4 py-3.5 align-top">
                      <div className="flex flex-wrap gap-1">
                        <Badge variant={u.is_active ? "success" : "danger"}>
                          {u.is_active ? "Ativo" : "Inativo"}
                        </Badge>
                        {u.is_superuser && <Badge variant="outline">★ Super</Badge>}
                        {u.must_change_password && <Badge variant="warning">Troca pendente</Badge>}
                        {u.restringir_psf_unidade_medico && (
                          <Badge variant="outline">Bloq. Unidade/PSF</Badge>
                        )}
                        {u.restringir_medicos_especificos && (
                          <Badge variant="outline">Restr. profissionais</Badge>
                        )}
                        {u.restringir_cbos && (
                          <Badge variant="outline">Restr. CBO</Badge>
                        )}
                        {u.permite_retroativo === false && <Badge variant="outline">Sem retroativo</Badge>}
                        {u.gerenciar_lancamentos_terceiros && <Badge variant="outline">Terceiros</Badge>}
                      </div>
                    </td>

                    <td className="px-4 py-3.5 text-right align-top">
                      <div className="flex justify-end gap-1">
                        <button
                          onClick={() => abrirModal(u)}
                          className="rounded-lg p-2 text-sus-800 hover:bg-sus-100"
                          title="Editar conta e permissões"
                        >
                          <Pencil className="h-4 w-4" />
                        </button>
                        <button
                          onClick={() => resetar(u)}
                          disabled={resetando === u.id}
                          className="rounded-lg p-2 text-amber-700 hover:bg-amber-50 disabled:opacity-50"
                          title="Resetar senha (gera nova temporária)"
                        >
                          <KeyRound className="h-4 w-4" />
                        </button>
                        <button
                          onClick={() => excluir(u.id)}
                          className="rounded-lg p-2 text-red-600 hover:bg-red-50"
                          title="Excluir conta"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}

              {!carregando && lista.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-sm text-ink/50">
                    {temFiltroAtivo
                      ? "Nenhum usuário encontrado para os filtros aplicados."
                      : "Nenhum usuário cadastrado."}
                  </td>
                </tr>
              )}
              {carregando && (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-sm text-ink/50">
                    Carregando contas…
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <Paginacao
          page={page}
          pages={pages}
          total={total}
          pageSize={pageSize}
          onPageSize={(sz) => {
            setPageSize(sz);
            carregar(1, sz, busca, filtroArea, filtroPerfil, filtroUnidade);
          }}
          onPage={(p) => carregar(p, pageSize, busca, filtroArea, filtroPerfil, filtroUnidade)}
        />
      </Card>
        </>
      )}

      {/* Modal amplo em 2 colunas aproveitando espaço horizontal */}
      {modal &&
        createPortal(
          <div
            className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 md:p-6 bg-sus-950/60 backdrop-blur-xs overflow-y-auto"
            onMouseDown={modalBackdrop.onMouseDown}
            onMouseUp={modalBackdrop.onMouseUp}
            onClick={modalBackdrop.onClick}
            role="dialog"
            aria-modal="true"
          >
            <div
              className="relative my-auto flex max-h-[90vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl border border-sus-900/10 animate-in zoom-in-95 duration-150"
              onClick={(e) => e.stopPropagation()}
            >
              {/* Cabeçalho fixo do modal — mesmo padrão do Modal compartilhado */}
              <div className="flex shrink-0 items-start justify-between gap-3 border-b border-sus-900/10 bg-sand/30 px-4 py-4 sm:px-6 sm:py-5">
              <div className="flex min-w-0 items-center gap-3">
                <div
                  className={cn(
                    "grid h-11 w-11 shrink-0 place-items-center rounded-full font-display text-base font-extrabold",
                    editId && form.is_superuser
                      ? "bg-sus-900 text-white"
                      : editId && !form.is_active
                      ? "bg-slate-200 text-slate-600"
                      : "bg-teal/15 text-teal"
                  )}
                  aria-hidden="true"
                >
                  {(editUserObj?.nome || form.nome || editUserObj?.username || form.username || "U")
                    .trim()
                    .slice(0, 1)
                    .toUpperCase()}
                </div>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-display text-lg font-bold text-sus-950">
                      {editId
                        ? `Editar conta · ${editUserObj?.username || `#${editId}`}`
                        : "Novo Usuário do Sistema"}
                    </h2>
                    {editId && (
                      <>
                        <Badge variant={form.is_active ? "success" : "danger"}>
                          {form.is_active ? "Ativa" : "Inativa"}
                        </Badge>
                        {form.is_superuser && <Badge variant="outline">★ Superuser</Badge>}
                        <Badge variant="outline">
                          {form.paciente_id ? "Pessoa vinculada" : "Sem vínculo"}
                        </Badge>
                      </>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-ink/60">
                    {editId
                      ? "Atualize os dados da conta, o vínculo com o morador cadastrado e as permissões de acesso."
                      : "Busque a pessoa cadastrada no município, configure a lotação e defina as permissões por tela."}
                  </p>
                </div>
              </div>
              <button
                onClick={() => modalBackdrop.fecharProtegido()}
                className="rounded-lg p-2 text-ink/50 hover:bg-sand"
                aria-label="Fechar"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {/* Barra de abas do modal — segmented control, mesmo padrão da página */}
            <div className="flex flex-wrap items-center gap-1.5 border-b border-sus-900/10 bg-white px-4 py-2.5 shrink-0 sm:px-6">
              <div className="inline-flex flex-wrap items-center gap-1 rounded-xl border border-sus-900/10 bg-sand/50 p-1">
              <button
                type="button"
                onClick={() => setAbaModal("dados")}
                className={cn(
                  "inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-bold transition",
                  abaModal === "dados"
                    ? "bg-sus-900 text-white shadow-xs"
                    : "text-ink/70 hover:bg-white hover:text-sus-950"
                )}
              >
                <UserCheck className="h-4 w-4" />
                Dados & Lotação
              </button>
              <button
                type="button"
                onClick={() => setAbaModal("modulos")}
                className={cn(
                  "inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-bold transition",
                  abaModal === "modulos"
                    ? "bg-sus-900 text-white shadow-xs"
                    : "text-ink/70 hover:bg-white hover:text-sus-950"
                )}
              >
                <ShieldCheck className="h-4 w-4" />
                Módulos & Ações
                <span
                  className={cn(
                    "rounded-full px-1.5 py-0.5 text-[10px]",
                    abaModal === "modulos"
                      ? "bg-white/20 text-white"
                      : "bg-sus-900/10 text-sus-900"
                  )}
                >
                  {form.is_superuser ? "Total" : form.telas.length}
                </span>
              </button>
              <button
                type="button"
                onClick={() => setAbaModal("restricoes")}
                className={cn(
                  "inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-bold transition",
                  abaModal === "restricoes"
                    ? "bg-sus-900 text-white shadow-xs"
                    : "text-ink/70 hover:bg-white hover:text-sus-950"
                )}
              >
                <Lock className="h-4 w-4" />
                Restrições & Filas
                {qtdRestricoesAtivas > 0 && (
                  <span
                    className={cn(
                      "rounded-full px-1.5 py-0.5 text-[10px]",
                      abaModal === "restricoes"
                        ? "bg-amber-400 text-sus-950"
                        : "bg-amber-100 text-amber-900"
                    )}
                  >
                    {qtdRestricoesAtivas} ativa(s)
                  </span>
                )}
              </button>
              </div>
            </div>

            {/* Faixa-resumo da conta (contexto em todas as abas) */}
            <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 border-b border-sus-900/10 bg-sand/30 px-4 py-2.5 text-xs text-ink/70 shrink-0 sm:px-6">
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <UserCheck className="h-3.5 w-3.5 shrink-0 text-teal" />
                <b className="font-semibold text-sus-950">Pessoa:</b>
                <span className="truncate">
                  {pacienteVinculado?.nome || (form.paciente_id ? `Pessoa #${form.paciente_id}` : "Sem vínculo")}
                </span>
              </span>
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <Building2 className="h-3.5 w-3.5 shrink-0 text-teal" />
                <b className="font-semibold text-sus-950">Lotação:</b>
                <span className="truncate">
                  {form.restringir_psf_unidade_medico
                    ? `${form.unidades_autorizadas_ids.length} unidade(s) autorizada(s)`
                    : unidades.find((u) => String(u.id) === form.unidade_saude_id)?.nome || "Secretaria Central"}
                </span>
              </span>
              <span className="inline-flex items-center gap-1.5">
                <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-teal" />
                <b className="font-semibold text-sus-950">Módulos:</b>
                {form.is_superuser ? "Acesso total" : `${form.telas.length} tela(s)`}
              </span>
              <span className="inline-flex items-center gap-1.5">
                <Lock className="h-3.5 w-3.5 shrink-0 text-teal" />
                <b className="font-semibold text-sus-950">Restrições:</b>
                {qtdRestricoesAtivas} ativa(s)
              </span>
            </div>

            {/* Corpo rolável organizado por abas */}
            <div className="flex-1 overflow-y-auto p-4 sm:p-6">
              {abaModal === "dados" && (
                <div className="space-y-4">
                  <div className="rounded-2xl border border-sus-900/10 bg-sand/30 p-3.5">
                    <div className="grid grid-cols-1 items-end gap-3 lg:grid-cols-12">
                      <div className="lg:col-span-6">
                        <Label>Usar usuário existente como base</Label>
                        <Combobox
                          value={usuarioBaseId}
                          disabled={carregandoBase}
                          onChange={(val) => {
                            void selecionarUsuarioBase(val);
                          }}
                          options={usuarioBaseOptions}
                          placeholder="Selecionar usuário para copiar permissões e travas…"
                          allLabel="Nenhum (configurar manualmente)"
                          searchPlaceholder="Buscar usuário por nome, login ou área…"
                          emptyText="Nenhum usuário encontrado"
                        />
                      </div>
                      <div className="lg:col-span-6 text-xs text-ink/65">
                        {carregandoBase ? (
                          <span className="font-semibold text-teal">
                            Carregando permissões e restrições do usuário base…
                          </span>
                        ) : (
                          <span>
                            Copia apenas <b>área, módulos, ações e restrições</b>. Nome, login, pessoa vinculada, lotação e status permanecem intactos.
                          </span>
                        )}
                      </div>
                    </div>
                    {tagAplicadaFeedback && (
                      <p className="mt-2 rounded-lg border border-teal/25 bg-teal/10 px-3 py-1.5 text-xs font-semibold text-sus-950">
                        {tagAplicadaFeedback}
                      </p>
                    )}
                  </div>

                  <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
                  {/* Coluna Esquerda: Pessoa do Município + Credenciais */}
                  <div className="space-y-4 lg:col-span-6">
                    <div className="rounded-2xl border border-teal/25 bg-teal/5 p-4 space-y-3">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-display text-xs font-bold uppercase tracking-wide text-sus-950">
                          Pessoa do Município (Cadastro Municipal)
                        </span>
                        {!editId ? (
                          <Badge>Obrigatório</Badge>
                        ) : !form.paciente_id ? (
                          <Badge variant="warning">Sem vínculo</Badge>
                        ) : (
                          <Badge variant="success">Vinculada</Badge>
                        )}
                      </div>

                      {editId && !form.paciente_id && (
                        <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900">
                          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                          <span>
                            Esta conta foi cadastrada sem vínculo com uma pessoa da lista de pacientes. Busque abaixo para adicionar os dados cadastrais.
                          </span>
                        </div>
                      )}

                      <BuscaPacienteAutocomplete
                        pacienteId={form.paciente_id}
                        pacienteInicial={pacienteVinculado}
                        onSelect={selecionarPessoa}
                        label="Buscar pessoa cadastrada (nome, CPF ou CNS)"
                        obrigatorio={!editId}
                        placeholder="Digite nome, CPF, CNS ou prontuário…"
                      />

                      {pacienteVinculado && form.nome.trim() !== pacienteVinculado.nome.trim() && (
                        <button
                          type="button"
                          onClick={() => setForm((f) => ({ ...f, nome: pacienteVinculado.nome }))}
                          className="text-xs font-semibold text-teal hover:underline"
                        >
                          Sincronizar nome da conta com "{pacienteVinculado.nome}"
                        </button>
                      )}
                    </div>

                    <div className="rounded-2xl border border-sus-900/10 p-4 space-y-3">
                      <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-900/70">
                        Credenciais e Identificação
                      </p>
                      <div>
                        <Label>Usuário (login) *</Label>
                        <Input
                          value={form.username}
                          maxLength={50}
                          onChange={(e) => {
                            setUsernameEditadoManual(true);
                            setForm({ ...form, username: e.target.value });
                          }}
                          placeholder="ex: maria.silva"
                        />
                        {editId ? (
                          <p className="mt-1 text-[11px] text-ink/55">
                            Alterar o login encerra a sessão atual desta pessoa; ela deverá entrar novamente com o novo nome de usuário.
                          </p>
                        ) : null}
                      </div>

                      <div>
                        <Label>Nome de exibição na conta</Label>
                        <Input
                          value={form.nome}
                          onChange={(e) => setForm({ ...form, nome: e.target.value })}
                          placeholder="Preenchido pelo cadastro da pessoa selecionada"
                        />
                      </div>

                      {!editId && (
                        <p className="rounded-xl bg-sand/70 px-3 py-2 text-xs text-ink/65">
                          Uma senha temporária forte (bcrypt) será gerada automaticamente e exibida 1 vez após criar. No 1º acesso, o usuário deverá definir uma senha pessoal forte (mín. 8 caracteres com letras e números/símbolos, sem sequências ou senhas comuns).
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Coluna Direita: Lotação e Status da Conta */}
                  <div className="space-y-4 lg:col-span-6">
                    <div className="rounded-2xl border border-sus-900/10 p-4 space-y-3">
                      <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-900/70">
                        Lotação e Vínculos Operacionais
                      </p>

                      <div>
                        <Label>Unidade de Saúde / PSF</Label>
                        <Combobox
                          value={form.unidade_saude_id}
                          disabled={form.restringir_psf_unidade_medico}
                          onChange={(novaUid) =>
                            setForm((prev) => ({
                              ...prev,
                              unidade_saude_id: novaUid,
                              restringir_psf_unidade_medico:
                                novaUid || prev.unidades_autorizadas_ids.length > 0
                                  ? prev.restringir_psf_unidade_medico
                                  : false,
                            }))
                          }
                          options={unidadeOptions}
                          placeholder="Nenhuma / Secretaria Central"
                          allLabel="Nenhuma / Secretaria Central"
                          searchPlaceholder="Buscar unidade por nome, CNES ou município…"
                          emptyText="Nenhuma unidade encontrada"
                        />
                        {form.restringir_psf_unidade_medico && (
                          <p className="mt-1 flex items-center gap-1 text-[11px] font-semibold text-amber-900">
                            <Lock className="h-3 w-3" /> Unidade travada pela aba Restrições & Filas.
                          </p>
                        )}
                      </div>

                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <div>
                          <Label>Profissional vinculado</Label>
                          <Combobox
                            value={form.medico_id}
                            onChange={(v) => setForm({ ...form, medico_id: v })}
                            options={medicoOptions}
                            placeholder="Nenhum"
                            allLabel="Nenhum"
                            searchPlaceholder="Buscar profissional por nome, CRM ou especialidade…"
                            emptyText="Nenhum profissional encontrado"
                          />
                        </div>
                        <div>
                          <Label>Laboratório conveniado</Label>
                          <Combobox
                            value={form.laboratorio_id}
                            onChange={(v) => setForm({ ...form, laboratorio_id: v })}
                            options={labOptions}
                            placeholder="Nenhum"
                            allLabel="Nenhum"
                            searchPlaceholder="Buscar laboratório por nome ou CNPJ…"
                            emptyText="Nenhum laboratório encontrado"
                          />
                        </div>
                      </div>
                    </div>

                    <div className="rounded-2xl border border-sus-900/10 bg-sand/20 p-4 space-y-3">
                      <p className="flex items-center gap-1.5 font-display text-xs font-bold uppercase tracking-wide text-sus-900/70">
                        <Settings2 className="h-4 w-4 text-teal" />
                        Configurações da Conta
                      </p>
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <ToggleRow
                          checked={form.is_active}
                          onChange={(v) => setForm({ ...form, is_active: v })}
                          label="Conta ativa"
                          hint="Desativar bloqueia o login sem excluir a conta."
                        />
                        <ToggleRow
                          checked={form.is_superuser}
                          isSuperuserToggle
                          onChange={(v) => setForm({ ...form, is_superuser: v })}
                          label="Superuser"
                          hint="Acesso total a todas as telas e ações."
                        />
                        <ToggleRow
                          checked={form.permite_retroativo}
                          onChange={(v) => setForm({ ...form, permite_retroativo: v })}
                          label="Lançamentos retroativos"
                          hint="Permite gravar e editar registros com datas passadas."
                        />
                        <ToggleRow
                          checked={form.gerenciar_lancamentos_terceiros}
                          onChange={(v) => setForm({ ...form, gerenciar_lancamentos_terceiros: v })}
                          label="Editar/excluir lançamentos de terceiros"
                          hint="Permite alterar registros de outros usuários/unidades."
                        />
                      </div>
                    </div>
                  </div>
                  </div>
                </div>
              )}

              {abaModal === "modulos" && (
                <div className="flex flex-col space-y-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <Label className="mb-0">Permissões — módulos, telas e ações *</Label>
                      <p className="text-xs text-ink/55">
                        {form.is_superuser
                          ? "Superusuário possui acesso irrestrito a todas as telas."
                          : `${form.telas.length} permissão(ões) selecionada(s).`}
                      </p>
                    </div>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={abrirModalNovaTag}
                    >
                      <BookmarkPlus className="h-3.5 w-3.5" />
                      Salvar como Nova Tag
                    </Button>
                  </div>

                  <div className="rounded-xl border border-sus-900/10 bg-sand/30 p-3 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[11px] font-bold uppercase tracking-wide text-sus-900/70">
                        Aplicar Tag de Perfil ({perfisTags.length})
                      </span>
                      {carregandoTags && (
                        <span className="text-[11px] text-ink/50">Carregando tags…</span>
                      )}
                    </div>
                    {perfisTags.length > 0 ? (
                      <div className="flex flex-wrap gap-1.5">
                        {perfisTags.map((tag) => (
                          <button
                            key={tag.id}
                            type="button"
                            title={tag.descricao || undefined}
                            onClick={() => aplicarPerfilTag(tag)}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-sus-900/15 bg-white px-2.5 py-1 text-[11px] font-semibold text-sus-900 transition hover:border-teal/50 hover:bg-teal/5"
                          >
                            <span
                              className="h-2 w-2 rounded-full shrink-0"
                              style={{ backgroundColor: tag.cor || "#0d9488" }}
                            />
                            {tag.nome}
                          </button>
                        ))}
                      </div>
                    ) : (
                      !carregandoTags && (
                        <p className="text-xs text-ink/55">
                          Nenhuma tag de perfil ativa cadastrada. Configure abaixo e clique em "Salvar como Nova Tag".
                        </p>
                      )
                    )}
                    {tagAplicadaFeedback && (
                      <p className="rounded-lg border border-teal/25 bg-teal/10 px-2.5 py-1 text-[11px] font-semibold text-sus-950">
                        {tagAplicadaFeedback}
                      </p>
                    )}
                  </div>

                  <div className="max-h-[54vh] overflow-y-auto rounded-2xl border border-sus-900/10 bg-sand/20 p-3">
                    <PermissoesTree
                      telas={form.telas}
                      acoes={form.acoes}
                      onChange={(telas, acoes) => setForm((f) => ({ ...f, telas, acoes }))}
                    />
                  </div>
                </div>
              )}

              {abaModal === "restricoes" && (
                <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                  {/* Card 1: Unidade/PSF e Médicos Específicos (controles independentes) */}
                  <div className="rounded-2xl border border-sus-900/10 bg-sand/20 p-4 space-y-3">
                    <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-950">
                      Unidade / PSF & Profissionais Autorizados
                    </p>

                    <div className="rounded-xl border border-sus-900/10 bg-white p-3 space-y-2">
                      <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-sus-950">
                        <input
                          type="checkbox"
                          checked={form.restringir_psf_unidade_medico}
                          onChange={(e) => {
                            const marcado = e.target.checked;
                            setForm((prev) => ({
                              ...prev,
                              restringir_psf_unidade_medico: marcado,
                              unidades_autorizadas_ids: marcado
                                ? prev.unidades_autorizadas_ids.length > 0
                                  ? prev.unidades_autorizadas_ids
                                  : prev.unidade_saude_id
                                  ? [Number(prev.unidade_saude_id)]
                                  : []
                                : [],
                            }));
                          }}
                          className="mt-0.5 h-4 w-4 accent-teal shrink-0"
                        />
                        <span>Bloquear lançamentos para apenas os PSF / Unidades selecionados</span>
                      </label>
                      <p className="pl-6 text-[11px] text-ink/60">
                        Quando ativo, o usuário enxerga e lança apenas pelas unidades/PSFs liberados abaixo.
                      </p>
                      {form.restringir_psf_unidade_medico && (
                        <BuscaMultipla
                          itens={unidadesBuscaItens}
                          selecionados={form.unidades_autorizadas_ids}
                          onChange={(ids) =>
                            setForm((prev) => ({ ...prev, unidades_autorizadas_ids: ids }))
                          }
                          placeholder="Buscar PSF / Unidade por nome ou CNES…"
                          contagemLabel="unidade(s) autorizada(s)"
                          vazioTexto="Nenhuma unidade encontrada"
                        />
                      )}
                    </div>

                    <div className="space-y-2 pt-1">
                      <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-sus-950">
                        <input
                          type="checkbox"
                          checked={form.restringir_medicos_especificos}
                          onChange={(e) =>
                            setForm((prev) => ({
                              ...prev,
                              restringir_medicos_especificos: e.target.checked,
                              medicos_especificos_ids: e.target.checked
                                ? prev.medicos_especificos_ids
                                : [],
                            }))
                          }
                          className="mt-0.5 h-4 w-4 accent-teal shrink-0"
                        />
                        <span>Restringir lançamentos aos profissionais selecionados</span>
                      </label>
                      <p className="pl-6 text-[11px] text-ink/60">
                        Quando ativo, apenas os profissionais abaixo podem lançar (inclusive profissionais
                        de outras unidades). Pode ser combinado com a trava de unidade.
                      </p>
                      {form.restringir_medicos_especificos && (
                        <BuscaMultiplaMedicos
                          medicos={medicos}
                          selecionados={form.medicos_especificos_ids}
                          onChange={(ids) =>
                            setForm((prev) => ({ ...prev, medicos_especificos_ids: ids }))
                          }
                        />
                      )}
                    </div>
                  </div>

                  {/* Card 2: Bloqueio por CBO */}
                  <div className="rounded-2xl border border-sus-900/10 bg-sand/20 p-4 space-y-3">
                    <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-950">
                      Bloqueio por CBO
                    </p>
                    <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-sus-950">
                      <input
                        type="checkbox"
                        checked={form.restringir_cbos}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            restringir_cbos: e.target.checked,
                            cbos_bloqueados: e.target.checked
                              ? prev.cbos_bloqueados
                              : [],
                          }))
                        }
                        className="mt-0.5 h-4 w-4 accent-teal shrink-0"
                      />
                      <span>Bloquear lançamentos com CBOs específicos</span>
                    </label>
                    <p className="pl-6 text-[11px] text-ink/60">
                      Profissionais com os CBOs selecionados ficam impedidos de lançar TFD, fila de
                      sangue e marcação direta. Não afeta superusuários.
                    </p>
                    {form.restringir_cbos && (
                      <>
                        {cbosCatalogo.length === 0 && (
                          <p className="pl-6 text-[11px] font-semibold text-amber-800">
                            Nenhum CBO cadastrado. Digite um código de 6 dígitos no cadastro de
                            especialidades.
                          </p>
                        )}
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
                      </>
                    )}
                  </div>

                  {/* Card 3: Tipos de Marcação Direta */}
                  <div className="rounded-2xl border border-sus-900/10 bg-sand/20 p-4 space-y-3">
                    <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-950">
                      Tipos de Marcação Direta (Laboratório)
                    </p>
                    <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-sus-950">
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
                    <p className="pl-6 text-[11px] text-ink/60">
                      Quando desmarcado, todos os tipos de marcação direta permanecem liberados.
                      {!mostraRestricaoTipos && " (Sem telas de marcação direta selecionadas no momento.)"}
                    </p>
                    {tiposMarcacao.length === 0 ? (
                      <p className="pl-6 text-[11px] font-semibold text-amber-800">
                        Nenhum tipo de marcação direta cadastrado.
                      </p>
                    ) : form.restringir_tipos_marcacao_direta ? (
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
                    ) : null}
                  </div>

                  {/* Card 4: Filas de Procedimentos / TFD */}
                  <div className="rounded-2xl border border-sus-900/10 bg-sand/20 p-4 space-y-3">
                    <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-950">
                      Filas de Procedimentos / TFD
                    </p>
                    <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-sus-950">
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
                    <p className="pl-6 text-[11px] text-ink/60">
                      Limita visualização, agendamento e liberação apenas às filas escolhidas (ex: Mamografia, Ultrassonografia). Vazio = acesso irrestrito.
                    </p>
                    {tiposFilaTfd.length === 0 ? (
                      <p className="pl-6 text-[11px] font-semibold text-amber-800">
                        Nenhuma fila de procedimentos/TFD cadastrada.
                      </p>
                    ) : form.restringir_tipos_fila_tfd ? (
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
                    ) : null}
                  </div>

                  {/* Card 5: Filas de Exames de Sangue / Laboratório */}
                  <div className="rounded-2xl border border-sus-900/10 bg-sand/20 p-4 space-y-3">
                    <p className="font-display text-xs font-bold uppercase tracking-wide text-sus-950">
                      Filas de Exames de Sangue / Laboratório
                    </p>
                    <label className="flex cursor-pointer items-start gap-2 text-xs font-semibold text-sus-950">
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
                      <span>Restringir filas de exames de sangue/lab somente às selecionadas</span>
                    </label>
                    <p className="pl-6 text-[11px] text-ink/60">
                      Limita visualização, agendamento e liberação em lote apenas às filas laboratoriais escolhidas. Vazio = acesso irrestrito.
                    </p>
                    {tiposFilaLab.length === 0 ? (
                      <p className="pl-6 text-[11px] font-semibold text-amber-800">
                        Nenhuma fila de laboratório cadastrada.
                      </p>
                    ) : form.restringir_tipos_fila_lab ? (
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
                    ) : null}
                  </div>
                </div>
              )}
            </div>

            {/* Rodapé fixo do modal */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-sus-900/10 bg-sand/30 px-6 py-4 shrink-0">
              <div className="min-w-0 flex-1">
                {erroModal ? (
                  <p className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
                    {erroModal}
                  </p>
                ) : modalDirty ? (
                  <p className="inline-flex items-center gap-1.5 rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-950">
                    <span className="h-1.5 w-1.5 rounded-full bg-amber-600" />
                    Alterações não salvas
                  </p>
                ) : null}
              </div>
              <div className="flex items-center gap-2">
                <Button type="button" variant="outline" onClick={() => modalBackdrop.fecharProtegido()} disabled={salvando}>
                  Cancelar
                </Button>
                <Button onClick={salvar} disabled={salvando}>
                  {editId ? <Pencil className="h-4 w-4" /> : <Plus className="h-4 w-4" />}
                  {salvando ? "Salvando…" : editId ? "Salvar Alterações" : "Criar com Senha Temporária"}
                </Button>
              </div>
            </div>
          </div>
        </div>,
        document.body
      )}

      {/* Mini-modal: Salvar configuração atual como Nova Tag */}
      {modalNovaTag &&
        createPortal(
          <div
            className="fixed inset-0 z-[60] flex items-center justify-center p-4 bg-sus-950/60 backdrop-blur-xs overflow-y-auto"
            onMouseDown={novaTagBackdrop.onMouseDown}
            onMouseUp={novaTagBackdrop.onMouseUp}
            onClick={novaTagBackdrop.onClick}
            role="dialog"
            aria-modal="true"
          >
            <div
              className="w-full max-w-md rounded-2xl border border-sus-900/15 bg-white shadow-2xl overflow-hidden"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between border-b border-sus-900/10 bg-sand/40 px-5 py-3.5">
                <div className="flex items-center gap-2.5">
                  <div className="rounded-lg bg-teal/15 p-1.5 text-teal">
                    <BookmarkPlus className="h-4 w-4" />
                  </div>
                  <div>
                    <h3 className="font-display text-sm font-bold text-sus-950">
                      Salvar como Nova Tag de Perfil
                    </h3>
                    <p className="text-[11px] text-ink/55">
                      Grava área, {form.telas.length} tela(s), ações e restrições atuais.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => novaTagBackdrop.fecharProtegido()}
                  className="rounded-lg p-1.5 text-ink/50 hover:bg-sand"
                  aria-label="Fechar"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="space-y-3 p-5">
                <div>
                  <Label>Nome da Tag *</Label>
                  <Input
                    value={novaTagNome}
                    onChange={(e) => setNovaTagNome(e.target.value)}
                    placeholder="ex: Recepção PSF Padrão"
                    autoFocus
                  />
                </div>

                <div>
                  <Label>Descrição (opcional)</Label>
                  <Input
                    value={novaTagDescricao}
                    onChange={(e) => setNovaTagDescricao(e.target.value)}
                    placeholder="Resumo do perfil de acesso"
                  />
                </div>

                <div>
                  <Label>Cor de identificação</Label>
                  <div className="flex flex-wrap items-center gap-2">
                    {CORES_TAG_PADRAO.map((c) => (
                      <button
                        key={c}
                        type="button"
                        onClick={() => setNovaTagCor(c)}
                        className={cn(
                          "h-6 w-6 rounded-full border-2 transition",
                          novaTagCor === c ? "border-sus-950 scale-110" : "border-transparent"
                        )}
                        style={{ backgroundColor: c }}
                        aria-label={`Cor ${c}`}
                      />
                    ))}
                    <input
                      type="color"
                      value={novaTagCor}
                      onChange={(e) => setNovaTagCor(e.target.value)}
                      className="h-7 w-9 cursor-pointer rounded border border-sus-900/15 bg-white p-0.5"
                      title="Escolher cor personalizada"
                    />
                  </div>
                </div>

                {erroNovaTag && (
                  <p className="rounded-xl bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                    {erroNovaTag}
                  </p>
                )}
              </div>

              <div className="flex items-center justify-end gap-2 border-t border-sus-900/10 bg-sand/30 px-5 py-3">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => novaTagBackdrop.fecharProtegido()}
                  disabled={salvandoNovaTag}
                >
                  Cancelar
                </Button>
                <Button
                  type="button"
                  size="sm"
                  onClick={salvarNovaTag}
                  disabled={salvandoNovaTag}
                >
                  <BookmarkPlus className="h-3.5 w-3.5" />
                  {salvandoNovaTag ? "Salvando…" : "Salvar Tag"}
                </Button>
              </div>
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
