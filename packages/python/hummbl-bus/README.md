# hummbl-bus

Append-only TSV coordination bus for multi-agent systems.

[![Runtime Deps](https://img.shields.io/badge/runtime%20deps-zero-brightgreen)]()

**Tier:** 0 — Absolute Stdlib Only. Zero third-party runtime dependencies.

## What This Is

A lightweight, file-based message bus for coordinating multiple AI agents. Messages are appended to a TSV file with flock-based mutual exclusion, HMAC-SHA256 signing, and policy enforcement.

**Extraction status: IN PROGRESS** -- this repository contains the first standalone
bus extraction, but the HUMMBL internal workspace has newer bus modules that still need a drift
review before this package becomes the canonical implementation.

Latest drift snapshot:
[`docs/DRIFT_RECONCILIATION_2026-05-24.md`](docs/DRIFT_RECONCILIATION_2026-05-24.md).

## Install

```bash
pip install hummbl-bus
```

Requires Python 3.11+.

## Quick start

```python
from pathlib import Path

from hummbl_bus import post_message

agents = {"alice", "bob"}
post_message("bus.tsv", "alice", "bob", "STATUS", "Build finished", known_agent_ids=agents)

print(Path("bus.tsv").read_text(encoding="utf-8"))
```

The bus refuses senders it does not know, so list your agents in `known_agent_ids`.

For the command line, put the same names in a JSON file and set `BUS_AGENT_REGISTRY` to
its path:

```json
{"agents": [{"id": "alice", "host_exempt": true}, {"id": "bob", "host_exempt": true}]}
```

```bash
hummbl-bus-writer alice bob STATUS "Build finished" --bus /full/path/to/bus.tsv
```

`BUS_AGENT_REGISTRY` needs a version after 0.2.1. Give the full path of the bus file. It
must be inside your home folder or a folder listed in `BUS_ALLOWED_ROOTS`. Without
`"host_exempt": true`, each message needs a `host=` tag with a name the bus accepts, such
as `host=unknown`.

## Features

- Append-only TSV message format (immutable audit trail)
- Flock-based mutual exclusion (safe concurrent writes)
- HMAC-SHA256 message signing and verification
- Bus policy enforcement (message type validation, identity validation)
- Bridge client/server for remote bus access (TCP)
- MCP server for tool-based bus interaction

## Message Format

```
timestamp_utc	from	to	type	message
2026-03-31T12:00:00Z	claude-code	*	STATUS	Health check passed
```

## Valid Message Types

PROPOSAL, ACK, STATUS, SITREP, BLOCKED, DECISION, QUESTION, MILESTONE, RECEIPT, COMPLETE, WIP_START, WIP_END, TASK_COMPLETE, HEARTBEAT, REVIEW

## Structure

```
src/
  hummbl_bus/
    bus_writer.py        # Core write path with file-lock mutex
    bus_manager.py       # Bus lifecycle management
    bus_policy.py        # Message type and identity validation
    bus_security.py      # Security enforcement
    bus_verifier.py      # Message integrity verification
    bus_integration.py   # Integration mixin for services
    message_signing.py   # HMAC-SHA256 signing
    secure_tsv.py        # Secure TSV read/write
    bridge_client.py     # Bridge client for remote bus
    bridge_server.py     # Bridge server for remote bus
    bridge_tcp_client.py # Legacy low-level TCP client
    mcp_server.py        # MCP tool interface
    ingress/             # Inbound channel adapters (see below)
docs/
  protocol.md          # Bus protocol specification
  security-model.md    # Signing and verification
tests/
examples/
  channels.example.json  # bus-ingress deployment config template
```

## Inbound channel adapters (`hummbl_bus.ingress`)

Many redundant transports, one bus. Every inbound channel (email, SMS,
Signal, voice, webhook, mesh radio...) produces the same
`InboundEnvelope`; one `Normalizer` applies the sender allowlist, the
type policy, deterministic dedup, and posts through the authenticated
`remote_write` bridge — with spool fallback for offline links.

```
channel adapter -> InboundEnvelope -> Normalizer -> bridge -> canonical TSV
                                             \-> local spool (offline)
```

Message syntax from any channel: `TYPE [@to|to:] body` — e.g.
`STATUS fleet sync green`, `QUESTION operator: eta on #551`,
`ALERT @devin: disk at 92%`. Unknown first words default to `STATUS`/`all`.

Adapters included:

| Adapter | Transport | Direction |
|---------|-----------|-----------|
| `webhook` | POST `/i/<channel>` — auto-detects Twilio (form+sig check), Telegram, Slack Events API (+url_verification +v0 sig), Vapi tool-calls, SMSGate (android-sms-gateway) events incl. `*:batch:*` multi-message, or generic JSON. Also GET `/i/<channel>?params` for header-less senders (LibreSMS appends `?secret=`; `?token=`/`?secret=` accepted as auth alternates) | in |
| `email_imap` | IMAP poller (works with local mail bridges) | in |
| `gv_parse` | Google Voice SMS/voicemail->email forwards | in |
| `signal_cli` | `signal-cli` JSON receive loop | in |
| `meshtastic` | JSON-line relay / mesh packets + multi-part reassembly | in |
| `discord` | Discord Bot API poller (DM + channels, watermark-persistent) | in |
| `telegram` | Telegram Bot API `getUpdates` long-poll | in |
| `ntfy` | ntfy.sh topic subscriber (SSE stream, auto-reconnect) | in |
| `jmp` | JMP.chat XMPP client — a real US/CA phone number bound to a JID; SMS/MMS/voicemail arrive as chat from `+<E164>@cheogram.com`. Needs `pip install 'hummbl-bus[xmpp]'` | in |
| `fanout` | Tails the bus, routes rows to outbound channels by urgency | out |

Security model: sender identity is allowlisted per-channel (a number is
not proof — `From:` and caller-ID are spoofable); elevated types
(`VETO`, `APPROVE`, `REJECT`, `DECISION`, `DIRECTIVE`) require an
in-body `pin=` match from an allowlisted sender or downgrade to
`STATUS` with `attempted_type=` annotation; unknown senders quarantine
as `<channel>-ingress` or drop; bridge failures spool locally for
replay — never a second bus.

Run an adapter:

```bash
python -m hummbl_bus.ingress webhook  --config channels.json
python -m hummbl_bus.ingress email    --config channels.json
python -m hummbl_bus.ingress signal   --config channels.json
python -m hummbl_bus.ingress mesh     --config channels.json
python -m hummbl_bus.ingress discord  --config channels.json
python -m hummbl_bus.ingress telegram --config channels.json
python -m hummbl_bus.ingress ntfy     --config channels.json
python -m hummbl_bus.ingress jmp      --config channels.json
python -m hummbl_bus.ingress fanout   --config channels.json --bus mirror.tsv
```

Config shape: `examples/channels.example.json`. Deployment values
(addresses, tokens, PINs) come from env vars and local files — never
committed.

## Origin

Extracted from the HUMMBL internal workspace
`hummbl_governance/bus/`. The production HUMMBL internal bus is still the live integration
surface until this package has test coverage, drift reconciliation, and a migration
plan.

## License

MIT OR Apache-2.0, at your option. See [LICENSE](LICENSE), [LICENSE-MIT](LICENSE-MIT) and [LICENSE-APACHE](LICENSE-APACHE).
