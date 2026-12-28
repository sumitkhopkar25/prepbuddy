const catalog = {
  esco_version: "1.2.0", catalog_revision: "fixture-v1",
  roles: [
    ["Backend Engineer", "Build APIs", ["Python", "SQL", "REST APIs", "Docker"]],
    ["Web Developer", "Design web interfaces", ["TypeScript", "HTML", "CSS", "React"]],
    ["Platform Engineer", "Run services", ["Linux", "Docker", "Kubernetes", "Terraform"]],
    ["Data Engineer", "Build pipelines", ["SQL", "Python", "Spark", "Airflow"]],
  ].map(([label, description, skills], index) => ({ id: `role-${index}`, label, description, skills })),
};

function comparison(role) {
  return {
    role, score: 10, covered_dimensions: 1,
    dimensions: [
      {
        name: "Skills", score: 10, maximum: 40,
        evidence: [
          { label: "Python · 6/10", field_name: "skills.0", source: "CV" },
          { label: "SQL · 4/10", field_name: "skills.1", source: "USER" },
        ],
        unknowns: ["Docker depth needs a project example."], action: "Test a containerized service.",
      },
      ...[["Relevant experience", 20], ["Seniority", 15], ["Project proof", 15], ["Interview readiness", 10]]
        .map(([name, maximum]) => ({
          name, score: 0, maximum, evidence: [], unknowns: [`${name} is unverified.`], action: null,
        })),
    ],
  };
}

export function targetFixture(state, path, method, data, send) {
  if (path === "/taxonomy/target-roles") return send(200, catalog);
  if (!state.candidate && !state.active) return send(404, { detail: "No candidate" });
  state.direction ??= { mode: "UNCONFIGURED", roles: [], revision: 0 };
  if (path.endsWith("target-direction")) {
    if (method === "PUT") {
      const roles = catalog.roles.filter((role) => data.role_ids.includes(role.id));
      if ((data.mode === "SELECTED") !== !!roles.length || roles.length > 3 ||
        roles.length !== data.role_ids.length) return send(422, {});
      const saved = state.direction;
      if (data.mode === saved.mode && roles.length === saved.roles.length &&
        saved.roles.every((role) => data.role_ids.includes(role.id))) return send(200, saved);
      if (data.observed_revision !== saved.revision) return send(409, {});
      state.direction = { roles, mode: data.mode, revision: saved.revision + 1 };
    }
    return send(200, state.direction);
  }
  const { active, direction } = state;
  const inputs = {
    direction, active_profile_id: active?.id ?? null, profile_version: active?.version ?? null,
    catalog_revision: catalog.catalog_revision, scoring_policy_version: "fixture-policy",
  };
  if (method === "POST") {
    if (!active || direction.mode !== "SELECTED" || data.observed_active_version_id !== active.id ||
      data.observed_direction_revision !== direction.revision) return send(409, {});
    state.baseline = {
      ...inputs, status: "CURRENT",
      result: {
        comparisons: direction.roles.map(comparison),
        roadmap: direction.roles.map((role) => ({
          role, dimension: "Skills", action: `Build a feature with ${role.skills[0]}.`,
        })),
      },
    };
    return send(201, state.baseline);
  }
  const status = !active ? "NO_ACTIVE_PROFILE" :
    direction.mode === "UNCONFIGURED" ? "NO_DIRECTION" :
    direction.mode === "UNDECIDED" ? "UNDECIDED" :
    !state.baseline ? "NOT_GENERATED" :
    state.baseline.active_profile_id !== active.id ||
      state.baseline.direction.revision !== direction.revision ? "STALE" : "CURRENT";
  return send(200, status === "CURRENT" ? state.baseline : { ...inputs, status, result: null });
}
