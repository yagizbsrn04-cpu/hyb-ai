"use strict";
const test = require("node:test"), assert = require("node:assert");
const { parseServer, check, findServer } = require("../src/server");

test("addresses", () => {
  assert.equal(parseServer(" localhost:8010 "), "http://localhost:8010");
  assert.equal(parseServer("https://hyb.example.com/chat?x=1"), "https://hyb.example.com");
  assert.equal(parseServer("192.168.1.5:8010"), "http://192.168.1.5:8010");
  for (const [bad, code] of [["", "empty"], ["http://", "invalid"], ["file:///c:/x", "invalid"], ["javascript://x", "invalid"], ["https://a:b@x.com", "invalid"], ["http://example.com", "insecure"], ["8.8.8.8", "insecure"]]) assert.throws(() => parseServer(bad), { message: code }, bad);
});
test("only a real HYB AI server is accepted", async () => {
  const reply = (body, ok = true) => async () => ({ ok, json: async () => body });
  assert.equal(await check("http://x", reply({ app: "hyb-ai" })), true);
  assert.equal(await check("http://x", reply({ app: "other" })), false);
  assert.equal(await check("http://x", async () => { throw new Error("refused"); }), false);
});

function world({ dockerAfter = 0, serverAfter = 0, installed = true, desktop = true, ids = ["a", "b"] } = {}) {
  const log = [], said = []; let up = dockerAfter === 0, polls = 0, started = false, waits = 0;
  return { log, said, args: { say: (s) => said.push(s), sleep: async () => { waits++; if (waits >= dockerAfter && log.includes("launch")) up = true; if (started) polls++; }, checkFn: async (o) => started && polls >= serverAfter && o === "http://localhost:8010",
    docker: { ready: async () => up, launch: async () => { log.push("launch"); return desktop; }, containers: async () => (installed ? ids : []), start: async (x) => { log.push(`start ${x}`); started = true; } }, dockerTries: 10, serverTries: 10 } };
}
test("a running server is used without touching Docker", async () => {
  const w = world();
  assert.equal(await findServer({ ...w.args, checkFn: async (o) => o === "http://localhost:8000" }), "http://localhost:8000");
  assert.deepEqual(w.log, []);
});
test("starts Docker, then the containers, and waits for both", async () => {
  const w = world({ dockerAfter: 4, serverAfter: 3 });
  assert.equal(await findServer(w.args), "http://localhost:8010");
  assert.deepEqual([w.log, w.said], [["launch", "start a,b"], ["searching", "docker", "server"]]);
});
test("says what is wrong", async () => {
  for (const [o, code] of [[{ dockerAfter: 1, desktop: false }, "no_docker"], [{ dockerAfter: 99 }, "docker_slow"], [{ installed: false }, "not_installed"], [{ serverAfter: 99 }, "server_slow"]]) await assert.rejects(findServer(world(o).args), { message: code });
  const w = world();
  await assert.rejects(findServer({ ...w.args, saved: "https://hyb.example.com" }), { message: "unreachable" });
  assert.deepEqual(w.log, []);
});
