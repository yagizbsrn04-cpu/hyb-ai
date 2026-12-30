"use client";
import { FlaskConical, Pencil, Plus, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { AttachButton, Chips, defaultOptions, TaskOptionFields, useUploads } from "@/components/compose";
import { Content } from "@/components/shell";
import { laneColor } from "@/components/timeline";
import { Button, Dialog, Input, PageHead, Problem, Select, Spinner, Textarea, Toggle, useAction, useUi } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useAgents, useTools } from "@/lib/catalog";
import { useI18n } from "@/lib/i18n";
import type { Agent, Model, Task, Tool } from "@/lib/types";

function Editor({ agent, agents, tools, onClose, onDone }: { agent: Agent | null; agents: Agent[]; tools: Tool[]; onClose: () => void; onDone: () => void }) {
  const { t } = useI18n();
  const { busy, run } = useAction();
  const { data: models } = useApi<Model[]>("/models");
  const specialists = agents.filter((a) => !a.internal && !a.custom);
  const [base, setBase] = useState(agent?.base ?? specialists[0]?.key ?? "");
  const builtin = agents.find((a) => a.key === base);
  const [v, set] = useState({ key: "", name: agent?.custom ? agent.name : "", description: agent?.custom ? agent.description : "", instructions: agent?.instructions ?? "", model_id: agent?.model_id ?? "", enabled: agent?.enabled ?? true });
  const [chosen, setChosen] = useState<string[] | null>(agent ? agent.tools : null);
  const available = builtin?.available_tools ?? [], picked = chosen ?? available;
  const fresh = !agent, custom = fresh || agent.custom;
  const save = (e: FormEvent) => {
    e.preventDefault();
    const { key, ...body } = { ...v, model_id: v.model_id || null, tools: picked.length === available.length ? null : picked };
    run("save", async () => { await (fresh ? api("POST", "/agents", { ...body, key, base }) : api("PUT", `/agents/${agent.key}`, body)); onDone(); onClose(); });
  };
  return (
    <Dialog wide title={agent?.name ?? t("agent.new")} onClose={onClose}><form onSubmit={save} className="flex flex-col gap-4">
      {fresh && <div className="grid grid-cols-1 gap-4 sm:grid-cols-2"><Select label={t("agent.base")} value={base} onChange={(e) => { setBase(e.target.value); setChosen(null); }}>{specialists.map((a) => <option key={a.key} value={a.key}>{a.name}</option>)}</Select>
        <Input label={t("agent.id")} help={t("agent.idHelp")} required pattern="[a-z][a-z0-9_]{1,40}" value={v.key} onChange={(e) => set({ ...v, key: e.target.value })} /></div>}
      {custom && <><Input label={t("agent.name")} required maxLength={120} value={v.name} onChange={(e) => set({ ...v, name: e.target.value })} />
        <Input label={t("agent.description")} help={t("agent.descriptionHelp")} required maxLength={500} value={v.description} onChange={(e) => set({ ...v, description: e.target.value })} /></>}
      <details><summary className="w-fit text-sm font-medium text-accent">{t("agent.builtin")}</summary><p className="mt-1 rounded-md bg-sunk p-3 text-sm">{builtin?.builtin_instructions}</p></details>
      <Textarea label={t("agent.instructions")} help={t("agent.instructionsHelp")} maxLength={10000} value={v.instructions} onChange={(e) => set({ ...v, instructions: e.target.value })} />
      <Select label={t("agent.model")} value={v.model_id} onChange={(e) => set({ ...v, model_id: e.target.value })}><option value="">{t("chat.modelAuto")}</option>{models?.filter((m) => m.capabilities.includes("chat") && m.capabilities.includes("tools")).map((m) => <option key={m.id} value={m.id}>{m.provider_name}: {m.label || m.model}</option>)}</Select>
      {available.length > 0 && <fieldset><legend className="text-sm font-medium">{t("agent.tools")}</legend><div className="grid grid-cols-1 gap-x-5 sm:grid-cols-2">{available.map((id) => { const x = tools.find((y) => y.id === id); return x && <Toggle key={id} label={x.title} help={`${t(`agent.permission.${x.permission}`)}${x.available ? "" : `, ${t("agent.unavailable")}`}`} checked={picked.includes(id)} onChange={(on) => setChosen(on ? [...picked, id] : picked.filter((y) => y !== id))} />; })}</div></fieldset>}
      {(!agent?.internal || agent.key === "quality") && <Toggle label={t("agent.enabled")} checked={v.enabled} onChange={(x) => set({ ...v, enabled: x })} />}
      <div className="flex flex-wrap justify-end gap-2">
        {agent && !agent.custom && <Button look="quiet" className="me-auto" onClick={() => run("reset", async () => { await api("DELETE", `/agents/${agent.key}`); onDone(); onClose(); })}>{t("agent.reset")}</Button>}
        <Button onClick={onClose}>{t("act.cancel")}</Button><Button type="submit" look="primary" busy={!!busy}>{t("act.save")}</Button></div>
    </form></Dialog>
  );
}

function Tester({ agent, onClose }: { agent: Agent; onClose: () => void }) {
  const { t } = useI18n();
  const router = useRouter();
  const { busy, run } = useAction();
  const up = useUploads();
  const [prompt, setPrompt] = useState(""), [options, setOptions] = useState(defaultOptions);
  const go = (e: FormEvent) => { e.preventDefault(); run("go", async () => { const x = await api<Task>("POST", `/agents/${agent.key}/test`, { prompt, file_ids: up.files.map((f) => f.id), allow_web: options.allow_web, allow_code: options.allow_code }); router.push(`/task?id=${x.id}`); }); };
  return <Dialog title={t("agent.testTitle", { name: agent.name })} onClose={onClose}><form onSubmit={go} className="flex flex-col gap-4">
    <Textarea label={t("agent.testPrompt")} required minLength={3} maxLength={5000} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
    <Chips files={up.files} busy={up.busy} onRemove={(id) => up.setFiles(up.files.filter((f) => f.id !== id))} />
    <TaskOptionFields value={options} onChange={setOptions} review={false} />
    <div className="flex items-center justify-between"><AttachButton onFiles={up.add} /><Button type="submit" look="primary" busy={!!busy} disabled={!!up.busy.length}>{t("agent.testRun")}</Button></div></form></Dialog>;
}

export default function Agents() {
  const { t } = useI18n();
  const { confirm } = useUi();
  const { run } = useAction();
  const { data, error, mutate } = useAgents();
  const { data: tools } = useTools();
  const [edit, setEdit] = useState<Agent | "new" | null>(null), [test, setTest] = useState<Agent | null>(null);
  const remove = async (a: Agent) => { if (await confirm({ title: t("file.deleteTitle", { name: a.name }) })) run("delete", async () => { await api("DELETE", `/agents/${a.key}`); mutate(); }); };
  return (
    <Content><PageHead title={t("agent.title")}><Button look="primary" icon={<Plus size={16} />} disabled={!data || !tools} onClick={() => setEdit("new")}>{t("agent.new")}</Button></PageHead>
      {error && <Problem error={error} onRetry={() => mutate()} />}
      {!data || !tools ? !error && <Spinner /> : <ul className="divide-y divide-line rounded-2xl border border-line bg-panel">{data.map((a) => (
        <li key={a.key} className={`flex flex-wrap items-start gap-x-4 gap-y-2 p-4 ${a.enabled ? "" : "opacity-65"}`}>
          <span className="mt-1 h-10 w-1.5 shrink-0 rounded-sm" style={{ background: laneColor(a.base) }} aria-hidden />
          <div className="min-w-0 flex-1 basis-64"><h2 className="break-words">{a.name}{!a.enabled && <span className="text-sm font-normal text-soft"> ({t("agent.off")})</span>}</h2><p>{a.description}</p>
            <p className="mt-1 text-sm text-soft">{a.internal ? t("agent.internal") : a.tools.length ? a.tools.map((id) => tools.find((x) => x.id === id)?.title ?? id).join(", ") : t("agent.noTools")}</p>
            {!a.internal && <p className="text-sm text-soft">{a.runs ? t("agent.runs", { ok: a.succeeded, n: a.runs }) : t("agent.noRuns")}</p>}</div>
          <span className="flex">{!a.internal && a.enabled && <Button look="quiet" label={t("agent.testTitle", { name: a.name })} icon={<FlaskConical size={16} />} onClick={() => setTest(a)} />}
            <Button look="quiet" label={`${t("act.edit")}: ${a.name}`} icon={<Pencil size={16} />} onClick={() => setEdit(a)} />{a.custom && <Button look="quiet" label={`${t("act.delete")}: ${a.name}`} icon={<Trash2 size={16} />} onClick={() => remove(a)} />}</span>
        </li>))}</ul>}
      {edit && data && tools && <Editor agent={edit === "new" ? null : edit} agents={data} tools={tools} onClose={() => setEdit(null)} onDone={() => mutate()} />}
      {test && <Tester agent={test} onClose={() => setTest(null)} />}
    </Content>
  );
}
