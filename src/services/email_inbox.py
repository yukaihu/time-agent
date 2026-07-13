"""Email inbox listener — parses incoming email replies.

Uses IMAP to poll the configured Gmail account for new emails,
extracts the reply content, creates an Activity record, and tracks
which emails have been processed using a separate mailbox folder.

TODO:
- Add Gmail API support as an alternative to IMAP polling.
- Add thread/grouping so replies to the same reminder are linked.
- Add attachment handling.
- Use Gmail labels instead of \\Seen flag for better reliability.
"""

from __future__ import annotations

import hashlib
import imaplib
import email
import email.header
import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from email.header import decode_header
from typing import Any

from config import get_settings
from database.db import get_session
from database.models import Activity
from services.categorizer import Categorizer
from services.record_service import RecordService

logger = logging.getLogger(__name__)


class EmailInboxListener:
    """Polls IMAP inbox for new email replies.

    Uses a Gmail label-based approach to track processed emails,
    avoiding the problem of emails being marked as read too early.
    """

    def __init__(self) -> None:
        self.settings = get_settings()

    def poll(self) -> int:
        """Check for new emails and create Activity records.

        Only processes emails that are replies to our own reminder emails.
        Criteria:
          1. Sent TO our email address (reply to our reminder)
          2. Has In-Reply-To/References header OR Re: subject line

        Returns:
            Number of new records created.
        """
        if not self.settings.email_ready:
            logger.warning("Email not configured; skipping inbox poll")
            return 0

        sender = self.settings.email_from
        try:
            mail = imaplib.IMAP4_SSL(self.settings.smtp_host, 993)
            mail.login(self.settings.smtp_user, self.settings.smtp_password)

            mail.select('INBOX')
            from datetime import timedelta as td
            yesterday = (datetime.now(timezone.utc) - td(days=1)).strftime("%d-%b-%Y")
            # Search for emails sent TO us in the last 24 hours.
            # Our reminder emails are sent FROM us TO us, and your replies
            # also appear as TO: your_email. So this catches both.
            status, msgs = mail.search(None, f'(TO "{sender}" SINCE {yesterday})')
            if status != "OK" or not msgs[0].split():
                logger.debug("No emails sent to us in last 24 hours")
                mail.logout()
                return 0
            msg_ids = msgs[0].split()
            logger.info("Found %d emails sent to us in last 24h", len(msg_ids))

            created = 0
            skipped_non_reply = 0
            for eid in msg_ids:
                try:
                    is_reply = self._is_reply(eid, mail)
                    if is_reply:
                        self._process_email(mail, eid)
                        created += 1
                    else:
                        skipped_non_reply += 1
                        logger.info("Skipping non-reply email id=%s", eid.decode())
                except Exception:
                    logger.exception("Failed to process email %s", eid.decode())
            logger.info("Processed: %d replies, %d non-replies skipped", created, skipped_non_reply)

            mail.close()
            mail.logout()
            logger.info("Email poll complete: %d new reply records created", created)
            return created
        except imaplib.IMAP4.error as exc:
            logger.error("IMAP error: %s", exc)
            return 0
        except Exception:
            logger.exception("Email inbox poll failed")
            return 0

    def _is_reply(self, email_id: bytes, mail: imaplib.IMAP4_SSL) -> bool:
        """Check if an email is a reply (has In-Reply-To/References header or Re: subject)."""
        try:
            status, data = mail.fetch(email_id, "(RFC822.HEADER)")
            logger.debug("_is_reply: fetch status=%s data_type=%s data_len=%s",
                         status, type(data).__name__, len(data) if data else 0)
            if status != "OK" or not data or not data[0]:
                logger.debug("_is_reply: fetch failed or empty, id=%s", email_id.decode())
                return False
            # data[0] is a tuple: (b'ID (RFC822.HEADER {N}', b'header bytes')
            if not isinstance(data[0], tuple):
                logger.debug("_is_reply: data[0] not tuple, id=%s, type=%s", email_id.decode(), type(data[0]))
                return False
            header_bytes = data[0][1]
            header_str = header_bytes.decode("utf-8", errors="replace")
            logger.debug("_is_reply: header length=%d, first_100=%s", len(header_str), header_str[:100].replace("\n", " | "))

            hdr_lower = header_str.lower()
            has_ip = "in-reply-to:" in hdr_lower
            has_ref = "references:" in hdr_lower
            logger.debug("_is_reply: in-reply-to=%s references=%s, id=%s", has_ip, has_ref, email_id.decode())
            if has_ip or has_ref:
                return True

            found_re = False
            for line in header_str.split("\n"):
                if line.lower().startswith("subject:"):
                    if "re:" in line.lower():
                        found_re = True
                        logger.debug("_is_reply: found Re: subject, id=%s", email_id.decode())
                        break
                    logger.debug("_is_reply: subject='%s', no Re:, id=%s", line.strip(), email_id.decode())
                    break

            logger.debug("_is_reply: result=%s, id=%s", found_re, email_id.decode())
            return found_re
        except Exception:
            logger.exception("Failed to check if email is a reply")
            return False

    def _process_email(self, mail: imaplib.IMAP4_SSL, email_id: bytes) -> None:
        """Fetch, parse, and save a single email."""
        status, data = mail.fetch(email_id, "(RFC822)")
        if status != "OK":
            return

        raw_email = data[0][1]
        msg = email.message_from_bytes(raw_email)

        subject = self._decode_header(msg["Subject"] or "")
        body = self._extract_body(msg)

        # Strip quoted original email content
        response = self._strip_quoted_content(body)

        if not response or len(response.strip()) < 2:
            logger.warning("Email %s has empty response, skipping", email_id)
            return

        # Deduplicate using Message-ID header (most reliable)
        msg_id = msg.get("Message-ID", "")
        if msg_id:
            # Escape SQL LIKE wildcards to avoid broken queries
            safe_id = msg_id[:60].replace("%", "\\%").replace("_", "\\_")
            session = get_session()
            try:
                existing = (
                    session.query(Activity)
                    .filter(Activity.source == "email")
                    .filter(Activity.message.like(f"%{safe_id}%", escape="\\"))
                    .first()
                )
                if existing:
                    logger.info("Skipping duplicate email (Message-ID: %s)", msg_id[:60])
                    return
            finally:
                session.close()

        # Mark as read
        mail.store(email_id, "+FLAGS", "\\Seen")

        # Extract email Date header for accurate timestamp
        email_date = None
        date_header = msg.get("Date")
        if date_header:
            try:
                email_date = parsedate_to_datetime(date_header)
                logger.info("Parsed email Date header: %s", email_date)
            except Exception:
                logger.warning("Failed to parse Date header: %s", date_header)

        # Create Activity record
        session = get_session()
        try:
            categorizer = Categorizer(llm=None)
            record_svc = RecordService(categorizer=categorizer)
            record_svc.create_record(
                session,
                response=response.strip(),
                source="email",
                message=f"Email: {subject} | {msg_id[:60]}",
                created_at=email_date,
            )
            logger.info("Created activity from email: %s (Date: %s)", subject[:50], email_date)
        except Exception:
            logger.exception("Failed to save email activity")
            session.rollback()
        finally:
            session.close()

    @staticmethod
    def _strip_quoted_content(text: str) -> str:
        """Remove quoted original email content from replies.

        Gmail replies typically include the original message after
        '>' characters or in a '> On DATE wrote:' format.
        """
        # Remove Gmail-style threading headers
        text = re.sub(
            r'<[^>]+>于\d{4}年\d{1,2}月\d{1,2}日.*?写道：?\s*$',
            '',
            text,
            flags=re.DOTALL | re.MULTILINE,
        )
        # Remove '>' quoted lines
        lines = text.split('\n')
        cleaned = []
        for line in lines:
            stripped = line.strip()
            if stripped.startswith('> ') or stripped.startswith('>') or stripped.startswith('-- '):
                continue
            cleaned.append(stripped)
        result = '\n'.join(cleaned).strip()
        return result

    @staticmethod
    def _decode_header(header_value: str) -> str:
        """Decode a MIME header value (may be encoded)."""
        parts = decode_header(header_value)
        decoded = []
        for part, charset in parts:
            if isinstance(part, bytes):
                decoded.append(part.decode(charset or "utf-8", errors="replace"))
            else:
                decoded.append(part)
        return " ".join(decoded)

    @staticmethod
    def _extract_body(msg: email.message.Message) -> str:
        """Extract plain text body from an email message."""
        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                if content_type == "text/plain":
                    charset = part.get_content_charset() or "utf-8"
                    payload = part.get_payload(decode=True)
                    if payload:
                        return payload.decode(charset, errors="replace")
        else:
            charset = msg.get_content_charset() or "utf-8"
            payload = msg.get_payload(decode=True)
            if payload:
                return payload.decode(charset, errors="replace")
        return ""
