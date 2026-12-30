"use client";
import { ArrowDown, ArrowUp, Play, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { AttachButton, Chips, defaultOptions, TaskOptionFields, useUploads } from "@/components/compose";
import { Content } from "@/components/shell";
import { laneColor } from "@/components/timeline";
import { Button, Dialog, Empty, Input, PageHead, Panel, Problem, Select, Spinner, Status, Textarea, Toggle, useAction, useUi } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useAgents, useTools } from "@/lib/catalog";
import { useI18n } from "@/lib/i18n";
import type { Agent, Graph, Node, Page as Paged, Task, Tool, Workflow } from "@/lib/types";
import type { Key } from "@/messages/en";

const OPS = ["contains", "not_contains", "equals", "gt", "lt", "not_empty"] as const;
const TYPES = ["agent", "tool", "condition", "output"] as const;

function newNode(type: Node["type"], graph: Graph, title: string): Node {
  let n = graph.nodes.length + 1;
  while (graph.nodes.some((x) => x.id === `step_${n}`)) n++;
  const prev = graph.nodes.at(-1);
  return { id: `step_${n}`, type, title: `${title} ${n}`, depends_on: prev ? [prev.id] : [], run_if: null, agent: type === "agent" ? "document" : null, instruction: "", tool: type === "tool" ? "calculator" : null, args: {}, condition: type === "condition" ? { left: prev ? `{{${prev.id}}}` : "", op: "contains", right: "" } : null, template: type === "output" && prev ? `{{${prev.id}}}` : "" };
}

function ToolArgs({ tool, value, onChange }: { tool: Tool; value: Record<string, unknown>; onChange: (v: Record<string, unknown>) => void }) {
  const props = Object.entries(tool.input_schema.properties ?? {});
  return <div className="flex flex-col gap-3">{props.map(([k, s]) => {
    const type = s.type ?? s.anyOf?.find((x) => x.type !== "null")?.type, required = tool.input_schema.required?.includes(k);
    const put = (v: unknown) => { const next = { ...value }; if (v === "" || (Array.isArray(v) && !v.length)) delete next[k]; else next[k] = v; onChange(next); };
    if (s.enum) return <Select key={k} label={k} value={String(value[k] ?? "")} required={required} onChange={(e) => put(e.target.value)}><option value="" />{s.enum.map((x) => <option key={x}>{x}</option>)}</Select>;
    if (type === "array") return <Textarea key={k} label={k} rows={2} help={s.description} required={required} value={((value[k] as unknown[]) ?? []).join("\n")} onChange={(e) => put(e.target.value.split("\n").filter(Boolean))} />;
    if (type === "integer" || type === "number") return <Input key={k} label={k} type="number" step="any" help={s.description} required={required} value={String(value[k] ?? "")} onChange={(e) => put(e.target.value === "" ? "" : Number(e.target.value))} />;
    return <Textarea key={k} label={k} rows={k === "sql" || k === "code" || k === "text" ? 4 : 1} help={s.description} required={required} value={String(value[k] ?? "")} onChange={(e) => put(e.target.value)} />;
  })}</div>;
}

function NodeEditor({ node, graph, index, agents, tools, onChange, onMove, onRemove }: { node: Node; graph: Graph; index: number; agents: Agent[]; tools: Tool[]; onChange: (n: Node, renamedFrom?: string) => void; onMove: (d: number) => void; onRemove: () => void }) {
  const { t } = useI18n();
  const [id, setId] = useState(node.id);
  useEffect(() => setId(node.id), [node.id]);
  const before = graph.nodes.slice(0, index), conditions = before.filter((n) => n.type === "condition");
  const agent = agents.find((a) => a.key === node.agent), tool = tools.find((x) => x.id === node.tool);
  const set = (p: Partial<Node>) => onChange({ ...node, ...p });
  const okId = /^[a-z][a-z0-9_]{0,30}$/.test(id) && id !== "input" && !graph.nodes.some((n, i) => i !== index && n.id === id);
  return (
    <li className="rounded-2xl border border-line bg-panel" style={{ borderInlineStart: `5px solid ${laneColor(agent?.base ?? null)}` }}>
      <div className="flex flex-col gap-4 p-4">
        <div className="flex flex-wrap items-center gap-2"><h3 className="min-w-0 flex-1 truncate">{t(`wf.type.${node.type}`)}: {node.title}</h3>
          <Button look="quiet" label={t("wf.up", { name: node.title })} icon={<ArrowUp size={16} />} disabled={index === 0} onClick={() => onMove(-1)} /><Button look="quiet" label={t("wf.down", { name: node.title })} icon={<ArrowDown size={16} />} disabled={index === graph.nodes.length - 1} onClick={() => onMove(1)} /><Button look="quiet" label={`${t("act.remove")}: ${node.title}`} icon={<Trash2 size={16} />} onClick={onRemove} /></div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-[1fr_11rem]"><Input label={t("wf.stepTitle")} required maxLength={200} value={node.title} onChange={(e) => set({ title: e.target.value })} />
          <Input label={t("wf.id")} value={id} error={okId ? undefined : t("agent.idHelp")} onChange={(e) => setId(e.target.value)} onBlur={() => (okId ? id !== node.id && onChange({ ...node, id }, node.id) : setId(node.id))} /></div>
        {node.type === "agent" && <><Select label={t("wf.agent")} value={node.agent ?? ""} onChange={(e) => set({ agent: e.target.value })}>{agents.filter((a) => !a.internal).map((a) => <option key={a.key} value={a.key}>{a.name}</option>)}</Select>
          <Textarea label={t("wf.instruction")} required value={node.instruction} onChange={(e) => set({ instruction: e.target.value })} /></>}
        {node.type === "tool" && <><Select label={t("wf.tool")} help={tool?.description} value={node.tool ?? ""} onChange={(e) => set({ tool: e.target.value, args: {} })}>{tools.map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}</Select>{tool && <ToolArgs tool={tool} value={node.args} onChange={(args) => set({ args })} />}</>}
        {node.type === "condition" && node.condition && <div className="grid grid-cols-1 gap-4 sm:grid-cols-3"><Input label={t("wf.left")} required value={node.condition.left} onChange={(e) => set({ condition: { ...node.condition!, left: e.target.value } })} />
          <Select label={t("wf.op")} value={node.condition.op} onChange={(e) => set({ condition: { ...node.condition!, op: e.target.value } })}>{OPS.map((o) => <option key={o} value={o}>{t(`wf.op.${o}`)}</option>)}</Select>
          {node.condition.op !== "not_empty" && <Input label={t("wf.right")} value={node.condition.right} onChange={(e) => set({ condition: { ...node.condition!, right: e.target.value } })} />}</div>}
        {node.type === "output" && <Textarea label={t("wf.template")} required value={node.template} onChange={(e) => set({ template: e.target.value })} />}
        {before.length > 0 && <div className="flex flex-wrap gap-x-8 gap-y-3"><fieldset><legend className="text-sm font-medium">{t("wf.after")}</legend><div className="flex flex-wrap gap-x-4">{before.map((b) => <Toggle key={b.id} label={b.title} checked={node.depends_on.includes(b.id)} disabled={node.run_if?.step === b.id} onChange={(on) => set({ depends_on: on ? [...node.depends_on, b.id] : node.depends_on.filter((x) => x !== b.id) })} />)}</div></fieldset>
          {conditions.length > 0 && <Select label={t("wf.runIf")} value={node.run_if ? `${node.run_if.step}:${node.run_if.is}` : ""} onChange={(e) => { const [step, is] = e.target.value.split(":"); set(step ? { run_if: { step, is: is === "true" }, depends_on: [...new Set([...node.depends_on, step])] } : { run_if: null }); }}><option value="">{t("wf.always")}</option>{conditions.flatMap((c) => [<option key={`${c.id}t`} value={`${c.id}:true`}>{t("wf.isTrue", { step: c.title })}</option>, <option key={`${c.id}f`} value={`${c.id}:false`}>{t("wf.isFalse", { step: c.title })}</option>])}</Select>}</div>}
      </div>
    </li>
  );
}

function RunDialog({ w, onClose }: { w: Workflow; onClose: () => void }) {
  const { t } = useI18n();
  const router = useRouter();
  const { busy, run } = useAction();
  const up = useUploads();
  const [inputs, setInputs] = useState<Record<string, string>>({}), [options, setOptions] = useState(defaultOptions);
  const go = (e: FormEvent) => { e.preventDefault(); run("go", async () => { const { allow_web, allow_code, collection_ids, limits } = options; const x = await api<Task>("POST", `/workflows/${w.id}/run`, { inputs, file_ids: up.files.map((f) => f.id), allow_web, allow_code, collection_ids, limits }); router.push(`/task?id=${x.id}`); }); };
  return <Dialog wide title={t("wf.runTitle", { name: w.name })} onClose={onClose}><form onSubmit={go} className="flex flex-col gap-4">
    {w.graph.inputs.map((i) => <Textarea key={i.name} rows={2} label={i.label || i.name} required={i.required} value={inputs[i.name] ?? ""} onChange={(e) => setInputs({ ...inputs, [i.name]: e.target.value })} />)}
    <Chips files={up.files} busy={up.busy} onRemove={(x) => up.setFiles(up.files.filter((f) => f.id !== x))} /><TaskOptionFields value={options} onChange={setOptions} review={false} />
    <div className="flex items-center justify-between"><AttachButton onFiles={up.add} /><Button type="submit" look="primary" icon={<Play size={16} />} busy={!!busy} disabled={!!up.busy.length}>{t("wf.run")}</Button></div></form></Dialog>;
}

function Editor({ w }: { w: Workflow | null }) {
  const { t, date } = useI18n();
  const router = useRouter();
  const { confirm, toast } = useUi();
  const { busy, run } = useAction();
  const { data: agents } = useAgents();
  const { data: tools } = useTools();
  const { data: runs } = useApi<Paged<Task>>(w ? `/tasks?workflow_id=${w.id}&limit=10` : null);
  const [name, setName] = useState(w?.name ?? ""), [description, setDescription] = useState(w?.description ?? ""), [graph, setGraph] = useState<Graph>(w?.graph ?? { inputs: [], nodes: [] });
  const [saved, setSaved] = useState(w), [running, setRunning] = useState(false);
  const dirty = !saved || JSON.stringify([name, description, graph]) !== JSON.stringify([saved.name, saved.description, saved.graph]);
  useEffect(() => { if (!dirty || !graph.nodes.length) return; const f = (e: BeforeUnloadEvent) => e.preventDefault(); window.addEventListener("beforeunload", f); return () => window.removeEventListener("beforeunload", f); }, [dirty, graph.nodes.length]);
  if (!agents || !tools) return <Spinner />;
  const change = (i: number, n: Node, from?: string) => setGraph((g) => {
    let nodes = g.nodes.map((x, j) => (j === i ? n : x));
    // A new id is carried through to everything that refers to the step.
    if (from) nodes = JSON.parse(JSON.stringify(nodes).replace(new RegExp(`\\{\\{\\s*${from}(?=[\\s.}])`, "g"), `{{${n.id}`)).map((x: Node) => ({ ...x, depends_on: x.depends_on.map((d) => (d === from ? n.id : d)), run_if: x.run_if?.step === from ? { ...x.run_if, step: n.id } : x.run_if }));
    return { ...g, nodes };
  });
  const prune = (nodes: Node[]) => nodes.map((n, i) => { const ok = new Set(nodes.slice(0, i).map((x) => x.id)); return { ...n, depends_on: n.depends_on.filter((d) => ok.has(d)), run_if: n.run_if && ok.has(n.run_if.step) ? n.run_if : null }; });
  const move = (i: number, d: number) => setGraph((g) => { const nodes = [...g.nodes]; [nodes[i], nodes[i + d]] = [nodes[i + d]!, nodes[i]!]; return { ...g, nodes: prune(nodes) }; });
  const save = (e: FormEvent) => { e.preventDefault(); run("save", async () => { const x = await api<Workflow>(w ? "PUT" : "POST", w ? `/workflows/${w.id}` : "/workflows", { name, description, graph }); setSaved(x); setGraph(x.graph); toast(t("act.saved")); if (!w) router.replace(`/workflow?id=${x.id}`); }); };
  const remove = async () => { if (await confirm({ title: t("wf.deleteTitle"), help: t("wf.deleteHelp") })) run("del", async () => { await api("DELETE", `/workflows/${w!.id}`); router.push("/workflows"); }); };
  // The run dialog has its own form, so it must stay outside this one.
  return (<><form onSubmit={save}>
    <PageHead title={saved?.name ?? t("wf.new")}>{dirty && saved && <span className="self-center text-sm text-run">{t("wf.unsaved")}</span>}
      {saved && w && <Button icon={<Play size={16} />} disabled={dirty} onClick={() => setRunning(true)}>{t("wf.run")}</Button>}<Button type="submit" look="primary" busy={busy === "save"} disabled={!dirty || !graph.nodes.length}>{t("act.save")}</Button>{w && <Button label={t("act.delete")} icon={<Trash2 size={16} />} onClick={remove} />}</PageHead>
    <div className="flex flex-col gap-6">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2"><Input label={t("wf.name")} required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} /><Input label={t("wf.description")} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} /></div>
      <section><h2>{t("wf.inputs")}</h2><p className="mb-2 text-sm text-soft">{t("wf.inputsHelp")}</p>
        {graph.inputs.map((x, i) => { const put = (p: Partial<typeof x>) => setGraph({ ...graph, inputs: graph.inputs.map((y, j) => (j === i ? { ...y, ...p } : y)) }); return <div key={i} className="mb-3 flex flex-wrap items-end gap-3"><Input className="w-40" label={t("wf.inputName")} required pattern="[a-z][a-z0-9_]{0,30}" title={t("agent.idHelp")} value={x.name} onChange={(e) => put({ name: e.target.value })} /><Input className="min-w-40 flex-1" label={t("wf.inputLabel")} value={x.label} onChange={(e) => put({ label: e.target.value })} /><span className="pb-1.5"><Toggle label={t("wf.required")} checked={x.required} onChange={(required) => put({ required })} /></span><Button look="quiet" label={`${t("act.remove")}: ${x.name}`} icon={<Trash2 size={16} />} onClick={() => setGraph({ ...graph, inputs: graph.inputs.filter((_, j) => j !== i) })} /></div>; })}
        <Button icon={<Plus size={16} />} onClick={() => setGraph({ ...graph, inputs: [...graph.inputs, { name: `input_${graph.inputs.length + 1}`, label: "", required: true }] })}>{t("wf.addInput")}</Button></section>
      <section><h2>{t("wf.steps")}</h2><p className="mb-3 text-sm text-soft">{t("wf.refs")}</p>
        <ol className="flex flex-col gap-3">{graph.nodes.map((n, i) => <NodeEditor key={i} node={n} index={i} graph={graph} agents={agents} tools={tools} onChange={(x, from) => change(i, x, from)} onMove={(d) => move(i, d)} onRemove={() => setGraph({ ...graph, nodes: prune(graph.nodes.filter((_, j) => j !== i)) })} />)}</ol>
        <div role="group" aria-label={t("wf.addStep")} className="mt-3 flex flex-wrap items-center gap-2"><span className="text-sm font-medium">{t("wf.addStep")}</span>{TYPES.map((x) => <Button key={x} icon={<Plus size={15} />} onClick={() => setGraph({ ...graph, nodes: [...graph.nodes, newNode(x, graph, t(`wf.type.${x}` as Key))] })}>{t(`wf.type.${x}` as Key)}</Button>)}</div></section>
      {w && <Panel><h2 className="mb-1">{t("wf.runs")}</h2>{!runs ? <Spinner /> : !runs.items.length ? <Empty>{t("wf.noRuns")}</Empty> : <ul className="divide-y divide-line">{runs.items.map((r) => <li key={r.id}><Link href={`/task?id=${r.id}`} className="flex items-center justify-between py-2 hover:underline"><span>{date(r.created_at, true)}</span><Status value={r.status} /></Link></li>)}</ul>}</Panel>}
    </div>
  </form>
    {running && saved && <RunDialog w={saved} onClose={() => setRunning(false)} />}</>);
}
function Load({ id }: { id: string }) { const { data, error } = useApi<Workflow>(`/workflows/${id}`, { revalidateOnFocus: false }); return error ? <Problem error={error} /> : data ? <Editor key={id} w={data} /> : <Spinner />; }
function Inner() { const id = useSearchParams().get("id"); return <Content>{id ? <Load id={id} /> : <Editor key="new" w={null} />}</Content>; }
export default function Page() { return <Suspense fallback={<Spinner />}><Inner /></Suspense>; }
