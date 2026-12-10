import React, { useEffect, useState } from "react";
import {
  cancelOrganisationInvite,
  createOrganisationInvite,
  getMyAgreements,
  getOrganisation,
  removeOrganisationMember,
  setContactConsent,
  updateOrganisation,
  uploadOrganisationLogo,
} from "./api";
import { translateApiError } from "./i18n";
import { formatDateTime, getSampleBadge } from "./utils";

const LOGO_ACCEPT = "image/png,image/jpeg,image/webp,image/svg+xml";

export default function AccountPage({ language, t, user, onOrganisationChanged }) {
  const [organisation, setOrganisation] = useState(null);
  const [agreements, setAgreements] = useState(null);
  const [name, setName] = useState("");
  const [newInvite, setNewInvite] = useState(null);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const isOwner = organisation?.my_role === "owner";
  const isOrganisation = organisation?.kind === "organisation";

  function showOrganisation(next) {
    setOrganisation(next);
    setName(next.name || "");
  }

  useEffect(() => {
    getOrganisation().then(showOrganisation).catch((err) => setError(translateApiError(err.message, language, t)));
    getMyAgreements().then(setAgreements).catch(() => setAgreements(null));
  }, []);

  async function run(label, action, successKey) {
    setBusy(label);
    setError("");
    setMessage("");
    try {
      await action();
      if (successKey) {
        setMessage(t(successKey));
      }
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setBusy("");
    }
  }

  function handleContactChange(contact) {
    run("contact", async () => setAgreements(await setContactConsent(contact)), "account.contactSaved");
  }

  function handleSaveName(event) {
    event.preventDefault();
    run(
      "name",
      async () => {
        const next = await updateOrganisation({ name, make_organisation: !isOrganisation });
        showOrganisation(next);
        onOrganisationChanged?.();
      },
      "org.saved",
    );
  }

  function handleLogo(file) {
    if (!file) {
      return;
    }
    run(
      "logo",
      async () => {
        showOrganisation(await uploadOrganisationLogo(file));
        onOrganisationChanged?.();
      },
      "org.saved",
    );
  }

  function handleCreateInvite() {
    setCopied(false);
    run("invite", async () => {
      const created = await createOrganisationInvite();
      setNewInvite(created);
      showOrganisation(await getOrganisation());
    });
  }

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(newInvite.url);
      setCopied(true);
    } catch {
      // The link is selectable in the field; copying by hand still works.
    }
  }

  function handleCancelInvite(inviteId) {
    run(`invite-${inviteId}`, async () => {
      await cancelOrganisationInvite(inviteId);
      showOrganisation(await getOrganisation());
    });
  }

  function handleRemoveMember(member) {
    const label = member.display_name || member.email;
    if (!window.confirm(t("org.confirmRemove", { name: label }))) {
      return;
    }
    run(
      `member-${member.id}`,
      async () => {
        await removeOrganisationMember(member.id);
        showOrganisation(await getOrganisation());
      },
      "org.removed",
    );
  }

  return (
    <section className="page-grid account-grid">
      <div className="upload-studio-header page-header">
        <div>
          <h1>{t("account.title")}</h1>
          <p>{t("account.body")}</p>
        </div>
      </div>

      <div className="panel account-panel">
        <span className="eyebrow">{t("account.profile")}</span>
        <h2>{user?.user_metadata?.full_name || user?.email}</h2>
        <p className="muted">{user?.email}</p>
        {agreements?.data_accepted_at && (
          <p className="field-hint muted">
            {t("account.dataAccepted", { date: formatDateTime(agreements.data_accepted_at, language) })}
          </p>
        )}
        <label className="agreement-check">
          <input
            type="checkbox"
            checked={Boolean(agreements?.contact)}
            disabled={!agreements || busy === "contact"}
            onChange={(event) => handleContactChange(event.target.checked)}
          />
          <span>{t("agreements.contactLabel")}</span>
        </label>
      </div>

      {organisation && (
        <div className="panel account-panel">
          <div className="account-org-heading">
            {organisation.logo_url ? (
              <img src={organisation.logo_url} alt="" />
            ) : (
              <span className="account-org-badge">{getSampleBadge(organisation.name)}</span>
            )}
            <div>
              <span className="eyebrow">{isOrganisation ? t("register.modeOrganisation") : t("org.personalTitle")}</span>
              <h2>{organisation.name}</h2>
            </div>
          </div>

          {!isOrganisation && <p className="muted">{t("org.personalBody")}</p>}

          {isOwner ? (
            <form className="account-inline-form" onSubmit={handleSaveName}>
              <label className="field-label">
                {t("org.name")}
                <input value={name} onChange={(event) => setName(event.target.value)} required />
              </label>
              <button className="primary-action inline" disabled={busy === "name"} type="submit">
                {isOrganisation ? t("org.rename") : t("org.makeOrganisation")}
              </button>
              {isOrganisation && (
                <label className="secondary-action inline account-file-button">
                  {busy === "logo" ? t("admin.saving") : t("org.uploadLogo")}
                  <input
                    accept={LOGO_ACCEPT}
                    type="file"
                    onChange={(event) => handleLogo(event.target.files?.[0])}
                  />
                </label>
              )}
            </form>
          ) : (
            <p className="field-hint muted">{t("org.ownerOnly")}</p>
          )}

          {isOrganisation && (
            <>
              <h3>{t("org.members")}</h3>
              <ul className="account-member-list">
                {organisation.members.map((member) => (
                  <li key={member.id}>
                    <div>
                      <strong>
                        {member.display_name || member.username || member.email}{" "}
                        {member.id === user?.id && <small className="muted">{t("org.you")}</small>}
                      </strong>
                      <small className="muted">{member.email}</small>
                    </div>
                    <span className="status-pill">
                      {member.org_role === "owner" ? t("org.owner") : t("org.member")}
                    </span>
                    {member.status === "paused" && (
                      <span className="status-pill status-processing">{t("org.paused")}</span>
                    )}
                    {isOwner && member.org_role !== "owner" && member.id !== user?.id && (
                      <button
                        className="secondary-action inline"
                        disabled={busy === `member-${member.id}`}
                        type="button"
                        onClick={() => handleRemoveMember(member)}
                      >
                        {t("org.remove")}
                      </button>
                    )}
                  </li>
                ))}
              </ul>

              <h3>{t("org.invites")}</h3>
              <p className="field-hint muted">{t("org.inviteBody")}</p>
              <button
                className="primary-action inline"
                disabled={busy === "invite"}
                type="button"
                onClick={handleCreateInvite}
              >
                {busy === "invite" ? t("admin.saving") : t("org.createInvite")}
              </button>
              {newInvite && (
                <div className="account-invite-link">
                  <p className="field-hint">{t("org.inviteCreated")}</p>
                  <div>
                    <input readOnly value={newInvite.url} onFocus={(event) => event.target.select()} />
                    <button className="secondary-action inline" type="button" onClick={handleCopy}>
                      {copied ? t("org.copied") : t("org.copy")}
                    </button>
                  </div>
                </div>
              )}

              <h3>{t("org.openInvites")}</h3>
              {organisation.invites.length ? (
                <ul className="account-member-list">
                  {organisation.invites.map((invite) => (
                    <li key={invite.id}>
                      <small className="muted">
                        {t("org.inviteMeta", {
                          name: invite.created_by_name || "-",
                          date: formatDateTime(invite.expires_at, language),
                        })}
                      </small>
                      <button
                        className="secondary-action inline"
                        disabled={busy === `invite-${invite.id}`}
                        type="button"
                        onClick={() => handleCancelInvite(invite.id)}
                      >
                        {t("org.cancelInvite")}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted">{t("org.noInvites")}</p>
              )}
            </>
          )}
        </div>
      )}

      {message && <p className="success-text">{message}</p>}
      {error && <p className="error-text">{error}</p>}
    </section>
  );
}
