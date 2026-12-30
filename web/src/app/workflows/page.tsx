"use client";
import { Plus } from "lucide-react";
import Link from "next/link";
import { Content } from "@/components/shell";
import { Empty, PageHead, Problem, Spinner } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Workflow } from "@/lib/types";

export default function Workflows() {
  const { t, date } = useI18n();
  const { data, error, mutate } = useApi<Workflow[]>("/workflows");
  return <Content><PageHead title={t("wf.title")}><Link href="/workflow" className="inline-flex min-h-9 items-center gap-2 rounded-lg bg-accent px-3.5 text-sm font-medium text-accent-ink"><Plus size={16} />{t("wf.new")}</Link></PageHead>
    {error && <Problem error={error} onRetry={() => mutate()} />}
    {!data ? !error && <Spinner /> : !data.length ? <Empty>{t("wf.none")}</Empty> : <ul className="divide-y divide-line border-y border-line">{data.map((w) => <li key={w.id}><Link href={`/workflow?id=${w.id}`} className="flex flex-wrap items-center gap-x-4 px-1 py-3 hover:bg-tint">
      <span className="min-w-0 flex-1 basis-60"><span className="block truncate font-medium">{w.name}</span>{w.description && <span className="block truncate text-sm text-soft">{w.description}</span>}</span><span className="text-sm text-soft">{t("wf.stepCount", { n: w.graph.nodes.length })}, {date(w.updated_at)}</span></Link></li>)}</ul>}</Content>;
}
