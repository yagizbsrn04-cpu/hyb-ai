"use strict";
const { app, BrowserWindow, Menu, ipcMain, shell, session, screen } = require("electron");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const docker = require("./docker");
const { parseServer, check, findServer } = require("./server");

const START = pathToFileURL(path.join(__dirname, "start.html")).href;
const store = () => path.join(app.getPath("userData"), "settings.json");
const load = () => { try { return JSON.parse(fs.readFileSync(store(), "utf8")); } catch { return {}; } };
const save = (patch) => { try { fs.mkdirSync(path.dirname(store()), { recursive: true }); fs.writeFileSync(store(), JSON.stringify({ ...load(), ...patch }, null, 2)); } catch { /* settings are a convenience */ } };
const TR = () => app.getLocale().startsWith("tr");
const t = (tr, en) => (TR() ? tr : en);

let win = null, server = null, last = null, working = false;
const say = (state, detail) => { last = { state, detail }; if (win && !win.isDestroyed()) win.webContents.send("state", last); };

async function begin() {
  if (working || !win) return;
  working = true;
  server = null;
  try {
    if (!win.webContents.getURL().startsWith(START)) await win.loadURL(START);
    open(await findServer({ saved: load().server, docker, say }));
  } catch (e) { say("error", e.message); } finally { working = false; }
}
function open(origin) {
  server = origin;
  save({ server: origin });
  win?.loadURL(origin).catch(() => {});
}

function create() {
  const s = load().window ?? {};
  const visible = Number.isInteger(s.x) && screen.getAllDisplays().some(({ workArea: a }) => s.x < a.x + a.width - 80 && s.x + s.width > a.x + 80 && s.y >= a.y - 10 && s.y < a.y + a.height - 80);
  win = new BrowserWindow({
    width: s.width ?? 1280, height: s.height ?? 840, ...(visible ? { x: s.x, y: s.y } : {}), minWidth: 380, minHeight: 520, title: "HYB AI", backgroundColor: "#1c1c1d", autoHideMenuBar: true,
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: false },
  });
  if (s.maximized) win.maximize();
  win.on("close", () => save({ window: { ...win.getNormalBounds(), maximized: win.isMaximized() } }));
  win.on("closed", () => { win = null; });
  const w = win.webContents;
  const external = (url) => { if (/^https?:\/\//i.test(url)) shell.openExternal(url); };
  // The window shows the chosen server and nothing else. Other links open in the browser.
  w.on("will-navigate", (e) => { if (!server || new URL(e.url).origin !== server) { e.preventDefault(); external(e.url); } });
  w.setWindowOpenHandler(({ url }) => { external(url); return { action: "deny" }; });
  w.on("did-fail-load", (_e, code, _d, url, main) => { if (main && code !== -3 && server && url.startsWith(server)) begin(); });
  w.on("context-menu", (_e, p) => {
    const items = [];
    if (p.isEditable) items.push({ role: "undo", label: t("Geri al", "Undo") }, { type: "separator" }, { role: "cut", label: t("Kes", "Cut"), enabled: p.editFlags.canCut });
    if (p.isEditable || p.selectionText) items.push({ role: "copy", label: t("Kopyala", "Copy"), enabled: p.editFlags.canCopy });
    if (p.isEditable) items.push({ role: "paste", label: t("Yapıştır", "Paste"), enabled: p.editFlags.canPaste });
    if (items.length) items.push({ role: "selectAll", label: t("Tümünü seç", "Select all") });
    if (items.length) Menu.buildFromTemplate(items).popup({ window: win });
  });
  begin();
}

function menu() {
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: "HYB AI", submenu: [
      { label: t("Yeniden bağlan", "Reconnect"), click: begin },
      { label: t("Sunucuyu değiştir", "Change server"), click: async () => { if (!win || working) return; server = null; await win.loadURL(START); say("choose", load().server); } },
      { type: "separator" }, { role: "quit", label: t("Çıkış", "Quit") }] },
    { label: t("Düzen", "Edit"), submenu: [{ role: "undo", label: t("Geri al", "Undo") }, { role: "redo", label: t("Yinele", "Redo") }, { type: "separator" }, { role: "cut", label: t("Kes", "Cut") }, { role: "copy", label: t("Kopyala", "Copy") }, { role: "paste", label: t("Yapıştır", "Paste") }, { role: "selectAll", label: t("Tümünü seç", "Select all") }] },
    { label: t("Görünüm", "View"), submenu: [{ role: "reload", label: t("Yenile", "Reload") }, { role: "zoomIn", label: t("Yakınlaştır", "Zoom in"), accelerator: "CommandOrControl+=" }, { role: "zoomOut", label: t("Uzaklaştır", "Zoom out") }, { role: "resetZoom", label: t("Gerçek boyut", "Actual size") }, { role: "togglefullscreen", label: t("Tam ekran", "Full screen") }] },
  ]));
}

// Only the bundled start page may talk to the app. Pages from a server cannot.
const fromStart = (e) => e.senderFrame?.url.startsWith(START);
ipcMain.handle("ready", (e) => (fromStart(e) ? { ...last, lang: TR() ? "tr" : "en" } : null));
ipcMain.handle("retry", (e) => { if (fromStart(e)) begin(); });
ipcMain.handle("connect", async (e, address) => {
  if (!fromStart(e)) return "invalid";
  try { const origin = parseServer(address); if (!(await check(origin))) return "unreachable"; open(origin); return null; } catch (x) { return x.message; }
});

if (!app.requestSingleInstanceLock()) app.quit();
else {
  // Windows matches notifications and the taskbar icon to the shortcut by this value.
  app.setAppUserModelId(process.execPath);
  app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });
  app.whenReady().then(() => {
    const allowed = (origin, p) => !!server && origin === server && ["notifications", "clipboard-sanitized-write", "fullscreen"].includes(p);
    const originOf = (u) => { try { return new URL(u).origin; } catch { return ""; } };
    session.defaultSession.setPermissionRequestHandler((_w, p, done, d) => done(allowed(originOf(d.requestingUrl), p)));
    session.defaultSession.setPermissionCheckHandler((_w, p, origin) => allowed(originOf(origin), p));
    menu();
    create();
  });
  app.on("window-all-closed", () => app.quit());
}
