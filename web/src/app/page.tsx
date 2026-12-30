"use client";
import { ArrowUp, Settings2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { AttachButton, Chips, defaultOptions, KIND_ICON, TaskOptionFields, useUploads } from "@/components/compose";
import { MARK, useUser, Wordmark } from "@/components/shell";
import { Button, Empty, Problem, Spinner, Status, useAction } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { isActive, type Conversation, type FileRow, type Model, type Page, type Task } from "@/lib/types";
import type { Key } from "@/messages/en";

function List<T>({ title, href, data, error, empty, row }: { title: string; href: string; data?: T[]; error: unknown; empty: string; row: (x: T) => ReactNode }) {
  return <section><h2 className="mb-1.5"><Link href={href} className="hover:underline">{title}</Link></h2>
    {error ? <Problem error={error} /> : !data ? <Spinner /> : data.length ? <ul className="flex flex-col">{data.map(row)}</ul> : <Empty>{empty}</Empty>}</section>;
}
const line = "flex min-h-11 items-center gap-3 rounded-lg px-2 py-1.5 hover:bg-tint";

export default function Home() {
  const { t, num, lang } = useI18n();
  const router = useRouter();
  const { user } = useUser();
  const hour = new Date().getHours(), part = hour < 5 || hour >= 18 ? "home.evening" : hour < 12 ? "home.morning" : "home.afternoon";
  // A name typed in capitals looks like shouting at this size.
  const name = user.name.length > 2 && user.name === user.name.toLocaleUpperCase(lang) ? user.name.toLocaleLowerCase(lang).replace(/(^|\s)\S/g, (c) => c.toLocaleUpperCase(lang)) : user.name;
  const hello = name ? t(part, { name }) : t("home.title");
  const [text, setText] = useState("");
  const [model, setModel] = useState("");
  const [more, setMore] = useState(false);
  const [options, setOptions] = useState(defaultOptions);
  const { files, setFiles, busy: uploading, add } = useUploads();
  const { busy, run } = useAction();
  const { data: models } = useApi<Model[]>("/models");
  const { data: tasks, error: te } = useApi<Page<Task>>("/tasks?limit=20", { refreshInterval: 5000 });
  const { data: recent, error: fe } = useApi<Page<FileRow>>("/files?limit=6");
  const { data: usage } = useApi<{ total: { calls: number; input_tokens: number; output_tokens: number; cost_estimate: number | null } }>("/usage?days=30");
  const active = tasks?.items.filter((x) => isActive(x.status));
  const ready = text.trim().length > 2 && !uploading.length;
  const ask = () => run("ask", async () => {
    const c = await api<Conversation>("POST", "/conversations", {});
    sessionStorage.setItem(`hyb-first-${c.id}`, JSON.stringify({ content: text, files, model }));
    router.push(`/chat?id=${c.id}`);
  });
  const start = () => run("start", async () => {
    const x = await api<Task>("POST", "/tasks", { objective: text, file_ids: files.map((f) => f.id), ...options }, { "idempotency-key": crypto.randomUUID?.() ?? String(Math.random()) });
    router.push(`/task?id=${x.id}`);
  });
  return (
    <div className="relative overflow-x-clip">
      <div className="relative flex min-h-[calc(100dvh-3.5rem)] flex-col items-center justify-center overflow-hidden px-4 py-10 lg:min-h-dvh">
        <svg aria-hidden viewBox="4.8 6 30.4 28" preserveAspectRatio="none" fill="none" stroke="var(--trace)" strokeWidth={3.5} strokeLinecap="round" className="pointer-events-none absolute left-1/2 top-0 h-full w-[min(70rem,170vw)] -translate-x-1/2"><path vectorEffect="non-scaling-stroke" d={MARK} /></svg>
        <Wordmark className="absolute start-9 top-8 hidden text-[1.85rem] lg:block" />
        <div className="relative w-full max-w-[47.5rem]">
      {models && !models.some((m) => m.available && m.capabilities.includes("chat")) && (
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-run-bg px-5 py-4"><div><h2>{t("home.setup")}</h2><p className="text-soft">{t("home.setupHelp")}</p></div>
          <Link href="/models" className="inline-flex min-h-9 items-center rounded-lg bg-accent px-3.5 text-sm font-medium text-accent-ink">{t("home.setupGo")}</Link></div>)}
      <h1 className="mb-8 text-center !text-[clamp(2.4rem,6vw,4.4rem)] lg:mb-10">{hello}</h1>
      <div className="rounded-[22px] border border-line bg-panel p-4 focus-within:border-soft">
        <textarea aria-label={t("home.title")} rows={2} value={text} onChange={(e) => setText(e.target.value)} placeholder={t("home.short")} className="w-full resize-none bg-transparent px-1.5 pt-1 text-[17px] outline-none placeholder:text-soft" />
        <Chips files={files} busy={uploading} onRemove={(id) => setFiles(files.filter((f) => f.id !== id))} />
        {more && <div className="mt-3 border-t border-line pt-3"><TaskOptionFields value={options} onChange={setOptions} /></div>}
        <div className="mt-2 flex flex-wrap items-center gap-1">
          <AttachButton onFiles={add} />
          <Button look="quiet" label={t("opt.title")} aria-expanded={more} icon={<Settings2 size={17} strokeWidth={1.6} />} onClick={() => setMore(!more)} />
          <select aria-label={t("chat.model")} value={model} onChange={(e) => setModel(e.target.value)} className="h-9 min-w-0 max-w-44 truncate rounded-lg bg-panel px-2 text-sm text-soft hover:text-ink"><option value="">{t("chat.modelAuto")}</option>{models?.filter((m) => m.available && m.capabilities.includes("chat")).map((m) => <option key={m.id} value={m.id}>{m.label || m.model}</option>)}</select>
          <span className="ms-auto flex items-center gap-2">
            <Button look="quiet" className="!text-ink" disabled={!ready} busy={busy === "start"} onClick={start}>{t("home.start")}</Button>
            <Button look="primary" className="!size-10 !rounded-xl" label={t("home.ask")} icon={<ArrowUp size={19} />} disabled={!ready} busy={busy === "ask"} onClick={ask} />
          </span>
        </div>
      </div>
      <p className="mt-4 text-center text-sm text-soft"><span className="bg-ground px-2">{t("home.modeHelp")}</span></p>
      </div></div>
      <div className="mx-auto max-w-3xl px-4 pb-16 pt-4">
      {!!active?.length && <div className="mb-9"><List title={t("home.active")} href="/tasks" data={active} error={te} empty={t("home.noActive")} row={(x) => <li key={x.id}><Link className={line} href={`/task?id=${x.id}`}><span className="min-w-0 flex-1 truncate">{x.title}</span><span className="shrink-0 text-sm text-run">{t(`phase.${x.phase}` as Key)}</span></Link></li>} /></div>}
      <div className="grid grid-cols-1 gap-x-10 gap-y-8 md:grid-cols-2">
        <List title={t("home.recentTasks")} href="/tasks" data={tasks?.items.filter((x) => !isActive(x.status)).slice(0, 5)} error={te} empty={t("home.noTasks")} row={(x) => <li key={x.id}><Link className={line} href={`/task?id=${x.id}`}><span className="min-w-0 flex-1 truncate">{x.title}</span><Status value={x.status} /></Link></li>} />
        <List title={t("home.files")} href="/files" data={recent?.items} error={fe} empty={t("home.noFiles")} row={(x) => { const Icon = KIND_ICON[x.kind]; return <li key={x.id}><Link className={line} href={`/file?id=${x.id}`}><Icon size={16} className="shrink-0 text-soft" aria-hidden /><span className="min-w-0 flex-1 truncate">{x.name}</span>{x.status !== "ready" && <Status value={x.status} />}</Link></li>; }} />
      </div>
      {usage && usage.total.calls > 0 && <p className="mt-9 text-sm text-soft"><Link href="/usage" className="font-medium text-ink underline">{t("home.usage")}</Link>: {t("home.tokens", { n: num(usage.total.input_tokens + usage.total.output_tokens) })}{usage.total.cost_estimate != null && `, ${t("home.cost", { n: num(usage.total.cost_estimate, { maximumFractionDigits: 4 }) })}`}</p>}
      </div>
    </div>
  );
}
