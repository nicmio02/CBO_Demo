"""Outgoing email: account verification, password reset and sign-up notices.

Any SMTP relay works (Resend in production). Messages go out in
Dutch and English together, since the sign-up language is not stored.
"""
from __future__ import annotations

from email.message import EmailMessage
import smtplib
import ssl

from backend.app.core.config import Settings, get_settings


def mail_configured(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return bool(settings.smtp_host and settings.mail_from)


def send_mail(to: str, subject: str, body: str, settings: Settings | None = None) -> bool:
    """Send one plain-text message; returns whether it was handed to the relay.

    Never raises: a failed send must not turn into a 500 that reveals whether an
    address has an account. Without SMTP settings, development prints the
    message (so links can be followed locally) and production logs that nothing
    was sent.
    """
    settings = settings or get_settings()
    if not mail_configured(settings):
        if settings.environment == "development":
            print(f"--- email to {to} (not sent: no SMTP configured) ---\n{subject}\n\n{body}\n---")
        else:
            print(f"Email to {to} not sent: CBC_SMTP_HOST / CBC_MAIL_FROM are not configured.")
        return False

    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(message)
        return True
    except (OSError, smtplib.SMTPException) as exc:
        print(f"Email to {to} failed: {type(exc).__name__}: {exc}")
        return False


def _link(path: str, settings: Settings) -> str:
    return f"{settings.public_url}{path}"


def send_verification_mail(to: str, token: str, settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    link = _link(f"/verify-email?token={token}", settings)
    return send_mail(
        to,
        "Bevestig je e-mailadres / Confirm your email address",
        (
            "Welkom bij het Circulaire Bagger Overzicht.\n\n"
            f"Bevestig je e-mailadres via deze link (24 uur geldig):\n{link}\n\n"
            "Heb je geen account aangemaakt? Dan kun je deze e-mail negeren.\n\n"
            "---\n\n"
            "Welcome to the Circulaire Bagger Overzicht.\n\n"
            f"Confirm your email address with this link (valid for 24 hours):\n{link}\n\n"
            "Didn't create an account? You can ignore this email.\n"
        ),
        settings,
    )


def send_password_reset_mail(to: str, token: str, settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    link = _link(f"/reset-password?token={token}", settings)
    return send_mail(
        to,
        "Wachtwoord opnieuw instellen / Reset your password",
        (
            f"Stel een nieuw wachtwoord in via deze link (1 uur geldig):\n{link}\n\n"
            "Heb je dit niet aangevraagd? Dan kun je deze e-mail negeren; je wachtwoord blijft hetzelfde.\n\n"
            "---\n\n"
            f"Set a new password with this link (valid for 1 hour):\n{link}\n\n"
            "Didn't ask for this? You can ignore this email; your password stays the same.\n"
        ),
        settings,
    )


def send_already_registered_mail(to: str, settings: Settings | None = None) -> bool:
    """Sent instead of an error when someone signs up with an address that has an account."""
    settings = settings or get_settings()
    login = _link("/", settings)
    reset = _link("/forgot-password", settings)
    return send_mail(
        to,
        "Je hebt al een account / You already have an account",
        (
            "Iemand probeerde een account aan te maken met dit e-mailadres, maar er bestaat er al een.\n"
            f"Inloggen: {login}\nWachtwoord vergeten: {reset}\n\n"
            "Was jij dit niet? Dan hoef je niets te doen.\n\n"
            "---\n\n"
            "Someone tried to create an account with this email address, but one already exists.\n"
            f"Sign in: {login}\nForgot your password: {reset}\n\n"
            "Wasn't you? Then you don't need to do anything.\n"
        ),
        settings,
    )


def send_signup_notice_mail(
    to: str,
    *,
    name: str,
    email: str,
    organisation: str,
    joining: bool,
    settings: Settings | None = None,
) -> bool:
    """Tells an admin that a new account waits for approval."""
    settings = settings or get_settings()
    link = _link("/", settings)
    nl_org = f"lid worden van {organisation} (via een uitnodiging)" if joining else f"nieuwe organisatie: {organisation}"
    en_org = f"joining {organisation} (through an invite)" if joining else f"new organisation: {organisation}"
    return send_mail(
        to,
        "Nieuw account wacht op goedkeuring / New account awaiting approval",
        (
            "Er is een nieuw account aangemaakt dat op goedkeuring wacht.\n\n"
            f"Naam: {name}\nE-mail: {email}\nOrganisatie: {nl_org}\n\n"
            f"Keur het goed of af onder Admin > Aanmeldingen:\n{link}\n\n"
            "---\n\n"
            "A new account is waiting for approval.\n\n"
            f"Name: {name}\nEmail: {email}\nOrganisation: {en_org}\n\n"
            f"Approve or reject it under Admin > Pending accounts:\n{link}\n"
        ),
        settings,
    )


def send_account_approved_mail(to: str, organisation: str, settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    link = _link("/", settings)
    return send_mail(
        to,
        "Je account is goedgekeurd / Your account has been approved",
        (
            f"Je account bij het Circulaire Bagger Overzicht ({organisation}) is goedgekeurd.\n"
            f"Je kunt nu inloggen: {link}\n\n"
            "---\n\n"
            f"Your Circulaire Bagger Overzicht account ({organisation}) has been approved.\n"
            f"You can sign in now: {link}\n"
        ),
        settings,
    )
