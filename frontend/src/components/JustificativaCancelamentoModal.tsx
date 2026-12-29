import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2 } from "lucide-react";
import Modal from "./ui/Modal";
import { Button, Label } from "./ui/primitives";

export const MOTIVOS_CANCELAMENTO = [
  "Faltou",
  "Desistência",
  "Erro de digitação",
  "Exame/consulta já realizado",
  "Pedido duplicado",
  "Outros",
] as const;

export type MotivoCancelamento = (typeof MOTIVOS_CANCELAMENTO)[number];

export interface JustificativaCancelamentoValor {
  motivo: MotivoCancelamento;
  observacao: string;
}

/** Texto único para APIs que recebem apenas `motivo`. */
export function comporJustificativaCancelamento({
  motivo,
  observacao,
}: JustificativaCancelamentoValor): string {
  // Os endpoints de cancelamento aceitam no máximo 500 caracteres no motivo;
  // a observação do modal pode ter 500 sozinha, e o prefixo estouraria o
  // limite (422) ao cancelar qualquer pedido, inclusive em lote.
  const texto = observacao ? `${motivo} — ${observacao}` : motivo;
  return texto.length > 500 ? texto.slice(0, 500) : texto;
}

export interface JustificativaCancelamentoModalProps {
  aberto: boolean;
  onClose: () => void;
  onConfirm: (valor: JustificativaCancelamentoValor) => void | Promise<void>;
  /** Título contextual, ex.: "Cancelar pedido" ou "Remover pedido". */
  titulo?: string;
  pacienteNome?: string;
  /** Identificação complementar do pedido (protocolo, exame, destino...). */
  identificacao?: string;
  textoConfirmar?: string;
  processando?: boolean;
  /** Texto de alerta exibido no topo (ex.: cancelamento administrativo sensível). */
  aviso?: string;
  /** Exige observação complementar em qualquer motivo. */
  exigirObservacao?: boolean;
  /** Quantidade mínima de caracteres na observação (quando exigida). */
  minObservacao?: number;
}

/**
 * Modal reutilizável de justificativa obrigatória para cancelamento/remoção
 * de pedidos em qualquer fila (TFD, laboratório/sangue e viagens).
 *
 * Regras:
 * - A opção rápida é obrigatória.
 * - A observação complementar é obrigatória apenas em "Outros".
 * - Fechar por clique direto fora/ESC quando houver conteúdo pede confirmação
 *   de descarte (via useBackdropClose dentro do componente Modal).
 */
export default function JustificativaCancelamentoModal({
  aberto,
  onClose,
  onConfirm,
  titulo = "Cancelar pedido",
  pacienteNome,
  identificacao,
  textoConfirmar = "Confirmar cancelamento",
  processando = false,
  aviso,
  exigirObservacao = false,
  minObservacao = 0,
}: JustificativaCancelamentoModalProps) {
  const [motivo, setMotivo] = useState<MotivoCancelamento | "">("");
  const [observacao, setObservacao] = useState("");

  useEffect(() => {
    if (!aberto) return;
    setMotivo("");
    setObservacao("");
  }, [aberto]);

  const exigeObservacao = motivo === "Outros" || exigirObservacao;
  const minimo = Math.max(1, minObservacao);
  const preenchido = Boolean(motivo) || observacao.trim().length > 0;
  const podeConfirmar =
    Boolean(motivo) &&
    (!exigeObservacao || observacao.trim().length >= minimo) &&
    !processando;

  const descricao = useMemo(() => {
    const partes: string[] = [];
    if (pacienteNome) partes.push(pacienteNome);
    if (identificacao) partes.push(identificacao);
    return partes.join(" · ");
  }, [pacienteNome, identificacao]);

  async function confirmar() {
    if (!podeConfirmar || !motivo) return;
    await onConfirm({ motivo, observacao: observacao.trim() });
  }

  return (
    <Modal
      aberto={aberto}
      onClose={onClose}
      titulo={titulo}
      descricao={descricao || undefined}
      isDirty={preenchido}
      mensagemDirty="Há uma justificativa preenchida que ainda não foi confirmada. Deseja realmente descartar e fechar?"
      tamanho="lg"
    >
      <div className="space-y-4">
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-3 text-xs text-amber-900">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
          <p>
            {aviso ??
              "Informe o motivo do cancelamento/remoção. O registro ficará auditado com responsável, data/hora e justificativa."}
          </p>
        </div>

        <div>
          <Label className="mb-2 block text-xs font-bold text-sus-950">
            Motivo <span className="text-red-600">*</span>
          </Label>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {MOTIVOS_CANCELAMENTO.map((opcao) => {
              const selecionado = motivo === opcao;
              return (
                <button
                  key={opcao}
                  type="button"
                  aria-pressed={selecionado}
                  onClick={() => setMotivo(opcao)}
                  className={`flex items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 text-left text-xs font-semibold transition ${
                    selecionado
                      ? "border-teal bg-teal/10 text-teal shadow-xs"
                      : "border-sus-900/15 bg-white text-sus-900 hover:border-teal/40 hover:bg-sand/50"
                  }`}
                >
                  <span>{opcao}</span>
                  {selecionado && <CheckCircle2 className="h-4 w-4 shrink-0" />}
                </button>
              );
            })}
          </div>
        </div>

        <div>
          <Label className="mb-1.5 block text-xs font-bold text-sus-950">
            Observação complementar{" "}
            {exigeObservacao ? (
              <span className="text-red-600">*</span>
            ) : (
              <span className="font-normal text-ink/50">(opcional)</span>
            )}
          </Label>
          <textarea
            rows={3}
            value={observacao}
            onChange={(e) => setObservacao(e.target.value)}
            maxLength={500}
            placeholder={
              exigeObservacao
                ? `Descreva o motivo do cancelamento (obrigatório${minimo > 1 ? `, mínimo ${minimo} caracteres` : ""})…`
                : "Detalhes adicionais (opcional)…"
            }
            className="w-full rounded-xl border border-sus-900/15 bg-white px-3 py-2.5 text-sm text-sus-950 outline-none transition focus:border-teal focus:ring-2 focus:ring-teal/20"
          />
          {exigeObservacao && observacao.trim().length < minimo && (
            <p className="mt-1 text-[11px] font-medium text-amber-700">
              {exigirObservacao
                ? `A observação é obrigatória${minimo > 1 ? ` (mínimo ${minimo} caracteres)` : ""}.`
                : "A observação é obrigatória quando o motivo é \"Outros\"."}
            </p>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-sus-900/10 pt-4">
          <Button
            type="button"
            variant="outline"
            onClick={onClose}
            disabled={processando}
            className="h-10 px-4 text-xs"
          >
            Voltar
          </Button>
          <Button
            type="button"
            variant="danger"
            onClick={confirmar}
            disabled={!podeConfirmar}
            className="h-10 px-4 text-xs font-bold"
          >
            {processando ? "Processando…" : textoConfirmar}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
