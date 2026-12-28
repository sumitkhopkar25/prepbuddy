import { hkdfSync } from "node:crypto";
import { expect, type BrowserContext, type APIRequestContext } from "@playwright/test";
import { EncryptJWT } from "jose";

export async function resetScenario({ request }: { request: APIRequestContext }) {
  const reset = await request.post("http://127.0.0.1:3168/reset", {
    headers: { Authorization: "Bearer test-access" },
  });
  expect(reset.ok()).toBe(true);
}

// The actual SDK verifies a test-only cookie. The application has no synthetic-auth mode.
export async function setSession(context: BrowserContext, url: string, lifetime = 600) {
  const key = new Uint8Array(hkdfSync("sha256", process.env.PREPBUDDY_E2E_SECRET!, "", "JWE CEK", 32));
  const now = Math.floor(Date.now() / 1000);
  const cookie = await new EncryptJWT({
    user: { sub: "auth0|synthetic" },
    tokenSet: { accessToken: "test-access", expiresAt: now + lifetime, audience: "https://api.prepbuddy.test" },
    internal: { sid: "playwright", createdAt: now },
  }).setProtectedHeader({ alg: "dir", enc: "A256GCM" }).setExpirationTime(now + 600).encrypt(key);
  await context.addCookies([{ name: "__session", value: cookie, url, httpOnly: true, sameSite: "Lax" }]);
}
