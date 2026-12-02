import { useMemo } from "react";
import BuscaMultipla, { type ItemBuscaMultipla } from "./BuscaMultipla";
import type { Medico } from "../services/api";

function textoBusca(m: Medico): string {
  return [
    m.nome,
    m.crm,
    m.conselho_tipo,
    m.conselho_uf,
    m.especialidade,
    m.especialidades,
    m.cbo_codigo,
    m.cbo_descricao,
    m.cpf,
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function itemDe(m: Medico): ItemBuscaMultipla {
  return {
    id: m.id,
    titulo: m.nome,
    subtitulo:
      [m.crm ? `CRM ${m.crm}` : "", m.especialidade || m.cbo_descricao]
        .filter(Boolean)
        .join(" · ") || "Sem CRM/especialidade informados",
    subtituloChip: m.crm ? `CRM ${m.crm}` : "",
    busca: textoBusca(m),
  };
}

/**
 * Seleção múltipla de médicos com busca digitável em tempo real
 * (nome, CRM, especialidade, CBO e CPF), sem rolar uma lista longa.
 *
 * `fixos` são ids sempre selecionados e não removíveis (ex.: médico padrão
 * da unidade); aparecem como chips travados e não alternam na lista.
 */
export default function BuscaMultiplaMedicos({
  medicos,
  selecionados,
  onChange,
  disabled = false,
  placeholder = "Buscar profissional por nome, CRM/conselho ou especialidade…",
  contagemLabel = "profissional(is) autorizado(s)",
  fixos = [],
}: {
  medicos: Medico[];
  selecionados: number[];
  onChange: (ids: number[]) => void;
  disabled?: boolean;
  placeholder?: string;
  contagemLabel?: string;
  fixos?: number[];
}) {
  const itens = useMemo(() => medicos.map(itemDe), [medicos]);
  const ativos = useMemo(
    () => medicos.filter((m) => m.ativo).map(itemDe),
    [medicos]
  );

  return (
    <BuscaMultipla
      itens={itens}
      disponiveis={ativos}
      selecionados={selecionados}
      onChange={onChange}
      disabled={disabled}
      placeholder={placeholder}
      contagemLabel={contagemLabel}
      fixos={fixos}
      vazioTexto="Nenhum profissional encontrado"
      dicaBusca="A busca considera nome, CRM e especialidade."
      fixoTitulo="Profissional padrão da unidade (não removível)"
    />
  );
}
