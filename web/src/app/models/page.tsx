"use client";
import { Pencil, Plus, PlugZap, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Content, useUser } from "@/components/shell";
import { Button, Dialog, Empty, Input, PageHead, Panel, Problem, Select, Spinner, Toggle, useAction, useUi } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { guessCaps } from "@/lib/guess";
import { useI18n } from "@/lib/i18n";
import { CAPS, type Capability, type Check, type Model, type Provider, type ProviderKind } from "@/lib/types";
import type { Key } from "@/messages/en";

function ProviderDialog({ p, onClose, onDone }: { p: Provider | null; onClose: () => void; onDone: () => void }) {
  const { t } = useI18n();
  const { busy, run } = useAction();
  const { data: kinds } = useApi<ProviderKind[]>("/provider-kinds");
  const [kind, setKind] = useState(p?.kind ?? "openai"), [name, setName] = useState(p?.name ?? ""), [url, setUrl] = useState(p?.base_url ?? ""), [key, setKey] = useState("");
  const spec = kinds?.find((k) => k.kind === kind), label = t(`kindp.${kind}` as Key), moved = !!p && p.has_key && url !== p.base_url;
  const save = (e: FormEvent) => { e.preventDefault(); run("save", async () => {
    const body = { name: name || label, base_url: url === spec?.base_url && !p ? "" : url, ...(key ? { api_key: key } : {}) };
    await api(p ? "PATCH" : "POST", p ? `/providers/${p.id}` : "/providers", p ? body : { ...body, kind }); onDone(); onClose(); }); };
  return <Dialog title={p ? p.name : t("model.addProvider")} onClose={onClose}><form onSubmit={save} className="flex flex-col gap-4">
    {!p && <Select label={t("model.kind")} value={kind} onChange={(e) => { setKind(e.target.value); setUrl(""); }}>
      <optgroup label={t("model.models")}>{kinds?.filter((k) => k.purpose === "models").map((k) => <option key={k.kind} value={k.kind}>{t(`kindp.${k.kind}` as Key)}</option>)}</optgroup>
      <optgroup label={t("model.search")}>{kinds?.filter((k) => k.purpose === "search").map((k) => <option key={k.kind} value={k.kind}>{t(`kindp.${k.kind}` as Key)}</option>)}</optgroup></Select>}
    <Input label={t("model.name")} value={name} placeholder={label} maxLength={120} onChange={(e) => setName(e.target.value)} />
    <Input label={t("model.url")} type="url" value={url} placeholder={spec?.base_url || "https://"} required={!!spec && !spec.base_url} onChange={(e) => setUrl(e.target.value)} />
    <Input label={t("model.key")} type="password" autoComplete="off" value={key} required={!!spec?.needs_key && (!p || moved)} onChange={(e) => setKey(e.target.value)} help={moved ? t("model.keyMoved") : p?.has_key ? `${t("model.keySaved", { hint: p.key_hint })}. ${t("model.keyHelp")}` : t("model.keyHelp")} />
    <div className="flex justify-end gap-2"><Button onClick={onClose}>{t("act.cancel")}</Button><Button type="submit" look="primary" busy={!!busy}>{t("act.save")}</Button></div></form></Dialog>;
}

function ModelDialog({ m, provider, onClose, onDone }: { m: Model | null; provider: Provider; onClose: () => void; onDone: () => void }) {
  const { t } = useI18n();
  const { busy, run } = useAction();
  const [found, setFound] = useState<{ id: string; label?: string; context_window?: number; max_output_tokens?: number }[]>([]);
  const n = (x: number | null | undefined) => (x == null ? "" : String(x));
  const [v, set] = useState({ model: m?.model ?? "", label: m?.label ?? "", context_window: n(m?.context_window ?? 32000), max_output_tokens: n(m?.max_output_tokens ?? 4096), temperature: n(m?.temperature), timeout_s: n(m?.timeout_s ?? 120), max_retries: n(m?.max_retries ?? 2), price_in: n(m?.price_in), price_out: n(m?.price_out), priority: n(m?.priority ?? 100) });
  const [caps, setCaps] = useState<Capability[]>(m?.capabilities ?? ["chat", "tools"]), [enabled, setEnabled] = useState(m?.enabled ?? true);
  const field = (k: keyof typeof v) => ({ value: v[k], onChange: (e: { target: { value: string } }) => set({ ...v, [k]: e.target.value }) });
  const choose = (id: string) => { const f = found.find((x) => x.id === id); set({ ...v, model: id, label: f?.label ?? "", ...(f?.context_window ? { context_window: String(f.context_window) } : {}), ...(f?.max_output_tokens ? { max_output_tokens: String(Math.min(f.max_output_tokens, 32000)) } : {}) }); setCaps(guessCaps(id)); };
  const look = () => run("look", async () => { const r = await api<Check & { models: typeof found }>("POST", `/providers/${provider.id}/test`); if (!r.ok) throw new Error(r.message); setFound(r.models); });
  const save = (e: FormEvent) => { e.preventDefault(); const opt = (s: string) => (s === "" ? null : Number(s));
    run("save", async () => { await api(m ? "PUT" : "POST", m ? `/models/${m.id}` : "/models", { provider_id: provider.id, model: v.model.trim(), label: v.label, capabilities: caps, enabled, extra: m?.extra ?? {}, context_window: Number(v.context_window), max_output_tokens: Number(v.max_output_tokens), timeout_s: Number(v.timeout_s), max_retries: Number(v.max_retries), priority: Number(v.priority), temperature: opt(v.temperature), price_in: opt(v.price_in), price_out: opt(v.price_out) }); onDone(); onClose(); }); };
  return <Dialog wide title={m ? m.label || m.model : `${t("model.addModel")}: ${provider.name}`} onClose={onClose}><form onSubmit={save} className="flex flex-col gap-4">
    {!m && (found.length ? <Select label={t("model.pick")} value={found.some((f) => f.id === v.model) ? v.model : ""} onChange={(e) => choose(e.target.value)}><option value="" disabled />{found.map((f) => <option key={f.id} value={f.id}>{f.label ? `${f.label} (${f.id})` : f.id}</option>)}</Select>
      : <Button className="self-start" busy={busy === "look"} onClick={look}>{t("model.pick")}</Button>)}
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2"><Input label={t("model.model")} required maxLength={200} {...field("model")} /><Input label={t("model.name")} maxLength={200} {...field("label")} /></div>
    <fieldset><legend className="text-sm font-medium">{t("model.caps")}</legend><p className="text-[13px] text-soft">{t("model.capsHelp")}</p><div className="flex flex-wrap gap-x-5">{CAPS.map((c) => <Toggle key={c} label={t(`cap.${c}`)} checked={caps.includes(c)} onChange={(on) => setCaps(on ? [...caps, c] : caps.filter((x) => x !== c))} />)}</div></fieldset>
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
      <Input label={t("model.context")} type="number" min={1000} required {...field("context_window")} /><Input label={t("model.maxOut")} type="number" min={64} required {...field("max_output_tokens")} />
      <Input label={t("model.priceIn")} type="number" min={0} step="any" help={t("model.priceHelp")} {...field("price_in")} /><Input label={t("model.priceOut")} type="number" min={0} step="any" {...field("price_out")} />
      <Input label={t("model.temperature")} type="number" min={0} max={2} step="any" help={t("model.temperatureHelp")} {...field("temperature")} /><Input label={t("model.priority")} type="number" min={0} max={1000} required help={t("model.priorityHelp")} {...field("priority")} />
      <Input label={t("model.timeout")} type="number" min={5} max={1200} required {...field("timeout_s")} /><Input label={t("model.retries")} type="number" min={0} max={5} required {...field("max_retries")} /></div>
    <Toggle label={t("model.enabled")} checked={enabled} onChange={setEnabled} />
    <div className="flex justify-end gap-2"><Button onClick={onClose}>{t("act.cancel")}</Button><Button type="submit" look="primary" busy={busy === "save"} disabled={!caps.length}>{t("act.save")}</Button></div></form></Dialog>;
}

export default function Models() {
  const { t, num } = useI18n();
  const { user, refresh } = useUser();
  const { confirm, toast } = useUi();
  const { busy, run } = useAction();
  const { data: providers, error, mutate: mp } = useApi<Provider[]>("/providers");
  const { data: models, mutate: mm } = useApi<Model[]>("/models");
  const [pd, setPd] = useState<Provider | "new" | null>(null), [md, setMd] = useState<{ p: Provider; m: Model | null } | null>(null);
  const reload = () => { mp(); mm(); };
  const defaults = user.preferences.default_models ?? {};
  const testModel = (m: Model) => run(`t${m.id}`, async () => { const r = await api<Check>("POST", `/models/${m.id}/test`); toast(r.ok ? t("model.answered", { n: num(r.latency_ms), text: r.message }) : r.message, !r.ok); });
  const removeP = async (p: Provider) => { if (await confirm({ title: t("model.deleteProvider", { name: p.name }), help: t("model.deleteProviderHelp") })) run("d", async () => { await api("DELETE", `/providers/${p.id}`); reload(); }); };
  const removeM = async (m: Model) => { if (await confirm({ title: t("model.deleteModel", { name: m.label || m.model }) })) run("d", async () => { await api("DELETE", `/models/${m.id}`); mm(); }); };
  const usable = CAPS.filter((c) => c !== "tools" && models?.some((m) => m.available && m.capabilities.includes(c)));
  return (
    <Content><PageHead title={t("model.title")}><Button look="primary" icon={<Plus size={16} />} onClick={() => setPd("new")}>{t("model.addProvider")}</Button></PageHead>
      {error && <Problem error={error} onRetry={() => mp()} />}
      {!providers || !models ? !error && <Spinner /> : !providers.length ? <Empty>{t("model.none")}</Empty> : <div className="flex flex-col gap-5">
        {usable.length > 0 && <section><h2>{t("model.defaults")}</h2><p className="mb-3 text-sm text-soft">{t("model.defaultsHelp")}</p><div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {usable.map((c) => <Select key={c} label={t(`cap.${c}`)} value={defaults[c] ?? ""} onChange={(e) => run("def", async () => { await api("PATCH", "/me", { preferences: { default_models: { ...defaults, [c]: e.target.value || null } } }); refresh(); })}><option value="">{t("model.auto")}</option>{models.filter((m) => m.available && m.capabilities.includes(c)).map((m) => <option key={m.id} value={m.id}>{m.label || m.model}</option>)}</Select>)}</div></section>}
        {providers.map((p) => <Panel key={p.id}>
          <div className="flex flex-wrap items-start gap-x-4 gap-y-2"><div className="min-w-0 flex-1 basis-60"><h2 className="break-words">{p.name}</h2><p className="break-all text-sm text-soft">{t(`kindp.${p.kind}` as Key)}, {p.base_url}</p>
            {p.has_key && <p className="text-sm text-soft">{t("model.keySaved", { hint: p.key_hint })}</p>}
            {p.last_check && <p className={`text-sm ${p.last_check.ok ? "text-good" : "text-bad"}`}>{p.last_check.ok ? t("model.ok", { n: num(p.last_check.latency_ms) }) : p.last_check.message}</p>}</div>
            <span className="flex flex-wrap items-center gap-1"><Toggle label={t("model.enabled")} checked={p.enabled} onChange={(enabled) => run("en", async () => { await api("PATCH", `/providers/${p.id}`, { enabled }); reload(); })} />
              <Button className="ms-2" icon={<PlugZap size={16} />} busy={busy === p.id} onClick={() => run(p.id, async () => { await api("POST", `/providers/${p.id}/test`); mp(); })}>{t("model.testConnection")}</Button>
              <Button look="quiet" label={`${t("act.edit")}: ${p.name}`} icon={<Pencil size={16} />} onClick={() => setPd(p)} /><Button look="quiet" label={`${t("act.delete")}: ${p.name}`} icon={<Trash2 size={16} />} onClick={() => removeP(p)} /></span></div>
          {p.purpose === "models" && <div className="mt-3 border-t border-line pt-2"><ul>{models.filter((m) => m.provider_id === p.id).map((m) => <li key={m.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line py-2 last:border-0">
            <span className="min-w-0 flex-1 basis-52"><span className="block break-words font-medium">{m.label || m.model}{!m.enabled && <span className="font-normal text-soft"> ({t("model.disabled")})</span>}</span><span className="block text-sm text-soft">{m.capabilities.map((c) => t(`cap.${c}`)).join(", ")}</span></span>
            <span className="flex"><Button look="quiet" busy={busy === `t${m.id}`} onClick={() => testModel(m)}>{t("act.test")}</Button><Button look="quiet" label={`${t("act.edit")}: ${m.model}`} icon={<Pencil size={15} />} onClick={() => setMd({ p, m })} /><Button look="quiet" label={`${t("act.delete")}: ${m.model}`} icon={<Trash2 size={15} />} onClick={() => removeM(m)} /></span></li>)}</ul>
            <Button look="quiet" className="mt-1 -ms-2" icon={<Plus size={16} />} onClick={() => setMd({ p, m: null })}>{t("model.addModel")}</Button></div>}
        </Panel>)}</div>}
      {pd && <ProviderDialog p={pd === "new" ? null : pd} onClose={() => setPd(null)} onDone={reload} />}
      {md && <ModelDialog m={md.m} provider={md.p} onClose={() => setMd(null)} onDone={reload} />}
    </Content>
  );
}
