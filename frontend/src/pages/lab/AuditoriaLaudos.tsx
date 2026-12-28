import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Eye,
  FileCheck,
  FileText,
  Filter,
  FlaskConical,
  Pencil,
  Plus,
  RefreshCw,
  Save,
  Search,
  ShieldAlert,
  Trash2,
  User,
  UserCog,
  X,
} from "lucide-react";
import {
  labAuditoriaLaudosListar,
  labAuditoriaLaudoAlterarExames,
  labAuditoriaLaudoAlterarPaciente,
  labAuditoriaLaudoDecidir,
  labAbrirLaudoPdf,
  labFetchLaudoPdfBlob,
  labLaudoPdfUrl,
  labReconferirLaudo,
  labSigtap,
  msgErroBlob,
  pagData,
  tfdBuscarPacientesPec,
  type LabAuditoriaExame,
  type LabAuditoriaItem,
  type LabReconferencia,
  type PacientePec,
  type SigtapProc,
} from "../../services/api";
import { Button, Card, Input, Label, Select } from "../../components/ui/primitives";
import { useConfirm } from "../../components/ConfirmDialog";
import { incluiBusca, normalizarBusca } from "../../utils/busca";

function resumoReconferencia(r: LabReconferencia): string {
  const partes = [
    `${r.total_encontrados}/${r.total_solicitados} exames conferidos no PDF`,
  ];
  if (r.total_faltantes) partes.push(`${r.total_faltantes} faltante(s)`);
  if (r.total_adicionais) partes.push(`${r.total_adicionais} adicional(is)`);
  if (!r.match_paciente_ok) partes.push("paciente não identificado");
  else if ((r.paciente_criterio_match || "").startsWith("AVISO"))
    partes.push("aviso no CPF/nome do paciente");
  return partes.join(", ");
}

function ehAvisoPaciente(matchOk: boolean, criterio?: string | null): boolean {
  return Boolean(matchOk && (criterio || "").startsWith("AVISO"));
}

export default function AuditoriaLaudos() {
  const { confirmar } = useConfirm();
  const [lista, setLista] = useState<LabAuditoriaItem[]>([]);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");

  // Filtros
  const [filtroStatus, setFiltroStatus] = useState<string>("em_revisao_secretaria");
  const [busca, setBusca] = useState("");

  // Item selecionado para auditoria detalhada
  const [itemSelecionado, setItemSelecionado] = useState<LabAuditoriaItem | null>(null);
  const [pdfBlobUrl, setPdfBlobUrl] = useState<string>("");
  const [pdfErro, setPdfErro] = useState("");
  const [pdfCarregando, setPdfCarregando] = useState(false);
  const [pdfTentativa, setPdfTentativa] = useState(0);
  const [parecerAuditor, setParecerAuditor] = useState("");
  const [processandoDecisao, setProcessandoDecisao] = useState(false);
  const [reconferindoId, setReconferindoId] = useState<number | null>(null);
  const [reprocessandoLote, setReprocessandoLote] = useState(false);

  // Edição dos exames do pedido e do paciente pelo auditor da Secretaria.
  const [itensEdicao, setItensEdicao] = useState<LabAuditoriaExame[]>([]);
  const [motivoExames, setMotivoExames] = useState("");
  const [mostrarBuscaProc, setMostrarBuscaProc] = useState(false);
  const [buscaProcAud, setBuscaProcAud] = useState("");
  const [procsAud, setProcsAud] = useState<SigtapProc[]>([]);
  const [salvandoExames, setSalvandoExames] = useState(false);
  // A edição dos exames fica num modal próprio para não ocupar a tela de auditoria.
  const [mostrarEdicaoExames, setMostrarEdicaoExames] = useState(false);
  const [mostrarTrocaPaciente, setMostrarTrocaPaciente] = useState(false);
  const [buscaPacienteAud, setBuscaPacienteAud] = useState("");
  const [resultadosPacAud, setResultadosPacAud] = useState<PacientePec[]>([]);
  const [buscandoPacAud, setBuscandoPacAud] = useState(false);
  const [motivoPaciente, setMotivoPaciente] = useState("");
  const [trocandoPaciente, setTrocandoPaciente] = useState(false);
  const [erroModal, setErroModal] = useState("");
  const [okModal, setOkModal] = useState("");

  // Busca de exames SIGTAP para incluir no pedido auditado.
  useEffect(() => {
    if (!itemSelecionado || !mostrarBuscaProc) return;
    const termo = buscaProcAud.trim();
    if (termo.length < 2) {
      setProcsAud([]);
      return;
    }
    const t = setTimeout(() => {
      labSigtap(termo, undefined, 1, 20, true)
        .then((r) => setProcsAud(pagData<SigtapProc>(r)))
        .catch(() => setProcsAud([]));
    }, 250);
    return () => clearTimeout(t);
  }, [buscaProcAud, mostrarBuscaProc, itemSelecionado?.solicitacao_id]);

  // Busca de paciente para corrigir o vínculo do pedido auditado.
  useEffect(() => {
    if (!itemSelecionado || !mostrarTrocaPaciente) return;
    const termo = buscaPacienteAud.trim();
    if (termo.length < 2) {
      setResultadosPacAud([]);
      setBuscandoPacAud(false);
      return;
    }
    let ativo = true;
    setBuscandoPacAud(true);
    const t = setTimeout(() => {
      tfdBuscarPacientesPec(termo)
        .then((r) => {
          if (!ativo) return;
          setResultadosPacAud(
            (r?.resultados || []).filter((p) => p.origem === "local" && p.id != null)
          );
        })
        .catch(() => {
          if (ativo) setResultadosPacAud([]);
        })
        .finally(() => {
          if (ativo) setBuscandoPacAud(false);
        });
    }, 300);
    return () => {
      ativo = false;
      clearTimeout(t);
    };
  }, [buscaPacienteAud, mostrarTrocaPaciente, itemSelecionado?.solicitacao_id]);

  useEffect(() => {
    let ativo = true;
    let urlCriada = "";
    if (!itemSelecionado) {
      setPdfBlobUrl("");
      setPdfErro("");
      setPdfCarregando(false);
      return;
    }
    setPdfBlobUrl("");
    setPdfErro("");
    setPdfCarregando(true);
    labFetchLaudoPdfBlob(itemSelecionado.solicitacao_id)
      .then((blob) => {
        urlCriada = URL.createObjectURL(blob);
        if (ativo) {
          setPdfBlobUrl(urlCriada);
        } else {
          URL.revokeObjectURL(urlCriada);
        }
      })
      .catch(async (e) => {
        if (ativo) setPdfErro(await msgErroBlob(e));
      })
      .finally(() => {
        if (ativo) setPdfCarregando(false);
      });
    return () => {
      ativo = false;
      if (urlCriada) URL.revokeObjectURL(urlCriada);
    };
  }, [itemSelecionado?.solicitacao_id, pdfTentativa]);

  async function carregar() {
    setCarregando(true);
    setErro("");
    try {
      const dados = await labAuditoriaLaudosListar({
        status: filtroStatus !== "todos" ? filtroStatus : undefined,
        limit: 100,
      });
      setLista(dados);
    } catch {
      setErro("Falha ao carregar fila de auditoria de laudos.");
    } finally {
      setCarregando(false);
    }
  }

  useEffect(() => {
    carregar();
  }, [filtroStatus]);

  const listaFiltrada = lista.filter((item) => {
    if (!busca.trim()) return true;
    return (
      incluiBusca(item.paciente_nome, busca) ||
      incluiBusca(item.paciente_cpf, busca) ||
      incluiBusca(item.laboratorio_nome, busca) ||
      String(item.solicitacao_id).includes(busca.trim())
    );
  });

  function abrirAuditoria(item: LabAuditoriaItem) {
    setItemSelecionado(item);
    setParecerAuditor("");
    setItensEdicao((item.itens || []).map((it) => ({ ...it, quantidade: it.quantidade || 1 })));
    setMotivoExames("");
    setMostrarBuscaProc(false);
    setMostrarEdicaoExames(false);
    setBuscaProcAud("");
    setProcsAud([]);
    setMostrarTrocaPaciente(false);
    setBuscaPacienteAud("");
    setResultadosPacAud([]);
    setMotivoPaciente("");
    setErroModal("");
    setOkModal("");
  }

  function examesMudaram(): boolean {
    if (!itemSelecionado) return false;
    const atuais = [...(itemSelecionado.itens || [])]
      .map((it) => `${it.sigtap_id}:${it.quantidade || 1}`)
      .sort();
    const novos = [...itensEdicao]
      .map((it) => `${it.sigtap_id}:${it.quantidade || 1}`)
      .sort();
    return atuais.join("|") !== novos.join("|");
  }

  function adicionarProcAud(proc: SigtapProc) {
    setItensEdicao((atual) => {
      const idx = atual.findIndex((it) => Number(it.sigtap_id) === Number(proc.id));
      if (idx >= 0) {
        return atual.map((it, i) =>
          i === idx ? { ...it, quantidade: Math.min(99, (it.quantidade || 1) + 1) } : it
        );
      }
      return [
        ...atual,
        {
          sigtap_id: proc.id,
          codigo: proc.codigo,
          descricao: proc.descricao,
          quantidade: 1,
        },
      ];
    });
    setBuscaProcAud("");
    setProcsAud([]);
    setMostrarBuscaProc(false);
  }

  function alterarQuantidadeAud(sigtapId: number, quantidade: number) {
    const qtd = Math.max(1, Math.min(99, Number.isFinite(quantidade) ? quantidade : 1));
    setItensEdicao((atual) =>
      atual.map((it) =>
        Number(it.sigtap_id) === Number(sigtapId) ? { ...it, quantidade: qtd } : it
      )
    );
  }

  async function salvarExamesAuditoria() {
    if (!itemSelecionado) return;
    if (itensEdicao.length === 0) {
      setErroModal("O pedido deve manter ao menos um exame. Para cancelar o pedido inteiro, use o fluxo de cancelamento.");
      return;
    }
    if (!examesMudaram()) {
      setErroModal("Nenhuma alteração foi feita na lista de exames.");
      return;
    }
    setSalvandoExames(true);
    setErroModal("");
    setOkModal("");
    try {
      const res = await labAuditoriaLaudoAlterarExames(itemSelecionado.solicitacao_id, {
        itens: itensEdicao.map((it) => ({
          sigtap_id: Number(it.sigtap_id),
          quantidade: it.quantidade || 1,
        })),
        justificativa: motivoExames.trim() || undefined,
      });
      const itensAtualizados = (res.itens || []) as LabAuditoriaExame[];
      const atualizado: LabAuditoriaItem = {
        ...itemSelecionado,
        itens: itensAtualizados.map((it) => ({ ...it, quantidade: it.quantidade || 1 })),
      };
      setItemSelecionado(atualizado);
      setItensEdicao(atualizado.itens || []);
      setLista((prev) =>
        prev.map((x) => (x.solicitacao_id === atualizado.solicitacao_id ? atualizado : x))
      );
      setMotivoExames("");
      setMostrarEdicaoExames(false);
      setOkModal(res.mensagem || "Exames do pedido atualizados.");
      await reconferirLaudo(atualizado);
    } catch (e: any) {
      setErroModal(e?.response?.data?.detail || "Não foi possível alterar os exames do pedido.");
    } finally {
      setSalvandoExames(false);
    }
  }

  async function confirmarTrocaPaciente(p: PacientePec) {
    if (!itemSelecionado || p.id == null) return;
    const conf = await confirmar({
      titulo: "Alterar Paciente do Pedido",
      descricao: `Confirma alterar o paciente do pedido #${itemSelecionado.solicitacao_id} de ${itemSelecionado.paciente_nome} para ${p.nome}${p.cpf ? ` (CPF ${p.cpf})` : ""}? O laudo passará a ser conferido contra o cadastro desse paciente.`,
      textoConfirmar: "Sim, Alterar Paciente",
      variante: "warning",
    });
    if (!conf) return;
    setTrocandoPaciente(true);
    setErroModal("");
    setOkModal("");
    try {
      const res = await labAuditoriaLaudoAlterarPaciente(itemSelecionado.solicitacao_id, {
        paciente_id: Number(p.id),
        justificativa: motivoPaciente.trim() || undefined,
      });
      const atualizado: LabAuditoriaItem = {
        ...itemSelecionado,
        paciente_id: res.paciente_id,
        paciente_nome: res.paciente_nome,
        paciente_cpf: res.paciente_cpf,
        paciente_cns: res.paciente_cns,
        paciente_prontuario: res.paciente_prontuario,
      };
      setItemSelecionado(atualizado);
      setLista((prev) =>
        prev.map((x) => (x.solicitacao_id === atualizado.solicitacao_id ? atualizado : x))
      );
      setMostrarTrocaPaciente(false);
      setBuscaPacienteAud("");
      setResultadosPacAud([]);
      setMotivoPaciente("");
      setOkModal(res.mensagem || "Paciente do pedido atualizado.");
      await reconferirLaudo(atualizado);
    } catch (e: any) {
      setErroModal(e?.response?.data?.detail || "Não foi possível alterar o paciente do pedido.");
    } finally {
      setTrocandoPaciente(false);
    }
  }

  async function executarDecisao(acao: "aprovar" | "rejeitar" | "solicitar_reenvio") {
    if (!itemSelecionado) return;

    if (acao === "aprovar" && itemSelecionado.arquivo_disponivel === false) {
      setErro(
        "O PDF deste laudo não está mais disponível no servidor. Solicite o reenvio ao laboratório para concluir o pedido."
      );
      return;
    }

    if (acao === "rejeitar" && parecerAuditor.trim().length < 5) {
      setErro("Para rejeitar o laudo, forneça um parecer justificando o motivo para o laboratório.");
      return;
    }

    const titulos: Record<typeof acao, string> = {
      aprovar: "Aprovar Laudo e Concluir Pedido",
      rejeitar: "Rejeitar Laudo e Devolver ao Laboratório",
      solicitar_reenvio: "Solicitar Reenvio do PDF ao Laboratório",
    };
    const descricoes: Record<typeof acao, string> = {
      aprovar: `Confirma a liberação do laudo de ${itemSelecionado.paciente_nome}? O pedido será finalizado como REALIZADO e anexado definitivamente ao Prontuário PEC do paciente.`,
      rejeitar: `Confirma a rejeição do laudo de ${itemSelecionado.paciente_nome}? O pedido retornará ao status COLETADO para que o laboratório realize as correções.`,
      solicitar_reenvio: `O PDF original de ${itemSelecionado.paciente_nome} não está disponível no servidor. Confirma devolver o pedido ao laboratório para que ele anexe novamente o documento?`,
    };
    const textos: Record<typeof acao, string> = {
      aprovar: "Sim, Aprovar Laudo",
      rejeitar: "Sim, Rejeitar Laudo",
      solicitar_reenvio: "Sim, Solicitar Reenvio",
    };

    const conf = await confirmar({
      titulo: titulos[acao],
      descricao: descricoes[acao],
      textoConfirmar: textos[acao],
      variante: acao === "aprovar" ? "primary" : "danger",
    });

    if (!conf) return;

    setProcessandoDecisao(true);
    setErro("");
    setOk("");

    try {
      const resp = await labAuditoriaLaudoDecidir(itemSelecionado.solicitacao_id, {
        acao,
        parecer: parecerAuditor.trim() || undefined,
      });

      setOk(resp.mensagem || `Decisão registrada com sucesso para o pedido #${itemSelecionado.solicitacao_id}.`);
      setItemSelecionado(null);
      carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Erro ao registrar decisão de auditoria.");
    } finally {
      setProcessandoDecisao(false);
    }
  }

  async function reconferirLaudo(item: LabAuditoriaItem) {
    if (reconferindoId || reprocessandoLote) return;
    setReconferindoId(item.solicitacao_id);
    setErro("");
    setOk("");
    try {
      const r = await labReconferirLaudo(item.solicitacao_id);
      setOk(
        r.finalizado
          ? `Laudo #${item.solicitacao_id} reconferido e pedido liberado automaticamente (realizado): ${resumoReconferencia(r)}.`
          : `Laudo #${item.solicitacao_id} reconferido: ${resumoReconferencia(r)}.`
      );
      const atualizado = {
        ...item,
        status: r.novo_status || item.status,
        conferencia_id: r.conferencia_id,
        match_paciente_ok: r.match_paciente_ok,
        paciente_criterio_match:
          r.paciente_criterio_match ?? item.paciente_criterio_match,
        exames_encontrados: r.exames_encontrados,
        exames_faltantes: r.exames_faltantes,
        exames_adicionais: r.exames_adicionais,
      };
      if (r.finalizado && filtroStatus === "em_revisao_secretaria") {
        setLista((prev) =>
          prev.filter((x) => x.solicitacao_id !== item.solicitacao_id)
        );
        if (itemSelecionado?.solicitacao_id === item.solicitacao_id) {
          setItemSelecionado(null);
        }
      } else {
        setLista((prev) =>
          prev.map((x) =>
            x.solicitacao_id === item.solicitacao_id ? atualizado : x
          )
        );
        if (itemSelecionado?.solicitacao_id === item.solicitacao_id) {
          setItemSelecionado(atualizado);
        }
      }
    } catch (e: any) {
      setErro(
        e?.response?.data?.detail ||
          `Não foi possível reconferir o laudo #${item.solicitacao_id}.`
      );
    } finally {
      setReconferindoId(null);
    }
  }

  async function reconferirFila() {
    if (reprocessandoLote || reconferindoId || listaFiltrada.length === 0) return;
    const conf = await confirmar({
      titulo: "Reconferir laudos da fila",
      descricao: `O sistema vai reler o PDF já armazenado de ${listaFiltrada.length} pedido(s) com o motor de conferência atual. A decisão da Secretaria não é alterada; apenas as listas de exames encontrados, faltantes e adicionais são atualizadas.`,
      textoConfirmar: "Reconferir laudos",
      variante: "primary",
    });
    if (!conf) return;

    setReprocessandoLote(true);
    setErro("");
    setOk("");
    let sucesso = 0;
    let liberados = 0;
    const falhas: string[] = [];
    for (const item of listaFiltrada) {
      try {
        const r = await labReconferirLaudo(item.solicitacao_id);
        sucesso += 1;
        if (r.finalizado) liberados += 1;
      } catch (e: any) {
        const motivo = e?.response?.data?.detail || "erro ao reconferir";
        falhas.push(`#${item.solicitacao_id} (${motivo})`);
      }
    }
    setReprocessandoLote(false);
    await carregar();
    setOk(
      `${sucesso} laudo(s) reconferido(s) com o motor atual` +
        (liberados ? `, ${liberados} liberado(s) automaticamente` : "") +
        "."
    );
    if (falhas.length) {
      setErro(
        `${falhas.length} laudo(s) não puderam ser reconferidos: ${falhas
          .slice(0, 4)
          .join("; ")}${falhas.length > 4 ? "…" : ""}`
      );
    }
  }

  return (
    <div className="space-y-5">
      {/* Cabeçalho */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-700 border border-indigo-200">
              <ShieldAlert className="h-5 w-5" />
            </span>
            <h2 className="font-display text-xl font-bold text-sus-950">
              Secretaria de Saúde · Auditoria de Laudos com Inconsistência
            </h2>
          </div>
          <p className="mt-1 text-xs text-ink/65">
            Módulo de regulação clínica: conferência e liberação de laudos laboratoriais divergentes (exames faltantes, complementares ou divergências cadastrais).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/lab/auditoria?aba=ajustes"
            className="border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 text-xs font-semibold flex items-center gap-1.5 px-3 py-1.5 rounded-xl transition !h-9"
          >
            <ShieldAlert className="h-3.5 w-3.5 text-amber-600" />
            Contestações e Ajustes de Exames
          </Link>
          <Button
            type="button"
            onClick={() => void reconferirFila()}
            disabled={reprocessandoLote || listaFiltrada.length === 0}
            title="Relê os PDFs já armazenados com o motor de conferência atual"
            className="border border-teal/40 bg-teal/10 text-teal hover:bg-teal/20 text-xs flex items-center gap-1.5 !h-9 disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${reprocessandoLote ? "animate-spin" : ""}`}
            />
            {reprocessandoLote ? "Reconferindo..." : "Reconferir laudos da fila"}
          </Button>
          <Button
            type="button"
            onClick={() => carregar()}
            className="border border-sus-900/15 bg-white text-ink hover:bg-sand text-xs flex items-center gap-1.5 !h-9"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Atualizar Fila
          </Button>
        </div>
      </div>

      {erro && (
        <div className="rounded-xl bg-red-50 p-3.5 text-sm font-medium text-red-700 flex items-center justify-between">
          <span>{erro}</span>
          <button onClick={() => setErro("")} className="text-red-500 hover:text-red-800">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}
      {ok && (
        <div className="rounded-xl bg-teal/10 p-3.5 text-sm font-medium text-teal flex items-center justify-between">
          <span>{ok}</span>
          <button onClick={() => setOk("")} className="text-teal hover:opacity-75">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Barra de Filtros */}
      <Card className="p-4 border-sus-900/10 shadow-xs">
        <div className="grid grid-cols-1 md:grid-cols-12 gap-3 items-center">
          <div className="md:col-span-8 relative">
            <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-teal" />
            <Input
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              placeholder="Buscar por paciente, CPF, laboratório ou protocolo (#)..."
              className="pl-10 pr-9 !h-10 text-xs sm:text-sm"
            />
            {busca && (
              <button
                onClick={() => setBusca("")}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-ink/40 hover:text-ink/80 transition"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          <div className="md:col-span-4">
            <Select
              value={filtroStatus}
              onChange={(e) => setFiltroStatus(e.target.value)}
              className="!h-10 text-xs"
            >
              <option value="em_revisao_secretaria">Pendentes de Revisão (Em Auditoria)</option>
              <option value="realizado">Aprovados / Concluídos</option>
              <option value="todos">Todos os Registros</option>
            </Select>
          </div>
        </div>
      </Card>

      {/* Lista de Auditoria */}
      {carregando ? (
        <div className="py-12 text-center text-ink/50">
          <div className="inline-block h-7 w-7 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent mb-2" />
          <p className="text-xs font-medium">Carregando pedidos em auditoria...</p>
        </div>
      ) : listaFiltrada.length === 0 ? (
        <Card className="p-10 text-center border-dashed">
          <FileCheck className="mx-auto h-8 w-8 text-ink/30 mb-2" />
          <p className="text-sm font-semibold text-sus-950">Nenhum laudo pendente de auditoria</p>
          <p className="mt-1 text-xs text-ink/55">
            Não há pedidos em revisão com os filtros selecionados.
          </p>
        </Card>
      ) : (
        <div className="space-y-3">
          {listaFiltrada.map((item) => {
            // "aguardando_conferencia" é legado da fase removida e aparece na
            // mesma fila "Pendentes de Revisão": também é pendente (não liberado).
            const isPendente =
              item.status === "em_revisao_secretaria" ||
              item.status === "aguardando_conferencia";
            const temFaltantes = (item.exames_faltantes || []).length > 0;
            const temAdicionais = (item.exames_adicionais || []).length > 0;

            return (
              <Card
                key={item.solicitacao_id}
                className={`p-4 border-sus-900/10 shadow-xs transition hover:border-indigo-300 ${
                  isPendente ? "bg-white" : "bg-sand/20"
                }`}
              >
                <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-4">
                  {/* Dados Principais */}
                  <div className="space-y-2 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs font-bold text-ink/50 bg-sand px-2 py-0.5 rounded">
                        #{item.solicitacao_id}
                      </span>
                      <h3 className="font-bold text-base text-sus-950">{item.paciente_nome}</h3>
                      {item.paciente_cpf && (
                        <span className="text-xs text-ink/65">CPF: {item.paciente_cpf}</span>
                      )}
                      {item.unidade_psf && (
                        <span className="text-[11px] rounded bg-sand px-2 py-0.5 font-medium text-sus-900">
                          {item.unidade_psf}
                        </span>
                      )}
                      <span
                        className={`rounded-md px-2 py-0.5 text-[10px] font-bold uppercase ${
                          isPendente
                            ? "bg-amber-100 text-amber-800 border border-amber-300"
                            : "bg-emerald-100 text-emerald-800 border border-emerald-300"
                        }`}
                      >
                        {isPendente ? "Revisão Pendente" : "Liberado / Realizado"}
                      </span>
                      {item.arquivo_disponivel === false && (
                        <span
                          className="rounded-md border border-rose-300 bg-rose-100 px-2 py-0.5 text-[10px] font-bold uppercase text-rose-800"
                          title="O binário do laudo não está no storage do servidor; solicite o reenvio ao laboratório."
                        >
                          PDF indisponível no servidor
                        </span>
                      )}
                    </div>

                    {/* Dados do Laboratório e Justificativa */}
                    <div className="text-xs text-ink/80 space-y-1">
                      <p>
                        <strong>Laboratório Prestador:</strong> {item.laboratorio_nome || "Laboratório Conveniado"}
                      </p>
                      {item.justificativa_laboratorio && (
                        <div className="rounded-xl bg-amber-50/80 p-2.5 border border-amber-200/80 text-amber-950">
                          <p className="font-bold text-[11px] text-amber-900 flex items-center gap-1">
                            <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                            Motivo / Justificativa do Laboratório:
                          </p>
                          <p className="mt-0.5 text-xs italic leading-relaxed">
                            "{item.justificativa_laboratorio}"
                          </p>
                          {item.justificado_em && (
                            <p className="mt-1 text-[10px] text-amber-800/70">
                              Enviado em {new Date(item.justificado_em).toLocaleString("pt-BR")}
                              {item.justificado_por && ` por ${item.justificado_por}`}
                            </p>
                          )}
                        </div>
                      )}
                    </div>

                    {/* Badges de Procedimentos Faltantes / Adicionais */}
                    <div className="flex flex-wrap gap-2 pt-1 text-xs">
                      {temFaltantes && (
                        <div className="flex items-center gap-1.5 rounded-lg bg-red-50 border border-red-200 px-2.5 py-1 text-red-900">
                          <span className="font-bold text-[10px] uppercase">Faltam ({item.exames_faltantes.length}):</span>
                          <span className="break-words">{item.exames_faltantes.join(", ")}</span>
                        </div>
                      )}

                      {temAdicionais && (
                        <div
                          className="flex items-center gap-1.5 rounded-lg bg-sky-50 border border-sky-200 px-2.5 py-1 text-sky-900"
                          title="Exames feitos pelo laboratório no mesmo material, fora do pedido SUS. Não bloqueiam a liberação."
                        >
                          <span className="font-bold text-[10px] uppercase">No laudo fora do pedido ({item.exames_adicionais.length}):</span>
                          <span className="break-words">{item.exames_adicionais.join(", ")}</span>
                          <span className="text-[9px] font-semibold uppercase opacity-70">informativo</span>
                        </div>
                      )}

                      {!item.match_paciente_ok && (
                        <div className="flex items-center gap-1.5 rounded-lg bg-rose-100 border border-rose-300 px-2.5 py-1 text-rose-900 font-bold text-[11px]">
                          ⚠️ Divergência no Nome / CPF do Paciente
                        </div>
                      )}

                      {ehAvisoPaciente(
                        item.match_paciente_ok,
                        item.paciente_criterio_match
                      ) && (
                        <div
                          className="flex items-center gap-1.5 rounded-lg bg-amber-50 border border-amber-200 px-2.5 py-1 text-amber-900 text-[11px] font-semibold"
                          title={item.paciente_criterio_match}
                        >
                          ⚠️ Aviso: CPF ausente / nome aproximado (não bloqueia)
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Ações */}
                  <div className="flex flex-col sm:flex-row md:flex-col items-end justify-center gap-2 shrink-0">
                    <Button
                      type="button"
                      onClick={() => abrirAuditoria(item)}
                      className="!h-9 text-xs bg-indigo-600 hover:bg-indigo-700 text-white font-bold flex items-center gap-1.5 shadow-xs w-full sm:w-auto"
                    >
                      <Eye className="h-4 w-4" /> Auditar Laudo & Decidir
                    </Button>

                    <Button
                      type="button"
                      onClick={() => void reconferirLaudo(item)}
                      disabled={
                        reconferindoId !== null ||
                        reprocessandoLote ||
                        item.arquivo_disponivel === false
                      }
                      title={
                        item.arquivo_disponivel === false
                          ? "PDF indisponível: não há como reconferir sem o arquivo."
                          : "Relê o PDF com o motor de conferência atual"
                      }
                      className="!h-9 text-xs border border-teal/40 bg-teal/10 text-teal hover:bg-teal/20 font-semibold flex items-center gap-1.5 w-full sm:w-auto disabled:opacity-50"
                    >
                      <RefreshCw
                        className={`h-3.5 w-3.5 ${
                          reconferindoId === item.solicitacao_id ? "animate-spin" : ""
                        }`}
                      />
                      {reconferindoId === item.solicitacao_id
                        ? "Reconferindo..."
                        : "Reconferir laudo"}
                    </Button>

                    {item.arquivo_disponivel === false ? (
                      <span className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-800 w-full sm:w-auto">
                        <AlertCircle className="h-3.5 w-3.5" /> PDF indisponível
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => void labAbrirLaudoPdf(item.solicitacao_id)}
                        className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-sus-900/15 bg-white px-3 py-1.5 text-xs font-semibold text-ink hover:bg-sand w-full sm:w-auto"
                      >
                        <ExternalLink className="h-3.5 w-3.5" /> Abrir PDF Completo
                      </button>
                    )}
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {/* Modal Split View de Auditoria e Decisão */}
      {itemSelecionado && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/70 p-2 sm:p-4"
          onClick={() => !processandoDecisao && setItemSelecionado(null)}
        >
          <div
            className="rise max-h-[96vh] w-full max-w-6xl overflow-hidden rounded-3xl bg-white shadow-2xl flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Topo do Modal */}
            <div className="flex items-center justify-between border-b border-sus-900/10 px-6 py-4 bg-sus-900/5">
              <div>
                <h3 className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                  <ShieldAlert className="h-5 w-5 text-indigo-600" />
                  Auditoria Regulatória de Laudo Laboratorial
                </h3>
                <p className="mt-0.5 text-xs text-ink/65">
                  Paciente: <strong>{itemSelecionado.paciente_nome}</strong> · Pedido #{itemSelecionado.solicitacao_id} · {itemSelecionado.laboratorio_nome}
                </p>
              </div>
              <button
                type="button"
                disabled={processandoDecisao}
                onClick={() => setItemSelecionado(null)}
                className="rounded-xl p-2 text-ink/50 hover:bg-sand transition"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {/* Conteúdo em Duas Colunas (Split View) */}
            <div className="flex-1 overflow-y-auto p-6 grid grid-cols-1 lg:grid-cols-12 gap-6">
              {/* Coluna Esquerda: Análise de Dados e Parecer (5 colunas) */}
              <div className="lg:col-span-5 space-y-4 text-xs">
                {(erroModal || erro) && (
                  <div className="rounded-xl bg-red-50 p-3 text-xs font-medium text-red-700 border border-red-200 flex items-start justify-between gap-2">
                    <span>{[erroModal, erro].filter(Boolean).join(" ")}</span>
                    <button
                      type="button"
                      onClick={() => {
                        setErroModal("");
                        setErro("");
                      }}
                      className="shrink-0 text-red-500 hover:text-red-800"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}
                {(okModal || ok) && (
                  <div className="rounded-xl bg-teal/10 p-3 text-xs font-medium text-teal border border-teal/20 flex items-start justify-between gap-2">
                    <span>{[okModal, ok].filter(Boolean).join(" ")}</span>
                    <button
                      type="button"
                      onClick={() => {
                        setOkModal("");
                        setOk("");
                      }}
                      className="shrink-0 text-teal hover:opacity-75"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}

                {/* Validação de Identidade do Paciente */}
                <div
                  className={`p-3.5 rounded-xl border ${
                    !itemSelecionado.match_paciente_ok
                      ? "bg-red-50 border-red-200 text-red-950"
                      : ehAvisoPaciente(
                          itemSelecionado.match_paciente_ok,
                          itemSelecionado.paciente_criterio_match
                        )
                      ? "bg-amber-50 border-amber-200 text-amber-950"
                      : "bg-emerald-50 border-emerald-200 text-emerald-950"
                  }`}
                >
                  <p className="font-bold flex items-center gap-1.5">
                    {!itemSelecionado.match_paciente_ok ? (
                      <>
                        <AlertCircle className="h-4 w-4 text-red-600" />
                        Alerta Crítico: Divergência Cadastral no Laudo!
                      </>
                    ) : ehAvisoPaciente(
                        itemSelecionado.match_paciente_ok,
                        itemSelecionado.paciente_criterio_match
                      ) ? (
                      <>
                        <AlertTriangle className="h-4 w-4 text-amber-600" />
                        Identificação do Paciente com Aviso (não bloqueia)
                      </>
                    ) : (
                      <>
                        <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                        Identificação do Paciente Confirmada no Laudo
                      </>
                    )}
                  </p>
                  <p className="mt-1 text-[11px] opacity-90">
                    {ehAvisoPaciente(
                      itemSelecionado.match_paciente_ok,
                      itemSelecionado.paciente_criterio_match
                    )
                      ? itemSelecionado.paciente_criterio_match
                      : "O robô conferiu os dados do cabeçalho do documento com o cadastro do e-SUS PEC."}
                  </p>
                </div>

                {/* Paciente vinculado ao pedido (com correção pelo auditor) */}
                <div className="rounded-xl border border-sus-900/10 bg-white p-3.5 space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-[10px] font-bold uppercase text-sus-900/60">
                        Paciente que realizou o exame
                      </p>
                      <p className="font-semibold text-sus-950 break-words">
                        {itemSelecionado.paciente_nome || "—"}
                      </p>
                      <p className="text-[10px] text-ink/55">
                        CPF: {itemSelecionado.paciente_cpf || "—"} · CNS:{" "}
                        {itemSelecionado.paciente_cns || "—"}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setMostrarTrocaPaciente((v) => !v);
                        setErroModal("");
                        setOkModal("");
                      }}
                      disabled={trocandoPaciente}
                      className="shrink-0 inline-flex items-center gap-1 rounded-lg border border-indigo-300 bg-indigo-50 px-2 py-1 text-[10px] font-bold text-indigo-800 hover:bg-indigo-100 disabled:opacity-50"
                    >
                      <UserCog className="h-3 w-3" />
                      {mostrarTrocaPaciente ? "Fechar" : "Alterar paciente"}
                    </button>
                  </div>

                  {mostrarTrocaPaciente && (
                    <div className="space-y-2 pt-2 border-t border-sus-900/10">
                      <p className="text-[10px] text-ink/60">
                        Busque pelo paciente correto (nome, CPF, CNS ou prontuário). A troca mantém o
                        laudo e o histórico do pedido e permite reconferir o PDF com o cadastro certo.
                      </p>
                      <div className="relative">
                        <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink/40 pointer-events-none" />
                        <Input
                          value={buscaPacienteAud}
                          onChange={(e) => setBuscaPacienteAud(e.target.value)}
                          placeholder="Pesquisar paciente por nome, CPF, CNS ou prontuário…"
                          className="!pl-8 !h-9 text-xs"
                        />
                      </div>
                      {buscandoPacAud && (
                        <p className="text-[10px] text-ink/50">Buscando pacientes…</p>
                      )}
                      {!buscandoPacAud &&
                        buscaPacienteAud.trim().length >= 2 &&
                        resultadosPacAud.length === 0 && (
                          <p className="text-[10px] text-ink/50">Nenhum paciente local encontrado.</p>
                        )}
                      {resultadosPacAud.length > 0 && (
                        <div className="max-h-40 overflow-y-auto rounded-lg border border-sus-900/10 bg-white divide-y divide-sus-900/5">
                          {resultadosPacAud.map((p) => (
                            <button
                              type="button"
                              key={p.id ?? p.nome}
                              onClick={() => void confirmarTrocaPaciente(p)}
                              disabled={trocandoPaciente}
                              className="flex w-full items-center justify-between gap-2 px-2.5 py-1.5 text-left text-xs hover:bg-sand/50 disabled:opacity-50"
                            >
                              <span className="min-w-0">
                                <span className="block truncate font-medium text-sus-950">
                                  {p.nome}
                                </span>
                                <span className="block text-[10px] text-ink/50">
                                  CPF {p.cpf || "—"} · CNS {p.cns || "—"}
                                  {p.prontuario ? ` · ${p.prontuario}` : ""}
                                </span>
                              </span>
                              <span className="shrink-0 text-[10px] font-bold text-indigo-700">
                                Selecionar
                              </span>
                            </button>
                          ))}
                        </div>
                      )}
                      <Input
                        value={motivoPaciente}
                        onChange={(e) => setMotivoPaciente(e.target.value)}
                        placeholder="Motivo da troca (ex.: laudo pertence a outro paciente)…"
                        className="!h-8 text-[11px]"
                      />
                    </div>
                  )}
                </div>

                {/* Justificativa do Laboratório */}
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 space-y-1">
                  <p className="font-bold text-amber-900 flex items-center gap-1">
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                    Justificativa Técnica do Laboratório
                  </p>
                  <p className="text-xs text-amber-950 leading-relaxed font-medium mt-1">
                    "{itemSelecionado.justificativa_laboratorio || "Sem justificativa textual."}"
                  </p>
                  {itemSelecionado.justificado_em && (
                    <p className="text-[10px] text-amber-800/60 pt-1">
                      Data: {new Date(itemSelecionado.justificado_em).toLocaleString("pt-BR")}
                    </p>
                  )}
                </div>

                {/* Problemas do pedido: faltantes (pedidos não encontrados no PDF)
                    e extras (encontrados no PDF fora do pedido) */}
                <div className="rounded-xl border border-sus-900/10 bg-white p-3.5 space-y-2.5">
                  <p className="font-bold text-sus-950 flex items-center gap-1.5">
                    <FlaskConical className="h-4 w-4 text-indigo-600" />
                    Problemas do pedido — conferência do PDF
                  </p>
                  <p className="text-[11px] text-ink/60 -mt-1">
                    {(itemSelecionado.exames_encontrados || []).length} encontrado(s) no PDF ·{" "}
                    {(itemSelecionado.exames_faltantes || []).length} faltante(s) ·{" "}
                    {(itemSelecionado.exames_adicionais || []).length} extra(s) fora do pedido
                  </p>

                  {!itemSelecionado.conferencia_id ? (
                    <div className="rounded-lg bg-amber-50 border border-amber-200 px-3 py-2 text-amber-950">
                      <p className="font-semibold flex items-center gap-1.5">
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-600 shrink-0" />
                        Sem registro de conferência automática deste laudo.
                      </p>
                      <p className="mt-0.5 text-[11px]">
                        Reconferira o PDF para gerar as listas de faltantes e extras antes de decidir.
                      </p>
                      <Button
                        type="button"
                        onClick={() => void reconferirLaudo(itemSelecionado)}
                        disabled={
                          reconferindoId !== null ||
                          reprocessandoLote ||
                          itemSelecionado.arquivo_disponivel === false
                        }
                        className="mt-2 !h-8 text-[11px] border border-teal/40 bg-teal/10 text-teal hover:bg-teal/20 font-bold flex items-center gap-1.5 disabled:opacity-50"
                      >
                        <RefreshCw className={`h-3.5 w-3.5 ${reconferindoId === itemSelecionado.solicitacao_id ? "animate-spin" : ""}`} />
                        {reconferindoId === itemSelecionado.solicitacao_id ? "Reconferindo..." : "Reconferir laudo agora"}
                      </Button>
                    </div>
                  ) : (
                    <>
                      {(itemSelecionado.exames_faltantes || []).length > 0 ? (
                        <div className="rounded-lg bg-red-50 border border-red-200 px-3 py-2 text-red-950">
                          <p className="font-bold flex items-center gap-1.5 text-red-900">
                            <AlertCircle className="h-4 w-4 text-red-600 shrink-0" />
                            Faltam no laudo ({(itemSelecionado.exames_faltantes || []).length})
                          </p>
                          <p className="text-[11px] text-red-900/70">
                            Exames do pedido que NÃO foram encontrados no PDF:
                          </p>
                          <ul className="mt-1 space-y-0.5 max-h-36 overflow-y-auto pr-1">
                            {(itemSelecionado.exames_faltantes || []).map((ex) => (
                              <li key={ex} className="text-xs font-semibold break-words">
                                • {ex}
                              </li>
                            ))}
                          </ul>
                        </div>
                      ) : (
                        <p className="text-[11px] font-semibold text-emerald-800 flex items-center gap-1.5">
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                          Nenhum exame do pedido faltando no PDF.
                        </p>
                      )}

                      {(itemSelecionado.exames_adicionais || []).length > 0 && (
                        <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-sky-950">
                          <p className="font-bold flex items-center gap-1.5 text-sky-900">
                            <AlertTriangle className="h-4 w-4 text-sky-600 shrink-0" />
                            Extras no laudo ({(itemSelecionado.exames_adicionais || []).length})
                          </p>
                          <p className="text-[11px] text-sky-900/70">
                            Encontrados no PDF fora do pedido — não entram no faturamento SUS
                            (informativo, não bloqueia a liberação):
                          </p>
                          <ul className="mt-1 space-y-0.5 max-h-36 overflow-y-auto pr-1">
                            {(itemSelecionado.exames_adicionais || []).map((ex) => (
                              <li key={ex} className="text-xs font-semibold break-words">
                                • {ex}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {(itemSelecionado.exames_encontrados || []).length > 0 && (
                        <details className="rounded-lg bg-sand/30 border border-sus-900/10 px-3 py-2">
                          <summary className="cursor-pointer text-[11px] font-bold text-sus-900/80">
                            Exames encontrados no PDF ({(itemSelecionado.exames_encontrados || []).length})
                          </summary>
                          <ul className="mt-1 space-y-0.5 max-h-36 overflow-y-auto pr-1">
                            {(itemSelecionado.exames_encontrados || []).map((ex) => (
                              <li key={ex} className="text-[11px] text-ink/75 break-words">
                                • {ex}
                              </li>
                            ))}
                          </ul>
                        </details>
                      )}
                    </>
                  )}
                </div>

                {/* Exames do pedido — resumo compacto; a edição fica num modal próprio */}
                <div className="rounded-xl border border-sus-900/10 bg-sand/20 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="flex flex-wrap items-center gap-1.5 text-[11px] font-bold uppercase text-sus-900/70">
                        Exames do pedido ({itensEdicao.length})
                        {examesMudaram() && (
                          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[9px] font-bold normal-case text-amber-900">
                            alterações não salvas
                          </span>
                        )}
                      </p>
                      <p className="mt-0.5 truncate text-[10px] text-ink/55" title={itensEdicao.map((it) => `${it.codigo || ""} ${it.descricao || ""}`.trim()).join("; ")}>
                        {itensEdicao.length === 0
                          ? "Nenhum exame no pedido."
                          : itensEdicao.slice(0, 3).map((it) => it.descricao || it.codigo || "Exame").join("; ") +
                            (itensEdicao.length > 3 ? ` +${itensEdicao.length - 3} mais` : "")}
                      </p>
                      <p className="text-[10px] text-ink/55">
                        Somente estes itens entram no faturamento do laboratório.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setMostrarEdicaoExames(true);
                        setErroModal("");
                        setOkModal("");
                      }}
                      disabled={salvandoExames}
                      className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-teal/40 bg-teal/10 px-2.5 py-1.5 text-[11px] font-bold text-teal hover:bg-teal/20 disabled:opacity-50"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                      Editar exames do pedido
                    </button>
                  </div>
                </div>

                {/* Parecer do Auditor */}
                <div className="space-y-1.5 pt-2 border-t border-sus-900/10">
                  <Label>Parecer do Auditor da Secretaria *</Label>
                  <textarea
                    rows={3}
                    value={parecerAuditor}
                    onChange={(e) => setParecerAuditor(e.target.value)}
                    placeholder="Registre sua decisão regulatória (obrigatório em caso de rejeição)..."
                    className="w-full rounded-xl border border-sus-900/15 bg-white p-2.5 text-xs text-ink outline-none focus:border-indigo-600"
                  />
                </div>

                {/* Botões de Decisão */}
                <div className="flex flex-col gap-2 pt-2">
                  {itemSelecionado.arquivo_disponivel === false && (
                    <Button
                      type="button"
                      onClick={() => executarDecisao("solicitar_reenvio")}
                      disabled={processandoDecisao}
                      className="border border-indigo-300 bg-indigo-50 text-indigo-800 hover:bg-indigo-100 w-full font-bold text-xs !h-10"
                    >
                      <RefreshCw className="h-3.5 w-3.5" /> Solicitar reenvio do PDF ao laboratório
                    </Button>
                  )}
                  <div className="flex flex-col sm:flex-row gap-2">
                    <Button
                      type="button"
                      onClick={() => executarDecisao("rejeitar")}
                      disabled={processandoDecisao}
                      className="border border-rose-300 bg-rose-50 text-rose-800 hover:bg-rose-100 flex-1 font-bold text-xs !h-10"
                    >
                      Rejeitar Laudo
                    </Button>

                    <Button
                      type="button"
                      onClick={() => executarDecisao("aprovar")}
                      disabled={processandoDecisao || itemSelecionado.arquivo_disponivel === false}
                      title={
                        itemSelecionado.arquivo_disponivel === false
                          ? "PDF indisponível no servidor: solicite o reenvio ao laboratório."
                          : undefined
                      }
                      className="bg-emerald-600 hover:bg-emerald-700 text-white flex-1 font-bold text-xs !h-10 shadow-xs disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      Aprovar e Concluir Pedido
                    </Button>
                  </div>
                </div>
              </div>

              {/* Coluna Direita: Visualizador do PDF Integrado (7 colunas) */}
              <div className="lg:col-span-7 flex flex-col h-[520px] rounded-2xl border border-sus-900/15 overflow-hidden bg-sand/30">
                <div className="flex items-center justify-between bg-sand px-4 py-2 border-b border-sus-900/10 text-xs font-semibold text-sus-950">
                  <span className="flex items-center gap-1.5">
                    <FileText className="h-4 w-4 text-indigo-600" /> Laudo Original Enviado pelo Laboratório
                  </span>
                  <button
                    type="button"
                    onClick={() => void labAbrirLaudoPdf(itemSelecionado.solicitacao_id)}
                    className="inline-flex items-center gap-1 text-[11px] text-indigo-700 hover:underline font-bold"
                  >
                    <ExternalLink className="h-3 w-3" /> Abrir em outra aba
                  </button>
                </div>
                {pdfCarregando ? (
                  <div className="flex-1 grid place-items-center text-xs text-ink/50">
                    <div className="text-center">
                      <div className="mx-auto mb-2 h-6 w-6 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent" />
                      Carregando documento PDF autenticado…
                    </div>
                  </div>
                ) : pdfErro ? (
                  <div className="flex-1 grid place-items-center p-6">
                    <div className="max-w-md text-center">
                      <AlertCircle className="mx-auto mb-2 h-8 w-8 text-rose-500" />
                      <p className="text-sm font-bold text-rose-800">
                        Não foi possível exibir o laudo anexado
                      </p>
                      <p className="mt-1 text-xs text-ink/70">{pdfErro}</p>
                      <p className="mt-2 text-[11px] text-ink/55">
                        O binário original não está no storage do servidor. Devolva o pedido ao
                        laboratório para que ele anexe novamente o PDF; a aprovação fica bloqueada
                        até o documento estar disponível.
                      </p>
                      <div className="mt-3 flex flex-wrap items-center justify-center gap-2">
                        <Button
                          type="button"
                          onClick={() => executarDecisao("solicitar_reenvio")}
                          disabled={processandoDecisao}
                          className="border border-indigo-300 bg-indigo-50 text-indigo-800 hover:bg-indigo-100 font-bold !h-8 text-xs"
                        >
                          <RefreshCw className="h-3.5 w-3.5" /> Solicitar reenvio ao laboratório
                        </Button>
                        <Button
                          type="button"
                          onClick={() => setPdfTentativa((n) => n + 1)}
                          className="border border-sus-900/15 bg-white text-ink hover:bg-sand !h-8 text-xs"
                        >
                          <RefreshCw className="h-3.5 w-3.5" /> Tentar novamente
                        </Button>
                        <button
                          type="button"
                          onClick={() => labAbrirLaudoPdf(itemSelecionado.solicitacao_id)}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-bold text-indigo-800 hover:bg-indigo-100"
                        >
                          <ExternalLink className="h-3.5 w-3.5" /> Abrir em outra aba
                        </button>
                        <a
                          href={labLaudoPdfUrl(itemSelecionado.solicitacao_id)}
                          download={`laudo-${itemSelecionado.solicitacao_id}.pdf`}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-sus-900/15 bg-white px-3 py-1.5 text-xs font-semibold text-ink hover:bg-sand"
                        >
                          <FileText className="h-3.5 w-3.5" /> Baixar PDF
                        </a>
                      </div>
                    </div>
                  </div>
                ) : pdfBlobUrl ? (
                  <iframe
                    src={pdfBlobUrl}
                    title="Laudo PDF do Paciente"
                    className="w-full flex-1 border-0"
                  />
                ) : (
                  <div className="flex-1 grid place-items-center text-xs text-ink/50">
                    Documento não anexado a este pedido.
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal próprio: editar os exames do pedido (incluir/remover/quantidade) */}
      {itemSelecionado && mostrarEdicaoExames && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-sus-950/60 p-2 sm:p-4"
          onClick={() => !salvandoExames && setMostrarEdicaoExames(false)}
        >
          <div
            className="rise flex max-h-[92vh] w-full max-w-2xl flex-col overflow-hidden rounded-3xl bg-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 border-b border-sus-900/10 bg-sand/30 px-5 py-4">
              <div className="min-w-0">
                <h3 className="font-display text-base font-bold text-sus-950">
                  Editar exames do pedido
                </h3>
                <p className="mt-0.5 truncate text-xs text-ink/60">
                  Pedido #{itemSelecionado.solicitacao_id} · {itemSelecionado.paciente_nome}
                </p>
              </div>
              <button
                type="button"
                disabled={salvandoExames}
                onClick={() => setMostrarEdicaoExames(false)}
                className="rounded-xl p-2 text-ink/50 hover:bg-sand transition disabled:opacity-50"
                aria-label="Fechar edição de exames"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="flex-1 space-y-3 overflow-y-auto p-5">
              {(erroModal || erro) && (
                <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs font-medium text-red-700">
                  {[erroModal, erro].filter(Boolean).join(" ")}
                </div>
              )}
              {(okModal || ok) && (
                <div className="rounded-xl border border-teal/20 bg-teal/10 p-3 text-xs font-medium text-teal">
                  {[okModal, ok].filter(Boolean).join(" ")}
                </div>
              )}
                {/* Exames efetivamente no pedido (o auditor pode incluir/remover) */}
                <div className="rounded-xl border border-sus-900/10 bg-sand/20 p-3 space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <p className="text-[11px] font-bold uppercase text-sus-900/70">
                        Exames do pedido ({itensEdicao.length})
                      </p>
                      <p className="text-[10px] text-ink/55">
                        Somente estes itens são autorizados e entram no faturamento do laboratório.
                        Exames adicionais detectados no PDF são apenas informativos.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setMostrarBuscaProc((v) => !v);
                        setErroModal("");
                        setOkModal("");
                      }}
                      disabled={salvandoExames}
                      className="shrink-0 inline-flex items-center gap-1 rounded-lg border border-teal/40 bg-teal/10 px-2 py-1 text-[10px] font-bold text-teal hover:bg-teal/20 disabled:opacity-50"
                    >
                      <Plus className="h-3 w-3" /> Adicionar
                    </button>
                  </div>

                  {mostrarBuscaProc && (
                    <div className="space-y-1">
                      <div className="relative">
                        <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink/40 pointer-events-none" />
                        <Input
                          value={buscaProcAud}
                          onChange={(e) => setBuscaProcAud(e.target.value)}
                          placeholder="Pesquisar exame por nome ou código SIGTAP…"
                          className="!pl-8 !h-8 text-xs"
                        />
                      </div>
                      {procsAud.length > 0 && (
                        <div className="max-h-40 overflow-y-auto rounded-lg border border-sus-900/10 bg-white divide-y divide-sus-900/5">
                          {procsAud.map((proc) => (
                            <button
                              type="button"
                              key={proc.id}
                              onClick={() => adicionarProcAud(proc)}
                              className="flex w-full items-center justify-between gap-2 px-2.5 py-1.5 text-left text-xs hover:bg-sand/50"
                            >
                              <span className="min-w-0">
                                <span className="block truncate font-medium text-sus-950">
                                  {proc.descricao}
                                </span>
                                <span className="block text-[10px] text-ink/50">
                                  SIGTAP {proc.codigo}
                                </span>
                              </span>
                              <Plus className="h-3.5 w-3.5 shrink-0 text-teal" />
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  <div className="space-y-1.5">
                    {itensEdicao.map((it) => (
                      <div
                        key={it.sigtap_id}
                        className="flex items-center gap-2 rounded-lg border border-sus-900/10 bg-white px-2.5 py-1.5 text-xs"
                      >
                        <div className="min-w-0 flex-1">
                          <p className="font-medium text-sus-950 break-words">
                            {it.codigo || "SIGTAP"} · {it.descricao || "Exame"}
                          </p>
                          {it.status_auditoria && (
                            <p className="text-[10px] text-ink/45">
                              Item #{it.id ?? "—"} · {it.status_auditoria}
                            </p>
                          )}
                        </div>
                        <input
                          type="number"
                          min={1}
                          max={99}
                          value={it.quantidade}
                          onChange={(e) =>
                            alterarQuantidadeAud(it.sigtap_id, Number(e.target.value))
                          }
                          disabled={salvandoExames}
                          className="w-14 rounded-lg border border-sus-900/15 bg-white px-1.5 py-1 text-center text-xs"
                          aria-label="Quantidade"
                        />
                        <button
                          type="button"
                          onClick={() =>
                            setItensEdicao((atual) =>
                              atual.filter(
                                (x) => Number(x.sigtap_id) !== Number(it.sigtap_id)
                              )
                            )
                          }
                          disabled={salvandoExames}
                          title="Remover exame do pedido"
                          className="shrink-0 rounded-lg border border-red-200 bg-red-50 p-1.5 text-red-700 hover:bg-red-100 disabled:opacity-50"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ))}
                    {itensEdicao.length === 0 && (
                      <p className="text-[11px] text-red-700">
                        Nenhum exame no pedido. Inclua ao menos um antes de salvar.
                      </p>
                    )}
                  </div>

                  {examesMudaram() && (
                    <div className="space-y-1.5 pt-1">
                      <Input
                        value={motivoExames}
                        onChange={(e) => setMotivoExames(e.target.value)}
                        placeholder="Motivo da alteração (ex.: exame cadastrado errado; era eletroforese de hemoglobina)…"
                        className="!h-8 text-[11px]"
                      />
                      <Button
                        type="button"
                        onClick={() => void salvarExamesAuditoria()}
                        disabled={salvandoExames || itensEdicao.length === 0}
                        className="w-full !h-8 text-xs font-bold bg-teal hover:bg-teal/90 text-white"
                      >
                        <Save className="h-3.5 w-3.5" />
                        {salvandoExames ? "Salvando alterações…" : "Salvar alterações nos exames"}
                      </Button>
                    </div>
                  )}
                </div>
            </div>
            <div className="border-t border-sus-900/10 bg-sand/30 px-5 py-3">
              <button
                type="button"
                disabled={salvandoExames}
                onClick={() => setMostrarEdicaoExames(false)}
                className="inline-flex h-9 items-center rounded-xl border border-sus-900/15 bg-white px-4 text-xs font-semibold text-ink hover:bg-sand disabled:opacity-50"
              >
                Fechar
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
