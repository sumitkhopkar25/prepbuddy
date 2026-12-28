import Link from "next/link";

export function Navigation({ signedIn }: { signedIn: boolean }) {
  return (
    <header className="top">
      <Link href="/" className="wordmark">Prep<span>Buddy</span></Link>
      {signedIn && (
        <nav aria-label="Main">
          <Link href="/">Onboarding</Link>
          <Link href="/profiles">Profiles</Link>
          <Link href="/target-direction">Target direction</Link>
          <a href="/auth/logout">Sign out</a>
        </nav>
      )}
    </header>
  );
}

export function SignIn() {
  return (
    <section className="intro">
      <p className="eyebrow">Candidate onboarding</p>
      <h1>Build your candidate profile</h1>
      <p>Start with your CV, then review and confirm the details PrepBuddy will use for your preparation plan.</p>
      <a className="button" href="/auth/login">Sign in</a>
    </section>
  );
}
