import smtplib
from email.message import EmailMessage
from typing import List, Optional
from urllib.parse import quote

from app.core.config import settings
from app.core.logging import logger


class EmailService:
    """Transactional email dispatcher supporting STARTTLS SMTP and graceful offline fallback."""

    @staticmethod
    def is_configured() -> bool:
        return bool(settings.SMTP_HOST and settings.SMTP_HOST.strip())

    @classmethod
    def send_email(
        cls,
        to_emails: List[str],
        subject: str,
        body_text: str,
        body_html: Optional[str] = None,
    ) -> bool:
        recipients = [addr.strip() for addr in to_emails if addr and addr.strip()]
        if not recipients:
            return False

        if not cls.is_configured():
            logger.info(
                "SMTP_HOST not configured; skipped outbound email '%s' to %s.",
                subject,
                ", ".join(recipients),
            )
            return False

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = settings.SMTP_FROM_EMAIL
        msg["To"] = ", ".join(recipients)
        msg.set_content(body_text)
        if body_html:
            msg.add_alternative(body_html, subtype="html")

        try:
            with smtplib.SMTP(settings.SMTP_HOST.strip(), int(settings.SMTP_PORT), timeout=10) as smtp:
                if settings.SMTP_USE_TLS:
                    smtp.starttls()
                if settings.SMTP_USER and settings.SMTP_PASSWORD:
                    smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                smtp.send_message(msg)
            logger.info("Dispatched email '%s' to %s.", subject, ", ".join(recipients))
            return True
        except Exception as exc:
            logger.warning("Failed to dispatch email '%s': %s", subject, exc)
            return False

    @classmethod
    def send_password_reset_email(
        cls,
        recipient_email: str,
        full_name: str,
        reset_token: str,
    ) -> bool:
        base_url = settings.FRONTEND_BASE_URL.rstrip("/")
        reset_link = f"{base_url}/reset-password?token={quote(reset_token, safe='')}"
        greeting_name = full_name.strip() if full_name else "Colleague"
        subject = f"{settings.PROJECT_NAME} — Password Recovery Instructions"
        body_text = (
            f"Hello {greeting_name},\n\n"
            f"A password reset was requested for your {settings.PROJECT_NAME} account.\n"
            f"Use the link below (valid for 30 minutes) to set a new password:\n\n"
            f"{reset_link}\n\n"
            "If you did not request this change, you can safely ignore this message.\n"
        )
        body_html = (
            f"<p>Hello {greeting_name},</p>"
            f"<p>A password reset was requested for your <strong>{settings.PROJECT_NAME}</strong> account.</p>"
            f"<p><a href=\"{reset_link}\">Reset Your Password</a> (valid for 30 minutes)</p>"
            "<p>If you did not request this change, you can safely ignore this message.</p>"
        )
        return cls.send_email([recipient_email], subject, body_text, body_html=body_html)

    @classmethod
    def send_supply_alert_email(
        cls,
        recipient_emails: List[str],
        facility_name: str,
        summary_lines: List[str],
    ) -> bool:
        subject = f"[{settings.PROJECT_NAME}] Supply Chain Alert — {facility_name}"
        bullets = "\n".join(f"- {line}" for line in summary_lines)
        body_text = (
            f"Clinical Supply Chain Alert for {facility_name}:\n\n"
            f"{bullets}\n\n"
            f"Review details in the dashboard: {settings.FRONTEND_BASE_URL.rstrip('/')}/notifications\n"
        )
        return cls.send_email(recipient_emails, subject, body_text)
