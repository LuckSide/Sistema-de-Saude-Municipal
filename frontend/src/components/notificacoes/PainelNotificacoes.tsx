import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  Bell,
  BellOff,
  CheckCheck,
  CheckCircle2,
  Eraser,
  ExternalLink,
  FlaskConical,
  History,
  Inbox,
  LifeBuoy,
  Megaphone,
  MessageSquare,
  Search,
  Send,
  Trash2,
  Users,
  X,
} from "lucide-react";
import {
  enviarNotificacao,
  limparHistoricoNotificacoes,
  listarDestinatariosNotificacao,
  listarNotificacoes,
  type NotificacaoDestinatarios,
  type NotificacaoSistema,
} from "../../services/api";
import { useNotificacoes } from "../../hooks/useNotificacoes";
import { useConfirm } from "../ConfirmDialog";
import { Button, Input, Label } from "../ui/primitives";
import { incluiBusca } from "../../utils/busca";

type Aba = "caixa" | "historico";

const TIPO_INFO: Record<
  string,
  { rotulo: string; Icone: typeof Bell; classe: string }
> = {
  mensagem_admin: {
    rotulo: "Mensagem da administração",
    Icone: Megaphone,
    classe: "bg-teal/10 text-teal border-teal/25",
  },
  laudo_aprovado: {
    rotulo: "Laudo aprovado",
    Icone: CheckCircle2,
    classe: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
  laudo_rejeitado: {
    rotulo: "Laudo rejeitado",
    Icone: AlertTriangle,
    classe: "bg-rose-50 text-rose-700 border-rose-200",
  },
  laudo_reenvio: {
    rotulo: "Reenvio de laudo",
    Icone: AlertTriangle,
    classe: "bg-amber-50 text-amber-800 border-amber-200",
  },
  ajuste_aprovado: {
    rotulo: "Ajuste aprovado",
    Icone: CheckCircle2,
    classe: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
  ajuste_rejeitado: {
    rotulo: "Ajuste rejeitado",
    Icone: AlertTriangle,
    classe: "bg-rose-50 text-rose-700 border-rose-200",
  },
  ticket_aberto: {
    rotulo: "Chamado de suporte",
    Icone: LifeBuoy,
    classe: "bg-indigo-50 text-indigo-700 border-indigo-200",
  },
  ticket_resposta: {
    rotulo: "Resposta do suporte",
    Icone: MessageSquare,
    classe: "bg-sky-50 text-sky-700 border-sky-200",
  },
};

const ROTULO_DADO: Record<string, string> = {
  pedido: "Pedido",
  paciente: "Paciente",
  cpf: "CPF",
  laboratorio: "Laboratório",
  data_agendada: "Data agendada",
  acao: "Ação",
  parecer: "Parecer da Secretaria",
  auditor: "Auditor",
  exames: "Exames do pedido",
  resposta: "Resposta",
  analista: "Analista",
  aprovado: "Aprovado",
  ticket: "Chamado",
  usuario: "Usuário",
  tipo: "Tipo",
  descricao: "Descrição",
  pagina_url: "Página",
  status: "Status",
  administrador: "Administrador",
  remetente: "Remetente",
  destinatarios: "Destinatários",
};

function infoTipo(tipo: string) {
  return (
    TIPO_INFO[tipo] || {
      rotulo: tipo.replace(/_/g, " "),
      Icone: Bell,
      classe: "bg-sand text-sus-900 border-sus-900/15",
    }
  );
}

function dataHora(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
}

function tempoRelativo(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const diff = Date.now() - d.getTime();
  const min = Math.round(diff / 60000);
  if (min < 1) return "agora";
  if (min < 60) return `${min} min atrás`;
  const h = Math.round(min / 60);
  if (h < 24) return `${h} h atrás`;
  const dias = Math.round(h / 24);
  if (dias === 1) return "ontem";
  if (dias < 7) return `${dias} dias atrás`;
  return d.toLocaleDateString("pt-BR");
}

function formatarValorDado(chave: string, valor: unknown): string {
  if (valor == null || valor === "") return "—";
  if (Array.isArray(valor)) return valor.length ? valor.join(", ") : "—";
  if (typeof valor === "boolean") return valor ? "Sim" : "Não";
  if (chave === "aprovado") return valor ? "Sim" : "Não";
  if (chave === "data_agendada" && typeof valor === "string" && /^\d{4}-\d{2}-\d{2}/.test(valor)) {
    return valor.slice(0, 10).split("-").reverse().join("/");
  }
  return String(valor);
}

function resumoTexto(n: NotificacaoSistema): string {
  const texto = (n.mensagem || "").replace(/\s+/g, " ").trim();
  return texto.length > 160 ? `${texto.slice(0, 157)}…` : texto;
}

export default function PainelNotificacoes() {
  const { confirmar } = useConfirm();
  const navigate = useNavigate();
  const {
    painelAberto,
    fecharPainel,
    resumo,
    versao,
    marcarLida,
    marcarTodasLidas,
    limparCaixa,
    recarregar,
    podeEnviar,
  } = useNotificacoes();

  const [aba, setAba] = useState<Aba>("caixa");
  const [lista, setLista] = useState<NotificacaoSistema[]>([]);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  const [detalhe, setDetalhe] = useState<NotificacaoSistema | null>(null);
  const [compondo, setCompondo] = useState(false);

  useEffect(() => {
    if (!painelAberto) return;
    let ativo = true;
    setCarregando(true);
    setErro("");
    listarNotificacoes(aba)
      .then((r) => {
        if (ativo) setLista(r);
      })
      .catch(() => {
        if (ativo) setErro("Não foi possível carregar as notificações.");
      })
      .finally(() => {
        if (ativo) setCarregando(false);
      });
    return () => {
      ativo = false;
    };
  }, [painelAberto, aba, versao]);

  // Ao fechar, volta para a lista na próxima abertura.
  useEffect(() => {
    if (painelAberto) return;
    setCompondo(false);
    setDetalhe(null);
    setOk("");
    setErro("");
  }, [painelAberto]);

  // Esc fecha o painel (ou o diálogo de detalhe, se estiver aberto).
  useEffect(() => {
    if (!painelAberto) return;
    const aoTeclar = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (detalhe) setDetalhe(null);
      else if (compondo) setCompondo(false);
      else fecharPainel();
    };
    window.addEventListener("keydown", aoTeclar);
    return () => window.removeEventListener("keydown", aoTeclar);
  }, [painelAberto, detalhe, compondo, fecharPainel]);

  const naoLidas = resumo.nao_lidas;

  async function abrirDetalhe(n: NotificacaoSistema) {
    setDetalhe(n);
    if (!n.lida && !n.arquivada_em) {
      try {
        await marcarLida(n.id);
        setLista((atual) =>
          atual.map((x) => (x.id === n.id ? { ...x, lida: true } : x))
        );
      } catch {
        /* o detalhe abre mesmo se a marcação falhar */
      }
    }
  }

  async function acaoLimpar() {
    if (aba === "historico") {
      const conf = await confirmar({
        titulo: "Limpar histórico de notificações",
        descricao:
          "As notificações do histórico serão apagadas definitivamente. Esta ação não pode ser desfeita.",
        textoConfirmar: "Apagar histórico",
        variante: "danger",
      });
      if (!conf) return;
      try {
        await limparHistoricoNotificacoes();
        await recarregar();
        setOk("Histórico de notificações apagado.");
        setLista([]);
      } catch {
        setErro("Não foi possível limpar o histórico.");
      }
      return;
    }

    if (lista.length === 0) return;
    const conf = await confirmar({
      titulo: "Limpar notificações",
      descricao:
        "As notificações da caixa serão movidas para o Histórico de notificações. Nada é apagado e você pode consultá-las depois.",
      textoConfirmar: "Limpar caixa",
      variante: "primary",
    });
    if (!conf) return;
    try {
      await limparCaixa();
      setLista([]);
      setOk("Notificações movidas para o histórico.");
    } catch {
      setErro("Não foi possível limpar as notificações.");
    }
  }

  async function acaoMarcarTodas() {
    try {
      await marcarTodasLidas();
      setLista((atual) => atual.map((n) => ({ ...n, lida: true })));
      setOk("Todas as notificações foram marcadas como lidas.");
    } catch {
      setErro("Não foi possível marcar as notificações como lidas.");
    }
  }

  function irPara(link: string) {
    fecharPainel();
    setDetalhe(null);
    navigate(link);
  }

  if (!painelAberto) return null;

  return (
    <div
      className="fixed inset-0 z-[60] flex items-start justify-center bg-sus-950/60 p-2 sm:p-4"
      onClick={fecharPainel}
      role="dialog"
      aria-modal="true"
      aria-label="Notificações"
    >
      <div
        className="rise mt-6 flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-3xl bg-white shadow-2xl sm:mt-10"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Cabeçalho */}
        <div className="flex items-start justify-between gap-3 border-b border-sus-900/10 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <span className="relative grid h-9 w-9 place-items-center rounded-xl bg-teal/10 text-teal border border-teal/25">
              <Bell className="h-5 w-5" />
              {naoLidas > 0 && (
                <span className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full bg-red-500 ring-2 ring-white" />
              )}
            </span>
            <div>
              <h2 className="font-display text-base font-bold text-sus-950">Notificações</h2>
              <p className="text-[11px] text-ink/60">
                {naoLidas > 0
                  ? `${naoLidas} não lida(s) na caixa`
                  : "Você está em dia com as notificações"}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={fecharPainel}
            className="rounded-xl p-2 text-ink/50 transition hover:bg-sand"
            aria-label="Fechar notificações"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Abas */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sus-900/10 px-5 py-2.5">
          <div className="flex items-center gap-1 rounded-2xl bg-sand/70 p-1">
            <button
              type="button"
              onClick={() => {
                setAba("caixa");
                setCompondo(false);
                setOk("");
              }}
              className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                aba === "caixa" && !compondo
                  ? "bg-white text-sus-950 shadow-xs"
                  : "text-ink/65 hover:text-sus-950"
              }`}
            >
              <Inbox className="h-3.5 w-3.5" />
              Caixa
              {resumo.caixa > 0 && (
                <span className="rounded-full bg-sus-900/10 px-1.5 text-[10px] font-bold">
                  {resumo.caixa}
                </span>
              )}
            </button>
            <button
              type="button"
              onClick={() => {
                setAba("historico");
                setCompondo(false);
                setOk("");
              }}
              className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                aba === "historico" && !compondo
                  ? "bg-white text-sus-950 shadow-xs"
                  : "text-ink/65 hover:text-sus-950"
              }`}
            >
              <History className="h-3.5 w-3.5" />
              Histórico de notificações
              {resumo.historico > 0 && (
                <span className="rounded-full bg-sus-900/10 px-1.5 text-[10px] font-bold">
                  {resumo.historico}
                </span>
              )}
            </button>
            {podeEnviar && (
              <button
                type="button"
                onClick={() => {
                  setCompondo(true);
                  setOk("");
                }}
                className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                  compondo
                    ? "bg-white text-sus-950 shadow-xs"
                    : "text-ink/65 hover:text-sus-950"
                }`}
              >
                <Send className="h-3.5 w-3.5" />
                Nova mensagem
              </button>
            )}
          </div>

          {!compondo && (
            <div className="flex items-center gap-1.5">
              {aba === "caixa" && naoLidas > 0 && (
                <button
                  type="button"
                  onClick={() => void acaoMarcarTodas()}
                  className="inline-flex items-center gap-1 rounded-lg border border-sus-900/15 bg-white px-2 py-1.5 text-[11px] font-semibold text-ink hover:bg-sand"
                >
                  <CheckCheck className="h-3.5 w-3.5" /> Marcar todas como lidas
                </button>
              )}
              <button
                type="button"
                onClick={() => void acaoLimpar()}
                disabled={aba === "caixa" ? lista.length === 0 : resumo.historico === 0}
                className="inline-flex items-center gap-1 rounded-lg border border-sus-900/15 bg-white px-2 py-1.5 text-[11px] font-semibold text-ink hover:bg-sand disabled:cursor-not-allowed disabled:opacity-45"
                title={
                  aba === "caixa"
                    ? "Move as notificações da caixa para o histórico"
                    : "Apaga definitivamente o histórico"
                }
              >
                {aba === "caixa" ? (
                  <>
                    <Eraser className="h-3.5 w-3.5" /> Limpar
                  </>
                ) : (
                  <>
                    <Trash2 className="h-3.5 w-3.5" /> Limpar histórico
                  </>
                )}
              </button>
            </div>
          )}
        </div>

        {(erro || ok) && (
          <div className="px-5 pt-3">
            {erro && (
              <p className="rounded-xl bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                {erro}
              </p>
            )}
            {ok && (
              <p className="rounded-xl bg-teal/10 px-3 py-2 text-xs font-medium text-teal">
                {ok}
              </p>
            )}
          </div>
        )}

        {/* Conteúdo */}
        {compondo ? (
          <FormularioNovaMensagem
            onCancelar={() => setCompondo(false)}
            onEnviado={(mensagem) => {
              setCompondo(false);
              setAba("caixa");
              setOk(mensagem);
              void recarregar();
            }}
          />
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3 sm:px-5">
            {carregando ? (
              <div className="py-12 text-center text-xs text-ink/50">
                <div className="mx-auto mb-2 h-6 w-6 animate-spin rounded-full border-2 border-teal border-t-transparent" />
                Carregando notificações…
              </div>
            ) : lista.length === 0 ? (
              <div className="py-14 text-center">
                {aba === "caixa" ? (
                  <BellOff className="mx-auto mb-2 h-8 w-8 text-ink/25" />
                ) : (
                  <History className="mx-auto mb-2 h-8 w-8 text-ink/25" />
                )}
                <p className="text-sm font-semibold text-sus-950">
                  {aba === "caixa"
                    ? "Nenhuma notificação na caixa"
                    : "Histórico de notificações vazio"}
                </p>
                <p className="mt-1 text-xs text-ink/55">
                  {aba === "caixa"
                    ? "Avisos de laudos, ajustes, chamados e mensagens da administração aparecem aqui."
                    : "As notificações que você limpar da caixa ficam guardadas nesta aba."}
                </p>
              </div>
            ) : (
              <ul className="space-y-2">
                {lista.map((n) => {
                  const info = infoTipo(n.tipo);
                  const Icone = info.Icone;
                  const naoLida = !n.lida && !n.arquivada_em;
                  return (
                    <li key={n.id}>
                      <button
                        type="button"
                        onClick={() => void abrirDetalhe(n)}
                        className={`w-full rounded-2xl border px-3.5 py-3 text-left transition hover:border-teal/40 hover:bg-sand/30 ${
                          naoLida
                            ? "border-teal/30 bg-teal/[0.04]"
                            : "border-sus-900/10 bg-white"
                        }`}
                      >
                        <div className="flex items-start gap-2.5">
                          <span
                            className={`mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-xl border ${info.classe}`}
                          >
                            <Icone className="h-4 w-4" />
                          </span>
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {naoLida && (
                                <span className="h-2 w-2 rounded-full bg-red-500" aria-label="Não lida" />
                              )}
                              <p className="truncate text-sm font-bold text-sus-950">
                                {n.titulo || info.rotulo}
                              </p>
                              <span className="rounded bg-sand px-1.5 py-0.5 text-[9px] font-bold uppercase text-sus-900/60">
                                {info.rotulo}
                              </span>
                            </div>
                            <p className="mt-0.5 line-clamp-2 text-xs text-ink/70">
                              {resumoTexto(n)}
                            </p>
                            <p className="mt-1 flex flex-wrap items-center gap-2 text-[10px] text-ink/50">
                              <span>{tempoRelativo(n.criado_em)}</span>
                              {n.remetente_nome && <span>· {n.remetente_nome}</span>}
                              {n.link && (
                                <span className="inline-flex items-center gap-0.5 font-semibold text-teal">
                                  · abrir registro <ArrowRight className="h-2.5 w-2.5" />
                                </span>
                              )}
                            </p>
                          </div>
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}
      </div>

      {/* Diálogo de detalhe */}
      {detalhe && (
        <div
          className="fixed inset-0 z-[70] grid place-items-center bg-sus-950/60 p-3"
          onClick={() => setDetalhe(null)}
        >
          <div
            className="rise max-h-[85vh] w-full max-w-xl overflow-y-auto rounded-3xl bg-white p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {(() => {
              const info = infoTipo(detalhe.tipo);
              const Icone = info.Icone;
              const entradas = Object.entries(detalhe.dados || {}).filter(
                ([, v]) => v != null && v !== ""
              );
              return (
                <>
                  <div className="flex items-start justify-between gap-3 border-b border-sus-900/10 pb-3">
                    <div className="flex items-start gap-2.5">
                      <span
                        className={`mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-xl border ${info.classe}`}
                      >
                        <Icone className="h-5 w-5" />
                      </span>
                      <div>
                        <p className="font-display text-base font-bold text-sus-950">
                          {detalhe.titulo || info.rotulo}
                        </p>
                        <p className="mt-0.5 text-[11px] text-ink/60">
                          {info.rotulo}
                          {detalhe.remetente_nome ? ` · de ${detalhe.remetente_nome}` : ""} ·{" "}
                          {dataHora(detalhe.criado_em)}
                        </p>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => setDetalhe(null)}
                      className="rounded-lg p-1.5 text-ink/50 hover:bg-sand"
                      aria-label="Fechar detalhe"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>

                  <p className="mt-3 whitespace-pre-line text-sm leading-relaxed text-sus-950">
                    {detalhe.mensagem}
                  </p>

                  {entradas.length > 0 && (
                    <div className="mt-4 rounded-2xl border border-sus-900/10 bg-sand/25 p-3">
                      <p className="mb-2 text-[10px] font-bold uppercase tracking-wide text-sus-900/55">
                        Dados completos
                      </p>
                      <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 sm:grid-cols-2">
                        {entradas.map(([chave, valor]) => (
                          <div key={chave} className="min-w-0">
                            <dt className="text-[10px] font-semibold uppercase text-ink/45">
                              {ROTULO_DADO[chave] || chave.replace(/_/g, " ")}
                            </dt>
                            <dd className="break-words text-xs font-medium text-sus-950">
                              {formatarValorDado(chave, valor)}
                            </dd>
                          </div>
                        ))}
                      </dl>
                    </div>
                  )}

                  <div className="mt-4 flex flex-wrap items-center justify-end gap-2 border-t border-sus-900/10 pt-3">
                    <Button
                      type="button"
                      onClick={() => setDetalhe(null)}
                      className="border border-sus-900/15 bg-white text-ink hover:bg-sand !h-9 text-xs"
                    >
                      Fechar
                    </Button>
                    {detalhe.link && (
                      <Button
                        type="button"
                        onClick={() => irPara(detalhe.link)}
                        className="bg-teal text-sus-950 font-bold !h-9 text-xs inline-flex items-center gap-1.5"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                        {detalhe.tipo.startsWith("ticket")
                          ? "Abrir chamados de suporte"
                          : "Abrir o pedido na recepção e coleta"}
                      </Button>
                    )}
                  </div>
                </>
              );
            })()}
          </div>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Envio de mensagens por administradores
// ---------------------------------------------------------------------------

type ModoDestino = "todos" | "laboratorios" | "laboratorio" | "usuarios";

function FormularioNovaMensagem({
  onCancelar,
  onEnviado,
}: {
  onCancelar: () => void;
  onEnviado: (mensagem: string) => void;
}) {
  const [titulo, setTitulo] = useState("");
  const [mensagem, setMensagem] = useState("");
  const [modo, setModo] = useState<ModoDestino>("laboratorios");
  const [labSelecionado, setLabSelecionado] = useState<number | "">("");
  const [usuariosSelecionados, setUsuariosSelecionados] = useState<number[]>([]);
  const [buscaUsuario, setBuscaUsuario] = useState("");
  const [destinatarios, setDestinatarios] = useState<NotificacaoDestinatarios | null>(null);
  const [carregandoDest, setCarregandoDest] = useState(true);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState("");

  useEffect(() => {
    let ativo = true;
    listarDestinatariosNotificacao()
      .then((r) => {
        if (ativo) setDestinatarios(r);
      })
      .catch(() => {
        if (ativo) setErro("Não foi possível carregar a lista de destinatários.");
      })
      .finally(() => {
        if (ativo) setCarregandoDest(false);
      });
    return () => {
      ativo = false;
    };
  }, []);

  const usuariosFiltrados = useMemo(() => {
    const lista = destinatarios?.usuarios ?? [];
    if (!buscaUsuario.trim()) return lista;
    return lista.filter(
      (u) =>
        incluiBusca(u.nome, buscaUsuario) ||
        incluiBusca(u.username, buscaUsuario) ||
        incluiBusca(u.laboratorio_nome, buscaUsuario)
    );
  }, [destinatarios, buscaUsuario]);

  function alternarUsuario(id: number) {
    setUsuariosSelecionados((atual) =>
      atual.includes(id) ? atual.filter((x) => x !== id) : [...atual, id]
    );
  }

  async function enviar() {
    setErro("");
    if (titulo.trim().length < 3) {
      setErro("Informe um título com pelo menos 3 caracteres.");
      return;
    }
    if (mensagem.trim().length < 3) {
      setErro("Escreva a mensagem que será enviada.");
      return;
    }
    if (modo === "laboratorio" && !labSelecionado) {
      setErro("Selecione o laboratório que receberá a mensagem.");
      return;
    }
    if (modo === "usuarios" && usuariosSelecionados.length === 0) {
      setErro("Selecione ao menos um usuário.");
      return;
    }

    setEnviando(true);
    try {
      const r = await enviarNotificacao({
        titulo: titulo.trim(),
        mensagem: mensagem.trim(),
        todos: modo === "todos",
        grupos: modo === "laboratorios" ? ["laboratorios"] : [],
        laboratorios_ids: modo === "laboratorio" ? [Number(labSelecionado)] : [],
        usuarios_ids: modo === "usuarios" ? usuariosSelecionados : [],
      });
      onEnviado(r.mensagem || `Notificação enviada para ${r.total} usuário(s).`);
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Não foi possível enviar a notificação.");
    } finally {
      setEnviando(false);
    }
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
      <p className="mb-3 text-[11px] text-ink/60">
        Envie uma mensagem para qualquer usuário, para um laboratório inteiro ou para todos
        os usuários do sistema. A mensagem aparece no sino de cada destinatário.
      </p>

      <div className="space-y-3">
        <div>
          <Label>Título</Label>
          <Input
            value={titulo}
            onChange={(e) => setTitulo(e.target.value)}
            maxLength={160}
            placeholder="Ex.: Coleta suspensa no feriado"
            className="!h-10 text-sm"
          />
        </div>

        <div>
          <Label>Mensagem</Label>
          <textarea
            value={mensagem}
            onChange={(e) => setMensagem(e.target.value)}
            rows={4}
            maxLength={4000}
            placeholder="Escreva a mensagem completa que o usuário verá ao abrir a notificação…"
            className="w-full rounded-xl border border-sus-900/15 bg-white p-3 text-sm text-ink outline-none focus:border-teal"
          />
        </div>

        <div>
          <Label>Destinatários</Label>
          <div className="mt-1 grid grid-cols-2 gap-1.5 sm:grid-cols-4">
            {(
              [
                ["todos", "Todos os usuários", Users],
                ["laboratorios", "Todos os laboratórios", FlaskConical],
                ["laboratorio", "Um laboratório", FlaskConical],
                ["usuarios", "Usuários específicos", Users],
              ] as [ModoDestino, string, typeof Users][]
            ).map(([valor, rotulo, Icone]) => (
              <button
                key={valor}
                type="button"
                onClick={() => setModo(valor)}
                aria-pressed={modo === valor}
                className={`flex items-center justify-center gap-1.5 rounded-xl border px-2 py-2 text-[11px] font-semibold transition ${
                  modo === valor
                    ? "border-teal bg-teal/10 text-sus-950"
                    : "border-sus-900/15 bg-white text-ink/70 hover:bg-sand/50"
                }`}
              >
                <Icone className="h-3.5 w-3.5" />
                {rotulo}
              </button>
            ))}
          </div>
        </div>

        {modo === "laboratorio" && (
          <div>
            <Label>Laboratório</Label>
            <select
              value={labSelecionado}
              onChange={(e) =>
                setLabSelecionado(e.target.value ? Number(e.target.value) : "")
              }
              className="mt-1 w-full rounded-xl border border-sus-900/15 bg-white px-3 py-2 text-sm text-ink outline-none focus:border-teal"
              disabled={carregandoDest}
            >
              <option value="">Selecione…</option>
              {(destinatarios?.laboratorios ?? []).map((lab) => (
                <option key={lab.id} value={lab.id}>
                  {lab.nome} ({lab.total_usuarios} usuário(s))
                </option>
              ))}
            </select>
          </div>
        )}

        {modo === "usuarios" && (
          <div>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/40" />
              <Input
                value={buscaUsuario}
                onChange={(e) => setBuscaUsuario(e.target.value)}
                placeholder="Buscar usuário por nome, login ou laboratório…"
                className="!pl-9 !h-9 text-xs"
              />
            </div>
            <div className="mt-1.5 max-h-44 overflow-y-auto rounded-xl border border-sus-900/10 divide-y divide-sus-900/5">
              {carregandoDest ? (
                <p className="px-3 py-4 text-center text-xs text-ink/50">Carregando usuários…</p>
              ) : usuariosFiltrados.length === 0 ? (
                <p className="px-3 py-4 text-center text-xs text-ink/50">Nenhum usuário encontrado.</p>
              ) : (
                usuariosFiltrados.map((u) => (
                  <label
                    key={u.id}
                    className="flex cursor-pointer items-center gap-2 px-3 py-1.5 text-xs hover:bg-sand/40"
                  >
                    <input
                      type="checkbox"
                      checked={usuariosSelecionados.includes(u.id)}
                      onChange={() => alternarUsuario(u.id)}
                      className="rounded border-sus-900/25 text-teal"
                    />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium text-sus-950">{u.nome}</span>
                      <span className="block text-[10px] text-ink/50">
                        {u.username}
                        {u.laboratorio_nome ? ` · ${u.laboratorio_nome}` : ""}
                        {u.is_superuser ? " · administrador" : ""}
                      </span>
                    </span>
                  </label>
                ))
              )}
            </div>
            {usuariosSelecionados.length > 0 && (
              <p className="mt-1 text-[11px] font-semibold text-teal">
                {usuariosSelecionados.length} usuário(s) selecionado(s)
              </p>
            )}
          </div>
        )}

        {erro && (
          <p className="rounded-xl bg-red-50 px-3 py-2 text-xs font-medium text-red-700">{erro}</p>
        )}

        <div className="flex items-center justify-end gap-2 border-t border-sus-900/10 pt-3">
          <Button
            type="button"
            onClick={onCancelar}
            disabled={enviando}
            className="border border-sus-900/15 bg-white text-ink hover:bg-sand !h-9 text-xs"
          >
            Cancelar
          </Button>
          <Button
            type="button"
            onClick={() => void enviar()}
            disabled={enviando}
            className="bg-teal text-sus-950 font-bold !h-9 text-xs inline-flex items-center gap-1.5"
          >
            <Send className="h-3.5 w-3.5" />
            {enviando ? "Enviando…" : "Enviar notificação"}
          </Button>
        </div>
      </div>
    </div>
  );
}
