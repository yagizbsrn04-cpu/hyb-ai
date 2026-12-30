"use strict";
const TEXT = {
  tr: { searching: ["Açılıyor", ""], docker: ["Docker başlatılıyor", "Bilgisayar yeni açıldıysa birkaç dakika sürebilir."], server: ["HYB AI başlatılıyor", "Az kaldı."], choose: ["Sunucuyu değiştir", "HYB AI'nin çalıştığı adresi yazın."],
    retry: "Yeniden dene", change: "Adres yaz", connect: "Bağlan", address: "Sunucu adresi", testing: "Deneniyor",
    error: { no_docker: ["Docker Desktop bulunamadı", "HYB AI'nin çalışması için Docker Desktop kurulu olmalı."], docker_slow: ["Docker açılmadı", "Docker Desktop'ı kendiniz açın, hazır olunca yeniden deneyin."], not_installed: ["HYB AI kurulu değil", "Docker çalışıyor, ama içinde HYB AI bulunamadı."],
      server_slow: ["HYB AI yanıt vermiyor", "Docker Desktop'ta hyb-ai satırının çalıştığına bakın, sonra yeniden deneyin."], unreachable: ["Sunucuya ulaşılamıyor", "Adresi ve bağlantınızı kontrol edin."] },
    form: { empty: "Bir adres yazın.", invalid: "Bu geçerli bir adres değil.", insecure: "Ağınızın dışındaki bir adres https:// ile başlamalı.", unreachable: "Bu adreste çalışan bir HYB AI yok." } },
  en: { searching: ["Opening", ""], docker: ["Starting Docker", "This can take a few minutes after the computer starts."], server: ["Starting HYB AI", "Almost there."], choose: ["Change server", "Enter the address where HYB AI runs."],
    retry: "Try again", change: "Enter address", connect: "Connect", address: "Server address", testing: "Trying",
    error: { no_docker: ["Docker Desktop was not found", "HYB AI needs Docker Desktop to run."], docker_slow: ["Docker did not start", "Open Docker Desktop yourself and try again when it is ready."], not_installed: ["HYB AI is not installed", "Docker is running, but HYB AI is not in it."],
      server_slow: ["HYB AI does not answer", "Check in Docker Desktop that hyb-ai is running, then try again."], unreachable: ["The server cannot be reached", "Check the address and your connection."] },
    form: { empty: "Enter an address.", invalid: "This is not a valid address.", insecure: "An address outside your network must start with https://.", unreachable: "No HYB AI is running at this address." } },
};
const $ = (id) => document.getElementById(id);
let t = TEXT.tr;
function show(s) {
  if (!s?.state) return;
  const error = s.state === "error", choose = s.state === "choose";
  const [text, hint] = error ? t.error[s.detail] ?? [String(s.detail), ""] : t[s.state];
  $("text").textContent = text; $("hint").textContent = hint;
  $("bar").hidden = error || choose; $("actions").hidden = !(error || choose); $("form").hidden = !choose; $("change").hidden = choose;
  if (choose) { $("message").textContent = ""; $("address").value = s.detail ?? ""; $("address").focus(); }
}
$("retry").addEventListener("click", () => window.hyb.retry());
$("change").addEventListener("click", () => show({ state: "choose" }));
$("form").addEventListener("submit", async (e) => {
  e.preventDefault(); $("connect").disabled = true; $("message").textContent = t.testing;
  const problem = await window.hyb.connect($("address").value || $("address").placeholder);
  $("connect").disabled = false; $("message").textContent = problem ? t.form[problem] ?? problem : "";
});
window.hyb.onState(show);
window.hyb.ready().then((s) => {
  t = TEXT[s?.lang] ?? TEXT.tr; document.documentElement.lang = s?.lang ?? "tr";
  $("retry").textContent = t.retry; $("change").textContent = t.change; $("connect").textContent = t.connect; $("label").textContent = t.address; show(s);
});
