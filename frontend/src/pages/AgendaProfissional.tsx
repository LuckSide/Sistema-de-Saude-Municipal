import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CalendarCheck,
  CalendarDays,
  CheckCircle2,
  Plus,
  RefreshCw,
  Search,
  Stethoscope,
  Trash2,
  UserCheck,
  X,
  XCircle,
} from "lucide-react";
import {
  alterarStatusAgendamentoProfissional,
  buscarProcedimentosSigtapProducao,
  criarAgendaProfissional,
  excluirAgendaProfissional,
  fetchMedicos,
  fetchUnidadesSaude,
  horariosAgendaProfissional,
  listarAgendasProfissionais,
  listarAgendamentosProfissionais,
  marcarAgendamentoProfissional,
  msgErro,
  pagData,
  recepcionarAgendamentoProfissional,
  tfdPacientes,
  type AgendaProfissionalConfig,
  type AgendamentoProfissional,
  type HorarioAgenda,
  type Medico,
  type Paciente,
  type ProcedimentoSigtapItem,
  type UnidadeSaude,
} from "../services/api";
import { Button, Card, Input, Label, Select } from "../components/ui/primitives";

const DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"];

function hojeISO(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function fmtData(iso?: string): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-");
  return y && m && d ? `${d}/${m}/${y}` : iso;
}

export default function AgendaProfissional() {
  const [medicos, setMedicos] = useState<Medico[]>([]);
  const [unidades, setUnidades] = useState<UnidadeSaude[]>([]);
  const [data, setData] = useState(hojeISO());
  const [medicoId, setMedicoId] = useState("");
  const [unidadeFiltro, setUnidadeFiltro] = useState("");
  const [agendas, setAgendas] = useState<AgendaProfissionalConfig[]>([]);
  const [agendasModal, setAgendasModal] = useState<AgendaProfissionalConfig[]>([]);
  const [agendamentos, setAgendamentos] = useState<AgendamentoProfissional[]>([]);
  const [carregando, setCarregando] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState("");
  const [aba, setAba] = useState<"dia" | "config">("dia");

  // Form de agenda
  const [modalAgenda, setModalAgenda] = useState(false);
  const [agMedico, setAgMedico] = useState("");
  const [agUnidade, setAgUnidade] = useState("");
  const [agDia, setAgDia] = useState("0");
  const [agInicio, setAgInicio] = useState("08:00");
  const [agFim, setAgFim] = useState("12:00");
  const [agDuracao, setAgDuracao] = useState("30");
  const [agProc, setAgProc] = useState<ProcedimentoSigtapItem | null>(null);
  const [buscaAgProc, setBuscaAgProc] = useState("");
  const [sugestoesAgProc, setSugestoesAgProc] = useState<ProcedimentoSigtapItem[]>([]);
  const [agCbo, setAgCbo] = useState("");
  const [salvandoAgenda, setSalvandoAgenda] = useState(false);

  // Form de marcação
  const [modalMarcar, setModalMarcar] = useState(false);
  const [marcMedico, setMarcMedico] = useState("");
  const [marcUnidade, setMarcUnidade] = useState("");
  const [marcData, setMarcData] = useState(hojeISO());
  const [horarios, setHorarios] = useState<HorarioAgenda[]>([]);
  const [horaSel, setHoraSel] = useState("");
  const [buscaPac, setBuscaPac] = useState("");
  const [pacientes, setPacientes] = useState<Paciente[]>([]);
  const [pacienteId, setPacienteId] = useState("");
  const [procMarc, setProcMarc] = useState<ProcedimentoSigtapItem | null>(null);
  const [buscaProcMarc, setBuscaProcMarc] = useState("");
  const [sugestoesProcMarc, setSugestoesProcMarc] = useState<ProcedimentoSigtapItem[]>([]);
  const [cid10, setCid10] = useState("");
  const [servicoCodigo, setServicoCodigo] = useState("");
  const [classificacaoCodigo, setClassificacaoCodigo] = useState("");
  const [obsMarc, setObsMarc] = useState("");
  const [salvandoMarc, setSalvandoMarc] = useState(false);
  const [recepcionando, setRecepcionando] = useState<number | null>(null);

  const carregar = useCallback(async () => {
    setCarregando(true);
    setErro("");
    try {
      const [ags, lista] = await Promise.all([
        listarAgendasProfissionais({
          medico_id: medicoId ? Number(medicoId) : undefined,
          unidade_saude_id: unidadeFiltro ? Number(unidadeFiltro) : undefined,
        }),
        listarAgendamentosProfissionais({
          data_de: data,
          data_ate: data,
          medico_id: medicoId ? Number(medicoId) : undefined,
          unidade_saude_id: unidadeFiltro ? Number(unidadeFiltro) : undefined,
        }),
      ]);
      setAgendas(ags);
      setAgendamentos(lista);
    } catch (e) {
      setErro(msgErro(e, "Falha ao carregar agenda profissional."));
    } finally {
      setCarregando(false);
    }
  }, [data, medicoId, unidadeFiltro]);

  useEffect(() => {
    Promise.all([fetchMedicos({ somente_ativos: true }), fetchUnidadesSaude({ somente_ativas: true })])
      .then(([m, u]) => {
        setMedicos(m);
        setUnidades(u);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    carregar();
  }, [carregar]);

  useEffect(() => {
    if (!buscaPac.trim()) {
      setPacientes([]);
      return;
    }
    const t = setTimeout(() => {
      tfdPacientes(buscaPac.trim(), 1, 20)
        .then((r) => setPacientes(pagData<Paciente>(r)))
        .catch(() => setPacientes([]));
    }, 250);
    return () => clearTimeout(t);
  }, [buscaPac]);

  useEffect(() => {
    if (!buscaAgProc.trim()) {
      setSugestoesAgProc([]);
      return;
    }
    const t = setTimeout(() => {
      buscarProcedimentosSigtapProducao(buscaAgProc.trim(), agCbo || undefined)
        .then(setSugestoesAgProc)
        .catch(() => setSugestoesAgProc([]));
    }, 250);
    return () => clearTimeout(t);
  }, [buscaAgProc, agCbo]);

  useEffect(() => {
    if (!buscaProcMarc.trim()) {
      setSugestoesProcMarc([]);
      return;
    }
    const t = setTimeout(() => {
      buscarProcedimentosSigtapProducao(buscaProcMarc.trim())
        .then(setSugestoesProcMarc)
        .catch(() => setSugestoesProcMarc([]));
    }, 250);
    return () => clearTimeout(t);
  }, [buscaProcMarc]);

  const agendasDoDia = useMemo(() => {
    if (!marcMedico) return [];
    const semana = new Date(`${marcData}T12:00:00`).getDay();
    const diaSemana = (semana + 6) % 7; // segunda=0
    return agendasModal.filter(
      (a) =>
        String(a.medico_id) === String(marcMedico) &&
        (!marcUnidade || String(a.unidade_saude_id) === String(marcUnidade)) &&
        a.dia_semana === diaSemana &&
        a.ativo,
    );
  }, [agendasModal, marcMedico, marcData, marcUnidade]);

  async function carregarHorarios() {
    if (!marcMedico || !marcData) return;
    try {
      const h = await horariosAgendaProfissional(
        Number(marcMedico),
        marcData,
        marcUnidade ? Number(marcUnidade) : undefined,
      );
      setHorarios(h);
      if (!h.some((x) => x.hora === horaSel)) setHoraSel(h[0]?.hora || "");
    } catch {
      setHorarios([]);
      setHoraSel("");
    }
  }

  useEffect(() => {
    if (!modalMarcar || !marcMedico) {
      setAgendasModal([]);
      return;
    }
    listarAgendasProfissionais({
      medico_id: Number(marcMedico),
      unidade_saude_id: marcUnidade ? Number(marcUnidade) : undefined,
      somente_ativas: true,
    })
      .then(setAgendasModal)
      .catch(() => setAgendasModal([]));
    carregarHorarios();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modalMarcar, marcMedico, marcData, marcUnidade]);

  function abrirNovaAgenda() {
    setAgMedico(medicoId || (medicos[0]?.id ? String(medicos[0].id) : ""));
    setAgUnidade(unidadeFiltro || (unidades[0]?.id ? String(unidades[0].id) : ""));
    setAgDia("0");
    setAgInicio("08:00");
    setAgFim("12:00");
    setAgDuracao("30");
    setAgCbo("");
    setAgProc(null);
    setBuscaAgProc("");
    setSugestoesAgProc([]);
    setModalAgenda(true);
  }

  async function salvarAgenda() {
    if (!agMedico || !agUnidade) {
      setErro("Selecione profissional e unidade.");
      return;
    }
    if (agFim <= agInicio) {
      setErro("Horário final deve ser maior que o inicial.");
      return;
    }
    setSalvandoAgenda(true);
    setErro("");
    try {
      await criarAgendaProfissional({
        medico_id: Number(agMedico),
        unidade_saude_id: Number(agUnidade),
        dia_semana: Number(agDia),
        hora_inicio: agInicio,
        hora_fim: agFim,
        duracao_minutos: Number(agDuracao) || 30,
        procedimento_id: agProc?.id ?? null,
        cbo_codigo: agCbo,
        ativo: true,
        observacoes: "",
      });
      setModalAgenda(false);
      setOk("Agenda criada com sucesso.");
      await carregar();
    } catch (e) {
      setErro(msgErro(e, "Falha ao criar agenda."));
    } finally {
      setSalvandoAgenda(false);
    }
  }

  async function removerAgenda(a: AgendaProfissionalConfig) {
    if (!window.confirm(`Desativar a agenda de ${a.medico_nome || "profissional"} (${DIAS[a.dia_semana]} ${a.hora_inicio}-${a.hora_fim})?`)) return;
    try {
      await excluirAgendaProfissional(a.id);
      setOk("Agenda desativada.");
      await carregar();
    } catch (e) {
      setErro(msgErro(e, "Falha ao desativar agenda."));
    }
  }

  function abrirMarcacao() {
    const med = medicoId || (medicos[0]?.id ? String(medicos[0].id) : "");
    setMarcMedico(med);
    setMarcUnidade(unidadeFiltro || (unidades[0]?.id ? String(unidades[0].id) : ""));
    setMarcData(data || hojeISO());
    setHoraSel("");
    setBuscaPac("");
    setPacientes([]);
    setPacienteId("");
    setProcMarc(null);
    setBuscaProcMarc("");
    setSugestoesProcMarc([]);
    setCid10("");
    setServicoCodigo("");
    setClassificacaoCodigo("");
    setObsMarc("");
    setModalMarcar(true);
  }

  async function salvarMarcacao() {
    if (!marcMedico || !marcUnidade || !pacienteId || !marcData || !horaSel) {
      setErro("Profissional, unidade, paciente, data e horário são obrigatórios.");
      return;
    }
    const proc = procMarc || agendasDoDia.find((a) => a.procedimento_id)?.procedimento_id;
    if (!proc) {
      setErro("Selecione um procedimento SIGTAP para a consulta.");
      return;
    }
    const agenda =
      agendasDoDia.find((a) => a.hora_inicio <= horaSel && a.hora_fim > horaSel) ||
      agendasDoDia[0];
    setSalvandoMarc(true);
    setErro("");
    try {
      await marcarAgendamentoProfissional({
        agenda_id: agenda?.id ?? null,
        medico_id: Number(marcMedico),
        unidade_saude_id: Number(marcUnidade),
        paciente_id: Number(pacienteId),
        data: marcData,
        hora: horaSel,
        procedimento_id: typeof proc === "number" ? proc : procMarc?.id ?? null,
        cbo_codigo: agenda?.cbo_codigo || "",
        cid10: cid10.trim(),
        servico_codigo: servicoCodigo.trim(),
        classificacao_codigo: classificacaoCodigo.trim(),
        observacoes: obsMarc.trim(),
      });
      setModalMarcar(false);
      setOk("Consulta agendada com sucesso.");
      setData(marcData);
      await carregar();
    } catch (e) {
      setErro(msgErro(e, "Falha ao agendar consulta."));
    } finally {
      setSalvandoMarc(false);
    }
  }

  async function recepcionar(a: AgendamentoProfissional) {
    setRecepcionando(a.id);
    setErro("");
    setOk("");
    try {
      const r = await recepcionarAgendamentoProfissional(a.id);
      setOk(
        r.ja_faturado
          ? `Atendimento de ${a.paciente_nome} já estava faturado (produção #${r.producao_id}).`
          : `Paciente ${a.paciente_nome} recepcionado e BPA lançado automaticamente (produção #${r.producao_id}).`,
      );
      await carregar();
    } catch (e) {
      setErro(msgErro(e, "Falha ao recepcionar e faturar o atendimento."));
    } finally {
      setRecepcionando(null);
    }
  }

  async function mudarStatus(a: AgendamentoProfissional, status: "faltou" | "cancelado") {
    if (!window.confirm(`Marcar ${a.paciente_nome} como ${status === "faltou" ? "falta" : "cancelado"}?`)) return;
    try {
      await alterarStatusAgendamentoProfissional(a.id, status);
      setOk("Status atualizado.");
      await carregar();
    } catch (e) {
      setErro(msgErro(e, "Falha ao atualizar status."));
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 font-display text-xl font-bold text-sus-950">
            <CalendarCheck className="h-5 w-5 text-teal" /> Agendamentos para Profissionais
          </h2>
          <p className="text-xs text-ink/60">
            Configure a agenda do profissional, marque consultas e fature automaticamente no BPA ao recepcionar.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" onClick={abrirNovaAgenda}>
            <CalendarDays className="h-4 w-4" /> Configurar agenda
          </Button>
          <Button onClick={abrirMarcacao} className="!bg-teal !text-sus-950">
            <Plus className="h-4 w-4" /> Marcar consulta
          </Button>
        </div>
      </div>

      <Card className="p-4">
        <div className="grid gap-3 md:grid-cols-5">
          <div>
            <Label>Data</Label>
            <Input type="date" value={data} onChange={(e) => setData(e.target.value)} />
          </div>
          <div>
            <Label>Profissional</Label>
            <Select value={medicoId} onChange={(e) => setMedicoId(e.target.value)}>
              <option value="">Todos</option>
              {medicos.map((m) => (
                <option key={m.id} value={m.id}>{m.nome}</option>
              ))}
            </Select>
          </div>
          <div>
            <Label>Unidade</Label>
            <Select value={unidadeFiltro} onChange={(e) => setUnidadeFiltro(e.target.value)}>
              <option value="">Todas</option>
              {unidades.map((u) => (
                <option key={u.id} value={u.id}>{u.nome}</option>
              ))}
            </Select>
          </div>
          <div className="flex items-end">
            <div className="inline-flex w-full rounded-xl border border-sus-900/15 bg-sand/40 p-0.5">
              <button
                type="button"
                onClick={() => setAba("dia")}
                className={`flex-1 rounded-lg px-3 py-2 text-xs font-bold ${aba === "dia" ? "bg-white text-sus-950 shadow-xs" : "text-sus-900/60"}`}
              >
                Agenda do dia
              </button>
              <button
                type="button"
                onClick={() => setAba("config")}
                className={`flex-1 rounded-lg px-3 py-2 text-xs font-bold ${aba === "config" ? "bg-white text-sus-950 shadow-xs" : "text-sus-900/60"}`}
              >
                Configurações
              </button>
            </div>
          </div>
          <div className="flex items-end">
            <Button variant="outline" onClick={carregar} disabled={carregando} className="w-full">
              <RefreshCw className={`h-4 w-4 ${carregando ? "animate-spin" : ""}`} /> Atualizar
            </Button>
          </div>
        </div>
      </Card>

      {erro && <p className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{erro}</p>}
      {ok && <p className="rounded-xl bg-teal/10 px-3 py-2 text-sm font-semibold text-teal">{ok}</p>}

      {aba === "dia" ? (
        <Card className="overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sus-900/10 px-4 py-3">
            <p className="font-display text-sm font-bold text-sus-950">
              Consultas de {fmtData(data)} · {agendamentos.length}
            </p>
            <span className="text-xs text-ink/55">
              Recepção gera o registro BPA conforme o procedimento SIGTAP vinculado.
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[980px] text-left text-sm">
              <thead>
                <tr className="border-b border-sus-900/10 bg-sand/50 text-[11px] uppercase text-sus-900/60">
                  <th className="px-4 py-2.5">Hora</th>
                  <th className="px-4 py-2.5">Paciente</th>
                  <th className="px-4 py-2.5">Contato</th>
                  <th className="px-4 py-2.5">Profissional / Unidade</th>
                  <th className="px-4 py-2.5">Procedimento SIGTAP</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5 text-right">Ações</th>
                </tr>
              </thead>
              <tbody>
                {carregando ? (
                  <tr><td colSpan={7} className="px-4 py-10 text-center text-xs text-ink/50">Carregando agenda…</td></tr>
                ) : agendamentos.length === 0 ? (
                  <tr><td colSpan={7} className="px-4 py-10 text-center text-xs text-ink/50">Nenhuma consulta marcada para esta data.</td></tr>
                ) : agendamentos.map((a) => (
                  <tr key={a.id} className="border-b border-sus-900/5 last:border-0 hover:bg-sand/20">
                    <td className="px-4 py-3 font-mono font-bold text-sus-950">{a.hora}</td>
                    <td className="px-4 py-3">
                      <p className="font-semibold text-sus-950">{a.paciente_nome}</p>
                      <p className="text-[11px] text-ink/55">{a.paciente_cpf || a.paciente_cns || "—"}</p>
                    </td>
                    <td className="px-4 py-3 text-xs font-semibold text-teal-800">{a.paciente_telefone || "—"}</td>
                    <td className="px-4 py-3">
                      <p className="font-semibold">{a.medico_nome || "—"}</p>
                      <p className="text-[11px] text-ink/55">{a.unidade_nome || "—"}</p>
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-mono text-xs font-bold text-sus-900">{a.procedimento_codigo || "—"}</p>
                      <p className="max-w-xs truncate text-[11px] text-ink/60" title={a.procedimento_nome}>{a.procedimento_nome || "—"}</p>
                    </td>
                    <td className="px-4 py-3">
                      <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                        a.status === "recepcionado" ? "bg-emerald-100 text-emerald-800"
                          : a.status === "faltou" ? "bg-amber-100 text-amber-800"
                          : a.status === "cancelado" ? "bg-red-100 text-red-700"
                          : "bg-sus-900/10 text-sus-900"
                      }`}>
                        {a.status}
                      </span>
                      {a.producao_id && (
                        <p className="mt-1 text-[10px] font-bold text-emerald-700">BPA #{a.producao_id}</p>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center justify-end gap-1.5">
                        {a.status === "agendado" || a.status === "recepcionado" ? (
                          <Button
                            size="sm"
                            onClick={() => recepcionar(a)}
                            disabled={recepcionando === a.id || Boolean(a.producao_id)}
                            className="!bg-teal !text-sus-950 text-xs"
                            title={a.producao_id ? "Atendimento já faturado" : "Recepcionar e lançar BPA"}
                          >
                            <UserCheck className="h-3.5 w-3.5" />
                            {a.producao_id ? "Faturado" : recepcionando === a.id ? "Recepcionando…" : "Recepcionar"}
                          </Button>
                        ) : null}
                        {!a.producao_id && a.status === "agendado" && (
                          <>
                            <button
                              onClick={() => mudarStatus(a, "faltou")}
                              className="rounded-lg p-1.5 text-amber-700 hover:bg-amber-50"
                              title="Registrar falta"
                            >
                              <XCircle className="h-4 w-4" />
                            </button>
                            <button
                              onClick={() => mudarStatus(a, "cancelado")}
                              className="rounded-lg p-1.5 text-red-600 hover:bg-red-50"
                              title="Cancelar consulta"
                            >
                              <X className="h-4 w-4" />
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <div className="border-b border-sus-900/10 px-4 py-3">
            <p className="font-display text-sm font-bold text-sus-950">Agendas configuradas · {agendas.length}</p>
            <p className="text-xs text-ink/55">Cada faixa gera horários disponíveis automaticamente conforme a duração.</p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-left text-sm">
              <thead>
                <tr className="border-b border-sus-900/10 bg-sand/50 text-[11px] uppercase text-sus-900/60">
                  <th className="px-4 py-2.5">Profissional</th>
                  <th className="px-4 py-2.5">Unidade</th>
                  <th className="px-4 py-2.5">Dia</th>
                  <th className="px-4 py-2.5">Faixa</th>
                  <th className="px-4 py-2.5">Duração</th>
                  <th className="px-4 py-2.5">Procedimento padrão</th>
                  <th className="px-4 py-2.5 text-right">Ação</th>
                </tr>
              </thead>
              <tbody>
                {agendas.length === 0 ? (
                  <tr><td colSpan={7} className="px-4 py-10 text-center text-xs text-ink/50">Nenhuma agenda configurada.</td></tr>
                ) : agendas.map((a) => (
                  <tr key={a.id} className="border-b border-sus-900/5 last:border-0">
                    <td className="px-4 py-3 font-semibold">{a.medico_nome || `#${a.medico_id}`}</td>
                    <td className="px-4 py-3">{a.unidade_nome || `#${a.unidade_saude_id}`}</td>
                    <td className="px-4 py-3">{DIAS[a.dia_semana]}</td>
                    <td className="px-4 py-3 font-mono">{a.hora_inicio}–{a.hora_fim}</td>
                    <td className="px-4 py-3">{a.duracao_minutos} min</td>
                    <td className="px-4 py-3">
                      {a.procedimento_codigo ? (
                        <span className="text-xs"><b className="font-mono">{a.procedimento_codigo}</b> · {a.procedimento_nome}</span>
                      ) : (
                        <span className="text-xs text-ink/45">Definido na marcação</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button onClick={() => removerAgenda(a)} className="rounded-lg p-1.5 text-red-600 hover:bg-red-50" title="Desativar agenda">
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* MODAL CONFIGURAR AGENDA */}
      {modalAgenda && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={() => setModalAgenda(false)}>
          <div className="max-h-[92vh] w-full max-w-3xl overflow-y-auto rounded-2xl bg-white p-6 shadow-card" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <p className="flex items-center gap-2 font-display text-base font-bold text-sus-950">
                <CalendarDays className="h-4 w-4 text-teal" /> Nova agenda de profissional
              </p>
              <button onClick={() => setModalAgenda(false)} className="rounded-lg p-2 text-ink/50 hover:bg-sand"><X className="h-4 w-4" /></button>
            </div>
            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <Label>Profissional *</Label>
                <Select value={agMedico} onChange={(e) => setAgMedico(e.target.value)}>
                  <option value="">Selecionar…</option>
                  {medicos.map((m) => <option key={m.id} value={m.id}>{m.nome}</option>)}
                </Select>
              </div>
              <div>
                <Label>Unidade *</Label>
                <Select value={agUnidade} onChange={(e) => setAgUnidade(e.target.value)}>
                  <option value="">Selecionar…</option>
                  {unidades.map((u) => <option key={u.id} value={u.id}>{u.nome}</option>)}
                </Select>
              </div>
              <div>
                <Label>Dia da semana *</Label>
                <Select value={agDia} onChange={(e) => setAgDia(e.target.value)}>
                  {DIAS.map((d, i) => <option key={d} value={i}>{d}</option>)}
                </Select>
              </div>
              <div>
                <Label>Duração de cada consulta (min) *</Label>
                <Input type="number" min={5} max={480} value={agDuracao} onChange={(e) => setAgDuracao(e.target.value)} />
              </div>
              <div>
                <Label>Início *</Label>
                <Input type="time" value={agInicio} onChange={(e) => setAgInicio(e.target.value)} />
              </div>
              <div>
                <Label>Fim *</Label>
                <Input type="time" value={agFim} onChange={(e) => setAgFim(e.target.value)} />
              </div>
              <div className="md:col-span-2">
                <Label>CBO do profissional</Label>
                <Input value={agCbo} onChange={(e) => setAgCbo(e.target.value)} placeholder="Ex: 225125" maxLength={10} />
              </div>
              <div className="md:col-span-2">
                <Label>Procedimento SIGTAP padrão (opcional)</Label>
                <div className="relative">
                  <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-sus-900/40" />
                  <Input
                    value={buscaAgProc}
                    onChange={(e) => { setBuscaAgProc(e.target.value); setAgProc(null); }}
                    placeholder="Buscar por código ou descrição…"
                    className="pl-9"
                  />
                </div>
                {sugestoesAgProc.length > 0 && (
                  <div className="mt-1 max-h-40 overflow-y-auto rounded-xl border border-sus-900/10 bg-white shadow-sm">
                    {sugestoesAgProc.map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => { setAgProc(p); setBuscaAgProc(`${p.codigo} - ${p.descricao}`); setSugestoesAgProc([]); }}
                        className="block w-full border-b border-sus-900/5 px-3 py-2 text-left text-xs last:border-0 hover:bg-sand"
                      >
                        <b className="font-mono">{p.codigo}</b> · {p.descricao}
                        <span className="ml-1 rounded bg-sus-900/10 px-1 text-[9px] font-bold">{p.instrumento}</span>
                      </button>
                    ))}
                  </div>
                )}
                {agProc && <p className="mt-1 text-[11px] font-semibold text-teal">Selecionado: {agProc.codigo} · {agProc.descricao}</p>}
              </div>
            </div>
            {erro && <p className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-xs text-red-700">{erro}</p>}
            <div className="mt-4 flex justify-end gap-2">
              <Button variant="outline" onClick={() => setModalAgenda(false)}>Cancelar</Button>
              <Button onClick={salvarAgenda} disabled={salvandoAgenda} className="!bg-teal !text-sus-950">
                {salvandoAgenda ? "Salvando…" : "Criar agenda"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL MARCAR CONSULTA */}
      {modalMarcar && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-sus-950/50 p-4" onClick={() => setModalMarcar(false)}>
          <div className="max-h-[92vh] w-full max-w-3xl overflow-y-auto rounded-2xl bg-white p-6 shadow-card" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <p className="flex items-center gap-2 font-display text-base font-bold text-sus-950">
                <Stethoscope className="h-4 w-4 text-teal" /> Marcar consulta na agenda
              </p>
              <button onClick={() => setModalMarcar(false)} className="rounded-lg p-2 text-ink/50 hover:bg-sand"><X className="h-4 w-4" /></button>
            </div>
            <div className="grid gap-3 md:grid-cols-3">
              <div>
                <Label>Profissional *</Label>
                <Select value={marcMedico} onChange={(e) => setMarcMedico(e.target.value)}>
                  <option value="">Selecionar…</option>
                  {medicos.map((m) => <option key={m.id} value={m.id}>{m.nome}</option>)}
                </Select>
              </div>
              <div>
                <Label>Unidade *</Label>
                <Select value={marcUnidade} onChange={(e) => setMarcUnidade(e.target.value)}>
                  <option value="">Selecionar…</option>
                  {unidades.map((u) => <option key={u.id} value={u.id}>{u.nome}</option>)}
                </Select>
              </div>
              <div>
                <Label>Data *</Label>
                <Input type="date" min={hojeISO()} value={marcData} onChange={(e) => setMarcData(e.target.value)} />
              </div>
            </div>

            <div className="mt-3 grid gap-3 md:grid-cols-2">
              <div>
                <Label>Horário disponível *</Label>
                <div className="mt-1 flex max-h-28 flex-wrap gap-1.5 overflow-y-auto rounded-xl border border-sus-900/10 p-2">
                  {horarios.length === 0 ? (
                    <p className="w-full py-2 text-center text-xs text-ink/45">
                      Nenhum horário livre. Configure a agenda do profissional para este dia.
                    </p>
                  ) : horarios.map((h) => (
                    <button
                      key={h.hora}
                      type="button"
                      onClick={() => setHoraSel(h.hora)}
                      className={`rounded-lg px-2.5 py-1 text-xs font-bold ${
                        horaSel === h.hora ? "bg-sus-900 text-white" : "bg-sand text-sus-900 hover:bg-sus-900/10"
                      }`}
                    >
                      {h.hora}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <Label>Paciente *</Label>
                <Input
                  value={buscaPac}
                  onChange={(e) => { setBuscaPac(e.target.value); setPacienteId(""); }}
                  placeholder="Buscar por nome, CPF, CNS ou prontuário…"
                />
                {pacientes.length > 0 && (
                  <div className="mt-1 max-h-32 overflow-y-auto rounded-xl border border-sus-900/10 bg-white shadow-sm">
                    {pacientes.map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => { setPacienteId(String(p.id)); setBuscaPac(p.nome); setPacientes([]); }}
                        className="block w-full border-b border-sus-900/5 px-3 py-2 text-left text-xs last:border-0 hover:bg-sand"
                      >
                        <b>{p.nome}</b> <span className="text-ink/50">· {p.cpf || p.cns || "sem documento"}</span>
                        {p.telefone && <span className="ml-1 text-teal-700">· {p.telefone}</span>}
                      </button>
                    ))}
                  </div>
                )}
                {pacienteId && <p className="mt-1 text-[11px] font-semibold text-teal">Paciente selecionado #{pacienteId}</p>}
              </div>
            </div>

            <div className="mt-3 grid gap-3 md:grid-cols-2">
              <div className="md:col-span-2">
                <Label>Procedimento SIGTAP *</Label>
                <div className="relative">
                  <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-sus-900/40" />
                  <Input
                    value={buscaProcMarc}
                    onChange={(e) => { setBuscaProcMarc(e.target.value); setProcMarc(null); }}
                    placeholder="Buscar procedimento por código ou descrição…"
                    className="pl-9"
                  />
                </div>
                {sugestoesProcMarc.length > 0 && (
                  <div className="mt-1 max-h-40 overflow-y-auto rounded-xl border border-sus-900/10 bg-white shadow-sm">
                    {sugestoesProcMarc.map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => { setProcMarc(p); setBuscaProcMarc(`${p.codigo} - ${p.descricao}`); setSugestoesProcMarc([]); }}
                        className="block w-full border-b border-sus-900/5 px-3 py-2 text-left text-xs last:border-0 hover:bg-sand"
                      >
                        <b className="font-mono">{p.codigo}</b> · {p.descricao}
                        <span className="ml-1 rounded bg-sus-900/10 px-1 text-[9px] font-bold">{p.instrumento}</span>
                      </button>
                    ))}
                  </div>
                )}
                {procMarc && <p className="mt-1 text-[11px] font-semibold text-teal">Selecionado: {procMarc.codigo} · {procMarc.descricao}</p>}
              </div>
              <div>
                <Label>CID-10 (se exigido)</Label>
                <Input value={cid10} onChange={(e) => setCid10(e.target.value.toUpperCase())} placeholder="Ex: Z00.0" maxLength={10} />
              </div>
              <div>
                <Label>Observações</Label>
                <Input value={obsMarc} onChange={(e) => setObsMarc(e.target.value)} placeholder="Opcional" />
              </div>
              <div>
                <Label>Serviço CNES (se exigido)</Label>
                <Input value={servicoCodigo} onChange={(e) => setServicoCodigo(e.target.value)} maxLength={10} />
              </div>
              <div>
                <Label>Classificação CNES (se exigido)</Label>
                <Input value={classificacaoCodigo} onChange={(e) => setClassificacaoCodigo(e.target.value)} maxLength={10} />
              </div>
            </div>

            {erro && <p className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-xs text-red-700">{erro}</p>}
            <div className="mt-4 flex justify-end gap-2">
              <Button variant="outline" onClick={() => setModalMarcar(false)}>Cancelar</Button>
              <Button onClick={salvarMarcacao} disabled={salvandoMarc} className="!bg-teal !text-sus-950">
                <CheckCircle2 className="h-4 w-4" /> {salvandoMarc ? "Agendando…" : "Confirmar agendamento"}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
