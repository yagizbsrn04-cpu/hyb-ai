"use strict";
// Finding and starting the HYB AI server. No Electron in here, so that it can be tested alone.
const DEFAULTS = ["http://localhost:8010", "http://localhost:8000"];

function isLocal(host) {
  const h = host.replace(/^\[|\]$/g, "").toLowerCase();
  if (h === "localhost" || h.endsWith(".localhost") || h.endsWith(".local") || h === "::1") return true;
  const ip = /^(\d+)\.(\d+)\.\d+\.\d+$/.exec(h);
  if (ip) { const a = Number(ip[1]), b = Number(ip[2]); return a === 127 || a === 10 || (a === 192 && b === 168) || (a === 172 && b >= 16 && b <= 31) || (a === 169 && b === 254); }
  return !h.includes(".") && !h.includes(":");
}

/** "server:8000" or a full address. Throws a code that the start page translates. */
function parseServer(input) {
  const text = String(input).trim();
  if (!text) throw new Error("empty");
  let url;
  try { url = new URL(text.includes("://") ? text : `http://${text}`); } catch { throw new Error("invalid"); }
  if (!["http:", "https:"].includes(url.protocol) || !url.hostname || url.username || url.password) throw new Error("invalid");
  // A password sent to a public address without https can be read on the way.
  if (url.protocol === "http:" && !isLocal(url.hostname)) throw new Error("insecure");
  return url.origin;
}

async function check(origin, fetchFn = fetch) {
  try {
    const r = await fetchFn(`${origin}/api/v1/status`, { signal: AbortSignal.timeout(4000), redirect: "error" });
    return r.ok && (await r.json()).app === "hyb-ai";
  } catch { return false; }
}

/**
 * Returns the address of a running server. When none answers and the server belongs to this computer, starts Docker
 * and the containers that were installed under the project name "hyb-ai", and waits.
 * docker: { ready(), launch(), containers(), start(ids) }
 */
async function findServer({ saved, docker, say, checkFn = check, sleep = (ms) => new Promise((r) => setTimeout(r, ms)), dockerTries = 100, serverTries = 90 }) {
  const list = [...new Set([saved, ...DEFAULTS].filter(Boolean))];
  const any = async () => { for (const o of list) if (await checkFn(o)) return o; return null; };
  say("searching");
  const running = await any();
  if (running) return running;
  if (saved && !isLocal(new URL(saved).hostname)) throw new Error("unreachable");
  if (!(await docker.ready())) {
    say("docker");
    if (!(await docker.launch())) throw new Error("no_docker");
    for (let i = 0; !(await docker.ready()); i++) { if (i >= dockerTries) throw new Error("docker_slow"); await sleep(3000); }
  }
  say("server");
  const ids = await docker.containers();
  if (!ids.length) throw new Error("not_installed");
  await docker.start(ids);
  for (let i = 0; i < serverTries; i++) { const o = await any(); if (o) return o; await sleep(2000); }
  throw new Error("server_slow");
}

module.exports = { DEFAULTS, isLocal, parseServer, check, findServer };
