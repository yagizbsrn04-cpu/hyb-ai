"use client";
import { Check, ChevronDown, CircleAlert, Copy, LoaderCircle, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { errorText } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Key } from "@/messages/en";

const LOOK = {
  primary: "bg-accent text-accent-ink hover:brightness-110",
  plain: "border border-line bg-panel hover:bg-sunk",
  quiet: "text-soft hover:bg-tint hover:text-ink",
  danger: "bg-bad text-panel hover:brightness-110",
};

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { look?: keyof typeof LOOK; busy?: boolean; icon?: ReactNode; label?: string };
export function Button({ look = "plain", busy, icon, label, children, className = "", disabled, ...p }: ButtonProps) {
  return (
    <button type="button" {...p} disabled={disabled || busy} aria-label={label} title={label} aria-busy={busy || undefined}
      className={`inline-flex min-h-9 items-center justify-center gap-2 rounded-lg text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${children ? "px-3.5" : "w-9"} ${LOOK[look]} ${className}`}>
      {busy ? <LoaderCircle size={16} className="animate-spin" aria-hidden /> : icon}{children}
    </button>
  );
}

const box = "w-full rounded-lg border border-line bg-panel px-3 text-ink placeholder:text-soft disabled:opacity-60 aria-[invalid=true]:border-bad";
type FieldProps = { label: string; help?: ReactNode; error?: string; className?: string };
function useField({ help, error }: Pick<FieldProps, "help" | "error">) {
  const id = useId();
  return { id, "aria-describedby": help || error ? `${id}-h` : undefined, "aria-invalid": error ? true : undefined };
}
function Wrap({ id, label, help, error, className = "", children }: FieldProps & { id: string; children: ReactNode }) {
  return (
    <div className={`flex flex-col gap-1 ${className}`}>
      <label htmlFor={id} className="text-sm font-medium">{label}</label>
      {children}
      {(help || error) && <p id={`${id}-h`} className={`text-[13px] ${error ? "text-bad" : "text-soft"}`}>{error ?? help}</p>}
    </div>
  );
}
export function Input({ label, help, error, className, ...p }: FieldProps & InputHTMLAttributes<HTMLInputElement>) {
  const a = useField({ help, error });
  return <Wrap id={a.id} {...{ label, help, error, className }}><input {...p} {...a} className={`${box} h-10`} /></Wrap>;
}
export function Textarea({ label, help, error, className, ...p }: FieldProps & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const a = useField({ help, error });
  return <Wrap id={a.id} {...{ label, help, error, className }}><textarea rows={4} {...p} {...a} className={`${box} py-2`} /></Wrap>;
}
export function Select({ label, help, error, className, children, ...p }: FieldProps & SelectHTMLAttributes<HTMLSelectElement>) {
  const a = useField({ help, error });
  return (
    <Wrap id={a.id} {...{ label, help, error, className }}>
      <span className="relative"><select {...p} {...a} className={`${box} h-10 appearance-none pe-9`}>{children}</select><ChevronDown size={16} aria-hidden className="pointer-events-none absolute end-3 top-3 text-soft" /></span>
    </Wrap>
  );
}
export function Toggle({ label, help, checked, onChange, disabled }: { label: ReactNode; help?: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  return (
    <label className={`flex items-start gap-2.5 py-1 ${disabled ? "opacity-60" : "cursor-pointer"}`}>
      <input type="checkbox" className="mt-1 size-4 shrink-0 accent-accent" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="text-sm"><span className="font-medium">{label}</span>{help && <span className="block text-[13px] text-soft">{help}</span>}</span>
    </label>
  );
}

export function Spinner({ text }: { text?: string }) {
  const { t } = useI18n();
  return <p role="status" className="flex items-center gap-2 py-4 text-sm text-soft"><LoaderCircle size={16} className="animate-spin" aria-hidden />{text ?? t("app.loading")}</p>;
}
export function Empty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return <div className="flex flex-col items-start gap-3 py-5 text-soft"><p>{children}</p>{action}</div>;
}
export function Problem({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  if (!error) return null;
  return (
    <div role="alert" className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-md bg-bad-bg px-3.5 py-2.5 text-sm text-bad">
      <CircleAlert size={17} className="shrink-0" aria-hidden /><span className="min-w-0 flex-1 basis-48 break-words">{errorText(error, t)}</span>
      {onRetry && <Button onClick={onRetry}>{t("act.retry")}</Button>}
    </div>
  );
}

const TONE: Record<string, string> = { succeeded: "text-good", ready: "text-good", failed: "text-bad", running: "text-run", processing: "text-run", queued: "text-run" };
export function Status({ value }: { value: string }) {
  const { t } = useI18n();
  return <span className={`inline-flex shrink-0 items-center gap-1.5 text-[13px] ${TONE[value] ?? "text-soft"}`}><span aria-hidden className="size-1.5 rounded-full bg-current" />{t(`status.${value}` as Key)}</span>;
}

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  const { t } = useI18n();
  // The native dialog traps focus, closes with Escape and gives focus back.
  useEffect(() => { const d = ref.current; const from = document.activeElement as HTMLElement | null; d?.showModal(); return () => { d?.close(); from?.focus?.(); }; }, []);
  return (
    <dialog ref={ref} aria-labelledby={id} onCancel={(e) => { e.preventDefault(); onClose(); }}
      className={`m-auto max-h-[90dvh] w-[calc(100%-1.5rem)] overflow-y-auto rounded-2xl border border-line bg-panel p-6 text-ink ${wide ? "max-w-3xl" : "max-w-lg"}`}>
      <div className="mb-4 flex items-start justify-between gap-3"><h2 id={id} className="min-w-0 break-words">{title}</h2><Button look="quiet" label={t("act.close")} icon={<X size={18} />} onClick={onClose} className="-me-1.5 -mt-1.5 shrink-0" /></div>
      {children}
    </dialog>
  );
}

type Ask = { title: string; help?: string; action?: string; option?: string };
type Ui = { toast: (text: string, bad?: boolean) => void; confirm: (a: Ask) => Promise<false | { option: boolean }> };
const UiCtx = createContext<Ui | null>(null);
export function UiProvider({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const [toasts, setToasts] = useState<{ id: number; text: string; bad?: boolean }[]>([]);
  const [ask, setAsk] = useState<(Ask & { done: (v: false | { option: boolean }) => void }) | null>(null);
  const [option, setOption] = useState(false);
  const next = useRef(0);
  const toast = useCallback((text: string, bad?: boolean) => {
    const id = next.current++;
    setToasts((x) => [...x.slice(-3), { id, text, bad }]);
    setTimeout(() => setToasts((x) => x.filter((y) => y.id !== id)), bad ? 9000 : 4500);
  }, []);
  const confirm = useCallback((a: Ask) => new Promise<false | { option: boolean }>((done) => { setOption(false); setAsk({ ...a, done }); }), []);
  const value = useMemo(() => ({ toast, confirm }), [toast, confirm]);
  const finish = (v: false | { option: boolean }) => { ask?.done(v); setAsk(null); };
  return (
    <UiCtx.Provider value={value}>
      {children}
      {ask && (
        <Dialog title={ask.title} onClose={() => finish(false)}>
          {ask.help && <p className="text-soft">{ask.help}</p>}
          {ask.option && <div className="mt-3"><Toggle label={ask.option} checked={option} onChange={setOption} /></div>}
          <div className="mt-5 flex flex-wrap justify-end gap-2"><Button onClick={() => finish(false)}>{t("act.cancel")}</Button><Button look="danger" onClick={() => finish({ option })}>{ask.action ?? t("act.delete")}</Button></div>
        </Dialog>
      )}
      <div aria-live="polite" className="pointer-events-none fixed inset-x-3 bottom-3 z-50 flex flex-col items-center gap-2">
        {toasts.map((x) => (
          <div key={x.id} className={`pointer-events-auto flex max-w-md items-center gap-3 rounded-lg px-4 py-2.5 text-sm shadow-lg ${x.bad ? "bg-bad text-panel" : "bg-ink text-panel"}`}>
            <span className="min-w-0 break-words">{x.text}</span>
            <button type="button" aria-label={t("act.close")} onClick={() => setToasts((y) => y.filter((z) => z.id !== x.id))}><X size={15} /></button>
          </div>
        ))}
      </div>
    </UiCtx.Provider>
  );
}
export function useUi() {
  const c = useContext(UiCtx);
  if (!c) throw new Error("UiProvider is missing");
  return c;
}

/** Runs an action, keeps the button busy, and reports a failure. */
export function useAction() {
  const { toast } = useUi();
  const { t } = useI18n();
  const [busy, setBusy] = useState<string | null>(null);
  const run = useCallback(async <T,>(name: string, fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(name);
    try { return await fn(); } catch (e) { toast(errorText(e, t), true); return undefined; } finally { setBusy(null); }
  }, [toast, t]);
  return { busy, run };
}

export function CopyButton({ text }: { text: string }) {
  const { t } = useI18n();
  const { toast } = useUi();
  const [done, setDone] = useState(false);
  return <Button look="quiet" label={done ? t("act.copied") : t("act.copy")} icon={done ? <Check size={16} /> : <Copy size={16} />}
    onClick={() => navigator.clipboard.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500); }, () => toast(t("err.title"), true))} />;
}

export function PageHead({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="mb-5 flex flex-wrap items-center justify-between gap-3"><h1 className="min-w-0 break-words">{title}</h1>{children && <div className="flex flex-wrap gap-2">{children}</div>}</div>;
}
export const Panel = ({ children, className = "" }: { children: ReactNode; className?: string }) => <section className={`rounded-2xl border border-line bg-panel p-4 sm:p-6 ${className}`}>{children}</section>;

export const bytes = (n: number, num: (n: number, o?: Intl.NumberFormatOptions) => string) =>
  n < 1024 ? num(n, { style: "unit", unit: "byte" }) : n < 1048576 ? num(n / 1024, { style: "unit", unit: "kilobyte", maximumFractionDigits: 0 }) : num(n / 1048576, { style: "unit", unit: "megabyte", maximumFractionDigits: 1 });
export const clock = (ms: number) => { const s = Math.floor(ms / 1000); return `${s >= 3600 ? `${Math.floor(s / 3600)}:` : ""}${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; };
