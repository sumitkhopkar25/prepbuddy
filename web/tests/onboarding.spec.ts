import { hkdfSync } from "node:crypto";
import { expect, test, type BrowserContext } from "@playwright/test";
import { EncryptJWT } from "jose";

test.beforeEach(async ({ request }) => {
  const reset = await request.post("http://127.0.0.1:3168/reset", {
    headers: { Authorization: "Bearer test-access" },
  });
  expect(reset.ok()).toBe(true);
});

// The actual SDK verifies a test-only cookie. The application has no synthetic-auth mode.
async function setSession(context: BrowserContext, url: string, lifetime = 600) {
  const key = new Uint8Array(hkdfSync("sha256", process.env.PREPBUDDY_E2E_SECRET!, "", "JWE CEK", 32));
  const now = Math.floor(Date.now() / 1000);
  const cookie = await new EncryptJWT({
    user: { sub: "auth0|synthetic" },
    tokenSet: { accessToken: "test-access", expiresAt: now + lifetime, audience: "https://api.prepbuddy.test" },
    internal: { sid: "playwright", createdAt: now },
  }).setProtectedHeader({ alg: "dir", enc: "A256GCM" }).setExpirationTime(now + 600).encrypt(key);
  await context.addCookies([{ name: "__session", value: cookie, url, httpOnly: true, sameSite: "Lax" }]);
}

test("onboarding, retry, evidence review, stale recovery, and confirmation", async ({ page, context, baseURL }) => {
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
  expect(await page.request.get("/api/prep/candidates/me").then((response) => response.status())).toBe(401);
  await setSession(context, baseURL!);

  const crossOrigin = await page.request.post("/api/prep/candidates", {
    headers: { Origin: "https://unrelated.test" }, data: {},
  });
  expect(crossOrigin.status()).toBe(403);
  await page.reload();
  await page.route("**/api/prep/candidates/me/cv/documents", (route) =>
    route.fulfill({ status: 503, json: { detail: "Documents unavailable" } }), { times: 1 });
  await page.getByRole("button", { name: "Create candidate" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Documents unavailable" })).toBeVisible();
  await expect(page.getByText("Your submitted CVs will appear here.")).toHaveCount(0);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Your submitted CVs will appear here.")).toBeVisible();
  const maximumMiB = process.env.VERCEL === "1" &&
    process.env.VERCEL_SUPPORT_LARGE_REQUEST_BODY !== "1" ? 4 : 10;
  const maximumBytes = maximumMiB * 1024 * 1024;
  await expect(page.getByText(`Maximum file size is ${maximumMiB} MiB.`)).toBeVisible();
  const uploadField = page.getByLabel("Upload a PDF or DOCX");
  const file = {
    name: "synthetic.docx",
    mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  };
  await uploadField.setInputFiles({ ...file, buffer: Buffer.alloc(maximumBytes + 1) });
  const uploadButton = page.getByRole("button", { name: "Upload file" });
  await expect(uploadButton).toBeDisabled();
  await uploadField.setInputFiles({ ...file, buffer: Buffer.alloc(maximumBytes) });
  const upload = Promise.withResolvers<void>();
  await page.route("**/api/prep/candidates/me/cv/files", async (route) => {
    await upload.promise;
    await route.continue();
  });
  await uploadButton.click();
  await expect(uploadField).toBeDisabled();
  await expect(page.getByLabel("Paste CV text")).toBeDisabled();
  upload.resolve();
  await expect(uploadField).toHaveValue("");
  await expect(page.getByText("Extracting CV text…")).toBeVisible();
  const generate = page.getByRole("button", { name: "Generate draft" });
  await expect(generate).toBeDisabled();
  await page.getByRole("checkbox", { name: /authorize sending this CV/ }).check();
  await generate.click();
  await expect(page.getByText("Waiting to generate the draft…")).toBeVisible();
  await expect(page.getByText("The draft could not be verified against the CV.")).toBeVisible();
  await page.getByRole("button", { name: "Retry draft generation" }).click();
  await expect(page.getByRole("link", { name: "Review draft" })).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: /synthetic.docx/ }).click();
  await page.getByRole("link", { name: "Review draft" }).click();

  await expect(page.getByRole("heading", { name: "Review your draft" })).toBeVisible();
  await expect(page.getByText("Worked as a Test Developer")).toBeVisible();
  const role = page.getByLabel("Current role");
  await role.fill("Reviewed Developer");
  await setSession(context, baseURL!, -60);
  const expired = await page.request.get("/api/prep/candidates/me");
  expect(expired.status()).toBe(401);
  await page.getByRole("button", { name: "Confirm profile" }).click();
  const signInAgain = page.getByRole("link", { name: "Sign in again in a new tab" });
  await expect(signInAgain).toHaveAttribute("target", "_blank");
  await expect(role).toHaveValue("Reviewed Developer");
  await setSession(context, baseURL!);
  await page.getByRole("button", { name: "Confirm profile" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "The active profile changed during review" })).toBeVisible();
  await expect(role).toHaveValue("Reviewed Developer");
  await page.getByRole("button", { name: "Check latest active profile" }).click();
  await expect(page.getByRole("link", { name: "active version 2" })).toBeVisible();
  await page.getByRole("button", { name: "Confirm profile" }).click();
  await expect(page.getByText("Profile confirmed.")).toBeVisible();
  await page.getByRole("link", { name: "View version history" }).click();
  await expect(page.getByRole("heading", { name: "Active profile" })).toBeVisible();
  await expect(page.getByText("Reviewed Developer")).toBeVisible();
  await expect(page.getByRole("link", { name: "Version 3 Active" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Version 1 Draft" })).toBeVisible();
  expect(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]))).not.toContain("test-access");
});

test("incomplete responses show an error and allow retry", async ({ page, context, baseURL }) => {
  await setSession(context, baseURL!);
  const candidate = "**/api/prep/candidates/me";
  await page.route(candidate, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: '{"id":"unfinished' }), { times: 1 });
  await page.goto("/");
  await expect(page.getByText("The response could not be read. Please try again.")).toBeVisible();
  const create = page.getByRole("button", { name: "Create candidate" });
  await expect(create).toHaveCount(0);

  await page.route(candidate, (route) =>
    route.fulfill({ status: 503, body: "unavailable" }), { times: 1 });
  const retry = page.getByRole("button", { name: "Try again" });
  await retry.click();
  await expect(page.getByText("The request could not be completed.")).toBeVisible();
  await expect(create).toHaveCount(0);
  await retry.click();
  await expect(create).toBeVisible();
});

test("overlong CV text stays editable without losing its end", async ({ page, context, baseURL }) => {
  await setSession(context, baseURL!);
  await page.goto("/");
  await page.getByRole("button", { name: "Create candidate" }).click();
  const text = page.getByLabel("Paste CV text");
  const submit = page.getByRole("button", { name: "Submit text" });
  const atLimit = "a".repeat(19_999) + "🚀";
  await expect(submit).toBeDisabled();
  await text.fill(atLimit + "b");
  await expect(text).toHaveValue(atLimit + "b");
  await expect(text).toHaveAccessibleDescription(/Shorten your CV to 20,000 characters/);
  await expect(submit).toBeDisabled();
  await text.fill(atLimit);
  await expect(text).toHaveAttribute("aria-invalid", "false");
  await expect(submit).toBeEnabled();
});

test("review identifies invalid fields and accepts corrected values", async ({ page, context, baseURL }) => {
  await setSession(context, baseURL!);
  await page.goto("/profiles/cccccccc-cccc-4ccc-8ccc-cccccccccccc");
  const confirm = page.getByRole("button", { name: "Confirm profile" });
  for (const [label, invalid, valid, hint] of [
    ["Current role", "a".repeat(201), "a".repeat(200), /200 characters/],
    ["Years of experience", "04.0", "4.0", /one decimal place/],
    ["Skills", "SQL\n".repeat(51), "SQL\n".repeat(50), /50 items.*120 characters/],
    ["Skills", "a".repeat(121), "a".repeat(120), /120 characters/],
    ["Projects", "Demo\n".repeat(21), "Demo\n".repeat(20), /20 items.*400 characters/],
    ["Projects", "a".repeat(401), "a".repeat(400), /400 characters/],
  ] as const) {
    const field = page.getByLabel(label, { exact: true });
    await field.fill(invalid);
    await expect(field).toHaveAttribute("aria-invalid", "true");
    await expect(field).toHaveAccessibleDescription(hint);
    await expect(confirm).toBeDisabled();
    await field.fill(valid);
    await expect(field).toHaveAttribute("aria-invalid", "false");
    await expect(confirm).toBeEnabled();
  }
});

test("upload waits for active transfers and bounds stalls and response time", async ({ page, context, baseURL }) => {
  await setSession(context, baseURL!);
  await page.clock.install();
  await page.goto("/");
  await page.getByRole("button", { name: "Create candidate" }).click();
  const file = page.getByLabel("Upload a PDF or DOCX");
  await file.setInputFiles({ name: "slow.pdf", mimeType: "application/pdf", buffer: Buffer.from("synthetic") });
  // Drive the browser's upload events without relying on real network speed.
  await page.evaluate(() => {
    let attempt = 0;
    XMLHttpRequest.prototype.send = function () {
      if (this.timeout !== 0) throw new Error("Unexpected whole-request timeout");
      this.abort = () => {
        this.dispatchEvent(new ProgressEvent("abort"));
        this.dispatchEvent(new ProgressEvent("loadend"));
      };
      if (++attempt === 1) return;
      setTimeout(() => this.upload.dispatchEvent(new ProgressEvent("progress", {
        loaded: 50, total: 100, lengthComputable: true,
      })), 20_000);
      setTimeout(() => this.upload.dispatchEvent(new ProgressEvent("load")), 42_000);
    };
  });
  const submit = page.getByRole("button", { name: "Upload file" });
  const failure = page.getByText("The CV upload could not be completed.");
  await submit.click();
  await page.clock.fastForward(36_000);
  await expect(failure).toBeVisible();
  await submit.click();
  await page.clock.fastForward(21_000);
  await expect(page.getByRole("progressbar")).toHaveAttribute("value", "50");
  await page.clock.fastForward(22_000);
  await page.clock.fastForward(20_000);
  await expect(submit).toBeDisabled();
  await page.clock.fastForward(16_000);
  await expect(failure).toBeVisible();
  await expect(submit).toBeEnabled();
});

test("retry initial profile load and preserve finished CV status during pagination", async ({ page, context, baseURL }) => {
  await setSession(context, baseURL!);
  const root = "**/api/prep/candidates/me";
  const docs = `${root}/cv/documents`;
  const first = { id: "first", status: "PROCESSING", original_filename: "first.pdf", created_at: "2026-01-15" };
  const second = { ...first, id: "second", original_filename: "second.pdf", status: "SUCCEEDED" };
  await page.route(root, (route) => route.fulfill({ json: { id: "candidate" } }));
  await page.route(`${root}/profiles/active`, (route) => route.fulfill({ status: 404, json: {} }));
  await page.route(`${root}/profiles/active`, (route) =>
    route.fulfill({ status: 503, json: { detail: "Profile unavailable" } }), { times: 1 });
  await page.route(docs, (route) => route.fulfill({ json: { items: [first], next_cursor: "more" } }));
  await page.route(`${docs}/first`, (route) => route.fulfill({ json: { ...first, status: "SUCCEEDED" } }));
  await page.route(`${docs}/first/profile-extractions`, (route) => route.fulfill({ status: 404, json: {} }));
  const more = Promise.withResolvers<void>();
  await page.route(`${docs}?cursor=more`, async (route) => {
    await more.promise;
    await route.fulfill({ json: { items: [second], next_cursor: null } });
  });

  await page.goto("/");
  await expect(page.getByRole("alert").filter({ hasText: "Profile unavailable" })).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  const row = page.getByRole("button", { name: /first.pdf/ });
  await expect(row).toContainText("Processing");
  await page.getByRole("button", { name: "More CVs" }).click();
  await row.click();
  await expect(row).toContainText("Ready");
  more.resolve();
  await expect(page.getByRole("button", { name: /second.pdf/ })).toBeVisible();
  await expect(row).toContainText("Ready");
});
