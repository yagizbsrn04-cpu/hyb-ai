"use client";
import { useMemo } from "react";
import { useApi } from "./api";
import { useI18n } from "./i18n";
import type { Agent, Tool } from "./types";

/** Built-in names come from the server in English. Agents that the user named are never translated. */
type Names = { agents: Record<string, [string, string]>; tools: Record<string, string> };
export const CATALOG: Partial<Record<string, Names>> = {
  tr: {
    agents: {
      orchestrator: ["Orkestratör", "Hedefi anlar, uzmanları seçer ve son yanıtı yazar."],
      planner: ["Planlayıcı", "Karmaşık bir hedefi, birbirine bağlı adımlara böler."],
      quality: ["Kalite denetçisi", "Sonuçlarda eksik, dayanaksız iddia ve çelişki arar."],
      research: ["Araştırma ajanı", "Web'de arar, kaynakları okuyup karşılaştırır ve kaynak göstererek raporlar."],
      vision: ["Görsel ajanı", "Görselleri inceler, içlerindeki metni okur ve karşılaştırır."],
      audio: ["Ses ajanı", "Kayıtların dökümüyle çalışır ve metni seslendirir."],
      video: ["Video ajanı", "Konuşmayı, ekrandaki metni ve kareleri zaman çizgisinde birleştirir."],
      document: ["Belge ajanı", "Belgeleri okur, ilgili yerleri bulur, karşılaştırır ve sayfa göstererek yanıtlar."],
      coding: ["Kod ajanı", "Kodu okur, hata bulur, düzeltme önerir ve yalıtılmış ortamda çalıştırır."],
      data: ["Veri analizi ajanı", "Veri kümelerini inceler, SQL çalıştırır, örüntü bulur ve grafik çizer."],
    },
    tools: {
      file_list: "Dosyaları listele", file_read: "Dosya oku", knowledge_search: "Dosyalarda ara", calculator: "Hesap makinesi", web_search: "Web'de ara", web_fetch: "Web sayfası oku",
      image_analyze: "Görsele bak", image_ocr: "Görseldeki metni oku", media_timeline: "Kaydı oku", video_look: "Video anlarına bak", text_to_speech: "Seslendir", data_profile: "Veriyi incele",
      data_query: "Veriyi sorgula", data_chart: "Grafik çiz", code_search: "Kodda ara", code_tree: "Kod dosyalarını listele", code_run: "Python çalıştır",
    },
  },
};

export function useAgents() {
  const { lang } = useI18n();
  const r = useApi<Agent[]>("/agents");
  const data = useMemo(() => r.data?.map((a) => { const n = a.custom ? undefined : CATALOG[lang]?.agents[a.key]; return n ? { ...a, name: n[0], description: n[1] } : a; }), [r.data, lang]);
  return { ...r, data, error: r.error, mutate: r.mutate };
}
export function useTools() {
  const { lang } = useI18n();
  const r = useApi<Tool[]>("/tools");
  const data = useMemo(() => r.data?.map((x) => ({ ...x, title: CATALOG[lang]?.tools[x.id] ?? x.title })), [r.data, lang]);
  return { data, error: r.error };
}
