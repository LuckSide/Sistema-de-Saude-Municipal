import { useCidadeDinamica, nomeCidade } from "../hooks/useCidade";

export interface ItemRelatorioFormal {
  codigo_procedimento: string;
  descricao_procedimento: string;
  quantidade: number;
  valor_unitario_sigtap: number;
  valor_unitario_contrato: number;
  valor_total_contrato: number;
  origem_preco?: string;
}

interface Props {
  titulo?: string;
  competencia: string;
  laboratorioId?: number | null;
  laboratorioNome: string;
  cnes?: string | null;
  numeroContrato?: string | null;
  responsavelTecnico?: string | null;
  itens: ItemRelatorioFormal[];
  totalProcedimentos: number;
  valorTotalSigtap: number;
  valorTotalContrato: number;
}

function fmtBRL(v: number): string {
  return (Number(v) || 0).toLocaleString("pt-BR", {
    style: "currency",
    currency: "BRL",
  });
}

function fmtCompetenciaCompacta(comp: string): string {
  return (comp || "").replace(/\D/g, "") || comp;
}

export default function RelatorioLaboratorioFormalPrint({
  titulo = "Relatório de recepções realizadas",
  competencia,
  laboratorioId,
  laboratorioNome,
  cnes,
  numeroContrato,
  responsavelTecnico,
  itens,
  totalProcedimentos,
  valorTotalSigtap,
  valorTotalContrato,
}: Props) {
  const settings = useCidadeDinamica();
  const cidade = nomeCidade(settings);
  const uf = settings.uf || "MG";
  const agora = new Date();
  const dataImp = agora.toLocaleDateString("pt-BR");
  const horaImp = agora.toLocaleTimeString("pt-BR");

  return (
    <div className="hidden print:block bg-white text-black font-sans text-[10px] leading-snug">
      {/* Cabeçalho institucional centralizado */}
      <div className="text-center space-y-1 mb-3">
        <p className="text-[13px] font-bold">Prefeitura Municipal de {cidade}</p>
        <p className="text-[12px] font-bold">SUS - Secretaria Municipal de Saúde</p>
        <p className="text-[12px] font-bold">{titulo}</p>
      </div>

      {/* Metadados do prestador e competência */}
      <div className="grid grid-cols-2 gap-x-6 gap-y-0.5 mb-2 text-[10px]">
        <p>
          <span className="font-bold">Competência:</span> {fmtCompetenciaCompacta(competencia)}
        </p>
        <p>
          <span className="font-bold">Contrato:</span> {numeroContrato || "Geral"}
        </p>
        <p>
          <span className="font-bold">Prestador:</span>{" "}
          {laboratorioId ? `${laboratorioId} - ${laboratorioNome}` : laboratorioNome}
        </p>
        <p>
          <span className="font-bold">CNES:</span> {cnes || "—"}
          {responsavelTecnico ? ` · Resp.: ${responsavelTecnico}` : ""}
        </p>
        <p className="col-span-2">
          <span className="font-bold">Município Prest.:</span> {cidade.toUpperCase()} - {uf}
        </p>
      </div>

      {/* Tabela formal de procedimentos */}
      <table className="w-full border-collapse text-[10px]">
        <thead>
          <tr className="border-b border-black font-bold">
            <th className="py-1 text-left">Procedimento</th>
            <th className="py-1 text-right w-14">Qtde.</th>
            <th className="py-1 text-right w-20">Vlr. SUS</th>
            <th className="py-1 text-right w-24">Vlr. Contrato</th>
            <th className="py-1 text-right w-24">Total</th>
          </tr>
        </thead>
        <tbody>
          {itens.map((it, idx) => {
            const temContratoDiferente =
              it.origem_preco === "contrato_custom" ||
              it.origem_preco === "contrato_customizado" ||
              it.origem_preco === "combinado_local" ||
              (it.valor_unitario_contrato > 0 &&
                Math.abs(it.valor_unitario_contrato - it.valor_unitario_sigtap) > 0.001);
            return (
              <tr key={`${it.codigo_procedimento}-${idx}`}>
                <td className="py-0.5 pr-2">
                  {it.codigo_procedimento} - {it.descricao_procedimento}
                </td>
                <td className="py-0.5 text-right tabular-nums">
                  {it.quantidade.toLocaleString("pt-BR")}
                </td>
                <td className="py-0.5 text-right tabular-nums">
                  {fmtBRL(it.valor_unitario_sigtap)}
                </td>
                <td className="py-0.5 text-right tabular-nums">
                  {temContratoDiferente ? fmtBRL(it.valor_unitario_contrato) : "-"}
                </td>
                <td className="py-0.5 text-right tabular-nums">
                  {fmtBRL(it.valor_total_contrato)}
                </td>
              </tr>
            );
          })}
          {itens.length === 0 && (
            <tr>
              <td colSpan={5} className="py-4 text-center">
                Nenhum procedimento apurado nesta competência.
              </td>
            </tr>
          )}
        </tbody>
        <tfoot>
          <tr className="border-t border-b-2 border-black font-bold">
            <td className="py-1.5 text-right pr-4" colSpan={2}>
              Total de procedimentos: {totalProcedimentos.toLocaleString("pt-BR")}
            </td>
            <td className="py-1.5 text-right tabular-nums">
              {fmtBRL(valorTotalSigtap)}
            </td>
            <td className="py-1.5 text-right pr-2">Total financeiro:</td>
            <td className="py-1.5 text-right tabular-nums">
              {fmtBRL(valorTotalContrato)}
            </td>
          </tr>
        </tfoot>
      </table>

      {/* Rodapé formal */}
      <div className="mt-4 pt-1.5 border-t border-black flex items-start justify-between text-[9px]">
        <p>Obs: Informações gerenciais confidenciais.</p>
        <div className="text-right leading-tight">
          <p>Data de impressão: {dataImp}</p>
          <p>Hora de impressão: {horaImp}</p>
        </div>
      </div>
    </div>
  );
}
