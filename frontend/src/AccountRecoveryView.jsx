import React, { useEffect, useState } from "react";
import { requestPasswordReset, resetPassword, verifyEmail } from "./api";
import { translateApiError } from "./i18n";
import { LanguageSwitcher } from "./components";

const cbcLogoUrl = "/assets/cbc_logo.png";

// Read the token from an emailed link once, then drop it from the address bar
// so it doesn't linger in the browser history.
function useLinkToken() {
  const [token] = useState(() => new URLSearchParams(window.location.search).get("token") || "");
  useEffect(() => {
    if (token) {
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, [token]);
  return token;
}

function AuthCard({ children, language, onLanguageChange, t, title }) {
  return (
    <main className="auth-page">
      <section className="auth-card">
        <img className="auth-logo" src={cbcLogoUrl} alt="CBC logo" />
        <div className="auth-heading">
          <h1>{t("auth.brandTitle")}</h1>
          <h2>{title}</h2>
        </div>
        <LanguageSwitcher language={language} onLanguageChange={onLanguageChange} t={t} />
        {children}
        <p className="auth-secondary-action">
          <a href="/">{t("register.backToLogin")}</a>
        </p>
      </section>
    </main>
  );
}

export function VerifyEmailPage({ language, onLanguageChange, t }) {
  const token = useLinkToken();
  const [state, setState] = useState(token ? "busy" : "error");
  const [error, setError] = useState(token ? "" : t("recovery.missingToken"));

  useEffect(() => {
    if (!token) {
      return;
    }
    verifyEmail(token)
      .then(() => setState("done"))
      .catch((err) => {
        setState("error");
        setError(translateApiError(err.message, language, t));
      });
  }, [token]);

  return (
    <AuthCard language={language} onLanguageChange={onLanguageChange} t={t} title={t("recovery.verifyTitle")}>
      {state === "busy" && <p className="muted">{t("recovery.verifying")}</p>}
      {state === "done" && <p className="success-text">{t("recovery.verifyDone")}</p>}
      {state === "error" && <p className="error-text">{error}</p>}
    </AuthCard>
  );
}

export function ForgotPasswordPage({ language, onLanguageChange, t }) {
  const [email, setEmail] = useState("");
  const [sentTo, setSentTo] = useState("");
  const [error, setError] = useState("");
  const [isBusy, setIsBusy] = useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setIsBusy(true);
    try {
      await requestPasswordReset(email);
      setSentTo(email);
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setIsBusy(false);
    }
  }

  return (
    <AuthCard language={language} onLanguageChange={onLanguageChange} t={t} title={t("recovery.forgotTitle")}>
      {sentTo ? (
        <p className="success-text">{t("recovery.forgotDone", { email: sentTo })}</p>
      ) : (
        <form className="auth-form" onSubmit={handleSubmit}>
          <p className="field-hint muted">{t("recovery.forgotBody")}</p>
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
          <button className="primary-action" disabled={isBusy} type="submit">
            {isBusy ? t("auth.busy") : t("recovery.forgotSubmit")}
          </button>
        </form>
      )}
      {error && <p className="error-text">{error}</p>}
    </AuthCard>
  );
}

export function ResetPasswordPage({ language, onLanguageChange, t }) {
  const token = useLinkToken();
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState(token ? "" : t("recovery.missingToken"));
  const [isBusy, setIsBusy] = useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    if (password !== confirmPassword) {
      setError(t("register.errors.passwordMismatch"));
      return;
    }
    setIsBusy(true);
    try {
      await resetPassword(token, password);
      setDone(true);
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setIsBusy(false);
    }
  }

  return (
    <AuthCard language={language} onLanguageChange={onLanguageChange} t={t} title={t("recovery.resetTitle")}>
      {done ? (
        <p className="success-text">{t("recovery.resetDone")}</p>
      ) : (
        token && (
          <form className="auth-form" onSubmit={handleSubmit}>
            <label className="field-label">
              {t("recovery.newPassword")}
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
            <button className="primary-action" disabled={isBusy} type="submit">
              {isBusy ? t("auth.busy") : t("recovery.resetSubmit")}
            </button>
          </form>
        )
      )}
      {error && <p className="error-text">{error}</p>}
    </AuthCard>
  );
}
