"use client";
import { Trash2 } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { Content, useUser } from "@/components/shell";
import { Button, Dialog, Empty, Input, PageHead, Problem, Select, Spinner, Textarea, Toggle, useAction, useUi } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { LANGUAGES, useI18n, type Language } from "@/lib/i18n";
import type { Memory, Prefs } from "@/lib/types";
import type { Key } from "@/messages/en";

const Block = ({ title, children }: { title: string; children: ReactNode }) => <section className="grid grid-cols-1 gap-x-8 gap-y-3 border-t border-line py-7 md:grid-cols-[11rem_minmax(0,1fr)]"><h2>{title}</h2><div className="flex min-w-0 flex-col gap-4">{children}</div></section>;

function MemoryBlock({ prefs, save }: { prefs: Prefs; save: (p: Prefs) => void }) {
  const { t, date } = useI18n();
  const { confirm } = useUi();
  const { busy, run } = useAction();
  const { data, error, mutate } = useApi<Memory[]>("/memories");
  const [text, setText] = useState(""), [until, setUntil] = useState(""), [edit, setEdit] = useState<Memory | null>(null);
  const memory = prefs.memory ?? { use: true, tasks: false };
  const add = (e: FormEvent) => { e.preventDefault(); run("add", async () => { await api("POST", "/memories", { content: text.trim(), expires_at: until ? `${until}T23:59:59Z` : null }); setText(""); setUntil(""); mutate(); }); };
  return <Block title={t("set.memory")}>
    <div><Toggle label={t("set.memoryUse")} checked={memory.use} onChange={(use) => save({ memory: { ...memory, use } })} /><Toggle label={t("set.memoryTasks")} checked={memory.tasks} onChange={(tasks) => save({ memory: { ...memory, tasks } })} /></div>
    <Problem error={error} />
    {data?.length === 0 && <Empty>{t("set.memoryNone")}</Empty>}
    {!!data?.length && <ul className="divide-y divide-line rounded-2xl border border-line bg-panel">{data.map((m) => <li key={m.id} className="flex items-center gap-2 px-3 py-1.5"><button type="button" onClick={() => setEdit(m)} className="min-w-0 flex-1 break-words py-1 text-start hover:underline">{m.content}<span className="block text-[13px] text-soft">{[m.source === "chat" && t("set.memoryFromChat"), m.expires_at && t("set.memoryUntil", { date: date(m.expires_at) })].filter(Boolean).join(", ")}</span></button><Button look="quiet" label={`${t("act.delete")}: ${m.content.slice(0, 40)}`} icon={<Trash2 size={15} />} onClick={() => run(m.id, async () => { await api("DELETE", `/memories/${m.id}`); mutate(); })} /></li>)}</ul>}
    <form onSubmit={add} className="flex flex-wrap items-end gap-3"><Input className="min-w-56 flex-1" label={t("set.memoryAdd")} maxLength={2000} required value={text} onChange={(e) => setText(e.target.value)} /><Input className="w-44" label={t("set.memoryExpires")} type="date" value={until} onChange={(e) => setUntil(e.target.value)} /><Button type="submit" className="min-h-10" busy={busy === "add"}>{t("act.add")}</Button></form>
    {!!data?.length && <Button look="quiet" className="-ms-3 self-start" onClick={async () => { if (await confirm({ title: t("set.memoryClear"), help: t("set.memoryClearHelp") })) run("clear", async () => { await api("DELETE", "/memories"); mutate(); }); }}>{t("set.memoryClear")}</Button>}
    {edit && <Dialog title={t("set.memory")} onClose={() => setEdit(null)}><form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); run("edit", async () => { await api("PUT", `/memories/${edit.id}`, { content: edit.content, expires_at: edit.expires_at }); setEdit(null); mutate(); }); }}><Textarea label={t("set.memoryAdd")} required maxLength={2000} value={edit.content} onChange={(e) => setEdit({ ...edit, content: e.target.value })} /><div className="flex justify-end gap-2"><Button onClick={() => setEdit(null)}>{t("act.cancel")}</Button><Button type="submit" look="primary">{t("act.save")}</Button></div></form></Dialog>}
  </Block>;
}

function SecurityBlock() {
  const { t, date } = useI18n();
  const { toast } = useUi();
  const { busy, run } = useAction();
  const { data, mutate } = useApi<{ id: string; user_agent: string; last_seen_at: string; current: boolean }[]>("/me/sessions");
  const change = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); const form = e.currentTarget, f = new FormData(form); run("pw", async () => { await api("POST", "/me/password", { current: f.get("current"), new: f.get("new") }); form.reset(); toast(t("set.passwordChanged")); mutate(); }); };
  return <Block title={t("set.security")}>
    <form onSubmit={change} className="flex flex-wrap items-end gap-3"><Input className="min-w-48 flex-1" name="current" type="password" required autoComplete="current-password" label={t("set.currentPassword")} /><Input className="min-w-48 flex-1" name="new" type="password" required minLength={10} autoComplete="new-password" label={t("set.newPassword")} placeholder={t("auth.passwordHelp")} /><Button type="submit" className="min-h-10" busy={busy === "pw"}>{t("set.changePassword")}</Button></form>
    <div><h3 className="mb-1">{t("set.sessions")}</h3><ul className="text-sm">{data?.map((s) => <li key={s.id} className="flex items-center gap-3 py-1"><span className="min-w-0 flex-1 truncate" title={s.user_agent}>{s.user_agent || "?"}{s.current && ` (${t("set.thisDevice")})`}</span><span className="shrink-0 text-soft">{date(s.last_seen_at)}</span>{!s.current && <Button look="quiet" onClick={() => run(s.id, async () => { await api("DELETE", `/me/sessions/${s.id}`); mutate(); })}>{t("set.endSession")}</Button>}</li>)}</ul></div>
  </Block>;
}

type System = { registration_open: boolean; version: string; checks: Record<string, boolean>; limits: Record<string, number> };
type Person = { id: string; email: string; name: string; role: "admin" | "user"; is_active: boolean };
function AdminBlock({ me }: { me: string }) {
  const { t, num, date } = useI18n();
  const { run } = useAction();
  const { data: sys, mutate } = useApi<System>("/admin/system");
  const { data: people, mutate: mu } = useApi<Person[]>("/admin/users");
  const [log, setLog] = useState(false);
  const { data: audit } = useApi<{ id: number; action: string; target: string; actor_id: string | null; created_at: string }[]>(log ? "/admin/audit" : null);
  const patch = (id: string, body: object) => run(id, async () => { await api("PATCH", `/admin/users/${id}`, body); mu(); });
  if (!sys || !people) return <Block title={t("set.admin")}><Spinner /></Block>;
  return <Block title={t("set.admin")}>
    <Toggle label={t("set.registration")} checked={sys.registration_open} onChange={(registration_open) => run("reg", async () => { await api("PATCH", "/admin/system", { registration_open }); mutate(); })} />
    <div><h3 className="mb-1">{t("set.users")}</h3><ul className="divide-y divide-line rounded-2xl border border-line bg-panel">{people.map((p) => <li key={p.id} className="flex flex-wrap items-center gap-x-3 px-3 py-2"><span className="min-w-0 flex-1 basis-48 break-words">{p.name || p.email}<span className="block text-[13px] text-soft">{p.email}, {t(`set.role.${p.role}`)}{!p.is_active && `, ${t("set.blocked")}`}</span></span>
      {p.id !== me && <><Button look="quiet" onClick={() => patch(p.id, { role: p.role === "admin" ? "user" : "admin" })}>{p.role === "admin" ? t("set.makeUser") : t("set.makeAdmin")}</Button><Button look="quiet" onClick={() => patch(p.id, { is_active: !p.is_active })}>{p.is_active ? t("set.deactivate") : t("set.activate")}</Button></>}</li>)}</ul></div>
    <div><h3 className="mb-1">{t("set.server")}</h3><dl className="text-sm">{Object.entries(sys.checks).map(([k, ok]) => <div key={k} className="flex justify-between gap-4 py-0.5"><dt>{t(`chk.${k}` as Key)}</dt><dd className={ok ? "text-good" : "text-bad"}>{ok ? t("set.available") : t("set.unavailable")}</dd></div>)}</dl></div>
    <details><summary className="w-fit text-sm font-medium text-accent">{t("set.limits")}</summary><dl className="mt-1 text-sm">{Object.entries(sys.limits).map(([k, v]) => <div key={k} className="flex justify-between gap-4 py-0.5"><dt className="text-soft">{k.replaceAll("_", " ")}</dt><dd className="tabular-nums">{num(v)}</dd></div>)}</dl></details>
    <details onToggle={(e) => setLog(e.currentTarget.open)}><summary className="w-fit text-sm font-medium text-accent">{t("set.audit")}</summary>{!audit ? <Spinner /> : <ul className="mt-1 max-h-72 overflow-y-auto text-sm">{audit.map((a) => <li key={a.id} className="flex flex-wrap gap-x-3 border-b border-line py-1"><span className="text-soft">{date(a.created_at, true)}</span><span>{a.action}</span><span className="text-soft">{people.find((p) => p.id === a.actor_id)?.email}</span></li>)}</ul>}</details>
  </Block>;
}

export default function Settings() {
  const { t, lang, setLang } = useI18n();
  const { user, refresh } = useUser();
  const { toast } = useUi();
  const { busy, run } = useAction();
  const [name, setName] = useState(user.name), [leaving, setLeaving] = useState(false);
  const p = user.preferences, video = p.video ?? { interval_s: 10, max_frames: 48 };
  const [v, setV] = useState({ interval_s: String(video.interval_s), max_frames: String(video.max_frames) });
  const save = (preferences: Prefs) => run("save", async () => { await api("PATCH", "/me", { preferences }); refresh(); });
  const notify = async (on: boolean) => { if (on && (!("Notification" in window) || (await Notification.requestPermission()) !== "granted")) return toast(t("set.notifyDenied"), true); save({ notify_tasks: on }); };
  const leave = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); const f = new FormData(e.currentTarget); run("leave", async () => { await api("POST", "/me/delete", { password: f.get("password") }); window.location.assign("/login"); }); };
  return <Content><PageHead title={t("set.title")} />
    <Block title={t("set.profile")}><form className="flex items-end gap-3" onSubmit={(e) => { e.preventDefault(); run("name", async () => { await api("PATCH", "/me", { name }); refresh(); toast(t("act.saved")); }); }}><Input className="flex-1" label={t("auth.name")} maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /><Button type="submit" className="min-h-10" busy={busy === "name"}>{t("act.save")}</Button></form>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2"><Select label={t("set.language")} value={lang} onChange={(e) => { const l = e.target.value as Language; setLang(l); save({ language: l }); }}>{Object.entries(LANGUAGES).map(([k, x]) => <option key={k} value={k} lang={k}>{x.name}</option>)}</Select>
        <Select label={t("set.theme")} value={p.theme ?? "system"} onChange={(e) => save({ theme: e.target.value as Prefs["theme"] })}>{(["system", "light", "dark"] as const).map((x) => <option key={x} value={x}>{t(`set.theme.${x}`)}</option>)}</Select></div></Block>
    <MemoryBlock prefs={p} save={save} />
    <Block title={t("set.video")}><form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); save({ video: { interval_s: Number(v.interval_s), max_frames: Number(v.max_frames) } }).then(() => toast(t("act.saved"))); }}><Input className="min-w-40 flex-1" type="number" min={1} max={600} required label={t("set.videoInterval")} value={v.interval_s} onChange={(e) => setV({ ...v, interval_s: e.target.value })} /><Input className="min-w-40 flex-1" type="number" min={1} max={500} required label={t("set.videoFrames")} value={v.max_frames} onChange={(e) => setV({ ...v, max_frames: e.target.value })} /><Button type="submit" className="min-h-10">{t("act.save")}</Button></form><p className="text-sm text-soft">{t("set.videoHelp")}</p></Block>
    <Block title={t("set.notify")}><Toggle label={t("set.notifyTasks")} checked={!!p.notify_tasks} onChange={notify} /></Block>
    <SecurityBlock />
    {user.role === "admin" && <AdminBlock me={user.id} />}
    <Block title={t("set.data")}><p className="text-soft">{t("set.deleteHelp")}</p><Button look="danger" className="self-start" onClick={() => setLeaving(true)}>{t("set.delete")}</Button></Block>
    {leaving && <Dialog title={t("set.delete")} onClose={() => setLeaving(false)}><form onSubmit={leave} className="flex flex-col gap-4"><p>{t("set.deleteHelp")}</p><Input label={t("auth.password")} name="password" type="password" required autoComplete="current-password" /><div className="flex justify-end gap-2"><Button onClick={() => setLeaving(false)}>{t("act.cancel")}</Button><Button type="submit" look="danger" busy={busy === "leave"}>{t("set.delete")}</Button></div></form></Dialog>}
  </Content>;
}
