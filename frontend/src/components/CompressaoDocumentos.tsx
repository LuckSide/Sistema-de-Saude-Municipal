import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Archive,
  CheckCircle2,
  Clock,
  HardDrive,
  Loader2,
  Pause,
  Play,
  RefreshCw,
  Save,
  Square,
  Timer,
} from "lucide-react";
import {
  cancelarCompressaoDocumentos,
  executarCompressaoDocumentos,
  msgErro,
  obterStatusCompressaoDocumentos,
  pausarCompressaoDocumentos,
  retomarCompressaoDocumentos,
  salvarConfigCompressaoDocumentos,
  type CompressaoDocumentosConfig,
  type CompressaoDocumentosRun,
  type CompressaoDocumentosStatus,
} from "../services/api";
import { Button, Card, Input, Label, Select } from "./ui/primitives";
import { useConfirm } from "./ConfirmDialog";

const LIMITE_DIA = 1440;

function formatarBytes(bytes?: number | null): string {
  const b = Number(bytes || 0);
  if (b <= 0) return "0 B";
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  if (b < 1024 * 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(2)} MB`;
  return `${(b / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function formatarDuracao(segundos?: number | null): string {
  if (segundos === null || segundos === undefined || Number.isNaN(segundos)) return "—";
  const s = Math.max(0, Math.round(segundos));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  const r = s % 60;
  if (m < 60) return r > 0 ? `${m} min ${r} s` : `${m} min`;
  const h = Math.floor(m / 60);
  return `${h} h ${m % 60} min`;
}

function formatarDataHora(valor?: string | null): string {
  if (!valor) return "—";
  const iso = /[zZ]|[+-]\d{2}:\d{2}$/.test(valor) ? valor : `${valor}Z`;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return valor;
  return d.toLocaleString("pt-BR");
}

function statusRunAtivo(run: CompressaoDocumentosRun | null): boolean {
  return !!run && ["SOLICITADO", "EM_ANDAMENTO", "PAUSADA"].includes(run.status);
}

export default function CompressaoDocumentos() {
  const { confirmar } = useConfirm();
  const [status, setStatus] = useState<CompressaoDocumentosStatus | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState("");
  const [sucesso, setSucesso] = useState("");
  const [acao, setAcao] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);
  const [formInicializado, setFormInicializado] = useState(false);
  const [form, setForm] = useState<CompressaoDocumentosConfig>({
    habilitado: true,
    hora_inicio: "01:00",
    hora_fim: "05:00",
    ritmo: "EQUILIBRADO",
    limite_minutos: 90,
  });

  const aplicarForm = useCallback((cfg: CompressaoDocumentosConfig) => {
    setForm({
      habilitado: !!cfg.habilitado,
      hora_inicio: cfg.hora_inicio || "01:00",
      hora_fim: cfg.hora_fim || "05:00",
      ritmo: cfg.ritmo || "EQUILIBRADO",
      limite_minutos: Number(cfg.limite_minutos ?? 90),
    });
  }, []);

  const carregar = useCallback(async (silencioso = false) => {
    if (!silencioso) setCarregando(true);
    try {
      const out = await obterStatusCompressaoDocumentos();
      setStatus(out);
      if (!formInicializado) {
        aplicarForm(out.config);
        setFormInicializado(true);
      }
      setErro("");
    } catch (e: unknown) {
      if (!silencioso) setErro(msgErro(e, "Não foi possível carregar o status da compressão."));
    } finally {
      if (!silencioso) setCarregando(false);
    }
  }, [aplicarForm, formInicializado]);

  useEffect(() => {
    carregar();
  }, [carregar]);

  const runAtiva = status?.execucao_ativa ?? null;
  const ativaEmAndamento = statusRunAtivo(runAtiva);
  const runExibida = ativaEmAndamento ? runAtiva : status?.ultima_execucao ?? null;

  useEffect(() => {
    const intervalo = ativaEmAndamento ? 2500 : 8000;
    const id = window.setInterval(() => {
      carregar(true);
    }, intervalo);
    return () => window.clearInterval(id);
  }, [ativaEmAndamento, carregar]);

  async function executar(acaoNome: string, fn: () => Promise<{ status: CompressaoDocumentosStatus }>, texto: string) {
    setAcao(acaoNome);
    setErro("");
    setSucesso("");
    try {
      const out = await fn();
      setStatus(out.status);
      if (!formInicializado) {
        aplicarForm(out.status.config);
        setFormInicializado(true);
      }
      setSucesso(texto);
    } catch (e: unknown) {
      setErro(msgErro(e, "Não foi possível concluir a ação."));
      carregar(true);
    } finally {
      setAcao(null);
    }
  }

  async function salvarConfig() {
    setErro("");
    setSucesso("");
    const limite = Number(form.limite_minutos);
    if (!form.hora_inicio || !form.hora_fim) {
      setErro("Informe o horário de início e fim da execução agendada.");
      return;
    }
    if (form.hora_inicio === form.hora_fim) {
      setErro("O horário de início e o fim não podem ser iguais.");
      return;
    }
    if (Number.isNaN(limite) || limite < 0 || limite > LIMITE_DIA) {
      setErro(`O limite de tempo deve estar entre 0 e ${LIMITE_DIA} minutos (0 = sem limite).`);
      return;
    }
    setSalvando(true);
    try {
      const out = await salvarConfigCompressaoDocumentos({
        habilitado: form.habilitado,
        hora_inicio: form.hora_inicio,
        hora_fim: form.hora_fim,
        ritmo: form.ritmo,
        limite_minutos: Math.round(limite),
      });
      setStatus(out);
      aplicarForm(out.config);
      setSucesso("Configuração da compressão salva.");
    } catch (e: unknown) {
      setErro(msgErro(e, "Não foi possível salvar a configuração."));
    } finally {
      setSalvando(false);
    }
  }

  async function cancelar() {
    const ok = await confirmar({
      titulo: "Cancelar compressão em andamento?",
      descricao:
        "Os documentos já processados permanecem compactados. Os que ainda não foram processados continuam pendentes para a próxima execução.",
      textoConfirmar: "Cancelar execução",
      textoCancelar: "Continuar",
      variante: "danger",
    });
    if (!ok) return;
    await executar("cancelar", cancelarCompressaoDocumentos, "Cancelamento solicitado.");
  }

  const progresso = useMemo(() => {
    if (!runExibida) return 0;
    if (runExibida.total_arquivos <= 0) return runExibida.status === "CONCLUIDA" ? 100 : 0;
    return Math.max(0, Math.min(100, (runExibida.processados / runExibida.total_arquivos) * 100));
  }, [runExibida]);

  const botoesOcupados = acao !== null || salvando;
  const podeIniciar =
    !ativaEmAndamento && (status?.fila.total ?? 0) > 0 && !botoesOcupados;
  const progressoAtivo = ativaEmAndamento && runExibida;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-teal">
            Manutenção de armazenamento
          </p>
          <h3 className="font-display text-lg font-bold text-sus-950">Compressão de documentos</h3>
          <p className="max-w-2xl text-xs text-ink/60">
            Compacta anexos de pacientes e laudos laboratoriais localmente, sem serviços externos.
            Exames de imagem e laudos usam apenas compressão sem perda; digitalizações passam por
            classificação conservadora e mantêm pelo menos 300 DPI.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => carregar(true)}
            disabled={carregando}
            title="Atualizar status"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${carregando ? "animate-spin" : ""}`} />
            Atualizar
          </Button>
        </div>
      </div>

      {erro && (
        <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{erro}</span>
        </div>
      )}
      {sucesso && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{sucesso}</span>
        </div>
      )}

      <Card className="p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-teal/10 text-teal">
              <Archive className="h-4.5 w-4.5" />
            </div>
            <div>
              <h4 className="font-display text-sm font-bold text-sus-950">
                {progressoAtivo ? "Execução em andamento" : "Fila e progresso"}
              </h4>
              <p className="text-[11px] text-ink/55">
                {status
                  ? `${status.fila.total} arquivo(s) pendente(s) · ${formatarBytes(status.fila.bytes)} · laudos: ${status.fila.laudos_laboratorio} · documentos: ${status.fila.paciente_documentos}`
                  : "Carregando…"}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {progressoAtivo && runExibida && (runExibida.status === "SOLICITADO" || runExibida.status === "EM_ANDAMENTO") && (
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={botoesOcupados}
                onClick={() =>
                  executar("pausar", pausarCompressaoDocumentos, "Pausa solicitada.")
                }
              >
                <Pause className="h-3.5 w-3.5" />
                Pausar
              </Button>
            )}
            {progressoAtivo && runExibida?.status === "PAUSADA" && (
              <Button
                type="button"
                size="sm"
                disabled={botoesOcupados}
                onClick={() => executar("retomar", retomarCompressaoDocumentos, "Execução retomada.")}
              >
                <Play className="h-3.5 w-3.5" />
                Retomar
              </Button>
            )}
            {ativaEmAndamento && (
              <Button
                type="button"
                size="sm"
                variant="danger"
                disabled={botoesOcupados}
                onClick={cancelar}
              >
                <Square className="h-3.5 w-3.5" />
                Cancelar
              </Button>
            )}
            {!ativaEmAndamento && (
              <Button
                type="button"
                size="sm"
                disabled={!podeIniciar}
                onClick={() =>
                  executar(
                    "iniciar",
                    executarCompressaoDocumentos,
                    "Execução manual solicitada. O progresso aparece abaixo."
                  )
                }
                title={
                  (status?.fila.total ?? 0) <= 0
                    ? "Não há documentos pendentes."
                    : "Iniciar a compressão agora, fora do horário agendado"
                }
              >
                {acao === "iniciar" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Play className="h-3.5 w-3.5" />
                )}
                Executar agora
              </Button>
            )}
          </div>
        </div>

        {carregando && !status ? (
          <div className="mt-4 flex items-center gap-2 text-xs text-ink/60">
            <Loader2 className="h-4 w-4 animate-spin" /> Carregando status da compressão…
          </div>
        ) : runExibida ? (
          <div className="mt-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="font-semibold text-sus-950">
                {progressoAtivo ? "Execução atual" : "Última execução"} · {runExibida.origem_label} ·{" "}
                <span
                  className={
                    runExibida.status === "ERRO"
                      ? "text-red-700"
                      : runExibida.status === "CONCLUIDA"
                        ? "text-emerald-700"
                        : runExibida.status === "PAUSADA" || runExibida.status === "PARCIAL"
                          ? "text-amber-700"
                          : "text-sus-900"
                  }
                >
                  {runExibida.status_label}
                </span>
              </span>
              <span className="text-ink/55">
                {runExibida.processados} de {runExibida.total_arquivos} arquivos ·{" "}
                {progresso.toFixed(1)}%
              </span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-sus-900/10">
              <div
                className={`h-full rounded-full transition-all duration-500 ${
                  progressoAtivo ? "bg-teal" : "bg-sus-900/70"
                }`}
                style={{ width: `${progresso}%` }}
              />
            </div>

            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl border border-sus-900/10 bg-sand/30 px-3 py-2">
                <p className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-ink/55">
                  <Activity className="h-3 w-3" /> Compactados
                </p>
                <p className="font-display text-base font-bold text-sus-950">
                  {runExibida.comprimidos}
                </p>
                <p className="text-[10px] text-ink/50">
                  sem ganho: {runExibida.sem_ganho} · ignorados: {runExibida.ignorados}
                </p>
              </div>
              <div className="rounded-xl border border-sus-900/10 bg-sand/30 px-3 py-2">
                <p className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-ink/55">
                  <HardDrive className="h-3 w-3" /> Economia
                </p>
                <p className="font-display text-base font-bold text-sus-950">
                  {formatarBytes(runExibida.bytes_economizados)}
                </p>
                <p className="text-[10px] text-ink/50">
                  {formatarBytes(runExibida.bytes_antes)} → {formatarBytes(runExibida.bytes_depois)}
                </p>
              </div>
              <div className="rounded-xl border border-sus-900/10 bg-sand/30 px-3 py-2">
                <p className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-ink/55">
                  <Timer className="h-3 w-3" /> Estimativa
                </p>
                <p className="font-display text-base font-bold text-sus-950">
                  {runExibida.status === "EM_ANDAMENTO" || runExibida.status === "SOLICITADO"
                    ? runExibida.eta_segundos !== null
                      ? `~${formatarDuracao(runExibida.eta_segundos)}`
                      : "Calculando…"
                    : "—"}
                </p>
                <p className="text-[10px] text-ink/50">
                  decorrido: {formatarDuracao(runExibida.decorrido_segundos)} ·{" "}
                  {runExibida.media_ms > 0
                    ? `${(runExibida.media_ms / 1000).toFixed(2)} s/arquivo`
                    : "sem medição"}
                </p>
              </div>
              <div className="rounded-xl border border-sus-900/10 bg-sand/30 px-3 py-2">
                <p className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-ink/55">
                  <AlertTriangle className="h-3 w-3" /> Erros
                </p>
                <p
                  className={`font-display text-base font-bold ${
                    runExibida.erros > 0 ? "text-red-700" : "text-sus-950"
                  }`}
                >
                  {runExibida.erros}
                </p>
                <p className="text-[10px] text-ink/50">
                  tentativas por arquivo: até 3
                </p>
              </div>
            </div>

            {progressoAtivo && runExibida.arquivo_atual && (
              <p className="flex items-center gap-1.5 text-[11px] text-ink/60">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-teal" />
                Processando: <span className="font-semibold text-sus-950">{runExibida.arquivo_atual}</span>
              </p>
            )}
            {progressoAtivo && runExibida.limite_restante_segundos !== null && (
              <p className="flex items-center gap-1.5 text-[11px] text-ink/60">
                <Clock className="h-3.5 w-3.5" />
                Tempo restante desta execução: {formatarDuracao(runExibida.limite_restante_segundos)}.
                Se o total não terminar dentro do limite, o restante continua na próxima execução.
              </p>
            )}
            {runExibida.motivo_pausa && (
              <p className="text-[11px] text-amber-700">{runExibida.motivo_pausa}</p>
            )}
            {runExibida.mensagem_erro && (
              <p className="text-[11px] text-red-700">{runExibida.mensagem_erro}</p>
            )}
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-[10px] text-ink/50">
              <span>Solicitada em: {formatarDataHora(runExibida.criado_em)}</span>
              {runExibida.iniciado_em && <span>Início: {formatarDataHora(runExibida.iniciado_em)}</span>}
              {runExibida.finalizado_em && <span>Fim: {formatarDataHora(runExibida.finalizado_em)}</span>}
              {runExibida.solicitado_por_nome && <span>Por: {runExibida.solicitado_por_nome}</span>}
              <span>Ritmo: {runExibida.ritmo.toLowerCase()}</span>
            </div>
          </div>
        ) : (
          <p className="mt-4 text-xs text-ink/55">
            Nenhuma execução de compressão realizada ainda. Configure o horário abaixo ou use
            “Executar agora” quando houver arquivos pendentes.
          </p>
        )}
      </Card>

      <Card className="p-4">
        <div className="mb-4 flex items-start gap-3 border-b border-sus-900/10 pb-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-sus-900/10 text-sus-900">
            <Save className="h-4.5 w-4.5" />
          </div>
          <div>
            <h4 className="font-display text-sm font-bold text-sus-950">
              Agendamento e uso de recursos
            </h4>
            <p className="text-[11px] text-ink/55">
              A rotina noturna roda no serviço compressor dedicado, com teto de 0,75 CPU e 768 MB,
              em ritmo dosado. Horários no fuso de Brasília (America/Sao_Paulo).
            </p>
          </div>
        </div>

        <div className="space-y-4">
          <label className="flex items-start gap-2 text-sm text-ink/75">
            <input
              type="checkbox"
              checked={form.habilitado}
              onChange={(e) => setForm((f) => ({ ...f, habilitado: e.target.checked }))}
              className="mt-0.5 h-4 w-4 accent-teal-700"
            />
            <span>
              Ativar compressão automática na janela agendada
              <span className="block text-[11px] text-ink/50">
                A rotina executa no máximo uma vez por janela diária e para ao fim do limite de tempo.
              </span>
            </span>
          </label>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <Label>Início da janela</Label>
              <Input
                type="time"
                value={form.hora_inicio}
                onChange={(e) => setForm((f) => ({ ...f, hora_inicio: e.target.value }))}
              />
            </div>
            <div>
              <Label>Fim da janela</Label>
              <Input
                type="time"
                value={form.hora_fim}
                onChange={(e) => setForm((f) => ({ ...f, hora_fim: e.target.value }))}
              />
            </div>
            <div>
              <Label>Ritmo de uso de CPU</Label>
              <Select
                value={form.ritmo}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    ritmo: e.target.value as CompressaoDocumentosConfig["ritmo"],
                  }))
                }
              >
                {(status?.ritmos?.length
                  ? status.ritmos
                  : [
                      { codigo: "ECONOMICO", rotulo: "Econômico" },
                      { codigo: "EQUILIBRADO", rotulo: "Equilibrado" },
                      { codigo: "RAPIDO", rotulo: "Rápido" },
                    ]
                ).map((r) => (
                  <option key={r.codigo} value={r.codigo}>
                    {r.rotulo}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <Label>Tempo máximo por execução (min)</Label>
              <Input
                type="number"
                min={0}
                max={LIMITE_DIA}
                step={5}
                value={form.limite_minutos}
                onChange={(e) =>
                  setForm((f) => ({ ...f, limite_minutos: Number(e.target.value) }))
                }
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="text-[11px] text-ink/55">
              {status?.proxima_execucao ? (
                <span className="inline-flex items-center gap-1.5">
                  <Clock className="h-3.5 w-3.5" />
                  Próxima execução: <strong>{formatarDataHora(status.proxima_execucao)}</strong>
                  {status.janela_aberta && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                      janela aberta
                    </span>
                  )}
                </span>
              ) : status?.config.habilitado === false ? (
                "Agendamento automático desativado."
              ) : (
                "Sem arquivos pendentes no momento."
              )}
              {form.limite_minutos === 0 && (
                <span className="block text-amber-700">
                  Com limite 0 a execução só para quando terminar a fila ou a janela fechar.
                </span>
              )}
            </div>
            <Button type="button" onClick={salvarConfig} disabled={botoesOcupados}>
              {salvando ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Save className="h-4 w-4" />
              )}
              Salvar configuração
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
}
