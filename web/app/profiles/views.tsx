"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { ApiError, api, labels, optional, profiles, requestError } from "../../lib/api";
import type { Fields, Metadata, Page, Profile } from "../../lib/api";
import { RequestProblem } from "../request-problem";

const fieldNames = Object.keys(labels) as (keyof Fields)[];
const activePath = `${profiles}/active`;

function displayClaim(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value);
}

function Content({ profile }: { profile: Profile }) {
  return (
    <dl className="fields">
      {fieldNames.map((name) => {
        const value = profile.fields[name];
        return (
          <div key={name} id={`profile-${name}`}>
            <dt>{labels[name]}</dt>
            <dd>{(Array.isArray(value) ? value.map(displayClaim).join(" · ") : displayClaim(value)) || "—"}</dd>
          </div>
        );
      })}
    </dl>
  );
}

function Evidence({ profile }: { profile: Profile }) {
  return <aside className="panel evidence">
    <h2>CV evidence</h2>
    {!profile.evidence.length && <p>No verified excerpts for this version.</p>}
    {profile.evidence.map(({ field_name, excerpt }) => {
      const [field, index] = field_name.split(".") as [keyof Fields, string | undefined];
      const value = profile.fields[field];
      return <figure key={field_name}>
        <figcaption>{labels[field]}{index && Array.isArray(value) ? ` · ${displayClaim(value[Number(index)])}` : ""}</figcaption>
        <blockquote>{excerpt}</blockquote>
      </figure>;
    })}
  </aside>;
}

export function History() {
  const [active, setActive] = useState<Profile | null>();
  const [page, setPage] = useState<Page<Metadata, number>>({ items: [], next_cursor: null });
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(false);

  async function load() {
    setError(null);
    try {
      const [snapshot, result] = await Promise.all([
        optional<Profile>(activePath), optional<Page<Metadata, number>>(profiles),
      ]);
      setActive(snapshot);
      if (result) setPage(result);
    } catch (problem) {
      setError(requestError(problem));
    }
  }

  useEffect(() => { void load(); }, []);

  async function more() {
    setLoading(true);
    setError(null);
    try {
      const next = await api<Page<Metadata, number>>(`${profiles}?cursor=${page.next_cursor}`);
      setPage({ items: [...page.items, ...next.items], next_cursor: next.next_cursor });
    } catch (problem) {
      setError(requestError(problem));
    } finally {
      setLoading(false);
    }
  }

  return <>
    <section className="intro"><h1>Candidate profiles</h1><Link href="/">Add or review a CV</Link></section>
    <RequestProblem problem={error} />
    {error && active === undefined && <button onClick={load}>Try again</button>}
    <div className="columns">
      <section className="panel">
        <h2>Active profile</h2>
        {active === undefined && !error && <p role="status">Loading profiles…</p>}
        {active === null && <p>Confirm a draft to create your active profile.</p>}
        {active && <><p className="eyebrow">Version {active.version}</p><Content profile={active} /></>}
      </section>
      <section className="panel">
        <h2>Version history</h2>
        {active !== undefined && !page.items.length && <p>No profile versions yet.</p>}
        <ul className="records">
          {page.items.map((item) => <li key={item.id}>
            <Link href={`/profiles/${item.id}`} className="record">
              Version {item.version}
              <span className="status">{item.is_active ? "Active" : item.is_user_confirmed ? "Confirmed" : "Draft"}</span>
            </Link>
          </li>)}
        </ul>
        {page.next_cursor !== null && <button className="secondary" disabled={loading} onClick={more}>More versions</button>}
      </section>
    </div>
  </>;
}

function draftInputs(fields: Profile["fields"]) {
  return Object.fromEntries(fieldNames.map((name) => {
    const value = fields[name];
    return [name, Array.isArray(value) ? value.map(displayClaim).join("\n") : displayClaim(value)];
  })) as Record<keyof Fields, string>;
}

function reviewedFields(values: Record<keyof Fields, string>): Fields {
  const lines = (text: string) => text.split("\n").map((line) => line.trim()).filter(Boolean);
  return {
    current_role: values.current_role.trim() || null,
    experience_years: values.experience_years.trim() || null,
    skills: lines(values.skills),
    projects: lines(values.projects),
    domains: lines(values.domains),
    achievements: lines(values.achievements),
    seniority_signals: lines(values.seniority_signals),
  };
}

function fieldGuidance(name: keyof Fields, fields: Fields) {
  if (name === "current_role") {
    return {
      hint: "Up to 200 characters.",
      invalid: Array.from(fields.current_role ?? "").length > 200,
    };
  }
  if (name === "experience_years") {
    return {
      hint: "Enter 0 to 999.9 with up to one decimal place and no extra leading zeros.",
      invalid: fields.experience_years !== null && !/^(0|[1-9]\d{0,2})(\.\d)?$/.test(fields.experience_years),
    };
  }
  const [count, length] = name === "skills" ? [50, 120] : [20, 400];
  const items = fields[name];
  return {
    hint: `Up to ${count} items, one per line, with up to ${length} characters each.`,
    invalid: items.length > count || items.some((item) => Array.from(item).length > length),
  };
}

export function Review({ id }: { id: string }) {
  const [snapshot, setSnapshot] = useState<Profile | null>();
  const [observed, setObserved] = useState<Profile | null>(null);
  const [values, setValues] = useState<Record<keyof Fields, string>>();
  const [busy, setBusy] = useState(false);
  const [stale, setStale] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [saved, setSaved] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);

  useEffect(() => {
    let stopped = false;
    async function load() {
      try {
        if (!/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(id)) {
          setSnapshot(null);
          return;
        }
        const profile = await optional<Profile>(`${profiles}/${id}`);
        const active = profile?.is_reviewable ? await optional<Profile>(activePath) : null;
        if (stopped) return;
        setSnapshot(profile);
        setObserved(active);
        if (profile?.is_reviewable) setValues(draftInputs(profile.fields));
      } catch (problem) {
        if (!stopped) setError(requestError(problem));
      }
    }
    void load();
    return () => { stopped = true; };
  }, [id, loadAttempt]);

  const fields = values && reviewedFields(values);
  const checks = fields && fieldNames.map((name) => ({ name, ...fieldGuidance(name, fields) }));
  const invalid = checks?.some((check) => check.invalid);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!fields || invalid || stale || busy) return;
    setBusy(true);
    setError(null);
    try {
      const confirmed = await api<Profile>(`${profiles}/${id}/confirm`, {
        observed_active_version_id: observed?.id ?? null,
        fields,
      });
      setSnapshot(confirmed);
      setSaved(true);
    } catch (problem) {
      setStale(problem instanceof ApiError && problem.status === 409);
      setError(problem instanceof ApiError && problem.status === 422
        ? new Error("Check the field limits and enter years as a number with up to one decimal place.")
        : requestError(problem));
    } finally {
      setBusy(false);
    }
  }

  async function refreshActive() {
    setBusy(true);
    try {
      const latest = await optional<Profile>(`${profiles}/${id}`);
      if (latest?.confirmed_version_id) {
        setError(new Error("This draft was already confirmed. Your edits are still shown below."));
        return;
      }
      if (!latest?.is_reviewable) {
        setError(new Error("This draft is unavailable. Your edits are still shown below."));
        return;
      }
      setObserved(await optional<Profile>(activePath));
      setStale(false);
      setError(null);
    } catch (problem) {
      setError(requestError(problem));
    } finally {
      setBusy(false);
    }
  }

  const editable = snapshot?.is_reviewable;
  return <>
    <section className="intro">
      <Link href="/profiles">All profiles</Link>
      <h1>{editable ? "Review your draft" : "Candidate profile"}</h1>
      {snapshot && <p>Version {snapshot.version}{snapshot.is_active ? " · Active" : ""}</p>}
    </section>
    <RequestProblem problem={error} />
    {error && snapshot === undefined && <button onClick={() => {
      setError(null);
      setLoadAttempt((attempt) => attempt + 1);
    }}>Try again</button>}
    {saved && <p className="active-summary flex-wrap" role="status">
      Profile confirmed. <Link href="/profiles">View version history</Link>
      <Link href="/target-direction">Choose target roles</Link>
    </p>}
    {snapshot === undefined && !error && <p role="status">Loading profile…</p>}
    {snapshot === null && <p>This profile is unavailable. <Link href="/">Return to onboarding</Link></p>}
    {snapshot?.confirmed_version_id && !saved && <p>
      This draft has been confirmed. <Link href={`/profiles/${snapshot.confirmed_version_id}`}>View confirmed version</Link>
    </p>}
    {snapshot && <div className="columns">
      <section className="panel">
        {editable && values && checks ? <form onSubmit={submit}>
          <h2>Profile details</h2>
          {checks.map(({ name, hint, invalid }) => <div key={name}>
            <label htmlFor={name}>{labels[name]}</label>
            {name !== "current_role" && name !== "experience_years"
              ? <textarea id={name} rows={3} value={values[name]} disabled={busy}
                aria-invalid={invalid} aria-describedby={`${name}-hint`}
                onChange={(event) => setValues({ ...values, [name]: event.target.value })} />
              : <input id={name} value={values[name]} disabled={busy}
                aria-invalid={invalid} aria-describedby={`${name}-hint`}
                inputMode={name === "experience_years" ? "decimal" : "text"}
                onChange={(event) => setValues({ ...values, [name]: event.target.value })} />}
            <p id={`${name}-hint`} className={invalid ? "error" : "help"} role={invalid ? "alert" : undefined}>
              {invalid && `Check ${labels[name].toLowerCase()}. `}{hint}
            </p>
          </div>)}
          <p>{observed
            ? <>Confirming will replace <Link href={`/profiles/${observed.id}`}>active version {observed.version}</Link>.</>
            : "Confirming will create your first active profile."}</p>
          {stale && <button type="button" className="secondary" disabled={busy} onClick={refreshActive}>
            Check latest active profile
          </button>}
          <button type="submit" disabled={busy || stale || invalid}>Confirm profile</button>
        </form> : <><h2>Profile details</h2><Content profile={snapshot} /></>}
      </section>
      <Evidence profile={snapshot} />
    </div>}
  </>;
}
