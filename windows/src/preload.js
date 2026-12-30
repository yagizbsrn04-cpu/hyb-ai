"use strict";
const { contextBridge, ipcRenderer } = require("electron");
if (location.protocol === "file:") contextBridge.exposeInMainWorld("hyb", {
  ready: () => ipcRenderer.invoke("ready"), retry: () => ipcRenderer.invoke("retry"), connect: (a) => ipcRenderer.invoke("connect", a),
  onState: (f) => ipcRenderer.on("state", (_e, s) => f(s)),
});
