import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  CheckCircle2,
  AlertTriangle,
  FileSearch,
  FileCheck,
  Minus,
  Plus,
  Send,
  X,
  Check,
  Ban,
  MessageSquare,
  ShieldAlert,
  Search,
  Clock,
} from "lucide-react";
import {
  labListarPedidosAjuste,
  labAnalisarPedidoAjuste,
  labSigtap,
  pagData,
  type PedidoAjuste,
  type SigtapProc,
} from "../../services/api";
import { Button, Card, Input, Label, Select } from "../../components/ui/primitives";
import { useConfirm } from "../../components/ConfirmDialog";
import { incluiBusca, normalizarBusca } from "../../utils/busca";
import AuditoriaLaudos from "./AuditoriaLaudos";

type ItemAjuste = {
  item_id?: number | null;
  sigtap_id?: number | null;
  codigo?: string;
  descricao?: string;
  quantidade?: number;
};

const TIPO_AJUSTE_LABEL: Record<string, string> = {
  divergencia_pedido: "Divergência entre pedido físico e cadastro",
  divergencia: "Divergência no pedido",
  inclusao_exame: "Inclusão de exame",
  inclusao_procedimento: "Inclusão de exame",
  cancelamento_exame: "Cancelamento / impossibilidade de coleta",
  remocao_exame: "Remoção de exame",
  remocao_direta: "Remoção de exame pelo laboratório",
  ajuste_auditoria: "Ajuste de exames pela auditoria",
  troca_paciente: "Troca de paciente pela auditoria",
  divergencia_dados: "Divergência de dados cadastrais",
  outro: "Outro motivo clínico / técnico",
};

function rotuloTipoAjuste(tipo: string): string {
  const chave = (tipo || "").trim().toLowerCase().replace(/\s+/g, "_");
  return TIPO_AJUSTE_LABEL[chave] || tipo.replace(/_/g, " ");
}

function numero(valor: unknown, padrao = 0): number {
  const n = Number(valor);
  return Number.isFinite(n) ? n : padrao;
}

function diffItens(pedido: PedidoAjuste) {
  const antes: ItemAjuste[] = Array.isArray(pedido.itens_atuais) ? pedido.itens_atuais : [];
  const depois: ItemAjuste[] = Array.isArray(pedido.itens_finais) ? pedido.itens_finais : [];
  const mapaAntes = new Map(antes.map((i) => [numero(i.sigtap_id), i]));
  const mapaDepois = new Map(depois.map((i) => [numero(i.sigtap_id), i]));
  const removidos = antes.filter((i) => !mapaDepois.has(numero(i.sigtap_id)));
  const adicionados = depois.filter((i) => !mapaAntes.has(numero(i.sigtap_id)));
  const alterados = depois.filter((i) => {
    const anterior = mapaAntes.get(numero(i.sigtap_id));
    return anterior && numero(anterior.quantidade, 1) !== numero(i.quantidade, 1);
  });
  return {
    antes,
    depois,
    removidos,
    adicionados,
    alterados,
    temAlteracao: removidos.length + adicionados.length + alterados.length > 0,
  };
}

function descricaoItem(item: ItemAjuste): string {
  const codigo = item.codigo ? `${item.codigo} · ` : "";
  return `${codigo}${item.descricao || `SIGTAP #${item.sigtap_id ?? "?"}`}`;
}

function mapaComposicao(itens: ItemAjuste[]): Map<number, number> {
  const mapa = new Map<number, number>();
  itens.forEach((it) => {
    const sid = numero(it.sigtap_id);
    if (sid > 0) mapa.set(sid, numero(it.quantidade, 1));
  });
  return mapa;
}

function mesmaComposicao(a: ItemAjuste[], b: ItemAjuste[]): boolean {
  const ma = mapaComposicao(a);
  const mb = mapaComposicao(b);
  if (ma.size !== mb.size) return false;
  for (const [sid, qtd] of ma) {
    if (mb.get(sid) !== qtd) return false;
  }
  return true;
}

export default function AuditLab() {
  const { confirmar } = useConfirm();
  const [searchParams, setSearchParams] = useSearchParams();
  // Só existem as abas "Contestações e Ajustes" e "Auditoria de Laudos": a antiga
  // "Conferência de Exames" (item a item, antes da coleta) foi removida — o fluxo
  // é direto para a auditoria do laudo. Links antigos ?aba=auditoria caem em Laudos.
  const rawAba = searchParams.get("aba");
  const abaInicial: "ajustes" | "laudos" =
    rawAba === "ajustes" ? "ajustes" : "laudos";
  const [aba, setAbaState] = useState<"ajustes" | "laudos">(abaInicial);

  useEffect(() => {
    const p = searchParams.get("aba");
    if (p === "ajustes" || p === "laudos") {
      setAbaState(p);
    } else if (p === "auditoria") {
      setAbaState("laudos");
    }
  }, [searchParams]);

  const setAba = (novaAba: "ajustes" | "laudos") => {
    setAbaState(novaAba);
    setSearchParams({ aba: novaAba }, { replace: true });
  };

  // Estado dos Pedidos de Ajuste
  const [pedidosAjuste, setPedidosAjuste] = useState<PedidoAjuste[]>([]);
  const [carregandoAjustes, setCarregandoAjustes] = useState(false);
  const [filtroStatusAjuste, setFiltroStatusAjuste] = useState<string>("pendente");
  const [buscaAjuste, setBuscaAjuste] = useState("");
  const [pedidoModal, setPedidoModal] = useState<PedidoAjuste | null>(null);
  const [respostaAnalise, setRespostaAnalise] = useState("");
  const [analisando, setAnalisando] = useState(false);

  // Edição da lista final de exames pela Secretaria (antes de aprovar)
  const [itensEdicao, setItensEdicao] = useState<ItemAjuste[]>([]);
  const [buscaSigtap, setBuscaSigtap] = useState("");
  const [resultadosSigtap, setResultadosSigtap] = useState<SigtapProc[]>([]);
  const [erroEdicao, setErroEdicao] = useState("");

  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");

  async function carregarAjustes() {
    setCarregandoAjustes(true);
    try {
      const res = await labListarPedidosAjuste(
        filtroStatusAjuste !== "todos" ? filtroStatusAjuste : undefined
      );
      setPedidosAjuste(res);
    } catch {
      setErro("Falha ao carregar pedidos de ajuste.");
    } finally {
      setCarregandoAjustes(false);
    }
  }

  function abrirPedido(p: PedidoAjuste) {
    setPedidoModal(p);
    setRespostaAnalise(p.resposta || p.resposta_secretaria || "");
    const depois = diffItens(p).depois;
    setItensEdicao(depois.map((it) => ({ ...it })));
    setBuscaSigtap("");
    setResultadosSigtap([]);
    setErroEdicao("");
  }

  // Busca no catálogo SIGTAP para incluir exames na lista final do pedido.
  useEffect(() => {
    if (!pedidoModal || pedidoModal.status !== "pendente") return;
    const termo = buscaSigtap.trim();
    if (termo.length < 3) {
      setResultadosSigtap([]);
      return;
    }
    const t = setTimeout(() => {
      labSigtap(termo, undefined, 1, 15, true)
        .then((r) => setResultadosSigtap(pagData<SigtapProc>(r)))
        .catch(() => setResultadosSigtap([]));
    }, 300);
    return () => clearTimeout(t);
  }, [buscaSigtap, pedidoModal]);

  function adicionarExameNaLista(proc: SigtapProc) {
    setErroEdicao("");
    setItensEdicao((prev) => {
      const existente = prev.find((it) => numero(it.sigtap_id) === proc.id);
      if (existente) {
        return prev.map((it) =>
          numero(it.sigtap_id) === proc.id
            ? { ...it, quantidade: Math.min(99, numero(it.quantidade, 1) + 1) }
            : it
        );
      }
      return [
        ...prev,
        {
          sigtap_id: proc.id,
          codigo: proc.codigo,
          descricao: proc.descricao,
          quantidade: 1,
        },
      ];
    });
    setBuscaSigtap("");
    setResultadosSigtap([]);
  }

  function removerExameDaLista(sigtapId: number) {
    setErroEdicao("");
    setItensEdicao((prev) => prev.filter((it) => numero(it.sigtap_id) !== sigtapId));
  }

  function alterarQuantidadeExame(sigtapId: number, delta: number) {
    setErroEdicao("");
    setItensEdicao((prev) =>
      prev.map((it) =>
        numero(it.sigtap_id) === sigtapId
          ? {
              ...it,
              quantidade: Math.max(1, Math.min(99, numero(it.quantidade, 1) + delta)),
            }
          : it
      )
    );
  }

  const editouExames = pedidoModal
    ? !mesmaComposicao(itensEdicao, diffItens(pedidoModal).depois)
    : false;

  useEffect(() => {
    if (aba === "ajustes") {
      carregarAjustes();
    }
  }, [aba, filtroStatusAjuste]);

  // Carrega contagem de pendências no início
  useEffect(() => {
    labListarPedidosAjuste("pendente")
      .then((res) => {
        setPedidosAjuste(res);
      })
      .catch(() => {});
  }, []);

  async function processarAnalise(aprovado: boolean) {
    if (!pedidoModal) return;
    setErro("");
    setErroEdicao("");
    const diff = diffItens(pedidoModal);
    const alterouLista = !mesmaComposicao(itensEdicao, diff.depois);

    if (aprovado && itensEdicao.length === 0) {
      setErroEdicao(
        "O pedido precisa manter ao menos um exame. Inclua um procedimento antes de aprovar."
      );
      return;
    }

    if (aprovado && (diff.temAlteracao || alterouLista)) {
      const confirmou = await confirmar({
        titulo: alterouLista
          ? "Aprovar com a lista de exames editada"
          : "Aprovar e aplicar alteração no pedido",
        descricao: alterouLista
          ? `Você editou a lista de exames. Ao aprovar, o pedido #${pedidoModal.solicitacao_id} passará a ter ${itensEdicao.length} exame(s) exatamente como listado na tela. Confirma a aplicação?`
          : `Ao aprovar, o pedido #${pedidoModal.solicitacao_id} será alterado imediatamente: ${diff.adicionados.length} exame(s) incluído(s), ${diff.removidos.length} removido(s) e ${diff.alterados.length} com quantidade alterada. Confirma a aplicação?`,
        textoConfirmar: "Aprovar e Aplicar",
        variante: "primary",
      });
      if (!confirmou) return;
    }
    setAnalisando(true);
    try {
      await labAnalisarPedidoAjuste(pedidoModal.id, {
        aprovado,
        resposta: respostaAnalise.trim(),
        itens_finais:
          aprovado && alterouLista
            ? itensEdicao
                .filter((it) => numero(it.sigtap_id) > 0)
                .map((it) => ({
                  sigtap_id: numero(it.sigtap_id),
                  quantidade: numero(it.quantidade, 1),
                }))
            : undefined,
      });
      setOk(
        aprovado && (diff.temAlteracao || alterouLista)
          ? "Ajuste aprovado e alterações de exames aplicadas ao pedido."
          : `Pedido de ajuste ${aprovado ? "aprovado" : "rejeitado"} com sucesso.`
      );
      setPedidoModal(null);
      setRespostaAnalise("");
      await carregarAjustes();
    } catch (e: any) {
      setErro(e?.response?.data?.detail ?? "Erro ao analisar pedido de ajuste.");
    } finally {
      setAnalisando(false);
    }
  }

  const pendentesCount = pedidosAjuste.filter((x) => x.status === "pendente").length;

  const pedidosAjusteFiltrados = pedidosAjuste.filter((p) => {
    if (!buscaAjuste.trim()) return true;
    return (
      incluiBusca(p.paciente_nome, buscaAjuste) ||
      incluiBusca(p.laboratorio_nome, buscaAjuste) ||
      String(p.solicitacao_id).includes(buscaAjuste.trim()) ||
      incluiBusca(p.justificativa, buscaAjuste) ||
      incluiBusca(p.tipo_ajuste, buscaAjuste)
    );
  });

  const diffPedido = pedidoModal ? diffItens(pedidoModal) : null;
  const composicaoEdicao = mapaComposicao(itensEdicao);

  return (
    <div className="space-y-4">
      {/* Cabeçalho e Abas de Navegação */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-sus-900/10 pb-3">
        <div>
          <h2 className="flex items-center gap-2 font-display text-lg font-bold text-sus-950">
            <FileSearch className="h-5 w-5 text-teal" /> Regulação e Auditoria Laboratorial
          </h2>
          <p className="text-xs text-ink/65">
            Auditoria dos laudos com inconsistência e análise de divergências notificadas pelos laboratórios.
          </p>
        </div>

        {/* Abas e Navegação */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 rounded-2xl bg-sand/60 p-1">
            <button
              type="button"
              onClick={() => setAba("ajustes")}
              className={`flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs font-semibold transition ${
                aba === "ajustes"
                  ? "bg-white text-sus-950 shadow-xs"
                  : "text-ink/65 hover:text-sus-950"
              }`}
            >
              <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
              <span>Contestações e Ajustes</span>
              {pendentesCount > 0 && (
                <span className="rounded-full bg-amber-500 px-1.5 py-0.2 text-[10px] font-bold text-white">
                  {pendentesCount}
                </span>
              )}
            </button>
            <button
              type="button"
              onClick={() => setAba("laudos")}
              className={`flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs font-semibold transition ${
                aba === "laudos"
                  ? "bg-white text-sus-950 shadow-xs"
                  : "text-ink/65 hover:text-sus-950"
              }`}
            >
              <FileCheck className="h-3.5 w-3.5 text-indigo-600" />
              <span>Auditoria de Laudos</span>
            </button>
          </div>
        </div>
      </div>

      {aba === "laudos" ? (
        <AuditoriaLaudos />
      ) : (
        <>

      {erro && (
        <p className="rounded-xl bg-red-50 px-4 py-2 text-sm text-red-700 font-medium">
          {erro}
        </p>
      )}
      {ok && (
        <p className="rounded-xl bg-teal/10 px-4 py-2 text-sm text-teal font-medium">
          {ok}
        </p>
      )}

      {/* ABA 2: PEDIDOS DE AJUSTE DO LABORATÓRIO */}
      {aba === "ajustes" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="relative flex-1 min-w-[240px] max-w-md">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/40 pointer-events-none" />
              <Input
                value={buscaAjuste}
                onChange={(e) => setBuscaAjuste(e.target.value)}
                placeholder="Buscar paciente, laboratório, pedido, justificativa..."
                className="!pl-9 !h-9 text-xs"
              />
            </div>

            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold text-ink/65">
                Filtrar status:
              </span>
              <Select
                value={filtroStatusAjuste}
                onChange={(e) => setFiltroStatusAjuste(e.target.value)}
                className="w-auto min-w-[180px] !h-9 text-xs"
              >
                <option value="todos">Todos os status</option>
                <option value="pendente">Apenas Pendentes de Análise</option>
                <option value="aplicado">Aplicados pelo Laboratório</option>
                <option value="aprovado">Aprovados</option>
                <option value="rejeitado">Rejeitados</option>
              </Select>
            </div>
          </div>

          <Card className="overflow-hidden border-sus-900/10 shadow-xs">
            {carregandoAjustes ? (
              <div className="py-12 text-center text-ink/50">
                <div className="inline-block h-6 w-6 animate-spin rounded-full border-2 border-teal border-t-transparent mb-2" />
                <p className="text-xs">Carregando pedidos de ajuste...</p>
              </div>
            ) : pedidosAjuste.length === 0 ? (
              <div className="p-10 text-center text-ink/45">
                <CheckCircle2 className="mx-auto h-8 w-8 text-teal/40 mb-2" />
                <p className="font-semibold text-sus-950">Nenhum pedido de ajuste encontrado</p>
                <p className="text-xs text-ink/50 mt-1">
                  Não existem contestações ou pedidos de modificação para o filtro de status atual.
                </p>
              </div>
            ) : pedidosAjusteFiltrados.length === 0 ? (
              <div className="p-10 text-center text-ink/45">
                <FileSearch className="mx-auto h-8 w-8 text-ink/30 mb-2" />
                <p className="font-semibold text-sus-950">Nenhum registro encontrado</p>
                <p className="text-xs text-ink/50 mt-1">
                  Nenhum pedido de ajuste corresponde ao termo pesquisado: "{buscaAjuste}".
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-sus-900/10 bg-sand text-xs uppercase text-sus-900/60">
                      <th className="px-4 py-3 font-semibold">Paciente / Pedido</th>
                      <th className="px-4 py-3 font-semibold">Laboratório / Data</th>
                      <th className="px-4 py-3 font-semibold">Tipo de Ajuste</th>
                      <th className="px-4 py-3 font-semibold">Justificativa</th>
                      <th className="px-4 py-3 font-semibold">Status</th>
                      <th className="px-4 py-3 text-right font-semibold">Ação</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pedidosAjusteFiltrados.map((p) => {
                      const diff = diffItens(p);
                      return (
                      <tr key={p.id} className="border-b border-sus-900/5 last:border-0 hover:bg-sand/30">
                        <td className="px-4 py-3">
                          <p className="font-semibold text-sus-950">{p.paciente_nome}</p>
                          <span className="font-mono text-xs text-ink/50">Pedido #{p.solicitacao_id}</span>
                        </td>
                        <td className="px-4 py-3 text-xs">
                          <p className="font-medium text-ink/80">{p.laboratorio_nome}</p>
                          <span className="text-ink/50 text-[11px] flex items-center gap-1 mt-0.5">
                            <Clock className="h-3 w-3" />
                            {p.created_at ? new Date(p.created_at).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "—"}
                          </span>
                          {p.solicitado_por && (
                            <span className="text-[10px] text-ink/40 block">Por: {p.solicitado_por}</span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-xs">
                          <span className="rounded bg-sand px-2 py-0.5 font-medium text-sus-950">
                            {rotuloTipoAjuste(p.tipo_ajuste)}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-xs text-ink/75 max-w-sm">
                          <p className="truncate font-medium text-sus-900" title={p.justificativa}>
                            {p.justificativa}
                          </p>
                          {diff.temAlteracao && (
                            <div className="mt-1 flex flex-wrap items-center gap-1">
                              {diff.adicionados.length > 0 && (
                                <span className="inline-flex items-center gap-0.5 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-bold text-emerald-800 border border-emerald-200">
                                  <Plus className="h-2.5 w-2.5" /> {diff.adicionados.length} incluir
                                </span>
                              )}
                              {diff.removidos.length > 0 && (
                                <span className="inline-flex items-center gap-0.5 rounded bg-red-50 px-1.5 py-0.5 text-[10px] font-bold text-red-700 border border-red-200">
                                  <Minus className="h-2.5 w-2.5" /> {diff.removidos.length} remover
                                </span>
                              )}
                              {diff.alterados.length > 0 && (
                                <span className="inline-flex items-center gap-0.5 rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-bold text-amber-800 border border-amber-200">
                                  {diff.alterados.length} qtd. alterada
                                </span>
                              )}
                            </div>
                          )}
                          {!diff.temAlteracao && Array.isArray(p.itens_propostos) && p.itens_propostos.length > 0 && (
                            <span className="mt-0.5 inline-block text-[10px] text-teal font-semibold">
                              {p.itens_propostos.length} item(ns) informado(s)
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-xs">
                          <span
                            className={`rounded-md px-2 py-0.5 font-semibold uppercase text-[10px] ${
                              p.status === "aprovado" || p.status === "aplicado"
                                ? "bg-emerald-100 text-emerald-800"
                                : p.status === "rejeitado"
                                ? "bg-red-100 text-red-700"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {p.status === "aplicado"
                              ? (p.tipo_ajuste === "ajuste_auditoria" || p.tipo_ajuste === "troca_paciente"
                                  ? "Aplicado pela auditoria"
                                  : "Aplicado pelo lab")
                              : p.status}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <Button
                            onClick={() => abrirPedido(p)}
                            className="!h-8 px-3 text-xs"
                          >
                            <MessageSquare className="h-3.5 w-3.5" />
                            {p.status === "pendente" ? "Analisar" : "Ver Detalhes"}
                          </Button>
                        </td>
                      </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* Modal de Análise do Pedido de Ajuste */}
      {pedidoModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/60 p-3 sm:p-5"
          onClick={() => setPedidoModal(null)}
        >
          <div
            className="rise max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-3xl bg-white p-6 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-start justify-between border-b border-sus-900/10 pb-3">
              <div>
                <h3 className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                  <AlertTriangle className="h-5 w-5 text-amber-600" />
                  Análise de Pedido de Ajuste #{pedidoModal.id}
                </h3>
                <p className="mt-0.5 text-xs text-ink/65">
                  Paciente: <strong>{pedidoModal.paciente_nome}</strong> · Lab: <strong>{pedidoModal.laboratorio_nome}</strong>
                </p>
              </div>
              <button
                type="button"
                onClick={() => setPedidoModal(null)}
                className="rounded-xl p-2 text-ink/50 hover:bg-sand transition"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-4 text-xs">
              <div className="rounded-xl bg-sand/30 p-3 border border-sus-900/10 space-y-1">
                <p className="text-[10px] text-ink/50 uppercase font-bold">Tipo de Ajuste</p>
                <p className="font-semibold text-sus-950">{rotuloTipoAjuste(pedidoModal.tipo_ajuste)}</p>
                <p className="text-[10px] text-ink/50 uppercase font-bold mt-2">Justificativa do Laboratório</p>
                <p className="text-ink/85">{pedidoModal.justificativa}</p>
                {pedidoModal.solicitado_por && (
                  <p className="text-[10px] text-ink/50 pt-1">
                    Enviado por: <strong>{pedidoModal.solicitado_por}</strong> em{" "}
                    {pedidoModal.created_at ? new Date(pedidoModal.created_at).toLocaleString("pt-BR") : "—"}
                  </p>
                )}
              </div>

              {/* Conferência e edição da lista de exames do pedido */}
              <div className="rounded-xl border border-sus-900/10 p-3 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-[10px] text-ink/50 uppercase font-bold">
                    Escopo do ajuste · exames do pedido
                  </p>
                  {diffPedido?.temAlteracao && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800">
                      proposta do laboratório
                    </span>
                  )}
                </div>

                {!diffPedido?.temAlteracao && (
                  <div className="rounded-lg bg-sand/40 px-3 py-2 text-[11px] text-ink/70">
                    O laboratório não propôs inclusão ou remoção de exames. Se for o caso,
                    edite a lista final abaixo antes de aprovar; caso contrário, aprovar
                    apenas confirma a conferência sem alterar o pedido.
                  </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {/* Coluna: pedido atual */}
                  <div>
                    <p className="mb-1 text-[11px] font-bold text-ink/60">
                      Pedido atual · {diffPedido?.antes.length ?? 0} exame(s)
                    </p>
                    <div className="space-y-1 max-h-52 overflow-y-auto pr-1">
                      {(diffPedido?.antes ?? []).map((it) => {
                        const removidoLab = diffPedido?.removidos.some(
                          (r) => numero(r.sigtap_id) === numero(it.sigtap_id)
                        );
                        const removidoSec = !composicaoEdicao.has(
                          numero(it.sigtap_id)
                        );
                        const riscado = removidoLab || removidoSec;
                        return (
                          <div
                            key={`antes-${it.sigtap_id}`}
                            className={`flex items-center justify-between rounded-lg px-2.5 py-1.5 ${
                              riscado
                                ? "bg-red-50 border border-red-200 text-red-800"
                                : "bg-sand/40 text-sus-950"
                            }`}
                          >
                            <span className={`font-medium text-[11px] ${riscado ? "line-through" : ""}`}>
                              {descricaoItem(it)}
                            </span>
                            <span className="shrink-0 text-[10px] font-semibold text-ink/60">
                              Qtd: {numero(it.quantidade, 1)}
                              {riscado && " · sair"}
                            </span>
                          </div>
                        );
                      })}
                      {(diffPedido?.antes.length ?? 0) === 0 && (
                        <p className="text-[11px] text-ink/45">Pedido sem exames cadastrados.</p>
                      )}
                    </div>
                  </div>

                  {/* Coluna: lista final (editável) */}
                  <div>
                    <p className="mb-1 flex items-center justify-between text-[11px] font-bold text-ink/60">
                      <span>
                        Lista final · {itensEdicao.length} exame(s)
                      </span>
                      {pedidoModal.status === "pendente" && (
                        <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[9px] font-bold uppercase text-indigo-700 border border-indigo-200">
                          editável
                        </span>
                      )}
                    </p>
                    <div className="space-y-1 max-h-52 overflow-y-auto pr-1">
                      {itensEdicao.map((it) => {
                        const sid = numero(it.sigtap_id);
                        const anterior = diffPedido?.antes.find(
                          (a) => numero(a.sigtap_id) === sid
                        );
                        const incluido = !anterior;
                        const alterado =
                          !!anterior &&
                          numero(anterior.quantidade, 1) !== numero(it.quantidade, 1);
                        return (
                          <div
                            key={`final-${sid}`}
                            className={`flex items-center justify-between gap-1 rounded-lg px-2.5 py-1.5 ${
                              incluido
                                ? "bg-emerald-50 border border-emerald-200 text-emerald-900"
                                : alterado
                                  ? "bg-amber-50 border border-amber-200 text-amber-900"
                                  : "bg-sand/40 text-sus-950"
                            }`}
                          >
                            <span className="min-w-0 flex-1 font-medium text-[11px] leading-snug">
                              {descricaoItem(it)}
                              {incluido && (
                                <span className="ml-1 inline-flex items-center rounded bg-emerald-600 px-1 py-px align-middle text-[9px] font-bold uppercase text-white">
                                  incluir
                                </span>
                              )}
                            </span>
                            <span className="shrink-0 flex items-center gap-1">
                              {pedidoModal.status === "pendente" ? (
                                <>
                                  <button
                                    type="button"
                                    onClick={() => alterarQuantidadeExame(sid, -1)}
                                    disabled={numero(it.quantidade, 1) <= 1}
                                    className="rounded border border-sus-900/15 bg-white p-0.5 text-ink hover:bg-sand disabled:opacity-40"
                                    title="Diminuir quantidade"
                                  >
                                    <Minus className="h-3 w-3" />
                                  </button>
                                  <span className="w-6 text-center text-[10px] font-bold">
                                    {numero(it.quantidade, 1)}
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => alterarQuantidadeExame(sid, 1)}
                                    disabled={numero(it.quantidade, 1) >= 99}
                                    className="rounded border border-sus-900/15 bg-white p-0.5 text-ink hover:bg-sand disabled:opacity-40"
                                    title="Aumentar quantidade"
                                  >
                                    <Plus className="h-3 w-3" />
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => removerExameDaLista(sid)}
                                    className="ml-0.5 rounded border border-red-200 bg-white p-0.5 text-red-600 hover:bg-red-50"
                                    title="Remover exame do pedido"
                                  >
                                    <X className="h-3 w-3" />
                                  </button>
                                </>
                              ) : (
                                <span className="text-[10px] font-semibold text-ink/60">
                                  Qtd: {numero(it.quantidade, 1)}
                                </span>
                              )}
                            </span>
                          </div>
                        );
                      })}
                      {itensEdicao.length === 0 && (
                        <p className="text-[11px] font-semibold text-red-600">
                          O pedido ficaria sem exames — inclua ao menos um procedimento.
                        </p>
                      )}
                    </div>
                  </div>
                </div>

                {pedidoModal.status === "pendente" ? (
                  <div>
                    <p className="mb-1 text-[11px] font-bold text-ink/60">
                      Incluir exame no pedido
                    </p>
                    <div className="relative">
                      <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink/40" />
                      <Input
                        value={buscaSigtap}
                        onChange={(e) => setBuscaSigtap(e.target.value)}
                        placeholder="Buscar exame no catálogo SIGTAP (mín. 3 letras)..."
                        className="!h-9 !pl-8 text-xs"
                      />
                    </div>
                    {resultadosSigtap.length > 0 && (
                      <div className="mt-1 max-h-40 overflow-y-auto rounded-lg border border-sus-900/10 bg-white shadow-sm">
                        {resultadosSigtap.map((proc) => (
                          <button
                            key={proc.id}
                            type="button"
                            onClick={() => adicionarExameNaLista(proc)}
                            className="flex w-full items-start gap-2 border-b border-sus-900/5 px-2.5 py-1.5 text-left last:border-0 hover:bg-sand/50"
                          >
                            <Plus className="mt-0.5 h-3 w-3 shrink-0 text-emerald-600" />
                            <span className="min-w-0">
                              <span className="block text-[11px] font-semibold text-sus-950">
                                {proc.descricao}
                              </span>
                              <span className="block font-mono text-[10px] text-ink/50">
                                {proc.codigo}
                              </span>
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                    {buscaSigtap.trim().length >= 3 && resultadosSigtap.length === 0 && (
                      <p className="mt-1 text-[10px] text-ink/45">
                        Nenhum procedimento encontrado para "{buscaSigtap.trim()}".
                      </p>
                    )}
                  </div>
                ) : null}

                {editouExames && pedidoModal.status === "pendente" && (
                  <div className="rounded-lg border border-indigo-200 bg-indigo-50/70 px-3 py-2 text-[11px] font-medium text-indigo-900">
                    A lista final foi editada pela Secretaria. Ao aprovar, o pedido será
                    gravado exatamente como está acima ({itensEdicao.length} exame(s)),
                    substituindo a proposta do laboratório.
                  </div>
                )}

                {erroEdicao && (
                  <p className="rounded-lg bg-red-50 px-3 py-2 text-[11px] font-semibold text-red-700">
                    {erroEdicao}
                  </p>
                )}
              </div>

              <div>
                <Label>Despacho / Resposta da Secretaria de Saúde</Label>
                <textarea
                  rows={3}
                  value={respostaAnalise}
                  onChange={(e) => setRespostaAnalise(e.target.value)}
                  placeholder="Insira o parecer de aprovação ou motivo da rejeição..."
                  className="w-full rounded-xl border border-sus-900/15 bg-white p-3 text-sm text-ink outline-none focus:border-teal disabled:bg-sand/30 disabled:text-ink/70"
                  disabled={pedidoModal.status !== "pendente"}
                />
              </div>

              {pedidoModal.status === "pendente" ? (
                <div className="flex items-center justify-end gap-2 pt-3 border-t border-sus-900/10">
                  <Button
                    type="button"
                    onClick={() => processarAnalise(false)}
                    disabled={analisando}
                    className="border border-red-200 bg-white text-red-600 hover:bg-red-50 !h-9 text-xs"
                  >
                    <Ban className="h-3.5 w-3.5" /> Rejeitar Ajuste
                  </Button>
                  <Button
                    type="button"
                    onClick={() => processarAnalise(true)}
                    disabled={analisando}
                    className="bg-emerald-600 hover:bg-emerald-700 text-white !h-9 text-xs"
                  >
                    <Check className="h-3.5 w-3.5" />
                    {diffPedido?.temAlteracao || editouExames
                      ? "Aprovar e Aplicar Alterações"
                      : "Aprovar Ajuste"}
                  </Button>
                </div>
              ) : (
                <div className="pt-2 text-center text-xs text-ink/50 border-t border-sus-900/10">
                  Pedido já analisado por <strong>{pedidoModal.analisado_por || "auditor"}</strong> em{" "}
                  {pedidoModal.analisado_em ? new Date(pedidoModal.analisado_em).toLocaleString("pt-BR") : "—"}.
                </div>
              )}
            </div>
          </div>
        </div>
      )}

        </>
      )}
    </div>
  );
}
