import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { SWRConfig } from "swr";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Login from "@/app/login/page";
import { Rich } from "@/components/rich";
import { Timeline } from "@/components/timeline";
import { Input, UiProvider, useUi } from "@/components/ui";
import { I18nProvider } from "@/lib/i18n";
import type { Citation, Step } from "@/lib/types";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, push: vi.fn() }), usePathname: () => "/login" }));

const wrap = (c: ReactNode) => render(<SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}><I18nProvider start="en"><UiProvider>{c}</UiProvider></I18nProvider></SWRConfig>);
type Reply = { status?: number; body: unknown };
const server = (routes: Record<string, Reply | "down">) => vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
  const r = routes[String(url).replace("/api/v1", "")];
  if (!r || r === "down") throw new TypeError("network");
  return new Response(JSON.stringify(r.body), { status: r.status ?? 200 });
});
beforeEach(() => { replace.mockClear(); vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} })); });
const status = { version: "0.1.0", needs_setup: false, registration_open: false, setup_token_required: false };

describe("sign in", () => {
  it("shows the server's refusal and stays on the page", async () => {
    server({ "/status": { body: status }, "/auth/login": { status: 401, body: { error: { code: "bad_credentials", message: "x" } } } });
    wrap(<Login />);
    await userEvent.type(await screen.findByLabelText("Email"), "a@b.co");
    await userEvent.type(screen.getByLabelText("Password"), "nope");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The email or password is wrong.");
    expect(replace).not.toHaveBeenCalled();
  });
  it("asks for a long password during setup and sends the CSRF header", async () => {
    const f = server({ "/status": { body: { ...status, needs_setup: true } }, "/auth/register": { status: 201, body: {} } });
    wrap(<Login />);
    const password = await screen.findByLabelText("Password");
    expect(password).toHaveAttribute("minlength", "10");
    await userEvent.type(screen.getByLabelText("Email"), "a@b.co");
    await userEvent.type(password, "long enough pw");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
    const call = f.mock.calls.find(([u]) => String(u).endsWith("/auth/register"))!;
    expect(new Headers(call[1]!.headers as Record<string, string>).get("x-hyb-client")).toBe("web");
  });
  it("explains that the server is down", async () => { server({}); wrap(<Login />); expect(await screen.findByRole("alert")).toHaveTextContent("cannot be reached"); });
});

describe("answers", () => {
  const cite: Citation = { n: 1, type: "file", title: "a.pdf", quote: "The quote", file_id: "f1", page: 3 };
  it("opens a source from its number", async () => {
    wrap(<Rich text="Fact [1]" citations={[cite]} />);
    await userEvent.click(screen.getByRole("button", { name: "Source 1" }));
    expect(screen.getByText("The quote")).toBeVisible();
    expect(screen.getByRole("link", { name: "Open source" })).toHaveAttribute("href", "/file?id=f1&page=3");
  });
  it("loads no remote images and runs no script links", () => {
    const { container } = wrap(<Rich text={'![x](http://evil.example/p.png) [y](javascript:alert(1)) <img src=x onerror=alert(1)>'} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("a")).toBeNull();
  });
});

describe("controls", () => {
  it("connects an error with its field", () => { wrap(<Input label="Id" error="Not valid" />); const f = screen.getByLabelText("Id"); expect(f).toBeInvalid(); expect(f).toHaveAccessibleDescription("Not valid"); });
  it("does nothing until a deletion is confirmed", async () => {
    const done = vi.fn();
    const Probe = () => { const { confirm } = useUi(); return <button onClick={async () => done(await confirm({ title: "Delete?", option: "Files too" }))}>go</button>; };
    wrap(<Probe />);
    await userEvent.click(screen.getByText("go"));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(done).toHaveBeenLastCalledWith(false));
    await userEvent.click(screen.getByText("go"));
    await userEvent.click(screen.getByLabelText("Files too"));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(done).toHaveBeenLastCalledWith({ option: true }));
  });
  it("selects a step in the timeline", async () => {
    server({ "/agents": { body: [] } });
    const s = (key: string, status: Step["status"]): Step => ({ key, type: "agent", agent: "data", title: key, depends_on: [], status, attempts: 1, error: null, started_at: "2026-01-01T00:00:00Z", finished_at: "2026-01-01T00:00:02Z", revised: false, output: {}, sources: 0 });
    const pick = vi.fn();
    wrap(<Timeline steps={[s("one", "succeeded"), s("two", "failed")]} selected="one" onSelect={pick} />);
    expect(screen.getByRole("button", { name: /one.*2\.0 s/s })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: /two.*Failed/s }));
    expect(pick).toHaveBeenCalledWith("two");
  });
});
