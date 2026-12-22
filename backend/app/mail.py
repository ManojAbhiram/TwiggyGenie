"""Best-effort transactional text mail. Never log message contents or SMTP replies."""

import asyncio
import logging
import os
import smtplib
import ssl
from dataclasses import dataclass, field
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from ipaddress import ip_address
from urllib.parse import urlsplit

from . import db

log = logging.getLogger(__name__)


def _local(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def origin() -> str:
    """Use only an administrator-configured origin for emailed links."""
    value = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
    if not value and not db.PRODUCTION:
        value = "http://127.0.0.1:" + (os.getenv("PORT") or "8077")
    try:
        url = urlsplit(value)
        if (
            url.hostname
            and not url.path
            and not url.query
            and not url.fragment
            and "@" not in url.netloc
            and url.port != 0
            and not any(c.isspace() or c in "\\?#" for c in value)
            and (
                url.scheme == "https"
                or (url.scheme == "http" and not db.PRODUCTION and _local(url.hostname))
            )
        ):
            return value
    except ValueError:
        pass
    return ""


def _mailbox(value: str) -> Address:
    # Only a single bare mailbox may be used as the SMTP envelope recipient.
    address = Address(addr_spec=value)
    if not address.domain or not address.username or address.addr_spec != value:
        raise ValueError("Expected a single email address")
    return address


@dataclass(frozen=True)
class _Config:
    host: str
    port: int
    security: str
    sender: Address
    username: str = field(repr=False)
    password: str = field(repr=False)


def _config() -> _Config | None:
    host = os.getenv("SMTP_HOST", "").strip()
    security = os.getenv("SMTP_SECURITY", "starttls").strip().lower()
    username = os.getenv("SMTP_USERNAME", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    sender = os.getenv("SMTP_FROM", "").strip()
    if not host or not sender or not origin() or bool(username) != bool(password):
        return None
    if security not in {"starttls", "ssl", "plain"}:
        return None
    if security == "plain" and (db.PRODUCTION or not _local(host)):
        return None
    if os.getenv("APP_ENV") == "test" and not _local(host):
        return None
    try:
        port = int(os.getenv("SMTP_PORT") or ("465" if security == "ssl" else "587"))
        if 1 <= port <= 65535:
            return _Config(host, port, security, _mailbox(sender), username, password)
    except (ValueError, IndexError, HeaderParseError):
        pass
    return None


def enabled() -> bool:
    """Configuration check only. No network connections are opened."""
    return _config() is not None


def _deliver(config: _Config, to: str, subject: str, body: str) -> None:
    recipient = _mailbox(to)
    message = EmailMessage()
    message["From"] = config.sender
    message["To"] = recipient
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=False)
    message["Message-ID"] = make_msgid(domain=config.sender.domain)
    message.set_content(body)
    if config.security == "ssl":
        client = smtplib.SMTP_SSL(
            config.host, config.port, timeout=10, context=ssl.create_default_context()
        )
    else:
        client = smtplib.SMTP(config.host, config.port, timeout=10)
    with client:
        if config.security == "starttls":
            client.starttls(context=ssl.create_default_context())
        if config.username:
            client.login(config.username, config.password)
        client.send_message(message, from_addr=config.sender.addr_spec, to_addrs=[recipient.addr_spec])


async def send(to: str, subject: str, body: str) -> bool:
    """Schedule with BackgroundTasks so SMTP never holds a transaction or the response."""
    config = _config()
    if not config:
        return False
    try:
        await asyncio.to_thread(_deliver, config, to, subject, body)
        return True
    except (OSError, ValueError, IndexError, HeaderParseError) as exc:
        # SMTP exceptions can contain raw server replies, recipient and login data.
        log.warning("Mail delivery failed (%s)", type(exc).__name__)
        return False
