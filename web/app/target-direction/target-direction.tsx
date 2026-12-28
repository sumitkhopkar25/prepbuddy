"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, candidate, optional, requestError } from "../../lib/api";
import { RequestProblem } from "../request-problem";
import { type Baseline, Results } from "./results";

type Catalog = {
  catalog_revision: string;
  esco_version: string;
  roles: { id: string; label: string; description: string; skills: string[] }[];
};
type Selection = "undecided" | string[];
type Data = { catalog: Catalog; baseline: Baseline | null };
const baselinePath = `${candidate}/baseline`;

function selection(direction: Baseline["direction"]): Selection {
  return direction.mode === "UNDECIDED" ? "undecided" : direction.roles.map((r) => r.id);
}

function Picker({ catalog, value, onChange, onSave, onCancel, saving }: {
  catalog: Catalog;
  value: Selection;
  onChange: (selection: Selection) => void;
  onSave: () => void;
  onCancel?: () => void;
  saving: boolean;
}) {
  const ids = value === "undecided" ? [] : value;
  const valid = value === "undecided" || ids.length > 0;
  return <form onSubmit={(event) => { event.preventDefault(); if (valid && !saving) onSave(); }}>
    <fieldset disabled={saving}>
      <legend className="mb-3 font-semibold">Choose up to three roles</legend>
      <div className="grid gap-3 md:grid-cols-2">
        {catalog.roles.map((role) => {
          const checked = ids.includes(role.id);
          return <label className="role-choice" key={role.id}>
            <input type="checkbox" checked={checked} disabled={!checked && ids.length === 3}
              aria-label={role.label} onChange={() =>
                onChange(checked ? ids.filter((id) => id !== role.id) : [...ids, role.id])} />
            <span>
              {role.label}
              <span className="mt-1 block text-sm font-normal text-muted">{role.description}</span>
              <span className="mt-2 block text-sm font-medium text-green">{role.skills.join(" · ")}</span>
            </span>
          </label>;
        })}
        <label className="role-choice">
          <input type="checkbox" aria-label="Not sure yet" checked={value === "undecided"}
            onChange={() => onChange(value === "undecided" ? [] : "undecided")} />
          <span>Not sure yet
            <span className="mt-1 block text-sm font-normal text-muted">
              Clear the selection and explore these roles before comparing your profile.
            </span>
          </span>
        </label>
      </div>
    </fieldset>
    <div className="mt-5 flex flex-wrap items-center gap-3">
      <button disabled={!valid || saving}>{saving ? "Saving…" : "Save direction"}</button>
      {onCancel && <button className="secondary" type="button" disabled={saving} onClick={onCancel}>
        Cancel edits
      </button>}
      <span role="status" className="help">{value === "undecided" ? "No target selected" : `${ids.length} of 3 selected`}</span>
    </div>
  </form>;
}

export function TargetDirection() {
  const [data, setData] = useState<Data>();
  const [attempt, setAttempt] = useState(0);
  const [draft, setDraft] = useState<Selection>();
  const [busy, setBusy] = useState<"save" | "generate">();
  const [error, setError] = useState<Error | null>(null);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let stopped = false;
    async function load() {
      try {
        // The baseline includes the direction observed in the same transaction.
        const [catalog, baseline] = await Promise.all([
          api<Catalog>("/taxonomy/target-roles"), optional<Baseline>(baselinePath),
        ]);
        if (baseline && baseline.catalog_revision !== catalog.catalog_revision) {
          throw new Error("The role catalog changed. Reload to see the latest roles.");
        }
        if (!stopped) setData({ catalog, baseline });
      } catch (problem) {
        if (!stopped) setError(requestError(problem));
      }
    }
    void load();
    return () => { stopped = true; };
  }, [attempt]);

  const reload = useCallback(() => {
    setData(undefined);
    setError(null);
    setAttempt((n) => n + 1);
  }, []);

  const baseline = data?.baseline;
  const direction = baseline?.direction;
  const choice = draft ?? (direction ? selection(direction) : []);
  const editing = direction && (draft !== undefined || direction.mode !== "SELECTED");

  useEffect(() => {
    // A profile may have been confirmed in another tab. Keep the revision an
    // editor actually saw so a competing change still goes through conflict review.
    if (!data || busy || editing) return;
    function checkLatest() {
      if (document.visibilityState === "visible") reload();
    }
    document.addEventListener("visibilitychange", checkLatest);
    return () => document.removeEventListener("visibilitychange", checkLatest);
  }, [data, busy, editing, reload]);

  async function submit(action: "save" | "generate") {
    if (!data || !baseline || busy) return;
    setBusy(action);
    setNotice("");
    setError(null);
    try {
      if (action === "save") {
        await api(`${candidate}/target-direction`, {
          mode: choice === "undecided" ? "UNDECIDED" : "SELECTED",
          role_ids: choice === "undecided" ? [] : choice,
          observed_revision: baseline.direction.revision,
        }, "PUT");
        setDraft(undefined);
        reload();
      } else {
        const updated = await api<Baseline>(baselinePath, {
          observed_active_version_id: baseline.active_profile_id,
          observed_direction_revision: baseline.direction.revision,
        });
        if (updated.catalog_revision !== data.catalog.catalog_revision) reload();
        else setData({ ...data, baseline: updated });
      }
    } catch (problem) {
      if (problem instanceof ApiError && problem.status === 409) {
        setNotice(action === "save"
          ? "Your saved direction changed. Review your unsaved choices below before saving again."
          : "Your profile or direction changed. Review the latest details before generating again.");
        reload();
      } else {
        setError(requestError(problem));
      }
    } finally {
      setBusy(undefined);
    }
  }

  return <>
    <section className="intro">
      <p className="eyebrow">Preparation · Baseline</p>
      <h1>Target direction</h1>
      <p>Compare your confirmed profile with the roles you want and decide what to practise first.</p>
      {baseline?.active_profile_id && <Link href={`/profiles/${baseline.active_profile_id}`}>
        View confirmed profile · Version {baseline.profile_version}
      </Link>}
    </section>
    <RequestProblem problem={error} />
    {!data && (error ? <button onClick={reload}>Try again</button> : <p role="status">Loading roles…</p>)}
    {data && <>
      {notice && <p className="error" role="alert">{notice}</p>}
      {baseline === null && <section className="panel">
        <h2>Start with your CV</h2>
        <p>Create a candidate and confirm your profile to compare roles.</p>
        <Link className="button" href="/">Start onboarding</Link>
      </section>}
      {baseline && direction && <>
        {baseline.status === "NO_ACTIVE_PROFILE" && <p className="active-summary flex-wrap">
          You can save a direction now. Confirm a profile to generate your baseline.
          <Link href="/">Add or review a CV</Link>
        </p>}
        {direction.mode !== "UNCONFIGURED" && <div className="active-summary flex-wrap">
          <div><strong>Saved direction</strong><p>{direction.mode === "UNDECIDED"
            ? "Not sure yet" : direction.roles.map((r) => r.label).join(" · ")}</p></div>
          {!editing && <button className="secondary" disabled={!!busy}
            onClick={() => { setError(null); setDraft(selection(direction)); }}>Edit direction</button>}
        </div>}
        {direction.mode === "UNDECIDED" && <p>Explore the focus skills below. Choose a role when you’re ready for a comparison.</p>}
        {editing ? <Picker catalog={data.catalog} value={choice} onChange={setDraft}
          onSave={() => submit("save")} saving={busy === "save"}
          onCancel={draft !== undefined && direction.mode !== "UNCONFIGURED" ? () => {
            setDraft(undefined); setNotice(""); reload();
          } : undefined} /> : <>
          {(baseline.status === "NOT_GENERATED" || baseline.status === "STALE") && <section className="panel">
            <h2>{baseline.status === "STALE" ? "Your baseline is out of date" : "Ready to compare"}</h2>
            <p>{baseline.status === "STALE"
              ? "Your profile, direction or criteria changed. Refresh to see the latest evidence and priorities."
              : "See what your profile demonstrates, what remains unknown and where to start preparing."}</p>
            <button disabled={!!busy} onClick={() => submit("generate")}>
              {busy === "generate" ? "Generating…" : baseline.status === "STALE" ? "Refresh baseline" : "Generate baseline"}
            </button>
          </section>}
          {baseline.status === "CURRENT" && baseline.result && baseline.active_profile_id &&
            <Results result={baseline.result} profile={baseline.active_profile_id} policy={baseline.scoring_policy_version} />}
        </>}
      </>}
      <p className="help mt-8 border-t border-line pt-4">
        This service uses the <a href="https://esco.ec.europa.eu/en">ESCO classification</a> of the European Commission.
        {" "}PrepBuddy adapts a subset of ESCO v{data.catalog.esco_version} and defines its own role labels and scoring criteria.
      </p>
    </>}
  </>;
}
