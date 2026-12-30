"use client";
import { FileText, Image as ImageIcon, LoaderCircle, Music, Paperclip, Sheet, Video, X, Package } from "lucide-react";
import { useCallback, useRef, useState, type ReactNode } from "react";
import { api, errorText, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Collection, FileRow, Provider } from "@/lib/types";
import { Button, Input, Toggle, useUi } from "./ui";

export const KIND_ICON = { document: FileText, image: ImageIcon, audio: Music, video: Video, data: Sheet, archive: Package };
export const ACCEPT = ".pdf,.docx,.xlsx,.pptx,.txt,.md,.csv,.tsv,.json,.png,.jpg,.jpeg,.webp,.gif,.mp3,.wav,.m4a,.ogg,.flac,.mp4,.mov,.webm,.mkv,.zip,.py,.js,.ts,.java,.go,.rs,.c,.cpp,.html,.css,.sql,.yaml,.yml,.log";

export function useUploads(collection?: string) {
  const { t } = useI18n();
  const { toast } = useUi();
  const [files, setFiles] = useState<{ id: string; name: string; kind: string }[]>([]);
  const [busy, setBusy] = useState<string[]>([]);
  const add = useCallback(async (list: FileList | File[]) => {
    const done: FileRow[] = [];
    for (const f of Array.from(list)) {
      setBusy((b) => [...b, f.name]);
      try {
        const form = new FormData();
        if (collection) form.append("collection_id", collection);
        form.append("file", f);
        const row = await api<FileRow>("POST", "/files", form);
        done.push(row);
        setFiles((x) => [...x, row]);
      } catch (e) { toast(`${t("file.uploadFailed", { name: f.name })}: ${errorText(e, t)}`, true); }
      setBusy((b) => { const i = b.indexOf(f.name); return b.filter((_, j) => j !== i); });
    }
    return done;
  }, [collection, t, toast]);
  return { files, setFiles, busy, add };
}

export function AttachButton({ onFiles, children }: { onFiles: (f: FileList) => void; children?: ReactNode }) {
  const { t } = useI18n();
  const ref = useRef<HTMLInputElement>(null);
  return (<>
    <input ref={ref} type="file" multiple accept={ACCEPT} className="hidden" data-testid="file-input" onChange={(e) => { if (e.target.files?.length) onFiles(e.target.files); e.target.value = ""; }} />
    <Button look={children ? "primary" : "quiet"} label={children ? undefined : t("chat.attach")} icon={<Paperclip size={17} />} onClick={() => ref.current?.click()}>{children}</Button>
  </>);
}

export function Chips({ files, busy, onRemove }: { files: { id: string; name: string; kind: string }[]; busy: string[]; onRemove?: (id: string) => void }) {
  const { t } = useI18n();
  if (!files.length && !busy.length) return null;
  return (
    <ul className="flex flex-wrap gap-1.5">
      {files.map((f) => { const Icon = KIND_ICON[f.kind as keyof typeof KIND_ICON] ?? FileText; return (
        <li key={f.id} className="flex max-w-full items-center gap-1.5 rounded-lg bg-tint px-2.5 py-1 text-sm"><Icon size={14} className="shrink-0" aria-hidden /><span className="truncate">{f.name}</span>
          {onRemove && <button type="button" aria-label={`${t("act.remove")}: ${f.name}`} onClick={() => onRemove(f.id)}><X size={14} /></button>}</li>); })}
      {busy.map((n, i) => <li key={`${n}${i}`} className="flex max-w-full items-center gap-1.5 rounded-md bg-run-bg px-2 py-1 text-sm text-run"><LoaderCircle size={14} className="shrink-0 animate-spin" aria-hidden /><span className="truncate">{t("file.uploading", { name: n })}</span></li>)}
    </ul>
  );
}

export type TaskOptions = { allow_web: boolean; allow_code: boolean; review: boolean; collection_ids: string[]; limits: Record<string, number> };
export const defaultOptions: TaskOptions = { allow_web: false, allow_code: false, review: true, collection_ids: [], limits: {} };
const LIMITS = [["max_steps", "opt.maxSteps"], ["max_iterations", "opt.maxIterations"], ["max_parallel", "opt.maxParallel"], ["max_seconds", "opt.maxSeconds"], ["max_tokens", "opt.maxTokens"], ["max_cost", "opt.maxCost"]] as const;

export function TaskOptionFields({ value, onChange, review = true }: { value: TaskOptions; onChange: (v: TaskOptions) => void; review?: boolean }) {
  const { t } = useI18n();
  const { data: cols } = useApi<Collection[]>("/collections");
  const { data: providers } = useApi<Provider[]>("/providers");
  const { data: tools } = useApi<{ id: string; permission: string; available: boolean }[]>("/tools");
  const canSearch = providers?.some((p) => p.purpose === "search" && p.enabled);
  const canCode = tools?.some((x) => x.permission === "code" && x.available);
  const open = cols?.filter((c) => c.agent_access) ?? [];
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-1 gap-x-6 sm:grid-cols-3">
        <Toggle label={t("opt.web")} help={t("opt.webHelp")} disabled={!canSearch} checked={value.allow_web} onChange={(v) => onChange({ ...value, allow_web: v })} />
        <Toggle label={t("opt.code")} help={canCode === false ? t("err.sandbox_unavailable") : t("opt.codeHelp")} disabled={!canCode} checked={value.allow_code} onChange={(v) => onChange({ ...value, allow_code: v })} />
        {review && <Toggle label={t("opt.review")} help={t("opt.reviewHelp")} checked={value.review} onChange={(v) => onChange({ ...value, review: v })} />}
      </div>
      {open.length > 0 && <fieldset><legend className="text-sm font-medium">{t("opt.collections")}</legend><div className="flex flex-wrap gap-x-5">
        {open.map((c) => <Toggle key={c.id} label={c.name} checked={value.collection_ids.includes(c.id)} onChange={(v) => onChange({ ...value, collection_ids: v ? [...value.collection_ids, c.id] : value.collection_ids.filter((x) => x !== c.id) })} />)}</div></fieldset>}
      <details><summary className="w-fit text-sm font-medium text-accent">{t("opt.limits")}</summary>
        <div className="mt-2 grid grid-cols-2 gap-3 sm:grid-cols-3">
          {LIMITS.map(([k, label]) => <Input key={k} label={t(label)} type="number" min={k === "max_cost" ? 0.01 : 1} step={k === "max_cost" ? "any" : 1} value={value.limits[k] ?? ""}
            onChange={(e) => { const limits = { ...value.limits }; if (e.target.value) limits[k] = Number(e.target.value); else delete limits[k]; onChange({ ...value, limits }); }} />)}
        </div></details>
    </div>
  );
}
