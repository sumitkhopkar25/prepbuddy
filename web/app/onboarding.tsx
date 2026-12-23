"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { api, candidate, documents, optional, profileRuns, profiles, requestError, upload } from "../lib/api";
import type { CV, Extraction, Page, Profile, Status } from "../lib/api";
import { RequestProblem } from "./request-problem";

const textLimit = 20_000;
const textLimitLabel = textLimit.toLocaleString("en");

const statusText: Record<Status, string> = {
  PENDING: "Waiting",
  PROCESSING: "Processing",
  FAILED: "Failed",
  SUCCEEDED: "Ready",
};

export function Onboarding({ fileLimit }: { fileLimit: number }) {
  const [stage, setStage] = useState<"loading" | "create" | "ready">("loading");
  const [page, setPage] = useState<Page<CV>>({ items: [], next_cursor: null });
  const [selected, setSelected] = useState<string>();
  const [active, setActive] = useState<Profile | null>(null);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File>();
  const [progress, setProgress] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  // Match the API's Unicode character count, including characters outside the BMP.
  const textTooLong = text.length > textLimit && Array.from(text).length > textLimit;
  const canSubmitText = !busy && !textTooLong && Boolean(text.trim());
  const fileTooLarge = file !== undefined && file.size > fileLimit;
  const limitLabel = `${fileLimit / (1024 * 1024)} MiB`;

  async function load() {
    setStage("loading");
    const current = await optional<{ id: string }>(candidate);
    if (!current) {
      setStage("create");
      return;
    }
    const [cvs, currentProfile] = await Promise.all([
      api<Page<CV>>(documents), optional<Profile>(`${profiles}/active`),
    ]);
    setPage(cvs);
    setActive(currentProfile);
    setStage("ready");
  }

  useEffect(() => { load().catch((problem) => setError(requestError(problem))); }, []);

  async function action(run: () => Promise<void>) {
    setError(null);
    setBusy(true);
    try {
      await run();
    } catch (problem) {
      setError(requestError(problem));
    } finally {
      setBusy(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>, mode: "paste" | "upload") {
    event.preventDefault();
    if (mode === "paste" && !canSubmitText) return;
    const form = event.currentTarget;
    await action(async () => {
      if (mode === "upload" && (!file || fileTooLarge)) return;
      if (mode === "upload") setProgress(0);
      try {
        const receipt = mode === "upload" && file
          ? await upload(file, setProgress)
          : await api<CV>(`${candidate}/cv`, { text });
        if (mode === "paste") setText("");
        else { setFile(undefined); form.reset(); }
        setSelected(receipt.id);
        setPage(await api<Page<CV>>(documents));
      } finally {
        setProgress(undefined);
      }
    });
  }

  return (
    <>
      <section className="intro">
        <p className="eyebrow">Candidate onboarding</p>
        <h1>Build your candidate profile</h1>
        <p>Add a CV, review the extracted details, and confirm the profile you want to use.</p>
      </section>
      <RequestProblem problem={error} />
      {stage === "loading" && (error
        ? <button onClick={() => action(load)}>Try again</button>
        : <p role="status">Loading onboarding…</p>)}
      {stage === "create" && (
        <section className="panel">
          <h2>Start your profile</h2>
          <p>Create a candidate record to save your CVs and profile versions.</p>
          <button disabled={busy} onClick={() => action(async () => {
            await api("/candidates", {});
            await load();
          })}>Create candidate</button>
        </section>
      )}
      {stage === "ready" && (
        <>
          {active && <aside className="active-summary">
            <div><strong>Active profile · Version {active.version}</strong>
              {active.fields.current_role && <p>{active.fields.current_role}</p>}</div>
            <Link href="/profiles">View profile</Link>
          </aside>}
          <div className="columns">
            <section className="panel">
              <h2>Add a CV</h2>
              <form onSubmit={(event) => submit(event, "paste")}>
                <label htmlFor="cv-text">Paste CV text</label>
                <textarea id="cv-text" rows={8} value={text} onChange={(event) => setText(event.target.value)}
                  required disabled={busy} aria-invalid={textTooLong} aria-describedby="cv-text-limit" />
                {textTooLong
                  ? <p id="cv-text-limit" className="error" role="alert">
                    Shorten your CV to {textLimitLabel} characters or upload a file.
                  </p>
                  : <p id="cv-text-limit" className="help">Maximum {textLimitLabel} characters.</p>}
                <button disabled={!canSubmitText}>Submit text</button>
              </form>
              <form className="upload" onSubmit={(event) => submit(event, "upload")}>
                <label htmlFor="cv-file">Upload a PDF or DOCX</label>
                <input id="cv-file" type="file" accept=".pdf,.docx" required disabled={busy} aria-describedby="cv-file-limit"
                  aria-invalid={fileTooLarge}
                  onChange={(event) => setFile(event.target.files?.[0])} />
                <p className="help" id="cv-file-limit">Maximum file size is {limitLabel}.</p>
                {fileTooLarge && <p className="error" role="alert">Choose a CV that is {limitLabel} or smaller.</p>}
                <button className="secondary" disabled={busy || !file || fileTooLarge}>Upload file</button>
                {progress !== undefined && (
                  <label className="progress">Uploading CV <progress max={100} value={progress} /></label>
                )}
              </form>
            </section>
            <section className="panel">
              <h2>Your CVs</h2>
              {!page.items.length && <p>Your submitted CVs will appear here.</p>}
              <ul className="records">
                {page.items.map((cv) => (
                  <li key={cv.id}>
                    <button className="record" aria-pressed={selected === cv.id}
                      onClick={() => setSelected(cv.id)}>
                      <span>{cv.original_filename || "Pasted CV"}<small>{dateLabel(cv.created_at)}</small></span>
                      <span className="status">{statusText[cv.status]}</span>
                    </button>
                  </li>
                ))}
              </ul>
              {page.next_cursor && <button className="secondary" disabled={busy} onClick={() => action(async () => {
                const next = await api<Page<CV>>(`${documents}?cursor=${page.next_cursor}`);
                setPage((latest) => ({
                  items: [...latest.items, ...next.items], next_cursor: next.next_cursor,
                }));
              })}>More CVs</button>}
              {selected && <CVProgress key={selected} id={selected} onStatus={(status) => {
                setPage((previous) => ({
                  ...previous, items: previous.items.map((cv) => cv.id === selected ? { ...cv, status } : cv),
                }));
              }} />}
            </section>
          </div>
        </>
      )}
    </>
  );
}

function dateLabel(date: string) {
  return new Intl.DateTimeFormat("en", { dateStyle: "medium" }).format(new Date(date));
}

function CVProgress({ id, onStatus }: { id: string; onStatus: (status: Status) => void }) {
  const [cv, setCV] = useState<CV | null>(null);
  const [run, setRun] = useState<Extraction | null>(null);
  const [readyChecked, setReadyChecked] = useState(false);
  const [pollVersion, setPollVersion] = useState(0);
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const [consent, setConsent] = useState(false);
  const runId = run?.id;
  const polling = !cv || cv.status === "PENDING" || cv.status === "PROCESSING" ||
    run?.status === "PENDING" || run?.status === "PROCESSING";

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function check() {
      try {
        const document = await api<CV>(`${documents}/${id}`);
        if (stopped) return;
        onStatus(document.status);
        setCV(document);
        let extraction = null;
        if (document.status === "SUCCEEDED") {
          extraction = runId
            ? await api<Extraction>(`${profileRuns}/${runId}`)
            : await optional<Extraction>(`${documents}/${id}/profile-extractions`);
        }
        if (stopped) return;
        setRun(extraction);
        setReadyChecked(document.status === "SUCCEEDED");
        if ([document.status, extraction?.status].some((status) => status === "PENDING" || status === "PROCESSING")) {
          timer = setTimeout(check, 1_500);
        }
      } catch (problem) {
        if (!stopped) setError(requestError(problem));
      }
    }
    void check();
    return () => { stopped = true; clearTimeout(timer); };
  }, [id, runId, pollVersion]); // One poller for the selected CV and extraction.

  async function action(operation: () => Promise<void>) {
    setError(null);
    setBusy(true);
    try {
      await operation();
      setPollVersion((value) => value + 1);
    } catch (problem) {
      setError(requestError(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="detail" aria-live="polite">
      <RequestProblem problem={error} />
      {error && (polling || !readyChecked) &&
        <button className="secondary" onClick={() => action(async () => {})}>Refresh status</button>}
      {!cv && !error && <p>Loading CV status…</p>}
      {cv?.status === "PENDING" && <p>Waiting to extract CV text…</p>}
      {cv?.status === "PROCESSING" && <p>Extracting CV text…</p>}
      {cv?.status === "FAILED" && (
        <>
          <p>CV text extraction failed. You can retry processing this document.</p>
          <button disabled={busy} onClick={() => action(async () => {
            await api(`${documents}/${id}/retry`, {});
            setCV({ ...cv, status: "PENDING" });
          })}>Retry CV extraction</button>
        </>
      )}
      {readyChecked && (
        <>
          {(!run || run.new_revision_available || run.failure_code === "PROVIDER_CONFIGURATION") && <>
            <p>{run?.new_revision_available ? "An updated extractor is available." : "CV text is ready."}
              {" "}Generating a draft sends the extracted text to OpenAI.</p>
            <label className="checkbox"><input type="checkbox" checked={consent}
              onChange={(event) => setConsent(event.target.checked)} /> I authorize sending this CV text to OpenAI.</label>
            <button disabled={busy || !consent} onClick={() => action(async () => {
              setRun(await api<Extraction>(`${documents}/${id}/profile-extractions`,
                { authorize_external_processing: true }));
              setConsent(false);
            })}>{run ? "Generate with current extractor" : "Generate draft"}</button>
          </>}
          {run?.status === "PENDING" && <p>Waiting to generate the draft…</p>}
          {run?.status === "PROCESSING" && <p>Generating a profile draft…</p>}
          {run?.status === "FAILED" && <>
            <p>{run.failure_code === "INVALID_OUTPUT"
              ? "The draft could not be verified against the CV."
              : "Draft generation failed."}</p>
            {!run.new_revision_available && <>
              <button disabled={busy} onClick={() => action(async () => {
                setRun(await api<Extraction>(`${profileRuns}/${run.id}/retry`, {}));
              })}>Retry draft generation</button>
              <p className="help">Retry sends the extracted CV text to OpenAI again.</p>
            </>}
          </>}
          {run?.draft_version_id && (
            <Link className="button" href={`/profiles/${run.draft_version_id}`}>Review draft</Link>
          )}
        </>
      )}
    </div>
  );
}
