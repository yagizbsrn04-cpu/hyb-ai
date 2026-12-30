"use strict";
const { execFile, spawn } = require("node:child_process");
const { existsSync } = require("node:fs");
const path = require("node:path");

const roots = [process.env.ProgramW6432, process.env.ProgramFiles, process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, "Programs")].filter(Boolean);
const find = (...parts) => roots.map((r) => path.join(r, "Docker", "Docker", ...parts)).find(existsSync);
const cli = () => find("resources", "bin", "docker.exe") ?? "docker";
const run = (args, timeout = 20000) => new Promise((done) => execFile(cli(), args, { timeout, windowsHide: true }, (e, out) => done(e ? null : out)));

module.exports = {
  ready: async () => (await run(["version", "--format", "{{.Server.Version}}"])) !== null,
  launch: async () => {
    const exe = find("Docker Desktop.exe");
    if (!exe) return false;
    spawn(exe, [], { detached: true, stdio: "ignore" }).on("error", () => {}).unref();
    return true;
  },
  containers: async () => ((await run(["ps", "-aq", "--filter", "label=com.docker.compose.project=hyb-ai"])) ?? "").split(/\s+/).filter(Boolean),
  start: (ids) => run(["start", ...ids], 120000),
};
