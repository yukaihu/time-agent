"""Email reminder service.

Sends hourly check-in emails and receives incoming replies via a
dedicated endpoint (future: IMAP polling).

TODO:
- Add IMAP-based reply detection for email responses.
- Add HTML email template with a "Reply" button linking to the web app.
- Add email queuing with retry logic.
"""

from __future__ import annotations

import logging
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from config import get_settings

logger = logging.getLogger(__name__)


class EmailService:
    """Sends email reminders and notifications.

    Attributes:
        settings: Application settings with SMTP configuration.
    """

    def __init__(self) -> None:
        self.settings = get_settings()

    def send_reminder(self, content: str) -> bool:
        """Send a check-in reminder email.

        Args:
            content: The reminder message to send.

        Returns:
            True if sent successfully, False otherwise.
        """
        if not self.settings.email_ready:
            logger.warning("Email not configured; skipping send")
            return False

        try:
            msg = MIMEMultipart()
            msg["From"] = self.settings.email_from
            msg["To"] = self.settings.email_to
            msg["Subject"] = "Life Agent — 你现在在做什么？"
            msg.attach(MIMEText(content, "plain", "utf-8"))

            with smtplib.SMTP(
                self.settings.smtp_host,
                self.settings.smtp_port,
            ) as server:
                server.ehlo()
                if self.settings.smtp_enable_tls:
                    server.starttls()
                server.ehlo()
                if self.settings.smtp_user and self.settings.smtp_password:
                    server.login(self.settings.smtp_user, self.settings.smtp_password)
                server.sendmail(
                    self.settings.email_from,
                    [self.settings.email_to],
                    msg.as_string(),
                )
            logger.info("Email reminder sent to %s", self.settings.email_to)
            return True
        except Exception as exc:
            logger.error("Failed to send email: %s", exc)
            return False

    @staticmethod
    def build_reminder_content(web_url: str = "") -> str:
        """Build the reminder email body.

        Args:
            web_url: Direct link to the web app for quick reply.

        Returns:
            The email body string.
        """
        url_hint = f"\n\n直接回复: {web_url}" if web_url else ""
        return (
            "你好！这是 Life Agent 的每小时提醒。\n\n"
            "你现在在做什么？直接回复这封邮件即可。\n"
            "或者点击访问: https://localhost:8000"
            + url_hint
        )
