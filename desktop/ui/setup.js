const TEXT = {
  en: { title: "Connect to HYB AI", intro: "This app opens a HYB AI server. The server can run on this computer or somewhere else.", address: "Server address", help: "For a server on this computer, use http://localhost:8000", test: "Test connection", connect: "Connect",
    noServer: "I have no server yet", noServerHelp: "Install Docker, then run these commands in a terminal. The installation guide explains each step.", testing: "Testing", ok: "Connected. HYB AI version {v}.",
    empty: "Enter the server address.", invalid: "This is not a valid address.", insecure: "A server outside your network needs https://, so that your password is protected.", unreachable: "No answer from this address. Check that the server is running.", not_hyb: "Something answers here, but it is not a HYB AI server." },
  tr: { title: "HYB AI'ye bağlan", intro: "Bu uygulama bir HYB AI sunucusunu açar. Sunucu bu bilgisayarda veya başka bir yerde çalışabilir.", address: "Sunucu adresi", help: "Bu bilgisayardaki sunucu için http://localhost:8000 yazın", test: "Bağlantıyı dene", connect: "Bağlan",
    noServer: "Henüz sunucum yok", noServerHelp: "Docker'ı kurun, sonra bu komutları bir terminalde çalıştırın. Kurulum kılavuzu her adımı açıklar.", testing: "Deneniyor", ok: "Bağlandı. HYB AI sürüm {v}.",
    empty: "Sunucu adresini girin.", invalid: "Bu geçerli bir adres değil.", insecure: "Ağınızın dışındaki bir sunucu için, parolanızı korumak üzere https:// gerekir.", unreachable: "Bu adresten yanıt yok. Sunucunun çalıştığından emin olun.", not_hyb: "Burada bir şey yanıt veriyor ama HYB AI sunucusu değil." },
};
const lang = navigator.language.startsWith("tr") ? "tr" : "en", t = TEXT[lang], { invoke } = window.__TAURI__.core;
document.documentElement.lang = lang;
for (const e of document.querySelectorAll("[data-t]")) e.textContent = t[e.dataset.t];
const field = document.querySelector("#address"), message = document.querySelector("#message"), buttons = document.querySelectorAll("button");
const say = (text, kind = "") => { message.textContent = text; message.className = kind; };
async function run(command) {
  const address = field.value || field.placeholder;
  say(t.testing); buttons.forEach((b) => (b.disabled = true));
  try { const v = await invoke(command, { address }); if (command === "test_server") say(t.ok.replace("{v}", v), "good"); }
  catch (e) { say(t[e] ?? String(e), "bad"); }
  buttons.forEach((b) => (b.disabled = false));
}
document.querySelector("#test").addEventListener("click", () => run("test_server"));
document.querySelector("form").addEventListener("submit", (e) => { e.preventDefault(); run("connect"); });
invoke("get_server").then((s) => { if (s) { field.value = s; run("test_server"); } });
