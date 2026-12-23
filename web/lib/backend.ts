import { auth0 } from "./auth";

export async function backend(
  path: string, method = "GET", body?: ArrayBuffer, contentType?: string,
): Promise<Response> {
  const { token } = await auth0().getAccessToken();
  const base = process.env.PREPBUDDY_API_URL;
  if (!base) throw new Error("Missing backend configuration");
  const headers = new Headers({ Authorization: `Bearer ${token}` });
  if (contentType) headers.set("Content-Type", contentType);
  return fetch(new URL(path, base), {
    method, headers, body, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(25_000),
  });
}
