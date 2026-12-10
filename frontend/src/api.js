import * as httpClient from "./apiClient";
import * as demoClient from "./demo/demoApi";

export const IS_DEMO_MODE = import.meta.env?.VITE_DEMO_MODE === "1";

export function setApiAccessToken(token) {
  httpClient.setApiAccessToken(token);
}

export function setApiActingUserId(userId) {
  httpClient.setApiActingUserId(userId);
  demoClient.setDemoActingUserId(userId);
}

export function listDocuments(...args) {
  return IS_DEMO_MODE ? demoClient.listDocuments(...args) : httpClient.listDocuments(...args);
}

export function listProjects(...args) {
  return IS_DEMO_MODE ? demoClient.listProjects(...args) : httpClient.listProjects(...args);
}

export function createProject(...args) {
  return IS_DEMO_MODE ? demoClient.createProject(...args) : httpClient.createProject(...args);
}

export function createLooseProject(...args) {
  return IS_DEMO_MODE ? demoClient.createLooseProject(...args) : httpClient.createLooseProject(...args);
}

export function deleteProject(...args) {
  return IS_DEMO_MODE ? demoClient.deleteProject(...args) : httpClient.deleteProject(...args);
}

export function listProjectSampleGroups(...args) {
  return IS_DEMO_MODE ? demoClient.listProjectSampleGroups(...args) : httpClient.listProjectSampleGroups(...args);
}

export function createProjectSampleGroup(...args) {
  return IS_DEMO_MODE ? demoClient.createProjectSampleGroup(...args) : httpClient.createProjectSampleGroup(...args);
}

export function deleteProjectSampleGroup(...args) {
  return IS_DEMO_MODE ? demoClient.deleteProjectSampleGroup(...args) : httpClient.deleteProjectSampleGroup(...args);
}

export function loginLocalAccount(...args) {
  return IS_DEMO_MODE ? demoClient.loginLocalAccount(...args) : httpClient.loginLocalAccount(...args);
}

export function pingSession(...args) {
  return IS_DEMO_MODE ? demoClient.pingSession(...args) : httpClient.pingSession(...args);
}

export function getInvite(...args) {
  return IS_DEMO_MODE ? demoClient.getInvite(...args) : httpClient.getInvite(...args);
}

export function registerAccount(...args) {
  return IS_DEMO_MODE ? demoClient.registerAccount(...args) : httpClient.registerAccount(...args);
}

export function verifyEmail(...args) {
  return IS_DEMO_MODE ? demoClient.verifyEmail(...args) : httpClient.verifyEmail(...args);
}

export function resendVerification(...args) {
  return IS_DEMO_MODE ? demoClient.resendVerification(...args) : httpClient.resendVerification(...args);
}

export function requestPasswordReset(...args) {
  return IS_DEMO_MODE ? demoClient.requestPasswordReset(...args) : httpClient.requestPasswordReset(...args);
}

export function resetPassword(...args) {
  return IS_DEMO_MODE ? demoClient.resetPassword(...args) : httpClient.resetPassword(...args);
}

export function getOrganisation(...args) {
  return IS_DEMO_MODE ? demoClient.getOrganisation(...args) : httpClient.getOrganisation(...args);
}

export function updateOrganisation(...args) {
  return IS_DEMO_MODE ? demoClient.updateOrganisation(...args) : httpClient.updateOrganisation(...args);
}

export function uploadOrganisationLogo(...args) {
  return IS_DEMO_MODE ? demoClient.uploadOrganisationLogo(...args) : httpClient.uploadOrganisationLogo(...args);
}

export function createOrganisationInvite(...args) {
  return IS_DEMO_MODE ? demoClient.createOrganisationInvite(...args) : httpClient.createOrganisationInvite(...args);
}

export function cancelOrganisationInvite(...args) {
  return IS_DEMO_MODE ? demoClient.cancelOrganisationInvite(...args) : httpClient.cancelOrganisationInvite(...args);
}

export function removeOrganisationMember(...args) {
  return IS_DEMO_MODE ? demoClient.removeOrganisationMember(...args) : httpClient.removeOrganisationMember(...args);
}

export function getMyAgreements(...args) {
  return IS_DEMO_MODE ? demoClient.getMyAgreements(...args) : httpClient.getMyAgreements(...args);
}

export function setContactConsent(...args) {
  return IS_DEMO_MODE ? demoClient.setContactConsent(...args) : httpClient.setContactConsent(...args);
}

export function listPendingAccounts(...args) {
  return IS_DEMO_MODE ? demoClient.listPendingAccounts(...args) : httpClient.listPendingAccounts(...args);
}

export function approvePendingAccount(...args) {
  return IS_DEMO_MODE ? demoClient.approvePendingAccount(...args) : httpClient.approvePendingAccount(...args);
}

export function rejectPendingAccount(...args) {
  return IS_DEMO_MODE ? demoClient.rejectPendingAccount(...args) : httpClient.rejectPendingAccount(...args);
}

export function getAccountTheme(...args) {
  return IS_DEMO_MODE ? demoClient.getAccountTheme(...args) : httpClient.getAccountTheme(...args);
}

export function getAdminOverview(...args) {
  return IS_DEMO_MODE ? demoClient.getAdminOverview(...args) : httpClient.getAdminOverview(...args);
}

export function listAdminUploadAlerts(...args) {
  return IS_DEMO_MODE ? demoClient.listAdminUploadAlerts(...args) : httpClient.listAdminUploadAlerts(...args);
}

export function markAdminUploadAlertRead(...args) {
  return IS_DEMO_MODE ? demoClient.markAdminUploadAlertRead(...args) : httpClient.markAdminUploadAlertRead(...args);
}

export function markAllAdminUploadAlertsRead(...args) {
  return IS_DEMO_MODE ? demoClient.markAllAdminUploadAlertsRead(...args) : httpClient.markAllAdminUploadAlertsRead(...args);
}

export function listAdminActivity(...args) {
  return IS_DEMO_MODE ? demoClient.listAdminActivity(...args) : httpClient.listAdminActivity(...args);
}

export function getAdminEngagement(...args) {
  return IS_DEMO_MODE ? demoClient.getAdminEngagement(...args) : httpClient.getAdminEngagement(...args);
}

export function listAdminAccountActivity(...args) {
  return IS_DEMO_MODE ? demoClient.listAdminAccountActivity(...args) : httpClient.listAdminAccountActivity(...args);
}

export function logClientActivity(...args) {
  return IS_DEMO_MODE ? demoClient.logClientActivity(...args) : httpClient.logClientActivity(...args);
}

export function getAIHealth(...args) {
  return IS_DEMO_MODE ? demoClient.getAIHealth(...args) : httpClient.getAIHealth(...args);
}

export function listAIChecks(...args) {
  return IS_DEMO_MODE ? demoClient.listAIChecks(...args) : httpClient.listAIChecks(...args);
}

export function markAICheckReviewed(...args) {
  return IS_DEMO_MODE ? demoClient.markAICheckReviewed(...args) : httpClient.markAICheckReviewed(...args);
}

export function startAISpotCheck(...args) {
  return IS_DEMO_MODE ? demoClient.startAISpotCheck(...args) : httpClient.startAISpotCheck(...args);
}

export function listMonitorDocumentRuns(...args) {
  return IS_DEMO_MODE ? demoClient.listMonitorDocumentRuns(...args) : httpClient.listMonitorDocumentRuns(...args);
}

export function createCompanyAccount(...args) {
  return IS_DEMO_MODE ? demoClient.createCompanyAccount(...args) : httpClient.createCompanyAccount(...args);
}

export function updateCompany(...args) {
  return IS_DEMO_MODE ? demoClient.updateCompany(...args) : httpClient.updateCompany(...args);
}

export function deleteCompany(...args) {
  return IS_DEMO_MODE ? demoClient.deleteCompany(...args) : httpClient.deleteCompany(...args);
}

export function createCompanyUser(...args) {
  return IS_DEMO_MODE ? demoClient.createCompanyUser(...args) : httpClient.createCompanyUser(...args);
}

export function resetAccountPassword(...args) {
  return IS_DEMO_MODE ? demoClient.resetAccountPassword(...args) : httpClient.resetAccountPassword(...args);
}

export function changeAccountStatus(...args) {
  return IS_DEMO_MODE ? demoClient.changeAccountStatus(...args) : httpClient.changeAccountStatus(...args);
}

export function makeAccountOwner(...args) {
  return IS_DEMO_MODE ? demoClient.makeAccountOwner(...args) : httpClient.makeAccountOwner(...args);
}

export function deleteAccountPermanently(...args) {
  return IS_DEMO_MODE ? demoClient.deleteAccountPermanently(...args) : httpClient.deleteAccountPermanently(...args);
}

export function getAdminSettings(...args) {
  return IS_DEMO_MODE ? demoClient.getAdminSettings(...args) : httpClient.getAdminSettings(...args);
}

export function updateAdminSettings(...args) {
  return IS_DEMO_MODE ? demoClient.updateAdminSettings(...args) : httpClient.updateAdminSettings(...args);
}

export function uploadCompanyLogo(...args) {
  return IS_DEMO_MODE ? demoClient.uploadCompanyLogo(...args) : httpClient.uploadCompanyLogo(...args);
}

export function getDocumentFileBlob(...args) {
  return IS_DEMO_MODE ? demoClient.getDocumentFileBlob(...args) : httpClient.getDocumentFileBlob(...args);
}

export function deleteDocument(...args) {
  return IS_DEMO_MODE ? demoClient.deleteDocument(...args) : httpClient.deleteDocument(...args);
}

export function uploadDocument(...args) {
  return IS_DEMO_MODE ? demoClient.uploadDocument(...args) : httpClient.uploadDocument(...args);
}

export function downloadTemplateBlob(...args) {
  return IS_DEMO_MODE ? demoClient.downloadTemplateBlob(...args) : httpClient.downloadTemplateBlob(...args);
}

export function listTemplateFields(...args) {
  return IS_DEMO_MODE ? demoClient.listTemplateFields(...args) : httpClient.listTemplateFields(...args);
}

export function uploadTemplate(...args) {
  return IS_DEMO_MODE ? demoClient.uploadTemplate(...args) : httpClient.uploadTemplate(...args);
}

export function createManualEntry(...args) {
  return IS_DEMO_MODE ? demoClient.createManualEntry(...args) : httpClient.createManualEntry(...args);
}

export function updateDocument(...args) {
  return IS_DEMO_MODE ? demoClient.updateDocument(...args) : httpClient.updateDocument(...args);
}

export function updateDocumentsProject(...args) {
  return IS_DEMO_MODE ? demoClient.updateDocumentsProject(...args) : httpClient.updateDocumentsProject(...args);
}

export function listDocumentPages(...args) {
  return IS_DEMO_MODE ? demoClient.listDocumentPages(...args) : httpClient.listDocumentPages(...args);
}

export function listDocumentSamples(...args) {
  return IS_DEMO_MODE ? demoClient.listDocumentSamples(...args) : httpClient.listDocumentSamples(...args);
}

export function processDocument(...args) {
  return IS_DEMO_MODE ? demoClient.processDocument(...args) : httpClient.processDocument(...args);
}

export function getJob(...args) {
  return IS_DEMO_MODE ? demoClient.getJob(...args) : httpClient.getJob(...args);
}

export function listJobs(...args) {
  return IS_DEMO_MODE ? demoClient.listJobs(...args) : httpClient.listJobs(...args);
}

export function listSamples(...args) {
  return IS_DEMO_MODE ? demoClient.listSamples(...args) : httpClient.listSamples(...args);
}

export function getSamplesGrainSize(...args) {
  return IS_DEMO_MODE ? demoClient.getSamplesGrainSize(...args) : httpClient.getSamplesGrainSize(...args);
}

export function updateSamplesProject(...args) {
  return IS_DEMO_MODE ? demoClient.updateSamplesProject(...args) : httpClient.updateSamplesProject(...args);
}

export function deleteSample(...args) {
  return IS_DEMO_MODE ? demoClient.deleteSample(...args) : httpClient.deleteSample(...args);
}

export function setCorrection(...args) {
  return IS_DEMO_MODE ? demoClient.setCorrection(...args) : httpClient.setCorrection(...args);
}

export function removeCorrection(...args) {
  return IS_DEMO_MODE ? demoClient.removeCorrection(...args) : httpClient.removeCorrection(...args);
}

export function updateSample(...args) {
  return IS_DEMO_MODE ? demoClient.updateSample(...args) : httpClient.updateSample(...args);
}

export function runAnalysis(...args) {
  return IS_DEMO_MODE ? demoClient.runAnalysis(...args) : httpClient.runAnalysis(...args);
}

export function getSavedNorms(...args) {
  return IS_DEMO_MODE ? demoClient.getSavedNorms(...args) : httpClient.getSavedNorms(...args);
}

export function downloadNormTemplateBlob(...args) {
  return IS_DEMO_MODE ? demoClient.downloadNormTemplateBlob(...args) : httpClient.downloadNormTemplateBlob(...args);
}

export function uploadNormTemplate(...args) {
  return IS_DEMO_MODE ? demoClient.uploadNormTemplate(...args) : httpClient.uploadNormTemplate(...args);
}

export function saveNorms(...args) {
  return IS_DEMO_MODE ? demoClient.saveNorms(...args) : httpClient.saveNorms(...args);
}

export function getAnalysisData(...args) {
  return IS_DEMO_MODE ? demoClient.getAnalysisData(...args) : httpClient.getAnalysisData(...args);
}

export function runAnalysisDistance(...args) {
  return IS_DEMO_MODE ? demoClient.runAnalysisDistance(...args) : httpClient.runAnalysisDistance(...args);
}

export function getProjectPairing(...args) {
  return IS_DEMO_MODE ? demoClient.getProjectPairing(...args) : httpClient.getProjectPairing(...args);
}

export function setPairChoice(...args) {
  return IS_DEMO_MODE ? demoClient.setPairChoice(...args) : httpClient.setPairChoice(...args);
}
