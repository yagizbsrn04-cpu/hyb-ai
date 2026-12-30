"use client";
import { Activity, Blocks, Bot, ChartNoAxesColumn, Cpu, Library, LogOut, Menu, MessageSquareText, Settings, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { SWRConfig } from "swr";
import { api, useApi } from "@/lib/api";
import { I18nProvider, useI18n } from "@/lib/i18n";
import type { Page, Task, User } from "@/lib/types";
import type { Key } from "@/messages/en";
import { Problem, Spinner, UiProvider, useUi } from "./ui";

const NAV: [string, Key, typeof Bot][] = [
  ["/chat", "nav.chat", MessageSquareText], ["/tasks", "nav.tasks", Activity], ["/files", "nav.files", Library], ["/workflows", "nav.workflows", Blocks],
  ["/agents", "nav.agents", Bot], ["/models", "nav.models", Cpu], ["/usage", "nav.usage", ChartNoAxesColumn], ["/settings", "nav.settings", Settings]];
const PARENT: Record<string, string> = { "/task": "/tasks", "/file": "/files", "/workflow": "/workflows" };

const UserCtx = createContext<{ user: User; refresh: () => void } | null>(null);
export function useUser() {
  const c = useContext(UserCtx);
  if (!c) throw new Error("No signed-in user");
  return c;
}

export function applyTheme(theme: string | undefined) {
  const dark = theme === "dark" || (theme !== "light" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}

/** Four curves that meet on one line: separate agents, one result. */
export const MARK = "M20 4v32M20 20C20 11 13 6 5 6M20 20c0-9 7-14 15-14M20 20c0 9-7 14-15 14M20 20c0 9 7 14 15 14";
export function Logo({ size = 30 }: { size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden fill="none" stroke="currentColor" strokeWidth={size > 40 ? 0.9 : 1.5} strokeLinecap="round"><path d={MARK} /></svg>;
}
export const Wordmark = ({ className = "text-[1.75rem]" }: { className?: string }) => <span className={`font-serif leading-none tracking-[0.02em] ${className}`}>HYB AI</span>;

function TaskWatcher() {
  const { t } = useI18n();
  const { toast } = useUi();
  const { user } = useUser();
  const seen = useRef<Map<string, string>>(new Map());
  const { data } = useApi<Page<Task>>("/tasks?limit=20", { refreshInterval: 5000 });
  useEffect(() => {
    for (const task of data?.items ?? []) {
      const before = seen.current.get(task.id);
      if (before && before !== task.status && (before === "queued" || before === "running") && !["queued", "running"].includes(task.status)) {
        const text = task.status === "succeeded" ? t("task.finished", { title: task.title }) : t("task.ended", { title: task.title, status: t(`status.${task.status}` as Key) });
        toast(text, task.status === "failed");
        if (user.preferences.notify_tasks && "Notification" in window && Notification.permission === "granted") new Notification("HYB AI", { body: text });
      }
      seen.current.set(task.id, task.status);
    }
  }, [data, t, toast, user.preferences.notify_tasks]);
  return null;
}

/** rail: icons with a label on hover and focus. Otherwise a list with text, for the phone menu. */
function Nav({ onGo, rail }: { onGo?: () => void; rail?: boolean }) {
  const { t } = useI18n();
  const path = usePathname();
  const here = PARENT[path] ?? path;
  const { data } = useApi<Page<Task>>("/tasks?limit=20", { refreshInterval: 5000 });
  const active = data?.items.filter((x) => x.status === "queued" || x.status === "running").length ?? 0;
  return (
    <ul className={`flex flex-col gap-1 ${rail ? "items-center" : ""}`}>
      {NAV.map(([href, key, Icon]) => (
        <li key={href} className="group relative"><Link href={href} onClick={onGo} aria-label={rail ? t(key) : undefined} aria-current={here === href ? "page" : undefined}
          className={`flex items-center rounded-xl text-soft transition-colors hover:text-ink aria-[current=page]:bg-tint aria-[current=page]:text-ink ${rail ? "size-11 justify-center" : "min-h-11 gap-3.5 px-3"}`}>
          <Icon size={20} strokeWidth={1.5} aria-hidden />{!rail && t(key)}
          {href === "/tasks" && active > 0 && (rail ? <span className="absolute end-2 top-2 size-2 rounded-full bg-run" /> : <span className="ms-auto text-sm text-run">{active}</span>)}
        </Link>{rail && <Tip>{t(key)}</Tip>}</li>))}
    </ul>
  );
}
const Tip = ({ children }: { children: ReactNode }) => <span aria-hidden className="pointer-events-none absolute start-full top-1/2 z-40 ms-2 -translate-y-1/2 whitespace-nowrap rounded-lg bg-ink px-2.5 py-1 text-[13px] text-ground opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100">{children}</span>;

function Frame({ children }: { children: ReactNode }) {
  const { t, setLang, lang } = useI18n();
  const router = useRouter();
  const path = usePathname();
  const { data: user, error, mutate: refresh } = useApi<User>("/me", { revalidateOnFocus: false });
  const [menu, setMenu] = useState(false);
  const signedOut = error?.status === 401;
  const theme = user?.preferences.theme;
  const saved = user?.preferences.language;
  useEffect(() => { if (signedOut && path !== "/login") router.replace("/login"); }, [signedOut, path, router]);
  useEffect(() => { if (saved && saved !== lang) setLang(saved); /* only when the account's setting changes */ // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [saved]);
  useEffect(() => {
    applyTheme(theme);
    const m = window.matchMedia("(prefers-color-scheme: dark)"), f = () => applyTheme(theme);
    m.addEventListener("change", f);
    return () => m.removeEventListener("change", f);
  }, [theme]);
  if (path === "/login") return children;
  if (error && !signedOut) return <main className="mx-auto max-w-lg p-6"><Problem error={error} onRetry={() => refresh()} /></main>;
  if (!user || signedOut) return <main className="p-6"><Spinner /></main>;
  // A full page load drops every cached answer of this account.
  const signOut = async () => { await api("POST", "/auth/logout").catch(() => {}); window.location.assign("/login"); };
  const name = user.name || user.email;
  return (
    <UserCtx.Provider value={{ user, refresh: () => refresh() }}>
      <TaskWatcher />
      <a href="#main" className="sr-only z-50 rounded bg-accent px-3 py-2 text-accent-ink focus:not-sr-only focus:fixed focus:start-2 focus:top-2">{t("app.skip")}</a>
      <div className="flex min-h-dvh flex-col lg:flex-row">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-line bg-ground px-3 lg:hidden">
          <button type="button" className="grid size-10 place-items-center rounded-md hover:bg-tint" aria-label={t("app.menu")} aria-expanded={menu} onClick={() => setMenu(!menu)}>{menu ? <X size={20} /> : <Menu size={20} />}</button>
          <Link href="/" className="flex items-center gap-2.5" aria-label="HYB AI"><Logo size={24} /><Wordmark className="text-xl" /></Link>
        </header>
        {menu && <nav aria-label={t("app.menu")} className="fixed inset-x-0 bottom-0 top-14 z-20 flex flex-col overflow-y-auto bg-ground p-3 lg:hidden"><Nav onGo={() => setMenu(false)} />
          <button type="button" onClick={signOut} className="mt-auto flex min-h-11 items-center gap-3.5 rounded-xl px-3 text-soft"><LogOut size={20} strokeWidth={1.5} aria-hidden />{t("auth.signOut")}</button></nav>}
        <nav aria-label={t("app.menu")} className="sticky top-0 z-20 hidden h-dvh w-19 shrink-0 flex-col items-center border-e border-line bg-side py-5 lg:flex">
          <Link href="/" aria-label={t("nav.home")} className="mb-7 rounded-lg"><Logo /></Link><Nav rail />
          <div className="group relative mt-auto"><button type="button" onClick={signOut} aria-label={t("auth.signOut")} className="grid size-11 place-items-center rounded-xl text-soft hover:text-ink"><LogOut size={19} strokeWidth={1.5} /></button><Tip>{t("auth.signOut")}</Tip></div>
          <div className="group relative mt-2"><Link href="/settings" aria-label={name} className="grid size-9 place-items-center rounded-full border border-line text-sm text-soft hover:text-ink">{[...name][0]?.toLocaleUpperCase(lang)}</Link><Tip>{name}</Tip></div>
        </nav>
        <main id="main" tabIndex={-1} className="min-w-0 flex-1 outline-none">{children}</main>
      </div>
    </UserCtx.Provider>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  return <SWRConfig value={{ revalidateOnFocus: true }}><I18nProvider><UiProvider><Frame>{children}</Frame></UiProvider></I18nProvider></SWRConfig>;
}
export const Content = ({ children, wide, narrow }: { children: ReactNode; wide?: boolean; narrow?: boolean }) => <div className={`mx-auto w-full px-4 py-6 sm:px-7 lg:py-9 ${narrow ? "max-w-3xl" : wide ? "max-w-6xl" : "max-w-5xl"}`}>{children}</div>;
