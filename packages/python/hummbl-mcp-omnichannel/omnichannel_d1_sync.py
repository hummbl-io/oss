import json
import logging
import os
import time
import urllib.error
import urllib.request

from state import GovernanceState

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("omnichannel-d1-sync")

REQUEST_TIMEOUT_SECONDS = 15


def _get_d1_config() -> tuple[str, str, str]:
    """Read Cloudflare D1 credentials from environment (fail closed if missing)."""
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    database_id = os.environ.get("CLOUDFLARE_D1_DATABASE_ID", "").strip()
    missing = [
        name
        for name, val in (
            ("CLOUDFLARE_API_TOKEN", token),
            ("CLOUDFLARE_ACCOUNT_ID", account_id),
            ("CLOUDFLARE_D1_DATABASE_ID", database_id),
        )
        if not val
    ]
    if missing:
        raise ValueError(
            f"Missing required Cloudflare D1 environment variables: {', '.join(missing)}"
        )
    return token, account_id, database_id


def run_d1_query(sql: str, params: list | None = None):
    token, account_id, database_id = _get_d1_config()
    url = (
        f"https://api.cloudflare.com/client/v4/accounts/{account_id}"
        f"/d1/database/{database_id}/query"
    )
    payload = json.dumps({"sql": sql, "params": params or []}).encode("utf-8")

    req = urllib.request.Request(url, data=payload, method="POST")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Content-Type", "application/json")

    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as response:  # nosec B310 - fixed Cloudflare API host
            data = json.loads(response.read().decode("utf-8"))
            if not data.get("success"):
                raise RuntimeError(f"D1 query failed: {data.get('errors')}")
            return data["result"][0].get("results", [])
    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"D1 API HTTP Error ({e.code}): {error_body}") from e
    except Exception as e:
        raise RuntimeError(f"D1 API request failed: {e}") from e


def sync_drafts(gov_state: GovernanceState):
    logger.info("Fetching new drafts from D1...")
    try:
        results = run_d1_query("SELECT * FROM drafts WHERE status='draft'")

        if not results:
            logger.debug("No new drafts found.")
            return

        for row in results:
            draft_id = row["id"]
            target = row["target"]
            urgency = row["urgency"]
            content = row["content"]

            logger.info("Syncing draft %s from D1...", draft_id)
            gov_state.create_draft(target=target, urgency=urgency, content=content)
            run_d1_query("UPDATE drafts SET status='synced' WHERE id = ?", [draft_id])
            logger.info("Draft %s successfully synced and marked in D1.", draft_id)

    except Exception as e:  # noqa: BLE001 - sync loop boundary: log and retry next tick
        logger.error("Error syncing from D1: %s", e)


def main():
    try:
        _token, account_id, _database_id = _get_d1_config()
    except ValueError as exc:
        logger.error("%s. Cannot sync D1.", exc)
        return

    gov_state = GovernanceState()
    logger.info(
        "Starting D1 to SQLite continuous sync loop for account %s...", account_id
    )

    while True:
        sync_drafts(gov_state)
        time.sleep(10)  # poll every 10 seconds


if __name__ == "__main__":
    main()
