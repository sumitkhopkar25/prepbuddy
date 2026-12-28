import { expect, test, type Page } from "@playwright/test";
import { resetScenario, setSession } from "./session";

const target = "/api/prep/candidates/me/target-direction";
const baseline = "/api/prep/candidates/me/baseline";
const catalog = "/api/prep/taxonomy/target-roles";
const button = (page: Page, name: string) => page.getByRole("button", { name });
const choice = (page: Page, name: string) => page.getByRole("checkbox", { name });

async function replaceProfile(page: Page) {
  const change = await page.request.post("http://127.0.0.1:3168/replace-profile", {
    headers: { Authorization: "Bearer test-access" },
  });
  expect(change.ok()).toBe(true);
}

test.beforeEach(resetScenario);

test("confirmation to multiple comparisons, evidence, roadmap, reload and direction edits",
  async ({ page, context, baseURL }) => {
    await setSession(context, baseURL!);
    await page.goto("/profiles/cccccccc-cccc-4ccc-8ccc-cccccccccccc");
    await button(page, "Confirm profile").click();
    await button(page, "Check latest active profile").click();
    await expect(page.getByRole("link", { name: "active version 2" })).toBeVisible();
    await button(page, "Confirm profile").click();
    await page.getByRole("link", { name: "Choose target roles" }).click();
    await expect(button(page, "Save direction")).toBeDisabled();
    for (const role of ["Backend Engineer", "Data Engineer", "Web Developer"]) {
      await choice(page, role).check();
    }
    await expect(choice(page, "Platform Engineer")).toBeDisabled();
    await button(page, "Save direction").click();
    await expect(page.getByText("Demonstrated readiness")).toHaveCount(0);
    await button(page, "Generate baseline").click();
    await expect(page.getByRole("article")).toHaveCount(3);
    const backend = page.getByRole("article").filter({ hasText: "Backend Engineer" });
    await expect(backend).toContainText("Evidence in 1 of 5 areas");
    await backend.locator("summary").filter({ hasText: "Skills" }).click();
    await expect(backend.getByText("Docker depth needs a project example.")).toBeVisible();
    await expect(backend.getByText("Your edit")).toBeVisible();
    await expect(backend.getByText("Verified CV excerpt")).toHaveAttribute("href", /#profile-skills$/);
    await expect(page.getByRole("heading", { name: "Baseline roadmap" })).toBeVisible();
    await expect(page.getByText("Build a feature with Python.")).toBeVisible();

    await page.setViewportSize({ width: 360, height: 780 });
    await page.reload();
    await expect(page.getByRole("article")).toHaveCount(3);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    await button(page, "Edit direction").click();
    await choice(page, "Web Developer").uncheck();
    await button(page, "Save direction").click();
    await expect(page.getByText("Your baseline is out of date")).toBeVisible();
    await expect(page.getByRole("article")).toHaveCount(0);
    await button(page, "Refresh baseline").click();
    await expect(page.getByRole("article")).toHaveCount(2);
  });

test("sign-in, candidate and profile prerequisites, undecided exploration and later selection",
  async ({ page, context, baseURL }) => {
    await page.goto("/target-direction");
    await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
    expect((await page.request.get(catalog)).status()).toBe(401);
    await setSession(context, baseURL!);
    await page.reload();
    await page.getByRole("link", { name: "Start onboarding" }).click();
    await button(page, "Create candidate").click();
    await expect(page.getByText("Add a CV")).toBeVisible();
    await page.getByRole("link", { name: "Target direction" }).click();
    await expect(page.getByRole("link", { name: "Add or review a CV" })).toBeVisible();
    await choice(page, "Backend Engineer").check();
    await choice(page, "Not sure yet").check();
    await expect(choice(page, "Backend Engineer")).not.toBeChecked();
    await button(page, "Save direction").click();
    await expect(page.getByText("Saved direction")).toBeVisible();
    await replaceProfile(page);
    await page.reload();
    await expect(choice(page, "Not sure yet")).toBeChecked();
    await expect(page.getByText(/Explore the focus skills/)).toBeVisible();
    await expect(button(page, "Generate baseline")).toHaveCount(0);
    await expect(page.getByRole("article")).toHaveCount(0);
    await choice(page, "Platform Engineer").check();
    await button(page, "Save direction").click();
    await button(page, "Generate baseline").click();
    await expect(page.getByRole("article")).toHaveCount(1);

    const unrelated = { Origin: "https://unrelated.test" };
    expect((await page.request.put(target, { headers: unrelated, data: {} })).status()).toBe(403);
    expect((await page.request.post(baseline, { headers: unrelated, data: {} })).status()).toBe(403);
    expect((await page.request.put(baseline)).status()).toBe(404);
    expect((await page.request.post(target)).status()).toBe(404);
    expect((await page.request.post(catalog)).status()).toBe(404);
    expect((await page.request.get(target)).status()).toBe(200);
  });

test("retry loading, validation, expired session and generation without losing choices",
  async ({ page, context, baseURL }) => {
    await setSession(context, baseURL!);
    await replaceProfile(page);
    await page.route("**" + catalog, (route) =>
      route.fulfill({ status: 503, json: { detail: "Roles unavailable" } }), { times: 1 });
    await page.goto("/target-direction");
    await expect(page.getByRole("main").getByRole("alert")).toContainText("Roles unavailable");
    await button(page, "Try again").click();
    await choice(page, "Data Engineer").check();
    await page.route("**" + target, (route) =>
      route.fulfill({ status: 422, json: { detail: "Invalid selection" } }), { times: 1 });
    await button(page, "Save direction").click();
    await expect(page.getByRole("main").getByRole("alert")).toContainText("Invalid selection");
    await setSession(context, baseURL!, -60);
    await button(page, "Save direction").click();
    await expect(page.getByRole("link", { name: /Sign in again/ })).toBeVisible();
    await expect(choice(page, "Data Engineer")).toBeChecked();
    await setSession(context, baseURL!);
    await button(page, "Save direction").click();
    await expect(button(page, "Generate baseline")).toBeVisible();
    await page.route("**" + baseline, (route) =>
      route.fulfill({ status: 503, json: { detail: "Scoring unavailable" } }), { times: 1 });
    await button(page, "Generate baseline").click();
    await expect(page.getByRole("main").getByRole("alert")).toContainText("Scoring unavailable");
    await button(page, "Generate baseline").click();
    await expect(page.getByText("Baseline roadmap")).toBeVisible();
  });

test("saving the same direction in one tab lets a second tab save new roles without a warning",
  async ({ page, context, baseURL }) => {
    await setSession(context, baseURL!);
    await replaceProfile(page);
    await page.goto("/target-direction");
    await choice(page, "Backend Engineer").check();
    await button(page, "Save direction").click();
    await button(page, "Edit direction").click();

    const second = await context.newPage();
    await second.goto("/target-direction");
    await button(second, "Edit direction").click();
    await button(page, "Save direction").click();
    await expect(button(page, "Edit direction")).toBeVisible();

    await choice(second, "Backend Engineer").uncheck();
    await choice(second, "Data Engineer").check();
    await button(second, "Save direction").click();
    await expect(button(second, "Edit direction")).toBeVisible();
    await expect(second.getByRole("main").getByRole("alert")).toHaveCount(0);
    for (const tab of [page, second]) {
      await tab.reload();
      await expect(tab.locator(".active-summary p")).toHaveText("Data Engineer");
    }
  });

test("a different selection on a stale revision preserves edits and a new confirmation invalidates the result",
  async ({ page, context, baseURL }) => {
    await setSession(context, baseURL!);
    await replaceProfile(page);
    await page.goto("/target-direction");
    await choice(page, "Backend Engineer").check();
    const update = await page.request.put(target, {
      headers: { Origin: baseURL! },
      data: { mode: "SELECTED", role_ids: ["role-1"], observed_revision: 0 },
    });
    expect(update.ok()).toBe(true);
    await button(page, "Save direction").click();
    await expect(page.getByRole("main").getByRole("alert")).toContainText("unsaved choices");
    await expect(choice(page, "Backend Engineer")).toBeChecked();
    await expect(page.locator(".active-summary")).toContainText("Web Developer");
    await button(page, "Save direction").click();
    await expect(button(page, "Generate baseline")).toBeVisible();
    await page.route("**" + baseline, (route) => route.fulfill({ status: 409, json: {} }), { times: 1 });
    await button(page, "Generate baseline").click();
    await expect(page.getByRole("main").getByRole("alert")).toContainText("profile or direction changed");
    await button(page, "Generate baseline").click();
    await expect(page.getByText("Baseline roadmap")).toBeVisible();
    const second = await context.newPage();
    await second.goto("/profiles/cccccccc-cccc-4ccc-8ccc-cccccccccccc");
    await button(second, "Confirm profile").click();
    await expect(second.getByText("Profile confirmed.")).toBeVisible();
    await page.bringToFront();
    // Headless Chromium can keep both tabs visible. Exercise the return-to-tab event.
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect(page.getByText("Your baseline is out of date")).toBeVisible();
    await expect(page.getByRole("article")).toHaveCount(0);
    await button(page, "Refresh baseline").click();
    await expect(page.getByText("Baseline roadmap")).toBeVisible();
  });
