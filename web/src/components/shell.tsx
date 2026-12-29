"use client";
import { Activity, Blocks, Bot, ChartNoAxesColumn, Cpu, House, Library, LogOut, Menu, MessageSquareText, Settings, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { SWRConfig } from "swr";
import { api, useApi } from "@/lib/api";
import { I18nProvider, useI18n } from "@/lib/i18n";
import type { Page, Task, User } from "@/lib/types";
import type { Key } from "@/messages/en";
import { Problem, Spinner, UiProvider, useUi } from "./ui";

const NAV: [string, Key, typeof House][] = [
  ["/", "nav.home", House], ["/chat", "nav.chat", MessageSquareText], ["/tasks", "nav.tasks", Activity], ["/files", "nav.files", Library], ["/workflows", "nav.workflows", Blocks],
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

export function Logo() {
  // Three strands that cross: chat, tools and agents joined in one run.
  return (
    <svg width="28" height="28" viewBox="0 0 28 28" aria-hidden fill="none" strokeWidth="3.2" strokeLinecap="round">
      <path d="M4 6c8 0 12 16 20 16" stroke="var(--accent)" /><path d="M4 22C12 22 16 6 24 6" stroke="var(--run)" /><path d="M4 14h5M19 14h5" stroke="var(--lane-vision)" />
    </svg>
  );
}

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

function Nav({ onGo }: { onGo?: () => void }) {
  const { t } = useI18n();
  const path = usePathname();
  const here = PARENT[path] ?? path;
  const { data } = useApi<Page<Task>>("/tasks?limit=20", { refreshInterval: 5000 });
  const active = data?.items.filter((x) => x.status === "queued" || x.status === "running").length ?? 0;
  return (
    <ul className="flex flex-col gap-0.5">
      {NAV.map(([href, key, Icon]) => (
        <li key={href}><Link href={href} onClick={onGo} aria-current={here === href ? "page" : undefined}
          className="flex min-h-10 items-center gap-3 rounded-md px-3 text-[15px] text-soft hover:bg-tint hover:text-ink aria-[current=page]:bg-tint aria-[current=page]:font-semibold aria-[current=page]:text-ink">
          <Icon size={18} aria-hidden />{t(key)}
          {href === "/tasks" && active > 0 && <span className="ms-auto rounded bg-run-bg px-1.5 text-[13px] font-semibold text-run">{active}</span>}
        </Link></li>))}
    </ul>
  );
}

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
  const account = (
    <div className="mt-auto flex items-center gap-2 border-t border-line pt-3">
      <span className="min-w-0 flex-1 truncate ps-3 text-sm" title={user.email}>{user.name || user.email}</span>
      <button type="button" onClick={signOut} aria-label={t("auth.signOut")} title={t("auth.signOut")} className="grid size-9 place-items-center rounded-md text-soft hover:bg-tint hover:text-ink"><LogOut size={17} /></button>
    </div>
  );
  return (
    <UserCtx.Provider value={{ user, refresh: () => refresh() }}>
      <TaskWatcher />
      <a href="#main" className="sr-only z-50 rounded bg-accent px-3 py-2 text-accent-ink focus:not-sr-only focus:fixed focus:start-2 focus:top-2">{t("app.skip")}</a>
      <div className="flex min-h-dvh flex-col lg:flex-row">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-line bg-ground px-3 lg:hidden">
          <button type="button" className="grid size-10 place-items-center rounded-md hover:bg-tint" aria-label={t("app.menu")} aria-expanded={menu} onClick={() => setMenu(!menu)}>{menu ? <X size={20} /> : <Menu size={20} />}</button>
          <Logo /><span className="font-bold tracking-tight">HYB AI</span>
        </header>
        {menu && <nav aria-label={t("app.menu")} className="fixed inset-x-0 bottom-0 top-14 z-20 flex flex-col overflow-y-auto bg-ground p-3 lg:hidden"><Nav onGo={() => setMenu(false)} />{account}</nav>}
        <nav aria-label={t("app.menu")} className="sticky top-0 hidden h-dvh w-60 shrink-0 flex-col p-3 lg:flex"><Link href="/" className="mb-5 mt-1 flex items-center gap-2.5 px-2.5 text-lg font-bold tracking-tight"><Logo />HYB AI</Link><Nav />{account}</nav>
        <main id="main" tabIndex={-1} className="min-w-0 flex-1 outline-none">{children}</main>
      </div>
    </UserCtx.Provider>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  return <SWRConfig value={{ revalidateOnFocus: true }}><I18nProvider><UiProvider><Frame>{children}</Frame></UiProvider></I18nProvider></SWRConfig>;
}
export const Content = ({ children, wide }: { children: ReactNode; wide?: boolean }) => <div className={`mx-auto w-full px-4 py-6 sm:px-7 lg:py-9 ${wide ? "max-w-6xl" : "max-w-5xl"}`}>{children}</div>;
