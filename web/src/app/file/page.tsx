"use client";
import { Download, RefreshCw, Trash2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Content } from "@/components/shell";
import { Button, bytes, clock, Empty, PageHead, Panel, Problem, Select, Spinner, Status, useAction, useUi } from "@/components/ui";
import { api, fileUrl, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { isActive, type Collection, type FileRow, type Segment } from "@/lib/types";

const SHOWN = ["pages", "slides", "duration_s", "width", "height", "video_codec", "audio_codec", "fps", "author", "title", "make", "model", "datetime", "has_location", "ocr_pages", "files", "skipped", "index"];

function View({ id }: { id: string }) {
  const { t, num, date } = useI18n();
  const q = useSearchParams();
  const router = useRouter();
  const { confirm } = useUi();
  const { busy, run } = useAction();
  const page = Number(q.get("page")) || null, ms = q.get("ms") ? Number(q.get("ms")) : null;
  const [limit, setLimit] = useState(page || ms ? 200 : 40);
  const { data: f, error, mutate } = useApi<FileRow>(`/files/${id}`, { refreshInterval: (d) => (d && isActive(d.status) ? 1500 : 0) });
  const { data: segments } = useApi<Segment[]>(f?.status === "ready" ? `/files/${id}/segments?limit=${limit}` : null, { keepPreviousData: true });
  const { data: cols } = useApi<Collection[]>("/collections");
  const target = useRef<HTMLLIElement>(null), media = useRef<HTMLVideoElement & HTMLAudioElement>(null);
  const loaded = !!segments;
  useEffect(() => { if (loaded) target.current?.scrollIntoView({ block: "center" }); if (ms != null && media.current) media.current.currentTime = ms / 1000; }, [loaded, ms]);
  if (error) return <Problem error={error} />;
  if (!f) return <Spinner />;
  const hit = segments?.findIndex((s) => (page ? s.page === page : ms != null && s.start_ms != null && s.start_ms >= ms));
  const facts = SHOWN.filter((k) => f.meta[k] !== undefined && f.meta[k] !== "" && f.meta[k] !== null);
  const speech = f.meta.speech as { engine?: string; note?: string; language?: string } | undefined, visual = f.meta.visual as { scenes: number; frames: number; described_frames: number; note?: string } | undefined;
  const remove = async () => { if (await confirm({ title: t("file.deleteTitle", { name: f.name }), help: t("file.deleteHelp") })) run("delete", async () => { await api("DELETE", `/files/${id}`); router.push("/files"); }); };
  return (<>
    <PageHead title={f.name}>
      <a href={fileUrl(id)} download={f.name} className="inline-flex min-h-9 items-center gap-2 rounded-md border border-line bg-panel px-3.5 text-sm font-medium hover:bg-sunk"><Download size={16} />{t("act.download")}</a>
      <Button icon={<RefreshCw size={16} />} disabled={isActive(f.status)} busy={busy === "again"} onClick={() => run("again", async () => { await api("POST", `/files/${id}/reindex`); mutate(); })}>{t("file.reindex")}</Button>
      <Button label={t("act.delete")} icon={<Trash2 size={16} />} onClick={remove} />
    </PageHead>
    <p className="mb-5 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-soft"><Status value={f.status} /><span>{t(`kind.${f.kind}`)}</span><span>{bytes(f.size, num)}</span><span>{date(f.created_at, true)}</span>{f.progress && <span role="status">{f.progress}</span>}</p>
    {f.error && <div className="mb-5"><Problem error={new Error(f.error)} /></div>}
    <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_17rem]">
      <div className="flex min-w-0 flex-col gap-5">
        {f.kind === "image" && f.status === "ready" && <img src={fileUrl(id, true)} alt={f.name} className="max-h-[28rem] max-w-full self-start rounded-lg border border-line" />}
        {/* The transcript below is the text alternative. */}
        {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
        {f.kind === "video" && <video ref={media} src={fileUrl(id)} controls className="max-h-[28rem] w-full rounded-lg bg-black" />}
        {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
        {f.kind === "audio" && <audio ref={media} src={fileUrl(id)} controls className="w-full" />}
        <Panel><h2 className="mb-3">{t("file.content")}</h2>
          {f.status !== "ready" ? <p className="text-soft">{f.progress || t(`status.${f.status}`)}</p> : !segments ? <Spinner /> : !segments.length ? <Empty>{t("file.noContent")}</Empty> : (
            <ol className="flex flex-col divide-y divide-line">{segments.map((s, i) => <li key={s.position} ref={i === hit ? target : undefined} className={`flex flex-col gap-1 py-3 ${i === hit ? "-mx-3 rounded-md bg-run-bg px-3" : ""}`}>
              <span className="flex flex-wrap gap-x-3 text-[13px] text-soft">
                {s.page && <span>{t("src.page", { n: s.page })}</span>}
                {s.start_ms != null && <button type="button" className="font-medium text-accent underline" onClick={() => { if (media.current) { media.current.currentTime = s.start_ms! / 1000; media.current.play(); } }}>{clock(s.start_ms)}</button>}
                {s.kind !== "text" && <span>{t(`seg.${s.kind}`)}</span>}{s.speaker && <span className="font-medium">{s.speaker}</span>}{s.label && s.kind !== "frame" && <span className="min-w-0 break-all">{s.label}</span>}</span>
              <p className={`max-h-96 overflow-auto whitespace-pre-wrap break-words ${s.kind === "table" ? "text-sm tabular-nums" : ""}`}>{s.text}</p></li>)}</ol>)}
          {segments && segments.length === limit && limit < 200 && <Button className="mt-3" onClick={() => setLimit(200)}>{t("act.more")}</Button>}
        </Panel>
      </div>
      <Panel className="flex flex-col gap-4">
        <Select label={t("file.collection")} value={f.collection_id ?? ""} onChange={(e) => run("move", async () => { await api("PATCH", `/files/${id}`, { collection_id: e.target.value || null }); mutate(); })}><option value="">{t("file.noCollection")}</option>{cols?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>
        <div><h2 className="mb-1">{t("file.facts")}</h2><dl className="text-sm">
          <div className="flex justify-between gap-3 py-0.5"><dt className="text-soft">{t("file.index")}</dt><dd>{f.vector_index ? t("file.hybrid") : t("file.keyword")}</dd></div>
          {facts.filter((k) => k !== "index").map((k) => <div key={k} className="flex justify-between gap-3 py-0.5"><dt className="text-soft">{k.replaceAll("_", " ")}</dt><dd className="min-w-0 break-words text-end">{typeof f.meta[k] === "number" ? num(f.meta[k] as number) : String(f.meta[k])}</dd></div>)}
          {speech && <div className="flex justify-between gap-3 py-0.5"><dt className="text-soft">{t("seg.transcript")}</dt><dd className="min-w-0 break-words text-end">{speech.engine ?? speech.note}</dd></div>}
          {visual && <div className="flex justify-between gap-3 py-0.5"><dt className="text-soft">{t("seg.frame")}</dt><dd className="min-w-0 break-words text-end">{visual.described_frames}/{visual.frames}{visual.note ? `. ${visual.note}` : ""}</dd></div>}
        </dl></div>
      </Panel>
    </div>
  </>);
}
function Inner() { const id = useSearchParams().get("id"); return <Content wide>{id ? <View key={id} id={id} /> : <Problem error={new Error("?")} />}</Content>; }
export default function Page() { return <Suspense fallback={<Spinner />}><Inner /></Suspense>; }
