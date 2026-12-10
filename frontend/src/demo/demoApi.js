/**
 * Stateful in-memory API implementation for the static browser-only demo
 * (VITE_DEMO_MODE=1). Implements the full contract of frontend/src/api.js with
 * zero backend requests, powered by live client-side CBC scoring.
 */
import demoRules from "./demoRules.json";
import pipelineData from "./demoPipelineData.json";
import { computeDistanceAnalysis, evaluateSample } from "./scoringEngine";
import {
  createInitialDemoState,
  DEMO_SAMPLE_PDF_CATALOG,
  DEMO_TEMPLATE_FIELDS,
  DEMO_USERS,
  demoAsset,
  TEMPLATE_KEY_TO_CANONICAL,
} from "./demoFixtures";

let state = createInitialDemoState();
let actingUserId = null;

const listeners = new Set();
export function subscribeDemoState(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
function notify() {
  listeners.forEach((fn) => {
    try {
      fn();
    } catch {
      // Ignore subscriber errors.
    }
  });
}

export function getDemoRole() {
  return state.role;
}

export function getDemoSession(role = state.role) {
  const user = DEMO_USERS[role] || DEMO_USERS.user;
  return {
    user,
    isDemo: true,
  };
}

export function setDemoRole(role) {
  state.role = role === "admin" ? "admin" : "user";
  notify();
  return getDemoSession(state.role);
}

export function resetDemoState() {
  const currentRole = state.role;
  state = createInitialDemoState();
  state.role = currentRole;
  notify();
}

export function setDemoActingUserId(userId) {
  actingUserId = userId || null;
}

export function getSimulatedPdfCatalog() {
  return DEMO_SAMPLE_PDF_CATALOG;
}

function nowIso() {
  return new Date().toISOString();
}

function nextId(prefix) {
  state.nextId += 1;
  return `${prefix}-${state.nextId}`;
}

function deepClone(obj) {
  return JSON.parse(JSON.stringify(obj));
}

function serializeSample(s) {
  return {
    id: s.id,
    display_name: s.display_name,
    document_count: (s.document_ids || []).length,
    document_titles: [...(s.document_titles || [])],
    project_id: s.project_id,
    project_name: s.project_name,
    sample_group_id: s.sample_group_id || null,
    sample_group_name: s.sample_group_name || null,
    projects: s.project_id ? [{ id: s.project_id, name: s.project_name }] : [],
    merge_status: s.merge_status || null,
    created_at: s.created_at,
    updated_at: s.updated_at,
  };
}

// ── Projects & Sample Groups ────────────────────────────────────────────────

export async function listProjects() {
  return deepClone(state.projects);
}

export async function createProject(payload) {
  const now = nowIso();
  const prj = {
    id: nextId("prj-demo"),
    name: String(payload?.name || "New Demo Project").trim(),
    company_id: "demo-co-delta",
    company_name: "Delta Dredging BV",
    owner_user_id: "demo-user-sanne",
    created_by: "demo-user-sanne",
    document_count: 0,
    is_loose: false,
    can_delete: true,
    created_at: now,
    updated_at: now,
  };
  state.projects.unshift(prj);
  state.pairingsByProject[prj.id] = { pairings: [], conflicts: [], unpaired_wbo: [], unpaired_supplements: [] };
  notify();
  return deepClone(prj);
}

export async function createLooseProject() {
  const now = nowIso();
  const label = `Loose upload ${new Date().toLocaleDateString("en-GB")}`;
  const prj = {
    id: nextId("prj-loose"),
    name: label,
    company_id: "demo-co-delta",
    company_name: "Delta Dredging BV",
    owner_user_id: "demo-user-sanne",
    created_by: "demo-user-sanne",
    document_count: 0,
    is_loose: true,
    can_delete: true,
    created_at: now,
    updated_at: now,
  };
  state.projects.unshift(prj);
  state.pairingsByProject[prj.id] = { pairings: [], conflicts: [], unpaired_wbo: [], unpaired_supplements: [] };
  notify();
  return deepClone(prj);
}

export async function deleteProject(projectId) {
  state.projects = state.projects.filter((p) => p.id !== projectId);
  state.sampleGroups = state.sampleGroups.filter((g) => g.project_id !== projectId);
  state.samples.forEach((s) => {
    if (s.project_id === projectId) {
      s.project_id = null;
      s.project_name = null;
      s.sample_group_id = null;
      s.sample_group_name = null;
    }
  });
  state.documents.forEach((d) => {
    if (d.project_id === projectId) {
      d.project_id = null;
      d.project_name = null;
    }
  });
  notify();
  return { deleted: true };
}

export async function listProjectSampleGroups() {
  return deepClone(state.sampleGroups);
}

export async function createProjectSampleGroup(payload) {
  const prj = state.projects.find((p) => p.id === payload.project_id);
  const now = nowIso();
  const grp = {
    id: nextId("grp-demo"),
    project_id: payload.project_id,
    project_name: prj?.name || null,
    name: String(payload.name || "Group").trim(),
    created_by: "demo-user-sanne",
    sample_count: 0,
    created_at: now,
    updated_at: now,
  };
  state.sampleGroups.push(grp);
  notify();
  return deepClone(grp);
}

export async function deleteProjectSampleGroup(sampleGroupId) {
  state.sampleGroups = state.sampleGroups.filter((g) => g.id !== sampleGroupId);
  state.samples.forEach((s) => {
    if (s.sample_group_id === sampleGroupId) {
      s.sample_group_id = null;
      s.sample_group_name = null;
    }
  });
  notify();
  return { deleted: true };
}

// ── Auth, Account & Organisation ────────────────────────────────────────────

export async function loginLocalAccount({ email }) {
  const isAdmin = String(email || "").toLowerCase().includes("admin");
  const role = isAdmin ? "admin" : "user";
  state.role = role;
  return {
    access_token: "demo-static-token",
    token_type: "bearer",
    user: DEMO_USERS[role],
  };
}

export async function pingSession() {
  return { ok: true };
}

export async function getInvite() {
  throw new Error("Invites are disabled in the static portfolio demo.");
}

export async function registerAccount() {
  throw new Error("Self-registration is disabled in the static portfolio demo.");
}

export async function verifyEmail() { return { ok: true }; }
export async function resendVerification() { return { ok: true }; }
export async function requestPasswordReset() { return { ok: true }; }
export async function resetPassword() { return { ok: true }; }

export async function getAccountTheme() {
  if (actingUserId) {
    const acc = state.accounts.find((a) => a.id === actingUserId);
    const co = state.companies.find((c) => c.id === acc?.company_id);
    if (co) {
      return {
        company_name: co.name,
        logo_url: co.logo_url,
        primary_color: co.primary_color,
        secondary_color: co.secondary_color,
        accent_color: co.accent_color,
      };
    }
  }
  const co = state.companies[0];
  return {
    company_name: co.name,
    logo_url: co.logo_url,
    primary_color: "#236b38",
    secondary_color: "#174d2a",
    accent_color: "#ffb13d",
  };
}

export async function getOrganisation() {
  const co = state.companies[0];
  const members = state.accounts
    .filter((a) => a.company_id === co.id)
    .map((a) => ({
      id: a.id,
      username: a.username,
      email: a.email,
      display_name: a.display_name,
      org_role: a.org_role,
      status: a.status,
      created_at: a.created_at,
    }));
  return {
    id: co.id,
    name: co.name,
    kind: co.kind,
    logo_url: co.logo_url,
    my_role: "owner",
    members,
    invites: deepClone(state.invites),
  };
}

export async function updateOrganisation(payload) {
  if (payload?.name) state.companies[0].name = payload.name;
  notify();
  return getOrganisation();
}

export async function uploadOrganisationLogo() {
  return getOrganisation();
}

export async function createOrganisationInvite() {
  const now = nowIso();
  const inv = {
    id: nextId("inv-demo"),
    created_at: now,
    expires_at: new Date(Date.now() + 7 * 86400000).toISOString(),
    created_by_name: "Sanne de Vries",
  };
  state.invites.unshift(inv);
  notify();
  return {
    invite: inv,
    url: `https://demo.example.com/invite/${inv.id}`,
  };
}

export async function cancelOrganisationInvite(inviteId) {
  state.invites = state.invites.filter((i) => i.id !== inviteId);
  notify();
  return { deleted: true };
}

export async function removeOrganisationMember(memberId) {
  state.accounts = state.accounts.filter((a) => a.id !== memberId);
  notify();
  return { deleted: true };
}

export async function getMyAgreements() {
  return deepClone(state.agreements);
}

export async function setContactConsent(contact) {
  state.agreements.contact = Boolean(contact);
  notify();
  return deepClone(state.agreements);
}

export async function logClientActivity() {
  return { ok: true };
}

// ── Documents, Simulated Uploads & Manual Entry ─────────────────────────────

export async function listDocuments() {
  return deepClone(state.documents);
}

export async function getDocumentFileBlob(documentId) {
  const doc = state.documents.find((d) => d.id === documentId);
  const url = doc?.pdf_url || demoAsset("demo-pdfs/WBO_NorthHarbor_Analytico.pdf");
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error("Could not load synthetic preview PDF.");
  }
  return response.blob();
}

export async function deleteDocument(documentId) {
  state.documents = state.documents.filter((d) => d.id !== documentId);
  notify();
  return { deleted: true };
}

export async function uploadDocument({ file, title, onProgress }) {
  // Support both simulated demo catalog entries and blocked arbitrary uploads
  const catalogMatch = DEMO_SAMPLE_PDF_CATALOG.find(
    (entry) => entry.filename === file?.name || entry.id === file?.demoCatalogId,
  );
  if (!catalogMatch) {
    throw new Error(
      "Arbitrary file uploads are disabled in the public static demo for security. Use one of the synthetic sample reports instead.",
    );
  }

  if (onProgress) {
    onProgress(0.35);
    await new Promise((r) => setTimeout(r, 180));
    onProgress(0.8);
    await new Promise((r) => setTimeout(r, 180));
    onProgress(1);
  }

  const now = nowIso();
  const bundle = pipelineData.pdfs[catalogMatch.filename];
  const docId = nextId("doc-sim");
  const doc = {
    id: docId,
    user_id: "demo-user-sanne",
    owner_username: "sanne.devries",
    owner_company_name: "Delta Dredging BV",
    project_id: null,
    project_name: null,
    selected_pages: [1],
    source_type: "pdf",
    original_name: catalogMatch.filename,
    title: String(title || catalogMatch.title).trim(),
    content_hash: `sim-hash-${docId}`,
    file_size: bundle?.file_size || 12400,
    status: "uploaded",
    created_at: now,
    updated_at: now,
    pdf_url: catalogMatch.url,
    _simFilename: catalogMatch.filename,
    latest_job: null,
  };
  state.documents.unshift(doc);
  notify();
  return deepClone(doc);
}

export async function processDocument(documentId, options = null) {
  const doc = state.documents.find((d) => d.id === documentId);
  if (!doc) throw new Error("Document not found");

  if (options?.project_id) {
    const prj = state.projects.find((p) => p.id === options.project_id);
    doc.project_id = options.project_id;
    doc.project_name = prj?.name || null;
  }

  const now = nowIso();
  const jobId = nextId("job-sim");
  const job = {
    id: jobId,
    document_id: documentId,
    user_id: "demo-user-sanne",
    job_type: "document_processing",
    status: "running",
    progress: 30,
    message: "Detecting lab format & parsing deterministic rows...",
    error: null,
    created_at: now,
    updated_at: now,
    started_at: now,
    finished_at: null,
    _pollStep: 0,
  };
  state.jobs[jobId] = job;
  doc.latest_job = job;
  doc.status = "processing";
  notify();
  return deepClone(job);
}

function advanceSimulatedJob(job) {
  if (!job || job.status === "completed" || job.status === "failed") return job;
  job._pollStep = (job._pollStep || 0) + 1;
  if (job._pollStep === 1) {
    job.progress = 72;
    job.message = "Matching canonical parameters & converting units (MD → DS)...";
    job.updated_at = nowIso();
  } else {
    job.status = "completed";
    job.progress = 100;
    job.message = "Completed";
    job.finished_at = nowIso();
    job.updated_at = job.finished_at;

    const doc = state.documents.find((d) => d.id === job.document_id);
    if (doc) {
      doc.status = "processed";
      doc.latest_job = { ...job };
      // Materialize synthetic samples from the simulated PDF if not already present
      const simName = doc._simFilename || doc.original_name;
      const bundle = pipelineData.pdfs[simName];
      if (bundle) {
        for (const [sid, sdata] of Object.entries(bundle.samples)) {
          const newSampleId = nextId("smp-sim");
          state.samples.unshift({
            id: newSampleId,
            display_name: `${sid} (Simulated Upload)`,
            document_ids: [doc.id],
            document_titles: [doc.title],
            project_id: doc.project_id,
            project_name: doc.project_name,
            sample_group_id: null,
            sample_group_name: null,
            merge_status: null,
            created_at: job.finished_at,
            updated_at: job.finished_at,
            scored: { ...sdata.scored },
            raw: [...sdata.raw],
            provenance: Object.fromEntries(
              Object.entries(sdata.provenance || {}).map(([k, v]) => [
                k,
                { ...v, source_document_id: doc.id, source_document_title: doc.title },
              ]),
            ),
            corrections: {},
          });
        }
      }
    }
    notify();
  }
  return job;
}

export async function getJob(jobId) {
  const job = state.jobs[jobId];
  if (!job) {
    return {
      id: jobId,
      status: "completed",
      progress: 100,
      message: "Completed",
    };
  }
  return deepClone(advanceSimulatedJob(job));
}

export async function listJobs(jobIds) {
  return (jobIds || []).map((id) => {
    const job = state.jobs[id];
    return job ? deepClone(advanceSimulatedJob(job)) : { id, status: "completed", progress: 100, message: "Completed" };
  });
}

export async function updateDocument(documentId, payload) {
  const doc = state.documents.find((d) => d.id === documentId);
  if (!doc) throw new Error("Document not found");
  if (payload.title !== undefined) doc.title = payload.title;
  if (payload.project_id !== undefined) {
    doc.project_id = payload.project_id;
    doc.project_name = state.projects.find((p) => p.id === payload.project_id)?.name || null;
  }
  if (payload.selected_pages !== undefined) doc.selected_pages = payload.selected_pages;
  doc.updated_at = nowIso();
  notify();
  return deepClone(doc);
}

export async function updateDocumentsProject(payload) {
  const prj = state.projects.find((p) => p.id === payload.project_id);
  for (const id of payload.document_ids || []) {
    const doc = state.documents.find((d) => d.id === id);
    if (doc) {
      doc.project_id = payload.project_id || null;
      doc.project_name = prj?.name || null;
    }
  }
  notify();
  return { updated: (payload.document_ids || []).length };
}

export async function listDocumentPages(documentId) {
  const doc = state.documents.find((d) => d.id === documentId);
  const pages = doc?.selected_pages?.length ? doc.selected_pages : [1];
  return pages.map((n) => ({
    document_id: documentId,
    page_number: n,
    classification: "lab_data",
    text_preview: `Synthetic lab data table — page ${n}`,
    width: 595,
    height: 842,
    is_selected: true,
    created_at: doc?.created_at || nowIso(),
    updated_at: doc?.updated_at || nowIso(),
  }));
}

export async function listDocumentSamples(documentId) {
  return state.samples
    .filter((s) => (s.document_ids || []).includes(documentId))
    .map(serializeSample);
}

export async function downloadTemplateBlob() {
  const csv = [
    "Parameter,Unit,Sample_1",
    ...DEMO_TEMPLATE_FIELDS.map((f) => `"${f.label}","${f.unit}",`),
  ].join("\n");
  return new Blob([csv], { type: "text/csv;charset=utf-8" });
}

export async function listTemplateFields() {
  return deepClone(DEMO_TEMPLATE_FIELDS);
}

export async function uploadTemplate() {
  throw new Error("Excel file upload is disabled in the static demo — use the interactive Manual Entry form instead!");
}

export async function createManualEntry(payload) {
  const now = nowIso();
  const prj = state.projects.find((p) => p.id === payload.project_id);
  const docId = nextId("doc-manual");
  const jobId = nextId("job-manual");

  const doc = {
    id: docId,
    user_id: "demo-user-sanne",
    owner_username: "sanne.devries",
    owner_company_name: "Delta Dredging BV",
    project_id: prj?.id || null,
    project_name: prj?.name || null,
    selected_pages: [],
    source_type: "template",
    original_name: `${payload.title || "Manual"}.xlsx`,
    title: payload.title || "Manual Entry",
    content_hash: `manual-${docId}`,
    file_size: 4096,
    status: "processed",
    created_at: now,
    updated_at: now,
    latest_job: {
      id: jobId,
      document_id: docId,
      user_id: "demo-user-sanne",
      job_type: "document_processing",
      status: "completed",
      progress: 100,
      message: "Completed",
      error: null,
      created_at: now,
      updated_at: now,
      started_at: now,
      finished_at: now,
    },
  };
  state.documents.unshift(doc);
  state.jobs[jobId] = doc.latest_job;

  for (const entry of payload.samples || []) {
    const scored = {};
    const raw = [];
    const provenance = {};
    for (const [k, rawVal] of Object.entries(entry.values || {})) {
      const cleaned = Number(String(rawVal).replace(/^[<>≤≥=\s]+/, "").replace(",", "."));
      const canonical = TEMPLATE_KEY_TO_CANONICAL[k];
      if (canonical && Number.isFinite(cleaned)) {
        scored[canonical] = cleaned;
        const field = DEMO_TEMPLATE_FIELDS.find((f) => f.key === k);
        raw.push({ parameter: field?.label || k, value: String(rawVal), unit: field?.unit || "" });
        provenance[canonical] = {
          original_parameter: field?.label || k,
          original_value: String(rawVal),
          original_unit: field?.unit || "",
          status: "matched",
          conversion_source: "manual",
          calculation_detail: "Entered via interactive demo form",
          confidence: 1.0,
          source_document_id: docId,
          source_document_title: doc.title,
        };
      }
    }
    if (scored["Lutumgehalte (% ds)"] != null && scored["Siltgehalte (% ds)"] != null) {
      scored["Leemfractie lutum+silt (% ds)"] = scored["Lutumgehalte (% ds)"] + scored["Siltgehalte (% ds)"];
    }
    if (scored["Gehalte organische stof"] != null && scored["Lutumgehalte (% ds)"] != null) {
      scored["Organische stof + lutum (% ds)"] = scored["Gehalte organische stof"] + scored["Lutumgehalte (% ds)"];
    }

    state.samples.unshift({
      id: nextId("smp-manual"),
      display_name: entry.name || "Manual Sample",
      document_ids: [docId],
      document_titles: [doc.title],
      project_id: prj?.id || null,
      project_name: prj?.name || null,
      sample_group_id: null,
      sample_group_name: null,
      merge_status: null,
      created_at: now,
      updated_at: now,
      scored,
      raw,
      provenance,
      corrections: {},
    });
  }
  notify();
  return deepClone(doc);
}

// ── Samples, Corrections & Live Analysis ────────────────────────────────────

export async function listSamples() {
  return state.samples.map(serializeSample);
}

export async function getSamplesGrainSize() {
  const out = {};
  for (const s of state.samples) {
    const ev = evaluateSample({
      sampleId: s.id,
      displayName: s.display_name,
      values: s.scored,
      rulesData: demoRules,
      corrections: s.corrections,
    });
    out[s.id] = ev.grain_size;
  }
  return out;
}

export async function updateSamplesProject(payload) {
  const prj = state.projects.find((p) => p.id === payload.project_id);
  const grp = state.sampleGroups.find((g) => g.id === payload.sample_group_id);
  for (const id of payload.sample_ids || []) {
    const s = state.samples.find((item) => item.id === id);
    if (s) {
      if (payload.project_id !== undefined) {
        s.project_id = payload.project_id || null;
        s.project_name = prj?.name || null;
      }
      if (payload.sample_group_id !== undefined) {
        s.sample_group_id = payload.sample_group_id || null;
        s.sample_group_name = grp?.name || null;
      }
      s.updated_at = nowIso();
    }
  }
  notify();
  return { updated: (payload.sample_ids || []).length };
}

export async function deleteSample(sampleId) {
  state.samples = state.samples.filter((s) => s.id !== sampleId);
  notify();
  return { deleted: true };
}

export async function updateSample(sampleId, payload) {
  const s = state.samples.find((item) => item.id === sampleId);
  if (!s) throw new Error("Sample not found");
  if (payload.display_name) s.display_name = payload.display_name;
  s.updated_at = nowIso();
  notify();
  return serializeSample(s);
}

export async function setCorrection(sampleId, { parameter, value, note }) {
  const s = state.samples.find((item) => item.id === sampleId);
  if (!s) throw new Error("Sample not found");
  const now = nowIso();
  const corr = {
    sample_id: sampleId,
    parameter,
    value: Number(value),
    original_value: s.scored[parameter] ?? null,
    unit: pipelineData.units[parameter] || null,
    note: note || null,
    created_by: "demo-user-sanne",
    created_at: now,
    updated_at: now,
  };
  s.corrections[parameter] = corr;
  s.updated_at = now;
  notify();
  return deepClone(corr);
}

export async function removeCorrection(sampleId, parameter) {
  const s = state.samples.find((item) => item.id === sampleId);
  if (s && s.corrections) {
    delete s.corrections[parameter];
    s.updated_at = nowIso();
    notify();
  }
  return { deleted: true };
}

export async function runAnalysis(sampleIds) {
  const idSet = new Set(sampleIds || []);
  const selected = state.samples.filter((s) => idSet.has(s.id));
  const evaluated = selected.map((s) =>
    evaluateSample({
      sampleId: s.id,
      displayName: s.display_name,
      values: s.scored,
      rulesData: demoRules,
      normOverrides: state.savedNorms,
      corrections: s.corrections,
    }),
  );
  return {
    samples: evaluated,
    targets: [...demoRules.targets],
  };
}

export async function getAnalysisData(sampleIds) {
  const idSet = new Set(sampleIds || []);
  const selected = state.samples.filter((s) => idSet.has(s.id));
  const allParams = new Set();
  let rawCount = 0;
  let scoredCount = 0;

  const samplesOut = selected.map((s) => {
    const scoredList = [];
    const paramNames = new Set([
      ...Object.keys(s.scored || {}),
      ...Object.keys(s.corrections || {}),
    ]);
    for (const param of [...paramNames].sort()) {
      const corr = s.corrections?.[param] || null;
      const val = corr ? corr.value : s.scored?.[param];
      if (val == null) continue;
      allParams.add(param);
      scoredCount += 1;
      scoredList.push({
        sample_id: s.id,
        display_name: s.display_name,
        document_id: s.document_ids?.[0] || "doc-nh-wbo",
        document_title: s.document_titles?.[0] || "",
        parameter: param,
        value: val,
        unit: pipelineData.units[param] || "",
        updated_at: s.updated_at,
        provenance: s.provenance?.[param] || null,
        correction: corr ? deepClone(corr) : null,
      });
    }
    const rawList = (s.raw || []).map((r) => {
      rawCount += 1;
      return {
        sample_id: s.id,
        display_name: s.display_name,
        document_id: s.document_ids?.[0] || "doc-nh-wbo",
        document_title: s.document_titles?.[0] || "",
        parameter: r.parameter,
        value: r.value,
        unit: r.unit,
        created_at: s.created_at,
      };
    });
    return {
      sample_id: s.id,
      display_name: s.display_name,
      document_titles: [...(s.document_titles || [])],
      scored_parameters: scoredList,
      raw_parameters: rawList,
    };
  });

  return {
    samples: samplesOut,
    parameters: [...allParams].sort(),
    raw_count: rawCount,
    scored_count: scoredCount,
  };
}

export async function runAnalysisDistance(sampleIds, target) {
  const analysis = await runAnalysis(sampleIds);
  return computeDistanceAnalysis(analysis.samples, target);
}

// ── Saved What-If Norms ─────────────────────────────────────────────────────

export async function getSavedNorms() {
  return deepClone(state.savedNorms);
}

export async function saveNorms(overrides) {
  const now = nowIso();
  state.savedNorms = (overrides || []).map((ov) => {
    const rule = (demoRules.criteria[ov.target] || []).find((c) => c.parameter === ov.parameter);
    const defMin = rule && rule.min > 0 ? rule.min : null;
    const defMax = rule && rule.max < 999999 ? rule.max : null;
    return {
      target: ov.target,
      parameter: ov.parameter,
      unit: rule?.unit || null,
      min: ov.min ?? null,
      max: ov.max ?? null,
      default_min: defMin,
      default_max: defMax,
      saved_default_min: defMin,
      saved_default_max: defMax,
      default_changed: false,
      stale: false,
      updated_at: now,
    };
  });
  notify();
  return deepClone(state.savedNorms);
}

export async function downloadNormTemplateBlob() {
  const rows = ["Target,Parameter,Min,Max,Unit"];
  for (const target of demoRules.targets) {
    for (const c of demoRules.criteria[target] || []) {
      rows.push(`"${target}","${c.parameter}",${c.min > 0 ? c.min : ""},${c.max < 999999 ? c.max : ""},"${c.unit}"`);
    }
  }
  return new Blob([rows.join("\n")], { type: "text/csv;charset=utf-8" });
}

export async function uploadNormTemplate() {
  throw new Error("Excel upload is disabled in the static demo — edit norms directly in the interactive Norm Editor!");
}

// ── Pairing ─────────────────────────────────────────────────────────────────

export async function getProjectPairing(projectId) {
  const existing = state.pairingsByProject[projectId];
  return deepClone(
    existing || { pairings: [], conflicts: [], unpaired_wbo: [], unpaired_supplements: [] },
  );
}

export async function setPairChoice(projectId, { wbo, supplement, choice }) {
  const entry = state.pairingsByProject[projectId];
  if (!entry) return getProjectPairing(projectId);
  if (choice === "separate") {
    const idx = entry.pairings.findIndex(
      (p) => p.wbo.sample_id === wbo.sample_id && p.supplement.sample_id === supplement.sample_id,
    );
    if (idx >= 0) {
      const [removed] = entry.pairings.splice(idx, 1);
      entry.unpaired_wbo.push(removed.wbo);
      entry.unpaired_supplements.push(removed.supplement);
    }
  } else if (choice === "pair") {
    const wSide = entry.unpaired_wbo.find((x) => x.sample_id === wbo.sample_id) || {
      document_id: wbo.document_id,
      document_title: "WBO Report",
      sample_id: wbo.sample_id,
      name: wbo.sample_id,
    };
    const sSide = entry.unpaired_supplements.find((x) => x.sample_id === supplement.sample_id) || {
      document_id: supplement.document_id,
      document_title: "Supplement Report",
      sample_id: supplement.sample_id,
      name: supplement.sample_id,
    };
    entry.unpaired_wbo = entry.unpaired_wbo.filter((x) => x.sample_id !== wbo.sample_id);
    entry.unpaired_supplements = entry.unpaired_supplements.filter((x) => x.sample_id !== supplement.sample_id);
    entry.pairings.push({
      sample_id: `pair-${wbo.sample_id}`,
      name: `${wSide.name} (Manual Pair)`,
      manual: true,
      wbo: wSide,
      supplement: sSide,
    });
  }
  notify();
  return deepClone(entry);
}

// ── Admin Endpoints ─────────────────────────────────────────────────────────

export async function getAdminOverview() {
  return deepClone({
    companies: state.companies,
    accounts: state.accounts,
    documents: state.documents,
  });
}

export async function listPendingAccounts() {
  return deepClone(state.pendingAccounts);
}

export async function approvePendingAccount(accountId, companyId = "") {
  const pending = state.pendingAccounts.find((a) => a.id === accountId);
  if (pending) {
    state.pendingAccounts = state.pendingAccounts.filter((a) => a.id !== accountId);
    const targetCo = state.companies.find((c) => c.id === companyId);
    state.accounts.unshift({
      id: pending.id,
      username: pending.username,
      email: pending.email,
      display_name: pending.display_name,
      company_id: targetCo?.id || pending.company_id,
      company_name: targetCo?.name || pending.company_name,
      is_admin: false,
      status: "approved",
      org_role: targetCo ? "member" : "owner",
      company_kind: "organisation",
      created_at: pending.created_at,
      updated_at: nowIso(),
    });
    notify();
  }
  return { ok: true };
}

export async function rejectPendingAccount(accountId) {
  state.pendingAccounts = state.pendingAccounts.filter((a) => a.id !== accountId);
  notify();
  return { ok: true };
}

export async function listAdminUploadAlerts() {
  return deepClone(state.uploadAlerts);
}

export async function markAdminUploadAlertRead(documentId) {
  const alert = state.uploadAlerts.find((a) => a.document_id === documentId);
  if (alert) alert.is_read = true;
  notify();
  return { ok: true };
}

export async function markAllAdminUploadAlertsRead() {
  state.uploadAlerts.forEach((a) => {
    a.is_read = true;
  });
  notify();
  return { ok: true };
}

export async function listAdminActivity(limit = 100, eventType = null) {
  const rows = eventType
    ? state.activity.filter((a) => a.event_type === eventType)
    : state.activity;
  return deepClone(rows.slice(0, limit));
}

export async function getAdminEngagement() {
  return deepClone(state.engagement);
}

export async function listAdminAccountActivity(userId, limit = 200) {
  return deepClone(state.activity.filter((a) => a.user_id === userId).slice(0, limit));
}

export async function getAIHealth() {
  return deepClone(state.aiHealth);
}

export async function listAIChecks() {
  return deepClone(state.aiChecks);
}

export async function markAICheckReviewed(checkId) {
  const item = state.aiChecks.find((c) => c.id === checkId);
  if (item) {
    item.reviewed_by = "cbc.admin";
    item.reviewed_at = nowIso();
  }
  notify();
  return deepClone(item || { ok: true });
}

export async function startAISpotCheck() {
  const now = nowIso();
  const check = {
    id: nextId("ai-spot"),
    kind: "spot_check",
    document_id: "doc-nh-bw2",
    run_id: "run-nh-bw2",
    reasons: ["manual"],
    status: "ok",
    model: "gemini-2.5-flash",
    calls: 1,
    summary: {
      agreement_rate: 1.0,
      counts: { agree: 20, value_differs: 0, parser_missing: 0, ai_missing: 0, ai_only_unknown: 0 },
      examples: [],
      alias_suggestions: [],
    },
    narrative: "Simulated spot check complete: all 20 BemestingsWijzer rows verified against deterministic parser output.",
    error: null,
    reviewed_by: null,
    reviewed_at: null,
    created_at: now,
    finished_at: now,
    document_title: "BemestingsWijzer BW-02-S1 — Agro",
    original_name: "BW_NorthHarbor_BW02_Agro.pdf",
  };
  state.aiChecks.unshift(check);
  state.aiHealth.calls_last_24h += 1;
  notify();
  return deepClone(check);
}

export async function listMonitorDocumentRuns(documentId) {
  const alert = state.uploadAlerts.find((a) => a.document_id === documentId);
  const now = alert?.uploaded_at || nowIso();
  return [
    {
      id: alert?.run_id || `run-${documentId}`,
      job_id: alert?.job_id || `job-${documentId}`,
      document_id: documentId,
      user_id: "demo-user-sanne",
      status: "completed",
      parser_route: alert?.parser_route || "deterministic_success",
      matcher_route: alert?.matcher_route || "matcher_alias_only",
      summary: {},
      started_at: now,
      finished_at: now,
      duration_ms: alert?.run_duration_ms || 1200,
      created_at: now,
      updated_at: now,
      document_title: alert?.document_title || "Document",
      original_name: alert?.original_name || "report.pdf",
      file_size: alert?.file_size || 12000,
    },
  ];
}

export async function createCompanyAccount(payload) {
  const now = nowIso();
  const co = {
    id: nextId("demo-co"),
    name: payload.company_name,
    contact_name: payload.contact_name || null,
    contact_email: payload.contact_email || null,
    contact_phone: payload.contact_phone || null,
    address: payload.address || null,
    notes: payload.notes || null,
    logo_url: payload.logo_url || demoAsset("assets/demo/demo_pilot.svg"),
    primary_color: payload.primary_color || "#236b38",
    secondary_color: payload.secondary_color || "#174d2a",
    accent_color: payload.accent_color || "#ffb13d",
    created_at: now,
    updated_at: now,
    account_count: 1,
    document_count: 0,
    kind: "organisation",
  };
  state.companies.push(co);
  notify();
  return deepClone(co);
}

export async function updateCompany(companyId, payload) {
  const co = state.companies.find((c) => c.id === companyId);
  if (co) {
    Object.assign(co, {
      ...(payload.company_name ? { name: payload.company_name } : {}),
      ...(payload.contact_name !== undefined ? { contact_name: payload.contact_name } : {}),
      ...(payload.contact_email !== undefined ? { contact_email: payload.contact_email } : {}),
      ...(payload.notes !== undefined ? { notes: payload.notes } : {}),
      ...(payload.primary_color ? { primary_color: payload.primary_color } : {}),
      ...(payload.secondary_color ? { secondary_color: payload.secondary_color } : {}),
      ...(payload.accent_color ? { accent_color: payload.accent_color } : {}),
      updated_at: nowIso(),
    });
    notify();
  }
  return deepClone(co || { ok: true });
}

export async function deleteCompany(companyId) {
  state.companies = state.companies.filter((c) => c.id !== companyId);
  notify();
  return { deleted: true };
}

export async function createCompanyUser(companyId, payload) {
  const co = state.companies.find((c) => c.id === companyId);
  const now = nowIso();
  const acc = {
    id: nextId("demo-u"),
    username: payload.username,
    email: payload.email || `${payload.username}@demo.example`,
    display_name: payload.username,
    company_id: companyId,
    company_name: co?.name || null,
    is_admin: false,
    status: "approved",
    org_role: "member",
    created_at: now,
    updated_at: now,
  };
  state.accounts.push(acc);
  notify();
  return deepClone(acc);
}

export async function resetAccountPassword() { return { ok: true }; }
export async function changeAccountStatus(accountId, action) {
  const acc = state.accounts.find((a) => a.id === accountId);
  if (acc) {
    acc.status = action === "pause" ? "paused" : action === "remove" ? "removed" : "approved";
    notify();
  }
  return { ok: true };
}
export async function makeAccountOwner(accountId) {
  const acc = state.accounts.find((a) => a.id === accountId);
  if (acc) {
    acc.org_role = "owner";
    notify();
  }
  return { ok: true };
}
export async function deleteAccountPermanently(accountId) {
  state.accounts = state.accounts.filter((a) => a.id !== accountId);
  notify();
  return { deleted: true };
}
export async function getAdminSettings() { return deepClone(state.adminSettings); }
export async function updateAdminSettings(payload) {
  Object.assign(state.adminSettings, payload || {});
  notify();
  return deepClone(state.adminSettings);
}
export async function uploadCompanyLogo() {
  return { logo_url: demoAsset("assets/demo/demo_delta.svg") };
}
