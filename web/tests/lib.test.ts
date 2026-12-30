import { describe, expect, it } from "vitest";
import { linkCitations } from "@/components/rich";
import { CATALOG } from "@/lib/catalog";
import { ApiError, errorText, readEvents } from "@/lib/api";
import { guessCaps } from "@/lib/guess";
import { format } from "@/lib/i18n";
import { en, type Key } from "@/messages/en";
import { tr } from "@/messages/tr";

describe("translations", () => {
  it("has the same keys and placeholders in every language", () => {
    expect(Object.keys(tr).sort()).toEqual(Object.keys(en).sort());
    const vars = (s: string) => [...s.replace(/\{\{.*?\}\}/g, "").matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const k of Object.keys(en) as Key[]) expect(vars(tr[k]), k).toEqual(vars(en[k]));
  });
  it("translates every built-in agent and tool", async () => {
    const { readFileSync } = await import("node:fs");
    const py = (f: string) => readFileSync(`../backend/hyb/${f}`, "utf8");
    expect(Object.keys(CATALOG.tr!.agents).sort()).toEqual([...py("agents/definitions.py").matchAll(/AgentDef\("(\w+)"/g)].map((m) => m[1]).sort());
    expect(Object.keys(CATALOG.tr!.tools).sort()).toEqual([...py("tools/builtin.py").matchAll(/^@tool\("(\w+)"/gm)].map((m) => m[1]).sort());
  });
  it("keeps workflow syntax when it fills in values", () => {
    expect(format("{n} of {{n}} and {missing}", { n: 3 })).toBe("3 of {{n}} and {missing}");
  });
});

describe("event stream", () => {
  const read = async (parts: string[]) => {
    const e = new TextEncoder(), body = new ReadableStream<Uint8Array>({ start(c) { parts.forEach((p) => c.enqueue(e.encode(p))); c.close(); } });
    const out = []; for await (const x of readEvents(body)) out.push(x); return out;
  };
  it("joins events that arrive in pieces", async () => { expect(await read(['data: {"a"', ':1}\n', '\n: keep-alive\n\nid: 4\ndata: {"b":2}\n\n'])).toEqual([{ a: 1 }, { b: 2 }]); });
  it("keeps characters that are split between chunks", async () => {
    const bytes = new TextEncoder().encode('data: {"t":"ğ"}\n\n'), cut = bytes.indexOf(0xc4) + 1;
    const body = new ReadableStream<Uint8Array>({ start(c) { c.enqueue(bytes.slice(0, cut)); c.enqueue(bytes.slice(cut)); c.close(); } });
    for await (const x of readEvents(body)) expect(x).toEqual({ t: "ğ" });
  });
});

describe("helpers", () => {
  it("links only known sources, outside code", () => { expect(linkCitations("A [1] b [9] `x[1]`", new Set([1]))).toBe("A [1](#source-1) b [9] `x[1]`"); });
  it("translates known errors and passes on others", () => {
    const t = (k: Key) => tr[k];
    expect(errorText(new ApiError("no_model", "x", 409), t)).toBe(tr["err.no_model"]);
    expect(errorText(new ApiError("odd", "From the server", 400), t)).toBe("From the server");
  });
  it("guesses abilities from names", () => { expect(guessCaps("text-embedding-3")).toEqual(["embeddings"]); expect(guessCaps("whisper-1")).toEqual(["stt"]); expect(guessCaps("llama3")).toEqual(["chat", "tools"]); });
});
