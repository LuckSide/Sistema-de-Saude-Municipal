import { useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  Bus,
  CalendarDays,
  Check,
  Pencil,
  Plus,
  Repeat2,
  Trash2,
  Users,
  X,
} from "lucide-react";
import {
  tfdAtualizarViagemRecorrente,
  tfdCriarViagemRecorrente,
  tfdDestinos,
  tfdExcluirViagemRecorrente,
  tfdGerarViagemRecorrente,
  tfdMotoristas,
  tfdVeiculos,
  tfdViagensRecorrentes,
  pagData,
  type Destino,
  type Motorista,
  type Paciente,
  type Veiculo,
  type ViagemRecorrente,
  type ViagemRecorrentePaciente,
} from "../services/api";
import { Button, Card, Input, Label, Select } from "./ui/primitives";
import { useConfirm } from "./ConfirmDialog";
import { useBackdropClose } from "../hooks/useBackdropClose";
import BuscaPacienteAutocomplete from "./BuscaPacienteAutocomplete";

type Props = {
  aberto: boolean;
  onFechar: () => void;
  onGerou?: () => void;
};

const FORM_VAZIO = {
  nome: "",
  destino: "",
  unidade: "",
  hora_saida: "05:00",
  hora_retorno: "",
  veiculo_id: "",
  motorista: "",
  motorista_id: "",
  departamento: "",
  finalidade: "consulta",
  ponto_saida: "Prefeitura Municipal de Guapé",
  observacoes: "",
  ativo: true,
};

export default function ViagensRecorrentesModal({ aberto, onFechar, onGerou }: Props) {
  const { confirmar } = useConfirm();
  const [lista, setLista] = useState<ViagemRecorrente[]>([]);
  const [veiculos, setVeiculos] = useState<Veiculo[]>([]);
  const [motoristas, setMotoristas] = useState<Motorista[]>([]);
  const [destinos, setDestinos] = useState<Destino[]>([]);
  const [carregando, setCarregando] = useState(false);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");

  const [editandoId, setEditandoId] = useState<number | null>(null);
  const [modoForm, setModoForm] = useState(false);
  const [form, setForm] = useState({ ...FORM_VAZIO });
  const [pacientes, setPacientes] = useState<ViagemRecorrentePaciente[]>([]);
  const [pacSel, setPacSel] = useState<Paciente | null>(null);
  const [datasGerar, setDatasGerar] = useState<Record<number, string>>({});

  const hoje = new Date().toISOString().slice(0, 10);
  const editando = modoForm;
  const backdrop = useBackdropClose({
    onClose: onFechar,
    aberto,
    isDirty: editando && Boolean(form.nome.trim() || form.destino.trim() || pacientes.length > 0),
  });
  const veiculoSelecionado = useMemo(
    () => veiculos.find((v) => String(v.id) === String(form.veiculo_id)),
    [veiculos, form.veiculo_id],
  );

  async function carregar() {
    setCarregando(true);
    setErro("");
    try {
      const [recs, v, m, d] = await Promise.all([
        tfdViagensRecorrentes(),
        tfdVeiculos().then((r) => pagData<Veiculo>(r)).catch(() => []),
        tfdMotoristas({ limit: 300 }).then((r) => pagData<Motorista>(r)).catch(() => []),
        tfdDestinos().then((r) => pagData<Destino>(r)).catch(() => []),
      ]);
      setLista(recs);
      setVeiculos(v);
      setMotoristas(m);
      setDestinos(d);
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Falha ao carregar viagens recorrentes.");
    } finally {
      setCarregando(false);
    }
  }

  useEffect(() => {
    if (aberto) {
      setModoForm(false);
      setEditandoId(null);
      carregar();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [aberto]);

  function novo() {
    setEditandoId(null);
    setModoForm(true);
    setForm({ ...FORM_VAZIO });
    setPacientes([]);
    setPacSel(null);
    setErro("");
    setOk("");
  }

  function voltarLista() {
    setModoForm(false);
    setEditandoId(null);
    setForm({ ...FORM_VAZIO });
    setPacientes([]);
    setPacSel(null);
    setErro("");
  }

  function abrirEdicao(rec: ViagemRecorrente) {
    setEditandoId(rec.id);
    setModoForm(true);
    setForm({
      nome: rec.nome,
      destino: rec.destino,
      unidade: rec.unidade || "",
      hora_saida: rec.hora_saida || "05:00",
      hora_retorno: rec.hora_retorno || "",
      veiculo_id: rec.veiculo_id ? String(rec.veiculo_id) : "",
      motorista: rec.motorista || "",
      motorista_id: rec.motorista_id ? String(rec.motorista_id) : "",
      departamento: rec.departamento || "",
      finalidade: rec.finalidade || "consulta",
      ponto_saida: rec.ponto_saida || "Prefeitura Municipal de Guapé",
      observacoes: rec.observacoes || "",
      ativo: rec.ativo !== false,
    });
    setPacientes(rec.pacientes || []);
    setPacSel(null);
    setErro("");
    setOk("");
  }

  function adicionarPaciente() {
    if (!pacSel?.id) return;
    if (pacientes.some((p) => p.paciente_id === pacSel.id)) {
      setErro("Paciente já adicionado ao modelo.");
      return;
    }
    setPacientes((atual) => [
      ...atual,
      {
        paciente_id: pacSel.id!,
        paciente_nome: pacSel.nome,
        paciente_cpf: pacSel.cpf,
        paciente_cns: pacSel.cns,
        paciente_prontuario: pacSel.codigo_prontuario,
        tratamento: "",
        unidade: form.unidade,
        hora_consulta: "",
        observacoes: "",
        acompanhante: false,
        acompanhante_id: null,
        acompanhante_nome: "",
        acompanhante_cpf: "",
      },
    ]);
    setPacSel(null);
    setErro("");
  }

  function atualizarPaciente(idx: number, campo: keyof ViagemRecorrentePaciente, valor: unknown) {
    setPacientes((atual) =>
      atual.map((p, i) => (i === idx ? { ...p, [campo]: valor } : p)),
    );
  }

  async function salvar() {
    setErro("");
    setOk("");
    if (!form.nome.trim() || !form.destino.trim()) {
      setErro("Informe o nome do modelo e o destino.");
      return;
    }
    if (pacientes.length === 0) {
      setErro("Adicione ao menos um paciente ao modelo.");
      return;
    }
    for (const p of pacientes) {
      if (p.acompanhante && p.acompanhante_id && p.acompanhante_id === p.paciente_id) {
        setErro(`O acompanhante de ${p.paciente_nome || "um paciente"} não pode ser o próprio paciente.`);
        return;
      }
      if (p.acompanhante && !p.acompanhante_id && !(p.acompanhante_nome || "").trim()) {
        setErro(`Busque ou informe o acompanhante para ${p.paciente_nome || "o paciente"} selecionado.`);
        return;
      }
    }
    setSalvando(true);
    try {
      const pacientesNormalizados = pacientes.map((p) => ({
        ...p,
        acompanhante: Boolean(p.acompanhante),
        acompanhante_id: p.acompanhante ? (p.acompanhante_id ?? null) : null,
        acompanhante_nome: p.acompanhante ? (p.acompanhante_nome || "").trim() : "",
        acompanhante_cpf: p.acompanhante ? (p.acompanhante_cpf || "").replace(/\D/g, "").slice(0, 11) : "",
      }));
      const payload = {
        ...form,
        veiculo_id: form.veiculo_id ? Number(form.veiculo_id) : null,
        motorista_id: form.motorista_id ? Number(form.motorista_id) : null,
        destino: form.destino.trim().toUpperCase(),
        pacientes: pacientesNormalizados,
      };
      if (editandoId) {
        await tfdAtualizarViagemRecorrente(editandoId, payload);
        setOk("Modelo atualizado.");
      } else {
        await tfdCriarViagemRecorrente(payload);
        setOk("Modelo criado.");
      }
      voltarLista();
      await carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Falha ao salvar viagem recorrente.");
    } finally {
      setSalvando(false);
    }
  }

  async function excluir(rec: ViagemRecorrente) {
    const okc = await confirmar({
      titulo: `Excluir modelo ${rec.nome}`,
      descricao: "O modelo deixa de aparecer, mas as viagens já geradas são preservadas.",
      textoConfirmar: "Sim, Excluir",
      variante: "danger",
    });
    if (!okc) return;
    try {
      await tfdExcluirViagemRecorrente(rec.id);
      await carregar();
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Falha ao excluir modelo.");
    }
  }

  async function gerar(rec: ViagemRecorrente) {
    const data = datasGerar[rec.id] || hoje;
    try {
      const r = await tfdGerarViagemRecorrente(rec.id, { data_viagem: data });
      setOk(r.mensagem);
      onGerou?.();
    } catch (e: any) {
      setErro(e?.response?.data?.detail || "Falha ao gerar viagem.");
    }
  }

  if (!aberto) return null;

  return (
    <div className="fixed inset-0 z-[70] grid place-items-center bg-sus-950/60 p-4" {...backdrop}>
      <div
        className="max-h-[92vh] w-full max-w-5xl overflow-y-auto rounded-2xl bg-white p-5 shadow-card"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between gap-2">
          <div>
            <p className="flex items-center gap-2 font-display text-lg font-bold text-sus-950">
              <Repeat2 className="h-5 w-5 text-teal" /> Viagens Recorrentes
            </p>
            <p className="mt-0.5 text-xs text-ink/60">
              Modelos reutilizáveis com destino, horários, veículo/motorista e pacientes pré-definidos.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {editando && (
              <Button variant="outline" onClick={voltarLista} className="gap-1.5">
                <ArrowLeft className="h-4 w-4" /> Voltar à lista
              </Button>
            )}
            <Button onClick={novo} className="gap-1.5">
              <Plus className="h-4 w-4" /> Novo modelo
            </Button>
            <button onClick={onFechar} className="rounded-lg p-2 text-ink/50 hover:bg-sand" aria-label="Fechar">
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {erro && <p className="mb-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
        {ok && <p className="mb-3 rounded-xl bg-teal/10 px-3 py-2 text-sm text-teal">{ok}</p>}

        {editando ? (
          <div className="space-y-4">
            <Card className="p-4 border-sus-900/10">
              <p className="mb-3 text-sm font-bold text-sus-950">
                {editandoId ? `Editar modelo #${editandoId}` : "Novo modelo de viagem"}
              </p>
              <div className="grid gap-3 md:grid-cols-3">
                <div className="md:col-span-2">
                  <Label>Nome do modelo *</Label>
                  <Input
                    value={form.nome}
                    onChange={(e) => setForm({ ...form, nome: e.target.value })}
                    placeholder="Ex.: Hemodiálise — segunda-feira"
                  />
                </div>
                <div>
                  <Label>Destino *</Label>
                  <Select
                    value={form.destino}
                    onChange={(e) => setForm({ ...form, destino: e.target.value })}
                  >
                    <option value="">Selecionar…</option>
                    {destinos.filter((d) => d.ativo).map((d) => (
                      <option key={d.id} value={d.nome_destino}>
                        {d.nome_destino}
                      </option>
                    ))}
                    {form.destino && !destinos.some((d) => d.nome_destino === form.destino) && (
                      <option value={form.destino}>{form.destino} (atual)</option>
                    )}
                  </Select>
                </div>
                <div>
                  <Label>Unidade / Hospital</Label>
                  <Input
                    value={form.unidade}
                    onChange={(e) => setForm({ ...form, unidade: e.target.value })}
                  />
                </div>
                <div>
                  <Label>Hora de saída</Label>
                  <Input
                    type="time"
                    value={form.hora_saida}
                    onChange={(e) => setForm({ ...form, hora_saida: e.target.value })}
                  />
                </div>
                <div>
                  <Label>Hora de retorno</Label>
                  <Input
                    type="time"
                    value={form.hora_retorno}
                    onChange={(e) => setForm({ ...form, hora_retorno: e.target.value })}
                  />
                </div>
                <div>
                  <Label>Veículo</Label>
                  <Select
                    value={form.veiculo_id}
                    onChange={(e) => setForm({ ...form, veiculo_id: e.target.value })}
                  >
                    <option value="">A definir</option>
                    {veiculos.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.placa} · {v.modelo || "Veículo"} ({v.capacidade} pax)
                      </option>
                    ))}
                  </Select>
                </div>
                <div>
                  <Label>Motorista</Label>
                  <Select
                    value={form.motorista_id}
                    onChange={(e) => {
                      const m = motoristas.find((x) => String(x.id) === e.target.value);
                      setForm({ ...form, motorista_id: e.target.value, motorista: m?.nome || form.motorista });
                    }}
                  >
                    <option value="">A definir</option>
                    {motoristas.map((m) => (
                      <option key={m.id} value={m.id}>{m.nome}</option>
                    ))}
                  </Select>
                </div>
                <div>
                  <Label>Departamento</Label>
                  <Input
                    value={form.departamento}
                    onChange={(e) => setForm({ ...form, departamento: e.target.value })}
                  />
                </div>
                <div className="md:col-span-3">
                  <Label>Observações</Label>
                  <Input
                    value={form.observacoes}
                    onChange={(e) => setForm({ ...form, observacoes: e.target.value })}
                  />
                </div>
              </div>
              {veiculoSelecionado && (
                <p className="mt-2 text-xs text-ink/55">
                  Capacidade: {veiculoSelecionado.capacidade} assento(s) · {pacientes.length} paciente(s)
                  {pacientes.some((p) => p.acompanhante) ? " + acompanhantes" : ""}.
                </p>
              )}
            </Card>

            <Card className="p-4 border-sus-900/10">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <p className="flex items-center gap-1.5 text-sm font-bold text-sus-950">
                  <Users className="h-4 w-4 text-teal" /> Pacientes do modelo ({pacientes.length})
                </p>
                <div className="flex items-end gap-2">
                  <BuscaPacienteAutocomplete
                    pacienteId={pacSel?.id || ""}
                    onSelect={setPacSel}
                    label="Adicionar paciente"
                    placeholder="Nome, CPF, CNS ou prontuário…"
                  />
                  <Button onClick={adicionarPaciente} disabled={!pacSel} className="gap-1">
                    <Plus className="h-4 w-4" /> Adicionar
                  </Button>
                </div>
              </div>
              <div className="space-y-2">
                {pacientes.map((p, idx) => (
                  <div key={p.paciente_id} className="rounded-xl border border-sus-900/10 bg-sand/20 p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-sus-950">{p.paciente_nome || `Paciente #${p.paciente_id}`}</span>
                      <span className="text-xs text-ink/50">{p.paciente_cpf || ""}</span>
                      <button
                        type="button"
                        onClick={() => setPacientes((atual) => atual.filter((_, i) => i !== idx))}
                        className="ml-auto rounded p-1 text-red-600 hover:bg-red-50"
                        title="Remover paciente do modelo"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                    <div className="mt-2 grid gap-2 md:grid-cols-3">
                      <div>
                        <Label className="text-[11px]">Tratamento</Label>
                        <Input
                          value={p.tratamento}
                          onChange={(e) => atualizarPaciente(idx, "tratamento", e.target.value)}
                          className="h-8 text-xs"
                        />
                      </div>
                      <div>
                        <Label className="text-[11px]">Hora da consulta</Label>
                        <Input
                          type="time"
                          value={p.hora_consulta}
                          onChange={(e) => atualizarPaciente(idx, "hora_consulta", e.target.value)}
                          className="h-8 text-xs"
                        />
                      </div>
                      <div>
                        <Label className="text-[11px]">Observações</Label>
                        <Input
                          value={p.observacoes}
                          onChange={(e) => atualizarPaciente(idx, "observacoes", e.target.value)}
                          className="h-8 text-xs"
                        />
                      </div>
                    </div>

                    <div className="mt-2.5 space-y-2">
                      <label className="inline-flex items-center gap-2 text-xs font-semibold text-sus-950 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={Boolean(p.acompanhante)}
                          onChange={(e) => {
                            const marcado = e.target.checked;
                            setPacientes((atual) =>
                              atual.map((item, i) =>
                                i === idx
                                  ? {
                                      ...item,
                                      acompanhante: marcado,
                                      ...(marcado
                                        ? {}
                                        : {
                                            acompanhante_id: null,
                                            acompanhante_nome: "",
                                            acompanhante_cpf: "",
                                          }),
                                    }
                                  : item,
                              ),
                            );
                          }}
                          className="h-4 w-4 accent-teal"
                        />
                        Com acompanhante
                      </label>

                      {p.acompanhante && (
                        <div className="grid gap-2.5 rounded-xl border border-teal/30 bg-teal/5 p-3 md:grid-cols-2">
                          <div className="md:col-span-2">
                            <BuscaPacienteAutocomplete
                              pacienteId={p.acompanhante_id ? String(p.acompanhante_id) : ""}
                              onSelect={(acomp) => {
                                if (acomp && acomp.id === p.paciente_id) {
                                  setErro("O acompanhante não pode ser o próprio paciente.");
                                  return;
                                }
                                setErro("");
                                setPacientes((atual) =>
                                  atual.map((item, i) =>
                                    i === idx
                                      ? acomp
                                        ? {
                                            ...item,
                                            acompanhante: true,
                                            acompanhante_id: acomp.id!,
                                            acompanhante_nome: acomp.nome,
                                            acompanhante_cpf: (acomp.cpf || "").replace(/\D/g, "").slice(0, 11),
                                          }
                                        : {
                                            ...item,
                                            acompanhante_id: null,
                                          }
                                      : item,
                                  ),
                                );
                              }}
                              label="Buscar acompanhante no sistema"
                              obrigatorio={false}
                              placeholder="Buscar acompanhante por nome, CPF ou CNS…"
                            />
                          </div>
                          <div>
                            <Label className="text-[11px]">Nome completo do acompanhante</Label>
                            <Input
                              value={p.acompanhante_nome || ""}
                              onChange={(e) => atualizarPaciente(idx, "acompanhante_nome", e.target.value)}
                              placeholder="Nome do acompanhante"
                              className="h-8 text-xs"
                            />
                          </div>
                          <div>
                            <Label className="text-[11px]">CPF do acompanhante</Label>
                            <Input
                              value={p.acompanhante_cpf || ""}
                              onChange={(e) =>
                                atualizarPaciente(
                                  idx,
                                  "acompanhante_cpf",
                                  e.target.value.replace(/\D/g, "").slice(0, 11),
                                )
                              }
                              placeholder="Somente números"
                              className="h-8 text-xs"
                            />
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                ))}
                {pacientes.length === 0 && (
                  <p className="rounded-xl bg-sand/40 px-3 py-4 text-center text-xs text-ink/55">
                    Nenhum paciente no modelo. Busque e adicione acima.
                  </p>
                )}
              </div>
            </Card>

            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={voltarLista}>Cancelar</Button>
              <Button onClick={salvar} disabled={salvando} className="gap-1.5">
                <Check className="h-4 w-4" /> {salvando ? "Salvando…" : "Salvar modelo"}
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            {carregando && <p className="text-sm text-ink/55">Carregando modelos…</p>}
            {!carregando && lista.length === 0 && (
              <p className="rounded-xl bg-sand/40 px-4 py-8 text-center text-sm text-ink/55">
                Nenhum modelo cadastrado. Clique em “Novo modelo”.
              </p>
            )}
            {lista.map((rec) => (
              <Card key={rec.id} className="p-4 border-sus-900/10">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <p className="flex items-center gap-2 font-display text-sm font-bold text-sus-950">
                      <Bus className="h-4 w-4 text-teal" /> {rec.nome}
                    </p>
                    <p className="mt-0.5 text-xs text-ink/65">
                      {rec.destino} · {rec.hora_saida}
                      {rec.hora_retorno ? ` → ${rec.hora_retorno}` : ""} · {rec.pacientes.length} paciente(s)
                    </p>
                    <p className="mt-0.5 text-[11px] text-ink/55">
                      {rec.veiculo_placa ? `Veículo ${rec.veiculo_placa}` : "Veículo a definir"}
                      {rec.motorista ? ` · ${rec.motorista}` : ""}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-end gap-2">
                    <div>
                      <Label className="text-[10px] uppercase text-ink/45">Gerar para</Label>
                      <Input
                        type="date"
                        value={datasGerar[rec.id] || hoje}
                        min={hoje}
                        onChange={(e) =>
                          setDatasGerar((atual) => ({ ...atual, [rec.id]: e.target.value }))
                        }
                        className="h-9 text-xs"
                      />
                    </div>
                    <Button onClick={() => gerar(rec)} className="h-9 gap-1.5 text-xs">
                      <CalendarDays className="h-3.5 w-3.5" /> Gerar viagem
                    </Button>
                    <Button
                      variant="outline"
                      onClick={() => abrirEdicao(rec)}
                      className="h-9 gap-1.5 text-xs"
                    >
                      <Pencil className="h-3.5 w-3.5" /> Editar
                    </Button>
                    <button
                      onClick={() => excluir(rec)}
                      className="rounded-lg p-2 text-red-600 hover:bg-red-50"
                      title="Excluir modelo"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              </Card>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
