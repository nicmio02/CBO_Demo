import React from "react";

export default function DemoBanner({ role, onSwitchRole, onReset, t }) {
  return (
    <div className="demo-banner" role="region" aria-label="Portfolio Demo Controls">
      <div className="demo-banner-left">
        <span className="demo-pill">{t("demo.badge")}</span>
        <span className="demo-banner-copy">{t("demo.bannerCopy")}</span>
      </div>
      <div className="demo-banner-actions">
        <div className="demo-role-switch" role="group" aria-label={t("demo.roleSwitch")}>
          <button
            type="button"
            className={role === "user" ? "demo-role-btn active" : "demo-role-btn"}
            onClick={() => onSwitchRole("user")}
          >
            {t("demo.roleUser")}
          </button>
          <button
            type="button"
            className={role === "admin" ? "demo-role-btn active" : "demo-role-btn"}
            onClick={() => onSwitchRole("admin")}
          >
            {t("demo.roleAdmin")}
          </button>
        </div>
        <button type="button" className="demo-reset-btn" onClick={onReset}>
          {t("demo.reset")}
        </button>
      </div>
    </div>
  );
}
