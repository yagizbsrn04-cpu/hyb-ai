import { expect, test, type Page } from "@playwright/test";
import axe from "axe-core";
import { mkdirSync } from "node:fs";

const SHOTS = process.env.HYB_SCREENSHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const shot = async (page: Page, name: string) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };
const PASSWORD = "a long test password";
const CSV = "region,month,sales\nNorth,1,100\nNorth,2,110\nSouth,1,90\nSouth,2,95\n";

test.describe.configure({ mode: "serial" });
let page: Page;
const problems: string[] = [];
test.beforeAll(async ({ browser }) => {
  page = await (await browser.newContext()).newPage();
  page.on("pageerror", (e) => problems.push(String(e)));
  page.on("console", (m) => { if (/Content Security Policy|hydration/i.test(m.text())) problems.push(m.text()); });
});
test.afterAll(async () => { await page.close(); });

test("1. set up the first account and sign in again", async () => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Set up HYB AI" })).toBeVisible();
  await page.getByLabel("Name").fill("Ada");
  await page.getByLabel("Email").fill("ada@example.com");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText("Add a model to begin")).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByLabel("Email").fill("ada@example.com");
  await page.getByLabel("Password").fill("wrong password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("The email or password is wrong.")).toBeVisible();
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: /^Good .*, Ada$/ })).toBeVisible();
});

test("2. configure a provider and a model", async () => {
  await page.getByRole("link", { name: "Open Model Hub" }).click();
  await page.getByRole("button", { name: "Add provider" }).click();
  await page.getByLabel("Type").selectOption("openai_compatible");
  await page.getByLabel("Name").fill("Scripted provider");
  await page.getByLabel("Server address").fill("http://127.0.0.1:9099/v1");
  await page.getByLabel("API key").fill("sk-e2e-secret-4321");
  await page.getByRole("button", { name: "Save" }).click();
  await page.getByRole("button", { name: "Test connection" }).click();
  await expect(page.getByText(/Connected in/)).toBeVisible();
  for (const [id, caps] of [["scripted-chat", ["See images"]], ["scripted-embed", []]] as const) {
    await page.getByRole("button", { name: "Add model" }).click();
    await page.getByRole("button", { name: "Models reported by the provider" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("combobox").selectOption(id);
    for (const c of caps) await dialog.getByLabel(c).check();
    await dialog.getByLabel("Price per million input tokens").fill("1");
    await dialog.getByLabel("Price per million output tokens").fill("2");
    await dialog.getByRole("button", { name: "Save" }).click();
    await expect(dialog).toBeHidden();
  }
  await page.getByRole("button", { name: "Test", exact: true }).first().click();
  await expect(page.getByText(/Answered in/)).toBeVisible();
  expect(await page.content()).not.toContain("sk-e2e-secret");
  await shot(page, "model-hub");
});

test("3-4. start a conversation and receive a streamed answer", async () => {
  await page.goto("/chat");
  await page.getByRole("textbox", { name: "Write a message" }).fill("Hello from the browser");
  await page.keyboard.press("Enter");
  await expect(page.getByText("You said: Hello from the browser")).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Hello from the browser");
});

test("stop an answer and keep the part that was written", async () => {
  await page.getByRole("textbox", { name: "Write a message" }).fill("SLOW answer please");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText(/word word word/)).toBeVisible();
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByText("Stopped. This is the part that was written.")).toBeVisible();
});

test("5-6, 9. upload a document, ask about it and open the citation", async () => {
  await page.goto("/files");
  await page.getByTestId("file-input").setInputFiles([{ name: "policy.md", mimeType: "text/markdown", buffer: Buffer.from("# Travel\nThe hotel limit is 140 euro per night.\n\n# Leave\nEveryone has 26 days of leave.\n") },
    { name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from(CSV) }]);
  await expect(page.getByText("Ready")).toHaveCount(2);
  await shot(page, "knowledge-base");
  await page.getByRole("searchbox", { name: "Search inside your files" }).fill("hotel limit");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.getByText("140 euro per night").first()).toBeVisible();
  await page.goto("/chat");
  await page.getByTestId("file-input").setInputFiles({ name: "leave.txt", mimeType: "text/plain", buffer: Buffer.from("The notice period is ninety days.") });
  await expect(page.getByText("leave.txt", { exact: true })).toBeVisible();
  await page.getByRole("textbox", { name: "Write a message" }).fill("What is the notice period?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText(/Your file says: The notice period is ninety days/)).toBeVisible();
  await expect(page.getByText("Source numbers removed because they matched no evidence: 1")).toBeVisible();
  await page.getByRole("button", { name: "Source 1" }).click();
  await shot(page, "workspace");
  await page.getByRole("link", { name: "Open source" }).click();
  await expect(page.getByRole("heading", { name: "leave.txt" })).toBeVisible();
});

test("7-9. run a task with several agents and inspect it", async () => {
  await page.goto("/");
  await page.getByTestId("file-input").setInputFiles([{ name: "policy.md", mimeType: "text/markdown", buffer: Buffer.from("The hotel limit is 140 euro per night.") }, { name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from(CSV) }]);
  await expect(page.getByText("sales.csv", { exact: true }).first()).toBeVisible();
  await page.getByLabel("What do you want done?").fill("Compare the hotel limit with sales by region");
  await page.getByRole("button", { name: "Start a task" }).click();
  await expect(page.getByRole("heading", { name: "Result" }).first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("img", { name: "Sales by region.png" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Data work/ })).toBeVisible();
  await page.getByRole("button", { name: /Data work/ }).click();
  await expect(page.getByText("Used Draw a chart")).toBeVisible();
  await expect(page.getByText(/model calls/)).toBeVisible();
  await shot(page, "task");
  await page.getByRole("button", { name: /Data work/ }).scrollIntoViewIfNeeded();
  await shot(page, "task-run");
});

test("10. cancel a task and retry it", async () => {
  await page.goto("/");
  await page.getByLabel("What do you want done?").fill("loopforever until I cancel");
  await page.getByRole("button", { name: "Start a task" }).click();
  await page.getByRole("button", { name: "Cancel task" }).click();
  await expect(page.getByRole("button", { name: "Retry missing steps" })).toBeVisible();
  await expect(page.getByText("Cancelled").first()).toBeVisible();
  await page.getByRole("button", { name: "Retry missing steps" }).click();
  await expect(page.getByRole("heading", { name: "Result" }).first()).toBeVisible({ timeout: 60_000 });
});

test("build, save and run a workflow with a condition", async () => {
  await page.goto("/workflow");
  await page.getByLabel("Name", { exact: true }).fill("Approval");
  await page.getByRole("button", { name: "Add input" }).click();
  await page.getByLabel("Question").fill("Amount");
  await page.getByRole("button", { name: "Condition" }).click();
  await page.getByLabel("Value").fill("{{input.input_1}}");
  await page.getByLabel("Test", { exact: true }).selectOption("gt");
  await page.getByLabel("Compare with").fill("1000");
  await page.getByRole("button", { name: "Result", exact: true }).click();
  await page.getByLabel("Text").fill("Needs approval: {{input.input_1}}");
  await page.getByLabel("Run only if").selectOption({ index: 1 });
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page).toHaveURL(/workflow\?id=/);
  await shot(page, "workflow");
  await page.getByRole("button", { name: "Run" }).click();
  await page.getByRole("dialog").getByLabel("Amount").fill("2500");
  await page.getByRole("dialog").getByRole("button", { name: "Run" }).click();
  await expect(page.getByText("Needs approval: 2500").first()).toBeVisible();
});

test("memory, agents, usage and Turkish", async () => {
  await page.goto("/settings");
  await page.getByLabel("New fact").fill("Prefers short answers");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("button", { name: /^Prefers short answers/ })).toBeVisible();
  await page.goto("/agents");
  await expect(page.getByRole("main").getByRole("heading", { level: 2 })).toHaveCount(10);
  await shot(page, "agent-studio");
  await page.goto("/usage");
  await expect(page.getByText("scripted-chat")).toBeVisible();
  await shot(page, "usage");
  await page.goto("/settings");
  await page.getByLabel("Language").selectOption("tr");
  await expect(page.getByRole("heading", { level: 1, name: "Ayarlar" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "tr");
  await page.getByLabel("Görünüm").selectOption("dark");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.goto("/");
  await expect(page.getByRole("textbox", { name: "Ne yapılsın istersiniz?" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Son dosyalar" })).toBeVisible();
  await page.waitForLoadState("networkidle").catch(() => {});
  await shot(page, "command-center-dark-tr");
  await page.goto("/settings");
  await page.getByLabel("Görünüm").selectOption("light");
  await page.getByLabel("Dil").selectOption("en");
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
});

test("every page passes automated accessibility checks and fits a phone", async () => {
  const wrong: string[] = [];
  for (const path of ["/", "/chat", "/tasks", "/files", "/workflows", "/workflow", "/agents", "/models", "/usage", "/settings"]) {
    for (const width of [1280, 375]) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.waitForTimeout(300);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      if (overflow > 0) wrong.push(`${path} at ${width}px scrolls sideways by ${overflow}px`);
      await page.evaluate(axe.source);
      const found = await page.evaluate(async () => (await (window as unknown as { axe: typeof axe }).axe.run(document, { runOnly: ["wcag2a", "wcag2aa"] })).violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`));
      wrong.push(...found.map((f) => `${path} at ${width}px: ${f}`));
      if (width === 375 && path === "/") await shot(page, "phone");
    }
  }
  await page.setViewportSize({ width: 1280, height: 800 });
  expect(wrong).toEqual([]);
});

test("11. delete a conversation with its file", async () => {
  await page.goto("/chat");
  await page.getByRole("link", { name: "What is the notice period?" }).click();
  await page.getByRole("button", { name: "Delete" }).click();
  await page.getByLabel("Also delete the attached files").check();
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await expect(page.getByRole("link", { name: "What is the notice period?" })).toBeHidden();
  await page.goto("/files");
  await expect(page.getByRole("link", { name: "policy.md" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "leave.txt" })).toHaveCount(0);
});

test("no script errors or blocked scripts during the whole run", () => { expect(problems).toEqual([]); });
