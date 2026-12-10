import { useEffect, useMemo, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileText,
  Loader2,
  MapPin,
  PackageOpen,
  Printer,
  Users,
} from "lucide-react";
import Modal from "../ui/Modal";
import { Button } from "../ui/primitives";
import { printDocumentIsolated } from "../../utils/printDocument";
import { useCidadeDinamica, nomeCidade } from "../../hooks/useCidade";
import {
  baixarPacoteComprovantesLote,
  obterComprovantesLote,
  type LabComprovanteExameOut,
  type LabComprovantePacienteOut,
  type LabComprovantePsfOut,
  type LabComprovantePsfTotaisCodigo,
  type LabComprovantesLoteOut,
} from "../../services/api";

interface Props {
  /** IDs de todos os lotes que compõem a entrega (um por laboratório). */
  loteIds: number[];
  onClose: () => void;
  /** Restringe a entrega a um PSF (usado pelo pacote .ZIP por unidade). */
  unidadeId?: number;
  /** Texto complementar exibido no cabeçalho do modal. */
  descricao?: string;
}

type DocumentoImpressao =
  | { tipo: "todos" }
  | { tipo: "psf"; psfIndex: number }
  | { tipo: "resumo"; psfIndex: number };

type Institucional = {
  cidade: string;
  uf: string;
  secretaria: string;
  brasao: string;
};

type PacienteComPsf = {
  paciente: LabComprovantePacienteOut;
  psf: LabComprovantePsfOut;
};

// ---------- Formatação ----------

function paraNumero(valor: string | number | null | undefined): number {
  const n = Number(valor ?? 0);
  return Number.isFinite(n) ? n : 0;
}

function fmtMoeda(valor: string | number | null | undefined): string {
  return paraNumero(valor).toLocaleString("pt-BR", {
    style: "currency",
    currency: "BRL",
  });
}

function fmtDataBr(valor?: string | null): string {
  const s = (valor || "").trim();
  if (!s) return "—";
  const match = s.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (match) return `${match[3]}/${match[2]}/${match[1]}`;
  return s;
}

function fmtDataHora(data?: string | null, hora?: string | null): string {
  const dataBr = fmtDataBr(data);
  let h = (hora || "").trim();
  if (!/^\d{2}:\d{2}/.test(h)) {
    const match = (data || "").match(/T(\d{2}):(\d{2})/);
    h = match ? `${match[1]}:${match[2]}` : "";
  }
  return h ? `${dataBr} ${h.slice(0, 5)}` : dataBr;
}

function fmtDocumento(valor?: string | null): string {
  const digitos = (valor || "").replace(/\D/g, "");
  if (digitos.length === 15) {
    return digitos.replace(/(\d{3})(\d{4})(\d{4})(\d{4})/, "$1 $2 $3 $4");
  }
  if (digitos.length === 11) {
    return digitos.replace(/(\d{3})(\d{3})(\d{3})(\d{2})/, "$1.$2.$3-$4");
  }
  return (valor || "").trim() || "—";
}

function documentoPaciente(paciente: LabComprovantePacienteOut): string {
  if ((paciente.paciente_cns || "").trim()) return fmtDocumento(paciente.paciente_cns);
  if ((paciente.paciente_cpf || "").trim()) return fmtDocumento(paciente.paciente_cpf);
  return "—";
}

function nomeCurtoExame(exame: LabComprovanteExameOut): string {
  const nome = (exame.sigla || exame.descricao || "").trim();
  return nome.length > 42 ? `${nome.slice(0, 40)}…` : nome;
}

function preparoDoPaciente(paciente: LabComprovantePacienteOut): string {
  const partes = [paciente.preparo, ...(paciente.exames || []).map((e) => e.preparo)]
    .map((t) => (t || "").trim())
    .filter(Boolean);
  return Array.from(new Set(partes)).join(" · ");
}

function slugArquivo(texto: string): string {
  return texto
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-zA-Z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .toLowerCase();
}

function idDocumento(doc: DocumentoImpressao): string {
  if (doc.tipo === "todos") return "comprovantes-lote-documento-todos";
  return `comprovantes-lote-documento-${doc.tipo}-${doc.psfIndex}`;
}

function psfPorIndice(
  dados: LabComprovantesLoteOut | null,
  indice: number
): LabComprovantePsfOut | null {
  return dados?.psfs?.[indice] ?? null;
}

/** Divide em pares para manter, quando couber, 2 comprovantes por folha A4. */
function emPares<T>(itens: T[]): T[][] {
  const pares: T[][] = [];
  for (let i = 0; i < itens.length; i += 2) pares.push(itens.slice(i, i + 2));
  return pares;
}

function flattenPacientes(dados: LabComprovantesLoteOut | null): PacienteComPsf[] {
  if (!dados?.psfs) return [];
  const lista: PacienteComPsf[] = [];
  for (const psf of dados.psfs) {
    for (const paciente of psf.pacientes || []) lista.push({ paciente, psf });
  }
  return lista;
}

function totaisPorCodigo(psf: LabComprovantePsfOut): LabComprovantePsfTotaisCodigo[] {
  if (psf.totais_por_codigo && psf.totais_por_codigo.length > 0) return psf.totais_por_codigo;
  const mapa = new Map<string, LabComprovantePsfTotaisCodigo>();
  for (const paciente of psf.pacientes || []) {
    for (const exame of paciente.exames || []) {
      const atual = mapa.get(exame.codigo) || {
        codigo: exame.codigo,
        descricao: exame.descricao,
        sigla: exame.sigla,
        quantidade: 0,
      };
      atual.quantidade += Number(exame.quantidade || 0);
      mapa.set(exame.codigo, atual);
    }
  }
  return Array.from(mapa.values()).sort((a, b) => a.codigo.localeCompare(b.codigo));
}

// ---------- Documentos impressos (A4) ----------

const PRINT_CSS = `
  @page { size: A4 portrait; margin: 7mm 8mm; }
  html, body { background: #ffffff !important; }
  .cl-print-root {
    width: 194mm !important;
    max-width: 194mm !important;
    margin: 0 auto !important;
    padding: 0 !important;
    background: #ffffff !important;
    color: #000000 !important;
    font-family: "Public Sans", Arial, Helvetica, sans-serif !important;
    font-size: 7.8pt !important;
    line-height: 1.22 !important;
    break-inside: auto !important;
    page-break-inside: auto !important;
  }
  .cl-print-root, .cl-print-root * { box-sizing: border-box; }
  .cl-print-root table { width: 100% !important; border-collapse: collapse !important; }
  .cl-print-root thead { display: table-header-group !important; }
  .cl-print-root tr,
  .cl-print-root td,
  .cl-print-root th { break-inside: avoid !important; page-break-inside: avoid !important; }
  .cl-print-root th {
    background: #e9e9e9 !important;
    font-weight: 700 !important;
    -webkit-print-color-adjust: exact !important;
    print-color-adjust: exact !important;
  }
  .cl-print-root .cl-dupla {
    break-inside: avoid !important;
    page-break-inside: avoid !important;
  }
  .cl-print-root .cl-dupla + .cl-dupla {
    break-before: page !important;
    page-break-before: always !important;
  }
  .cl-print-root .cl-head {
    display: table;
    width: 100%;
    border-collapse: collapse;
  }
  .cl-print-root .cl-head > div {
    display: table-cell;
    vertical-align: middle;
  }
  .cl-print-root .cl-brasao {
    width: 17mm;
    text-align: left;
  }
  .cl-print-root .cl-brasao img {
    width: 14mm;
    height: 14mm;
    object-fit: contain;
  }
  .cl-print-root .cl-brasao-selo {
    width: 13mm;
    height: 13mm;
    border: 1.5px solid #000;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 15pt;
    font-weight: 800;
  }
  .cl-print-root .cl-head-centro { text-align: center; }
  .cl-print-root .cl-prefeitura { font-size: 8.4pt; font-weight: 700; }
  .cl-print-root .cl-secretaria { font-size: 7.8pt; font-weight: 700; }
  .cl-print-root .cl-titulo-doc { font-size: 9.3pt; font-weight: 800; margin-top: 1px; }
  .cl-print-root .cl-head-direita {
    width: 43mm;
    text-align: right;
    font-size: 7.2pt;
    line-height: 1.35;
  }
  .cl-print-root .cl-regua {
    border-top: 1px solid #000;
    margin: 1.2mm 0;
  }
  .cl-print-root .cl-comprovante {
    border: 1px solid #000;
    padding: 1.6mm 2mm 1.3mm;
    break-inside: avoid !important;
    page-break-inside: avoid !important;
  }
  .cl-print-root .cl-comprovante + .cl-comprovante { margin-top: 3.5mm; }
  .cl-print-root .cl-info { margin-top: 1.2mm; }
  .cl-print-root .cl-info th,
  .cl-print-root .cl-info td {
    border: 1px solid #000 !important;
    padding: 1px 2px;
    text-align: left;
    vertical-align: top;
    font-size: 7.3pt;
  }
  .cl-print-root .cl-info th {
    width: 15mm;
    font-weight: 700;
    background: #f1f1f1 !important;
  }
  .cl-print-root .cl-tabela { margin-top: 1.4mm; }
  .cl-print-root .cl-tabela th,
  .cl-print-root .cl-tabela td {
    border: 1px solid #000 !important;
    padding: 1px 2.5px;
    text-align: left;
    vertical-align: top;
    font-size: 7.3pt;
  }
  .cl-print-root .cl-tabela th { font-size: 7pt; }
  .cl-print-root .cl-tabela .cl-center { text-align: center; }
  .cl-print-root .cl-tabela .cl-right { text-align: right; }
  .cl-print-root .cl-tabela tfoot td {
    font-weight: 700;
    background: #f4f4f4 !important;
  }
  .cl-print-root .cl-preparo {
    margin: 1mm 0 0;
    padding: 1mm 1.5mm;
    border: 1px dashed #444;
    font-size: 7.1pt;
  }
  .cl-print-root .cl-assinatura {
    display: table;
    width: 100%;
    margin-top: 4mm;
    break-inside: avoid !important;
    page-break-inside: avoid !important;
  }
  .cl-print-root .cl-assinatura > div {
    display: table-cell;
    width: 62%;
    text-align: center;
    font-size: 7.1pt;
    padding-top: 1px;
  }
  .cl-print-root .cl-assinatura > div:first-child {
    width: 38%;
    text-align: left;
    font-size: 6.9pt;
    color: #222;
  }
  .cl-print-root .cl-assinatura-linha {
    border-top: 1px solid #000;
    padding-top: 1px !important;
  }
  .cl-print-root .cl-resumo-titulo {
    font-size: 10pt;
    font-weight: 800;
    text-align: center;
    margin: 1mm 0 0.5mm;
  }
  .cl-print-root .cl-resumo-meta {
    margin: 1mm 0 1.5mm;
    padding: 1.2mm 2mm;
    border: 1px solid #000;
    font-size: 7.4pt;
  }
  .cl-print-root .cl-secao {
    font-size: 8pt;
    font-weight: 700;
    margin: 2.5mm 0 1mm;
  }
  .cl-print-root .cl-codigo-item { line-height: 1.3; }
  .cl-print-root .cl-codigo-item + .cl-codigo-item { margin-top: 0.4mm; }
  .cl-print-root .cl-vazio {
    padding: 6mm 2mm;
    text-align: center;
    border: 1px solid #000;
    font-size: 8.5pt;
  }
  .cl-print-root .cl-nota {
    margin-top: 2mm;
    font-size: 6.8pt;
    color: #222;
    text-align: center;
  }
`;

function CabecalhoInstitucional({
  inst,
  titulo,
  direita,
}: {
  inst: Institucional;
  titulo: string;
  direita?: ReactNode;
}) {
  const inicial = (inst.cidade.trim()[0] || "S").toUpperCase();
  return (
    <>
      <div className="cl-head">
        <div className="cl-brasao">
          {inst.brasao ? (
            <img src={inst.brasao} alt="Brasão do município" />
          ) : (
            <div className="cl-brasao-selo" aria-hidden="true">
              {inicial}
            </div>
          )}
        </div>
        <div className="cl-head-centro">
          <div className="cl-prefeitura">
            PREFEITURA MUNICIPAL DE {inst.cidade.toUpperCase()} - {inst.uf}
          </div>
          <div className="cl-secretaria">{inst.secretaria}</div>
          <div className="cl-titulo-doc">{titulo}</div>
        </div>
        <div className="cl-head-direita">{direita}</div>
      </div>
      <div className="cl-regua" />
    </>
  );
}

function ComprovantePaciente({
  paciente,
  inst,
  codigosLote,
}: {
  paciente: LabComprovantePacienteOut;
  inst: Institucional;
  codigosLote: string;
}) {
  const preparo = preparoDoPaciente(paciente);
  const exames = paciente.exames || [];
  return (
    <section className="cl-comprovante">
      <CabecalhoInstitucional
        inst={inst}
        titulo="COMPROVANTE DE AGENDAMENTO DE EXAMES"
        direita={
          <>
            <div>
              Nº do Pedido: <b>{paciente.pedido || "—"}</b>
            </div>
            <div>Lote: {codigosLote || "—"}</div>
            <div>Emissão: {new Date().toLocaleDateString("pt-BR")}</div>
          </>
        }
      />

      <table className="cl-info">
        <tbody>
          <tr>
            <th>Paciente</th>
            <td colSpan={3}>{paciente.paciente_nome || "—"}</td>
            <th>CNS/CPF</th>
            <td>{documentoPaciente(paciente)}</td>
          </tr>
          <tr>
            <th>Nascimento</th>
            <td>{fmtDataBr(paciente.paciente_data_nascimento)}</td>
            <th>Prontuário</th>
            <td>{paciente.paciente_prontuario || "—"}</td>
            <th>ACS</th>
            <td>{paciente.acs_nome || "—"}</td>
          </tr>
          <tr>
            <th>Unidade/PSF</th>
            <td>{paciente.unidade_nome || "—"}</td>
            <th>Laboratório</th>
            <td>{paciente.laboratorio_nome || "—"}</td>
            <th>Data/Hora</th>
            <td>
              <b>{fmtDataHora(paciente.data_agendada, paciente.hora_agendada)}</b>
            </td>
          </tr>
          <tr>
            <th>Tipo de fila</th>
            <td colSpan={3}>{paciente.tipo_fila || "—"}</td>
            <th>Qtd. exames</th>
            <td>{paciente.qtd_exames ?? exames.length}</td>
          </tr>
        </tbody>
      </table>

      <table className="cl-tabela">
        <thead>
          <tr>
            <th style={{ width: "22%" }}>Código SIGTAP</th>
            <th>Procedimento</th>
            <th style={{ width: "8%" }} className="cl-center">
              Qtd.
            </th>
          </tr>
        </thead>
        <tbody>
          {exames.length === 0 ? (
            <tr>
              <td colSpan={3} className="cl-center">
                Nenhum exame vinculado ao pedido.
              </td>
            </tr>
          ) : (
            exames.map((exame, idx) => (
              <tr key={`${exame.sigtap_id}-${exame.codigo}-${idx}`}>
                <td>{exame.codigo || "—"}</td>
                <td>{exame.descricao || exame.sigla || "—"}</td>
                <td className="cl-center">{exame.quantidade ?? 1}</td>
              </tr>
            ))
          )}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={2}>Total de exames</td>
            <td className="cl-center">{paciente.qtd_exames ?? exames.length}</td>
          </tr>
        </tfoot>
      </table>

      {preparo && (
        <p className="cl-preparo">
          <b>Preparo:</b> {preparo}
        </p>
      )}

      <div className="cl-assinatura">
        <div>
          Compareça com documento oficial com foto e cartão SUS. Chegue com 15 minutos de
          antecedência. {paciente.unidade_nome ? `Local: ${paciente.unidade_nome}.` : ""}
        </div>
        <div className="cl-assinatura-linha">Assinatura do paciente / responsável</div>
      </div>
    </section>
  );
}

function DocumentoTodos({
  dados,
  inst,
  pacientes,
  codigosLote,
}: {
  dados: LabComprovantesLoteOut;
  inst: Institucional;
  pacientes: PacienteComPsf[];
  codigosLote: string;
}) {
  if (pacientes.length === 0) {
    return (
      <div className="cl-print-root">
        <CabecalhoInstitucional
          inst={inst}
          titulo="COMPROVANTES DE AGENDAMENTO DE EXAMES"
          direita={<div>Lote(s): {codigosLote || "—"}</div>}
        />
        <div className="cl-vazio">
          Nenhum paciente foi encontrado nos lotes informados para emitir comprovantes.
        </div>
      </div>
    );
  }

  return (
    <div className="cl-print-root">
      {emPares(pacientes).map((par, idx) => (
        <div className="cl-dupla" key={`dupla-${idx}`}>
          {par.map(({ paciente }) => (
            <ComprovantePaciente
              key={`${paciente.unidade_id}-${paciente.fila_psf_id}-${paciente.pedido}`}
              paciente={paciente}
              inst={inst}
              codigosLote={codigosLote}
            />
          ))}
        </div>
      ))}
      <div className="cl-nota">
        Documento gerado pelo sistema de gestão da Secretaria Municipal de Saúde ·{" "}
        {dados.totais_gerais?.qtd_pacientes ?? pacientes.length} paciente(s) ·{" "}
        {dados.totais_gerais?.qtd_exames ?? pacientes.reduce((s, p) => s + (p.paciente.qtd_exames || 0), 0)}{" "}
        exame(s).
      </div>
    </div>
  );
}

function DocumentoPsf({
  psf,
  inst,
  codigosLote,
}: {
  psf: LabComprovantePsfOut;
  inst: Institucional;
  codigosLote: string;
}) {
  const pacientes = (psf.pacientes || []).map((paciente) => ({ paciente, psf }));
  return (
    <div className="cl-print-root">
      {pacientes.length === 0 ? (
        <>
          <CabecalhoInstitucional
            inst={inst}
            titulo="COMPROVANTES DE AGENDAMENTO DE EXAMES"
            direita={
              <>
                <div>
                  PSF: <b>{psf.unidade_nome}</b>
                </div>
                <div>Lote(s): {codigosLote || "—"}</div>
              </>
            }
          />
          <div className="cl-vazio">Nenhum paciente deste PSF nos lotes informados.</div>
        </>
      ) : (
        <>
          {emPares(pacientes).map((par, idx) => (
            <div className="cl-dupla" key={`dupla-${idx}`}>
              {par.map(({ paciente }) => (
                <ComprovantePaciente
                  key={`${paciente.fila_psf_id}-${paciente.pedido}`}
                  paciente={paciente}
                  inst={inst}
                  codigosLote={codigosLote}
                />
              ))}
            </div>
          ))}
          <div className="cl-nota">
            {psf.unidade_nome} · {psf.qtd_pacientes} paciente(s) · {psf.qtd_exames} exame(s).
          </div>
        </>
      )}
    </div>
  );
}

function DocumentoResumoPsf({
  psf,
  inst,
  codigosLote,
}: {
  psf: LabComprovantePsfOut;
  inst: Institucional;
  codigosLote: string;
}) {
  const totais = totaisPorCodigo(psf);
  return (
    <div className="cl-print-root">
      <CabecalhoInstitucional
        inst={inst}
        titulo="RESUMO OPERACIONAL DE EXAMES POR PSF"
        direita={
          <>
            <div>
              Lote(s): <b>{codigosLote || "—"}</b>
            </div>
            <div>Emissão: {new Date().toLocaleString("pt-BR")}</div>
          </>
        }
      />

      <div className="cl-resumo-titulo">{psf.unidade_nome || "PSF"}</div>
      <div className="cl-resumo-meta">
        <div>
          <b>ACS:</b> {(psf.acs_nomes || []).filter(Boolean).join(" · ") || "—"}
        </div>
        <div>
          <b>Datas de coleta:</b>{" "}
          {(psf.datas_coleta || []).map((d) => fmtDataBr(d)).join(", ") || "—"}
        </div>
        <div>
          <b>Pacientes:</b> {psf.qtd_pacientes} · <b>Exames:</b> {psf.qtd_exames} ·{" "}
          <b>Valor consumido:</b> {fmtMoeda(psf.valor_consumido)}
        </div>
      </div>

      <div className="cl-secao">RELAÇÃO NOMINAL DE PACIENTES E CÓDIGOS SIGTAP</div>
      <table className="cl-tabela">
        <thead>
          <tr>
            <th style={{ width: "12%" }}>Nº Pedido</th>
            <th style={{ width: "22%" }}>Nome do Paciente</th>
            <th style={{ width: "13%" }}>CNS/CPF</th>
            <th style={{ width: "10%" }}>Coleta</th>
            <th style={{ width: "12%" }}>ACS</th>
            <th>Códigos SIGTAP (sigla/descrição)</th>
          </tr>
        </thead>
        <tbody>
          {(psf.pacientes || []).length === 0 ? (
            <tr>
              <td colSpan={6} className="cl-center">
                Nenhum paciente vinculado a este PSF.
              </td>
            </tr>
          ) : (
            psf.pacientes.map((paciente, idx) => (
              <tr key={`${paciente.fila_psf_id}-${paciente.pedido}-${idx}`}>
                <td>{paciente.pedido || "—"}</td>
                <td>{paciente.paciente_nome || "—"}</td>
                <td>{documentoPaciente(paciente)}</td>
                <td>{fmtDataHora(paciente.data_agendada, paciente.hora_agendada)}</td>
                <td>{paciente.acs_nome || "—"}</td>
                <td>
                  {(paciente.exames || []).length === 0 ? (
                    "—"
                  ) : (
                    paciente.exames.map((exame, i) => (
                      <div className="cl-codigo-item" key={`${exame.codigo}-${i}`}>
                        <b>{exame.codigo || "—"}</b>
                        {exame.quantidade > 1 ? ` (${exame.quantidade}x)` : ""}
                        {nomeCurtoExame(exame) ? ` — ${nomeCurtoExame(exame)}` : ""}
                      </div>
                    ))
                  )}
                </td>
              </tr>
            ))
          )}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={5}>Totais do PSF</td>
            <td>
              {psf.qtd_pacientes} paciente(s) · {psf.qtd_exames} exame(s)
            </td>
          </tr>
        </tfoot>
      </table>

      <div className="cl-secao">TOTALIZADOR POR CÓDIGO SIGTAP</div>
      <table className="cl-tabela">
        <thead>
          <tr>
            <th style={{ width: "18%" }}>Código SIGTAP</th>
            <th>Procedimento</th>
            <th style={{ width: "20%" }}>Sigla</th>
            <th style={{ width: "10%" }} className="cl-center">
              Qtd.
            </th>
          </tr>
        </thead>
        <tbody>
          {totais.length === 0 ? (
            <tr>
              <td colSpan={4} className="cl-center">
                Nenhum código SIGTAP consolidado.
              </td>
            </tr>
          ) : (
            totais.map((item) => (
              <tr key={item.codigo}>
                <td>{item.codigo || "—"}</td>
                <td>{item.descricao || "—"}</td>
                <td>{item.sigla || "—"}</td>
                <td className="cl-center">{item.quantidade}</td>
              </tr>
            ))
          )}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={3}>Total de exames do PSF</td>
            <td className="cl-center">
              {totais.reduce((s, t) => s + Number(t.quantidade || 0), 0)}
            </td>
          </tr>
        </tfoot>
      </table>

      <div className="cl-nota">
        Resumo operacional para conferência da entrega ao laboratório ·{" "}
        {psf.unidade_nome || "PSF"} · {codigosLote || "—"}.
      </div>
    </div>
  );
}

// ---------- Modal ----------

export default function ComprovantesLoteModal({ loteIds, onClose, unidadeId, descricao }: Props) {
  const settings = useCidadeDinamica();
  const [dados, setDados] = useState<LabComprovantesLoteOut | null>(null);
  const [carregando, setCarregando] = useState<boolean>(true);
  const [erro, setErro] = useState<string>("");
  const [erroAcao, setErroAcao] = useState<string>("");
  const [baixando, setBaixando] = useState<string | null>(null);
  const [documento, setDocumento] = useState<DocumentoImpressao | null>(null);
  const [tentativa, setTentativa] = useState<number>(0);

  const chaveLotes = useMemo(
    () => Array.from(new Set(loteIds.filter((id) => Number.isFinite(id) && id > 0))).sort((a, b) => a - b).join(","),
    [loteIds]
  );

  const institucional: Institucional = useMemo(
    () => ({
      cidade: nomeCidade(settings),
      uf: (settings.uf || "MG").trim(),
      secretaria: (settings.subtitulo || "SECRETARIA MUNICIPAL DE SAÚDE").trim(),
      brasao: (settings.brasao_url || "").trim(),
    }),
    [settings]
  );

  useEffect(() => {
    const ids = chaveLotes
      .split(",")
      .map((v) => Number(v))
      .filter((n) => Number.isFinite(n) && n > 0);
    if (ids.length === 0) {
      setDados(null);
      setErro("Nenhum lote informado para gerar a entrega operacional.");
      setCarregando(false);
      return;
    }
    let vivo = true;
    setCarregando(true);
    setErro("");
    setErroAcao("");
    obterComprovantesLote({ lote_ids: ids, unidade_id: unidadeId })
      .then((res) => {
        if (vivo) setDados(res);
      })
      .catch((err: any) => {
        if (!vivo) return;
        setDados(null);
        setErro(
          err?.response?.data?.detail ||
            "Não foi possível carregar os comprovantes consolidados dos lotes."
        );
      })
      .finally(() => {
        if (vivo) setCarregando(false);
      });
    return () => {
      vivo = false;
    };
  }, [chaveLotes, unidadeId, tentativa]);

  const pacientes = useMemo(() => flattenPacientes(dados), [dados]);

  const codigosLote = useMemo(
    () => (dados?.lotes || []).map((l) => l.codigo_lote).filter(Boolean).join(" · "),
    [dados]
  );

  const laboratorios = useMemo(
    () => Array.from(new Set((dados?.lotes || []).map((l) => l.laboratorio_nome).filter(Boolean))),
    [dados]
  );

  const datasColeta = useMemo(() => {
    const datas = (dados?.psfs || []).flatMap((p) => p.datas_coleta || []);
    return Array.from(new Set(datas.filter(Boolean))).sort();
  }, [dados]);

  const totais = useMemo(() => {
    if (dados?.totais_gerais) return dados.totais_gerais;
    const psfs = dados?.psfs || [];
    return {
      qtd_pacientes: psfs.reduce((s, p) => s + Number(p.qtd_pacientes || 0), 0),
      qtd_exames: psfs.reduce((s, p) => s + Number(p.qtd_exames || 0), 0),
      valor_consumido: String(psfs.reduce((s, p) => s + paraNumero(p.valor_consumido), 0)),
    };
  }, [dados]);

  // Dispara a impressão isolada somente depois que o documento oculto foi montado.
  useEffect(() => {
    if (!documento || !dados) return;
    const alvoId = idDocumento(documento);
    let titulo = `Comprovantes de exames - ${codigosLote || "lotes"}`;
    if (documento.tipo === "psf") {
      const psf = psfPorIndice(dados, documento.psfIndex);
      titulo = `Comprovantes - ${psf?.unidade_nome || "PSF"}`;
    } else if (documento.tipo === "resumo") {
      const psf = psfPorIndice(dados, documento.psfIndex);
      titulo = `Resumo por PSF - ${psf?.unidade_nome || "PSF"}`;
    }
    const timer = window.setTimeout(() => {
      const alvo = document.getElementById(alvoId);
      const isolado = printDocumentIsolated(alvo, { title: titulo, extraCss: PRINT_CSS });
      if (!isolado) {
        setErroAcao(
          "Não foi possível preparar a impressão isolada do documento. Tente novamente."
        );
      }
      setDocumento(null);
    }, 90);
    return () => window.clearTimeout(timer);
  }, [documento, dados, codigosLote]);

  const baixarPacote = async (psf?: LabComprovantePsfOut) => {
    const chave = psf ? `psf-${psf.unidade_id}` : "todos";
    const ids = chaveLotes
      .split(",")
      .map((v) => Number(v))
      .filter((n) => Number.isFinite(n) && n > 0);
    if (ids.length === 0) return;
    setBaixando(chave);
    setErroAcao("");
    try {
      const blob = await baixarPacoteComprovantesLote({
        lote_ids: ids,
        unidade_id: psf?.unidade_id,
      });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const base = psf
        ? `comprovantes_${slugArquivo(psf.unidade_nome || `psf_${psf.unidade_id}`)}`
        : `comprovantes_por_psf_${slugArquivo(codigosLote || ids.join("_"))}`;
      a.download = `${base}.zip`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch {
      setErroAcao(
        psf
          ? "Falha ao baixar o pacote deste PSF. Verifique se o backend de comprovantes está disponível."
          : "Falha ao baixar o pacote separado por PSF. Verifique se o backend de comprovantes está disponível."
      );
    } finally {
      setBaixando(null);
    }
  };

  const imprimirTodos = () => {
    if (!dados) return;
    setDocumento({ tipo: "todos" });
  };

  const imprimirPsf = (psfIndex: number) => {
    setDocumento({ tipo: "psf", psfIndex });
  };

  const imprimirResumo = (psfIndex: number) => {
    setDocumento({ tipo: "resumo", psfIndex });
  };

  const documentoPsf =
    documento && documento.tipo !== "todos" ? psfPorIndice(dados, documento.psfIndex) : null;

  return (
    <Modal
      aberto
      onClose={onClose}
      tamanho="full"
      titulo={
        <span className="flex items-center gap-2">
          <PackageOpen className="h-5 w-5 text-teal" />
          Entrega Operacional · Comprovantes por PSF
        </span>
      }
      descricao={
        <span className="block">
          {codigosLote || `Lote(s) ${loteIds.join(", ") || "—"}`}
          {laboratorios.length > 0 ? ` · ${laboratorios.join(" / ")}` : ""}
          {descricao ? ` · ${descricao}` : ""}
        </span>
      }
    >
      <div className="space-y-4">
        {carregando ? (
          <div className="flex flex-col items-center justify-center gap-3 py-16 text-sm text-ink/60">
            <Loader2 className="h-7 w-7 animate-spin text-teal" />
            Carregando comprovantes consolidados dos lotes…
          </div>
        ) : erro ? (
          <div className="space-y-3">
            <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" />
              <div>
                <p className="font-semibold">Não foi possível montar a entrega.</p>
                <p className="mt-1 text-xs">{erro}</p>
              </div>
            </div>
            <Button type="button" variant="outline" onClick={() => setTentativa((v) => v + 1)}>
              Tentar novamente
            </Button>
          </div>
        ) : !dados ? (
          <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
            Nenhum dado de comprovante foi retornado para os lotes informados.
          </div>
        ) : (
          <>
            {/* Resumo operacional/financeiro da entrega */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-xl border border-sus-900/10 bg-sus-50/60 p-3">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink/60">
                  <Users className="h-3.5 w-3.5 text-teal" /> Pacientes
                </div>
                <div className="mt-1 font-mono text-xl font-bold text-sus-950">
                  {totais.qtd_pacientes ?? 0}
                </div>
              </div>
              <div className="rounded-xl border border-sus-900/10 bg-sus-50/60 p-3">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink/60">
                  <FileText className="h-3.5 w-3.5 text-teal" /> Exames
                </div>
                <div className="mt-1 font-mono text-xl font-bold text-sus-950">
                  {totais.qtd_exames ?? 0}
                </div>
              </div>
              <div className="rounded-xl border border-sus-900/10 bg-sus-50/60 p-3">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink/60">
                  <CheckCircle2 className="h-3.5 w-3.5 text-teal" /> Valor consumido
                </div>
                <div className="mt-1 font-mono text-xl font-bold text-teal">
                  {fmtMoeda(totais.valor_consumido)}
                </div>
              </div>
              <div className="rounded-xl border border-sus-900/10 bg-sus-50/60 p-3">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink/60">
                  <MapPin className="h-3.5 w-3.5 text-teal" /> Datas de coleta
                </div>
                <div className="mt-1 flex flex-wrap gap-1">
                  {datasColeta.length === 0 ? (
                    <span className="text-sm font-semibold text-ink/50">—</span>
                  ) : (
                    datasColeta.map((d) => (
                      <span
                        key={d}
                        className="rounded-md border border-teal/20 bg-white px-1.5 py-0.5 font-mono text-[11px] font-semibold text-sus-900"
                      >
                        {fmtDataBr(d)}
                      </span>
                    ))
                  )}
                </div>
              </div>
            </div>

            {/* Lotes que compõem a entrega */}
            {(dados.lotes || []).length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {dados.lotes.map((lote) => (
                  <span
                    key={lote.id}
                    className="inline-flex items-center gap-1 rounded-full border border-sus-900/10 bg-white px-2.5 py-1 text-[11px] font-medium text-ink/70"
                    title={`${lote.laboratorio_nome} · ${lote.qtd_pacientes} paciente(s) · ${lote.qtd_exames} exame(s)`}
                  >
                    <span className="font-mono font-bold text-sus-950">{lote.codigo_lote}</span>
                    <span className="text-ink/40">·</span>
                    {lote.laboratorio_nome}
                  </span>
                ))}
              </div>
            )}

            {/* Ações globais */}
            <div className="flex flex-col gap-2 rounded-xl border border-teal/25 bg-teal/5 p-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <p className="font-display text-sm font-bold text-sus-950">
                  Pacote completo da entrega
                </p>
                <p className="text-[11px] text-ink/60">
                  Imprima/salve em PDF todos os comprovantes ou baixe o pacote já separado por PSF.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  onClick={imprimirTodos}
                  disabled={pacientes.length === 0}
                  className="bg-teal text-white hover:bg-teal-700"
                  title="Abre a impressão A4 de todos os comprovantes, com 2 por página quando couber"
                >
                  <Printer className="h-4 w-4" />
                  Imprimir / Baixar Todos os Comprovantes
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => void baixarPacote()}
                  disabled={baixando === "todos" || pacientes.length === 0}
                  title="Baixa um .ZIP com os comprovantes organizados por PSF"
                >
                  {baixando === "todos" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Download className="h-4 w-4" />
                  )}
                  Baixar Pacote Completo Separado por PSF (.ZIP)
                </Button>
              </div>
            </div>

            {erroAcao && (
              <div className="flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{erroAcao}</span>
              </div>
            )}

            {/* Lista por PSF */}
            <div className="space-y-3">
              <div className="flex items-center gap-2">
                <h3 className="font-display text-sm font-bold text-sus-950">
                  Comprovantes por PSF
                </h3>
                <span className="rounded-full bg-sus-900/10 px-2 py-0.5 text-[11px] font-semibold text-sus-900">
                  {(dados.psfs || []).length} PSF
                </span>
              </div>

              {(dados.psfs || []).length === 0 ? (
                <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
                  Nenhum paciente por PSF foi retornado para estes lotes. Verifique se os
                  pedidos possuem unidade de saúde vinculada.
                </div>
              ) : (
                dados.psfs.map((psf, psfIndex) => (
                  <div
                    key={`${psf.unidade_id}-${psf.unidade_nome}-${psfIndex}`}
                    className="rounded-xl border border-sus-900/10 bg-white p-3 shadow-xs"
                  >
                    <div className="flex flex-col gap-2 lg:flex-row lg:items-start lg:justify-between">
                      <div className="min-w-0">
                        <p className="font-display text-sm font-bold text-sus-950">
                          {psf.unidade_nome || `PSF ${psf.unidade_id}`}
                        </p>
                        <p className="mt-0.5 text-xs text-ink/60">
                          {(psf.acs_nomes || []).filter(Boolean).join(" · ") || "ACS não informado"}
                        </p>
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                          <span className="rounded-full bg-teal/10 px-2 py-0.5 font-semibold text-teal">
                            {psf.qtd_pacientes} paciente(s)
                          </span>
                          <span className="rounded-full bg-sus-900/10 px-2 py-0.5 font-semibold text-sus-900">
                            {psf.qtd_exames} exame(s)
                          </span>
                          <span className="rounded-full bg-emerald-100 px-2 py-0.5 font-semibold text-emerald-800">
                            {fmtMoeda(psf.valor_consumido)}
                          </span>
                          {(psf.datas_coleta || []).length > 0 && (
                            <span className="rounded-full bg-sand px-2 py-0.5 font-mono font-semibold text-ink/70">
                              {(psf.datas_coleta || []).map((d) => fmtDataBr(d)).join(", ")}
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2 lg:justify-end">
                        <Button
                          type="button"
                          size="sm"
                          onClick={() => imprimirPsf(psfIndex)}
                          disabled={(psf.pacientes || []).length === 0}
                          className="bg-sus-900 text-white hover:bg-sus-800"
                          title="Imprimir os comprovantes deste PSF em A4"
                        >
                          <Printer className="h-3.5 w-3.5" />
                          Comprovantes do PSF
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => imprimirResumo(psfIndex)}
                          disabled={(psf.pacientes || []).length === 0}
                          title="Imprimir a relação nominal e o totalizador por código SIGTAP deste PSF"
                        >
                          <FileText className="h-3.5 w-3.5 text-teal" />
                          Resumo do PSF com Códigos
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          onClick={() => void baixarPacote(psf)}
                          disabled={
                            psf.unidade_id <= 0 ||
                            baixando === `psf-${psf.unidade_id}` ||
                            (psf.pacientes || []).length === 0
                          }
                          title={
                            psf.unidade_id > 0
                              ? "Baixar somente os comprovantes deste PSF em .ZIP"
                              : "PSF sem unidade vinculada: use o pacote completo separado por PSF"
                          }
                        >
                          {baixando === `psf-${psf.unidade_id}` ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Download className="h-3.5 w-3.5" />
                          )}
                          .ZIP
                        </Button>
                      </div>
                    </div>
                  </div>
                ))
              )}
            </div>

            <p className="text-[11px] leading-relaxed text-ink/50">
              Os comprovantes são impressos em documento isolado A4, sem menus ou overlays do
              sistema. No diálogo de impressão, escolha “Salvar como PDF” para arquivar a entrega.
            </p>
          </>
        )}
      </div>

      {/* Documento oculto usado apenas para a impressão isolada */}
      {documento && dados &&
        createPortal(
          <div
            aria-hidden="true"
            style={{
              position: "fixed",
              left: "-100000px",
              top: 0,
              width: "220mm",
              pointerEvents: "none",
              zIndex: -1,
            }}
          >
            {documento.tipo === "todos" ? (
              <div id={idDocumento(documento)}>
                <DocumentoTodos
                  dados={dados}
                  inst={institucional}
                  pacientes={pacientes}
                  codigosLote={codigosLote}
                />
              </div>
            ) : documento.tipo === "psf" && documentoPsf ? (
              <div id={idDocumento(documento)}>
                <DocumentoPsf
                  psf={documentoPsf}
                  inst={institucional}
                  codigosLote={codigosLote}
                />
              </div>
            ) : documento.tipo === "resumo" && documentoPsf ? (
              <div id={idDocumento(documento)}>
                <DocumentoResumoPsf
                  psf={documentoPsf}
                  inst={institucional}
                  codigosLote={codigosLote}
                />
              </div>
            ) : null}
          </div>,
          document.body
        )}
    </Modal>
  );
}
