import { useEffect, useState, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  Calendar,
  CheckCircle2,
  Clock,
  Eye,
  FileCheck,
  FileText,
  FileUp,
  FlaskConical,
  Plus,
  QrCode,
  RefreshCw,
  Search,
  Trash2,
  UploadCloud,
  UserX,
  X,
  XCircle,
} from "lucide-react";
import {
  solicitarListar,
  mapMestre,
  labRecepcionarColeta,
  labPedirAjuste,
  labSigtap,
  labUploadLaudo,
  labJustificarInconsistencia,
  labAbrirLaudoPdf,
  labAlterarStatusSolicitacao,
  labRemoverItemExame,
  labsListar,
  pagData,
  pagMeta,
  type SolicMestre,
  type LabConferenciaResultado,
  type Laboratorio,
  type SigtapProc,
} from "../../services/api";
import { Button, Card, Input, Label, Select, cn } from "../../components/ui/primitives";
import ModalLeituraRapidaQR from "../../components/ModalLeituraRapidaQR";
import RelLabModal from "../../components/RelLabModal";
import { useAuth } from "../../hooks/useAuth";
import { useConfirm } from "../../components/ConfirmDialog";
import { useBackdropClose } from "../../hooks/useBackdropClose";

function hojeISO() {
  return new Date().toISOString().slice(0, 10);
}

export default function RecepcaoLab() {
  const { confirmar } = useConfirm();
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const qInicial = (searchParams.get("q") || "").trim();
  const [lista, setLista] = useState<SolicMestre[]>([]);
  const [total, setTotal] = useState(0);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  // Aviso ao laboratório após o upload: exames faltantes/extras identificados.
  const [alertaUpload, setAlertaUpload] = useState<{
    pedido: string;
    paciente: string;
    faltantes: string[];
    adicionais: string[];
  } | null>(null);

  // Permissões e Perfil
  const isMasterAdmin = !user?.laboratorio_id || user?.is_superuser;
  const [laboratorios, setLaboratorios] = useState<Laboratorio[]>([]);
  const [filtroLab, setFiltroLab] = useState<string>("todos");

  // Filtros
  const [filtroStatus, setFiltroStatus] = useState<string>("todos");
  const [filtroPendencia, setFiltroPendencia] = useState<string>("todos");
  const [dataFiltro, setDataFiltro] = useState<string>(qInicial ? "" : hojeISO());
  const [termoBusca, setTermoBusca] = useState(qInicial);

  const LABEL_PENDENCIA: Record<string, string> = {
    vencidos: "Vencidos sem recepção",
    sem_laudo_7d: "Sem recepção e sem laudo (+7 dias)",
    coletado_sem_laudo_7d: "Recepcionado sem laudo (+7 dias)",
  };

  // Links de notificação abrem o pedido por ?q=<número>: se a tela já estiver
  // montada (ex.: clique em outra notificação), sincroniza a busca.
  const qParam = (searchParams.get("q") || "").trim();
  useEffect(() => {
    if (!qParam) return;
    setTermoBusca(qParam);
    setDataFiltro("");
    setFiltroPendencia("todos");
  }, [qParam]);

  // Carrega lista de laboratórios caso seja administrador
  useEffect(() => {
    if (isMasterAdmin) {
      labsListar().then(setLaboratorios).catch(() => {});
    }
  }, [isMasterAdmin]);

  // Modais
  const [modalLeituraQR, setModalLeituraQR] = useState(false);

  // Modal de Pedido de Ajuste (Divergência de Recepção)
  const [modalAjuste, setModalAjuste] = useState(false);
  const [itemRel, setItemRel] = useState<SolicMestre | null>(null);
  const [itemAjuste, setItemAjuste] = useState<SolicMestre | null>(null);
  const [tipoAjuste, setTipoAjuste] = useState("divergencia_pedido");
  const [justificativaAjuste, setJustificativaAjuste] = useState("");
  const [enviandoAjuste, setEnviandoAjuste] = useState(false);
  // Erros exibidos dentro do próprio modal (o aviso global fica atrás do overlay)
  const [erroAjuste, setErroAjuste] = useState("");
  const [erroRemocao, setErroRemocao] = useState("");
  const [ajusteRemover, setAjusteRemover] = useState<number[]>([]);
  const [ajusteAdicionar, setAjusteAdicionar] = useState<SigtapProc[]>([]);
  const [buscaSigAjuste, setBuscaSigAjuste] = useState("");
  const [resultadosSigAjuste, setResultadosSigAjuste] = useState<SigtapProc[]>([]);

  // Modal de Upload de Laudo PDF
  const [modalUpload, setModalUpload] = useState(false);
  const [itemUpload, setItemUpload] = useState<SolicMestre | null>(null);
  const [arquivosUpload, setArquivosUpload] = useState<File[]>([]);
  const [processandoUpload, setProcessandoUpload] = useState(false);
  const [arrastando, setArrastando] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Modal de Justificativa de Inconsistência
  const [modalInconsistencia, setModalInconsistencia] = useState(false);
  const [itemInconsistencia, setItemInconsistencia] = useState<SolicMestre | null>(null);
  const [dadosConferencia, setDadosConferencia] = useState<LabConferenciaResultado | null>(null);
  const [motivoInconsistencia, setMotivoInconsistencia] = useState("divergencia_nomenclatura");
  const [justificativaInconsistencia, setJustificativaInconsistencia] = useState("");
  const [enviandoInconsistencia, setEnviandoInconsistencia] = useState(false);

  // Modal de Cancelamento de Atendimento (Falta, Erro de Digitação, etc.)
  const [modalCancelar, setModalCancelar] = useState(false);
  const [itemCancelar, setItemCancelar] = useState<SolicMestre | null>(null);
  const [motivoCancelar, setMotivoCancelar] = useState("paciente_faltou");
  const [observacaoCancelar, setObservacaoCancelar] = useState("");
  const [enviandoCancelar, setEnviandoCancelar] = useState(false);
  const [erroCancelar, setErroCancelar] = useState("");

  // Modal de Remoção de Exame com Justificativa Técnica pelo Laboratório
  const [modalRemoverExame, setModalRemoverExame] = useState(false);
  const [itemRemoverMestre, setItemRemoverMestre] = useState<SolicMestre | null>(null);
  const [exameParaRemover, setExameParaRemover] = useState<any | null>(null);
  const [motivoRemocaoPredefinido, setMotivoRemocaoPredefinido] = useState("Paciente não trouxe material biológico (urina/fezes)");
  const [detalhesRemocao, setDetalhesRemocao] = useState("");
  const [enviandoRemocaoExame, setEnviandoRemocaoExame] = useState(false);

  // Fechamento Seguro e Proteção Dirty State dos Modais
  const backdropUpload = useBackdropClose({
    onClose: () => !processandoUpload && setModalUpload(false),
    modalAberto: modalUpload,
    isDirty: arquivosUpload.length > 0,
  });

  const backdropInconsistencia = useBackdropClose({
    onClose: () => !enviandoInconsistencia && setModalInconsistencia(false),
    modalAberto: modalInconsistencia,
    isDirty: justificativaInconsistencia.trim().length > 0,
  });

  const backdropAjuste = useBackdropClose({
    onClose: () => !enviandoAjuste && setModalAjuste(false),
    modalAberto: modalAjuste,
    isDirty:
      justificativaAjuste.trim().length > 0 ||
      ajusteRemover.length > 0 ||
      ajusteAdicionar.length > 0,
  });

  const backdropCancelar = useBackdropClose({
    onClose: () => !enviandoCancelar && setModalCancelar(false),
    modalAberto: modalCancelar,
    isDirty: observacaoCancelar.trim().length > 0,
  });

  const cancelamentoRealizadoAtual =
    (itemCancelar?.status || "").toLowerCase() === "realizado";

  const backdropRemoverExame = useBackdropClose({
    onClose: () => !enviandoRemocaoExame && setModalRemoverExame(false),
    modalAberto: modalRemoverExame,
    isDirty: detalhesRemocao.trim().length > 0,
  });

  async function carregar() {
    setCarregando(true);
    setErro("");
    try {
      const qVal = termoBusca.trim();
      const res = await solicitarListar({
        q: qVal || undefined,
        status: filtroStatus !== "todos" ? filtroStatus : undefined,
        pendencia: filtroPendencia !== "todos" ? filtroPendencia : undefined,
        data_de: qVal ? undefined : (dataFiltro || undefined),
        data_ate: qVal ? undefined : (dataFiltro || undefined),
        laboratorio_id: filtroLab !== "todos" ? Number(filtroLab) : undefined,
        limit: 100,
      });
      const arr = pagData<any>(res);
      setLista(arr.map(mapMestre));
      const m = pagMeta(res);
      setTotal(m.total);
    } catch {
      setErro("Falha ao carregar lista de atendimentos do laboratório.");
    } finally {
      setCarregando(false);
    }
  }

  useEffect(() => {
    carregar();
  }, [filtroStatus, filtroPendencia, dataFiltro, filtroLab]);

  // Busca inteligente com debounce (ignora montagem inicial para evitar requisição duplicada)
  const termoMountRef = useRef(true);
  useEffect(() => {
    if (termoMountRef.current) {
      termoMountRef.current = false;
      return;
    }
    const t = setTimeout(() => {
      carregar();
    }, 300);
    return () => clearTimeout(t);
  }, [termoBusca]);

  async function confirmarRecepcao(item: SolicMestre) {
    const confirmou = await confirmar({
      titulo: `Confirmar recepção e coleta`,
      descricao: `Deseja registrar a recepção e coleta dos exames laboratoriais de ${item.paciente_nome}?`,
      textoConfirmar: "Confirmar Coleta",
      variante: "primary",
    });
    if (!confirmou) return;
    try {
      const atualizado = await labRecepcionarColeta(item.id);
      setOk(`Coleta de ${item.paciente_nome} confirmada com sucesso!`);
      setLista((antiga) =>
        antiga.map((x) =>
          x.id === item.id
            ? { ...x, status: "coletado", coletado_em: atualizado.coletado_em, coletado_por: atualizado.coletado_por }
            : x
        )
      );
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Erro ao registrar recepção e coleta.");
    }
  }

  function abrirModalAjuste(item: SolicMestre) {
    setItemAjuste(item);
    setTipoAjuste("divergencia_pedido");
    setJustificativaAjuste("");
    setErroAjuste("");
    setAjusteRemover([]);
    setAjusteAdicionar([]);
    setBuscaSigAjuste("");
    setResultadosSigAjuste([]);
    setModalAjuste(true);
  }

  // Busca de exames SIGTAP para incluir no pedido de ajuste.
  useEffect(() => {
    if (!modalAjuste) return;
    const termo = buscaSigAjuste.trim();
    const t = setTimeout(() => {
      labSigtap(termo || undefined, undefined, 1, 20, true)
        .then((r) => setResultadosSigAjuste(pagData<SigtapProc>(r)))
        .catch(() => setResultadosSigAjuste([]));
    }, 250);
    return () => clearTimeout(t);
  }, [buscaSigAjuste, modalAjuste]);

  function adicionarExameAjuste(proc: SigtapProc) {
    if (!itemAjuste) return;
    const jaEstaNoPedido = (itemAjuste.itens || []).some(
      (it: any) => Number(it.sigtap_id) === Number(proc.id)
    );
    if (jaEstaNoPedido) {
      setErro("Este exame já faz parte do pedido. Para alterar, ajuste a quantidade.");
      return;
    }
    setAjusteAdicionar((atual) =>
      atual.some((p) => p.id === proc.id) ? atual : [...atual, proc]
    );
    setBuscaSigAjuste("");
    setResultadosSigAjuste([]);
  }

  function alternarRemocaoAjuste(sigtapId: number) {
    setAjusteRemover((atual) =>
      atual.includes(sigtapId) ? atual.filter((id) => id !== sigtapId) : [...atual, sigtapId]
    );
  }

  async function submeterAjuste() {
    if (!itemAjuste) return;
    setErroAjuste("");
    if (justificativaAjuste.trim().length < 8) {
      setErroAjuste("Por favor, preencha a justificativa detalhada da divergência (mínimo 8 caracteres).");
      return;
    }

    const alteracoes: Array<Record<string, unknown>> = [];
    for (const it of itemAjuste.itens || []) {
      const sid = Number((it as any).sigtap_id);
      if (ajusteRemover.includes(sid)) {
        alteracoes.push({
          acao: "remover",
          sigtap_id: sid,
          codigo: (it as any).codigo || (it as any).procedimento_codigo || "",
          descricao: (it as any).descricao || (it as any).procedimento_descricao || "",
        });
      }
    }
    for (const proc of ajusteAdicionar) {
      alteracoes.push({
        acao: "adicionar",
        sigtap_id: proc.id,
        codigo: proc.codigo,
        descricao: proc.descricao,
        quantidade: 1,
      });
    }

    if (
      tipoAjuste === "inclusao_exame" &&
      ajusteAdicionar.length === 0
    ) {
      setErroAjuste("Selecione abaixo o(s) exame(s) que o laboratório precisa incluir no pedido.");
      return;
    }
    if (
      tipoAjuste === "cancelamento_exame" &&
      ajusteRemover.length === 0
    ) {
      setErroAjuste("Selecione abaixo o(s) exame(s) que devem ser removidos do pedido.");
      return;
    }
    if (alteracoes.length === 0 && tipoAjuste !== "divergencia_dados" && tipoAjuste !== "outro") {
      setErroAjuste("Marque ao menos um exame para remover ou inclua um exame no pedido.");
      return;
    }

    setEnviandoAjuste(true);
    try {
      const res = await labPedirAjuste(itemAjuste.id, {
        tipo_ajuste: tipoAjuste,
        justificativa: justificativaAjuste.trim(),
        itens_propostos: alteracoes,
      });
      setModalAjuste(false);
      setOk(
        res.status === "aplicado"
          ? `Alterações aplicadas ao pedido de ${itemAjuste.paciente_nome}: ${alteracoes.length} exame(s) ajustado(s) pelo laboratório, com o motivo registrado no histórico do pedido.`
          : `Aviso registrado para ${itemAjuste.paciente_nome} e enviado para a Secretaria com sucesso.`
      );
      carregar();
    } catch (e: any) {
      setErroAjuste(e?.response?.data?.detail || "Erro ao aplicar a alteração no pedido.");
    } finally {
      setEnviandoAjuste(false);
    }
  }

  // Abertura do Modal de Upload
  function abrirModalUpload(item: SolicMestre) {
    setItemUpload(item);
    setArquivosUpload([]);
    setModalUpload(true);
  }

  // Abertura do Modal de Justificativa
  function abrirModalJustificativa(item: SolicMestre, conf?: LabConferenciaResultado) {
    setItemInconsistencia(item);
    setDadosConferencia(conf || null);
    setMotivoInconsistencia("divergencia_nomenclatura");
    setJustificativaInconsistencia("");
    setModalInconsistencia(true);
  }

  // Submissão do Upload do(s) Laudo(s) PDF
  async function submeterUploadLaudo() {
    if (!itemUpload || arquivosUpload.length === 0) {
      setErro("Selecione ao menos um arquivo PDF de laudo para continuar.");
      return;
    }

    if (arquivosUpload.some((f) => !f.name.toLowerCase().endsWith(".pdf"))) {
      setErro("Todos os arquivos devem estar no formato PDF (.pdf).");
      return;
    }

    const totalBytes = arquivosUpload.reduce((soma, f) => soma + f.size, 0);
    if (totalBytes > 25 * 1024 * 1024) {
      setErro("A soma dos PDFs do laudo não pode passar de 25MB.");
      return;
    }

    setProcessandoUpload(true);
    setErro("");
    setOk("");
    setAlertaUpload(null);

    try {
      const resp = await labUploadLaudo(itemUpload.id, arquivosUpload);
      setModalUpload(false);

      const notaUnificacao =
        (resp.total_arquivos ?? arquivosUpload.length) > 1
          ? ` (${resp.total_arquivos} PDFs unificados em um único laudo)`
          : "";

      const adicionaisLaudo = resp.exames_adicionais ?? resp.conferencia?.exames_adicionais ?? [];
      const notaAdicionais = adicionaisLaudo.length
        ? ` Atenção: o laudo também traz ${adicionaisLaudo.length} exame(s) que não constam do pedido (${adicionaisLaudo.join(", ")}); eles não serão faturados como exames deste pedido. Se algum deveria constar do pedido, solicite à Secretaria a inclusão do exame.`
        : "";

      if (resp.novo_status_solicitacao === "realizado" || resp.status_conferencia === "aprovado_automatico" || resp.status_pedido === "realizado") {
        setOk(`Laudo validado com sucesso!${notaUnificacao} Exames de ${itemUpload.paciente_nome} conferidos e pedido marcado como REALIZADO.${notaAdicionais}`);
        carregar();
      } else {
        // Divergência: sem etapa intermediária — o pedido vai direto para a
        // Auditoria da Secretaria e o laboratório é avisado do que faltou/sobrou.
        const faltantesLaudo = resp.exames_faltantes ?? resp.conferencia?.exames_faltantes ?? [];
        setAlertaUpload({
          pedido: itemUpload.numero_pedido || itemUpload.codigo_solicitacao || `#${itemUpload.id}`,
          paciente: itemUpload.paciente_nome,
          faltantes: faltantesLaudo,
          adicionais: adicionaisLaudo,
        });
        setOk(`Laudo recebido${notaUnificacao}. O pedido foi encaminhado para a Auditoria da Secretaria.`);
        carregar();
      }
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Falha ao processar e conferir o laudo PDF.");
    } finally {
      setProcessandoUpload(false);
    }
  }

  // Submissão da Justificativa Técnica de Inconsistência
  async function submeterJustificativaInconsistencia() {
    if (!itemInconsistencia) return;
    if (justificativaInconsistencia.trim().length < 10) {
      setErro("A justificativa técnica deve conter no mínimo 10 caracteres explicativos.");
      return;
    }

    setEnviandoInconsistencia(true);
    setErro("");
    try {
      await labJustificarInconsistencia(itemInconsistencia.id, {
        motivo_inconsistencia: motivoInconsistencia,
        justificativa: justificativaInconsistencia.trim(),
      });
      setModalInconsistencia(false);
      setOk(`Justificativa para o laudo de ${itemInconsistencia.paciente_nome} enviada com sucesso! O pedido está em Revisão pela Secretaria.`);
      carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Erro ao registrar justificativa de inconsistência.");
    } finally {
      setEnviandoInconsistencia(false);
    }
  }

  // Handlers para Cancelamento de Atendimento
  function abrirModalCancelar(item: SolicMestre) {
    const realizado = (item.status || "").toLowerCase() === "realizado";
    setItemCancelar(item);
    setMotivoCancelar(realizado ? "cancelamento_administrativo" : "paciente_faltou");
    setObservacaoCancelar("");
    setErroCancelar("");
    setModalCancelar(true);
  }

  async function submeterCancelar() {
    if (!itemCancelar) return;
    const cancelamentoRealizado = (itemCancelar.status || "").toLowerCase() === "realizado";
    if (cancelamentoRealizado && observacaoCancelar.trim().length < 10) {
      setErroCancelar(
        "Informe uma justificativa detalhada (mínimo 10 caracteres) para cancelar um pedido já realizado."
      );
      return;
    }
    setEnviandoCancelar(true);
    setErro("");
    setErroCancelar("");
    setOk("");
    try {
      await labAlterarStatusSolicitacao(itemCancelar.id, {
        status: "cancelado",
        motivo: motivoCancelar,
        observacao: observacaoCancelar.trim(),
      });
      const rotuloMotivo =
        motivoCancelar === "paciente_faltou"
          ? "Paciente Faltou"
          : motivoCancelar === "erro_digitacao"
          ? "Erro de Digitação"
          : motivoCancelar === "desistencia"
          ? "Desistência do Paciente"
          : motivoCancelar === "cancelamento_administrativo"
          ? "Cancelamento Administrativo"
          : "Cancelado pelo Laboratório";
      setOk(
        cancelamentoRealizado
          ? `Pedido #${itemCancelar.id} cancelado administrativamente (${rotuloMotivo}). Laudo desvinculado do prontuário e pedido excluído do faturamento.`
          : `Pedido #${itemCancelar.id} cancelado com sucesso (${rotuloMotivo}).`
      );
      setModalCancelar(false);
      carregar();
    } catch (e: any) {
      const detalhe = e?.response?.data?.detail || "Erro ao cancelar atendimento.";
      setErroCancelar(detalhe);
      setErro(detalhe);
    } finally {
      setEnviandoCancelar(false);
    }
  }

  // Handlers para Remoção de Exame com Justificativa Técnica pelo Laboratório
  function abrirModalRemoverExame(mestre: SolicMestre, exame: any) {
    setItemRemoverMestre(mestre);
    setExameParaRemover(exame);
    setErroRemocao("");
    setMotivoRemocaoPredefinido("Paciente não trouxe material biológico (urina/fezes)");
    setDetalhesRemocao("");
    setModalRemoverExame(true);
  }

  async function submeterRemocaoExame() {
    if (!itemRemoverMestre || !exameParaRemover) return;
    setErroRemocao("");
    const justificativaCompleta = detalhesRemocao.trim()
      ? `${motivoRemocaoPredefinido}: ${detalhesRemocao.trim()}`
      : motivoRemocaoPredefinido;

    if (justificativaCompleta.length < 5) {
      setErroRemocao("Informe uma justificativa técnica explicativa para remoção do exame.");
      return;
    }
    if (!exameParaRemover.id) {
      setErroRemocao("Exame sem identificação no pedido. Feche e tente novamente recarregando a lista.");
      return;
    }

    setEnviandoRemocaoExame(true);
    setOk("");
    try {
      await labRemoverItemExame(itemRemoverMestre.id, exameParaRemover.id, justificativaCompleta);
      setOk(
        `Exame "${exameParaRemover.descricao || exameParaRemover.procedimento_descricao || exameParaRemover.codigo}" removido do pedido com justificativa técnica, registrada no histórico do pedido. O item não constará no faturamento.`
      );
      setModalRemoverExame(false);
      carregar();
    } catch (e: any) {
      setErroRemocao(e?.response?.data?.detail || "Erro ao remover exame do pedido.");
    } finally {
      setEnviandoRemocaoExame(false);
    }
  }

  function adicionarArquivosUpload(lista: FileList | File[] | null) {
    if (!lista) return;
    const novos = Array.from(lista);
    const naoPdf = novos.filter((f) => !f.name.toLowerCase().endsWith(".pdf"));
    if (naoPdf.length > 0) {
      setErro(`Apenas arquivos PDF são aceitos: ${naoPdf.map((f) => f.name).join(", ")}.`);
    }
    const pdfs = novos.filter((f) => f.name.toLowerCase().endsWith(".pdf"));
    if (pdfs.length === 0) return;

    const combinados = [...arquivosUpload];
    for (const f of pdfs) {
      const jaIncluido = combinados.some((a) => a.name === f.name && a.size === f.size);
      if (!jaIncluido) combinados.push(f);
    }

    const total = combinados.reduce((soma, f) => soma + f.size, 0);
    if (total > 25 * 1024 * 1024) {
      setErro("A soma dos PDFs do laudo não pode passar de 25MB.");
      return;
    }
    if (naoPdf.length === 0) setErro("");
    setArquivosUpload(combinados);
  }

  function removerArquivoUpload(indice: number) {
    setArquivosUpload((atuais) => atuais.filter((_, i) => i !== indice));
  }

  function handleFileDrop(e: React.DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setArrastando(false);
    adicionarArquivosUpload(e.dataTransfer.files);
  }

  return (
    <div className="space-y-5">
      {/* Topo do Módulo do Laboratório Conveniado */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal/15 text-teal">
              <FlaskConical className="h-5 w-5" />
            </span>
            <h2 className="font-display text-xl font-bold text-sus-950">
              Laboratório · Recepção, Coleta e Validação de Laudos
            </h2>
            <span className="rounded-full bg-teal/10 px-3 py-0.5 text-xs font-bold text-teal border border-teal/20">
              {carregando ? "Carregando..." : `${total} ${total === 1 ? "pedido filtrado" : "pedidos filtrados"}`}
            </span>
          </div>
          <p className="mt-1 text-xs text-ink/65">
            Módulo de conferência de pedidos, coleta e upload de laudos PDF com conferência automatizada via OCR/NLP.
            {user?.laboratorio_nome && (
              <span className="ml-2 font-semibold text-teal">
                · Unidade vinculada: {user.laboratorio_nome}
              </span>
            )}
          </p>
        </div>

        <div>
          <Button
            type="button"
            onClick={() => setModalLeituraQR(true)}
            className="border border-teal/40 bg-teal/5 text-teal hover:bg-teal/15 text-xs font-bold flex items-center gap-1.5 !h-10"
          >
            <QrCode className="h-4 w-4" /> Leitura Rápida QR Code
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
      {alertaUpload && (
        <div className="flex items-start justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 p-3.5 text-amber-950">
          <div className="flex items-start gap-2 text-sm">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
            <div className="space-y-1">
              <p className="font-bold">
                Laudo recebido — pedido {alertaUpload.pedido} ({alertaUpload.paciente}) enviado
                para Auditoria da Secretaria
              </p>
              {alertaUpload.faltantes.length > 0 && (
                <p>
                  <strong>Exames do pedido não localizados no laudo:</strong>{" "}
                  {alertaUpload.faltantes.join(", ")}.
                </p>
              )}
              {alertaUpload.adicionais.length > 0 && (
                <p>
                  <strong>Exames identificados no laudo que não constam do pedido:</strong>{" "}
                  {alertaUpload.adicionais.join(", ")}. Eles <strong>não serão faturados</strong>{" "}
                  como exames deste pedido. Se algum deles deveria constar do pedido, solicite à
                  Secretaria a inclusão do exame antes da aprovação.
                </p>
              )}
              <p className="text-xs text-amber-900/80">
                A Secretaria vai conferir o PDF e decidir a liberação do pedido.
              </p>
            </div>
          </div>
          <button onClick={() => setAlertaUpload(null)} className="shrink-0 text-amber-700 hover:text-amber-950">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Barra de Filtros e Busca Rápida */}
      <Card className="p-3.5 sm:p-4 border-sus-900/10 shadow-xs">
        <div className="grid grid-cols-1 md:grid-cols-12 gap-2.5 items-center">
          {/* Busca Inteligente */}
          <div className={isMasterAdmin ? "md:col-span-3 relative" : "md:col-span-4 relative"}>
            <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-teal" />
            <Input
              value={termoBusca}
              onChange={(e) => setTermoBusca(e.target.value)}
              placeholder="Buscar paciente, CPF, CNS, protocolo (#)..."
              className="pl-10 pr-9 !h-10 text-xs sm:text-sm"
            />
            {termoBusca && (
              <button
                onClick={() => setTermoBusca("")}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-ink/40 hover:text-ink/80 transition"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          {/* Filtro por Laboratório (somente Administradores com visão global) */}
          {isMasterAdmin && (
            <div className="md:col-span-2">
              <Select
                value={filtroLab}
                onChange={(e) => setFiltroLab(e.target.value)}
                className="!h-10 text-xs font-medium"
                title="Selecione o laboratório para filtrar"
              >
                <option value="todos">Todos os Laboratórios</option>
                {laboratorios.map((l) => (
                  <option key={l.id} value={String(l.id)}>
                    {l.nome}
                  </option>
                ))}
              </Select>
            </div>
          )}

          {/* Filtro por Data */}
          <div className="md:col-span-3 flex items-center gap-1.5">
            <Input
              type="date"
              value={dataFiltro}
              onChange={(e) => {
                setDataFiltro(e.target.value);
                if (e.target.value) setFiltroPendencia("todos");
              }}
              className="!h-10 text-xs"
            />
            <Button
              type="button"
              onClick={() => {
                setDataFiltro((atual) => (atual === hojeISO() ? "" : hojeISO()));
                setFiltroPendencia("todos");
              }}
              aria-pressed={dataFiltro === hojeISO()}
              className={cn(
                "!h-10 px-3 text-xs shrink-0 font-bold transition",
                dataFiltro === hojeISO()
                  ? "bg-teal text-white hover:bg-teal-700 shadow-2xs"
                  : "border border-sus-900/15 bg-white text-ink hover:bg-sand"
              )}
              title={
                dataFiltro === hojeISO()
                  ? "Hoje está ativo — clique para mostrar todos os dias"
                  : "Filtrar exames de hoje"
              }
            >
              Hoje
            </Button>
          </div>

          {/* Filtro por Status */}
          <div className="md:col-span-2">
            <Select
              value={filtroStatus}
              onChange={(e) => {
                setFiltroStatus(e.target.value);
                if (e.target.value !== "todos") setFiltroPendencia("todos");
              }}
              className="!h-10 text-xs"
            >
              <option value="todos">Todos os status</option>
              <option value="agendado">Aguardando Coleta</option>
              <option value="coletado">Coletado / Aguard. Laudo</option>
              <option value="aguardando_conferencia">Inconsistência Laudo</option>
              <option value="em_revisao_secretaria">Em Revisão Secretaria</option>
              <option value="realizado">Concluído (Validado)</option>
            </Select>
          </div>

          {/* Filtro rápido de pendências */}
          <div className={isMasterAdmin ? "md:col-span-2" : "md:col-span-3"}>
            <Select
              value={filtroPendencia}
              onChange={(e) => {
                const valor = e.target.value;
                setFiltroPendencia(valor);
                if (valor !== "todos") {
                  setDataFiltro("");
                  setFiltroStatus("todos");
                }
              }}
              className={cn(
                "!h-10 text-xs",
                filtroPendencia !== "todos" && "border-amber-400 bg-amber-50 text-amber-950 font-semibold"
              )}
              title="Filtros de pendências do laboratório"
            >
              <option value="todos">Todas as pendências</option>
              <option value="vencidos">Vencidos sem recepção</option>
              <option value="sem_laudo_7d">Sem recepção e sem laudo (+7 dias)</option>
              <option value="coletado_sem_laudo_7d">Recepcionado sem laudo (+7 dias)</option>
            </Select>
          </div>
        </div>
      </Card>

      {/* Resumo de Pedidos Filtrados */}
      <div className="flex flex-wrap items-center justify-between text-xs text-ink/70 px-1 py-0.5 gap-2">
        <div className="flex items-center gap-2">
          <span>
            Total de pedidos filtrados: <strong className="text-sus-950 font-bold">{total}</strong>
          </span>
          {lista.length > 0 && lista.length < total && (
            <span className="text-ink/50 text-[11px]">
              (exibindo {lista.length} de {total})
            </span>
          )}
          {carregando && (
            <span className="text-teal font-semibold animate-pulse flex items-center gap-1 text-[11px]">
              <span className="inline-block h-2 w-2 rounded-full bg-teal animate-ping" />
              Atualizando lista…
            </span>
          )}
        </div>
        {(termoBusca.trim() || filtroStatus !== "todos" || filtroPendencia !== "todos" || dataFiltro || filtroLab !== "todos") && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="text-ink/50">Filtros ativos:</span>
            {termoBusca.trim() && (
              <span className="rounded bg-teal/10 px-1.5 py-0.5 text-teal font-semibold">
                Busca: "{termoBusca.trim()}"
              </span>
            )}
            {filtroStatus !== "todos" && (
              <span className="rounded bg-teal/10 px-1.5 py-0.5 text-teal font-semibold">
                Status: {filtroStatus}
              </span>
            )}
            {filtroPendencia !== "todos" && (
              <span className="rounded bg-amber-100 px-1.5 py-0.5 text-amber-900 font-semibold">
                Pendência: {LABEL_PENDENCIA[filtroPendencia] || filtroPendencia}
              </span>
            )}
            {dataFiltro && (
              <span className="rounded bg-teal/10 px-1.5 py-0.5 text-teal font-semibold">
                Data: {dataFiltro}
              </span>
            )}
            {filtroLab !== "todos" && (
              <span className="rounded bg-teal/10 px-1.5 py-0.5 text-teal font-semibold">
                Lab: {laboratorios.find((l) => String(l.id) === filtroLab)?.nome || filtroLab}
              </span>
            )}
            <button
              type="button"
              onClick={() => {
                setTermoBusca("");
                setFiltroStatus("todos");
                setFiltroPendencia("todos");
                setDataFiltro("");
                setFiltroLab("todos");
              }}
              className="text-red-600 hover:underline font-semibold ml-1 cursor-pointer"
            >
              Limpar filtros
            </button>
          </div>
        )}
      </div>

      {/* Relação de Atendimentos */}
      {carregando ? (
        <div className="py-12 text-center text-ink/50">
          <div className="inline-block h-7 w-7 animate-spin rounded-full border-2 border-teal border-t-transparent mb-2" />
          <p className="text-xs font-medium">Carregando atendimentos do laboratório...</p>
        </div>
      ) : lista.length === 0 ? (
        <Card className="p-10 text-center border-dashed">
          <FlaskConical className="mx-auto h-8 w-8 text-ink/30 mb-2" />
          <p className="text-sm font-semibold text-sus-950">Nenhum atendimento encontrado</p>
          <p className="mt-1 text-xs text-ink/55">
            Não há exames para a data, pendência e filtros selecionados.
          </p>
        </Card>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {lista.map((item) => {
            const st = (item.status || "").toLowerCase();
            const isCancelado = st === "cancelado";
            const isAgendado = st === "agendado" || st === "solicitado";
            const isColetado = st === "coletado" || st === "recepcionado";
            const isAguardandoConf = st === "aguardando_conferencia";
            const isEmRevisao = st === "em_revisao_secretaria";
            const isRealizado = st === "realizado";

            return (
              <Card
                key={item.id}
                className={`p-3.5 sm:p-4 rounded-xl border-sus-900/10 shadow-xs flex flex-col justify-between transition ${
                  isCancelado
                    ? "bg-red-50/30 border-red-200/70 opacity-85"
                    : isRealizado
                    ? "bg-emerald-50/20 border-emerald-300/70"
                    : isEmRevisao
                    ? "bg-indigo-50/20 border-indigo-200"
                    : isAguardandoConf
                    ? "bg-amber-50/30 border-amber-300"
                    : isColetado
                    ? "bg-teal-50/20 border-teal-200/60"
                    : "hover:border-teal/30"
                }`}
              >
                <div>
                  {/* Cabeçalho Compacto do Card */}
                  <div className="flex items-start justify-between gap-2 border-b border-sus-900/10 pb-2.5 mb-2.5">
                    <div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <h3 className="font-bold text-sus-950 text-sm sm:text-base leading-tight">
                          {item.paciente_nome}
                        </h3>
                        {isMasterAdmin && item.laboratorio_nome && (
                          <span className="rounded bg-teal/10 text-teal px-1.5 py-0.5 text-[10px] font-bold border border-teal/20">
                            🏥 {item.laboratorio_nome}
                          </span>
                        )}
                      </div>
                      <div className="flex flex-wrap items-center gap-2 mt-1 text-[11px] text-ink/65">
                        {item.paciente_cpf && <span>CPF: {item.paciente_cpf}</span>}
                        {item.paciente_cns && <span>CNS: {item.paciente_cns}</span>}
                        {item.paciente_prontuario && <span>Pront.: {item.paciente_prontuario}</span>}
                        {item.paciente_telefone && (
                          <span className="font-semibold text-teal-800">Tel.: {item.paciente_telefone}</span>
                        )}
                        {item.unidade_psf && (
                          <span className="rounded bg-sand px-1.5 py-0.5 font-medium text-sus-900 text-[10px]">
                            {item.unidade_psf}
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="text-right shrink-0">
                      <span className="font-mono text-xs font-bold text-ink/50">
                        {item.numero_pedido || item.codigo_solicitacao || `#${item.id}`}
                      </span>
                      <div>
                        {isCancelado ? (
                          <span className="mt-0.5 inline-block rounded px-1.5 py-0.5 text-[9px] font-bold uppercase bg-red-100 text-red-800 border border-red-300">
                            ✕ Cancelado
                          </span>
                        ) : isRealizado ? (
                          <span className="mt-0.5 inline-block rounded px-1.5 py-0.5 text-[9px] font-bold uppercase bg-emerald-100 text-emerald-800 border border-emerald-300">
                            ✓ Realizado
                          </span>
                        ) : isEmRevisao ? (
                          <span className="mt-0.5 inline-block rounded px-1.5 py-0.5 text-[9px] font-bold uppercase bg-indigo-100 text-indigo-800 border border-indigo-200">
                            Revisão Sec.
                          </span>
                        ) : isAguardandoConf ? (
                          <span className="mt-0.5 inline-block rounded px-1.5 py-0.5 text-[9px] font-bold uppercase bg-amber-100 text-amber-800 border border-amber-300">
                            Inconsistência
                          </span>
                        ) : isColetado ? (
                          <span className="mt-0.5 inline-block rounded px-1.5 py-0.5 text-[9px] font-bold uppercase bg-teal/15 text-teal border border-teal/20">
                            Coletado
                          </span>
                        ) : (
                          <span className="mt-0.5 inline-block rounded px-1.5 py-0.5 text-[9px] font-bold uppercase bg-sand text-ink/65 border border-sus-900/10">
                            Aguardando Coleta
                          </span>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Detalhes de Agendamento e Autoria */}
                  <div className="grid grid-cols-2 gap-2 text-xs mb-2.5 bg-sand/30 p-2 rounded-lg border border-sus-900/5">
                    <div>
                      <span className="text-[10px] text-ink/50 flex items-center gap-1">
                        <Calendar className="h-3 w-3 text-teal" /> Data Agendada
                      </span>
                      <span className="font-semibold text-sus-950 text-xs">
                        {item.data_agendada
                          ? item.data_agendada.split("-").reverse().join("/")
                          : "—"}
                        {item.data_agendada &&
                          item.data_agendada < hojeISO() &&
                          !isCancelado &&
                          !isRealizado &&
                          (st === "agendado" || st === "solicitado") && (
                            <span className="ml-1.5 rounded bg-red-100 px-1 py-0.5 text-[9px] font-bold uppercase text-red-700 border border-red-200">
                              Vencido
                            </span>
                          )}
                      </span>
                    </div>
                    <div>
                      <span className="text-[10px] text-ink/50 flex items-center gap-1">
                        <Clock className="h-3 w-3 text-teal" /> Horário Previsto
                      </span>
                      <span className="font-semibold text-sus-950 text-xs">
                        {item.hora_agendada || "07:00 às 09:00"}
                      </span>
                    </div>
                    <div className="col-span-2 flex flex-wrap items-center justify-between gap-1 text-[11px] pt-1 border-t border-sus-900/5">
                      {item.medico_solicitante ? (
                        <span className="text-ink/80">Dr(a). {item.medico_solicitante}</span>
                      ) : (
                        <span className="text-ink/40">Profissional não especificado</span>
                      )}
                      <span className="text-[10px] text-ink/60">
                        Agendado por: <strong className="text-sus-950">{item.agendado_por_nome || item.agendado_por || "Sistema"}</strong>
                      </span>
                    </div>
                  </div>

                  {/* Procedimentos Solicitados com Opção de Remoção com Justificativa */}
                  <div className="mb-2.5">
                    <div className="flex items-center justify-between mb-1">
                      <p className="text-[10px] font-bold uppercase text-sus-900/70">
                        Procedimentos ({item.itens?.length || 0})
                      </p>
                      {item.jejum_horas && (
                        <span className="text-[10px] text-amber-800 font-medium">
                          ⏱️ Jejum: {item.jejum_horas}
                        </span>
                      )}
                    </div>
                    <div className="space-y-1">
                      {(item.itens || []).map((it: any, idx) => (
                        <div
                          key={it.id || idx}
                          className="text-xs text-ink/85 flex items-center justify-between border-b border-sus-900/5 pb-1 gap-1"
                        >
                          <span className="truncate mr-1 text-[11px] flex-1">
                            <span className="font-mono text-[9px] text-ink/50 mr-1">
                              {it.codigo || it.procedimento_codigo}
                            </span>
                            {it.descricao || it.procedimento_descricao}
                          </span>
                          <div className="flex items-center gap-1 shrink-0">
                            {it.quantidade > 1 && (
                              <span className="text-[9px] font-bold text-teal bg-teal/10 px-1 rounded">
                                ×{it.quantidade}
                              </span>
                            )}
                            {!isRealizado && !isCancelado && (
                              <button
                                type="button"
                                onClick={() => abrirModalRemoverExame(item, it)}
                                className="p-1 text-ink/35 hover:text-red-600 hover:bg-red-50 rounded transition"
                                title="Remover exame com justificativa (não colheu / não trouxe)"
                              >
                                <Trash2 className="h-3 w-3" />
                              </button>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Histórico de alterações aplicadas pelo laboratório neste pedido */}
                  {(item.alteracoes_laboratorio || []).length > 0 && (
                    <div className="mb-2.5 rounded-lg bg-sky-50 border border-sky-200 p-2 space-y-1.5">
                      <p className="text-[10px] font-bold uppercase text-sky-900/80 flex items-center gap-1">
                        <AlertTriangle className="h-3 w-3" /> Alterações no pedido (laboratório / auditoria)
                      </p>
                      {(item.alteracoes_laboratorio || []).map((alt) => (
                        <div key={alt.id} className="text-[11px] text-sky-950">
                          <p>
                            {alt.created_at
                              ? `${new Date(alt.created_at).toLocaleString("pt-BR")} · `
                              : ""}
                            {alt.solicitado_por} — “{alt.justificativa}”
                          </p>
                          <ul className="list-disc pl-4 mt-0.5 space-y-0.5">
                            {(alt.alteracoes || []).map((a: any, i: number) => (
                              <li key={i} className={a.acao === "remover" ? "line-through text-red-800" : ""}>
                                {a.acao === "remover"
                                  ? `Removido: ${a.codigo || ""} ${a.descricao || ""}`.trim()
                                  : a.acao === "adicionar"
                                  ? `Incluído: ${a.codigo || ""} ${a.descricao || ""} ×${a.quantidade || 1}`.trim()
                                  : a.acao === "trocar_paciente"
                                  ? (a.descricao || "Paciente alterado")
                                  : `Quantidade alterada: ${a.codigo || ""} ${a.descricao || ""} (${a.quantidade_anterior ?? "?"} → ${a.quantidade ?? "?"})`.trim()}
                              </li>
                            ))}
                          </ul>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Informações de Cancelamento se houver */}
                  {isCancelado && (item.observacoes || item.observacao) && (
                    <div className="rounded-lg bg-red-50 p-2 text-[11px] text-red-800 border border-red-200 mb-2">
                      <span className="font-bold">Motivo do Cancelamento:</span> {item.observacoes || item.observacao}
                    </div>
                  )}

                  {/* Informações de Coleta e Laudo */}
                  {item.coletado_em && (
                    <div className="rounded-lg bg-teal-50/80 p-1.5 text-[10px] text-teal-900 border border-teal-200 mb-2">
                      ✓ Coleta em <strong>{new Date(item.coletado_em).toLocaleString("pt-BR")}</strong>
                      {item.coletado_por && <span> por {item.coletado_por}</span>}.
                    </div>
                  )}

                  {isAguardandoConf && (
                    <div className="rounded-lg bg-amber-100/70 p-2.5 text-[11px] text-amber-900 border border-amber-300 mb-3 flex items-start gap-2">
                      <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                      <div>
                        <strong>Inconsistência identificada na leitura do laudo.</strong>
                        <p className="mt-0.5 text-amber-800">
                          O arquivo PDF foi carregado, mas há exames divergentes ou faltantes. O laboratório deve justificar para enviar à Secretaria.
                        </p>
                      </div>
                    </div>
                  )}

                  {isEmRevisao && (
                    <div className="rounded-lg bg-indigo-50 p-2.5 text-[11px] text-indigo-900 border border-indigo-200 mb-3 flex items-start gap-2">
                      <FileCheck className="h-4 w-4 text-indigo-600 shrink-0 mt-0.5" />
                      <div>
                        <strong>Em Auditoria pela Secretaria de Saúde.</strong>
                        <p className="mt-0.5 text-indigo-700">
                          Justificativa enviada. O laudo está na fila de revisão da regulação municipal.
                        </p>
                      </div>
                    </div>
                  )}

                  {isRealizado && (
                    <div className="rounded-lg bg-emerald-100/70 p-2.5 text-[11px] text-emerald-900 border border-emerald-300 mb-3 flex items-center justify-between">
                      <div className="flex items-center gap-1.5">
                        <CheckCircle2 className="h-4 w-4 text-emerald-700" />
                        <span>Laudo Oficial conferido e vinculado ao Prontuário PEC.</span>
                      </div>
                      <button
                        type="button"
                        onClick={() => void labAbrirLaudoPdf(item.id)}
                        className="inline-flex items-center gap-1 rounded bg-white px-2 py-1 text-[11px] font-bold text-emerald-800 shadow-2xs hover:bg-emerald-50 border border-emerald-300"
                      >
                        <FileText className="h-3.5 w-3.5" /> Abrir PDF
                      </button>
                    </div>
                  )}
                </div>

                {/* Ações da Recepção / Laboratório */}
                <div className="flex flex-wrap items-center justify-end pt-3 border-t border-sus-900/10 gap-2">
                  {!isCancelado && (
                    <Button
                      type="button"
                      onClick={() => setItemRel(item)}
                      className="border border-teal/30 bg-teal/5 text-teal hover:bg-teal/10 !h-9 text-xs font-semibold flex items-center gap-1.5"
                      title="Preencher CID e resultado estruturado do REL (RNDS) — não envia nada automaticamente"
                    >
                      <FlaskConical className="h-3.5 w-3.5" /> REL / RNDS
                    </Button>
                  )}
                  {/* Status 1: Aguardando Coleta */}
                  {isAgendado && (
                    <>
                      <Button
                        type="button"
                        onClick={() => abrirModalCancelar(item)}
                        className="border border-red-200 bg-red-50 text-red-700 hover:bg-red-100 !h-9 text-xs"
                        title="Cancelar atendimento (falta do paciente, erro de digitação, etc.)"
                      >
                        <UserX className="h-3.5 w-3.5 text-red-600" /> Cancelar
                      </Button>

                      <Button
                        type="button"
                        onClick={() => abrirModalAjuste(item)}
                        className="border border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100 !h-9 text-xs"
                        title="Alterar exames do pedido (aplicação imediata, com motivo registrado)"
                      >
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-600" /> Alterar Exames
                      </Button>

                      <Button
                        type="button"
                        onClick={() => confirmarRecepcao(item)}
                        className="!h-9 text-xs bg-emerald-600 hover:bg-emerald-700 text-white font-bold"
                      >
                        <CheckCircle2 className="h-4 w-4" /> Marcar Coleta Realizada
                      </Button>
                    </>
                  )}

                  {/* Status 2: Coletado (Aguardando Laudo) */}
                  {isColetado && (
                    <>
                      <Button
                        type="button"
                        onClick={() => abrirModalCancelar(item)}
                        className="border border-red-200 bg-red-50 text-red-700 hover:bg-red-100 !h-9 text-xs"
                        title="Cancelar atendimento por erro de digitação ou desistência"
                      >
                        <UserX className="h-3.5 w-3.5 text-red-600" /> Cancelar
                      </Button>

                      <Button
                        type="button"
                        onClick={() => abrirModalAjuste(item)}
                        className="border border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100 !h-9 text-xs"
                        title="Alterar exames do pedido (aplicação imediata, com motivo registrado)"
                      >
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-600" /> Alterar Exames
                      </Button>

                      <Button
                        type="button"
                        onClick={() => abrirModalUpload(item)}
                        className="!h-9 text-xs bg-teal hover:bg-teal/90 text-white font-bold flex items-center gap-1.5 shadow-xs"
                      >
                        <UploadCloud className="h-4 w-4" /> Enviar PDF para Análise
                      </Button>
                    </>
                  )}

                  {/* Status 3: Aguardando Justificativa de Inconsistência */}
                  {isAguardandoConf && (
                    <>
                      <Button
                        type="button"
                        onClick={() => abrirModalAjuste(item)}
                        className="border border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100 !h-9 text-xs"
                        title="Alterar exames do pedido (aplicação imediata, com motivo registrado)"
                      >
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-600" /> Alterar Exames
                      </Button>

                      <Button
                        type="button"
                        onClick={() => abrirModalUpload(item)}
                        className="border border-teal/30 bg-teal/5 text-teal hover:bg-teal/10 !h-9 text-xs flex items-center gap-1 font-semibold"
                        title="Enviar outro PDF para reprocessamento"
                      >
                        <RefreshCw className="h-3.5 w-3.5" /> Reenviar PDF para Análise
                      </Button>

                      <Button
                        type="button"
                        onClick={() => abrirModalJustificativa(item)}
                        className="!h-9 text-xs bg-amber-600 hover:bg-amber-700 text-white font-bold flex items-center gap-1.5"
                      >
                        <AlertTriangle className="h-4 w-4" /> Justificar Inconsistências
                      </Button>
                    </>
                  )}

                  {/* Status 4: Em Revisão Secretaria */}
                  {isEmRevisao && (
                    <>
                      <button
                        type="button"
                        onClick={() => void labAbrirLaudoPdf(item.id)}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-bold text-indigo-900 hover:bg-indigo-100"
                      >
                        <Eye className="h-3.5 w-3.5" /> Ver Laudo Enviado
                      </button>

                      <Button
                        type="button"
                        onClick={() => abrirModalAjuste(item)}
                        className="border border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100 !h-9 text-xs"
                        title="Alterar exames do pedido (aplicação imediata, com motivo registrado)"
                      >
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-600" /> Alterar Exames
                      </Button>

                      <Button
                        type="button"
                        onClick={() => abrirModalUpload(item)}
                        className="border border-teal/40 bg-teal/5 text-teal hover:bg-teal/10 !h-9 text-xs flex items-center gap-1 font-semibold"
                        title="Enviar novo PDF revisado para análise"
                      >
                        <RefreshCw className="h-3.5 w-3.5" /> Reenviar PDF para Análise
                      </Button>
                    </>
                  )}

                  {/* Status 5: Realizado */}
                  {isRealizado && (
                    <>
                      <Button
                        type="button"
                        onClick={() => abrirModalUpload(item)}
                        className="border border-sus-900/15 bg-white text-ink hover:bg-sand !h-9 text-xs flex items-center gap-1"
                        title="Substituir PDF do laudo caso haja retificação"
                      >
                        <RefreshCw className="h-3.5 w-3.5" /> Reenviar PDF Retificado
                      </Button>

                      <button
                        type="button"
                        onClick={() => void labAbrirLaudoPdf(item.id)}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2 text-xs font-bold text-emerald-900 hover:bg-emerald-100 shadow-2xs"
                      >
                        <FileCheck className="h-4 w-4 text-emerald-700" /> Visualizar Laudo Oficial (PDF)
                      </button>

                      {/* Ação sensível e exclusiva de administrador */}
                      {user?.is_superuser && (
                        <Button
                          type="button"
                          onClick={() => abrirModalCancelar(item)}
                          className="border border-red-300 bg-red-50 text-red-700 hover:bg-red-100 !h-9 text-xs font-bold"
                          title="Cancelar pedido já realizado (exclusivo de administradores)"
                        >
                          <UserX className="h-3.5 w-3.5 text-red-600" /> Cancelar Pedido Realizado
                        </Button>
                      )}
                    </>
                  )}
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {/* Modal 1: Upload de Laudo PDF com Leitura Automatizada */}
      {modalUpload && itemUpload && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/60 p-3 sm:p-5"
          onMouseDown={backdropUpload.onMouseDown}
          onMouseUp={backdropUpload.onMouseUp}
          onClick={backdropUpload.onClick}
        >
          <div
            className="rise max-h-[92vh] w-full max-w-xl overflow-y-auto rounded-3xl bg-white p-6 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-start justify-between border-b border-sus-900/10 pb-3">
              <div>
                <h3 className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                  <UploadCloud className="h-5 w-5 text-teal" />
                  Conferência Automatizada de Laudo (Upload ou Reenvio de PDF)
                </h3>
                <p className="mt-0.5 text-xs text-ink/65">
                  Paciente: <strong>{itemUpload.paciente_nome}</strong> · Número do Pedido: {itemUpload.numero_pedido || itemUpload.codigo_solicitacao || `#${itemUpload.id}`}
                </p>
              </div>
              <button
                type="button"
                disabled={processandoUpload}
                onClick={backdropUpload.fecharProtegido}
                className="rounded-xl p-2 text-ink/50 hover:bg-sand transition"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-4 text-xs">
              <div className="rounded-xl bg-teal/5 p-3.5 border border-teal/20 text-teal-950 space-y-1">
                <p className="font-bold flex items-center gap-1.5">
                  <FlaskConical className="h-4 w-4 text-teal" />
                  Validação Cruzada de Procedimentos
                </p>
                <p className="text-[11px] text-ink/75 leading-relaxed">
                  O sistema extrairá o texto do laudo, cruzará os dados do paciente (Nome, CPF ou CNS) e verificará automaticamente se todos os {itemUpload.itens?.length || 0} exames solicitados estão presentes no documento.
                  Você pode anexar <strong>um ou mais PDFs</strong> (por exemplo, um arquivo por exame ou página digitalizada): eles serão unificados em um único laudo antes da conferência.
                </p>
              </div>

              {/* Área de Drag & Drop múltiplo */}
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setArrastando(true);
                }}
                onDragLeave={() => setArrastando(false)}
                onDrop={handleFileDrop}
                onClick={() => fileInputRef.current?.click()}
                className={`cursor-pointer rounded-2xl border-2 border-dashed p-6 text-center transition ${
                  arrastando
                    ? "border-teal bg-teal/10"
                    : arquivosUpload.length > 0
                    ? "border-emerald-500 bg-emerald-50/50"
                    : "border-sus-900/20 hover:border-teal/50 hover:bg-sand/30"
                }`}
              >
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="application/pdf"
                  multiple
                  className="hidden"
                  onChange={(e) => {
                    adicionarArquivosUpload(e.target.files);
                    e.target.value = "";
                  }}
                />

                {arquivosUpload.length > 0 ? (
                  <div className="space-y-2 text-left">
                    <div className="flex items-center justify-center gap-2">
                      <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-100 text-emerald-700">
                        <FileCheck className="h-5 w-5" />
                      </span>
                      <p className="font-bold text-sm text-emerald-950">
                        {arquivosUpload.length} {arquivosUpload.length === 1 ? "arquivo PDF selecionado" : "arquivos PDF selecionados"}
                      </p>
                    </div>
                    <ul className="space-y-1">
                      {arquivosUpload.map((f, indice) => (
                        <li
                          key={`${f.name}-${f.size}-${indice}`}
                          className="flex items-center justify-between gap-2 rounded-lg border border-emerald-200 bg-white px-2.5 py-1.5"
                        >
                          <span className="min-w-0 flex-1 truncate text-[11px] font-medium text-sus-950">{f.name}</span>
                          <span className="shrink-0 text-[10px] text-ink/55">{(f.size / 1024).toFixed(1)} KB</span>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              removerArquivoUpload(indice);
                            }}
                            className="shrink-0 rounded-md p-1 text-ink/45 hover:bg-red-50 hover:text-red-600"
                            title="Remover este arquivo"
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </li>
                      ))}
                    </ul>
                    <p className="text-[10px] text-emerald-800">
                      {arquivosUpload.length > 1
                        ? "Os PDFs serão unificados em um único laudo para conferência e guarda no prontuário."
                        : "Clique para adicionar outros PDFs, se necessário."}
                    </p>
                  </div>
                ) : (
                  <div className="flex flex-col items-center gap-2">
                    <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-teal/10 text-teal">
                      <FileUp className="h-6 w-6" />
                    </span>
                    <p className="font-bold text-sm text-sus-950">
                      Arraste e solte um ou mais PDFs do laudo aqui
                    </p>
                    <p className="text-[11px] text-ink/55">
                      ou clique para selecionar do computador (até 15 arquivos · máx. 25MB no total)
                    </p>
                  </div>
                )}
              </div>

              {processandoUpload && (
                <div className="rounded-xl bg-sand p-3.5 text-center space-y-2">
                  <div className="inline-block h-6 w-6 animate-spin rounded-full border-2 border-teal border-t-transparent" />
                  <p className="font-bold text-sus-950 text-xs">Processando documento...</p>
                  <p className="text-[11px] text-ink/65">
                    Unificando os PDFs, extraindo texto, validando CPF/CNS e cruzando nomenclaturas clínicas dos exames.
                  </p>
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-sus-900/10">
                <Button
                  type="button"
                  disabled={processandoUpload}
                  onClick={() => setModalUpload(false)}
                  className="border border-sus-900/15 bg-white text-ink hover:bg-sand"
                >
                  Cancelar
                </Button>
                <Button
                  onClick={submeterUploadLaudo}
                  disabled={arquivosUpload.length === 0 || processandoUpload}
                  className="bg-teal hover:bg-teal/90 text-white font-bold"
                >
                  {processandoUpload ? "Validando Laudo..." : "Processar e Validar Laudo"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal 2: Inconsistência Detectada e Justificativa Técnica Obrigatória */}
      {modalInconsistencia && itemInconsistencia && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/60 p-3 sm:p-5"
          onMouseDown={backdropInconsistencia.onMouseDown}
          onMouseUp={backdropInconsistencia.onMouseUp}
          onClick={backdropInconsistencia.onClick}
        >
          <div
            className="rise max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-3xl bg-white p-6 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-start justify-between border-b border-sus-900/10 pb-3">
              <div>
                <h3 className="font-display text-base font-bold text-rose-950 flex items-center gap-2">
                  <AlertCircle className="h-5 w-5 text-rose-600" />
                  Inconsistência Detectada no Laudo
                </h3>
                <p className="mt-0.5 text-xs text-ink/65">
                  Paciente: <strong>{itemInconsistencia.paciente_nome}</strong> · Número do Pedido: {itemInconsistencia.numero_pedido || itemInconsistencia.codigo_solicitacao || `#${itemInconsistencia.id}`}
                </p>
              </div>
              <button
                type="button"
                disabled={enviandoInconsistencia}
                onClick={backdropInconsistencia.fecharProtegido}
                className="rounded-xl p-2 text-ink/50 hover:bg-sand transition"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-4 text-xs">
              {/* Alerta de Match do Paciente */}
              {dadosConferencia && (
                <div
                  className={`p-3.5 rounded-xl border ${
                    !dadosConferencia.match_paciente_ok
                      ? "bg-red-50 border-red-200 text-red-950"
                      : (dadosConferencia.paciente_criterio_match || "").startsWith("AVISO")
                      ? "bg-amber-50 border-amber-200 text-amber-950"
                      : "bg-emerald-50 border-emerald-200 text-emerald-950"
                  }`}
                >
                  <p className="font-bold flex items-center gap-1.5 text-xs">
                    {!dadosConferencia.match_paciente_ok ? (
                      <>
                        <AlertTriangle className="h-4 w-4 text-red-600" />
                        Atenção Crítica: Paciente não identificado com certeza no cabeçalho do laudo!
                      </>
                    ) : (dadosConferencia.paciente_criterio_match || "").startsWith("AVISO") ? (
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
                  <p className="text-[11px] mt-1 leading-relaxed opacity-90">
                    {dadosConferencia.detalhes_paciente || dadosConferencia.paciente_criterio_match || dadosConferencia.mensagem}
                  </p>
                </div>
              )}

              {/* Quadro comparativo de exames */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                {/* Exames Encontrados */}
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-3 space-y-1.5">
                  <p className="font-bold text-[11px] uppercase text-emerald-900 flex items-center gap-1">
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                    Encontrados ({dadosConferencia?.exames_encontrados?.length || 0})
                  </p>
                  <div className="space-y-1 max-h-32 overflow-y-auto pr-1">
                    {(dadosConferencia?.exames_encontrados || []).map((ex, i) => (
                      <div key={i} className="text-[11px] bg-white p-1.5 rounded border border-emerald-100 text-emerald-900">
                        {typeof ex === "string" ? ex : (ex as any).descricao || (ex as any).nome}
                      </div>
                    ))}
                    {(!dadosConferencia || dadosConferencia.exames_encontrados.length === 0) && (
                      <p className="text-[11px] text-ink/40 italic">Nenhum exame correspondente.</p>
                    )}
                  </div>
                </div>

                {/* Exames Faltantes */}
                <div className="rounded-xl border border-red-200 bg-red-50/50 p-3 space-y-1.5">
                  <p className="font-bold text-[11px] uppercase text-red-900 flex items-center gap-1">
                    <AlertTriangle className="h-3.5 w-3.5 text-red-600" />
                    Faltantes ({dadosConferencia?.exames_faltantes?.length || 0})
                  </p>
                  <div className="space-y-1 max-h-32 overflow-y-auto pr-1">
                    {(dadosConferencia?.exames_faltantes || []).map((ex, i) => (
                      <div key={i} className="text-[11px] bg-white p-1.5 rounded border border-red-200 text-red-900 font-medium">
                        {typeof ex === "string" ? ex : (ex as any).descricao || (ex as any).nome}
                      </div>
                    ))}
                    {(!dadosConferencia || dadosConferencia.exames_faltantes.length === 0) && (
                      <p className="text-[11px] text-ink/40 italic">Nenhum exame faltante.</p>
                    )}
                  </div>
                </div>

                {/* Exames Adicionais / Particulares */}
                <div className="rounded-xl border border-sky-200 bg-sky-50/50 p-3 space-y-1.5">
                  <p className="font-bold text-[11px] uppercase text-sky-900 flex items-center gap-1">
                    <FileText className="h-3.5 w-3.5 text-sky-600" />
                    Fora do pedido SUS ({dadosConferencia?.exames_adicionais?.length || 0})
                  </p>
                  <div className="space-y-1 max-h-32 overflow-y-auto pr-1">
                    {(dadosConferencia?.exames_adicionais || []).map((ex, i) => (
                      <div key={i} className="text-[11px] bg-white p-1.5 rounded border border-sky-200 text-sky-900">
                        {ex}
                      </div>
                    ))}
                    {(!dadosConferencia || dadosConferencia.exames_adicionais.length === 0) && (
                      <p className="text-[11px] text-ink/40 italic">Nenhum exame fora do pedido.</p>
                    )}
                  </div>
                  <p className="text-[10px] italic leading-snug text-sky-800/80">
                    Exames particulares feitos no mesmo material. São apenas informativos e
                    não impedem a liberação do pedido.
                  </p>
                </div>
              </div>

              {/* Formulário de Justificativa */}
              <div className="space-y-3 pt-2">
                <div>
                  <Label>Motivo Clínico / Técnico da Inconsistência *</Label>
                  <Select
                    value={motivoInconsistencia}
                    onChange={(e) => setMotivoInconsistencia(e.target.value)}
                  >
                    <option value="divergencia_nomenclatura">
                      Divergência de nomenclatura técnica / sinonímia de laboratório
                    </option>
                    <option value="exame_cancelado_clinico">
                      Exame cancelado por condição clínica / jejum inadequado / amostra insuficiente
                    </option>
                    <option value="laudo_parcial_cultura">
                      Laudo parcial / cultura microbiológica ou sorologia com prazo estendido
                    </option>
                    <option value="particular_associado">
                      Exames adicionais realizados de forma particular pelo paciente
                    </option>
                    <option value="divergencia_dados_paciente">
                      Divergência em dados cadastrais (nome social / casado / digitação)
                    </option>
                    <option value="outro">Outro motivo técnico / justificativa clínica</option>
                  </Select>
                </div>

                <div>
                  <Label>Justificativa Detalhada para a Secretaria de Saúde *</Label>
                  <textarea
                    rows={4}
                    value={justificativaInconsistencia}
                    onChange={(e) => setJustificativaInconsistencia(e.target.value)}
                    placeholder="Explique tecnicamente os exames ausentes ou adicionais para que o auditor da Secretaria de Saúde possa avaliar a liberação..."
                    className="w-full rounded-xl border border-sus-900/15 bg-white p-3 text-sm text-ink outline-none focus:border-teal"
                  />
                  <p className="mt-1 text-[11px] text-ink/50">
                    O pedido entrará na fila de "Revisão da Secretaria" e só será concluído após aprovação do auditor.
                  </p>
                </div>
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-sus-900/10">
                <Button
                  type="button"
                  disabled={enviandoInconsistencia}
                  onClick={() => setModalInconsistencia(false)}
                  className="border border-sus-900/15 bg-white text-ink hover:bg-sand"
                >
                  Cancelar
                </Button>
                <Button
                  onClick={submeterJustificativaInconsistencia}
                  disabled={enviandoInconsistencia || justificativaInconsistencia.trim().length < 10}
                  className="bg-amber-600 hover:bg-amber-700 text-white font-bold"
                >
                  {enviandoInconsistencia ? "Submetendo..." : "Enviar Justificativa para a Secretaria"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal 3: Pedido de Ajuste Inicial de Recepção */}
      {modalAjuste && itemAjuste && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/60 p-3 sm:p-5"
          onMouseDown={backdropAjuste.onMouseDown}
          onMouseUp={backdropAjuste.onMouseUp}
          onClick={backdropAjuste.onClick}
        >
          <div
            className="rise max-h-[92vh] w-full max-w-xl overflow-y-auto rounded-3xl bg-white p-6 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-start justify-between border-b border-sus-900/10 pb-3">
              <div>
                <h3 className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                  <AlertTriangle className="h-5 w-5 text-amber-600" />
                  Alterar Exames do Pedido
                </h3>
                <p className="mt-0.5 text-xs text-ink/65">
                  Paciente: <strong>{itemAjuste.paciente_nome}</strong> (Número do Pedido: {itemAjuste.numero_pedido || itemAjuste.codigo_solicitacao || `#${itemAjuste.id}`}) — as alterações são aplicadas na hora e ficam registradas no histórico do pedido.
                </p>
              </div>
              <button
                type="button"
                onClick={backdropAjuste.fecharProtegido}
                className="rounded-xl p-2 text-ink/50 hover:bg-sand transition"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-4 text-xs">
              {erroAjuste && (
                <div className="rounded-xl bg-red-50 p-3 text-xs font-medium text-red-700 border border-red-200">
                  {erroAjuste}
                </div>
              )}
              <div>
                <Label>Motivo / Tipo de Divergência *</Label>
                <Select
                  value={tipoAjuste}
                  onChange={(e) => setTipoAjuste(e.target.value)}
                >
                  <option value="divergencia_pedido">
                    Divergência entre o pedido físico e os procedimentos cadastrados
                  </option>
                  <option value="inclusao_exame">
                    Necessidade de inclusão de exame complementar indicado no pedido
                  </option>
                  <option value="cancelamento_exame">
                    Paciente sem preparo / jejum inadequado ou impossibilidade de coleta
                  </option>
                  <option value="divergencia_dados">
                    Divergência de dados cadastrais (CPF, CNS ou data de nascimento)
                  </option>
                  <option value="outro">Outro motivo clínico / técnico</option>
                </Select>
              </div>

              {/* Alterações concretas que o laboratório está pedindo */}
              <div className="rounded-xl border border-sus-900/10 bg-sand/20 p-3 space-y-3">
                <div>
                  <p className="text-[11px] font-bold uppercase text-sus-900/70">
                    Exames do pedido ({itemAjuste.itens?.length || 0})
                  </p>
                  <p className="text-[11px] text-ink/55 mb-2">
                    Marque os exames que devem ser <strong>removidos</strong>. As alterações são
                    aplicadas ao pedido na hora e ficam registradas no histórico, com o motivo informado abaixo.
                  </p>
                  <div className="space-y-1.5">
                    {(itemAjuste.itens || []).map((it: any) => {
                      const sid = Number(it.sigtap_id);
                      const remover = ajusteRemover.includes(sid);
                      return (
                        <div
                          key={sid}
                          className={`flex items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-xs ${
                            remover
                              ? "border-red-200 bg-red-50 text-red-800"
                              : "border-sus-900/10 bg-white text-sus-950"
                          }`}
                        >
                          <span className={`min-w-0 flex-1 font-medium ${remover ? "line-through" : ""}`}>
                            {(it.codigo || it.procedimento_codigo || "SIGTAP")} ·{" "}
                            {it.descricao || it.procedimento_descricao || "Exame"}
                            {Number(it.quantidade) > 1 ? ` ×${it.quantidade}` : ""}
                          </span>
                          <button
                            type="button"
                            onClick={() => alternarRemocaoAjuste(sid)}
                            className={`shrink-0 rounded-lg px-2 py-1 text-[11px] font-bold transition ${
                              remover
                                ? "bg-white text-red-700 border border-red-300 hover:bg-red-100"
                                : "bg-red-50 text-red-700 border border-red-200 hover:bg-red-100"
                            }`}
                          >
                            {remover ? "Manter no pedido" : "Remover"}
                          </button>
                        </div>
                      );
                    })}
                    {(itemAjuste.itens || []).length === 0 && (
                      <p className="text-[11px] text-ink/50">Este pedido não possui exames cadastrados.</p>
                    )}
                  </div>
                </div>

                <div>
                  <p className="text-[11px] font-bold uppercase text-sus-900/70 mb-1">
                    Incluir exame no pedido
                  </p>
                  <div className="relative">
                    <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink/40 pointer-events-none" />
                    <Input
                      value={buscaSigAjuste}
                      onChange={(e) => setBuscaSigAjuste(e.target.value)}
                      placeholder="Pesquisar exame por nome ou código SIGTAP…"
                      className="!pl-8 !h-9 text-xs"
                    />
                  </div>
                  {resultadosSigAjuste.length > 0 && (
                    <div className="mt-1 max-h-40 overflow-y-auto rounded-lg border border-sus-900/10 bg-white divide-y divide-sus-900/5">
                      {resultadosSigAjuste.map((proc) => (
                        <button
                          type="button"
                          key={proc.id}
                          onClick={() => adicionarExameAjuste(proc)}
                          className="flex w-full items-center justify-between gap-2 px-2.5 py-1.5 text-left text-xs hover:bg-sand/50"
                        >
                          <span className="min-w-0">
                            <span className="block truncate font-medium text-sus-950">
                              {proc.descricao}
                            </span>
                            <span className="block text-[10px] text-ink/50">SIGTAP {proc.codigo}</span>
                          </span>
                          <Plus className="h-3.5 w-3.5 shrink-0 text-teal" />
                        </button>
                      ))}
                    </div>
                  )}

                  {ajusteAdicionar.length > 0 && (
                    <div className="mt-2 space-y-1.5">
                      <p className="text-[10px] font-bold uppercase text-emerald-700">
                        Serão incluídos no pedido
                      </p>
                      {ajusteAdicionar.map((proc) => (
                        <div
                          key={proc.id}
                          className="flex items-center justify-between gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs text-emerald-900"
                        >
                          <span className="min-w-0 flex-1 font-medium">
                            {proc.codigo} · {proc.descricao}
                          </span>
                          <button
                            type="button"
                            onClick={() =>
                              setAjusteAdicionar((atual) => atual.filter((p) => p.id !== proc.id))
                            }
                            className="shrink-0 rounded-lg border border-emerald-300 bg-white px-2 py-1 text-[11px] font-bold hover:bg-emerald-100"
                          >
                            Cancelar
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {(ajusteRemover.length > 0 || ajusteAdicionar.length > 0) && (
                  <p className="rounded-lg bg-white px-2.5 py-1.5 text-[11px] font-semibold text-sus-900 border border-sus-900/10">
                    Resumo da alteração: {ajusteAdicionar.length} inclusão(ões) e{" "}
                    {ajusteRemover.length} remoção(ões). Será aplicada imediatamente e registrada
                    no histórico do pedido (antes/depois + motivo).
                  </p>
                )}
              </div>

              <div>
                <Label>Justificativa Detalhada da Divergência *</Label>
                <textarea
                  rows={4}
                  value={justificativaAjuste}
                  onChange={(e) => setJustificativaAjuste(e.target.value)}
                  placeholder="Descreva de forma clara o que diverge e a alteração necessária (ex.: antibiograma sem crescimento na cultura, amostra insuficiente...)"
                  className="w-full rounded-xl border border-sus-900/15 bg-white p-3 text-sm text-ink outline-none focus:border-teal"
                />
                <p className="mt-1 text-[11px] text-ink/50">
                  O motivo e o antes/depois ficam registrados no histórico do pedido para conferência posterior.
                </p>
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-sus-900/10">
                <Button
                  type="button"
                  onClick={() => setModalAjuste(false)}
                  className="border border-sus-900/15 bg-white text-ink hover:bg-sand"
                >
                  Cancelar
                </Button>
                <Button onClick={submeterAjuste} disabled={enviandoAjuste}>
                  {enviandoAjuste ? "Aplicando alterações..." : "Aplicar Alterações ao Pedido"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal 4: Cancelar Atendimento (Falta, Erro de Digitação, Desistência) */}
      {modalCancelar && itemCancelar && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/60 p-3 sm:p-5"
          onMouseDown={backdropCancelar.onMouseDown}
          onMouseUp={backdropCancelar.onMouseUp}
          onClick={backdropCancelar.onClick}
        >
          <div
            className="rise max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-3xl bg-white p-6 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-start justify-between border-b border-sus-900/10 pb-3">
              <div>
                <h3 className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                  <UserX className="h-5 w-5 text-red-600" />
                  {cancelamentoRealizadoAtual
                    ? "Cancelamento Administrativo de Pedido Realizado"
                    : "Cancelar Atendimento Laboratorial"}
                </h3>
                <p className="mt-0.5 text-xs text-ink/65">
                  Paciente: <strong>{itemCancelar.paciente_nome}</strong> · Número do Pedido: {itemCancelar.numero_pedido || itemCancelar.codigo_solicitacao || `#${itemCancelar.id}`}
                </p>
              </div>
              <button
                type="button"
                onClick={backdropCancelar.fecharProtegido}
                className="rounded-xl p-2 text-ink/50 hover:bg-sand transition"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-4 text-xs">
              <div>
                <Label>Motivo do Cancelamento *</Label>
                <Select
                  value={motivoCancelar}
                  onChange={(e) => setMotivoCancelar(e.target.value)}
                >
                  {cancelamentoRealizadoAtual && (
                    <option value="cancelamento_administrativo">
                      Cancelamento administrativo (pedido realizado por engano)
                    </option>
                  )}
                  <option value="paciente_faltou">
                    Paciente Faltou (Não compareceu para a coleta)
                  </option>
                  <option value="erro_digitacao">
                    Erro de Digitação / Agendamento incorreto
                  </option>
                  <option value="desistencia">
                    Desistência do Paciente
                  </option>
                  <option value="outro">
                    Outro motivo administrativo ou clínico
                  </option>
                </Select>
              </div>

              <div>
                <Label>
                  {cancelamentoRealizadoAtual
                    ? "Justificativa do cancelamento administrativo *"
                    : "Observações Adicionais (Opcional)"}
                </Label>
                <textarea
                  rows={3}
                  value={observacaoCancelar}
                  onChange={(e) => setObservacaoCancelar(e.target.value)}
                  placeholder={
                    cancelamentoRealizadoAtual
                      ? "Descreva o motivo (mínimo 10 caracteres). Ex.: pedido recepcionado/laudo anexado por engano; exame não foi realizado..."
                      : "Informe detalhes adicionais sobre o motivo do cancelamento se necessário..."
                  }
                  className="w-full rounded-xl border border-sus-900/15 bg-white p-3 text-xs text-ink outline-none focus:border-red-500"
                />
              </div>

              {cancelamentoRealizadoAtual ? (
                <div className="p-3 bg-red-50 border border-red-300 rounded-xl text-[11px] text-red-900 space-y-1">
                  <p className="font-bold">
                    ⚠️ Atenção: este pedido está marcado como REALIZADO e já possui laudo/resultado.
                  </p>
                  <p>
                    Esta ação é exclusiva de administradores e só deve ser usada quando houver
                    certeza de que o exame não foi realizado ou que o laudo foi anexado por engano.
                    O laudo será desvinculado do prontuário, o pedido sairá do faturamento e o
                    cancelamento ficará registrado na auditoria.
                  </p>
                </div>
              ) : (
                <div className="p-3 bg-red-50 border border-red-200 rounded-xl text-[11px] text-red-800">
                  ⚠️ O cancelamento remove o agendamento da fila de coleta e impede que este atendimento seja apurado no faturamento final do laboratório.
                </div>
              )}

              {erroCancelar && (
                <div className="p-3 bg-red-100 border border-red-300 rounded-xl text-[11px] font-semibold text-red-900">
                  {erroCancelar}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-sus-900/10">
                <Button
                  type="button"
                  disabled={enviandoCancelar}
                  onClick={() => setModalCancelar(false)}
                  className="border border-sus-900/15 bg-white text-ink hover:bg-sand"
                >
                  Voltar
                </Button>
                <Button
                  onClick={submeterCancelar}
                  disabled={
                    enviandoCancelar ||
                    (cancelamentoRealizadoAtual &&
                      observacaoCancelar.trim().length < 10)
                  }
                  className="bg-red-600 hover:bg-red-700 text-white font-bold"
                >
                  {enviandoCancelar
                    ? "Cancelando..."
                    : cancelamentoRealizadoAtual
                    ? "Confirmar Cancelamento Administrativo"
                    : "Confirmar Cancelamento"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal 5: Remoção de Exame com Justificativa Técnica pelo Laboratório */}
      {modalRemoverExame && itemRemoverMestre && exameParaRemover && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/60 p-3 sm:p-5"
          onMouseDown={backdropRemoverExame.onMouseDown}
          onMouseUp={backdropRemoverExame.onMouseUp}
          onClick={backdropRemoverExame.onClick}
        >
          <div
            className="rise max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-3xl bg-white p-6 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-start justify-between border-b border-sus-900/10 pb-3">
              <div>
                <h3 className="font-display text-base font-bold text-sus-950 flex items-center gap-2">
                  <Trash2 className="h-5 w-5 text-red-600" />
                  Remover Exame do Pedido
                </h3>
                <p className="mt-0.5 text-xs text-ink/65">
                  Paciente: <strong>{itemRemoverMestre.paciente_nome}</strong> (Número do Pedido: {itemRemoverMestre.numero_pedido || itemRemoverMestre.codigo_solicitacao || `#${itemRemoverMestre.id}`})
                </p>
              </div>
              <button
                type="button"
                onClick={backdropRemoverExame.fecharProtegido}
                className="rounded-xl p-2 text-ink/50 hover:bg-sand transition"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-4 text-xs">
              {erroRemocao && (
                <div className="rounded-xl bg-red-50 p-3 text-xs font-medium text-red-700 border border-red-200">
                  {erroRemocao}
                </div>
              )}
              <div className="p-3 bg-sand/40 border border-sus-900/10 rounded-xl">
                <span className="text-[10px] uppercase font-bold text-sus-900/70 block">Exame a ser removido:</span>
                <span className="font-mono text-xs font-bold text-teal mr-2">
                  {exameParaRemover.codigo || exameParaRemover.procedimento_codigo}
                </span>
                <span className="font-semibold text-sus-950">
                  {exameParaRemover.descricao || exameParaRemover.procedimento_descricao}
                </span>
              </div>

              <div>
                <Label>Motivo Técnico da Não Realização *</Label>
                <Select
                  value={motivoRemocaoPredefinido}
                  onChange={(e) => setMotivoRemocaoPredefinido(e.target.value)}
                >
                  <option value="Paciente não trouxe material biológico (urina/fezes)">
                    Paciente não trouxe material biológico (urina/fezes)
                  </option>
                  <option value="Amostra insuficiente ou inviável para coleta no momento">
                    Amostra insuficiente ou inviável para coleta no momento
                  </option>
                  <option value="Paciente recusou realizar este procedimento específico">
                    Paciente recusou realizar este procedimento específico
                  </option>
                  <option value="Contraindicação clínica momentânea / Jejum inadequado">
                    Contraindicação clínica momentânea / Jejum inadequado
                  </option>
                  <option value="Exame já realizado recentemente em outro serviço">
                    Exame já realizado recentemente em outro serviço
                  </option>
                  <option value="Outro motivo técnico">
                    Outro motivo técnico ou laboratorial
                  </option>
                </Select>
              </div>

              <div>
                <Label>Detalhamento da Justificativa Técnica (Opcional se motivo padrão for suficiente)</Label>
                <textarea
                  rows={3}
                  value={detalhesRemocao}
                  onChange={(e) => setDetalhesRemocao(e.target.value)}
                  placeholder="Ex: Paciente informou que não conseguiu colher a urina da manhã em casa e optou por realizar apenas o exame de sangue..."
                  className="w-full rounded-xl border border-sus-900/15 bg-white p-3 text-xs text-ink outline-none focus:border-red-500"
                />
                <p className="mt-1 text-[11px] text-ink/50">
                  A remoção do exame é registrada em auditoria e impede que o leitor OCR aponte divergência de exame faltante e impede cobrança no faturamento.
                </p>
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-sus-900/10">
                <Button
                  type="button"
                  disabled={enviandoRemocaoExame}
                  onClick={() => setModalRemoverExame(false)}
                  className="border border-sus-900/15 bg-white text-ink hover:bg-sand"
                >
                  Cancelar
                </Button>
                <Button
                  onClick={submeterRemocaoExame}
                  disabled={enviandoRemocaoExame}
                  className="bg-red-600 hover:bg-red-700 text-white font-bold"
                >
                  {enviandoRemocaoExame ? "Removendo..." : "Confirmar Remoção do Exame"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {itemRel && (
        <RelLabModal
          solicitacaoId={itemRel.id}
          onClose={() => setItemRel(null)}
          onSaved={() => carregar()}
        />
      )}

      {modalLeituraQR && (
        <ModalLeituraRapidaQR
          onClose={() => setModalLeituraQR(false)}
          onRecepcaoSucesso={() => carregar()}
        />
      )}
    </div>
  );
}
