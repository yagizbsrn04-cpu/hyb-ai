"use client";
import { useEffect, useState } from "react";
import { useI18n } from "@/lib/i18n";
import type { Agent, Step } from "@/lib/types";
import { useApi } from "@/lib/api";
import type { Key } from "@/messages/en";

const LANES = new Set(["orchestrator", "research", "vision", "audio", "video", "document", "coding", "data"]);
export const laneColor = (base: string | null) => `var(--lane-${base && LANES.has(base) ? base : "tool"})`;

export function duration(ms: number) { return ms < 60_000 ? `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s` : `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`; }

/** Each step is a lane. Bars share one time axis, so parallel work and waiting are visible at a glance. */
export function Timeline({ steps, selected, onSelect }: { steps: Step[]; selected: string | null; onSelect: (key: string) => void }) {
  const { t } = useI18n();
  const { data: agents } = useApi<Agent[]>("/agents");
  const live = steps.some((s) => s.status === "running");
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { if (!live) return; setNow(Date.now()); const i = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(i); }, [live]);
  const begun = steps.filter((s) => s.started_at).map((s) => Date.parse(s.started_at!));
  const ends = steps.map((s) => (s.finished_at ? Date.parse(s.finished_at) : s.status === "running" ? now : 0));
  const from = Math.min(...begun, now), span = Math.max(Math.max(...ends, 0) - from, 1000);
  const names = Object.fromEntries((agents ?? []).map((a) => [a.key, a]));
  return (
    <ol className="flex flex-col">
      {steps.map((s) => {
        const start = s.started_at ? Date.parse(s.started_at) : null;
        const end = s.finished_at ? Date.parse(s.finished_at) : s.status === "running" ? now : null;
        const agent = s.agent ? names[s.agent] : undefined;
        const color = laneColor(agent?.base ?? s.agent);
        const left = start ? ((start - from) / span) * 100 : 0;
        const width = start && end ? Math.max(((end - start) / span) * 100, 1.5) : 0;
        return (
          <li key={s.key}>
            <button type="button" aria-pressed={selected === s.key} onClick={() => onSelect(s.key)} className="grid grid-cols-1 w-full gap-x-4 gap-y-1 rounded-md px-2.5 py-2 text-start hover:bg-sunk aria-pressed:bg-tint sm:grid-cols-[minmax(0,15rem)_1fr]">
              <span className="min-w-0"><span className="block truncate font-medium">{s.title}</span>
                <span className="block truncate text-[13px]" style={{ color }}>{agent?.name ?? s.agent ?? t(`wf.type.${s.type}` as Key)}{s.revised && <span className="text-soft"> ({t("task.revised")})</span>}</span></span>
              <span className="flex min-w-0 items-center gap-3">
                <span className="relative h-5 min-w-0 flex-1 rounded-sm bg-ground" aria-hidden>
                  {width > 0 && <span className={`absolute inset-y-0 rounded-sm ${s.status === "running" ? "animate-pulse" : ""}`} style={{ insetInlineStart: `${Math.min(left, 98.5)}%`, width: `${Math.min(width, 100 - Math.min(left, 98.5))}%`, background: s.status === "failed" ? "var(--bad)" : color }} />}
                </span>
                <span className={`w-24 shrink-0 text-end text-[13px] ${s.status === "failed" ? "font-medium text-bad" : "text-soft"}`}>{s.status === "succeeded" && start && end ? duration(end - start) : t(`status.${s.status}` as Key)}</span>
              </span>
            </button>
          </li>);
      })}
    </ol>
  );
}
