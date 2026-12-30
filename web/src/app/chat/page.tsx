"use client";
import { ArrowUp, Brain, Download, EllipsisVertical, Library, ListTree, MessageSquarePlus, PanelLeft, Pin, RotateCcw, Square, Trash2, Volume2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useSWRConfig } from "swr";
import { AttachButton, Chips, useUploads } from "@/components/compose";
import { Rich } from "@/components/rich";
import { Logo } from "@/components/shell";
import { Button, CopyButton, Dialog, Empty, Input, Problem, Spinner, Textarea, Toggle, useAction, useUi } from "@/components/ui";
import { ApiError, api, apiUrl, stream, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Collection, Conversation, ConversationFull, Message, MiniFile, Model, Page, Task } from "@/lib/types";
import { en, type Key } from "@/messages/en";

type Live = { text: string; note: string } | null;

function Sidebar({ current, onPick }: { current: string | null; onPick: () => void }) {
  const { t } = useI18n();
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(50);
  const { data, error } = useApi<Page<Conversation>>(`/conversations?limit=${limit}&q=${encodeURIComponent(q)}`, { keepPreviousData: true });
  const groups = useMemo(() => {
    const m = new Map<string, Conversation[]>();
    for (const c of data?.items ?? []) { const k = c.pinned ? "\u0000" : c.folder; m.set(k, [...(m.get(k) ?? []), c]); }
    return [...m].sort(([a], [b]) => (a === "\u0000" ? -1 : b === "\u0000" ? 1 : a === "" ? 1 : b === "" ? -1 : a.localeCompare(b)));
  }, [data]);
  return (
    <div className="flex h-full flex-col gap-3 p-3">
      <Link href="/chat" onClick={onPick} className="flex min-h-9 items-center gap-2 rounded-lg border border-line bg-panel px-3.5 text-sm font-medium hover:bg-tint"><MessageSquarePlus size={17} />{t("chat.new")}</Link>
      <input type="search" aria-label={t("chat.search")} placeholder={t("chat.search")} value={q} onChange={(e) => setQ(e.target.value)} className="h-9 rounded-md border border-line bg-panel px-3 text-sm placeholder:text-soft" />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <Problem error={error} />
        {data?.items.length === 0 && <Empty>{t("chat.none")}</Empty>}
        {groups.map(([name, items]) => <section key={name} className="mb-3">{name && <h3 className="flex items-center gap-1.5 px-2 pb-1 text-[13px] text-soft">{name === "\u0000" ? <Pin size={13} aria-label={t("chat.pin")} /> : name}</h3>}
          <ul>{items.map((c) => <li key={c.id}><Link href={`/chat?id=${c.id}`} onClick={onPick} aria-current={c.id === current ? "page" : undefined} className="block truncate rounded-md px-2 py-1.5 text-sm hover:bg-tint aria-[current=page]:bg-tint aria-[current=page]:font-semibold">{c.title || t("chat.new")}</Link></li>)}</ul></section>)}
        {data && data.total > data.items.length && <Button look="quiet" onClick={() => setLimit(limit + 50)}>{t("act.more")}</Button>}
      </div>
    </div>
  );
}

function OptionsDialog({ c, onClose, onChanged }: { c: ConversationFull; onClose: () => void; onChanged: () => void }) {
  const { t } = useI18n();
  const { data: cols } = useApi<Collection[]>("/collections");
  const [title, setTitle] = useState(c.title), [folder, setFolder] = useState(c.folder), [ids, setIds] = useState(c.collection_ids);
  const { busy, run } = useAction();
  return (
    <Dialog title={t("chat.options")} onClose={onClose}>
      <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); run("save", async () => { await api("PATCH", `/conversations/${c.id}`, { title, folder, collection_ids: ids }); onChanged(); onClose(); }); }}>
        <Input label={t("wf.stepTitle")} value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
        <Input label={t("chat.folder")} value={folder} maxLength={80} onChange={(e) => setFolder(e.target.value)} />
        {!!cols?.length && <fieldset><legend className="text-sm font-medium">{t("opt.collections")}</legend>{cols.map((x) => <Toggle key={x.id} label={x.name} help={x.agent_access ? undefined : t("file.agentAccessOff")} disabled={!x.agent_access} checked={ids.includes(x.id)} onChange={(v) => setIds(v ? [...ids, x.id] : ids.filter((i) => i !== x.id))} />)}</fieldset>}
        <div className="flex justify-end gap-2"><Button onClick={onClose}>{t("act.cancel")}</Button><Button type="submit" look="primary" busy={!!busy}>{t("act.save")}</Button></div>
      </form>
    </Dialog>
  );
}

function RememberDialog({ text, onClose }: { text: string; onClose: () => void }) {
  const { t } = useI18n();
  const { toast } = useUi();
  const { busy, run } = useAction();
  const [value, setValue] = useState(text.slice(0, 300));
  return <Dialog title={t("chat.rememberTitle")} onClose={onClose}><form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); run("save", async () => { await api("POST", "/memories", { content: value.trim(), source: "chat" }); toast(t("act.saved")); onClose(); }); }}>
    <Textarea label={t("set.memoryAdd")} help={t("chat.rememberHelp")} value={value} maxLength={2000} required onChange={(e) => setValue(e.target.value)} />
    <div className="flex justify-end gap-2"><Button onClick={onClose}>{t("act.cancel")}</Button><Button type="submit" look="primary" busy={!!busy} disabled={!value.trim()}>{t("act.save")}</Button></div></form></Dialog>;
}

function Listen({ text }: { text: string }) {
  const { t, lang } = useI18n();
  const { busy, run } = useAction();
  const [url, setUrl] = useState("");
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);
  const go = () => run("tts", async () => {
    const r = await fetch(apiUrl("/speech"), { method: "POST", headers: { "x-hyb-client": "web", "content-type": "application/json" }, body: JSON.stringify({ text: text.replace(/[#*_`]|\[\d+\]/g, "").slice(0, 4000), language: lang }) });
    if (!r.ok) { const b = await r.json().catch(() => null); throw new ApiError(b?.error?.code ?? "http", b?.error?.message ?? "HTTP", r.status); }
    setUrl(URL.createObjectURL(await r.blob()));
  });
  // Speech has no caption track because the text itself is above it.
  // eslint-disable-next-line jsx-a11y/media-has-caption
  return url ? <audio src={url} controls autoPlay className="h-9 max-w-56" /> : <Button look="quiet" label={t("chat.listen")} icon={<Volume2 size={16} />} busy={!!busy} onClick={go} />;
}

function Bubble({ m, files, last, busy, onAgain, onRemember }: { m: Message; files: MiniFile[]; last: boolean; busy: boolean; onAgain: () => void; onRemember: (t: string) => void }) {
  const { t, num } = useI18n();
  if (m.role === "user") return (
    <li className="ms-auto flex max-w-[85%] flex-col items-end gap-1.5"><span className="sr-only">{t("chat.you")}</span>
      <Chips files={files.filter((f) => m.file_ids.includes(f.id))} busy={[]} />
      <p className="whitespace-pre-wrap break-words rounded-2xl bg-tint px-4 py-2.5">{m.content}</p></li>);
  const n = (m.meta.input_tokens ?? 0) + (m.meta.output_tokens ?? 0);
  return (
    <li><Rich text={m.content} citations={m.citations} />
      <div className="mt-2 flex flex-col gap-1.5 text-sm">
        {m.status === "stopped" && <p className="text-soft">{t("chat.stopped")}</p>}
        {m.status === "failed" && <p role="alert" className="rounded-md bg-bad-bg px-3 py-2 text-bad">{t("chat.failed")}: {m.error}</p>}
        {m.meta.truncated && <p className="text-run">{t("chat.truncated")}</p>}
        {!!m.meta.removed_citations?.length && <p className="text-run">{t("chat.removed", { n: m.meta.removed_citations.length })}</p>}
        <div className="-ms-2 flex flex-wrap items-center gap-0.5">
          {m.content && <><CopyButton text={m.content} /><Listen text={m.content} /><Button look="quiet" label={t("chat.remember")} icon={<Brain size={16} />} onClick={() => onRemember(m.content)} /></>}
          {last && <Button look="quiet" label={t("chat.regenerate")} icon={<RotateCcw size={16} />} disabled={busy} onClick={onAgain} />}
          {m.meta.model && <span className="ms-1.5 text-[13px] text-soft">{t("chat.meta", { model: m.meta.model, n: num(n) })}</span>}
        </div>
      </div></li>
  );
}

function Chat() {
  const { t } = useI18n();
  const id = useSearchParams().get("id");
  const router = useRouter();
  const { mutate: refreshAll } = useSWRConfig();
  const { confirm } = useUi();
  const { busy, run } = useAction();
  const { data: conv, error, mutate } = useApi<ConversationFull>(id ? `/conversations/${id}` : null, { revalidateOnFocus: false });
  const { data: models } = useApi<Model[]>("/models");
  const { data: tools } = useApi<{ available: boolean }[]>("/tools");
  const uploads = useUploads();
  const [text, setText] = useState(""), [model, setModel] = useState("");
  const [live, setLive] = useState<Live>(null), [pending, setPending] = useState<Message | null>(null), [failure, setFailure] = useState<unknown>(null);
  const [list, setList] = useState<boolean | null>(null), [options, setOptions] = useState(false), [remember, setRemember] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null), end = useRef<HTMLDivElement>(null), stick = useRef(true), started = useRef<string | null>(null);
  const scroller = useRef<HTMLDivElement>(null);

  useEffect(() => { setFailure(null); setLive(null); setPending(null); stick.current = true; return () => abort.current?.abort(); }, [id]);
  useEffect(() => { if (stick.current) end.current?.scrollIntoView({ block: "end" }); }, [conv?.messages.length, live, pending]);

  // Send and Stop share one place. A second click right after sending must not stop the answer.
  const [canStop, setCanStop] = useState(false);
  const answering = !!live;
  useEffect(() => { if (!answering) return setCanStop(false); const x = setTimeout(() => setCanStop(true), 1500); return () => clearTimeout(x); }, [answering]);

  const receive = useCallback(async (conversation: string, path: string, body: object) => {
    const control = new AbortController();
    abort.current = control;
    setLive({ text: "", note: "" }); setFailure(null); stick.current = true;
    try {
      for await (const ev of stream(`/conversations/${conversation}/${path}`, body, control.signal)) {
        if (ev.type === "delta") setLive((l) => ({ text: (l?.text ?? "") + String(ev.text), note: "" }));
        else if (ev.type === "status") setLive((l) => ({ text: l?.text ?? "", note: String(ev.code) }));
        else if (ev.type === "error") setFailure(new ApiError(String(ev.code), String(ev.message), 0));
      }
    } catch (e) { if (!control.signal.aborted) setFailure(e); }
    // After a stop, the server needs a moment to store the part that was written.
    if (control.signal.aborted) await new Promise((r) => setTimeout(r, 300));
    if (abort.current === control) { await mutate(); setLive(null); setPending(null); refreshAll((k) => typeof k === "string" && k.startsWith("/conversations?")); }
  }, [mutate, refreshAll]);

  const say = useCallback(async (conversation: string, content: string, files: MiniFile[], choice = model) => {
    setPending({ id: "pending", seq: 0, role: "user", content, status: "complete", error: null, file_ids: files.map((f) => f.id), citations: [], meta: {} });
    await receive(conversation, "messages", { content, file_ids: files.map((f) => f.id), model_id: choice || null });
  }, [receive, model]);

  // A message written on the Command Center, or before the conversation existed.
  useEffect(() => {
    if (!id || !conv || started.current === id) return;
    const first = sessionStorage.getItem(`hyb-first-${id}`);
    if (!first) return;
    started.current = id;
    sessionStorage.removeItem(`hyb-first-${id}`);
    const { content, files, model: choice } = JSON.parse(first);
    if (choice) setModel(choice);
    say(id, content, files, choice);
  }, [id, conv, say]);

  const send = () => {
    const content = text.trim();
    if (!content || live || uploads.busy.length) return;
    const files = uploads.files;
    setText(""); uploads.setFiles([]);
    if (id) say(id, content, files);
    else run("new", async () => { const c = await api<Conversation>("POST", "/conversations", {}); sessionStorage.setItem(`hyb-first-${c.id}`, JSON.stringify({ content, files, model })); router.push(`/chat?id=${c.id}`); });
  };
  const key = (e: KeyboardEvent) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } };
  const remove = async () => {
    const files = conv?.files.length ?? 0;
    const ok = await confirm({ title: t("chat.deleteTitle"), help: t("chat.deleteHelp"), option: files ? t("chat.deleteFiles") : undefined });
    if (ok) run("delete", async () => { await api("DELETE", `/conversations/${id}?with_files=${ok.option}`); router.push("/chat"); refreshAll((k) => typeof k === "string" && k.startsWith("/conversations?")); });
  };
  const asTask = () => run("task", async () => {
    const x = await api<Task>("POST", "/tasks", { objective: text.trim(), file_ids: uploads.files.map((f) => f.id), collection_ids: conv?.collection_ids ?? [] });
    router.push(`/task?id=${x.id}`);
  });
  const messages = (conv?.messages ?? []).filter((m) => m.status !== "streaming" && !(live && !pending && m.id === conv?.messages.at(-1)?.id && m.role === "assistant"));
  const lastId = messages.at(-1)?.id;
  const chatModels = models?.filter((m) => m.available && m.capabilities.includes("chat")) ?? [];
  return (
    <div className="flex h-[calc(100dvh-3.5rem)] lg:h-dvh">
      <aside aria-label={t("chat.list")} className={`${list ? "fixed inset-x-0 bottom-0 top-14 z-10 bg-ground" : list === null ? "hidden lg:block" : "hidden"} border-line lg:static lg:w-68 lg:shrink-0 lg:border-e`}><Sidebar current={id} onPick={() => { if (window.innerWidth < 1024) setList(false); }} /></aside>
      <section className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-13 shrink-0 items-center gap-1 px-2 sm:px-4">
          <Button look="quiet" label={t("chat.list")} aria-expanded={!!list} icon={<PanelLeft size={18} />} onClick={() => setList(list === null ? window.innerWidth < 1024 : !list)} />
          <h1 className="min-w-0 flex-1 truncate !font-sans !text-[15px] !font-medium !tracking-normal">{conv?.title || t("chat.new")}</h1>
          {!!conv?.collection_ids.length && <span className="flex items-center gap-1 text-sm text-soft" title={t("opt.collections")}><Library size={15} aria-label={t("opt.collections")} />{conv.collection_ids.length}</span>}
          {conv && <>
            <Button look="quiet" label={conv.pinned ? t("chat.unpin") : t("chat.pin")} aria-pressed={conv.pinned} icon={<Pin size={16} fill={conv.pinned ? "currentColor" : "none"} />} onClick={() => run("pin", async () => { await api("PATCH", `/conversations/${id}`, { pinned: !conv.pinned }); mutate(); refreshAll((k) => typeof k === "string" && k.startsWith("/conversations?")); })} />
            <a href={apiUrl(`/conversations/${id}/export`)} download aria-label={t("act.export")} title={t("act.export")} className="grid size-9 place-items-center rounded-md text-soft hover:bg-tint hover:text-ink"><Download size={16} /></a>
            <Button look="quiet" label={t("chat.options")} icon={<EllipsisVertical size={16} />} onClick={() => setOptions(true)} />
            <Button look="quiet" label={t("act.delete")} icon={<Trash2 size={16} />} busy={busy === "delete"} onClick={remove} /></>}
        </div>
        <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto" onScroll={(e) => { const x = e.currentTarget; stick.current = x.scrollHeight - x.scrollTop - x.clientHeight < 80; }}>
          <div className="mx-auto max-w-3xl px-4 py-6">
            {error ? <Problem error={error} onRetry={() => mutate()} /> : id && !conv ? <Spinner /> : !messages.length && !pending && !live && <div className="flex flex-col items-center gap-4 pt-[18vh] text-center"><Logo size={46} /><p className="font-serif text-3xl text-soft">{t("chat.empty")}</p></div>}
            <ol className="flex flex-col gap-7">
              {messages.map((m) => <Bubble key={m.id} m={m} files={conv?.files ?? []} last={m.id === lastId} busy={!!live} onAgain={() => receive(id!, "regenerate", { model_id: model || null })} onRemember={setRemember} />)}
              {pending && <Bubble m={pending} files={[]} last={false} busy onAgain={() => {}} onRemember={() => {}} />}
              {live && <li aria-busy="true">{live.text ? <Rich text={live.text} /> : <Spinner text={live.note && `chat.${live.note}` in en ? t(`chat.${live.note}` as Key) : t("chat.thinking")} />}</li>}
            </ol>
            {!!failure && !live && <div className="mt-5"><Problem error={failure} /></div>}
            <div ref={end} />
          </div>
        </div>
        <div className="shrink-0 px-3 pb-3 sm:px-4"><div className="mx-auto max-w-3xl rounded-3xl border border-line bg-panel p-3 focus-within:border-soft">
          <Chips files={uploads.files} busy={uploads.busy} onRemove={(x) => uploads.setFiles(uploads.files.filter((f) => f.id !== x))} />
          <textarea aria-label={t("chat.placeholder")} placeholder={t("chat.placeholder")} rows={Math.min(8, Math.max(2, text.split("\n").length))} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={key} className="w-full resize-none bg-transparent px-2 py-1.5 outline-none placeholder:text-soft" />
          <div className="flex items-center gap-1.5">
            <AttachButton onFiles={uploads.add} />
            <select aria-label={t("chat.model")} value={model} onChange={(e) => setModel(e.target.value)} className="h-9 min-w-0 max-w-44 truncate rounded-md bg-transparent px-2 text-sm text-soft hover:bg-tint"><option value="">{t("chat.modelAuto")}</option>{chatModels.map((m) => <option key={m.id} value={m.id}>{m.label || m.model}</option>)}</select>
            <span className="ms-auto flex gap-1.5">
              {tools && <Button look="quiet" label={t("chat.toTask")} icon={<ListTree size={17} />} disabled={text.trim().length < 3 || !!uploads.busy.length || !!live} busy={busy === "task"} onClick={asTask} />}
              {live ? <Button look="primary" label={t("chat.stop")} icon={<Square size={14} fill="currentColor" />} disabled={!canStop} onClick={() => abort.current?.abort()} /> : <Button look="primary" label={t("chat.send")} icon={<ArrowUp size={18} />} busy={busy === "new"} disabled={!text.trim() || !!uploads.busy.length} onClick={send} />}
            </span>
          </div></div></div>
      </section>
      {options && conv && <OptionsDialog c={conv} onClose={() => setOptions(false)} onChanged={() => { mutate(); refreshAll((k) => typeof k === "string" && k.startsWith("/conversations?")); }} />}
      {remember !== null && <RememberDialog text={remember} onClose={() => setRemember(null)} />}
    </div>
  );
}
export default function Page() { return <Suspense fallback={<Spinner />}><Chat /></Suspense>; }
