"use client";
import { FolderPlus, Lock, Pencil, RefreshCw, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState, type DragEvent, type FormEvent } from "react";
import { AttachButton, KIND_ICON, useUploads } from "@/components/compose";
import { sourcePlace } from "@/components/rich";
import { Content } from "@/components/shell";
import { Button, bytes, Dialog, Empty, Input, PageHead, Problem, Spinner, Status, Toggle, useAction, useUi } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { isActive, type Citation, type Collection, type FileRow, type Page } from "@/lib/types";

function CollectionDialog({ c, onClose, onDone }: { c: Collection | null; onClose: () => void; onDone: () => void }) {
  const { t } = useI18n();
  const { busy, run } = useAction();
  const [name, setName] = useState(c?.name ?? ""), [description, setDescription] = useState(c?.description ?? ""), [access, setAccess] = useState(c?.agent_access ?? true);
  const save = (e: FormEvent) => { e.preventDefault(); run("save", async () => { await api(c ? "PUT" : "POST", c ? `/collections/${c.id}` : "/collections", { name, description, agent_access: access }); onDone(); onClose(); }); };
  return <Dialog title={c ? c.name : t("file.newCollection")} onClose={onClose}><form onSubmit={save} className="flex flex-col gap-4">
    <Input label={t("file.name")} required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
    <Input label={t("file.description")} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} />
    <Toggle label={t("file.agentAccess")} checked={access} onChange={setAccess} />
    <div className="flex justify-end gap-2"><Button onClick={onClose}>{t("act.cancel")}</Button><Button type="submit" look="primary" busy={!!busy}>{t("act.save")}</Button></div></form></Dialog>;
}

export default function Files() {
  const { t, num, date } = useI18n();
  const { confirm } = useUi();
  const { busy, run } = useAction();
  const [col, setCol] = useState(""), [limit, setLimit] = useState(50), [query, setQuery] = useState(""), [hits, setHits] = useState<(Citation & { score: number })[] | null>(null);
  const [edit, setEdit] = useState<Collection | "new" | null>(null), [over, setOver] = useState(false);
  const { data: cols, mutate: mutateCols } = useApi<Collection[]>("/collections");
  const { data, error, mutate } = useApi<Page<FileRow>>(`/files?limit=${limit}${col ? `&collection_id=${col}` : ""}`, { keepPreviousData: true, refreshInterval: (d) => (d?.items.some((f) => isActive(f.status)) ? 1500 : 0) });
  const up = useUploads(col || undefined);
  const add = async (f: FileList) => { await up.add(f); up.setFiles([]); mutate(); mutateCols(); };
  const current = cols?.find((c) => c.id === col);
  const search = (e: FormEvent) => { e.preventDefault(); if (!query.trim()) return setHits(null); run("search", async () => setHits(await api("POST", "/search", { query, collection_id: col || null }))); };
  const remove = async (f: FileRow) => { if (await confirm({ title: t("file.deleteTitle", { name: f.name }), help: t("file.deleteHelp") })) run(f.id, async () => { await api("DELETE", `/files/${f.id}`); mutate(); mutateCols(); }); };
  const removeCol = async (c: Collection) => {
    const ok = await confirm({ title: t("file.deleteTitle", { name: c.name }), help: t("file.collectionDeleteHelp"), option: c.files ? t("file.collectionDeleteFiles", { n: c.files }) : undefined, action: t("file.collectionDelete") });
    if (ok) run("col", async () => { await api("DELETE", `/collections/${c.id}?with_files=${ok.option}`); setCol(""); mutateCols(); mutate(); });
  };
  const drop = (e: DragEvent) => { e.preventDefault(); setOver(false); if (e.dataTransfer.files.length) add(e.dataTransfer.files); };
  return (
    <Content wide>
      <PageHead title={t("file.title")}><Button icon={<FolderPlus size={16} />} onClick={() => setEdit("new")}>{t("file.newCollection")}</Button><AttachButton onFiles={add}>{t("file.add")}</AttachButton></PageHead>
      <form role="search" onSubmit={search} className="mb-5 flex gap-2"><input type="search" aria-label={t("file.search")} placeholder={t("file.search")} value={query} onChange={(e) => { setQuery(e.target.value); if (!e.target.value) setHits(null); }} className="h-10 min-w-0 flex-1 rounded-md border border-line bg-panel px-3 placeholder:text-soft" /><Button type="submit" busy={busy === "search"}>{t("act.search")}</Button></form>
      {hits && <section className="mb-7"><h2 className="mb-2">{t("file.hits")}</h2>{hits.length ? <ul className="flex flex-col gap-2">{hits.map((h) => <li key={h.n} className="rounded-md border border-line bg-panel p-3"><Link href={`/file?id=${h.file_id}${h.page ? `&page=${h.page}` : ""}${h.start_ms != null ? `&ms=${h.start_ms}` : ""}`} className="font-medium text-accent underline">{h.title}</Link> <span className="text-sm text-soft">{sourcePlace(h, t)}</span><p className="mt-1 line-clamp-3 break-words text-sm">{h.quote}</p></li>)}</ul> : <Empty>{t("file.noHits")}</Empty>}</section>}
      <div role="group" aria-label={t("file.collection")} className="mb-3 flex flex-wrap items-center gap-1">
        <Button look="quiet" aria-pressed={!col} className="aria-pressed:bg-tint aria-pressed:text-ink" onClick={() => setCol("")}>{t("file.all")}</Button>
        {cols?.map((c) => <Button key={c.id} look="quiet" aria-pressed={col === c.id} className="aria-pressed:bg-tint aria-pressed:text-ink" onClick={() => setCol(c.id)} icon={c.agent_access ? undefined : <Lock size={13} aria-label={t("file.agentAccessOff")} />}>{c.name} ({c.files})</Button>)}
        {current && <span className="ms-auto flex"><Button look="quiet" label={t("act.edit")} icon={<Pencil size={15} />} onClick={() => setEdit(current)} /><Button look="quiet" label={t("file.collectionDelete")} icon={<Trash2 size={15} />} onClick={() => removeCol(current)} /></span>}
      </div>
      {current?.description && <p className="mb-3 text-soft">{current.description}</p>}
      {error && <Problem error={error} onRetry={() => mutate()} />}
      {/* Dropping is an extra; the button above does the same with a keyboard. */}
      { }
      <div onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop} className={`overflow-hidden rounded-2xl border bg-panel ${over ? "border-accent" : "border-line"}`}>
        {up.busy.map((n, i) => <p key={i} role="status" className="border-b border-line px-4 py-2.5 text-sm text-run">{t("file.uploading", { name: n })}</p>)}
        {!data ? !error && <div className="px-4"><Spinner /></div> : !data.items.length ? <div className="px-4 py-3"><p className="font-medium">{t("file.none")}</p><p className="text-soft">{t("file.drop")}</p><p className="mt-1 text-sm text-soft">{t("file.formats")}</p></div> : (
          <ul className="divide-y divide-line">{data.items.map((f) => { const Icon = KIND_ICON[f.kind]; return (
            <li key={f.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5">
              <Icon size={18} className="shrink-0 text-soft" aria-label={t(`kind.${f.kind}`)} />
              <span className="min-w-0 flex-1 basis-52"><Link href={`/file?id=${f.id}`} className="block truncate font-medium hover:underline">{f.name}</Link><span className={`block truncate text-[13px] ${f.error ? "text-bad" : "text-soft"}`}>{f.error || f.progress || `${bytes(f.size, num)}, ${date(f.created_at)}`}</span></span>
              <Status value={f.status} />
              <span className="flex"><Button look="quiet" label={t("file.reindex")} icon={<RefreshCw size={15} />} disabled={isActive(f.status)} onClick={() => run(f.id, async () => { await api("POST", `/files/${f.id}/reindex`); mutate(); })} /><Button look="quiet" label={`${t("act.delete")}: ${f.name}`} icon={<Trash2 size={15} />} onClick={() => remove(f)} /></span>
            </li>); })}</ul>)}
      </div>
      {data && data.total > data.items.length && limit < 100 && <Button className="mt-3" onClick={() => setLimit(100)}>{t("act.more")}</Button>}
      {edit && <CollectionDialog c={edit === "new" ? null : edit} onClose={() => setEdit(null)} onDone={() => { mutateCols(); }} />}
    </Content>
  );
}
