import type { NextRequest } from "next/server";
import { auth0 } from "./lib/auth";

export async function proxy(request: NextRequest) {
  return auth0().middleware(request);
}

export const config = {
  // The upload route checks the session itself and receives the full multipart body.
  matcher: ["/((?!_next/static|_next/image|favicon.ico|api/prep/candidates/me/cv/files(?:/|$)).*)"],
};
