// Reproducible README screenshots against the running compose stack.
// Usage: docker compose up -d --wait && node scripts/screenshots.mjs
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(path.join(root, "frontend", "package.json"));
const { chromium } = require("@playwright/test");

const BASE = process.env.BASE_URL ?? "http://localhost:20400";
const OUT = path.join(root, "docs", "screenshots");
const QUESTION = "What is the current state of solid-state batteries for electric vehicles?";
const HIDE_TOASTS = "[data-sonner-toaster]{display:none!important}";

async function newPage(browser, colorScheme) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme, deviceScaleFactor: 1 });
  const page = await context.newPage();
  await page.addInitScript((theme) => localStorage.setItem("theme", theme), colorScheme);
  await page.goto(`${BASE}/login`);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByTestId("current-user").waitFor();
  await page.addStyleTag({ content: HIDE_TOASTS });
  return page;
}

const shot = async (page, name) => {
  await page.addStyleTag({ content: HIDE_TOASTS });
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(OUT, `${name}.png`) });
  console.log(`saved ${name}.png`);
};

const browser = await chromium.launch();
try {
  const page = await newPage(browser, "light");

  // 1. Plan review (human-in-the-loop) — the run pauses after the planner.
  await page.getByLabel("Research question").fill(QUESTION);
  await page.getByRole("button", { name: /start research/i }).click();
  await page.waitForURL(/\/runs\/[a-f0-9]+$/);
  const runUrl = page.url();
  const review = page.getByTestId("plan-review");
  await review.waitFor({ timeout: 60_000 });
  await page.evaluate(() => window.scrollTo(0, 100));
  await shot(page, "plan-review");

  // 2. Live run mid-flight: researcher node active, events streaming.
  await review.getByLabel("Sub-question 1", { exact: true }).fill(
    "What are the main benefits of solid-state batteries for electric vehicles?",
  );
  await review.getByRole("button", { name: "Approve edited plan" }).click();
  await page.locator('[data-testid="agent-node-researcher"][data-state="active"]').waitFor({ state: "attached", timeout: 60_000 });
  await page.getByTestId("event-timeline").locator('[data-event-type="tool_result"]').nth(5).waitFor({ state: "attached", timeout: 60_000 });
  await page.waitForTimeout(1500); // let the cost panel catch up with the stream
  await page.evaluate(() => window.scrollTo(0, 0));
  await shot(page, "live-run");

  // 3. Cost & latency breakdown after completion.
  await page.locator('[data-testid="status-badge"][data-status="completed"]').first().waitFor({ timeout: 120_000 });
  await page.goto(runUrl);
  await page.getByRole("table", { name: "Per-agent metrics" }).waitFor();
  await page.getByRole("region", { name: "Cost and latency" }).scrollIntoViewIfNeeded();
  await page.evaluate(() => window.scrollBy(0, -120));
  await shot(page, "cost-latency");

  // 4. Final report with TOC, inline citations and sources.
  await page.goto(`${runUrl}/report`);
  await page.getByTestId("report-body").waitFor();
  await shot(page, "report");

  // 5. Session history.
  await page.goto(`${BASE}/sessions`);
  await page.getByTestId("run-row").first().waitFor();
  await shot(page, "history");
  await page.context().close();

  // 6. Dark mode: the cited report.
  const dark = await newPage(browser, "dark");
  await dark.goto(`${runUrl}/report`);
  await dark.getByTestId("report-body").waitFor();
  await shot(dark, "report-dark");
} finally {
  await browser.close();
}
