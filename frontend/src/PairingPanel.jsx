import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./components";
import { getProjectPairing, setPairChoice } from "./api";
import { translateApiError } from "./i18n";

// Which reports of a project are paired into one sample, the conflicts the
// user has to settle, and pairing by hand. Every action is stored as a choice
// on the server and the project is paired again, so the lists shown are
// always what the analysis uses.

function sideKey(side) {
  return `${side.document_id}::${side.sample_id}`;
}

function sideRef(side) {
  return { document_id: side.document_id, sample_id: side.sample_id };
}

function SideLabel({ side }) {
  return (
    <span className="pairing-side">
      <strong title={side.name}>{side.name}</strong>
      <small title={side.document_title}>{side.document_title}</small>
    </span>
  );
}

export function PairingPanel({ projectId, projectName, language, t, onClose, onChanged }) {
  const [overview, setOverview] = useState(null);
  const [error, setError] = useState("");
  const [busyKey, setBusyKey] = useState("");
  const [manualWbo, setManualWbo] = useState("");
  const [manualSupplement, setManualSupplement] = useState("");

  useEffect(() => {
    let cancelled = false;
    getProjectPairing(projectId)
      .then((data) => {
        if (!cancelled) setOverview(data);
      })
      .catch((err) => {
        if (!cancelled) setError(translateApiError(err.message, language, t));
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, language, t]);

  async function choose(wbo, supplement, choice, key) {
    setBusyKey(key);
    setError("");
    try {
      setOverview(await setPairChoice(projectId, { wbo: sideRef(wbo), supplement: sideRef(supplement), choice }));
      onChanged();
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setBusyKey("");
    }
  }

  function pairByHand() {
    const wbo = overview.unpaired_wbo.find((side) => sideKey(side) === manualWbo);
    const supplement = overview.unpaired_supplements.find((side) => sideKey(side) === manualSupplement);
    if (!wbo || !supplement) return;
    choose(wbo, supplement, "pair", "manual").then(() => {
      setManualWbo("");
      setManualSupplement("");
    });
  }

  const isBusy = Boolean(busyKey);
  const hasReports =
    overview &&
    (overview.pairings.length || overview.unpaired_wbo.length || overview.unpaired_supplements.length);
  // Native selects: the modal clips overflow, which would cut off a
  // FilterSelect menu.
  const sideSelect = (label, value, onChange, sides, emptyLabel) => (
    <label className="field-label">
      {label}
      <select value={value} onChange={(event) => onChange(event.target.value)} disabled={isBusy || !sides.length}>
        <option value="">{emptyLabel}</option>
        {sides.map((side) => (
          <option key={sideKey(side)} value={sideKey(side)}>
            {side.name} · {side.document_title}
          </option>
        ))}
      </select>
    </label>
  );

  // Rendered into <body>: inside the project list the panel sat in a
  // stacking context below the page heading on narrow screens.
  return createPortal(
    <div className="modal-backdrop pairing-backdrop" role="presentation">
      <div className="modal-card modal-wide pairing-modal" role="dialog" aria-modal="true">
        <div className="modal-header">
          <div>
            <span className="eyebrow">{t("pairing.eyebrow")}</span>
            <h3>{projectName}</h3>
            <p className="muted">{t("pairing.intro")}</p>
          </div>
          <button className="ghost-action" type="button" onClick={onClose} disabled={isBusy}>
            {t("common.close")}
          </button>
        </div>

        <div className="pairing-content">
          {!overview && !error && <p className="muted">{t("common.loading")}</p>}
          {overview && !hasReports && <p className="muted">{t("pairing.empty")}</p>}

          {overview?.conflicts.length > 0 && (
            <section className="pairing-section pairing-conflicts">
              <h4>
                <Icon name="warning" />
                {t("pairing.conflictsTitle")}
              </h4>
              <p className="muted">{t("pairing.conflictsBody")}</p>
              {overview.conflicts.map((conflict, index) => (
                <ul className="pairing-list pairing-conflict" key={`conflict-${index}`}>
                  {conflict.candidates.map((candidate) => {
                    const key = `pick:${sideKey(candidate.wbo)}:${sideKey(candidate.supplement)}`;
                    return (
                      <li className="pairing-row" key={key}>
                        <SideLabel side={candidate.wbo} />
                        <span className="pairing-link" aria-hidden="true">+</span>
                        <SideLabel side={candidate.supplement} />
                        <button
                          className="secondary-action inline compact-action"
                          type="button"
                          onClick={() => choose(candidate.wbo, candidate.supplement, "pair", key)}
                          disabled={isBusy}
                        >
                          {busyKey === key ? t("admin.saving") : t("pairing.useThisPair")}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              ))}
            </section>
          )}

          {overview?.pairings.length > 0 && (
            <section className="pairing-section">
              <h4>{t("pairing.pairedTitle", { count: overview.pairings.length })}</h4>
              <ul className="pairing-list">
                {overview.pairings.map((pairing) => {
                  const key = `separate:${pairing.sample_id}`;
                  return (
                    <li className="pairing-row" key={pairing.sample_id}>
                      <SideLabel side={pairing.wbo} />
                      <span className="pairing-link" aria-hidden="true">+</span>
                      <SideLabel side={pairing.supplement} />
                      <span className="pairing-row-actions">
                        {pairing.manual && <small className="pairing-chip">{t("pairing.byHand")}</small>}
                        <button
                          className="ghost-action inline compact-action"
                          type="button"
                          onClick={() => choose(pairing.wbo, pairing.supplement, "separate", key)}
                          disabled={isBusy}
                          title={t("pairing.separateHint")}
                        >
                          {busyKey === key ? t("admin.saving") : t("pairing.separate")}
                        </button>
                      </span>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {overview && (overview.unpaired_wbo.length > 0 || overview.unpaired_supplements.length > 0) && (
            <section className="pairing-section">
              <h4>{t("pairing.manualTitle")}</h4>
              <p className="muted">{t("pairing.manualBody")}</p>
              <div className="pairing-manual">
                {sideSelect(t("pairing.wboLabel"), manualWbo, setManualWbo,
                  overview.unpaired_wbo, t("pairing.chooseWbo"))}
                {sideSelect(t("pairing.supplementLabel"), manualSupplement, setManualSupplement,
                  overview.unpaired_supplements, t("pairing.chooseSupplement"))}
                <button
                  className="primary-action inline"
                  type="button"
                  onClick={pairByHand}
                  disabled={isBusy || !manualWbo || !manualSupplement}
                >
                  {busyKey === "manual" ? t("admin.saving") : t("pairing.pair")}
                </button>
              </div>
            </section>
          )}

          {error && <p className="error-text">{error}</p>}
        </div>
      </div>
    </div>,
    document.body,
  );
}
