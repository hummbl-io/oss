# Copyright 2024-2026 Reuben Bowlby
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Delegation Token -- HMAC-SHA256 or Ed25519 signed capability tokens for agent delegation.

Implements delegation capability tokens with cryptographic integrity,
expiry, binding to tasks/contracts, and least-privilege enforcement.

Supports two signing methods:
- HMAC-SHA256 (default, stdlib-only, shared-secret trust domain)
- Ed25519 (optional, requires cryptography>=42.0, public-key trust domain)

Usage (HMAC-SHA256):
    from hummbl_governance import DelegationToken, DelegationTokenManager
    from hummbl_governance.delegation import TokenBinding

    mgr = DelegationTokenManager(secret=b"my-secret")
    token = mgr.create_token(
        issuer="orchestrator",
        subject="worker-agent",
        ops_allowed=["read_data", "write_results"],
        binding=TokenBinding(task_id="task-1", contract_id="contract-1"),
    )

    valid, error = mgr.validate_token(token)

Usage (Ed25519):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    priv = Ed25519PrivateKey.generate()
    mgr = DelegationTokenManager(signing_method="ed25519", private_key=priv)
    token = mgr.create_token(...)
    # Verify with public key:
    valid = token.verify_ed25519_signature(priv.public_key().public_bytes_raw())

Stdlib-only by default. Ed25519 requires the [primitives] extra.
"""

from __future__ import annotations

import fnmatch
import hashlib
import hmac
import json
import logging
import math
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from hummbl_governance._types import (
    Caveat,
    DelegationToken,
    ResourceSelector,
    TokenBinding,
)
from hummbl_governance.errors import HummblError

logger = logging.getLogger(__name__)


# Error code shorthands — resolved from the unified HummblError enum.
E_TOKEN_INVALID = HummblError.TOKEN_INVALID.value
E_TOKEN_EXPIRED = HummblError.TOKEN_EXPIRED.value
E_BINDING_MISMATCH = HummblError.BINDING_MISMATCH.value
E_DCT_VIOLATION = HummblError.DCT_VIOLATION.value


class DelegationTokenManager:
    """Manager for creating and validating delegation tokens.

    Args:
        secret: HMAC secret bytes. If None, reads from HUMMBL_SIGNING_SECRET
            or DCT_SECRET env vars, or generates an ephemeral key.
            Used when signing_method="hmac_sha256" (default).
        signing_method: Signature scheme — "hmac_sha256" (default) or "ed25519".
        private_key: Ed25519 private key object (required when signing_method="ed25519").
            Must be an Ed25519PrivateKey from the cryptography package.
        public_key: Ed25519 public key bytes (32 bytes). Required for ed25519
            token validation. If None and signing_method="ed25519", validation
            will fail. Can be derived from private_key if the cryptography
            package is available.
    """

    def __init__(
        self,
        secret: bytes | None = None,
        signing_method: str = "hmac_sha256",
        private_key: Any = None,
        public_key: bytes | Any | None = None,
        revoked_token_ids: Iterable[str] | None = None,
    ):
        self._signing_method = signing_method
        self._revocation_lock = threading.Lock()
        self._revoked_tokens: set[str] = set(revoked_token_ids or ())
        self._rate_limit_counts: dict[tuple[str, str], int] = {}

        if signing_method == "ed25519":
            if private_key is None and public_key is None:
                raise ValueError(
                    "Ed25519 manager requires a private_key (for signing) or "
                    "a 32-byte public_key (for verifier-only mode)."
                )
            self._ed25519_private_key = private_key
            # Accept raw 32-byte public_key OR Ed25519PublicKey object; derive if private_key given.
            if public_key is not None and not isinstance(public_key, bytes):
                try:
                    from cryptography.hazmat.primitives.serialization import (
                        Encoding,
                        PublicFormat,
                    )
                    public_key = public_key.public_bytes(
                        encoding=Encoding.Raw,
                        format=PublicFormat.Raw,
                    )
                except Exception as exc:
                    raise ValueError(
                        f"public_key must be 32 raw bytes or an Ed25519PublicKey: {exc}"
                    ) from exc
            if public_key is None:
                try:
                    from cryptography.hazmat.primitives.serialization import (
                        Encoding,
                        PublicFormat,
                    )
                    public_key = private_key.public_key().public_bytes(
                        encoding=Encoding.Raw,
                        format=PublicFormat.Raw,
                    )
                except ImportError as exc:
                    raise ValueError(
                        "Ed25519 public key derivation requires the "
                        "'cryptography' package. Install with: "
                        "pip install 'hummbl-governance[primitives]'"
                    ) from exc
                except Exception as exc:
                    raise ValueError(
                        f"Failed to derive Ed25519 public key: {exc}. "
                        f"Provide public_key explicitly."
                    ) from exc
            if not isinstance(public_key, bytes) or len(public_key) != 32:
                raise ValueError("Ed25519 public_key must be exactly 32 raw bytes")
            self._ed25519_public_key = public_key
            self._secret = b""  # Not used for ed25519
        elif signing_method == "hmac_sha256":
            if secret is None:
                for var in ("HUMMBL_SIGNING_SECRET", "DCT_SECRET"):
                    secret_str = os.environ.get(var)
                    if secret_str:
                        secret = secret_str.encode("utf-8")
                        break
                if secret is None:
                    logger.warning(
                        "No signing secret configured, using ephemeral key. "
                        "Tokens will be invalid after process restart."
                    )
                    secret = os.urandom(32)
            elif not isinstance(secret, bytes) or len(secret) == 0:
                raise ValueError("secret must be non-empty bytes")
            self._secret = secret
            self._ed25519_private_key = None
            self._ed25519_public_key = None
        else:
            raise ValueError(
                f"Unsupported signing_method: {signing_method}. "
                f"Use 'hmac_sha256' or 'ed25519'."
            )

    def create_token(
        self,
        issuer: str,
        subject: str,
        ops_allowed: list[str],
        binding: TokenBinding,
        resource_selectors: list[ResourceSelector] | None = None,
        caveats: list[Caveat] | None = None,
        expiry_minutes: int | None = 120,
    ) -> DelegationToken:
        """Create a new signed delegation token.

        Args:
            issuer: Agent granting the capability.
            subject: Agent receiving the capability.
            ops_allowed: Permitted operations.
            binding: Task/contract binding.
            resource_selectors: Accessible resources (default: all).
            caveats: Constraints on use.
            expiry_minutes: Minutes until expiry (None = no expiry).

        Returns:
            Signed DelegationToken.
        """
        if type(issuer) is not str or not issuer:
            raise TypeError("issuer must be a non-empty exact string")
        if type(subject) is not str or not subject:
            raise TypeError("subject must be a non-empty exact string")
        if type(ops_allowed) is not list or not all(
            type(operation) is str and operation for operation in ops_allowed
        ):
            raise TypeError("ops_allowed must be a list of non-empty exact strings")
        if type(binding) is not TokenBinding:
            raise TypeError("binding must be an exact TokenBinding")
        if resource_selectors is not None and type(resource_selectors) is not list:
            raise TypeError("resource_selectors must be a list or None")
        if caveats is not None and type(caveats) is not list:
            raise TypeError("caveats must be a list or None")
        for caveat in caveats or []:
            problem = _caveat_problem(caveat)
            if problem is not None:
                raise ValueError(f"unenforceable caveat: {problem}")
        expiry = None
        if expiry_minutes is not None:
            if type(expiry_minutes) is bool or not isinstance(expiry_minutes, (int, float)):
                raise TypeError("expiry_minutes must be an int, float, or None")
            if not math.isfinite(expiry_minutes):
                raise ValueError("expiry_minutes must be a finite number")
            max_expiry_minutes = 365 * 24 * 60
            if expiry_minutes <= 0:
                raise ValueError("expiry_minutes must be positive")
            if expiry_minutes > max_expiry_minutes:
                raise ValueError(f"expiry_minutes must not exceed {max_expiry_minutes}")
            expiry_dt = datetime.now(timezone.utc) + timedelta(minutes=expiry_minutes)
            expiry = expiry_dt.isoformat().replace("+00:00", "Z")

        token = _normalized_token_snapshot(DelegationToken(
            token_id=str(uuid.uuid4()),
            issuer=issuer,
            subject=subject,
            resource_selectors=tuple(resource_selectors or []),
            ops_allowed=tuple(ops_allowed),
            caveats=tuple(caveats or []),
            expiry=expiry,
            binding=binding,
            signature="",
            signing_method=self._signing_method,
        ))

        if self._signing_method == "ed25519":
            if self._ed25519_private_key is None:
                raise ValueError(
                    "Cannot create tokens with a verifier-only Ed25519 manager "
                    "(no private_key configured)."
                )
            sig = _compute_ed25519_signature(token.to_dict(), self._ed25519_private_key)
        else:
            sig = _compute_signature(token.to_dict(), self._secret)

        return DelegationToken(
            token_id=token.token_id,
            issuer=token.issuer,
            subject=token.subject,
            resource_selectors=token.resource_selectors,
            ops_allowed=token.ops_allowed,
            caveats=token.caveats,
            expiry=token.expiry,
            binding=token.binding,
            signature=sig,
            signing_method=self._signing_method,
        )

    def issue(
        self,
        issuer: str,
        subject: str,
        operations: list[str],
        resources: list[str],
        *,
        expiry_minutes: int | None = 120,
        task_id: str = "default",
        contract_id: str = "default",
    ) -> DelegationToken:
        """Convenience alias for create_token with a simpler signature.

        Accepts ``operations`` and ``resources`` as plain lists and
        constructs the required TokenBinding and ResourceSelector objects
        internally. Matches the code examples shown on hummbl.io.

        Args:
            issuer: Agent granting the capability.
            subject: Agent receiving the capability.
            operations: Permitted operations (e.g. ["read", "summarize"]).
            resources: Accessible resource patterns (e.g. ["docs/*"]).
            expiry_minutes: Minutes until expiry (None = no expiry).
            task_id: Task binding ID (default "default").
            contract_id: Contract binding ID (default "default").

        Returns:
            Signed DelegationToken.
        """
        binding = TokenBinding(task_id=task_id, contract_id=contract_id)
        selectors = [
            ResourceSelector(resource_type="*", resource_id=r) for r in resources
        ]
        return self.create_token(
            issuer=issuer,
            subject=subject,
            ops_allowed=operations,
            binding=binding,
            resource_selectors=selectors,
            expiry_minutes=expiry_minutes,
        )

    def validate_token(
        self,
        token: DelegationToken,
        expected_task_id: str | None = None,
        expected_contract_id: str | None = None,
        expected_subject: str | None = None,
        expected_issuer: str | None = None,
    ) -> tuple[bool, str | None]:
        """Validate a delegation token.

        Returns:
            Tuple of (is_valid, error_code).
        """
        snapshot, error = self.authenticate_token(
            token,
            expected_task_id=expected_task_id,
            expected_contract_id=expected_contract_id,
            expected_subject=expected_subject,
            expected_issuer=expected_issuer,
        )
        return snapshot is not None, error

    def revoke_token(self, token_id: str) -> None:
        """Revoke a token ID so future authentications fail closed."""
        if type(token_id) is not str or not token_id:
            raise TypeError("token_id must be a non-empty exact string")
        with self._revocation_lock:
            self._revoked_tokens.add(token_id)

    def is_revoked(self, token_id: str) -> bool:
        """Check whether a token ID has been revoked."""
        with self._revocation_lock:
            return token_id in self._revoked_tokens

    def authenticate_token(
        self,
        token: DelegationToken,
        expected_task_id: str | None = None,
        expected_contract_id: str | None = None,
        expected_subject: str | None = None,
        expected_issuer: str | None = None,
    ) -> tuple[DelegationToken | None, str | None]:
        """Return a verified, detached token snapshot or fail closed.

        Normalization rejects container subclasses and non-JSON values before
        signature verification. Callers must enforce the returned snapshot,
        not the caller-owned token, to avoid verification/use races.
        """
        expected_values = (
            expected_task_id,
            expected_contract_id,
            expected_subject,
            expected_issuer,
        )
        if any(
            value is not None and (type(value) is not str or not value)
            for value in expected_values
        ):
            return None, E_BINDING_MISMATCH
        try:
            snapshot = _normalized_token_snapshot(token)
            if snapshot.signing_method != self._signing_method:
                return None, E_TOKEN_INVALID
            if self._signing_method == "ed25519":
                if not snapshot.verify_ed25519_signature(self._ed25519_public_key):
                    return None, E_TOKEN_INVALID
            else:
                if not snapshot.verify_signature(self._secret):
                    return None, E_TOKEN_INVALID
            if self.is_revoked(snapshot.token_id):
                return None, E_TOKEN_INVALID
            if snapshot.is_expired():
                return None, E_TOKEN_EXPIRED
            if expected_issuer is not None and snapshot.issuer != expected_issuer:
                return None, E_BINDING_MISMATCH
            if (
                expected_task_id is not None
                or expected_contract_id is not None
                or expected_subject is not None
            ):
                valid, error = self._validate_binding(
                    snapshot,
                    expected_task_id,
                    expected_contract_id,
                    expected_subject,
                )
                if not valid:
                    return None, error
        except Exception:
            logger.warning("Delegation token authentication failed closed", exc_info=True)
            return None, E_TOKEN_INVALID
        return snapshot, None

    @staticmethod
    def _validate_binding(
        token: DelegationToken,
        expected_task_id: str | None,
        expected_contract_id: str | None,
        expected_subject: str | None,
    ) -> tuple[bool, str | None]:
        """Validate token binding against expected values."""
        task_id = (
            expected_task_id
            if expected_task_id is not None
            else (token.binding.task_id if token.binding else "")
        )
        contract_id = (
            expected_contract_id
            if expected_contract_id is not None
            else (token.binding.contract_id if token.binding else "")
        )
        subject = expected_subject if expected_subject is not None else token.subject
        if not token.validate_binding(task_id, contract_id, subject):
            return False, E_BINDING_MISMATCH
        return True, None

    def check_least_privilege(
        self,
        token: DelegationToken,
        requested_op: str,
        allowed_tools: list[str] | None = None,
        denied_tools: list[str] | None = None,
        *,
        requested_resource: str | None = None,
        resource_type: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> tuple[bool, str | None]:
        """Check if requested operation complies with least privilege,
        resource selectors, and token caveats.

        Returns:
            Tuple of (is_allowed, error_code).
        """
        if type(requested_op) is not str or not requested_op:
            return False, E_DCT_VIOLATION
        if requested_resource is not None and (
            type(requested_resource) is not str or not requested_resource
        ):
            return False, E_DCT_VIOLATION
        if resource_type is not None and (
            type(resource_type) is not str or not resource_type
        ):
            return False, E_DCT_VIOLATION
        for tools in (allowed_tools, denied_tools):
            if tools is not None and (
                type(tools) is not list
                or not all(type(tool) is str and tool for tool in tools)
            ):
                return False, E_DCT_VIOLATION
        snapshot, error = self.authenticate_token(token)
        if snapshot is None:
            return False, error
        if requested_op not in snapshot.ops_allowed:
            return False, E_DCT_VIOLATION
        if allowed_tools is not None and requested_op not in allowed_tools:
            return False, E_DCT_VIOLATION
        if denied_tools is not None and requested_op in denied_tools:
            return False, E_DCT_VIOLATION
        if snapshot.resource_selectors:
            if requested_resource is None:
                return False, E_DCT_VIOLATION
            matched = False
            for sel in snapshot.resource_selectors:
                type_ok = (
                    sel.resource_type == "*"
                    or (resource_type is not None and sel.resource_type == resource_type)
                )
                id_ok = fnmatch.fnmatchcase(requested_resource, sel.resource_id)
                if type_ok and id_ok:
                    matched = True
                    break
            if not matched:
                return False, E_DCT_VIOLATION
        caveat_ok, caveat_err = self._evaluate_caveats(snapshot, context)
        if not caveat_ok:
            return False, caveat_err
        return True, None

    def _evaluate_caveats(
        self, snapshot: DelegationToken, context: dict[str, Any] | None
    ) -> tuple[bool, str | None]:
        """Enforce structured token caveats fail-closed without burning rate limits on denial."""
        ctx = context if isinstance(context, dict) else {}
        now = datetime.now(timezone.utc)
        # One entry per distinct counter key, holding the strictest limit set on it.
        rate_limits: dict[tuple[str, str], int] = {}
        for caveat in snapshot.caveats:
            # A caveat this code cannot enforce must deny, not pass: tokens can
            # reach evaluation without create_token's checks (deserialized, or
            # issued by an older version).
            if _caveat_problem(caveat) is not None:
                return False, (
                    E_TOKEN_EXPIRED if getattr(caveat, "type", None) == "TIME_BOUND"
                    else E_DCT_VIOLATION
                )
            params = caveat.parameters
            if caveat.type == "TIME_BOUND":
                if now > _time_bound_cutoff(params):
                    return False, E_TOKEN_EXPIRED
            elif caveat.type == "APPROVAL_REQUIRED":
                receipt = ctx.get("approval_receipt")
                if not (ctx.get("approved") is True or (isinstance(receipt, dict) and bool(receipt))):
                    return False, E_DCT_VIOLATION
            elif caveat.type == "AUDIT_REQUIRED":
                if ctx.get("audit_logged") is not True:
                    return False, E_DCT_VIOLATION
            elif caveat.type == "RATE_LIMIT":
                key = (snapshot.token_id, caveat.caveat_id)
                max_calls = params["max_calls"]
                rate_limits[key] = min(max_calls, rate_limits.get(key, max_calls))
        if rate_limits:
            with self._revocation_lock:
                # Validate every limit against the same proposed count before
                # committing, then move each distinct key by exactly one: an
                # authorization is one call, however many caveats share its key.
                for key, max_calls in rate_limits.items():
                    if self._rate_limit_counts.get(key, 0) >= max_calls:
                        return False, E_DCT_VIOLATION
                for key in rate_limits:
                    self._rate_limit_counts[key] = self._rate_limit_counts.get(key, 0) + 1
        return True, None


_TIME_BOUND_KEYS = ("not_after", "expires_at")


def _time_bound_cutoff(params: dict[str, Any]) -> datetime:
    """Return the cutoff of a TIME_BOUND caveat already checked by _caveat_problem."""
    value = next(params[k] for k in _TIME_BOUND_KEYS if params.get(k))
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _caveat_problem(caveat: Any) -> str | None:
    """Say why a caveat cannot be enforced, or return None if it can.

    Enforcement is fail-closed, so a caveat that would otherwise be skipped
    is a defect, not a no-op: a TIME_BOUND without a usable cutoff, a
    RATE_LIMIT without a positive integer max_calls (for example "3" or
    max_per_hour, which nothing reads), or a type this code does not know.
    """
    if type(caveat) is not Caveat:
        return "caveats must be exact Caveat instances"
    params = caveat.parameters
    if not isinstance(params, dict):
        return f"{caveat.caveat_id!r}: parameters must be a dict"
    if caveat.type == "TIME_BOUND":
        raw = next((params[k] for k in _TIME_BOUND_KEYS if params.get(k)), None)
        if raw is None:
            return f"{caveat.caveat_id!r}: TIME_BOUND needs not_after or expires_at"
        try:
            cutoff = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            return f"{caveat.caveat_id!r}: TIME_BOUND cutoff is not an ISO 8601 time"
        if cutoff.tzinfo is None or cutoff.utcoffset() is None:
            return f"{caveat.caveat_id!r}: TIME_BOUND cutoff must include a timezone"
        return None
    if caveat.type == "RATE_LIMIT":
        max_calls = params.get("max_calls")
        if type(max_calls) is not int or max_calls < 1:
            return f"{caveat.caveat_id!r}: RATE_LIMIT needs an integer max_calls of at least 1"
        return None
    if caveat.type in ("APPROVAL_REQUIRED", "AUDIT_REQUIRED"):
        return None
    return f"{caveat.caveat_id!r}: unknown caveat type {caveat.type!r}"


def _compute_signature(data: dict[str, Any], secret: bytes) -> str:
    """Compute HMAC-SHA256 signature for token data."""
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hmac.new(secret, canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def _compute_ed25519_signature(data: dict[str, Any], private_key: Any) -> str:
    """Compute Ed25519 signature for token data.

    Requires the cryptography package (install with hummbl-governance[primitives]).
    """
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
        )
    except ImportError as exc:
        raise ImportError(
            "Ed25519 signing requires the 'cryptography' package. "
            "Install with: pip install hummbl-governance[primitives]"
        ) from exc
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    sig = private_key.sign(canonical.encode("utf-8"))
    return sig.hex()


def _normalized_token_snapshot(token: DelegationToken) -> DelegationToken:
    """Copy a token into exact built-in types before it crosses the trust boundary."""
    if type(token) is not DelegationToken:
        raise TypeError("token must be an exact DelegationToken")
    for name in ("token_id", "issuer", "subject", "signature"):
        if type(getattr(token, name)) is not str:
            raise TypeError(f"{name} must be a string")
    if token.expiry is not None and type(token.expiry) is not str:
        raise TypeError("expiry must be a string or None")
    if type(token.ops_allowed) is not tuple or not all(
        type(operation) is str for operation in token.ops_allowed
    ):
        raise TypeError("ops_allowed must be a tuple of strings")
    if type(token.resource_selectors) is not tuple:
        raise TypeError("resource_selectors must be a tuple")
    if type(token.caveats) is not tuple:
        raise TypeError("caveats must be a tuple")

    binding = token.binding
    if binding is not None:
        if type(binding) is not TokenBinding:
            raise TypeError("binding must be an exact TokenBinding")
        if type(binding.task_id) is not str or type(binding.contract_id) is not str:
            raise TypeError("binding values must be strings")
        binding = TokenBinding(binding.task_id, binding.contract_id)

    selectors: list[ResourceSelector] = []
    for selector in token.resource_selectors:
        if type(selector) is not ResourceSelector:
            raise TypeError("resource selector must be an exact ResourceSelector")
        if type(selector.resource_type) is not str or type(selector.resource_id) is not str:
            raise TypeError("resource selector identifiers must be strings")
        constraints = _copy_plain_json(selector.constraints, "resource selector constraints")
        if type(constraints) is not dict:
            raise TypeError("resource selector constraints must be a dictionary")
        selectors.append(
            ResourceSelector(
                resource_type=selector.resource_type,
                resource_id=selector.resource_id,
                constraints=constraints,
            )
        )

    caveats: list[Caveat] = []
    for caveat in token.caveats:
        if type(caveat) is not Caveat:
            raise TypeError("caveat must be an exact Caveat")
        if type(caveat.caveat_id) is not str or type(caveat.type) is not str:
            raise TypeError("caveat identifiers must be strings")
        parameters = _copy_plain_json(caveat.parameters, "caveat parameters")
        if type(parameters) is not dict:
            raise TypeError("caveat parameters must be a dictionary")
        caveats.append(Caveat(caveat.caveat_id, caveat.type, parameters))

    return DelegationToken(
        token_id=token.token_id,
        issuer=token.issuer,
        subject=token.subject,
        resource_selectors=tuple(selectors),
        ops_allowed=tuple(token.ops_allowed),
        caveats=tuple(caveats),
        expiry=token.expiry,
        binding=binding,
        signature=token.signature,
        signing_method=token.signing_method,
    )


def _copy_plain_json(value: Any, path: str) -> Any:
    """Return a detached exact-type JSON value, rejecting dynamic subclasses."""
    if value is None or type(value) in {str, bool, int}:
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError(f"{path} contains a non-finite float")
        return value
    if type(value) is list:
        return [_copy_plain_json(item, f"{path}[]") for item in value]
    if type(value) is dict:
        copied: dict[str, Any] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise TypeError(f"{path} contains a non-string key")
            copied[key] = _copy_plain_json(item, f"{path}.{key}")
        return copied
    raise TypeError(f"{path} contains unsupported type {type(value).__name__}")
