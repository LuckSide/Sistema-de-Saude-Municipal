import type { ReactNode } from "react";

import {
  conflitoAgendaDeErro,
  mensagemErroApi,
  type ConflitoAgendaViagem,
} from "../services/api";

export type ConfirmarFn = (opcoes: {
  titulo: string;
  descricao?: ReactNode;
  textoConfirmar?: string;
  textoCancelar?: string;
  variante?: "danger" | "warning" | "primary";
}) => Promise<boolean>;

export type ResultadoSalvarViagem<T> =
  | { ok: true; valor: T; dobrada: boolean }
  | { ok: false; engano: boolean; mensagem: string };

function descreverConflito(c: ConflitoAgendaViagem): ReactNode {
  const itens: string[] = [];
  const descrever = (v: NonNullable<ConflitoAgendaViagem["veiculo"]>) => {
    const janela =
      v.hora_saida || v.hora_retorno
        ? ` (${v.hora_saida || "s/ horário"} → ${v.hora_retorno || "s/ retorno"})`
        : "";
    return `${v.destino || "viagem sem destino"}${janela}`;
  };
  if (c.veiculo) itens.push(`Veículo já está na viagem para ${descrever(c.veiculo)}.`);
  if (c.motorista) itens.push(`Motorista já está na viagem para ${descrever(c.motorista)}.`);
  return (
    <div className="space-y-1.5">
      {itens.map((t) => (
        <p key={t}>{t}</p>
      ))}
      <p className="font-semibold text-sus-950">
        Foi um engano (cancelar) ou é uma viagem dobrada — o motorista volta e sai de novo
        no mesmo dia?
      </p>
      <p className="text-ink/55">
        Confirmando como dobrada, as duas viagens saem juntas na mesma Ordem de Circulação
        (blocos 1 e 2).
      </p>
    </div>
  );
}

/**
 * Salva a viagem e, se houver conflito de motorista/veículo no mesmo horário,
 * pergunta ao operador: engano (aborta) ou viagem dobrada (repete a chamada
 * com `confirmar_sobreposicao`).
 */
export async function salvarViagemComConfirmacao<T>(
  confirmar: ConfirmarFn,
  acao: (extra?: { confirmar_sobreposicao: boolean }) => Promise<T>,
  mensagemPadrao = "Falha ao salvar a viagem.",
): Promise<ResultadoSalvarViagem<T>> {
  try {
    return { ok: true, valor: await acao(), dobrada: false };
  } catch (erro) {
    const conflito = conflitoAgendaDeErro(erro);
    if (!conflito) {
      return { ok: false, engano: false, mensagem: mensagemErroApi(erro, mensagemPadrao) };
    }
    const dobrada = await confirmar({
      titulo: "Já existe viagem neste horário",
      descricao: descreverConflito(conflito),
      textoConfirmar: "É viagem dobrada",
      textoCancelar: "Foi engano",
      variante: "warning",
    });
    if (!dobrada) {
      return { ok: false, engano: true, mensagem: "" };
    }
    try {
      return {
        ok: true,
        valor: await acao({ confirmar_sobreposicao: true }),
        dobrada: true,
      };
    } catch (erro2) {
      return { ok: false, engano: false, mensagem: mensagemErroApi(erro2, mensagemPadrao) };
    }
  }
}
