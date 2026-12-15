import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  ArrowLeft,
  Building2,
  CheckCircle2,
  Coins,
  FlaskConical,
  Pencil,
  Plus,
  Power,
  RefreshCw,
  Save,
  Sparkles,
  Ticket,
  Wallet,
  X,
} from "lucide-react";
import {
  fetchUnidadesSaude,
  labTipoMarcacaoAtualizar,
  labTipoMarcacaoCriar,
  labTipoMarcacaoDefinirLaboratorios,
  labTipoMarcacaoDefinirLimite,
  labTipoMarcacaoDesativar,
  labTipoMarcacaoRemoverLimite,
  labTiposMarcacaoCompetencias,
  labTiposMarcacaoPainel,
  labTiposMarcacaoReprocessar,
  labsListar,
  type LabTipoMarcacaoDireta,
  type LabTipoMarcacaoLaboratorio,
  type LabTipoMarcacaoPayload,
  type Laboratorio,
  type UnidadeSaude,
} from "../../services/api";
import { Button, Card, Input, Label, Select } from "../../components/ui/primitives";
import { useConfirm } from "../../components/ConfirmDialog";

function mesAtual(): string {
  return new Date().toISOString().slice(0, 7);
}

function fmtMoeda(valor: number | string | null | undefined): string {
  if (valor === null || valor === undefined || valor === "") return "Sem limite";
  const n = Number(valor);
  if (Number.isNaN(n)) return "—";
  return n.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
}

function fmtSaldo(valor: number | string | null | undefined): string {
  if (valor === null || valor === undefined || valor === "") return "Sem limite";
  return fmtMoeda(valor);
}

function fmtValorInput(valor: number | string | null | undefined): string {
  if (valor === null || valor === undefined || valor === "") return "";
  return String(valor).replace(".", ",");
}

type FormTipo = {
  nome: string;
  codigo: string;
  unidade_saude_id: string;
  observacoes: string;
  ativo: boolean;
};

const FORM_VAZIO: FormTipo = {
  nome: "",
  codigo: "",
  unidade_saude_id: "",
  observacoes: "",
  ativo: true,
};

function parseValor(valor: string): number | null {
  const limpo = valor.trim();
  if (!limpo) return null;
  // Aceita "1.234,56" (pt-BR) e "1234.56" (ponto decimal).
  const normalizado = limpo.includes(",")
    ? limpo.replace(/\./g, "").replace(",", ".")
    : limpo;
  const n = Number(normalizado);
  return Number.isFinite(n) ? n : null;
}

export default function TiposMarcacaoDireta() {
  const { confirmar } = useConfirm();
  const [searchParams] = useSearchParams();
  const competenciaUrl = searchParams.get("competencia");
  const tipoUrl = searchParams.get("tipo");
  const [competencia, setCompetencia] = useState(
    competenciaUrl && /^\d{4}-\d{2}$/.test(competenciaUrl) ? competenciaUrl : mesAtual(),
  );
  const [tipos, setTipos] = useState<LabTipoMarcacaoDireta[]>([]);
  const [totalLimite, setTotalLimite] = useState<number | string>(0);
  const [totalConsumido, setTotalConsumido] = useState<number | string>(0);
  const [totalSaldo, setTotalSaldo] = useState<number | string>(0);
  const [alertas, setAlertas] = useState(0);
  const [laboratorios, setLaboratorios] = useState<Laboratorio[]>([]);
  const [unidades, setUnidades] = useState<UnidadeSaude[]>([]);
  const [selecionadoId, setSelecionadoId] = useState<number | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [salvando, setSalvando] = useState(false);
  const [reprocessando, setReprocessando] = useState(false);
  const [competencias, setCompetencias] = useState<string[]>([]);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");

  const [modalTipo, setModalTipo] = useState(false);
  const [editandoId, setEditandoId] = useState<number | null>(null);
  const [form, setForm] = useState<FormTipo>(FORM_VAZIO);
  const [erroForm, setErroForm] = useState("");

  const [ajustePorLab, setAjustePorLab] = useState<Record<number, string>>({});
  const [permitidos, setPermitidos] = useState<Record<number, boolean>>({});
  const [limitesLab, setLimitesLab] = useState<Record<number, string>>({});

  const selecionado = useMemo(
    () => tipos.find((t) => t.id === selecionadoId) || null,
    [tipos, selecionadoId],
  );

  // Consumo e saldo de cada laboratório na competência (vindos do backend).
  const statusPorLab = useMemo(() => {
    const mapa: Record<number, LabTipoMarcacaoLaboratorio> = {};
    for (const item of selecionado?.laboratorios ?? []) {
      mapa[item.laboratorio_id] = item;
    }
    return mapa;
  }, [selecionado]);

  function limiteEfetivoDigitado(labId: number): number | null {
    const ajuste = parseValor(ajustePorLab[labId] || "");
    if (ajuste !== null) return ajuste;
    return parseValor(limitesLab[labId] || "");
  }

  const somatorios = useMemo(() => {
    let limite = 0;
    let consumido = 0;
    let saldo = 0;
    for (const lab of laboratorios) {
      const st = statusPorLab[lab.id];
      if (!st?.permitido) continue;
      const consumidoLab = Number(st?.valor_consumido ?? 0);
      consumido += consumidoLab;
      const lim = limiteEfetivoDigitado(lab.id);
      if (lim !== null) {
        limite += lim;
        saldo += Math.max(0, lim - consumidoLab);
      }
    }
    return { limite, consumido, saldo };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [laboratorios, statusPorLab, limitesLab, ajustePorLab]);

  async function carregar(comp = competencia) {
    setCarregando(true);
    setErro("");
    try {
      const [painel, labs, unis] = await Promise.all([
        labTiposMarcacaoPainel({ competencia: comp }),
        labsListar(true),
        fetchUnidadesSaude(),
      ]);
      setTipos(painel.tipos);
      setTotalLimite(painel.total_limite);
      setTotalConsumido(painel.total_consumido);
      setTotalSaldo(painel.total_saldo);
      setAlertas(painel.alertas_abertos);
      setLaboratorios(labs);
      setUnidades(unis);
      setSelecionadoId((atual) => {
        const doLink = tipoUrl ? Number(tipoUrl) : null;
        if (doLink && painel.tipos.some((t) => t.id === doLink)) return doLink;
        if (atual && painel.tipos.some((t) => t.id === atual)) return atual;
        return painel.tipos[0]?.id ?? null;
      });
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Falha ao carregar tipos de marcação direta.");
    } finally {
      setCarregando(false);
    }
  }

  useEffect(() => {
    carregar(competencia);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [competencia]);

  useEffect(() => {
    labTiposMarcacaoCompetencias()
      .then((r) => setCompetencias(r.competencias))
      .catch(() => setCompetencias([]));
  }, []);

  async function reprocessarImportados() {
    const confirmado = await confirmar({
      titulo: "Reprocessar pedidos importados",
      descricao:
        "O sistema vai reprecificar pedidos antigos sem valor e atribuir o tipo de marcação pela unidade de saúde. Pedidos já tipados ou precificados não serão alterados. Deseja continuar?",
      textoConfirmar: "Reprocessar",
    });
    if (!confirmado) return;
    setReprocessando(true);
    setErro("");
    setOk("");
    try {
      const r = await labTiposMarcacaoReprocessar({ competencia });
      const valor = Number(r.valor_total_recalculado || 0).toLocaleString("pt-BR", {
        style: "currency",
        currency: "BRL",
      });
      setOk(
        `Reprocessamento concluído: ${r.pedidos_analisados} pedido(s) analisado(s), ` +
          `${r.tipos_atribuidos} tipo(s) atribuído(s), ${r.itens_reprecificados} item(ns) ` +
          `reprecificado(s). Consumo recalculado: ${valor}.` +
          (r.pedidos_sem_tipo
            ? ` ${r.pedidos_sem_tipo} pedido(s) seguem sem tipo por unidade não configurada/ambígua.`
            : ""),
      );
      await carregar(competencia);
      const comps = await labTiposMarcacaoCompetencias();
      setCompetencias(comps.competencias);
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Falha ao reprocessar pedidos importados.");
    } finally {
      setReprocessando(false);
    }
  }

  useEffect(() => {
    if (!selecionado) {
      setPermitidos({});
      setLimitesLab({});
      setAjustePorLab({});
      return;
    }
    const perms: Record<number, boolean> = {};
    const lims: Record<number, string> = {};
    const ajustes: Record<number, string> = {};
    for (const lab of laboratorios) {
      const cfg = selecionado.laboratorios.find((l) => l.laboratorio_id === lab.id);
      perms[lab.id] = cfg ? cfg.permitido : false;
      lims[lab.id] = fmtValorInput(cfg?.limite_mensal_padrao ?? null);
      const ajusteLab = selecionado.limites.find((l) => l.laboratorio_id === lab.id);
      ajustes[lab.id] = ajusteLab ? fmtValorInput(ajusteLab.limite_mensal) : "";
    }
    setPermitidos(perms);
    setLimitesLab(lims);
    setAjustePorLab(ajustes);
  }, [selecionado, laboratorios]);

  function abrirNovo() {
    setEditandoId(null);
    setForm(FORM_VAZIO);
    setErroForm("");
    setModalTipo(true);
  }

  function abrirEdicao(tipo: LabTipoMarcacaoDireta) {
    setEditandoId(tipo.id);
    setForm({
      nome: tipo.nome,
      codigo: tipo.codigo,
      unidade_saude_id: tipo.unidade_saude_id ? String(tipo.unidade_saude_id) : "",
      observacoes: tipo.observacoes || "",
      ativo: tipo.ativo,
    });
    setErroForm("");
    setModalTipo(true);
  }

  async function salvarTipo() {
    setErroForm("");
    if (form.nome.trim().length < 2) {
      setErroForm("Informe o nome do tipo de marcação.");
      return;
    }
    if (form.codigo.trim().length < 2) {
      setErroForm("Informe um código curto (ex.: CAPS, SECRETARIA).");
      return;
    }
    const limiteLegado = editandoId
      ? (tipos.find((t) => t.id === editandoId)?.limite_padrao_mensal ?? null)
      : null;
    const payload: LabTipoMarcacaoPayload = {
      nome: form.nome.trim(),
      codigo: form.codigo.trim(),
      unidade_saude_id: form.unidade_saude_id ? Number(form.unidade_saude_id) : null,
      limite_padrao_mensal: limiteLegado === null ? null : Number(limiteLegado),
      observacoes: form.observacoes.trim(),
      ativo: form.ativo,
    };
    setSalvando(true);
    try {
      const salvo = editandoId
        ? await labTipoMarcacaoAtualizar(editandoId, payload)
        : await labTipoMarcacaoCriar(payload);
      setOk(editandoId ? "Tipo atualizado." : "Tipo de marcação criado.");
      setModalTipo(false);
      await carregar();
      setSelecionadoId(salvo.id);
    } catch (e: any) {
      setErroForm(e?.response?.data?.detail || "Falha ao salvar tipo de marcação.");
    } finally {
      setSalvando(false);
    }
  }

  async function desativar(tipo: LabTipoMarcacaoDireta) {
    const ok = await confirmar({
      titulo: `Desativar ${tipo.nome}`,
      descricao:
        "O tipo deixa de aparecer em novos lançamentos, mas o histórico e os alertas são preservados.",
      textoConfirmar: "Desativar",
      variante: "danger",
    });
    if (!ok) return;
    try {
      await labTipoMarcacaoDesativar(tipo.id);
      setOk("Tipo desativado.");
      await carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Falha ao desativar tipo.");
    }
  }

  async function salvarMatriz() {
    if (!selecionado) return;
    setSalvando(true);
    setErro("");
    try {
      const itens = laboratorios.map((lab) => ({
        laboratorio_id: lab.id,
        permitido: !!permitidos[lab.id],
        limite_mensal_padrao: parseValor(limitesLab[lab.id] || ""),
      }));
      await labTipoMarcacaoDefinirLaboratorios(selecionado.id, itens);
      // Ajustes mensais por laboratório (opcional).
      for (const lab of laboratorios) {
        const valor = parseValor(ajustePorLab[lab.id] || "");
        if (valor === null) {
          await labTipoMarcacaoRemoverLimite(selecionado.id, {
            competencia,
            laboratorio_id: lab.id,
          });
        } else {
          await labTipoMarcacaoDefinirLimite(selecionado.id, {
            competencia,
            laboratorio_id: lab.id,
            limite_mensal: valor,
          });
        }
      }
      setOk("Matriz de laboratórios e limites atualizada.");
      await carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Falha ao salvar matriz de laboratórios.");
    } finally {
      setSalvando(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <Link
            to="/lab/orcamento"
            className="mb-2 inline-flex items-center gap-1 text-xs font-semibold text-teal hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Voltar para Orçamento e Liberação de Exames de Sangue
          </Link>
          <h1 className="flex items-center gap-2 font-display text-2xl font-bold text-sus-950">
            <Coins className="h-7 w-7 text-teal" /> Tipos de Marcação Direta
          </h1>
          <p className="mt-1 text-sm text-ink/65">
            Limites mensais e saldo <strong>por laboratório</strong> (sem teto geral do tipo),
            com ajuste específico por competência, consumo histórico e matriz de prestadores
            autorizados. Use <strong>Reprocessar importados</strong> para gravar tipo e preço nos
            registros antigos.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Select
            value={competencia}
            onChange={(e) => setCompetencia(e.target.value || mesAtual())}
            className="w-44 font-mono font-bold"
            aria-label="Competência"
            title="Selecione a competência (mês/ano)"
          >
            {Array.from(new Set([competencia, ...competencias]))
              .filter((c) => /^\d{4}-\d{2}$/.test(c))
              .sort()
              .reverse()
              .map((c) => {
                const [ano, mes] = c.split("-");
                return (
                  <option key={c} value={c}>
                    {mes}/{ano}
                  </option>
                );
              })}
          </Select>
          <Button variant="outline" onClick={() => carregar()} className="gap-1.5">
            <RefreshCw className="h-4 w-4" /> Atualizar
          </Button>
          <Button
            variant="outline"
            onClick={reprocessarImportados}
            disabled={reprocessando}
            className="gap-1.5"
            title="Reprecifica pedidos importados e atribui o tipo de marcação pela unidade"
          >
            <Sparkles className="h-4 w-4" /> {reprocessando ? "Reprocessando…" : "Reprocessar importados"}
          </Button>
          <Button onClick={abrirNovo} className="gap-1.5">
            <Plus className="h-4 w-4" /> Novo tipo
          </Button>
        </div>
      </div>

      {erro && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0" /> {erro}
        </div>
      )}
      {ok && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" /> {ok}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
        <Card className="p-4 border-sus-900/10">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-ink/55">
            Limites dos laboratórios (soma)
          </div>
          <div className="mt-2 font-mono text-xl font-bold text-sus-950">{fmtMoeda(totalLimite)}</div>
        </Card>
        <Card className="p-4 border-sus-900/10">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-ink/55">Consumido</div>
          <div className="mt-2 font-mono text-xl font-bold text-sus-950">{fmtMoeda(totalConsumido)}</div>
        </Card>
        <Card className="p-4 border-sus-900/10">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-ink/55">
            Saldo por laboratório (soma)
          </div>
          <div className="mt-2 font-mono text-xl font-bold text-emerald-700">{fmtSaldo(totalSaldo)}</div>
        </Card>
        <Card className="p-4 border-sus-900/10">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-ink/55">Alertas na competência</div>
          <div className="mt-2 flex items-center gap-2 font-mono text-xl font-bold text-amber-700">
            <Ticket className="h-5 w-5" /> {alertas}
          </div>
        </Card>
      </div>

      <div className="flex items-start gap-2 rounded-xl border border-sky-200 bg-sky-50 px-4 py-2.5 text-xs text-sky-900">
        <Wallet className="mt-0.5 h-4 w-4 shrink-0" />
        <span>
          O controle é <b>por laboratório</b>: cada prestador tem o próprio limite e o saldo
          aparece na matriz abaixo. <b>Não existe teto geral do tipo</b> — as somas no topo são
          apenas referência. O lançamento é bloqueado somente quando o laboratório escolhido
          esgota o próprio limite.
        </span>
      </div>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,380px)_1fr]">
        <Card className="overflow-hidden border-sus-900/10">
          <div className="border-b border-sus-900/10 bg-sand/30 px-4 py-3 text-xs font-bold uppercase tracking-wide text-sus-900/70">
            Tipos configurados
          </div>
          <div className="divide-y divide-sus-900/5">
            {carregando ? (
              <p className="p-6 text-center text-sm text-ink/50">Carregando…</p>
            ) : tipos.length === 0 ? (
              <p className="p-6 text-center text-sm text-ink/50">
                Nenhum tipo configurado. Clique em “Novo tipo”.
              </p>
            ) : (
              tipos.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setSelecionadoId(t.id)}
                  className={`w-full px-4 py-3 text-left transition hover:bg-sand/30 ${
                    selecionadoId === t.id ? "bg-teal/[0.06]" : ""
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-bold text-sus-950">{t.nome}</span>
                      <span className="block font-mono text-[11px] text-ink/55">{t.codigo}</span>
                      {t.unidade_saude_nome && (
                        <span className="mt-0.5 flex items-center gap-1 text-[11px] text-ink/55">
                          <Building2 className="h-3 w-3" /> {t.unidade_saude_nome}
                        </span>
                      )}
                    </span>
                    <span
                      className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        !t.ativo
                          ? "bg-slate-100 text-slate-600"
                          : t.bloqueado
                            ? "bg-rose-100 text-rose-700"
                            : "bg-emerald-100 text-emerald-700"
                      }`}
                    >
                      {!t.ativo ? "Inativo" : t.bloqueado ? "Sem saldo" : "Ativo"}
                    </span>
                  </div>
                  <div className="mt-2 flex items-center justify-between text-[11px]">
                    <span className="text-ink/55">
                      Consumido <b className="font-mono text-sus-950">{fmtMoeda(t.valor_consumido)}</b>
                    </span>
                    <span className="font-mono font-bold text-teal">
                      {fmtSaldo(t.saldo_disponivel)} de saldo
                    </span>
                  </div>
                </button>
              ))
            )}
          </div>
        </Card>

        {selecionado ? (
          <div className="space-y-5">
            <Card className="p-5 border-sus-900/10">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="flex items-center gap-2 font-display text-lg font-bold text-sus-950">
                    <Wallet className="h-5 w-5 text-teal" /> {selecionado.nome}
                  </h2>
                  <p className="mt-1 text-xs text-ink/60">
                    O orçamento é controlado <b>por laboratório</b> na matriz abaixo. Não há limite
                    geral do tipo; a soma dos laboratórios é apenas informativa.
                  </p>
                </div>
                <div className="flex gap-2">
                  <Button variant="outline" size="sm" onClick={() => abrirEdicao(selecionado)} className="gap-1">
                    <Pencil className="h-3.5 w-3.5" /> Editar
                  </Button>
                  {selecionado.ativo && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => desativar(selecionado)}
                      className="gap-1 border-rose-200 text-rose-700 hover:bg-rose-50"
                    >
                      <Power className="h-3.5 w-3.5" /> Desativar
                    </Button>
                  )}
                </div>
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl border border-sus-900/10 bg-sand/20 px-3 py-2 text-xs">
                <span className="text-ink/60">
                  Consumido no tipo:{" "}
                  <b className="font-mono text-sus-950">{fmtMoeda(somatorios.consumido)}</b>
                </span>
                <span className="text-ink/60">
                  Somatório dos limites do mês:{" "}
                  <b className="font-mono text-sus-950">{fmtMoeda(somatorios.limite)}</b>
                </span>
                <span className="text-ink/60">
                  Saldo somado:{" "}
                  <b className="font-mono text-emerald-700">{fmtSaldo(somatorios.saldo)}</b>
                </span>
                <span className="ml-auto text-[11px] text-ink/45">Somas apenas informativas</span>
              </div>

              {selecionado.bloqueado && (
                <div className="mt-3 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>
                    Todos os laboratórios permitidos estão sem saldo nesta competência. Novos
                    lançamentos diretos serão bloqueados até revisão da Secretaria de Saúde. Os
                    administradores já recebem ticket automático com link para esta tela.
                  </span>
                </div>
              )}
            </Card>

            <Card className="overflow-hidden border-sus-900/10">
              <div className="border-b border-sus-900/10 bg-sand/30 px-5 py-3">
                <h3 className="flex items-center gap-2 text-sm font-bold text-sus-950">
                  <FlaskConical className="h-4 w-4 text-teal" /> Laboratórios, limites e saldo por prestador
                </h3>
                <p className="mt-0.5 text-xs text-ink/60">
                  Marque os laboratórios que podem atender este tipo e defina o limite mensal de
                  cada um. O consumo e o saldo são apurados na competência selecionada; o ajuste
                  do mês substitui o padrão apenas nesta competência.{" "}
                  {selecionado.laboratorios.length === 0 &&
                    "Se nenhuma restrição for marcada, todos permanecem liberados (compatibilidade)."}
                </p>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-sus-900/10 bg-white text-[11px] uppercase tracking-wide text-ink/55">
                    <tr>
                      <th className="px-3 py-2.5">Permitido</th>
                      <th className="px-3 py-2.5">Laboratório</th>
                      <th className="px-3 py-2.5">Limite padrão mensal (R$)</th>
                      <th className="px-3 py-2.5">Ajuste {competencia} (R$)</th>
                      <th className="px-3 py-2.5 text-right">Limite do mês</th>
                      <th className="px-3 py-2.5 text-right">Consumido</th>
                      <th className="px-3 py-2.5 text-right">Saldo</th>
                      <th className="px-3 py-2.5">Situação</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-sus-900/5">
                    {laboratorios.map((lab) => {
                      const st = statusPorLab[lab.id];
                      const permitido = !!permitidos[lab.id];
                      const consumido = Number(st?.valor_consumido ?? 0);
                      const limiteMes = limiteEfetivoDigitado(lab.id);
                      const saldo = limiteMes !== null ? limiteMes - consumido : null;
                      const semSaldo = saldo !== null && saldo <= 0;
                      return (
                        <tr key={lab.id} className="hover:bg-sand/20">
                          <td className="px-3 py-2.5">
                            <input
                              type="checkbox"
                              checked={permitido}
                              onChange={(e) =>
                                setPermitidos((atual) => ({ ...atual, [lab.id]: e.target.checked }))
                              }
                              className="h-4 w-4 accent-teal"
                            />
                          </td>
                          <td className="px-3 py-2.5 font-semibold text-sus-950">{lab.nome}</td>
                          <td className="px-3 py-2.5">
                            <Input
                              value={limitesLab[lab.id] || ""}
                              onChange={(e) =>
                                setLimitesLab((atual) => ({ ...atual, [lab.id]: e.target.value }))
                              }
                              placeholder="Sem limite"
                              className="h-8 w-32 font-mono text-xs"
                            />
                          </td>
                          <td className="px-3 py-2.5">
                            <Input
                              value={ajustePorLab[lab.id] || ""}
                              onChange={(e) =>
                                setAjustePorLab((atual) => ({ ...atual, [lab.id]: e.target.value }))
                              }
                              placeholder="Usar padrão"
                              className="h-8 w-32 font-mono text-xs"
                            />
                          </td>
                          <td className="px-3 py-2.5 text-right font-mono font-semibold text-sus-950">
                            {fmtMoeda(limiteMes)}
                          </td>
                          <td className="px-3 py-2.5 text-right font-mono text-sus-950">
                            {fmtMoeda(consumido)}
                          </td>
                          <td
                            className={`px-3 py-2.5 text-right font-mono font-bold ${
                              saldo === null ? "text-ink/45" : semSaldo ? "text-rose-700" : "text-emerald-700"
                            }`}
                          >
                            {saldo === null ? "Sem limite" : fmtSaldo(saldo)}
                          </td>
                          <td className="px-3 py-2.5">
                            {!permitido ? (
                              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-600">
                                Não autorizado
                              </span>
                            ) : limiteMes === null ? (
                              <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[10px] font-bold text-sky-700">
                                Sem limite
                              </span>
                            ) : semSaldo ? (
                              <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-700">
                                Sem saldo
                              </span>
                            ) : (
                              <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
                                Disponível
                              </span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                    {laboratorios.length === 0 && (
                      <tr>
                        <td colSpan={8} className="px-4 py-8 text-center text-ink/50">
                          Nenhum laboratório ativo cadastrado.
                        </td>
                      </tr>
                    )}
                  </tbody>
                  {laboratorios.length > 0 && (
                    <tfoot className="border-t border-sus-900/10 bg-sand/30 text-xs">
                      <tr>
                        <td colSpan={5} className="px-3 py-2.5 text-right font-bold text-sus-900/70">
                          Totais dos laboratórios permitidos
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono font-bold text-sus-950">
                          {fmtMoeda(somatorios.consumido)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono font-bold text-emerald-700">
                          {fmtSaldo(somatorios.saldo)}
                        </td>
                        <td className="px-3 py-2.5" />
                      </tr>
                    </tfoot>
                  )}
                </table>
              </div>
              <div className="flex items-center justify-end border-t border-sus-900/10 px-5 py-3">
                <Button onClick={salvarMatriz} disabled={salvando} className="gap-1.5">
                  <Save className="h-4 w-4" /> Salvar matriz
                </Button>
              </div>
            </Card>
          </div>
        ) : (
          <Card className="grid place-items-center border-dashed border-sus-900/15 p-12 text-center">
            <div>
              <Wallet className="mx-auto h-10 w-10 text-sus-900/25" />
              <p className="mt-2 text-sm text-ink/55">
                Selecione ou crie um tipo de marcação direta para configurar verbas e laboratórios.
              </p>
            </div>
          </Card>
        )}
      </div>

      {modalTipo && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="flex items-center gap-2 text-lg font-bold text-slate-900">
                <Coins className="h-5 w-5 text-teal" />
                {editandoId ? "Editar tipo de marcação" : "Novo tipo de marcação direta"}
              </h3>
              <button
                onClick={() => setModalTipo(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="mt-4 space-y-3">
              <div>
                <Label>Nome *</Label>
                <Input
                  value={form.nome}
                  onChange={(e) => setForm((f) => ({ ...f, nome: e.target.value }))}
                  placeholder="Ex.: CAPS, Secretaria de Saúde, Pré-natal"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label>Código *</Label>
                  <Input
                    value={form.codigo}
                    onChange={(e) => setForm((f) => ({ ...f, codigo: e.target.value.toUpperCase() }))}
                    placeholder="CAPS"
                    className="font-mono"
                  />
                </div>
                <div>
                  <Label>Unidade vinculada</Label>
                  <Select
                    value={form.unidade_saude_id}
                    onChange={(e) => setForm((f) => ({ ...f, unidade_saude_id: e.target.value }))}
                  >
                    <option value="">Sem vínculo (uso geral)</option>
                    {unidades.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.nome}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>
              <div>
                <Label>Observações</Label>
                <Input
                  value={form.observacoes}
                  onChange={(e) => setForm((f) => ({ ...f, observacoes: e.target.value }))}
                  placeholder="Ex.: verba da Secretaria para exames de rotina"
                />
              </div>
              <label className="flex items-center gap-2 text-xs font-semibold text-sus-900">
                <input
                  type="checkbox"
                  checked={form.ativo}
                  onChange={(e) => setForm((f) => ({ ...f, ativo: e.target.checked }))}
                  className="h-4 w-4 accent-teal"
                />
                Tipo ativo para novos lançamentos
              </label>
              {erroForm && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                  {erroForm}
                </div>
              )}
            </div>
            <div className="mt-5 flex items-center justify-end gap-2 border-t border-slate-100 pt-4">
              <Button variant="outline" onClick={() => setModalTipo(false)}>
                Cancelar
              </Button>
              <Button onClick={salvarTipo} disabled={salvando} className="gap-1.5">
                <Save className="h-4 w-4" /> {salvando ? "Salvando…" : "Salvar tipo"}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
