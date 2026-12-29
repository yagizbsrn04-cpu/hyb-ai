"use client";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useI18n } from "@/lib/i18n";
import type { Citation } from "@/lib/types";
import { clock } from "./ui";

/** Turns [3] into a link that the renderer below shows as a source button. Code is left alone. */
export function linkCitations(text: string, known: Set<number>): string {
  return text.split(/(```[\s\S]*?```|`[^`]*`)/).map((part, i) => i % 2 ? part : part.replace(/\[(\d{1,3})\](?!\()/g, (m, n) => (known.has(Number(n)) ? `[${n}](#source-${n})` : m))).join("");
}

export function sourcePlace(c: Citation, t: ReturnType<typeof useI18n>["t"]): string {
  if (c.type === "web") { try { return new URL(c.url ?? "").hostname; } catch { return ""; } }
  if (c.page) return t("src.page", { n: c.page });
  if (c.start_ms != null) return clock(c.start_ms);
  return c.label ?? "";
}

function sourceHref(c: Citation): string {
  const q = new URLSearchParams({ id: c.file_id ?? "" });
  if (c.page) q.set("page", String(c.page));
  if (c.start_ms != null) q.set("ms", String(c.start_ms));
  return `/file?${q}`;
}

export function Rich({ text, citations = [], children }: { text: string; citations?: Citation[]; children?: ReactNode }) {
  const { t } = useI18n();
  const [open, setOpen] = useState<number | null>(null);
  const shown = citations.find((c) => c.n === open);
  return (
    <div>
      <div className="prose-hyb">
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={{
          a: ({ href, children: c }) => {
            const n = /^#source-(\d+)$/.exec(href ?? "")?.[1];
            if (n) return <button type="button" aria-label={t("src.n", { n })} aria-expanded={open === Number(n)} onClick={() => setOpen(open === Number(n) ? null : Number(n))}
              className={`mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded px-1 align-[1px] text-xs font-semibold ${open === Number(n) ? "bg-accent text-accent-ink" : "bg-tint text-accent"}`}>{n}</button>;
            return /^https?:\/\//.test(href ?? "") ? <a href={href} target="_blank" rel="noopener noreferrer nofollow">{c}</a> : <span>{c}</span>;
          },
          // A remote picture would report to its server that this answer was read.
          img: ({ alt }) => <span className="text-soft">[{alt}]</span>,
        }}>{linkCitations(text, new Set(citations.map((c) => c.n)))}</ReactMarkdown>
      </div>
      {children}
      {citations.length > 0 && (
        <div className="mt-4 border-t border-line pt-3">
          <h3 className="mb-1.5">{t("src.title")}</h3>
          <ol className="flex flex-col gap-0.5">
            {citations.map((c) => (
              <li key={c.n}><button type="button" aria-expanded={open === c.n} onClick={() => setOpen(open === c.n ? null : c.n)} className="flex w-full items-baseline gap-2 rounded px-1.5 py-1 text-start text-sm hover:bg-sunk">
                <span className="w-5 shrink-0 font-semibold text-accent">{c.n}</span><span className="min-w-0 break-words">{c.title}</span><span className="min-w-0 truncate text-soft">{sourcePlace(c, t)}</span></button>
                {shown?.n === c.n && (
                  <div className="mx-1.5 mb-2 ms-8 rounded-md bg-sunk p-3 text-sm">
                    {c.quote && <p className="max-h-56 overflow-y-auto whitespace-pre-wrap break-words">{c.quote}</p>}
                    {c.type === "file" ? <Link href={sourceHref(c)} className="mt-2 inline-block font-medium text-accent underline">{t("src.open")}</Link>
                      : <a href={/^https?:/.test(c.url ?? "") ? c.url : undefined} target="_blank" rel="noopener noreferrer nofollow" className="mt-2 inline-block break-all font-medium text-accent underline">{c.url}</a>}
                  </div>)}
              </li>))}
          </ol>
        </div>)}
    </div>
  );
}
