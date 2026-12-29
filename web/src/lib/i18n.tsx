"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { en, type Key } from "@/messages/en";
import { tr } from "@/messages/tr";

// To add a language, add its dictionary and one line here. Layout uses logical directions, so RTL needs only dir: "rtl".
export const LANGUAGES = {
  en: { name: "English", dir: "ltr", messages: en as Record<Key, string> },
  tr: { name: "Türkçe", dir: "ltr", messages: tr },
} as const;
export type Language = keyof typeof LANGUAGES;
export type Vars = Record<string, string | number>;

export function format(text: string, vars?: Vars): string {
  // {{name}} is workflow syntax shown to the user and stays as it is.
  return vars ? text.replace(/(?<!\{)\{(\w+)\}(?!\})/g, (m, k) => (k in vars ? String(vars[k]) : m)) : text;
}

type I18n = { lang: Language; setLang: (l: Language) => void; t: (k: Key, v?: Vars) => string; num: (n: number, o?: Intl.NumberFormatOptions) => string; date: (d: string, time?: boolean) => string };
const Ctx = createContext<I18n | null>(null);

function initial(): Language {
  try {
    const saved = localStorage.getItem("hyb-lang");
    if (saved && saved in LANGUAGES) return saved as Language;
  } catch { /* storage can be blocked */ }
  return typeof navigator !== "undefined" && navigator.language.startsWith("tr") ? "tr" : "en";
}

export function I18nProvider({ children, start }: { children: ReactNode; start?: Language }) {
  const [lang, set] = useState<Language>(start ?? "en");
  useEffect(() => { if (!start) set(initial()); }, [start]);
  useEffect(() => { document.documentElement.lang = lang; document.documentElement.dir = LANGUAGES[lang].dir; }, [lang]);
  const setLang = useCallback((l: Language) => { set(l); try { localStorage.setItem("hyb-lang", l); } catch { /* storage can be blocked */ } }, []);
  const value = useMemo<I18n>(() => ({
    lang, setLang,
    t: (k, v) => format(LANGUAGES[lang].messages[k] ?? k, v),
    num: (n, o) => new Intl.NumberFormat(lang, o).format(n),
    date: (d, time) => new Intl.DateTimeFormat(lang, time ? { dateStyle: "medium", timeStyle: "short" } : { dateStyle: "medium" }).format(new Date(d)),
  }), [lang, setLang]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useI18n(): I18n {
  const c = useContext(Ctx);
  if (!c) throw new Error("I18nProvider is missing");
  return c;
}
