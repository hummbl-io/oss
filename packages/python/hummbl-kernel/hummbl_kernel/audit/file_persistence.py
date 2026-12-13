"""
Mission Mode Kernel Audit Trail Persistence

Implements file-based persistence for audit trails with HMAC signing for integrity verification.
"""

import hashlib
import hmac
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any

_SAFE_AUDIT_TRAIL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class AuditTrailPersistence:
    """
    File-based persistence for audit trails with HMAC signing.

    Audit trails are stored as JSON files with HMAC signatures for integrity verification.
    Files are organized by mission_id in a dedicated audit_trails directory.
    """

    def __init__(self, base_dir: str = "_state/audit_trails", signing_key: str | None = None):
        """
        Initialize audit trail persistence.

        Args:
            base_dir: Base directory for audit trail storage
            signing_key: Optional HMAC signing key (defaults to environment variable)
        """
        self.base_dir = Path(base_dir)
        self.signing_key = signing_key or os.environ.get("MISSION_MODE_SIGNING_KEY")
        if not self.signing_key:
            raise ValueError(
                "AuditTrailPersistence requires a signing key. "
                "Pass signing_key= or set MISSION_MODE_SIGNING_KEY env var. "
                "Do not use a hardcoded default key."
            )

        # Create base directory if it doesn't exist
        self.base_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"Audit trail persistence initialized: {self.base_dir}")

    def _get_audit_trail_path(self, audit_trail_id: str) -> Path:
        """Get confined file path for an audit trail."""
        if (
            not isinstance(audit_trail_id, str)
            or not _SAFE_AUDIT_TRAIL_ID_RE.fullmatch(audit_trail_id)
            or ".." in audit_trail_id
        ):
            raise ValueError("Invalid audit_trail_id")
        base_root = self.base_dir.resolve()
        candidate = (base_root / f"{audit_trail_id}.json").resolve()
        if candidate.parent != base_root:
            raise ValueError("Invalid audit_trail_id")
        return candidate

    def _fsync_directory(self, directory: Path) -> bool:
        """Persist directory-entry updates on platforms that support it."""
        if os.name == "nt":
            return True
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        try:
            fd = os.open(directory, flags)
        except OSError as e:
            logger.warning(f"Failed to open directory for fsync: {e}")
            return False
        try:
            os.fsync(fd)
        except OSError as e:
            logger.warning(f"Failed to fsync directory: {e}")
            return False
        finally:
            os.close(fd)
        return True

    def _compute_hmac(self, data: str) -> str:
        """Compute HMAC-SHA256 signature for data"""
        return hmac.new(
            self.signing_key.encode(),
            data.encode(),
            hashlib.sha256,
        ).hexdigest()

    def _sign_audit_trail(self, audit_trail: dict[str, Any]) -> dict[str, Any]:
        """Add HMAC signature to audit trail"""
        # Serialize without signature field
        audit_trail_copy = audit_trail.copy()
        if "signature" in audit_trail_copy:
            del audit_trail_copy["signature"]

        audit_trail_json = json.dumps(audit_trail_copy, sort_keys=True)
        signature = self._compute_hmac(audit_trail_json)

        audit_trail["signature"] = signature
        return audit_trail

    def _verify_signature(self, audit_trail: dict[str, Any]) -> bool:
        """Verify HMAC signature of audit trail"""
        if not isinstance(audit_trail, dict) or "signature" not in audit_trail:
            logger.warning("Audit trail missing signature")
            return False

        stored_signature = audit_trail["signature"]
        if not isinstance(stored_signature, str):
            logger.warning("Audit trail signature is not a string")
            return False
        audit_trail_copy = audit_trail.copy()
        del audit_trail_copy["signature"]

        audit_trail_json = json.dumps(audit_trail_copy, sort_keys=True)
        computed_signature = self._compute_hmac(audit_trail_json)

        try:
            is_valid = hmac.compare_digest(
                stored_signature.encode("utf-8", errors="surrogateescape"),
                computed_signature.encode("utf-8", errors="surrogateescape"),
            )
        except UnicodeEncodeError:
            logger.warning("Audit trail signature contains unencodable characters")
            return False
        if not is_valid:
            logger.warning("Audit trail signature verification failed")

        return is_valid

    def save_audit_trail(self, audit_trail: dict[str, Any]) -> bool:
        """
        Save audit trail to disk with HMAC signature.

        Args:
            audit_trail: Audit trail dictionary

        Returns:
            True if save successful, False otherwise
        """
        try:
            if not isinstance(audit_trail, dict):
                logger.error("Audit trail must be a dict")
                return False
            audit_trail_id = audit_trail.get("audit_trail_id")
            if not isinstance(audit_trail_id, str) or not audit_trail_id:
                logger.error("Audit trail missing audit_trail_id")
                return False

            # Validate destination path before signing/writing
            file_path = self._get_audit_trail_path(audit_trail_id)

            # Sign the audit trail
            signed_trail = self._sign_audit_trail(audit_trail)

            # Atomic UTF-8 write with fsync. mkstemp gives an unpredictable
            # O_EXCL name so a planted symlink at a predictable .tmp path
            # cannot redirect the write outside base_dir.
            tmp_fd, tmp_name = tempfile.mkstemp(
                dir=file_path.parent, prefix=file_path.name + ".", suffix=".tmp"
            )
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
                    json.dump(signed_trail, f, indent=2)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, file_path)
                if not self._fsync_directory(file_path.parent):
                    return False
            except BaseException:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise

            logger.info(f"Saved audit trail: {audit_trail_id}")
            return True

        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as e:
            logger.error(f"Failed to save audit trail: {e}")
            return False

    def load_audit_trail(self, audit_trail_id: str) -> dict[str, Any] | None:
        """
        Load audit trail from disk with signature verification.

        Args:
            audit_trail_id: Audit trail identifier

        Returns:
            Audit trail dictionary if found and valid, None otherwise
        """
        try:
            file_path = self._get_audit_trail_path(audit_trail_id)

            if not file_path.exists():
                logger.warning(f"Audit trail file not found: {audit_trail_id}")
                return None

            with open(file_path, "r", encoding="utf-8") as f:
                audit_trail = json.load(f)

            if not isinstance(audit_trail, dict):
                logger.error(f"Audit trail root is not an object: {audit_trail_id}")
                return None

            if audit_trail.get("audit_trail_id") != audit_trail_id:
                logger.error(f"Audit trail id mismatch: {audit_trail_id}")
                return None

            # Verify signature
            if not self._verify_signature(audit_trail):
                logger.error(f"Invalid signature for audit trail: {audit_trail_id}")
                return None

            logger.info(f"Loaded audit trail: {audit_trail_id}")
            return audit_trail

        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as e:
            logger.error(f"Failed to load audit trail: {e}")
            return None

    def list_audit_trails(self, mission_id: str | None = None) -> list[str]:
        """
        List audit trail IDs, optionally filtered by mission_id.

        Args:
            mission_id: Optional mission ID filter

        Returns:
            List of audit trail IDs
        """
        audit_trail_ids = []

        for file_path in self.base_dir.glob("*.json"):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    audit_trail = json.load(f)
                if not isinstance(audit_trail, dict):
                    continue

                # Filter by mission_id if provided
                if mission_id is None or audit_trail.get("mission_id") == mission_id:
                    audit_trail_ids.append(audit_trail.get("audit_trail_id"))

            except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as e:
                logger.warning(f"Failed to read audit trail file {file_path}: {e}")

        return audit_trail_ids

    def get_audit_trail_stats(self) -> dict[str, Any]:
        """
        Get statistics about stored audit trails.

        Returns:
            Dictionary with statistics
        """
        total_files = 0
        total_size_bytes = 0
        mission_counts: dict[str, int] = {}

        for file_path in self.base_dir.glob("*.json"):
            try:
                total_files += 1
                total_size_bytes += file_path.stat().st_size

                with open(file_path, "r", encoding="utf-8") as f:
                    audit_trail = json.load(f)
                if not isinstance(audit_trail, dict):
                    continue
                mission_id = audit_trail.get("mission_id", "unknown")
                mission_counts[mission_id] = mission_counts.get(mission_id, 0) + 1

            except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as e:
                logger.warning(f"Failed to read audit trail file {file_path}: {e}")

        return {
            "total_audit_trails": total_files,
            "total_size_bytes": total_size_bytes,
            "total_size_mb": round(total_size_bytes / (1024 * 1024), 2),
            "mission_counts": mission_counts,
            "base_dir": str(self.base_dir),
        }


# Singleton instance for use across the application
_persistence_instance: AuditTrailPersistence | None = None


def get_persistence(
    base_dir: str = "_state/audit_trails", signing_key: str | None = None
) -> AuditTrailPersistence:
    """
    Get singleton persistence instance.

    Args:
        base_dir: Base directory for audit trail storage
        signing_key: Optional HMAC signing key

    Returns:
        AuditTrailPersistence instance
    """
    global _persistence_instance

    if _persistence_instance is None:
        _persistence_instance = AuditTrailPersistence(base_dir, signing_key)

    return _persistence_instance
