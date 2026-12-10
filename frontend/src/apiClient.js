const API_BASE = import.meta.env.VITE_API_BASE_URL || "";
const USER_ID = import.meta.env.VITE_CBC_USER_ID || "localadmin";
let accessToken = null;
let actingUserId = null;

export function setApiAccessToken(token) {
  accessToken = token || null;
}

export function setApiActingUserId(userId) {
  actingUserId = userId || null;
}

function toAbsoluteApiUrl(value) {
  if (!value || !value.startsWith("/")) {
    return value;
  }
  return `${API_BASE}${value}`;
}

async function request(path, options = {}) {
  const response = await authenticatedFetch(path, options);

  if (!response.ok) {
    throw new Error(await responseError(response));
  }

  if (response.status === 204) {
    return null;
  }

  return response.json();
}

async function requestBlob(path, options = {}) {
  const response = await authenticatedFetch(path, options);

  if (!response.ok) {
    throw new Error(await responseError(response));
  }

  return response.blob();
}

function authHeaders() {
  return {
    ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : { "X-User-Id": USER_ID }),
    ...(actingUserId ? { "X-Act-As-User-Id": actingUserId } : {}),
  };
}

async function authenticatedFetch(path, options = {}) {
  return fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      ...authHeaders(),
      ...(options.headers || {}),
    },
  });
}

async function responseError(response) {
  let detail = response.statusText;
  try {
    const body = await response.json();
    detail = body.detail || detail;
  } catch {
    // Keep the original status text.
  }
  return detail;
}

export function listDocuments() {
  return request("/api/documents");
}

export function listProjects() {
  return request("/api/projects");
}

export function createProject(payload) {
  return request("/api/projects", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

// A project of its own for an upload done "without a project".
export function createLooseProject() {
  return request("/api/projects/loose", { method: "POST" });
}

export function deleteProject(projectId) {
  return request(`/api/projects/${encodeURIComponent(projectId)}`, {
    method: "DELETE",
  });
}

export function listProjectSampleGroups() {
  return request("/api/projects/sample-groups");
}

export function createProjectSampleGroup(payload) {
  return request("/api/projects/sample-groups", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export function deleteProjectSampleGroup(sampleGroupId) {
  return request(`/api/projects/sample-groups/${encodeURIComponent(sampleGroupId)}`, {
    method: "DELETE",
  });
}

function jsonRequest(path, method, payload) {
  return request(path, {
    method,
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

// acceptDataAgreement/acceptContact are sent on a second attempt, after the
// backend answered that the current data agreement still has to be accepted.
export function loginLocalAccount({ email, password, acceptDataAgreement, acceptContact }) {
  return jsonRequest("/api/auth/local/login", "POST", {
    username: email,
    email,
    password,
    ...(acceptDataAgreement === undefined ? {} : { accept_data_agreement: acceptDataAgreement }),
    ...(acceptContact === undefined ? {} : { accept_contact: acceptContact }),
  });
}

export function pingSession() {
  return request("/api/auth/session-ping", { method: "POST" });
}

export function getInvite(token) {
  return request(`/api/auth/invites/${encodeURIComponent(token)}`).then((invite) => ({
    ...invite,
    company_logo_url: toAbsoluteApiUrl(invite.company_logo_url),
  }));
}

export function registerAccount(payload) {
  return jsonRequest("/api/auth/register", "POST", payload);
}

export function verifyEmail(token) {
  return jsonRequest("/api/auth/verify-email", "POST", { token });
}

export function resendVerification(email) {
  return jsonRequest("/api/auth/resend-verification", "POST", { email });
}

export function requestPasswordReset(email) {
  return jsonRequest("/api/auth/forgot-password", "POST", { email });
}

export function resetPassword(token, password) {
  return jsonRequest("/api/auth/reset-password", "POST", { token, password });
}

function withOrganisationUrls(organisation) {
  return { ...organisation, logo_url: toAbsoluteApiUrl(organisation.logo_url) };
}

export function getOrganisation() {
  return request("/api/organisation").then(withOrganisationUrls);
}

export function updateOrganisation(payload) {
  return jsonRequest("/api/organisation", "PATCH", payload).then(withOrganisationUrls);
}

export function uploadOrganisationLogo(file) {
  const form = new FormData();
  form.append("file", file);
  return request("/api/organisation/logo", { method: "POST", body: form }).then(withOrganisationUrls);
}

export function createOrganisationInvite() {
  return request("/api/organisation/invites", { method: "POST" });
}

export function cancelOrganisationInvite(inviteId) {
  return request(`/api/organisation/invites/${encodeURIComponent(inviteId)}`, { method: "DELETE" });
}

export function removeOrganisationMember(memberId) {
  return request(`/api/organisation/members/${encodeURIComponent(memberId)}`, { method: "DELETE" });
}

export function getMyAgreements() {
  return request("/api/account/agreements");
}

export function setContactConsent(contact) {
  return jsonRequest("/api/account/agreements/contact", "PUT", { contact });
}

export function listPendingAccounts() {
  return request("/api/admin/pending-accounts");
}

// companyId: an existing organisation to add the account to instead of the
// one it created at sign-up; omit to approve it where it is.
export function approvePendingAccount(accountId, companyId = "") {
  return request(`/api/admin/pending-accounts/${encodeURIComponent(accountId)}/approve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(companyId ? { company_id: companyId } : {}),
  });
}

export function rejectPendingAccount(accountId) {
  return request(`/api/admin/pending-accounts/${encodeURIComponent(accountId)}/reject`, {
    method: "POST",
  });
}

export function getAccountTheme() {
  return request("/api/account/theme").then((theme) => ({
    ...theme,
    logo_url: toAbsoluteApiUrl(theme.logo_url),
  }));
}

export function getAdminOverview() {
  return request("/api/admin/overview").then((overview) => ({
    ...overview,
    companies: (overview.companies || []).map((company) => ({
      ...company,
      logo_url: toAbsoluteApiUrl(company.logo_url),
    })),
  }));
}

export function listAdminUploadAlerts(limit = 60) {
  return request(`/api/admin/upload-alerts?limit=${encodeURIComponent(limit)}`).then((alerts) =>
    (alerts || []).map((alert) => ({
      ...alert,
      company_logo_url: toAbsoluteApiUrl(alert.company_logo_url),
    })),
  );
}

export function markAdminUploadAlertRead(documentId) {
  return request(`/api/admin/upload-alerts/${encodeURIComponent(documentId)}/read`, {
    method: "POST",
  });
}

export function markAllAdminUploadAlertsRead() {
  return request("/api/admin/upload-alerts/read-all", { method: "POST" });
}

export function listAdminActivity(limit = 100, eventType = null) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (eventType) {
    params.set("event_type", eventType);
  }
  return request(`/api/admin/activity?${params.toString()}`);
}

export function getAdminEngagement(days = 30) {
  return request(`/api/admin/engagement?days=${encodeURIComponent(days)}`);
}

export function listAdminAccountActivity(userId, limit = 200) {
  return request(
    `/api/admin/activity/accounts/${encodeURIComponent(userId)}?limit=${encodeURIComponent(limit)}`,
  );
}

// Report generation happens only in the browser, so it is logged from here.
// Fire and forget: a failed log must never get in the way of the report.
export function logClientActivity(eventType, { sampleCount } = {}) {
  return request("/api/account/activity", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ event_type: eventType, sample_count: sampleCount ?? null }),
  }).catch(() => {});
}

// AI checks: Gemini's advice for the admin. Nothing here changes a value.
export function getAIHealth(refresh = false) {
  return request(`/api/admin/ai/health${refresh ? "?refresh=true" : ""}`);
}

export function listAIChecks(limit = 50) {
  return request(`/api/admin/ai/checks?limit=${encodeURIComponent(limit)}`);
}

export function markAICheckReviewed(checkId) {
  return request(`/api/admin/ai/checks/${encodeURIComponent(checkId)}/reviewed`, { method: "POST" });
}

export function startAISpotCheck() {
  return request("/api/admin/ai/spot-check", { method: "POST" });
}

export function listMonitorDocumentRuns(documentId, limit = 40) {
  return request(
    `/api/admin/monitor/documents/${encodeURIComponent(documentId)}/runs?limit=${encodeURIComponent(limit)}`,
  );
}

export function createCompanyAccount(payload) {
  return request("/api/admin/company-accounts", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export function updateCompany(companyId, payload) {
  return request(`/api/admin/companies/${companyId}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export function deleteCompany(companyId) {
  return request(`/api/admin/companies/${companyId}`, {
    method: "DELETE",
  });
}

export function createCompanyUser(companyId, payload) {
  return request(`/api/admin/companies/${companyId}/users`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export function resetAccountPassword(accountId, password) {
  return request(`/api/admin/accounts/${accountId}/password`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ password }),
  });
}

// action: "pause", "remove" or "restore".
export function changeAccountStatus(accountId, action) {
  return request(`/api/admin/accounts/${encodeURIComponent(accountId)}/${action}`, { method: "POST" });
}

export function makeAccountOwner(accountId) {
  return request(`/api/admin/accounts/${encodeURIComponent(accountId)}/owner`, { method: "PATCH" });
}

export function deleteAccountPermanently(accountId, confirmEmail) {
  return jsonRequest(`/api/admin/accounts/${encodeURIComponent(accountId)}`, "DELETE", {
    confirm_email: confirmEmail,
  });
}

export function getAdminSettings() {
  return request("/api/admin/settings");
}

export function updateAdminSettings(payload) {
  return jsonRequest("/api/admin/settings", "PUT", payload);
}

export async function uploadCompanyLogo(file) {
  const form = new FormData();
  form.append("file", file);
  const result = await request("/api/admin/logos", {
    method: "POST",
    body: form,
  });
  return result;
}

export function getDocumentFileBlob(documentId) {
  return requestBlob(`/api/documents/${documentId}/file`);
}

export function deleteDocument(documentId) {
  return request(`/api/documents/${documentId}`, {
    method: "DELETE",
  });
}

// XMLHttpRequest rather than fetch: fetch cannot report upload progress, and
// a report can be over 100 MB. onProgress gets the fraction sent (0-1).
export function uploadDocument({ file, title, onProgress }) {
  const form = new FormData();
  form.append("file", file);
  form.append("title", String(title || "").trim());
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/api/documents`);
    for (const [name, value] of Object.entries(authHeaders())) {
      xhr.setRequestHeader(name, value);
    }
    xhr.upload.onprogress = (event) => {
      if (onProgress && event.lengthComputable) onProgress(event.loaded / event.total);
    };
    xhr.onload = () => {
      let body = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        // Not JSON; the status text is reported below.
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(body);
      } else {
        reject(new Error(body?.detail || xhr.statusText || `HTTP ${xhr.status}`));
      }
    };
    xhr.onerror = () => reject(new Error("Netwerkfout tijdens het uploaden."));
    xhr.send(form);
  });
}

// Hand-entered values (pipeline/manual_input.py): the template, its rows for
// the entry form, and the two ways in. Both return the document with its job,
// or {nameClashes} when a sample name is already used in the project and the
// user has to choose (name_choices) before anything is stored.
async function requestWithNameClash(path, options) {
  const response = await authenticatedFetch(path, options);
  if (response.status === 409) {
    const body = await response.json().catch(() => null);
    if (body?.detail?.code === "name_clash") {
      return { nameClashes: body.detail.clashes };
    }
    throw new Error(body?.detail || response.statusText);
  }
  if (!response.ok) {
    throw new Error(await responseError(response));
  }
  return response.json();
}

export function downloadTemplateBlob() {
  return requestBlob("/api/documents/template");
}

export function listTemplateFields() {
  return request("/api/documents/template/fields");
}

export function uploadTemplate({ file, title, projectId, nameChoices = null }) {
  const form = new FormData();
  form.append("file", file);
  form.append("title", String(title || "").trim());
  if (projectId) {
    form.append("project_id", projectId);
  }
  if (nameChoices) {
    form.append("name_choices", JSON.stringify(nameChoices));
  }
  return requestWithNameClash("/api/documents/template", {
    method: "POST",
    body: form,
  });
}

export function createManualEntry(payload) {
  return requestWithNameClash("/api/documents/manual", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export function updateDocument(documentId, payload) {
  return request(`/api/documents/${documentId}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export function updateDocumentsProject(payload) {
  return request("/api/documents/projects", {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export function listDocumentPages(documentId) {
  return request(`/api/documents/${documentId}/pages`);
}

export function listDocumentSamples(documentId) {
  return request(`/api/documents/${documentId}/samples`);
}

export function processDocument(documentId, options = null) {
  return request(`/api/documents/${documentId}/process`, {
    method: "POST",
    ...(options
      ? {
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify(options),
        }
      : {}),
  });
}

export function getJob(jobId) {
  return request(`/api/jobs/${jobId}`);
}

export function listJobs(jobIds) {
  return request(`/api/jobs?ids=${jobIds.map(encodeURIComponent).join(",")}`);
}

export function listSamples() {
  return request("/api/samples");
}

// {sample_id: {complete, found}}: whether each listed sample has a complete
// grain-size distribution, for the warning in the sample picker.
export function getSamplesGrainSize() {
  return request("/api/samples/grain-size");
}

export function updateSamplesProject(payload) {
  return request("/api/samples/projects", {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export function deleteSample(sampleId) {
  return request(`/api/samples/${encodeURIComponent(sampleId)}`, {
    method: "DELETE",
  });
}

// Correct (or add) one canonical value; the sample is scored again and the
// correction keeps applying on later reprocessing until it is removed.
export function setCorrection(sampleId, { parameter, value, note }) {
  return request(`/api/samples/${encodeURIComponent(sampleId)}/corrections`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ parameter, value, note }),
  });
}

export function removeCorrection(sampleId, parameter) {
  return request(
    `/api/samples/${encodeURIComponent(sampleId)}/corrections?parameter=${encodeURIComponent(parameter)}`,
    { method: "DELETE" },
  );
}

export function updateSample(sampleId, payload) {
  return request(`/api/samples/${encodeURIComponent(sampleId)}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

// The account's saved norms (/api/norms) apply to every analysis server-side.
export function runAnalysis(sampleIds) {
  return request("/api/analysis", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ sample_ids: sampleIds }),
  });
}

export function getSavedNorms() {
  return request("/api/norms");
}

// The own-norms Excel template, with the account's saved norms filled in.
export function downloadNormTemplateBlob() {
  return requestBlob("/api/norms/template");
}

// Replaces the account's own norms with those in a filled-in template; the
// file may have any name. Returns the saved norms, like saveNorms.
export function uploadNormTemplate(file) {
  const form = new FormData();
  form.append("file", file);
  return request("/api/norms/template", { method: "POST", body: form });
}

// Replaces all of the account's changed norms; [] resets to the defaults.
export function saveNorms(overrides) {
  return request("/api/norms", {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ overrides }),
  });
}

export function getAnalysisData(sampleIds) {
  return request("/api/analysis/data", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ sample_ids: sampleIds }),
  });
}

export function runAnalysisDistance(sampleIds, target) {
  return request("/api/analysis/closest", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ sample_ids: sampleIds, target }),
  });
}

export function getProjectPairing(projectId) {
  return request(`/api/merge/projects/${encodeURIComponent(projectId)}`);
}

// choice: "pair", "separate" (keep apart) or "auto" (leave it to the matching).
export function setPairChoice(projectId, { wbo, supplement, choice }) {
  return request(`/api/merge/projects/${encodeURIComponent(projectId)}/choices`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ wbo, supplement, choice }),
  });
}
