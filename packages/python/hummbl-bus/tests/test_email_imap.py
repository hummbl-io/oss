# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Unit tests for hummbl_bus.ingress.email_imap."""

from __future__ import annotations

from email.message import EmailMessage
from unittest.mock import MagicMock

from hummbl_bus.ingress.email_imap import IMAPConfig, _first_text, msg_to_envelope, poll_once


def test_first_text_plain_multipart_and_html_stripping() -> None:
    plain = EmailMessage()
    plain.set_content("Hello plain world")
    assert _first_text(plain).strip() == "Hello plain world"

    mixed = EmailMessage()
    mixed.set_content("Plain body wins")
    mixed.add_alternative("<p>HTML <b>fallback</b></p>", subtype="html")
    assert _first_text(mixed).strip() == "Plain body wins"

    html_only = EmailMessage()
    html_only.make_mixed()
    html_part = EmailMessage()
    html_part.set_content("<p>Alert <b>down</b></p>", subtype="html")
    html_only.attach(html_part)
    extracted = _first_text(html_only)
    assert "Alert" in extracted and "down" in extracted
    assert "<" not in extracted


def test_msg_to_envelope_missing_date_and_gv_forward() -> None:
    msg = EmailMessage()
    msg["From"] = "Alice <alice@example.com>"
    msg["Subject"] = "STATUS deploy check"
    msg["Message-ID"] = "<msg-1@example.com>"
    msg.set_content("All green")

    env = msg_to_envelope(msg.as_bytes(), fallback_id="uid:42")
    assert env.channel == "email"
    assert env.channel_msg_id == "<msg-1@example.com>"
    assert env.sender_addr == "alice@example.com"
    assert env.received_at == "1970-01-01T00:00:00Z"
    assert env.body == "STATUS deploy check\nAll green"

    gv_msg = EmailMessage()
    gv_msg["From"] = "voice-noreply@google.com"
    gv_msg["Subject"] = "New text message from (555) 123-4567"
    gv_msg["Date"] = "Tue, 08 Dec 2026 20:00:00 +0000"
    gv_msg.set_content("STATUS bus ping\nReply to this email to respond")

    gv_env = msg_to_envelope(gv_msg.as_bytes(), fallback_id="uid:99")
    assert gv_env.channel == "gv-email"
    assert gv_env.sender_addr == "+5551234567"
    assert gv_env.received_at == "2026-12-08T20:00:00Z"
    assert gv_env.channel_msg_id == "uid:99"
    assert "STATUS bus ping" in gv_env.body


def test_poll_once_fetches_unseen_and_honors_mark_seen() -> None:
    msg = EmailMessage()
    msg["From"] = "bob@example.com"
    msg["Subject"] = "PING"
    msg["Date"] = "Tue, 08 Dec 2026 15:00:00 -0500"
    msg.set_content("Body text")
    raw = msg.as_bytes()

    conn = MagicMock()
    conn.search.return_value = ("OK", [b"7"])
    conn.fetch.return_value = ("OK", [(b"7 (RFC822)", raw)])

    envelopes_seen = poll_once(conn, IMAPConfig(mark_seen=True))
    assert len(envelopes_seen) == 1
    assert envelopes_seen[0].channel_msg_id == "uid:7"
    assert envelopes_seen[0].received_at == "2026-12-08T20:00:00Z"
    conn.select.assert_called_with("INBOX")
    conn.store.assert_called_once_with(b"7", "+FLAGS", "\\Seen")

    conn.reset_mock()
    conn.search.return_value = ("OK", [b"8"])
    conn.fetch.return_value = ("OK", [(b"8 (RFC822)", raw)])
    envelopes_unseen = poll_once(conn, IMAPConfig(mark_seen=False))
    assert len(envelopes_unseen) == 1
    assert envelopes_unseen[0].channel_msg_id == "uid:8"
    conn.store.assert_not_called()
