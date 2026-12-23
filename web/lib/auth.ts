import { AccessTokenError, AccessTokenErrorCode } from "@auth0/nextjs-auth0/errors";
import { Auth0Client } from "@auth0/nextjs-auth0/server";

let client: Auth0Client | undefined;

export function auth0() {
  client ??= new Auth0Client({
    authorizationParameters: { audience: process.env.AUTH0_AUDIENCE },
    enableAccessTokenEndpoint: false,
  });
  return client;
}

export function requiresSignIn(problem: unknown) {
  if (!(problem instanceof AccessTokenError)) return false;
  return problem.code === AccessTokenErrorCode.MISSING_SESSION ||
    problem.code === AccessTokenErrorCode.SESSION_EXPIRED ||
    problem.code === AccessTokenErrorCode.MISSING_REFRESH_TOKEN ||
    (problem.code === AccessTokenErrorCode.FAILED_TO_REFRESH_TOKEN && problem.cause?.code === "invalid_grant");
}
