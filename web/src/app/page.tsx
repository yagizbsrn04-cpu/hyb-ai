"use client";
import { ListTree, MessageSquareText, Settings2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { AttachButton, Chips, defaultOptions, KIND_ICON, TaskOptionFields, useUploads } from "@/components/compose";
import { Content } from "@/components/shell";
import { Button, Empty, Panel, Problem, Spinner, Status, useAction } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { isActive, type Conversation, type FileRow, type Model, type Page, type Task } from "@/lib/types";
import type { Key } from "@/messages/en";

function List<T>({ title, href, data, error, empty, row }: { title: string; href: string; data?: T[]; error: unknown; empty: string; row: (x: T) => ReactNode }) {
  return <section><h2 className="mb-1.5"><Link href={href} className="hover:underline">{title}</Link></h2>
    {error ? <Problem error={error} /> : !data ? <Spinner /> : data.length ? <ul className="divide-y divide-line border-y border-line">{data.map(row)}</ul> : <Empty>{empty}</Empty>}</section>;
}
const line = "flex min-h-11 items-center gap-3 px-1 py-1.5 hover:bg-tint";

export default function Home() {
  const { t, num, date } = useI18n();
  const router = useRouter();
  const [text, setText] = useState("");
  const [more, setMore] = useState(false);
  const [options, setOptions] = useState(defaultOptions);
  const { files, setFiles, busy: uploading, add } = useUploads();
  const { busy, run } = useAction();
  const { data: models } = useApi<Model[]>("/models");
  const { data: tasks, error: te } = useApi<Page<Task>>("/tasks?limit=20", { refreshInterval: 5000 });
  const { data: chats, error: ce } = useApi<Page<Conversation>>("/conversations?limit=6");
  const { data: recent, error: fe } = useApi<Page<FileRow>>("/files?limit=6");
  const { data: usage } = useApi<{ total: { calls: number; input_tokens: number; output_tokens: number; cost_estimate: number | null } }>("/usage?days=30");
  const active = tasks?.items.filter((x) => isActive(x.status));
  const ready = text.trim().length > 2 && !uploading.length;
  const ask = () => run("ask", async () => {
    const c = await api<Conversation>("POST", "/conversations", {});
    sessionStorage.setItem(`hyb-first-${c.id}`, JSON.stringify({ content: text, files }));
    router.push(`/chat?id=${c.id}`);
  });
  const start = () => run("start", async () => {
    const x = await api<Task>("POST", "/tasks", { objective: text, file_ids: files.map((f) => f.id), ...options }, { "idempotency-key": crypto.randomUUID?.() ?? String(Math.random()) });
    router.push(`/task?id=${x.id}`);
  });
  return (
    <Content wide>
      {models && !models.some((m) => m.available && m.capabilities.includes("chat")) && (
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-run-bg px-4 py-3"><div><h2>{t("home.setup")}</h2><p className="text-soft">{t("home.setupHelp")}</p></div>
          <Link href="/models" className="inline-flex min-h-9 items-center rounded-md bg-accent px-3.5 text-sm font-medium text-accent-ink">{t("home.setupGo")}</Link></div>)}
      <h1 className="mb-3"><label htmlFor="goal">{t("home.title")}</label></h1>
      <Panel className="!p-3 sm:!p-4">
        <textarea id="goal" rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder={t("home.placeholder")} className="w-full resize-y rounded bg-transparent px-1 text-[17px] placeholder:text-soft" />
        <Chips files={files} busy={uploading} onRemove={(id) => setFiles(files.filter((f) => f.id !== id))} />
        {more && <div className="mt-3 border-t border-line pt-3"><TaskOptionFields value={options} onChange={setOptions} /></div>}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <AttachButton onFiles={add} />
          <Button look="quiet" label={t("opt.limits")} aria-expanded={more} icon={<Settings2 size={17} />} onClick={() => setMore(!more)} />
          <span className="ms-auto flex flex-wrap gap-2">
            <Button icon={<MessageSquareText size={16} />} disabled={!ready} busy={busy === "ask"} onClick={ask}>{t("home.ask")}</Button>
            <Button look="primary" icon={<ListTree size={16} />} disabled={!ready} busy={busy === "start"} onClick={start}>{t("home.start")}</Button>
          </span>
        </div>
      </Panel>
      <p className="mb-8 mt-2 text-sm text-soft">{t("home.modeHelp")}</p>
      <div className="grid grid-cols-1 gap-x-10 gap-y-8 md:grid-cols-2">
        <List title={t("home.active")} href="/tasks" data={active} error={te} empty={t("home.noActive")} row={(x) => <li key={x.id}><Link className={line} href={`/task?id=${x.id}`}><span className="min-w-0 flex-1 truncate">{x.title}</span><span className="shrink-0 text-sm text-run">{t(`phase.${x.phase}` as Key)}</span></Link></li>} />
        <List title={t("home.recentTasks")} href="/tasks" data={tasks?.items.filter((x) => !isActive(x.status)).slice(0, 5)} error={te} empty={t("home.noTasks")} row={(x) => <li key={x.id}><Link className={line} href={`/task?id=${x.id}`}><span className="min-w-0 flex-1 truncate">{x.title}</span><Status value={x.status} /></Link></li>} />
        <List title={t("home.chats")} href="/chat" data={chats?.items} error={ce} empty={t("home.noChats")} row={(x) => <li key={x.id}><Link className={line} href={`/chat?id=${x.id}`}><span className="min-w-0 flex-1 truncate">{x.title || t("chat.new")}</span><span className="shrink-0 text-sm text-soft">{date(x.updated_at)}</span></Link></li>} />
        <List title={t("home.files")} href="/files" data={recent?.items} error={fe} empty={t("home.noFiles")} row={(x) => { const Icon = KIND_ICON[x.kind]; return <li key={x.id}><Link className={line} href={`/file?id=${x.id}`}><Icon size={16} className="shrink-0 text-soft" aria-hidden /><span className="min-w-0 flex-1 truncate">{x.name}</span>{x.status !== "ready" && <Status value={x.status} />}</Link></li>; }} />
      </div>
      {usage && usage.total.calls > 0 && <p className="mt-9 text-sm text-soft"><Link href="/usage" className="font-medium text-ink underline">{t("home.usage")}</Link>: {t("home.tokens", { n: num(usage.total.input_tokens + usage.total.output_tokens) })}{usage.total.cost_estimate != null && `, ${t("home.cost", { n: num(usage.total.cost_estimate, { maximumFractionDigits: 4 }) })}`}</p>}
    </Content>
  );
}
