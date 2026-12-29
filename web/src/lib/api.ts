"use client";
import useSWR, { type SWRConfiguration } from "swr";
import type { Key } from "@/messages/en";
import { en } from "@/messages/en";

const BASE = "/api/v1";

export class ApiError extends Error {
  constructor(public code: string, message: string, public status: number) { super(message); }
}

/** Known codes are translated. Other messages come from the server, in English. */
export function errorText(e: unknown, t: (k: Key) => string): string {
  if (e instanceof ApiError) return `err.${e.code}` in en ? t(`err.${e.code}` as Key) : e.message;
  return e instanceof Error ? e.message : String(e);
}

async function fail(r: Response): Promise<never> {
  const body = await r.json().catch(() => null);
  throw new ApiError(body?.error?.code ?? "http", body?.error?.message ?? `HTTP ${r.status}`, r.status);
}

async function send(path: string, init: RequestInit): Promise<Response> {
  let r: Response;
  try {
    r = await fetch(BASE + path, { credentials: "same-origin", ...init, headers: { "x-hyb-client": "web", ...init.headers } });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError("network", "network", 0);
  }
  return r.ok ? r : fail(r);
}

export async function api<T = unknown>(method: string, path: string, body?: unknown, headers?: Record<string, string>): Promise<T> {
  const form = body instanceof FormData;
  const r = await send(path, { method, body: form ? body : body === undefined ? undefined : JSON.stringify(body), headers: { ...(form || body === undefined ? {} : { "content-type": "application/json" }), ...headers } });
  return (r.status === 204 ? undefined : await r.json()) as T;
}

export function useApi<T>(path: string | null, options?: SWRConfiguration<T, ApiError>) {
  return useSWR<T, ApiError>(path, (p: string) => api<T>("GET", p), { shouldRetryOnError: (e) => e.code === "network" || e.code === "rate_limited", ...options });
}

/** Splits a server-sent event stream into JSON events, whatever way the network cuts the bytes. */
export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<Record<string, unknown>> {
  const reader = body.getReader(), decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() ?? "";
      for (const b of blocks) {
        const data = b.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trim()).join("");
        if (data) yield JSON.parse(data);
      }
      if (done) return;
    }
  } finally { reader.cancel().catch(() => {}); }
}

export async function* stream(path: string, body: unknown, signal: AbortSignal) {
  const r = await send(path, { method: "POST", body: JSON.stringify(body), headers: { "content-type": "application/json" }, signal });
  yield* readEvents(r.body!);
}

export const fileUrl = (id: string, preview = false) => `${BASE}/files/${id}/content${preview ? "?preview=true" : ""}`;
export const apiUrl = (path: string) => BASE + path;
