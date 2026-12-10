import React, { useEffect, useState } from "react";
import { Icon } from "./components";
import { getAIHealth, listAIChecks, markAICheckReviewed, startAISpotCheck } from "./api";
import { translateApiError } from "./i18n";
import { formatDateTime } from "./utils";

// Gemini only checks: everything on this tab is advice for the admin and is
// never used in a result. A finding is fixed through data/rules/, a value
// correction or a parser, so every change stays explainable to a client.

const STATUS_PILL = {
  ok: "",
  flagged: "status-running",
  running: "status-running",
  skipped_budget: "status-running",
  error: "status-failed",
};

const COUNT_KEYS = ["agree", "value_differs", "parser_missing", "ai_missing", "ai_only_unknown"];

function StatusPill({ status, t }) {
  return (
    <span className={`status-pill ${STATUS_PILL[status] ?? ""}`}>{t(`admin.aiChecks.status.${status}`)}</span>
  );
}

function CheckDetail({ check, language, t, onReviewed }) {
  const summary = check.summary || {};
  const counts = summary.counts;
  const examples = summary.examples || [];
  const suggestions = summary.alias_suggestions || [];
  const health = summary.health;
  const stats = summary.stats;

  return (
    <div className="ai-check-detail">
      <div className="file-panel-heading">
        <div>
          <span className="eyebrow">{t(`admin.aiChecks.kind.${check.kind}`)}</span>
          <h3>{check.document_title || check.original_name || formatDateTime(check.created_at, language)}</h3>
        </div>
        <div className="file-panel-actions">
          {check.reviewed_at ? (
            <span>{t("admin.aiChecks.reviewedBy", { name: check.reviewed_by, date: formatDateTime(check.reviewed_at, language) })}</span>
          ) : (
            <button className="secondary-action inline" type="button" onClick={() => onReviewed(check.id)}>
              {t("admin.aiChecks.markReviewed")}
            </button>
          )}
        </div>
      </div>

      {check.error && <p className="ai-check-error">{check.error}</p>}
      {check.narrative && <p className="ai-check-narrative">{check.narrative}</p>}

      {health && (
        <p>
          {t("admin.aiChecks.reachable")}: {health.reachable ? t("common.yes") : t("common.no")}
          {health.models_missing?.length > 0 && ` · ${t("admin.aiChecks.modelsMissing")}: ${health.models_missing.join(", ")}`}
        </p>
      )}
      {stats && (
        <details>
          <summary>{t("admin.aiChecks.stats")}</summary>
          <pre className="ai-check-pre">{JSON.stringify(stats, null, 2)}</pre>
        </details>
      )}

      {counts && (
        <div className="ai-check-counts">
          {COUNT_KEYS.map((key) => (
            <div key={key} className={`ai-check-count ai-count-${key}`}>
              <strong>{counts[key] ?? 0}</strong>
              <small>{t(`admin.aiChecks.count.${key}`)}</small>
            </div>
          ))}
        </div>
      )}

      {examples.length > 0 && (
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("admin.aiChecks.col.kind")}</th>
                <th>{t("admin.aiChecks.col.sample")}</th>
                <th>{t("admin.aiChecks.col.parameter")}</th>
                <th>{t("admin.aiChecks.col.parser")}</th>
                <th>{t("admin.aiChecks.col.ai")}</th>
                <th>{t("admin.aiChecks.col.unit")}</th>
                <th>{t("admin.aiChecks.col.page")}</th>
              </tr>
            </thead>
            <tbody>
              {examples.map((row, index) => (
                <tr key={index} className={`ai-example-${row.kind}`}>
                  <td>{t(`admin.aiChecks.count.${row.kind}`)}</td>
                  <td>{row.sample_id}</td>
                  <td>{row.parameter}{row.canonical && row.canonical !== row.parameter ? ` → ${row.canonical}` : ""}</td>
                  <td>{row.parser_value ?? "-"}</td>
                  <td>{row.ai_value ?? "-"}</td>
                  <td>{row.unit}</td>
                  <td>{row.page ?? "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {suggestions.length > 0 && (
        <>
          <h4>{t("admin.aiChecks.suggestions")}</h4>
          <p className="ai-check-hint">{t("admin.aiChecks.suggestionsHint")}</p>
          <pre className="ai-check-pre">
            {suggestions
              .map((s) => `${s.extracted} → ${s.canonical ?? "(geen / none)"}  [${s.confidence}]  ${s.reason}`)
              .join("\n")}
          </pre>
        </>
      )}
      {summary.unknown_names?.length > 0 && suggestions.length === 0 && (
        <p className="ai-check-hint">
          {t("admin.aiChecks.unknownNames")}: {summary.unknown_names.join(", ")}
        </p>
      )}
    </div>
  );
}

function AdminAIChecks({ language, t }) {
  const [health, setHealth] = useState(null);
  const [checks, setChecks] = useState([]);
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function load(refreshHealth = false) {
    setLoading(true);
    setError("");
    try {
      const [nextHealth, nextChecks] = await Promise.all([getAIHealth(refreshHealth), listAIChecks(80)]);
      setHealth(nextHealth);
      setChecks(nextChecks || []);
    } catch (err) {
      setError(translateApiError(err.message, t));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function handleSpotCheck() {
    setMessage("");
    try {
      await startAISpotCheck();
      setMessage(t("admin.aiChecks.spotCheckStarted"));
    } catch (err) {
      setError(translateApiError(err.message, t));
    }
  }

  async function handleReviewed(checkId) {
    try {
      const updated = await markAICheckReviewed(checkId);
      setChecks((current) => current.map((check) => (check.id === checkId ? updated : check)));
    } catch (err) {
      setError(translateApiError(err.message, t));
    }
  }

  const latestReport = checks.find((check) => check.kind === "daily_report" && check.status !== "running");
  const selected = checks.find((check) => check.id === selectedId) || null;
  const openFlags = checks.filter((check) => check.status === "flagged" && !check.reviewed_at).length;

  return (
    <div className="panel admin-alert-panel ai-checks-panel">
      <div className="file-panel-heading">
        <div>
          <span className="eyebrow">{t("admin.aiChecks.tab")}</span>
          <h2>{t("admin.aiChecks.title")}</h2>
        </div>
        <div className="file-panel-actions">
          <span>{t("admin.aiChecks.openFlags", { count: openFlags })}</span>
          <button className="secondary-action inline" type="button" onClick={handleSpotCheck}>
            {t("admin.aiChecks.runNow")}
          </button>
          <button className="secondary-action inline" type="button" onClick={() => load(true)}>
            <Icon name="refresh" />
            {loading ? t("common.loading") : t("admin.refresh")}
          </button>
        </div>
      </div>

      <p className="ai-check-hint">{t("admin.aiChecks.adviceOnly")}</p>
      {message && <p className="success-text">{message}</p>}
      {error && <p className="error-text">{error}</p>}

      {health && (
        <div className="ai-check-health">
          <div>
            <small>{t("admin.aiChecks.key")}</small>
            <strong>{health.key_present ? t("common.yes") : t("common.no")}</strong>
          </div>
          <div>
            <small>{t("admin.aiChecks.reachable")}</small>
            <strong className={health.reachable ? "" : "ai-bad"}>
              {health.reachable ? t("common.yes") : t("common.no")}
            </strong>
          </div>
          <div>
            <small>{t("admin.aiChecks.modelsMissing")}</small>
            <strong className={health.models_missing?.length ? "ai-bad" : ""}>
              {health.models_missing?.length ? health.models_missing.join(", ") : t("admin.aiChecks.none")}
            </strong>
          </div>
          <div>
            <small>{t("admin.aiChecks.budget")}</small>
            <strong>{health.calls_last_24h} / {health.daily_call_budget}</strong>
          </div>
          <div>
            <small>{t("admin.aiChecks.lastReport")}</small>
            <strong>{formatDateTime(health.last_report_at, language)}</strong>
          </div>
          {health.error && <p className="ai-check-error">{health.error}</p>}
        </div>
      )}

      {latestReport?.narrative && (
        <div className="ai-check-report">
          <span className="eyebrow">
            {t("admin.aiChecks.latestReport")} · {formatDateTime(latestReport.created_at, language)}
          </span>
          <p className="ai-check-narrative">{latestReport.narrative}</p>
        </div>
      )}

      {checks.length === 0 && !loading ? (
        <p className="ai-check-hint">{t("admin.aiChecks.empty")}</p>
      ) : (
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("admin.aiChecks.col.date")}</th>
                <th>{t("admin.aiChecks.col.check")}</th>
                <th>{t("admin.aiChecks.col.document")}</th>
                <th>{t("admin.aiChecks.col.reason")}</th>
                <th>{t("admin.aiChecks.col.status")}</th>
                <th>{t("admin.aiChecks.col.agreement")}</th>
              </tr>
            </thead>
            <tbody>
              {checks.map((check) => (
                <tr
                  key={check.id}
                  className={check.id === selectedId ? "is-active" : ""}
                  onClick={() => setSelectedId(check.id === selectedId ? "" : check.id)}
                >
                  <td>{formatDateTime(check.created_at, language)}</td>
                  <td>{t(`admin.aiChecks.kind.${check.kind}`)}</td>
                  <td>{check.document_title || check.original_name || "-"}</td>
                  <td>{(check.reasons || []).map((reason) => t(`admin.aiChecks.reason.${reason}`)).join(", ")}</td>
                  <td>
                    <StatusPill status={check.status} t={t} />
                    {check.reviewed_at && <small> ✓</small>}
                  </td>
                  <td className="number">
                    {check.summary?.agreement_rate != null ? `${Math.round(check.summary.agreement_rate * 100)}%` : "-"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && <CheckDetail check={selected} language={language} t={t} onReviewed={handleReviewed} />}
    </div>
  );
}

export default AdminAIChecks;
