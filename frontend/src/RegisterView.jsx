import React, { useEffect, useState } from "react";
import { getInvite, registerAccount } from "./api";
import { translateApiError } from "./i18n";
import { LanguageSwitcher } from "./components";

const cbcLogoUrl = "/assets/cbc_logo.png";

// The two sign-up agreements. The data agreement is required; the contact one is
// optional, because GDPR consent to be contacted must be freely given.
export function AgreementChecks({ acceptData, acceptContact, onAcceptData, onAcceptContact, t }) {
  return (
    <div className="agreement-checks">
      <label className="agreement-check">
        <input
          type="checkbox"
          checked={acceptData}
          onChange={(event) => onAcceptData(event.target.checked)}
          required
        />
        <span>{t("agreements.dataLabel")}</span>
      </label>
      <label className="agreement-check">
        <input
          type="checkbox"
          checked={acceptContact}
          onChange={(event) => onAcceptContact(event.target.checked)}
        />
        <span>{t("agreements.contactLabel")}</span>
      </label>
    </div>
  );
}

// Every new account belongs to an organisation and waits for an admin, so
// sign-up never signs in.
export default function RegisterPage({ inviteToken = "", language, onLanguageChange, t }) {
  const mode = inviteToken ? "invite" : "organisation";
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [organisationName, setOrganisationName] = useState("");
  const [acceptData, setAcceptData] = useState(false);
  const [acceptContact, setAcceptContact] = useState(false);
  const [invite, setInvite] = useState(null);
  const [inviteError, setInviteError] = useState("");
  const [error, setError] = useState("");
  const [isBusy, setIsBusy] = useState(false);
  const [result, setResult] = useState(null);

  useEffect(() => {
    if (!inviteToken) {
      return;
    }
    getInvite(inviteToken)
      .then(setInvite)
      .catch(() => setInviteError(t("register.inviteInvalid")));
  }, [inviteToken]);

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");

    if (password !== confirmPassword) {
      setError(t("register.errors.passwordMismatch"));
      return;
    }
    if (!acceptData) {
      setError(t("agreements.required"));
      return;
    }

    setIsBusy(true);
    try {
      const response = await registerAccount({
        display_name: displayName,
        email,
        password,
        mode,
        organisation_name: mode === "organisation" ? organisationName : null,
        invite_token: mode === "invite" ? inviteToken : null,
        accept_data_agreement: acceptData,
        accept_contact: acceptContact,
      });
      setResult(response);
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setIsBusy(false);
    }
  }

  if (result) {
    const verify = result.status === "verify_email";
    return (
      <main className="auth-page">
        <section className="auth-card">
          <img className="auth-logo" src={cbcLogoUrl} alt="CBC logo" />
          <div className="auth-heading">
            <h1>{t("auth.brandTitle")}</h1>
            <h2>{t(verify ? "register.verifyTitle" : "register.pendingTitle")}</h2>
          </div>
          <LanguageSwitcher language={language} onLanguageChange={onLanguageChange} t={t} />
          <p className="success-text">
            {t(verify ? "register.verifyBody" : "register.pendingBody", { email: result.email })}
          </p>
          <p className="auth-secondary-action">
            <a href="/">{t("register.backToLogin")}</a>
          </p>
        </section>
      </main>
    );
  }

  const inviteUnusable = Boolean(inviteToken) && !invite;

  return (
    <main className="auth-page">
      <section className="auth-card">
        <img className="auth-logo" src={invite?.company_logo_url || cbcLogoUrl} alt="" />
        <div className="auth-heading">
          <h1>{t("auth.brandTitle")}</h1>
          <h2>{t("register.title")}</h2>
          <p>
            {invite
              ? t("register.inviteSubtitle", { company: invite.company_name })
              : t("register.subtitle")}
          </p>
        </div>
        <LanguageSwitcher language={language} onLanguageChange={onLanguageChange} t={t} />
        {inviteError ? (
          <p className="error-text">{inviteError}</p>
        ) : (
          <form className="auth-form" onSubmit={handleSubmit}>
            <label className="field-label">
              {t("register.displayName")}
              <input
                autoComplete="name"
                type="text"
                value={displayName}
                onChange={(event) => setDisplayName(event.target.value)}
                required
              />
            </label>
            <label className="field-label">
              {t("register.email")}
              <input
                autoComplete="email"
                type="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />
            </label>
            <label className="field-label">
              {t("auth.password")}
              <input
                autoComplete="new-password"
                minLength={8}
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
              />
            </label>
            <label className="field-label">
              {t("register.confirmPassword")}
              <input
                autoComplete="new-password"
                minLength={8}
                type="password"
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                required
              />
            </label>

            {!inviteToken && (
              <>
                <label className="field-label">
                  {t("register.companyName")}
                  <input
                    autoComplete="organization"
                    type="text"
                    value={organisationName}
                    onChange={(event) => setOrganisationName(event.target.value)}
                    required
                  />
                </label>
                <p className="field-hint muted">{t("register.modeOrganisationHint")}</p>
              </>
            )}

            <AgreementChecks
              acceptContact={acceptContact}
              acceptData={acceptData}
              t={t}
              onAcceptContact={setAcceptContact}
              onAcceptData={setAcceptData}
            />

            <button className="primary-action" disabled={isBusy || inviteUnusable} type="submit">
              {isBusy ? t("auth.busy") : t(inviteToken ? "register.submitInvite" : "register.submit")}
            </button>
            {!inviteToken && <p className="field-hint muted">{t("register.joinHint")}</p>}
          </form>
        )}
        {error && <p className="error-text">{error}</p>}
        <p className="auth-secondary-action">
          <a href="/">{t("register.backToLogin")}</a>
        </p>
      </section>
    </main>
  );
}
