"use client";
import { useState } from "react";
import { Content } from "@/components/shell";
import { duration } from "@/components/timeline";
import { Empty, PageHead, Problem, Spinner } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

type Row = { calls: number; errors: number; input_tokens: number; output_tokens: number; cost_estimate: number | null; unpriced_calls: number; avg_latency_ms: number | null };
type Usage = { total: Row; by_model: (Row & { provider: string; model: string })[]; by_day: { day: string; tokens: number }[]; tasks: Record<string, number>; task_success_rate: number | null; queue: { queued: number; running: number; avg_wait_s: number | null } };

export default function UsagePage() {
  const { t, num, date } = useI18n();
  const [days, setDays] = useState(30);
  const { data: u, error, mutate } = useApi<Usage>(`/usage?days=${days}`, { keepPreviousData: true });
  const cost = (n: number | null) => (n == null ? "–" : num(n, { maximumFractionDigits: 4 }));
  // Days without calls are drawn as gaps, so the time axis stays honest.
  const series = Array.from({ length: days }, (_, i) => { const d = new Date(Date.now() - (days - 1 - i) * 86400000).toISOString().slice(0, 10); return { day: d, tokens: u?.by_day.find((x) => x.day === d)?.tokens ?? 0 }; });
  const top = Math.max(...series.map((s) => s.tokens), 1);
  const ended = (u?.tasks.succeeded ?? 0) + (u?.tasks.failed ?? 0);
  return <Content><PageHead title={t("use.title")}><select aria-label={t("use.title")} value={days} onChange={(e) => setDays(Number(e.target.value))} className="h-9 rounded-md border border-line bg-panel px-3 text-sm">{[7, 30, 90].map((n) => <option key={n} value={n}>{t("use.days", { n })}</option>)}</select></PageHead>
    {error && <Problem error={error} onRetry={() => mutate()} />}
    {!u ? !error && <Spinner /> : !u.total.calls ? <Empty>{t("use.none")}</Empty> : <div className="flex flex-col gap-9">
      <dl className="grid grid-cols-2 gap-x-8 gap-y-5 border-y border-line py-5 sm:grid-cols-5">{[
        [t("use.calls"), num(u.total.calls), u.total.errors ? t("use.failed", { n: u.total.errors }) : ""], [t("use.input"), num(u.total.input_tokens), ""], [t("use.output"), num(u.total.output_tokens), ""], [t("use.cost"), cost(u.total.cost_estimate), ""],
        [t("use.success"), u.task_success_rate == null ? "–" : num(u.task_success_rate, { style: "percent" }), ended ? t("use.successOf", { ok: u.tasks.succeeded ?? 0, n: ended }) : ""]].map(([k, v, s]) => <div key={k}><dt className="text-sm text-soft">{k}</dt><dd className="text-xl font-semibold tabular-nums">{v}</dd>{s && <dd className="text-[13px] text-soft">{s}</dd>}</div>)}</dl>
      <p className="-mt-6 text-sm text-soft">{t("use.costHelp")} {u.total.unpriced_calls > 0 && t("use.unpriced", { n: u.total.unpriced_calls })}</p>
      <section><h2 className="mb-3">{t("use.byDay")}</h2><div className="flex gap-3"><div className="flex h-44 flex-col justify-between text-end text-[13px] tabular-nums text-soft" aria-hidden><span>{num(top, { notation: "compact" })}</span><span>0</span></div>
        <ol className="flex h-44 min-w-0 flex-1 items-end gap-px border-b border-line sm:gap-0.5">{series.map((s) => <li key={s.day} title={`${date(s.day)}: ${num(s.tokens)}`} className="group flex h-full min-w-0 flex-1 items-end"><span className="sr-only">{date(s.day)}: {num(s.tokens)}</span><span aria-hidden className="w-full rounded-t-sm bg-accent" style={{ height: s.tokens ? `max(2px, ${(s.tokens / top) * 100}%)` : 0 }} /></li>)}</ol></div>
        <div className="mt-1 flex justify-between ps-10 text-[13px] text-soft" aria-hidden><span>{date(series[0]!.day)}</span><span>{date(series.at(-1)!.day)}</span></div></section>
      <section><h2 className="mb-2">{t("use.byModel")}</h2>{/* Focusable, so that it can be scrolled with the keyboard. */}
        {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
        <div className="overflow-x-auto" role="region" aria-label={t("use.byModel")} tabIndex={0}><table className="w-full min-w-[36rem] text-sm"><thead><tr className="border-b border-line text-soft">{[t("model.model"), t("use.calls"), t("use.input"), t("use.output"), t("use.latency"), t("use.cost")].map((h, i) => <th key={h} scope="col" className={`py-2 pe-3 font-medium ${i ? "text-end" : "text-start"}`}>{h}</th>)}</tr></thead>
        <tbody>{u.by_model.map((m) => <tr key={m.provider + m.model} className="border-b border-line tabular-nums"><th scope="row" className="py-2 pe-3 text-start font-medium">{m.model}<span className="block font-normal text-soft">{m.provider}</span></th><td className="pe-3 text-end">{num(m.calls)}{m.errors > 0 && <span className="block text-bad">{t("use.failed", { n: m.errors })}</span>}</td><td className="pe-3 text-end">{num(m.input_tokens)}</td><td className="pe-3 text-end">{num(m.output_tokens)}</td><td className="pe-3 text-end">{m.avg_latency_ms == null ? "–" : duration(m.avg_latency_ms)}</td><td className="pe-3 text-end">{cost(m.cost_estimate)}</td></tr>)}</tbody></table></div></section>
      <p className="text-sm text-soft">{t("use.queue")}: {t("use.queueText", { q: u.queue.queued, r: u.queue.running, w: u.queue.avg_wait_s ?? 0 })}</p>
    </div>}</Content>;
}
