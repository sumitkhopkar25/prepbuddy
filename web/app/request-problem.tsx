import { ApiError } from "../lib/api";

export function RequestProblem({ problem }: { problem: Error | null }) {
  if (!problem) return null;
  const signIn = problem instanceof ApiError && problem.status === 401;
  return (
    <div className="error" role="alert">
      <p>{problem.message}</p>
      {signIn && <a href="/auth/login" target="_blank" rel="noopener">
        Sign in again in a new tab
      </a>}
    </div>
  );
}
