import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { FileText, Printer, X } from "lucide-react";
import { labObterComprovante, labObterComprovanteFilaPsf, tfdObterComprovante, tfdObterComprovantePorPedido, type ComprovanteExame } from "../services/api";
import { Button } from "./ui/primitives";
import BotaoWhatsApp from "./BotaoWhatsApp";
import { useBackdropClose } from "../hooks/useBackdropClose";
import { printDocumentIsolated } from "../utils/printDocument";
import ComprovanteExameDocumento from "./ComprovanteExameDocumento";

interface ComprovanteExameModalProps {
  solicitacaoId?: number | null;
  filaPsfId?: number | null;
  exameId?: number | null;
  numeroPedido?: string | null;
  comprovanteInicial?: ComprovanteExame | null;
  onClose: () => void;
}

export default function ComprovanteExameModal({
  solicitacaoId,
  filaPsfId,
  exameId,
  numeroPedido,
  comprovanteInicial,
  onClose,
}: ComprovanteExameModalProps) {
  const [comprovante, setComprovante] = useState<ComprovanteExame | null>(comprovanteInicial || null);
  const [loading, setLoading] = useState<boolean>(
    !comprovanteInicial && Boolean(solicitacaoId || filaPsfId || exameId || numeroPedido)
  );
  const [erro, setErro] = useState<string>("");

  useEffect(() => {
    if (comprovanteInicial) {
      setComprovante(comprovanteInicial);
      setLoading(false);
      return;
    }
    if (!solicitacaoId && !filaPsfId && !exameId && !numeroPedido) return;

    setLoading(true);
    setErro("");

    const prom = filaPsfId
      ? labObterComprovanteFilaPsf(filaPsfId)
      : exameId
      ? tfdObterComprovante(exameId)
      : numeroPedido
      ? tfdObterComprovantePorPedido(numeroPedido)
      : labObterComprovante(solicitacaoId!);

    prom
      .then((data) => {
        setComprovante(data);
      })
      .catch((err) => {
        setErro(err?.response?.data?.detail || "Falha ao carregar o comprovante.");
      })
      .finally(() => {
        setLoading(false);
      });
  }, [solicitacaoId, filaPsfId, exameId, numeroPedido, comprovanteInicial]);

  const statusNorm = (comprovante?.status || "").trim().toLowerCase();
  const isCancelado = Boolean(
    comprovante &&
      (comprovante.tipo_comprovante === "cancelado" ||
        ["cancelado", "cancelada", "desistiu", "recusado"].includes(statusNorm))
  );
  const isRealizado = Boolean(
    comprovante &&
      !isCancelado &&
      (comprovante.tipo_comprovante === "realizado" ||
        ["realizado", "realizada", "coletado", "concluido", "concluida", "compareceu"].includes(statusNorm))
  );
  const isSolicitacao = Boolean(comprovante?.origem_modulo === "solicitacao");
  const isInclusaoFila = Boolean(
    comprovante &&
      !isCancelado &&
      !isRealizado &&
      (comprovante.tipo_comprovante === "inclusao_fila" ||
        (!comprovante.data_agendada &&
          ["na_fila", "aguardando", "pendente", "fila"].includes(statusNorm)))
  );

  const codigoDocumento = (
    comprovante?.numero_pedido ||
    comprovante?.codigo_solicitacao ||
    comprovante?.protocolo ||
    comprovante?.codigo_curto ||
    (comprovante?.id ? `Solicitacao-${comprovante.id}` : "")
  ).trim();

  // Garante que ao salvar como PDF (botão Imprimir ou Ctrl+P) o nome padrão seja o número da solicitação/pedido
  useEffect(() => {
    if (!codigoDocumento) return;
    const tituloAnterior = document.title;
    document.title = codigoDocumento;
    return () => {
      document.title = tituloAnterior;
    };
  }, [codigoDocumento]);

  const imprimir = () => {
    const tituloAnterior = document.title;
    if (codigoDocumento) {
      document.title = codigoDocumento;
    }
    const restaurarAposImpressao = () => {
      // Enquanto o modal permanecer aberto, mantém o código do documento para Ctrl+P; ao fechar o useEffect restaura
      window.removeEventListener("afterprint", restaurarAposImpressao);
      if (!codigoDocumento) {
        document.title = tituloAnterior;
      }
    };
    window.addEventListener("afterprint", restaurarAposImpressao);

    // Imprime somente o comprovante em um documento isolado. O window.print()
    // direto imprimia a aplicação inteira (menus, overlays e animações), o que
    // gerava um spool enorme e fazia a impressora ficar recebendo dados sem
    // concluir os comprovantes.
    const alvo = document.getElementById("area-comprovante-print");
    const isolado = printDocumentIsolated(alvo, {
      title: codigoDocumento || undefined,
    });
    if (!isolado) {
      window.print();
    }
  };

  const backdrop = useBackdropClose(onClose);

  const tituloModal = isCancelado
    ? isSolicitacao
      ? "Comprovante de Solicitação Cancelada"
      : "Comprovante de Exame Cancelado"
    : isSolicitacao
    ? isInclusaoFila
      ? "Comprovante de Solicitação na Fila"
      : "Comprovante de Solicitação"
    : isInclusaoFila
    ? "Comprovante de Inclusão na Fila"
    : "Comprovante de Agendamento de Exames";

  const modalContent = (
    <div
      id="comprovante-print-portal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/70 p-3 sm:p-5 print:p-0 print:bg-white print:static print:z-auto"
      {...backdrop}
    >
      {/* Estilo exclusivo para impressão A4 sem cabeçalho/rodapé do navegador e sem páginas em branco */}
      <style>{`
        @page {
          size: A4 portrait;
          margin: 0;
        }
        @media print {
          html, body {
            width: 210mm !important;
            height: auto !important;
            min-height: 0 !important;
            margin: 0 !important;
            padding: 0 !important;
            background: #fff !important;
            -webkit-print-color-adjust: exact !important;
            print-color-adjust: exact !important;
          }
          body > *:not(#comprovante-print-portal) {
            display: none !important;
          }
          #comprovante-print-portal {
            position: static !important;
            inset: auto !important;
            display: block !important;
            width: 100% !important;
            height: auto !important;
            margin: 0 !important;
            padding: 0 !important;
            background: #fff !important;
          }
          #area-comprovante-print {
            position: static !important;
            width: 100% !important;
            max-width: 100% !important;
            max-height: none !important;
            overflow: visible !important;
            margin: 0 !important;
            padding: 8mm 10mm !important;
            border-radius: 0 !important;
            box-shadow: none !important;
            border: none !important;
            font-size: 11px !important;
            line-height: 1.25 !important;
            /* Não usar "break-inside: avoid" no documento inteiro: se passar
               de uma folha o navegador gera páginas extras/em branco. */
            page-break-inside: auto !important;
            break-inside: auto !important;
          }
          .no-print {
            display: none !important;
          }
        }
      `}</style>

      <div
        id="area-comprovante-print"
        className="relative max-h-[95vh] w-full max-w-3xl overflow-y-auto rounded-3xl bg-white p-6 sm:p-8 shadow-2xl print:max-h-none print:max-w-none print:rounded-none print:shadow-none"
      >
        {/* Barra superior de ações (não impressa) */}
        <div className="no-print mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-sus-900/10 pb-3">
          <div className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-teal/10 text-teal">
              <FileText className="h-5 w-5" />
            </span>
            <span className="font-display text-base font-bold text-sus-950">{tituloModal}</span>
          </div>
          <div className="flex items-center gap-2">
            {!filaPsfId && !isCancelado && (exameId || (comprovante && comprovante.id)) && (
              <BotaoWhatsApp
                exameId={exameId || (comprovante ? comprovante.id : 0)}
                exame={comprovante}
                tipo={comprovante?.data_agendada ? "agendamento" : "entrada_fila"}
                variante="compacto"
              />
            )}
            <Button
              type="button"
              onClick={imprimir}
              className="flex items-center gap-1.5 border border-teal bg-white text-teal hover:bg-teal/10 !h-9 !py-1 text-xs"
              disabled={loading || !comprovante}
            >
              <Printer className="h-4 w-4" /> Imprimir / Salvar PDF
            </Button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl p-2 text-ink/50 hover:bg-sand transition"
              title="Fechar"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {loading && (
          <div className="py-12 text-center text-ink/60">
            <div className="inline-block h-8 w-8 animate-spin rounded-full border-4 border-teal border-t-transparent mb-3" />
            <p className="text-sm font-medium">Carregando dados do comprovante...</p>
          </div>
        )}

        {erro && (
          <div className="my-6 rounded-2xl bg-red-50 p-4 text-center text-sm text-red-700">
            <p className="font-semibold">{erro}</p>
            <Button onClick={onClose} className="mt-3 !h-9 text-xs">
              Fechar
            </Button>
          </div>
        )}

        {comprovante && !loading && (
          <ComprovanteExameDocumento
            comprovante={comprovante}
            codigoDocumento={codigoDocumento}
          />
        )}
      </div>
    </div>
  );

  if (typeof document === "undefined") {
    return modalContent;
  }
  return createPortal(modalContent, document.body);
}
