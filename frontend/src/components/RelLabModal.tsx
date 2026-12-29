import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, FlaskConical, Save, X } from "lucide-react";
import {
  labRelCatalogo,
  labRelObter,
  labRelSalvar,
  type LabRel,
  type LabRelItem,
  type RelCatalogo,
} from "../services/api";
import { Button, Input, Label, Select } from "./ui/primitives";

type Props = {
  solicitacaoId: number;
  onClose: () => void;
  onSaved?: (rel: LabRel) => void;
};

function paraDatetimeLocal(valor: string | null | undefined): string {
  if (!valor) return "";
  const d = new Date(valor);
  if (Number.isNaN(d.getTime())) return valor.slice(0, 16);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

function chaveCodigo(sistema: string, codigo: string): string {
  return `${sistema}|${codigo}`;
}

export default function RelLabModal({ solicitacaoId, onClose, onSaved }: Props) {
  const [carregando, setCarregando] = useState(true);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  const [catalogo, setCatalogo] = useState<RelCatalogo | null>(null);
  const [rel, setRel] = useState<LabRel | null>(null);
  const [cid, setCid] = useState("");
  const [resultadoEm, setResultadoEm] = useState("");
  const [itens, setItens] = useState<LabRelItem[]>([]);
  const [pendencias, setPendencias] = useState<string[]>([]);

  useEffect(() => {
    let ativo = true;
    setCarregando(true);
    setErro("");
    Promise.all([labRelCatalogo(), labRelObter(solicitacaoId)])
      .then(([cat, dados]) => {
        if (!ativo) return;
        setCatalogo(cat);
        setRel(dados);
        setCid(dados.cid_suspeita_codigo || "");
        setResultadoEm(paraDatetimeLocal(dados.resultado_em));
        setItens(dados.itens || []);
        setPendencias(dados.pendencias || []);
      })
      .catch((e: any) => {
        if (!ativo) return;
        const det = e?.response?.data?.detail;
        setErro(typeof det === "string" ? det : "Falha ao carregar os dados REL.");
      })
      .finally(() => {
        if (ativo) setCarregando(false);
      });
    return () => {
      ativo = false;
    };
  }, [solicitacaoId]);

  const totalMapeados = useMemo(
    () => itens.filter((i) => Boolean(i.loinc_codigo || i.gal_codigo)).length,
    [itens]
  );

  function atualizarItem(itemId: number, patch: Partial<LabRelItem>) {
    setItens((atual) =>
      atual.map((it) => (it.item_id === itemId ? { ...it, ...patch } : it))
    );
    setOk("");
  }

  async function salvar() {
    setSalvando(true);
    setErro("");
    setOk("");
    try {
      const resposta = await labRelSalvar(solicitacaoId, {
        cid_suspeita_codigo: cid,
        resultado_em: resultadoEm ? resultadoEm : null,
        itens: itens.map((it) => ({
          item_id: it.item_id,
          resultado_tipo: it.resultado_tipo,
          resultado_quantidade:
            it.resultado_quantidade === null || it.resultado_quantidade === undefined ||
            Number.isNaN(Number(it.resultado_quantidade))
              ? null
              : Number(it.resultado_quantidade),
          resultado_unidade: it.resultado_unidade,
          resultado_qualitativo_sistema: it.resultado_qualitativo_sistema,
          resultado_qualitativo_codigo: it.resultado_qualitativo_codigo,
          interpretacao_sistema: it.interpretacao_sistema,
          interpretacao_codigo: it.interpretacao_codigo,
          metodo_analise: it.metodo_analise,
          faixa_referencia: it.faixa_referencia,
          tipo_amostra_sistema: it.tipo_amostra_sistema,
          tipo_amostra_codigo: it.tipo_amostra_codigo,
          patogeno_codigo: it.patogeno_codigo,
          observacao: it.observacao,
        })),
      });
      setRel(resposta);
      setCid(resposta.cid_suspeita_codigo || "");
      setItens(resposta.itens || []);
      setPendencias(resposta.pendencias || []);
      setOk(
        resposta.pendencias.length === 0
          ? "Dados REL salvos. Todos os campos obrigatórios do IG estão preenchidos."
          : "Dados REL salvos. Ainda há pendências antes do envio à RNDS."
      );
      onSaved?.(resposta);
    } catch (e: any) {
      const det = e?.response?.data?.detail;
      setErro(
        typeof det === "string"
          ? det
          : det?.mensagem || "Falha ao salvar os dados REL."
      );
    } finally {
      setSalvando(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-sus-950/60 p-3 sm:p-5"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="max-h-[94vh] w-full max-w-4xl overflow-y-auto rounded-3xl bg-white p-5 sm:p-6 shadow-2xl">
        <div className="mb-4 flex items-start justify-between gap-3 border-b border-sus-900/10 pb-3">
          <div>
            <h3 className="flex items-center gap-2 font-display text-base font-bold text-sus-950">
              <FlaskConical className="h-5 w-5 text-teal" /> Preparar REL — Resultado de Exame Laboratorial
            </h3>
            {rel && (
              <p className="mt-1 text-xs text-ink/65">
                Pedido <strong>{rel.codigo_solicitacao || `#${rel.solicitacao_id}`}</strong> ·{" "}
                {rel.paciente_nome} · {rel.laboratorio_nome || "Laboratório"}
              </p>
            )}
            <p className="mt-1 text-[11px] text-ink/55">
              IG REL v1.0.0 (RNDS) · Este formulário apenas salva os dados. O envio automático permanece desligado.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-ink/50 hover:bg-sand hover:text-ink"
            title="Fechar"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {carregando ? (
          <p className="py-10 text-center text-sm text-ink/60">Carregando dados REL…</p>
        ) : (
          <div className="space-y-4">
            {erro && (
              <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                {erro}
              </div>
            )}
            {ok && (
              <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">
                <CheckCircle2 className="h-4 w-4" /> {ok}
              </div>
            )}

            {catalogo && (
              <>
                <div className="grid grid-cols-1 gap-3 rounded-2xl border border-sus-900/10 bg-sand/30 p-3 sm:grid-cols-2">
                  <div>
                    <Label className="text-xs font-bold text-sus-950">
                      Suspeita diagnóstica — CID-10 (Condition) *
                    </Label>
                    <Select
                      value={cid}
                      onChange={(e) => {
                        setCid(e.target.value);
                        setOk("");
                      }}
                      className="mt-1 text-xs"
                    >
                      <option value="">Selecione um CID elegível…</option>
                      {catalogo.cids.map((c) => (
                        <option key={c.codigo} value={c.codigo}>
                          {c.codigo} — {c.descricao}
                        </option>
                      ))}
                    </Select>
                    <p className="mt-1 text-[10px] text-ink/55">
                      O REL só aceita CIDs da VS BRTerminologiaSuspeitaDiagnostica (arboviroses e doenças investigáveis).
                    </p>
                  </div>
                  <div>
                    <Label className="text-xs font-bold text-sus-950">
                      Data/hora do resultado (Observation.issued)
                    </Label>
                    <Input
                      type="datetime-local"
                      value={resultadoEm}
                      onChange={(e) => setResultadoEm(e.target.value)}
                      className="mt-1 text-xs"
                    />
                    <p className="mt-1 text-[10px] text-ink/55">
                      Se vazio, o sistema usa a data/hora da coleta.
                    </p>
                  </div>
                </div>

                <div className="rounded-xl border border-sky-200 bg-sky-50 px-3 py-2 text-[11px] text-sky-900">
                  Mapeamento LOINC/GAL dos procedimentos: <strong>{totalMapeados}/{itens.length}</strong>.
                  Procedimentos sem mapeamento impedem o envio e podem ser corrigidos em{" "}
                  <strong>Tabela SIGTAP → Editar</strong>.
                </div>

                <div className="space-y-3">
                  {itens.map((it) => {
                    const qualAtual = it.resultado_qualitativo_codigo
                      ? chaveCodigo(
                          it.resultado_qualitativo_sistema ||
                            catalogo.urls.resultado_qualitativo_sistema,
                          it.resultado_qualitativo_codigo
                        )
                      : "";
                    const amostraAtual = it.tipo_amostra_codigo
                      ? chaveCodigo(
                          it.tipo_amostra_sistema || catalogo.urls.amostra_gal_sistema,
                          it.tipo_amostra_codigo
                        )
                      : "";
                    return (
                      <div
                        key={it.item_id}
                        className="rounded-2xl border border-sus-900/10 bg-white p-3 shadow-2xs"
                      >
                        <div className="mb-2 flex flex-wrap items-start justify-between gap-2 border-b border-sus-900/5 pb-2">
                          <div>
                            <p className="text-xs font-bold text-sus-950">
                              <span className="font-mono text-[10px] text-ink/50 mr-1">
                                {it.procedimento_codigo}
                              </span>
                              {it.procedimento_descricao}
                            </p>
                            <div className="mt-1 flex flex-wrap gap-1.5">
                              {it.loinc_codigo ? (
                                <span className="rounded bg-teal/10 px-1.5 py-0.5 text-[10px] font-bold text-teal-900">
                                  LOINC {it.loinc_codigo}
                                </span>
                              ) : null}
                              {it.gal_codigo ? (
                                <span className="rounded bg-teal/10 px-1.5 py-0.5 text-[10px] font-bold text-teal-900">
                                  GAL {it.gal_codigo}
                                </span>
                              ) : null}
                              {!it.loinc_codigo && !it.gal_codigo && (
                                <span className="rounded bg-red-100 px-1.5 py-0.5 text-[10px] font-bold text-red-800">
                                  Sem LOINC/GAL — mapeie no SIGTAP
                                </span>
                              )}
                            </div>
                          </div>
                        </div>

                        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                          <div>
                            <Label className="text-[11px] font-bold text-sus-950">
                              Tipo de resultado *
                            </Label>
                            <Select
                              value={it.resultado_tipo || ""}
                              onChange={(e) =>
                                atualizarItem(it.item_id, { resultado_tipo: e.target.value })
                              }
                              className="mt-1 text-xs"
                            >
                              <option value="">Não informado</option>
                              <option value="qualitativo">Qualitativo</option>
                              <option value="quantitativo">Quantitativo</option>
                            </Select>
                          </div>

                          {it.resultado_tipo === "quantitativo" && (
                            <>
                              <div>
                                <Label className="text-[11px] font-bold text-sus-950">
                                  Valor quantitativo *
                                </Label>
                                <Input
                                  type="number"
                                  step="any"
                                  value={it.resultado_quantidade ?? ""}
                                  onChange={(e) =>
                                    atualizarItem(it.item_id, {
                                      resultado_quantidade:
                                        e.target.value === ""
                                          ? null
                                          : Number(e.target.value),
                                    })
                                  }
                                  className="mt-1 text-xs"
                                />
                              </div>
                              <div>
                                <Label className="text-[11px] font-bold text-sus-950">
                                  Unidade de medida *
                                </Label>
                                <Input
                                  value={it.resultado_unidade || ""}
                                  onChange={(e) =>
                                    atualizarItem(it.item_id, {
                                      resultado_unidade: e.target.value,
                                    })
                                  }
                                  placeholder="Ex.: mg/dL, UI/mL"
                                  className="mt-1 text-xs"
                                />
                              </div>
                            </>
                          )}

                          {it.resultado_tipo === "qualitativo" && (
                            <div>
                              <Label className="text-[11px] font-bold text-sus-950">
                                Resultado qualitativo *
                              </Label>
                              <Select
                                value={qualAtual}
                                onChange={(e) => {
                                  const [sistema, codigo] = e.target.value
                                    ? e.target.value.split("|")
                                    : ["", ""];
                                  atualizarItem(it.item_id, {
                                    resultado_qualitativo_sistema: sistema,
                                    resultado_qualitativo_codigo: codigo,
                                  });
                                }}
                                className="mt-1 text-xs"
                              >
                                <option value="">Selecione…</option>
                                {catalogo.resultados_qualitativos.map((sis) => (
                                  <optgroup key={sis.sistema} label={sis.nome}>
                                    {sis.conceitos.map((c) => (
                                      <option
                                        key={`${sis.sistema}-${c.codigo}`}
                                        value={chaveCodigo(sis.sistema, c.codigo)}
                                      >
                                        {c.descricao || c.codigo}
                                      </option>
                                    ))}
                                  </optgroup>
                                ))}
                              </Select>
                            </div>
                          )}

                          {(it.resultado_tipo === "quantitativo" ||
                            it.resultado_tipo === "qualitativo") && (
                            <div>
                              <Label className="text-[11px] font-bold text-sus-950">
                                Interpretação {it.resultado_tipo === "quantitativo" ? "*" : "(opcional)"}
                              </Label>
                              <Select
                                value={it.interpretacao_codigo || ""}
                                onChange={(e) =>
                                  atualizarItem(it.item_id, {
                                    interpretacao_sistema:
                                      catalogo.urls.resultado_qualitativo_sistema,
                                    interpretacao_codigo: e.target.value,
                                  })
                                }
                                className="mt-1 text-xs"
                              >
                                <option value="">Não informada</option>
                                {catalogo.interpretacoes.map((c) => (
                                  <option key={c.codigo} value={c.codigo}>
                                    {c.descricao}
                                  </option>
                                ))}
                              </Select>
                            </div>
                          )}

                          <div>
                            <Label className="text-[11px] font-bold text-sus-950">
                              Método de análise *
                            </Label>
                            <Input
                              value={it.metodo_analise || ""}
                              onChange={(e) =>
                                atualizarItem(it.item_id, { metodo_analise: e.target.value })
                              }
                              placeholder="Ex.: Imunocromatografia"
                              className="mt-1 text-xs"
                            />
                          </div>

                          <div>
                            <Label className="text-[11px] font-bold text-sus-950">
                              Faixa de referência *
                            </Label>
                            <Input
                              value={it.faixa_referencia || ""}
                              onChange={(e) =>
                                atualizarItem(it.item_id, { faixa_referencia: e.target.value })
                              }
                              placeholder="Ex.: Não detectável"
                              className="mt-1 text-xs"
                            />
                          </div>

                          <div>
                            <Label className="text-[11px] font-bold text-sus-950">
                              Tipo de amostra *
                            </Label>
                            <Select
                              value={amostraAtual}
                              onChange={(e) => {
                                const [sistema, codigo] = e.target.value
                                  ? e.target.value.split("|")
                                  : ["", ""];
                                atualizarItem(it.item_id, {
                                  tipo_amostra_sistema: sistema,
                                  tipo_amostra_codigo: codigo,
                                });
                              }}
                              className="mt-1 text-xs"
                            >
                              <option value="">Selecione…</option>
                              <optgroup label="Tipo de Amostra GAL">
                                {catalogo.amostras
                                  .filter((a) =>
                                    a.sistema.endsWith("BRTipoAmostraGAL")
                                  )
                                  .map((a) => (
                                    <option
                                      key={`${a.sistema}-${a.codigo}`}
                                      value={chaveCodigo(a.sistema, a.codigo)}
                                    >
                                      {a.codigo} — {a.descricao}
                                    </option>
                                  ))}
                              </optgroup>
                              <optgroup label="HL7 v2-0487">
                                {catalogo.amostras
                                  .filter((a) => !a.sistema.endsWith("BRTipoAmostraGAL"))
                                  .map((a) => (
                                    <option
                                      key={`${a.sistema}-${a.codigo}`}
                                      value={chaveCodigo(a.sistema, a.codigo)}
                                    >
                                      {a.codigo} — {a.descricao}
                                    </option>
                                  ))}
                              </optgroup>
                            </Select>
                          </div>

                          <div>
                            <Label className="text-[11px] font-bold text-sus-950">
                              Patógeno (opcional)
                            </Label>
                            <Select
                              value={it.patogeno_codigo || ""}
                              onChange={(e) =>
                                atualizarItem(it.item_id, { patogeno_codigo: e.target.value })
                              }
                              className="mt-1 text-xs"
                            >
                              <option value="">Não informado</option>
                              {catalogo.patogenos.map((p) => (
                                <option key={p.codigo} value={p.codigo}>
                                  {p.codigo} — {p.descricao}
                                </option>
                              ))}
                            </Select>
                          </div>

                          <div className="sm:col-span-2">
                            <Label className="text-[11px] font-bold text-sus-950">
                              Nota adicional do exame (opcional)
                            </Label>
                            <Input
                              value={it.observacao || ""}
                              onChange={(e) =>
                                atualizarItem(it.item_id, { observacao: e.target.value })
                              }
                              placeholder="Observações que irão como Observation.note"
                              className="mt-1 text-xs"
                            />
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>

                {pendencias.length > 0 && (
                  <div className="rounded-2xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
                    <p className="mb-1 flex items-center gap-1.5 font-bold">
                      <AlertTriangle className="h-4 w-4 text-amber-700" />
                      Pendências para o envio à RNDS ({pendencias.length})
                    </p>
                    <ul className="list-disc space-y-1 pl-5">
                      {pendencias.map((p, i) => (
                        <li key={i}>{p}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </>
            )}
          </div>
        )}

        <div className="mt-5 flex items-center justify-end gap-2 border-t border-sus-900/10 pt-4">
          <Button variant="outline" onClick={onClose} disabled={salvando} className="text-xs">
            Fechar
          </Button>
          <Button
            onClick={salvar}
            disabled={carregando || salvando || !catalogo}
            className="bg-teal text-white hover:bg-teal/90 text-xs font-bold"
          >
            <Save className="mr-1.5 h-4 w-4" />
            {salvando ? "Salvando…" : "Salvar dados REL"}
          </Button>
        </div>
      </div>
    </div>
  );
}
