"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { useSWRConfig } from "swr";
import { applyTheme, Logo, Wordmark } from "@/components/shell";
import { Button, Input, Problem, Spinner } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { LANGUAGES, useI18n, type Language } from "@/lib/i18n";
import type { ServerStatus } from "@/lib/types";

export default function Login() {
  const { t, lang, setLang } = useI18n();
  const router = useRouter();
  const { mutate } = useSWRConfig();
  const { data: status, error: down, mutate: again } = useApi<ServerStatus>("/status");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [host, setHost] = useState("");
  useEffect(() => { applyTheme(undefined); setHost(window.location.host); }, []);
  const register = status?.needs_setup || creating;
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget), v = (k: string) => String(f.get(k) ?? "");
    setBusy(true); setError(null);
    try {
      const user = register ? await api("POST", "/auth/register", { email: v("email"), password: v("password"), name: v("name"), language: lang, ...(v("setup") ? { setup_token: v("setup") } : {}) })
        : await api("POST", "/auth/login", { email: v("email"), password: v("password") });
      await mutate("/me", user, { revalidate: false });
      router.replace("/");
    } catch (x) { setError(x); setBusy(false); }
  }
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-sm flex-col justify-center gap-6 p-5">
      <div className="flex flex-col items-center gap-3 pb-2"><Logo size={56} /><Wordmark className="text-4xl" /></div>
      {down ? <Problem error={down} onRetry={() => again()} /> : !status ? <Spinner /> : (
        <form onSubmit={submit} className="flex flex-col gap-4">
          <div><h1>{status.needs_setup ? t("auth.setupTitle") : register ? t("auth.register") : t("auth.signIn")}</h1>{status.needs_setup && <p className="mt-1 text-soft">{t("auth.setupHelp")}</p>}</div>
          <Problem error={error} />
          {register && <Input label={t("auth.name")} name="name" autoComplete="name" maxLength={120} />}
          <Input label={t("auth.email")} name="email" type="email" autoComplete="username" required />
          <Input label={t("auth.password")} name="password" type="password" required minLength={register ? 10 : 1} help={register ? t("auth.passwordHelp") : undefined} autoComplete={register ? "new-password" : "current-password"} />
          {status.setup_token_required && <Input label={t("auth.setupToken")} name="setup" type="password" required autoComplete="off" />}
          <Button type="submit" look="primary" busy={busy} className="min-h-11">{register ? t("auth.register") : t("auth.signIn")}</Button>
          {!status.needs_setup && status.registration_open && <Button look="quiet" onClick={() => { setCreating(!creating); setError(null); }}>{creating ? t("auth.toSignIn") : t("auth.toRegister")}</Button>}
        </form>)}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[13px] text-soft">
        <span>{status && host && t("auth.server", { host, version: status.version })}</span>
        <span className="flex gap-1">{(Object.keys(LANGUAGES) as Language[]).map((l) => <button key={l} type="button" lang={l} aria-pressed={l === lang} onClick={() => setLang(l)} className="rounded px-2 py-1 hover:bg-tint aria-pressed:font-semibold aria-pressed:text-ink">{LANGUAGES[l].name}</button>)}</span>
      </div>
    </main>
  );
}
