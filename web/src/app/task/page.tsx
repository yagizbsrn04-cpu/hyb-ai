"use client";
import { Ban, Download, RotateCcw, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Chips } from "@/components/compose";
import { Rich } from "@/components/rich";
import { Content } from "@/components/shell";
import { Timeline } from "@/components/timeline";
import { Button, CopyButton, PageHead, Panel, Problem, Spinner, Status, useAction, useUi } from "@/components/ui";
import { api, apiUrl, fileUrl, useApi } from "@/lib/api";
import { useTools } from "@/lib/catalog";
import { useI18n } from "@/lib/i18n";
import { isActive, type Step, type TaskFull, type TraceEvent } from "@/lib/types";
import type { Key } from "@/messages/en";

/** Live events while the task runs. The browser reconnects by itself and continues after the last event. */
function useTrace(id: string, active: boolean, onChange: () => void) {
  const { data, error, mutate } = useApi<TraceEvent[]>(`/tasks/${id}/trace`, { revalidateOnFocus: false });
  const [extra, setExtra] = useState<TraceEvent[]>([]);
  const after = data?.at(-1)?.id ?? 0;
  const loaded = !!data;
  useEffect(() => {
    if (!active || !loaded) return;
    const s = new EventSource(apiUrl(`/tasks/${id}/events?after=${after}`));
    s.onmessage = (m) => {
      const e = JSON.parse(m.data) as TraceEvent;
      if (e.type === "end") s.close(); else setExtra((x) => (x.some((y) => y.id === e.id) ? x : [...x, e]));
      onChange();
    };
    return () => s.close();
  }, [id, active, loaded, after, onChange]);
  // Polling can notice the end before the last live events arrive, so the full list is read once more.
  useEffect(() => { if (!active) mutate(); }, [active, mutate]);
  const all = [...(data ?? [])];
  for (const e of extra) if (!all.some((x) => x.id === e.id)) all.push(e);
  return { events: all, error };
}

function describe(e: TraceEvent, t: ReturnType<typeof useI18n>["t"], tools: Record<string, string>): string | null {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- each event type has its own fields
  const d = e.data as Record<string, any>;
  switch (e.type) {
    case "phase": return t(`phase.${d.phase}` as Key);
    case "triage": return t("ev.triage", { complexity: d.complexity, agents: (d.agents ?? []).join(", ") });
    case "plan": return t("ev.plan", { n: d.steps.length });
    case "plan_rejected": return t("ev.plan_rejected", { message: d.message });
    case "tool": { const tool = tools[String(d.tool)] ?? String(d.tool); return d.status === "ok" ? t("ev.tool", { tool }) : t("ev.toolFailed", { tool, message: d.message ?? d.status }); }
    case "step": return `${t(`status.${d.status}` as Key)}${d.message ? `: ${d.message}` : ""}`;
    case "review": return d.approved ? t("task.reviewOk") : t("ev.review", { n: d.issues });
    case "retry": return t("ev.retry");
    case "citations_removed": return `${t("ev.citations_removed")}: ${(d.numbers ?? []).join(", ")}`;
    case "invalid_result": return t("ev.invalid_result");
    case "done": return `${t("ev.done")}: ${t(`status.${d.status}` as Key)}`;
    default: return null;
  }
}

function StepDetail({ s }: { s: Step }) {
  const { t } = useI18n();
  const extra = Object.entries(s.output).filter(([k, v]) => !["report", "artifacts", "models", "iterations", "result"].includes(k) && (Array.isArray(v) ? v.length : v && Object.keys(v).length));
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1"><h3>{s.title}</h3><Status value={s.status} />{s.attempts > 1 && <span className="text-sm text-soft">{t("task.attempts", { n: s.attempts })}</span>}</div>
      {s.depends_on.length > 0 && <p className="text-sm text-soft">{t("task.dependsOn", { list: s.depends_on.join(", ") })}</p>}
      {s.error && <Problem error={new Error(s.error)} />}
      {s.output.report && <div className="max-h-[32rem] overflow-y-auto"><Rich text={s.output.report} /></div>}
      {extra.map(([k, v]) => <details key={k}><summary className="w-fit text-sm font-medium text-accent">{k.replaceAll("_", " ")}</summary><pre className="mt-1 max-h-80 overflow-auto rounded-md bg-sunk p-3 text-[13px]">{typeof v === "string" ? v : JSON.stringify(v, null, 2)}</pre></details>)}
    </div>
  );
}

function View({ id }: { id: string }) {
  const { t, num, date } = useI18n();
  const router = useRouter();
  const { confirm } = useUi();
  const { busy, run } = useAction();
  const { data: x, error, mutate } = useApi<TaskFull>(`/tasks/${id}`, { refreshInterval: (d) => (d && isActive(d.status) ? 3000 : 0) });
  const { data: tools } = useTools();
  const [picked, setPicked] = useState<string | null>(null);
  const active = !!x && isActive(x.status);
  const [refresh] = useState(() => { let timer: ReturnType<typeof setTimeout> | null = null; return () => { timer ??= setTimeout(() => { timer = null; mutate(); }, 250); }; });
  const { events } = useTrace(id, active, refresh);
  if (error) return <Problem error={error} onRetry={() => mutate()} />;
  if (!x) return <Spinner />;
  const names = Object.fromEntries((tools ?? []).map((y) => [y.id, y.title]));
  const step = x.steps.find((s) => s.key === picked);
  const stepName = Object.fromEntries(x.steps.map((s) => [s.key, s.title]));
  const act = (what: string) => run(what, async () => { await api("POST", `/tasks/${id}/${what}`); mutate(); });
  const remove = async () => { if (await confirm({ title: t("task.deleteTitle"), help: t("task.deleteHelp") })) run("delete", async () => { await api("DELETE", `/tasks/${id}`); router.push("/tasks"); }); };
  return (<>
    <PageHead title={x.title}>
      {active && <Button icon={<Ban size={16} />} busy={busy === "cancel"} disabled={x.cancelling} onClick={() => act("cancel")}>{x.cancelling ? t("task.cancelling") : t("task.cancel")}</Button>}
      {(x.status === "failed" || x.status === "cancelled") && <Button look="primary" icon={<RotateCcw size={16} />} busy={busy === "retry"} onClick={() => act("retry")}>{t("task.retry")}</Button>}
      {x.result && <a href={apiUrl(`/tasks/${id}/export`)} download className="inline-flex min-h-9 items-center gap-2 rounded-lg border border-line bg-panel px-3.5 text-sm font-medium hover:bg-sunk"><Download size={16} />{t("act.export")}</a>}
      {!active && <Button label={t("task.delete")} icon={<Trash2 size={16} />} busy={busy === "delete"} onClick={remove} />}
    </PageHead>
    <div className="mb-5 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-sm text-soft"><Status value={x.status} />{active && <span role="status">{t(`phase.${x.phase}` as Key)}</span>}<span>{date(x.created_at, true)}</span>
      {x.usage.calls > 0 && <span>{t("task.usage", { calls: num(x.usage.calls), tokens: num(x.usage.input_tokens + x.usage.output_tokens) })}{x.usage.cost_estimate != null ? `, ${t("task.costOf", { n: num(x.usage.cost_estimate, { maximumFractionDigits: 4 }) })}` : ""}{x.usage.unpriced_calls > 0 ? `, ${t("task.unpriced", { n: x.usage.unpriced_calls })}` : ""}</span>}</div>
    {x.objective !== x.title && <details className="mb-5" open={x.objective.length < 300}><summary className="w-fit text-sm font-medium">{t("task.objective")}</summary><p className="mt-1 whitespace-pre-wrap break-words text-soft">{x.objective}</p></details>}
    {x.files.length > 0 && <div className="mb-5"><Chips files={x.files} busy={[]} /></div>}
    {x.error && <div className="mb-5"><Problem error={new Error(x.error)} /></div>}
    <div className="flex flex-col gap-5">
      {x.result && <Panel><div className="mb-3 flex items-center justify-between"><h2>{t("task.result")}</h2><CopyButton text={x.result} /></div>
        <Rich text={x.result} citations={x.citations} />
        {x.artifacts.length > 0 && <div className="mt-5"><h3 className="mb-2">{t("task.artifacts")}</h3><ul className="flex flex-col gap-4">{x.artifacts.map((f) => <li key={f.id}>
          {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
          {f.kind === "image" ? <img src={fileUrl(f.id)} alt={f.name} className="max-w-full rounded-md border border-line bg-white" /> : f.kind === "audio" && <audio controls src={fileUrl(f.id)} />}
          <a href={fileUrl(f.id)} download={f.name} className="mt-1 inline-block text-sm font-medium text-accent underline">{f.name}</a></li>)}</ul></div>}</Panel>}
      {x.steps.length > 0 && <Panel><h2 className="mb-2">{t("task.timeline")}</h2><Timeline steps={x.steps} selected={picked} onSelect={(k) => setPicked(k === picked ? null : k)} />
        <div className="mt-3 border-t border-line pt-4">{step ? <StepDetail s={step} /> : <p className="text-sm text-soft">{t("task.pickStep")}</p>}</div></Panel>}
      {x.review && <Panel><h2 className="mb-1">{t("task.review")}</h2><p>{x.review.approved ? t("task.reviewOk") : t("task.reviewIssues")}</p>
        {(x.review.issues.length > 0 || x.review.notes.length > 0) && <ul className="mt-1.5 list-disc ps-5 text-soft">{x.review.issues.map((i, n) => <li key={n}>{stepName[i.step] ?? i.step}: {i.problem}</li>)}{x.review.notes.map((n, i) => <li key={`n${i}`}>{n}</li>)}</ul>}</Panel>}
      {events.length > 0 && <Panel><h2 className="mb-2">{t("task.activity")}</h2><ol className="max-h-96 overflow-y-auto text-sm">{events.map((e) => { const d = describe(e, t, names); return d && (
        <li key={e.id} className="flex flex-wrap gap-x-3 border-b border-line py-1.5 last:border-0"><time className="w-16 shrink-0 text-soft" dateTime={e.at}>{new Date(e.at).toLocaleTimeString()}</time>
          {e.step && <span className="font-medium">{stepName[e.step] ?? e.step}</span>}<span className="min-w-0 flex-1 basis-48 break-words">{d}</span>{typeof e.data.duration_ms === "number" && <span className="text-soft">{t("ev.ms", { n: num(e.data.duration_ms) })}</span>}</li>); })}</ol></Panel>}
    </div>
    <Link href="/tasks" className="mt-6 inline-block text-sm font-medium text-accent underline">{t("task.title")}</Link>
  </>);
}
function Inner() { const id = useSearchParams().get("id"); return <Content>{id ? <View key={id} id={id} /> : <Problem error={new Error("?")} />}</Content>; }
export default function Page() { return <Suspense fallback={<Spinner />}><Inner /></Suspense>; }
