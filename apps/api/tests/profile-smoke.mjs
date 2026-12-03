import { strict as assert } from "node:assert";

const port = process.env.JOBMATE_API_PORT || "18080";
const origin = process.env.JOBMATE_ORIGIN || "http://127.0.0.1:" + port;
const email = process.env.JOBMATE_TEST_EMAIL;
const password = process.env.JOBMATE_TEST_PASSWORD;
assert(email && password, "Set credentials for a disposable, freshly enrolled test owner.");

let cookie;
async function request(path, status, { method = "GET", body, originHeader = origin } = {}) {
  const headers = new Headers({ Origin: originHeader });
  if (cookie) headers.set("Cookie", cookie);
  if (body && !(body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(body);
  }
  const response = await fetch(origin + path, { method, body, headers, redirect: "error" });
  assert.equal(response.status, status, `${method} ${path}`);
  return response;
}

await request("/healthz", 200);
await request("/api/profile", 401);
await request("/api/session", 403, { method: "POST", body: { email, password },
  originHeader: "https://invalid.example" });
const login = await request("/api/session", 204, { method: "POST", body: { email, password } });
cookie = login.headers.get("set-cookie")?.split(";", 1)[0];
assert(cookie);
const emptyProfile = await (await request("/api/profile", 200)).json();
assert.equal(emptyProfile.revision, null, "Smoke test requires a disposable instance.");
const defaults = await (await request("/api/preferences", 200)).json();
assert(defaults.approval_required && Object.keys(defaults.channels).length === 0);

const form = new FormData();
form.set("file", new Blob(["Skills: Terraform, AWS\nEXPERIENCE\nBuilt pipelines.\n"]),
  "fixture.txt");
const uploaded = await (await request("/api/resumes", 201, { method: "POST", body: form })).json();
const terraform = uploaded.candidates.find((fact) => fact.value === "Terraform");
assert(terraform);
const pending = await (await request("/api/profile", 200)).json();
assert.deepEqual(pending.facts, []);

const approval = { expected_revision: null, resume_id: uploaded.id,
  approved_candidate_ids: [terraform.id], manual_facts: [] };
await request("/api/profile", 422, { method: "PUT",
  body: { ...approval, approved_candidate_ids: [9999] } });
const saved = await (await request("/api/profile", 200, { method: "PUT", body: approval })).json();
assert.equal(saved.facts.length, 1);
assert.equal(saved.facts[0].source, "resume");
assert.equal(saved.facts[0].evidence, "Skills: Terraform, AWS");
await request("/api/profile", 409, { method: "PUT", body: approval });

const preferences = { ...defaults, target_roles: ["DevOps Engineer"], work_modes: ["remote"],
  channels: { employer_ats: { enabled: true, daily_limit: 3, outreach_limit: 0 } } };
await request("/api/preferences", 200, { method: "PUT", body: preferences });
await request("/api/session", 204, { method: "DELETE" });
await request("/api/profile", 401);
const again = await request("/api/session", 204, { method: "POST", body: { email, password } });
cookie = again.headers.get("set-cookie")?.split(";", 1)[0];
assert(cookie);
assert.deepEqual(await (await request("/api/profile", 200)).json(), saved);
assert.deepEqual(await (await request("/api/preferences", 200)).json(), preferences);
await request("/api/session", 204, { method: "DELETE" });
console.log("Profile smoke test passed.");
