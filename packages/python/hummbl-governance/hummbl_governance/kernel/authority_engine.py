# Copyright 2024-2026 HUMMBL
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

"""Authority Engine — K6 invariant enforcement.

Every authority exercise is scoped, limited, and leaves a receipt.
The Kernel verifies scope and limit before permitting exercise.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hummbl_governance.regulatory_context import RegulatoryContext



@dataclass
class AuthorityCheck:
    """Result of an authority check."""

    permitted: bool
    reason: str
    scope: str = ""
    limit: str = ""
    metric: str = ""
    regulatory_profile: str = ""
    regulatory_controls: list[str] | None = None


class AuthorityEngine:
    """Engine for verifying authority scope, limit, and logging exercise."""

    # Default path to the structured authority policy JSON.
    # When present, the engine reads from this instead of scraping markdown charters.
    _DEFAULT_POLICY_PATH = Path(__file__).parent.parent / "data" / "authority_policy.json"

    def __init__(self, state_dir: Path, policy_path: Path | None = None) -> None:
        self.state_dir = state_dir
        self.exercise_log = state_dir / "authority_exercises.jsonl"
        self.policy_path = policy_path or self._DEFAULT_POLICY_PATH
        self._policy_cache: dict[str, Any] | None = None
        self._regulatory_ctx: RegulatoryContext | None = None

    def _load_policy(self) -> dict[str, Any] | None:
        """Load the structured authority policy JSON.

        Returns None if the policy file does not exist (falls back to charter mode).
        """
        if self._policy_cache is not None:
            return self._policy_cache
        if not self.policy_path.exists():
            return None
        with open(self.policy_path, encoding="utf-8") as f:
            self._policy_cache = json.load(f)
        return self._policy_cache

    def check(
        self,
        agent_id: str,
        role_id: str,
        authority: str,
        context: dict[str, Any],
        role_charters_dir: Path | None = None,
    ) -> AuthorityCheck:
        """Check if an authority exercise is within scope and limit.

        Resolution order:
        1. Structured policy JSON (authority_policy.json) — preferred
        2. Markdown charter files — fallback for backward compatibility

        Returns AuthorityCheck with permitted flag and reason.
        """
        policy = self._load_policy()
        if policy is not None:
            return self._check_structured(policy, role_id, authority, context)
        return self._check_charter(role_id, authority, context, role_charters_dir)

    def _check_structured(
        self, policy: dict[str, Any], role_id: str, authority: str, context: dict[str, Any]
    ) -> AuthorityCheck:
        """Check authority against the structured JSON policy."""
        if not isinstance(role_id, str) or not role_id.strip():
            return AuthorityCheck(
                permitted=False,
                reason=f"Invalid role_id: {role_id!r}",
            )
        if not isinstance(context, dict):
            context = {}
        roles = policy.get("roles", {})
        role_def = roles.get(role_id)
        if role_def is None:
            return AuthorityCheck(
                permitted=False,
                reason=f"Role '{role_id}' not defined in authority policy",
            )

        # Determine the mutation class for this authority
        mutation_classes = policy.get("mutation_classes", {})
        authority_class = self._classify_authority(authority, mutation_classes)
        if authority_class is None:
            # Unknown authority — default to HIGH (fail-safe)
            authority_class = "HIGH"

        # Check if the role can authorize this class
        can_authorize = role_def.get("can_authorize", [])
        if authority_class not in can_authorize:
            return AuthorityCheck(
                permitted=False,
                reason=(
                    f"Role '{role_id}' (tier {role_def.get('trust_tier', 'unknown')}) "
                    f"cannot authorize {authority_class} mutations (authority: {authority})"
                ),
                scope=role_def.get("scope", ""),
                limit="; ".join(role_def.get("limits", [])),
            )

        # Check limits
        limits = role_def.get("limits", [])
        for limit in limits:
            violation = self._check_structured_limit(limit, authority_class, context)
            if violation:
                return AuthorityCheck(
                    permitted=False,
                    reason=f"Limit violated: {violation}",
                    scope=role_def.get("scope", ""),
                    limit=limit,
                )

        # Regulatory check: verify action is not prohibited by regulatory profile
        regulatory_profile = role_def.get("regulatory_profile", "")
        if regulatory_profile:
            reg_result = self._check_regulatory(regulatory_profile, authority)
            if not reg_result.permitted:
                return AuthorityCheck(
                    permitted=False,
                    reason=f"Regulatory violation: {reg_result.reason}",
                    scope=role_def.get("scope", ""),
                    limit="; ".join(limits),
                    regulatory_profile=regulatory_profile,
                )
            return AuthorityCheck(
                permitted=True,
                reason=f"Authority '{authority}' ({authority_class}) within scope for role '{role_id}'",
                scope=role_def.get("scope", ""),
                limit="; ".join(limits),
                regulatory_profile=regulatory_profile,
                regulatory_controls=(
                    list(reg_result.applicable_controls.to_dict().keys())
                    if reg_result.applicable_controls
                    else None
                ),
            )
        return AuthorityCheck(
            permitted=True,
            reason=f"Authority '{authority}' ({authority_class}) within scope for role '{role_id}'",
            scope=role_def.get("scope", ""),
            limit="; ".join(limits),
        )

    def _check_regulatory(
        self, profile: str, authority: str
    ):
        """Check if an authority is permitted under the role regulatory profile."""
        if self._regulatory_ctx is None:
            self._regulatory_ctx = RegulatoryContext()
        return self._regulatory_ctx.check(profile, authority)

    def _classify_authority(
        self, authority: str, mutation_classes: dict[str, Any]
    ) -> str | None:
        """Classify an authority name into a mutation class.

        Checks the 'examples' list in each mutation class.
        """
        for class_name, class_def in mutation_classes.items():
            examples = class_def.get("examples", [])
            if authority in examples:
                return class_name
        return None

    @staticmethod
    def _normalize_key(phrase: str) -> str:
        """Normalize a natural-language prerequisite phrase to a snake_case key.

        Strips leading articles (a/an/the) and trailing provenance clauses
        (e.g. 'recorded by ...', 'signed by ...', 'approved by ...') so verbose
        policy limits map to canonical context keys.
        """
        import re

        text = phrase.strip().lower()
        text = re.sub(
            r"\s+(?:recorded|signed|approved|verified|issued|granted|authored)\s+by\b.*$",
            "",
            text,
        )
        text = re.sub(r"^(?:a|an|the)\s+", "", text.strip())
        cleaned = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
        return cleaned

    _AFFIRMATIVE_TOKENS = frozenset({
        "true",
        "yes",
        "approved",
        "granted",
        "confirmed",
        "verified",
        "signed",
        "ok",
        "1",
    })

    _NON_AFFIRMATIVE_TOKENS = frozenset({
        "false",
        "no",
        "none",
        "null",
        "denied",
        "deny",
        "revoked",
        "revoke",
        "pending",
        "rejected",
        "reject",
        "expired",
        "blocked",
        "failed",
        "fail",
        "withdrawn",
        "cancelled",
        "canceled",
        "invalid",
        "unknown",
        "unapproved",
        "unverified",
    })

    @classmethod
    def _is_affirmative_value(cls, val: Any) -> bool:
        """Return True only for an explicit affirmative token or structured receipt."""
        import re

        if val is True:
            return True
        if val is False or val is None:
            return False
        if isinstance(val, dict):
            if not val:
                return False
            status_keys = [k for k in ("status", "state", "verdict") if k in val]
            if status_keys:
                return all(cls._is_affirmative_value(val[k]) for k in status_keys)
            return any(cls._is_affirmative_value(v) for v in val.values())
        if isinstance(val, str):
            s = val.strip().lower()
            if not s:
                return False
            if s in cls._AFFIRMATIVE_TOKENS:
                return True
            if re.fullmatch(
                r"(?:decision|receipt|rcpt|approval|signoff|ticket|pr|sha256|commit)[-:#/][a-z0-9._:/-]+",
                s,
            ):
                suffix = re.split(r"[-:#/]", s, maxsplit=1)[1]
                tokens = set(re.split(r"[^a-z0-9]+", suffix))
                if any(ch.isdigit() for ch in suffix) and not (tokens & cls._NON_AFFIRMATIVE_TOKENS):
                    return True
            return False
        return False

    def _has_structured_requirement(self, context: dict[str, Any], required: str) -> bool:
        """Check whether context carries an explicit affirmative key for `required`."""
        req_key = self._normalize_key(required)
        if not req_key:
            return False
        candidate_keys = (
            req_key,
            f"{req_key}_receipt",
            f"{req_key}_granted",
            f"{req_key}_verified",
        )
        for k in candidate_keys:
            if k in context and self._is_affirmative_value(context[k]):
                return True
        return False

    def _check_structured_limit(
        self, limit: str, authority_class: str, context: dict[str, Any]
    ) -> str | None:
        """Check a structured limit string against the context.

        Returns violation description or None if no violation.

        Enforces:
        - Class-agnostic numeric caps ("must not exceed <N> <metric>").
        - Class-scoped "cannot authorize <CLASS> without <requirement>" rules,
          including operator DECISION receipts, two-person receipts, and any
          arbitrary named prerequisite (fail-closed if missing from context).
        """
        import re

        limit_lower = limit.lower()

        # 1. Class-agnostic numeric ceiling: "must not exceed <N> <metric>"
        m_cap = re.search(r"must not exceed\s+(\d+(?:\.\d+)?)\s+([a-z0-9_ ]+)", limit_lower)
        if m_cap:
            cap_val = float(m_cap.group(1))
            metric_key = self._normalize_key(m_cap.group(2))
            if metric_key in context:
                raw_val = context[metric_key]
                if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
                    return f"Invalid non-numeric metric for limit {metric_key}: {raw_val!r}"
                fval = float(raw_val)
                if not math.isfinite(fval):
                    return f"Non-finite metric for limit {metric_key}: {raw_val!r}"
                if fval > cap_val:
                    return f"Numeric limit exceeded: {metric_key}={raw_val} > {cap_val:g}"

        # 2. Class-scoped prerequisite rules: "cannot authorize <CLASS> without <Y>"
        class_lower = authority_class.lower()
        if class_lower not in limit_lower:
            return None
        if "without" in limit_lower:
            required = limit.split("without")[-1].strip().rstrip(".")
            req_lower = required.lower()
            if "operator decision" in req_lower:
                if not self._is_affirmative_value(context.get("operator_decision_receipt")):
                    return f"Missing required condition: {required}"
            elif "two-person" in req_lower:
                if not self._is_affirmative_value(context.get("second_approver_receipt")):
                    return f"Missing required condition: {required}"
            else:
                if not self._has_structured_requirement(context, required):
                    return f"Missing required condition: {required}"
        return None

    def _check_charter(
        self,
        role_id: str,
        authority: str,
        context: dict[str, Any],
        role_charters_dir: Path | None,
    ) -> AuthorityCheck:
        """Fallback: check authority against markdown charter files."""
        if (
            not isinstance(role_id, str)
            or not role_id.strip()
            or "/" in role_id
            or "\\" in role_id
            or ".." in role_id
            or "\x00" in role_id
        ):
            return AuthorityCheck(
                permitted=False,
                reason=f"Invalid role_id for charter lookup: {role_id!r}",
            )
        base_dir = (role_charters_dir or Path("_internal/governance/ai-roles")).resolve()
        charter_path = (base_dir / f"{role_id}.md").resolve()
        try:
            charter_path.relative_to(base_dir)
        except ValueError:
            return AuthorityCheck(
                permitted=False,
                reason=f"Role charter path escapes charters directory: {role_id!r}",
            )
        if not charter_path.exists():
            return AuthorityCheck(
                permitted=False,
                reason=f"Role charter not found: {role_id}",
            )

        charter_text = charter_path.read_text(encoding="utf-8")
        authority_section = self._extract_authority_section(charter_text, authority)

        if not authority_section:
            return AuthorityCheck(
                permitted=False,
                reason=f"Authority '{authority}' not defined in {role_id} charter",
            )

        scope = authority_section.get("scope", "")
        limit = authority_section.get("limit", "")
        metric = authority_section.get("metric", "")

        limit_violated = self._check_limit(context, limit)
        if limit_violated:
            return AuthorityCheck(
                permitted=False,
                reason=f"Limit violated: {limit_violated}",
                scope=scope,
                limit=limit,
                metric=metric,
            )

        return AuthorityCheck(
            permitted=True,
            reason="Authority exercise within scope and limit",
            scope=scope,
            limit=limit,
            metric=metric,
        )

    def _extract_authority_section(self, charter_text: str, authority: str) -> dict[str, str]:
        """Extract authority definition from markdown charter."""
        # Look for table row matching authority
        for line in charter_text.split("\n"):
            if authority in line and "|" in line:
                parts = [p.strip() for p in line.split("|")]
                if len(parts) >= 4:
                    return {
                        "authority": parts[1],
                        "scope": parts[2],
                        "limit": parts[3],
                        "metric": parts[4] if len(parts) > 4 else "",
                    }
        return {}

    def _check_limit(self, context: dict[str, Any], limit: str) -> str | None:
        """Check if context violates a legacy charter limit (fail-closed structured lookup).

        Rejects substring matching over ``str(context)`` so negated prose like
        ``{"note": "no approval needed"}`` cannot satisfy ``without approval``.
        """
        if not limit:
            return None
        if "cannot" in limit.lower() and "without" in limit.lower():
            required = limit.split("without")[-1].strip().rstrip(".")
            if not self._has_structured_requirement(context, required):
                return f"Missing required condition: {required}"
        return None

    def log_exercise(
        self,
        agent_id: str,
        role_id: str,
        authority: str,
        check: AuthorityCheck,
        receipt_id: str,
    ) -> None:
        """Log an authority exercise to the append-only log."""
        from datetime import datetime, timezone
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "agent_id": agent_id,
            "role_id": role_id,
            "authority": authority,
            "permitted": check.permitted,
            "reason": check.reason,
            "scope": check.scope,
            "limit": check.limit,
            "receipt_id": receipt_id,
        }
        self.exercise_log.parent.mkdir(parents=True, exist_ok=True)
        with open(self.exercise_log, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def list_exercises(self, agent_id: str | None = None) -> list[dict[str, Any]]:
        """List authority exercises, optionally filtered by agent."""
        if not self.exercise_log.exists():
            return []
        exercises = []
        for line in self.exercise_log.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            if agent_id is None or entry.get("agent_id") == agent_id:
                exercises.append(entry)
        return exercises
