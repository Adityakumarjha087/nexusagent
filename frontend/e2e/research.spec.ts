import { expect, test } from "@playwright/test";

const QUESTION = "What is the current state of solid-state batteries for electric vehicles?";

test("researcher approves an edited plan, watches the live run and reads the cited report", async ({ page }) => {
  const email = `e2e-${Date.now()}@example.com`;

  await page.goto("/register");
  await page.getByLabel("Full name").fill("E2E Tester");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("e2e-password-123");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByTestId("current-user")).toHaveText("E2E Tester");

  await page.getByLabel("Research question").fill(QUESTION);
  await page.getByText("Quick", { exact: true }).click();
  await page.getByRole("button", { name: /start research/i }).click();

  await expect(page).toHaveURL(/\/runs\/[a-f0-9]+$/);
  await expect(page.getByTestId("run-question")).toHaveText(QUESTION);

  // Human-in-the-loop: planner pauses for approval; edit the first sub-question.
  const review = page.getByTestId("plan-review");
  await expect(review).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("agent-node-human_review")).toHaveAttribute("data-state", "waiting");
  const first = review.getByLabel("Sub-question 1", { exact: true });
  await first.fill("What are the main benefits of solid-state batteries for electric vehicles?");
  await review.getByRole("button", { name: "Approve edited plan" }).click();

  // Live execution: events stream in and agent nodes light up (and stay rendered after approval).
  await expect(page.getByTestId("agent-node-researcher")).toBeVisible();
  await expect(page.getByTestId("event-timeline").locator('[data-event-type="tool_call"]').first()).toBeVisible();
  await expect(page.getByTestId("status-badge").first()).toHaveAttribute("data-status", "completed", { timeout: 90_000 });
  await expect(page.getByTestId("agent-node-writer")).toHaveAttribute("data-state", "done");

  await page.getByTestId("open-report").click();
  await expect(page).toHaveURL(/\/report$/);
  const body = page.getByTestId("report-body");
  await expect(body.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(body.getByRole("heading", { name: /main benefits of solid-state batteries/i })).toBeVisible();
  await expect(page.getByTestId("report-toc")).toContainText("Executive Summary");

  const citations = body.getByRole("link", { name: /^Citation \d+$/ });
  expect(await citations.count()).toBeGreaterThan(0);
  const sources = page.getByTestId("sources-list").locator("li");
  expect(await sources.count()).toBeGreaterThan(0);
  await citations.first().click();
  await expect(page).toHaveURL(/#source-\d+$/);

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Markdown" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.md$/);

  // Session history shows the run and supports search.
  await page.getByRole("link", { name: "History" }).click();
  await page.getByLabel("Search sessions").fill("solid-state");
  await expect(page.getByTestId("run-row").first()).toContainText(/solid-state/i);
});

test("dark mode toggle and seeded demo login", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("current-user")).toBeVisible();
  await page.getByRole("button", { name: /switch to (dark|light) mode/i }).click();
  await expect(page.locator("html")).toHaveAttribute("class", /dark|light/);
  await page.getByRole("link", { name: "History" }).click();
  await expect(page.getByTestId("run-row").first()).toBeVisible();
});
