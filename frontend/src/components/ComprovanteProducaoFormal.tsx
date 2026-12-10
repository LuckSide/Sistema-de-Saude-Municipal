import type { CSSProperties } from "react";
import { FileText, Printer, X } from "lucide-react";
import Modal from "./ui/Modal";
import { Button } from "./ui/primitives";
import { useCidadeDinamica, nomeCidade } from "../hooks/useCidade";
import { printDocumentIsolated } from "../utils/printDocument";
import type {
  ProducaoComprovanteItem,
  ProducaoComprovanteProfissional,
} from "../services/api";

interface Props {
  dados: ProducaoComprovanteProfissional;
  onClose: () => void;
}

/** Divide um valor em apenas dígitos. */
function apenasDigitos(valor?: string | null): string {
  return (valor || "").replace(/\D/g, "");
}

/** Formata CNS (15) e CPF (11) quando o tamanho bate; senão devolve o valor original. */
function fmtDocumento(valor?: string | null): string {
  const digitos = apenasDigitos(valor);
  if (digitos.length === 15) {
    return digitos.replace(/(\d{3})(\d{4})(\d{4})(\d{4})/, "$1 $2 $3 $4");
  }
  if (digitos.length === 11) {
    return digitos.replace(/(\d{3})(\d{3})(\d{3})(\d{2})/, "$1.$2.$3-$4");
  }
  return (valor || "").trim() || "—";
}

/** Data ISO (YYYY-MM-DD ou datetime) em dd/mm/aaaa. */
function fmtDataBR(valor?: string | null): string {
  const s = (valor || "").trim();
  if (!s) return "—";
  const match = s.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (match) return `${match[3]}/${match[2]}/${match[1]}`;
  return s;
}

/** Data do atendimento + hora do atendimento em dd/mm/aaaa hh:mm. */
function fmtDataHora(data?: string | null, hora?: string | null): string {
  const dataStr = (data || "").trim();
  const dataBr = fmtDataBR(dataStr);
  let horaStr = (hora || "").trim();
  if (!/^\d{2}:\d{2}/.test(horaStr)) {
    const matchHora = dataStr.match(/T(\d{2}):(\d{2})/);
    horaStr = matchHora ? `${matchHora[1]}:${matchHora[2]}` : "";
  }
  if (horaStr) horaStr = horaStr.slice(0, 5);
  return horaStr ? `${dataBr} ${horaStr}` : dataBr;
}

/** Emitido em: dd/mm/aaaa hh:mm. */
function fmtEmitido(valor?: string | null): string {
  const s = (valor || "").trim();
  if (!s) return "—";
  const match = s.match(/^(\d{4})-(\d{2})-(\d{2})[T\s](\d{2}):(\d{2})/);
  if (match) return `${match[3]}/${match[2]}/${match[1]} ${match[4]}:${match[5]}`;
  return fmtDataBR(s);
}

/** Sexo resumido para a coluna Idade/Sexo. */
function fmtIdadeSexo(idade?: number | null, sexo?: string | null): string {
  const partes: string[] = [];
  if (idade !== null && idade !== undefined) partes.push(`${idade}a`);
  const s = (sexo || "").trim().toUpperCase();
  if (s === "M" || s === "MASCULINO") partes.push("Masc.");
  else if (s === "F" || s === "FEMININO") partes.push("Fem.");
  else if (s) partes.push(s);
  return partes.length ? partes.join(" / ") : "—";
}

const CARATER_ATENDIMENTO: Record<string, string> = {
  "01": "Eletivo",
  "02": "Urgência",
  "03": "Acid. trabalho",
  "04": "Acid. trajeto",
  "05": "Acid. trânsito",
  "06": "Lesão/envenen.",
};

function fmtCarater(valor?: string | null): string {
  const s = (valor || "").trim();
  if (!s) return "—";
  return CARATER_ATENDIMENTO[s] || s;
}

function fmtStatus(valor?: string | null): string {
  const s = (valor || "").trim();
  if (!s) return "—";
  return s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, " ");
}

/** Dados de contato do paciente na linha analítica. */
function dadosPaciente(item: ProducaoComprovanteItem): {
  paciente: string;
  documento: string;
  idadeSexo: string;
  nascimento: string;
  municipio: string;
} {
  const instrumento = (item.instrumento_registro || "").toUpperCase();
  const semPaciente = !(item.paciente_nome || "").trim();
  if (instrumento === "BPA-C" || semPaciente) {
    return {
      paciente: "Registro consolidado (BPA-C)",
      documento: "—",
      idadeSexo: "—",
      nascimento: "",
      municipio: "",
    };
  }
  const documento = item.paciente_cns
    ? fmtDocumento(item.paciente_cns)
    : item.paciente_cpf
      ? fmtDocumento(item.paciente_cpf)
      : "—";
  return {
    paciente: item.paciente_nome.trim(),
    documento,
    idadeSexo: fmtIdadeSexo(item.paciente_idade, item.paciente_sexo),
    nascimento: item.paciente_data_nascimento
      ? `Nasc. ${fmtDataBR(item.paciente_data_nascimento)}`
      : "",
    municipio: item.paciente_municipio_ibge
      ? `IBGE ${apenasDigitos(item.paciente_municipio_ibge)}`
      : "",
  };
}

const TH: CSSProperties = {
  border: "1px solid #000",
  background: "#e9e9e9",
  padding: "2px 3px",
  textAlign: "left",
  fontWeight: 700,
  verticalAlign: "top",
  fontSize: "8pt",
};
const TH_CENTER: CSSProperties = { ...TH, textAlign: "center" };
const TH_RIGHT: CSSProperties = { ...TH, textAlign: "right" };
const TD: CSSProperties = {
  border: "1px solid #000",
  padding: "2px 3px",
  verticalAlign: "top",
  fontSize: "8.3pt",
};
const TD_NOWRAP: CSSProperties = { ...TD, whiteSpace: "nowrap" };
const TD_CENTER: CSSProperties = { ...TD, textAlign: "center", whiteSpace: "nowrap" };
const TD_RIGHT: CSSProperties = { ...TD, textAlign: "right", whiteSpace: "nowrap" };
const TD_INFO: CSSProperties = {
  border: "1px solid #666",
  padding: "3px 4px",
  verticalAlign: "top",
  fontSize: "8.3pt",
};

const PRINT_EXTRA_CSS = `
  @page { size: A4 landscape; margin: 8mm 8mm; }
  html, body { background: #ffffff !important; }
  #comprovante-producao-a4 {
    width: 100% !important;
    max-width: 100% !important;
    min-width: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
    background: #ffffff !important;
    color: #000000 !important;
    font-family: "Public Sans", Arial, Helvetica, sans-serif !important;
    font-size: 8.5pt !important;
    line-height: 1.3 !important;
  }
  #comprovante-producao-a4 table { width: 100% !important; border-collapse: collapse !important; }
  #comprovante-producao-a4 table.tabela-formal th,
  #comprovante-producao-a4 table.tabela-formal td,
  #comprovante-producao-a4 table.tabela-info td {
    border: 1px solid #000 !important;
    color: #000 !important;
    vertical-align: top !important;
  }
  #comprovante-producao-a4 table.tabela-assinatura td { border: none !important; }
  #comprovante-producao-a4 thead { display: table-header-group !important; }
  #comprovante-producao-a4 thead th {
    background: #e9e9e9 !important;
    font-weight: 700 !important;
    -webkit-print-color-adjust: exact !important;
    print-color-adjust: exact !important;
  }
  #comprovante-producao-a4 tr,
  #comprovante-producao-a4 td,
  #comprovante-producao-a4 th,
  #comprovante-producao-a4 .bloco-assinatura {
    break-inside: avoid !important;
    page-break-inside: avoid !important;
  }
  #comprovante-producao-a4 .tabela-info th,
  #comprovante-producao-a4 .tabela-info td { border: 1px solid #000 !important; }
  #comprovante-producao-a4 .tabela-assinatura td { border: none !important; }
`;

export default function ComprovanteProducaoFormal({ dados, onClose }: Props) {
  const settings = useCidadeDinamica();
  const cidade = ((dados.municipio || nomeCidade(settings)) || "").trim();
  const uf = (dados.uf || settings.uf || "").trim();
  const secretaria = (dados.secretaria || "SECRETARIA MUNICIPAL DE SAÚDE").trim();
  const brasao = (dados.brasao_url || settings.brasao_url || "").trim();
  const inicial = (cidade.trim()[0] || "S").toUpperCase();
  const conselho = [
    dados.conselho_tipo,
    dados.conselho_numero,
    dados.conselho_uf ? `/${dados.conselho_uf}` : "",
  ]
    .filter(Boolean)
    .join(" ")
    .trim();
  const equipe = [dados.equipe_nome, dados.equipe_ine ? `INE ${dados.equipe_ine}` : ""]
    .filter(Boolean)
    .join(" · ");

  const imprimir = () => {
    const alvo = document.getElementById("comprovante-producao-a4");
    const titulo = `Comprovante de Produção - ${dados.profissional_nome || "Profissional"} - ${dados.periodo_label || dados.competencia || ""}`;
    const isolado = printDocumentIsolated(alvo, {
      title: titulo,
      extraCss: PRINT_EXTRA_CSS,
    });
    if (!isolado) window.print();
  };

  return (
    <Modal
      aberto
      onClose={onClose}
      tamanho="full"
      titulo={
        <span className="flex items-center gap-2">
          <FileText className="h-4 w-4 text-teal" />
          Comprovante Formal de Produção Ambulatorial
        </span>
      }
      descricao={`${dados.profissional_nome || "Profissional"} · ${dados.periodo_label || dados.competencia || ""}`}
    >
      {/* Barra de ações (não integra o documento impresso) */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-sus-900/10 pb-3">
        <p className="text-xs font-medium text-ink/60">
          Visualização A4 paisagem. Use “Imprimir / Salvar PDF” para gerar o documento formal.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" onClick={imprimir} className="!h-9 gap-1.5 text-xs">
            <Printer className="h-4 w-4" /> Imprimir / Salvar PDF
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={onClose}
            className="!h-9 gap-1.5 text-xs"
          >
            <X className="h-4 w-4" /> Fechar
          </Button>
        </div>
      </div>

      {/* Área de visualização — rola horizontalmente em telas pequenas */}
      <div className="overflow-x-auto">
        <div
          className="mx-auto bg-white"
          style={{ minWidth: 980, padding: "6mm", boxShadow: "0 1px 3px rgba(0,0,0,0.08)" }}
        >
          <div
            id="comprovante-producao-a4"
            style={{
              width: "100%",
              background: "#ffffff",
              color: "#000000",
              fontFamily: '"Public Sans", Arial, Helvetica, sans-serif',
              fontSize: "9pt",
              lineHeight: 1.32,
            }}
          >
            {/* Cabeçalho institucional */}
            <table style={{ width: "100%", borderCollapse: "collapse" }}>
              <tbody>
                <tr>
                  <td style={{ width: 62, verticalAlign: "top", border: "none", padding: 0 }}>
                    {brasao ? (
                      <img
                        src={brasao}
                        alt="Brasão do município"
                        style={{ width: 52, height: 52, objectFit: "contain" }}
                        loading="eager"
                      />
                    ) : (
                      <div
                        aria-hidden="true"
                        style={{
                          width: 52,
                          height: 52,
                          borderRadius: "50%",
                          border: "1.5px solid #000",
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "center",
                          fontWeight: 800,
                          fontSize: "16pt",
                        }}
                      >
                        {inicial}
                      </div>
                    )}
                  </td>
                  <td style={{ textAlign: "center", verticalAlign: "middle", border: "none", padding: 0 }}>
                    <div style={{ fontSize: "10.5pt", fontWeight: 700 }}>
                      PREFEITURA MUNICIPAL DE {cidade.toUpperCase()} - {uf}
                    </div>
                    <div style={{ fontSize: "9.5pt", fontWeight: 700 }}>{secretaria}</div>
                    <div style={{ fontSize: "11pt", fontWeight: 800, marginTop: 2 }}>
                      COMPROVANTE FORMAL DE PRODUÇÃO AMBULATORIAL (SUS)
                    </div>
                  </td>
                  <td
                    style={{
                      width: 218,
                      textAlign: "right",
                      verticalAlign: "top",
                      border: "none",
                      padding: 0,
                      fontSize: "8pt",
                    }}
                  >
                    <div>
                      Código de autenticação: <b>{dados.codigo_verificador || "—"}</b>
                    </div>
                    <div>Emitido em: {fmtEmitido(dados.emitido_em)}</div>
                    <div>Competência/Período: {dados.periodo_label || dados.competencia || "—"}</div>
                  </td>
                </tr>
              </tbody>
            </table>

            <div style={{ borderTop: "1px solid #000", margin: "4px 0 6px" }} />

            {/* Bloco do profissional / estabelecimento */}
            <table className="tabela-info" style={{ width: "100%", borderCollapse: "collapse" }}>
              <tbody>
                <tr>
                  <td style={TD_INFO}>
                    <b>Nome do Profissional</b>
                    <div>{dados.profissional_nome || "—"}</div>
                  </td>
                  <td style={TD_INFO}>
                    <b>CNS</b>
                    <div>{fmtDocumento(dados.profissional_cns)}</div>
                  </td>
                  <td style={TD_INFO}>
                    <b>CBO</b>
                    <div>
                      {dados.profissional_cbo || "—"}
                      {dados.profissional_cbo_descricao ? ` — ${dados.profissional_cbo_descricao}` : ""}
                    </div>
                  </td>
                </tr>
                <tr>
                  <td style={TD_INFO}>
                    <b>Categoria / Especialidade</b>
                    <div>{dados.profissional_especialidade || "—"}</div>
                  </td>
                  <td style={TD_INFO}>
                    <b>Conselho</b>
                    <div>{conselho || "—"}</div>
                  </td>
                  <td style={TD_INFO}>
                    <b>Unidade de Saúde</b>
                    <div>{dados.unidade_nome || "—"}</div>
                  </td>
                </tr>
                <tr>
                  <td style={TD_INFO}>
                    <b>CNES</b>
                    <div>{dados.unidade_cnes || "—"}</div>
                  </td>
                  <td style={TD_INFO}>
                    <b>Equipe / INE</b>
                    <div>{equipe || "—"}</div>
                  </td>
                  <td style={TD_INFO}>
                    <b>Total de lançamentos</b>
                    <div>
                      <b>{dados.total_lancamentos}</b> lançamento(s)
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>

            {/* Tabela analítica */}
            <div style={{ marginTop: 8 }}>
              <div style={{ fontSize: "9pt", fontWeight: 700, marginBottom: 2 }}>
                RELAÇÃO ANALÍTICA DOS LANÇAMENTOS
              </div>
              <table
                className="tabela-formal"
                style={{ width: "100%", borderCollapse: "collapse", tableLayout: "auto" }}
              >
                <thead>
                  <tr>
                    <th style={{ ...TH_CENTER, width: "3.5%" }}>Nº</th>
                    <th style={TH}>Data/Hora</th>
                    <th style={TH}>SIGTAP</th>
                    <th style={TH}>Procedimento</th>
                    <th style={TH_CENTER}>BPA-I/BPA-C</th>
                    <th style={TH}>Paciente</th>
                    <th style={TH}>CNS/CPF</th>
                    <th style={TH_CENTER}>Idade/Sexo</th>
                    <th style={TH_CENTER}>CID</th>
                    <th style={TH}>Caráter</th>
                    <th style={{ ...TH_RIGHT, width: "3.5%" }}>Qtd.</th>
                    <th style={TH}>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {dados.itens.length === 0 ? (
                    <tr>
                      <td colSpan={12} style={{ ...TD, textAlign: "center", padding: "10px 4px" }}>
                        Nenhum lançamento de produção foi encontrado para o período/competência selecionado.
                      </td>
                    </tr>
                  ) : (
                    dados.itens.map((item, idx) => {
                      const pac = dadosPaciente(item);
                      const instrumento = item.instrumento_registro || "—";
                      return (
                        <tr key={`${item.producao_id ?? "linha"}-${item.sequencial ?? idx}`}>
                          <td style={TD_CENTER}>{item.sequencial ?? idx + 1}</td>
                          <td style={TD_NOWRAP}>
                            {fmtDataHora(item.data_atendimento, item.hora_atendimento)}
                          </td>
                          <td style={TD_NOWRAP}>{item.procedimento_codigo || "—"}</td>
                          <td style={TD}>{item.procedimento_nome || "—"}</td>
                          <td style={TD_CENTER}>{instrumento}</td>
                          <td style={TD}>
                            <div>{pac.paciente}</div>
                            {(pac.nascimento || pac.municipio) && (
                              <div style={{ fontSize: "7pt", color: "#333" }}>
                                {[pac.nascimento, pac.municipio].filter(Boolean).join(" · ")}
                              </div>
                            )}
                          </td>
                          <td style={TD_NOWRAP}>{pac.documento}</td>
                          <td style={TD_CENTER}>{pac.idadeSexo}</td>
                          <td style={TD_CENTER}>{item.cid10 || "—"}</td>
                          <td style={TD}>{fmtCarater(item.carater_atendimento)}</td>
                          <td style={TD_RIGHT}>{item.quantidade ?? 0}</td>
                          <td style={TD}>{fmtStatus(item.status)}</td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {/* Resumo por procedimento */}
            <div style={{ marginTop: 10 }}>
              <div style={{ fontSize: "9pt", fontWeight: 700, marginBottom: 2 }}>
                TOTAL DE LANÇAMENTOS POR TIPO DE PROCEDIMENTO
              </div>
              <table className="tabela-formal" style={{ width: "100%", borderCollapse: "collapse" }}>
                <thead>
                  <tr>
                    <th style={{ ...TH, width: "14%" }}>Código SIGTAP</th>
                    <th style={TH}>Procedimento</th>
                    <th style={{ ...TH, width: "12%" }}>Instrumento</th>
                    <th style={{ ...TH_RIGHT, width: "12%" }}>Lançamentos</th>
                    <th style={{ ...TH_RIGHT, width: "14%" }}>Quantidade total</th>
                  </tr>
                </thead>
                <tbody>
                  {dados.resumo_procedimentos.length === 0 ? (
                    <tr>
                      <td colSpan={5} style={{ ...TD, textAlign: "center", padding: "8px 4px" }}>
                        Sem procedimentos consolidados para o período.
                      </td>
                    </tr>
                  ) : (
                    dados.resumo_procedimentos.map((resumo, idx) => (
                      <tr key={`${resumo.procedimento_codigo}-${resumo.instrumento_registro}-${idx}`}>
                        <td style={TD_NOWRAP}>{resumo.procedimento_codigo || "—"}</td>
                        <td style={TD}>{resumo.procedimento_nome || "—"}</td>
                        <td style={TD_CENTER}>
                          {resumo.instrumento_registro === "BPA-I"
                            ? "BPA-I (Individualizado)"
                            : resumo.instrumento_registro === "BPA-C"
                              ? "BPA-C (Consolidado)"
                              : resumo.instrumento_registro || "—"}
                        </td>
                        <td style={TD_RIGHT}>{resumo.lancamentos ?? 0}</td>
                        <td style={TD_RIGHT}>{resumo.quantidade ?? 0}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
              <div
                style={{
                  marginTop: 4,
                  padding: "3px 6px",
                  border: "1px solid #000",
                  background: "#f2f2f2",
                  fontWeight: 700,
                  fontSize: "8.5pt",
                  breakInside: "avoid",
                  pageBreakInside: "avoid",
                }}
              >
                TOTAL GERAL: {dados.total_lancamentos} lançamento(s) / {dados.total_procedimentos} procedimento(s)
              </div>
            </div>

            {/* Assinaturas */}
            <table
              className="tabela-assinatura bloco-assinatura"
              style={{
                width: "100%",
                borderCollapse: "collapse",
                marginTop: 16,
                breakInside: "avoid",
                pageBreakInside: "avoid",
              }}
            >
              <tbody>
                <tr>
                  <td style={{ width: "50%", padding: "0 18px 0 0", verticalAlign: "top", border: "none" }}>
                    <div style={{ borderTop: "1px solid #000", marginBottom: 4 }} />
                    <div style={{ fontWeight: 700 }}>Profissional Executante</div>
                    <div>{dados.profissional_nome || "—"}</div>
                    <div>
                      CNS: {fmtDocumento(dados.profissional_cns)}
                      {conselho ? ` · ${conselho}` : ""}
                    </div>
                  </td>
                  <td style={{ width: "50%", padding: "0 0 0 18px", verticalAlign: "top", border: "none" }}>
                    <div style={{ borderTop: "1px solid #000", marginBottom: 4 }} />
                    <div style={{ fontWeight: 700 }}>Conferência e Recebimento</div>
                    <div>Coordenação · Faturamento SUS</div>
                    <div>Data: ____/____/______</div>
                  </td>
                </tr>
              </tbody>
            </table>

            {/* Linha de verificação */}
            <div
              style={{
                marginTop: 10,
                paddingTop: 4,
                borderTop: "1px solid #000",
                fontSize: "7.5pt",
                textAlign: "center",
              }}
            >
              Documento verificável pelo código <b>{dados.codigo_verificador || "—"}</b> · hash{" "}
              <span style={{ fontFamily: "monospace" }}>{dados.hash_verificador || "—"}</span>
            </div>
          </div>
        </div>
      </div>
    </Modal>
  );
}
