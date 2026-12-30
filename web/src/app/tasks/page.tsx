"use client";
import Link from "next/link";
import { useState } from "react";
import { Content } from "@/components/shell";
import { Button, Empty, PageHead, Problem, Spinner, Status } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { isActive, type Page, type Task } from "@/lib/types";
import type { Key } from "@/messages/en";

export default function Tasks() {
  const { t, date } = useI18n();
  const [status, setStatus] = useState("");
  const [limit, setLimit] = useState(30);
  const { data, error, mutate } = useApi<Page<Task>>(`/tasks?status=${status}&limit=${limit}`, { refreshInterval: 5000, keepPreviousData: true });
  const filters: [string, Key][] = [["", "task.all"], ["active", "task.active"], ["succeeded", "status.succeeded"], ["failed", "status.failed"], ["cancelled", "status.cancelled"]];
  return (
    <Content>
      <PageHead title={t("task.title")}><Link href="/" className="inline-flex min-h-9 items-center rounded-lg bg-accent px-3.5 text-sm font-medium text-accent-ink">{t("task.new")}</Link></PageHead>
      <div role="group" aria-label={t("file.status")} className="mb-4 flex flex-wrap gap-1">{filters.map(([v, k]) => <Button key={v} look="quiet" aria-pressed={status === v} className="aria-pressed:bg-tint aria-pressed:text-ink" onClick={() => setStatus(v)}>{t(k)}</Button>)}</div>
      {error && <Problem error={error} onRetry={() => mutate()} />}
      {!data ? !error && <Spinner /> : !data.items.length ? <Empty>{t("task.none")}</Empty> : (
        <ul className="divide-y divide-line border-y border-line">{data.items.map((x) => <li key={x.id}><Link href={`/task?id=${x.id}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-1 py-3 hover:bg-tint">
          <span className="min-w-0 flex-1 basis-60"><span className="block truncate font-medium">{x.title}</span>{x.error && <span className="block truncate text-sm text-bad">{x.error}</span>}</span>
          <span className="text-sm text-soft">{isActive(x.status) ? t(`phase.${x.phase}` as Key) : date(x.created_at, true)}</span><Status value={x.status} /></Link></li>)}</ul>)}
      {data && data.total > data.items.length && limit < 100 && <Button className="mt-4" onClick={() => setLimit(100)}>{t("act.more")}</Button>}
    </Content>
  );
}
