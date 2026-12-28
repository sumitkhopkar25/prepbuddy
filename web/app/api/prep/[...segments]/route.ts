import { NextResponse, type NextRequest } from "next/server";
import { auth0, requiresSignIn } from "../../../../lib/auth";
import { backend } from "../../../../lib/backend";
import { cvUploadLimit, multipartOverheadBytes } from "../../../../lib/upload-limits";

const id = "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}";
const owner = "/candidates/me";
const routes = {
  GET: new RegExp(
    `^(?:/taxonomy/target-roles|${owner}(?:/cv/documents(?:/${id}(?:/profile-extractions)?)?|` +
    `/profile-extractions/${id}|/profiles(?:/(?:active|${id}))?|/target-direction|/baseline)?)$`, "i",
  ),
  POST: new RegExp(
    `^(?:/candidates|${owner}(?:/cv(?:/files|/documents/${id}/(?:retry|profile-extractions))?|` +
    `/profile-extractions/${id}/retry|/profiles/${id}/confirm|/baseline))$`, "i",
  ),
  PUT: /^\/candidates\/me\/target-direction$/,
};
const cache = { "Cache-Control": "private, no-store" };
const requestLimit = 512 * 1024;

function error(status: number, detail: string) {
  return NextResponse.json({ detail }, { status, headers: cache });
}

async function bodyWithinLimit(request: NextRequest, limit: number) {
  const contentLength = request.headers.get("content-length");
  if (contentLength !== null && Number(contentLength) > limit) return null;
  if (!request.body) return undefined;
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > limit) {
        await reader.cancel();
        return null;
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return bytes.buffer;
}

type Context = { params: Promise<{ segments: string[] }> };

async function proxyApi(request: NextRequest, context: Context, method: keyof typeof routes) {
  const { segments } = await context.params;
  const path = `/${segments.join("/")}`;
  if (!routes[method].test(path)) return error(404, "Resource unavailable");
  try {
    if (!await auth0().getSession()) return error(401, "Sign in to continue");
    if (method !== "GET") {
      const origin = process.env.APP_BASE_URL;
      if (!origin || request.headers.get("origin") !== new URL(origin).origin) {
        return error(403, "Request origin is invalid");
      }
    }
    const limit = path.endsWith("/cv/files") ? cvUploadLimit() + multipartOverheadBytes : requestLimit;
    const body = method === "GET" ? undefined : await bodyWithinLimit(request, limit);
    if (body === null) return error(413, "Request is too large");
    const result = await backend(
      path + request.nextUrl.search, method, body, request.headers.get("content-type") ?? undefined,
    );
    return new Response(result.body, {
      status: result.status,
      headers: { ...cache, "Content-Type": "application/json" },
    });
  } catch (problem) {
    if (requiresSignIn(problem)) return error(401, "Sign in to continue");
    return error(503, "PrepBuddy is temporarily unavailable");
  }
}

export function GET(request: NextRequest, context: Context) {
  return proxyApi(request, context, "GET");
}

export function POST(request: NextRequest, context: Context) {
  return proxyApi(request, context, "POST");
}

export function PUT(request: NextRequest, context: Context) {
  return proxyApi(request, context, "PUT");
}
