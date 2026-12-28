import { createServer } from "node:http";
import { targetFixture } from "./target-fixture.mjs";

const prefix = "/candidates/me";
const docId = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const runId = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const draftId = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";
const activeId = "dddddddd-dddd-4ddd-8ddd-dddddddddddd";
const confirmedId = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee";
const created_at = "2026-12-14T12:00:00Z";

function freshScenario() {
  return {
    candidate: false, document: null, extraction: null, active: null,
    docPolls: 0, runPolls: 0, retried: false,
    draft: {
      id: draftId, version: 1, created_at, is_user_confirmed: false, is_active: false,
      fields: {
        current_role: "Test Developer", experience_years: "4.0", skills: ["SQL"], projects: [],
        domains: [], achievements: [], seniority_signals: [],
      },
      confirmed_version_id: null, corrected_fields: [], is_reviewable: true,
      evidence: [{ field_name: "current_role", excerpt: "Worked as a Test Developer" }],
    },
  };
}

let scenario = freshScenario();

createServer(async (request, response) => {
  function send(status, value) {
    response.writeHead(status, { "Content-Type": "application/json" });
    response.end(JSON.stringify(value));
  }
  const path = new URL(request.url, "http://127.0.0.1").pathname;
  if (path === "/health") return send(200, {});
  if (request.headers.authorization !== "Bearer test-access") return send(401, { detail: "Unauthorized" });
  const post = request.method === "POST";
  if (path === "/reset" && post) {
    scenario = freshScenario();
    return send(200, {});
  }
  // An in-flight request can only change the scenario in which it started.
  const state = scenario;
  const { draft } = state;
  const chunks = [];
  const write = post || request.method === "PUT";
  if (write) for await (const chunk of request) chunks.push(chunk);
  const data = write && request.headers["content-type"]?.startsWith("application/json")
    ? JSON.parse(Buffer.concat(chunks).toString()) : null;

  if (path === "/replace-profile" && post) {
    state.active = { ...draft, id: "ffffffff-ffff-4fff-8fff-ffffffffffff", version: 5,
      is_active: true, is_user_confirmed: true, is_reviewable: false };
    return send(200, {});
  }
  if (["/taxonomy/target-roles", `${prefix}/target-direction`, `${prefix}/baseline`].includes(path)) {
    return targetFixture(state, path, request.method, data, send);
  }
  if (path === "/candidates" && post) {
    state.candidate = true;
    return send(201, { id: "candidate" });
  }
  if (path === prefix && state.candidate) return send(200, { id: "candidate" });
  if (path === `${prefix}/cv` || path === `${prefix}/cv/files`) {
    const file = path.endsWith("/files");
    if (file) {
      try {
        const multipart = await new Response(Buffer.concat(chunks), {
          headers: { "content-type": request.headers["content-type"] },
        }).formData();
        const uploaded = multipart.get("file");
        const expectedMiB = process.env.VERCEL === "1" &&
          process.env.VERCEL_SUPPORT_LARGE_REQUEST_BODY !== "1" ? 4 : 10;
        if (uploaded?.name !== "synthetic.docx" || uploaded.size !== expectedMiB * 1024 * 1024) {
          return send(422, { detail: "Fixture received an unexpected upload" });
        }
      } catch {
        return send(422, { detail: "Fixture received an incomplete upload" });
      }
    }
    state.document = { id: docId, status: "PENDING", created_at, original_filename: file ? "synthetic.docx" : null };
    return send(202, state.document);
  }
  const docs = `${prefix}/cv/documents`;
  if (path === docs) return send(200, { items: state.document ? [state.document] : [], next_cursor: null });
  if (path === `${docs}/${docId}` && state.document) {
    state.docPolls += 1;
    state.document.status = state.docPolls > 1 ? "SUCCEEDED" : "PROCESSING";
    return send(200, state.document);
  }
  if (path === `${docs}/${docId}/profile-extractions`) {
    if (!post) return state.extraction ? send(200, state.extraction) : send(404, {});
    if (data?.authorize_external_processing !== true) return send(422, {});
    state.extraction = {
      id: runId, status: "PENDING", draft_version_id: null, failure_code: null, new_revision_available: false,
    };
    return send(202, state.extraction);
  }
  if (path === `${prefix}/profile-extractions/${runId}` && state.extraction) {
    state.runPolls += 1;
    if (state.runPolls > 1) {
      state.extraction.status = state.retried ? "SUCCEEDED" : "FAILED";
      state.extraction.failure_code = state.retried ? null : "INVALID_OUTPUT";
      state.extraction.draft_version_id = state.retried ? draftId : null;
    }
    return send(200, state.extraction);
  }
  if (path === `${prefix}/profile-extractions/${runId}/retry` && post && state.extraction) {
    state.retried = true;
    state.runPolls = 0;
    state.extraction.status = "PENDING";
    return send(202, state.extraction);
  }
  const profiles = `${prefix}/profiles`;
  if (path === profiles) return send(200, { items: [state.active, draft].filter(Boolean), next_cursor: null });
  if (path === `${profiles}/active` && state.active) return send(200, state.active);
  if (path === `${profiles}/${state.active?.id}` && state.active) return send(200, state.active);
  if (path === `${profiles}/${draftId}`) return send(200, draft);
  if (path === `${profiles}/${draftId}/confirm` && post) {
    if (!state.active) {
      state.active = { ...draft, id: activeId, version: 2, is_active: true, is_user_confirmed: true, is_reviewable: false };
    }
    if (data?.observed_active_version_id !== state.active.id) {
      return send(409, { detail: "The active profile changed during review" });
    }
    state.active = { ...state.active, id: confirmedId, version: 3, fields: data.fields, corrected_fields: ["current_role"] };
    draft.confirmed_version_id = confirmedId;
    draft.is_reviewable = false;
    return send(201, state.active);
  }
  return send(404, { detail: "Missing fixture resource" });
}).listen(3168, "127.0.0.1");
