import Link from "next/link";

type Role = { id: string; label: string };
const sources = { CV: "Verified CV excerpt", USER: "Your edit", CONFIRMED: "Confirmed field" };
type Dimension = {
  name: string;
  score: number;
  maximum: number;
  evidence: { field_name: string; source: keyof typeof sources; label: string }[];
  unknowns: string[];
  action: string | null;
};
type Comparison = { role: Role; score: number; covered_dimensions: number; dimensions: Dimension[] };
type Result = {
  comparisons: Comparison[];
  roadmap: { role: Role; dimension: string; action: string }[];
};
export type Baseline = {
  status: "NO_ACTIVE_PROFILE" | "NO_DIRECTION" | "UNDECIDED" | "NOT_GENERATED" | "CURRENT" | "STALE";
  active_profile_id: string | null;
  profile_version: number | null;
  direction: { mode: "UNCONFIGURED" | "SELECTED" | "UNDECIDED"; revision: number; roles: Role[] };
  catalog_revision: string;
  scoring_policy_version: string;
  result: Result | null;
};

function Breakdown({ comparison, profile }: { comparison: Comparison; profile: string }) {
  return <article className="panel min-w-0">
    <h3 className="text-lg font-bold">{comparison.role.label}</h3>
    <p className="mt-2 mb-0 font-serif text-5xl text-green tabular-nums">
      {comparison.score}<span className="text-2xl text-muted"> / 100</span>
    </p>
    <p className="help mt-1">Evidence in {comparison.covered_dimensions} of 5 areas</p>
    {comparison.dimensions.map((item) => <details key={item.name} className="group border-t border-line">
      <summary className="cursor-pointer py-3 text-sm font-semibold text-green">
        <span className="float-right ml-2 tabular-nums">{item.score} / {item.maximum}</span>
        {item.name}
        <span className="mt-2 block h-1.5 overflow-hidden rounded-full bg-wash">
          <span className="block h-full bg-[#598363]" style={{ width: `${100 * item.score / item.maximum}%` }} />
        </span>
      </summary>
      <ul className="mb-3 space-y-3 text-sm">
        {item.evidence.map((link, index) => <li key={index}>
          <strong className="block">{link.label}</strong>
          <Link href={`/profiles/${profile}#profile-${link.field_name.split(".")[0]}`}>
            {sources[link.source]}
          </Link>
        </li>)}
        {item.unknowns.map((text) => <li key={text} className="text-muted">{text}</li>)}
        {item.action && <li className="rounded-lg bg-wash px-3 py-2">{item.action}</li>}
      </ul>
    </details>)}
  </article>;
}

export function Results({ result, profile, policy }: { result: Result; profile: string; policy: string }) {
  return <>
    <section className="mt-10">
      <h2>Demonstrated readiness</h2>
      <p className="max-w-[72ch] text-muted">
        Open an area to see the evidence and what to verify. Unknowns earn no points.
        This score measures what your profile shows. It cannot predict a hiring decision.
      </p>
      <div className="grid items-start gap-4 md:grid-cols-[repeat(auto-fit,minmax(280px,1fr))]">
        {result.comparisons.map((item) =>
          <Breakdown key={item.role.id} comparison={item} profile={profile} />)}
      </div>
      <p className="help">Scoring policy {policy} · Interview performance is unassessed,
        so the highest score from a profile is 90.</p>
    </section>
    <section className="panel mt-8">
      <p className="eyebrow mt-0">Where to start</p>
      <h2>Baseline roadmap</h2>
      <p>These priorities are suggestions. They do not schedule tasks or lock a weekly plan.</p>
      <ol className="divide-y divide-line">
        {result.roadmap.map((step, index) => <li key={index} className="flex items-start gap-4 py-4">
          <span aria-hidden className="flex size-9 shrink-0 items-center justify-center rounded-full bg-wash font-bold text-green">
            {index + 1}
          </span>
          <div>
            <strong className="text-sm text-green">{step.role.label} · {step.dimension}</strong>
            <p className="mt-1 mb-0">{step.action}</p>
          </div>
        </li>)}
      </ol>
    </section>
  </>;
}
