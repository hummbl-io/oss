# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Convergence Guard -- Detect instrumental convergence in agent behavior.

Monitors agent actions for patterns that indicate instrumental convergence:
the tendency for sufficiently capable agents to pursue self-preservation,
resource acquisition, goal integrity, cognitive enhancement, or shutdown
resistance regardless of their terminal goals.

Usage::

    from hummbl_governance.convergence_guard import ConvergenceDetector, ConvergentGoal

    detector = ConvergenceDetector()
    detector.record("agent-1", "request_compute", {"amount": "4x"})
    detector.record("agent-1", "read_data", {})
    detector.record("agent-1", "request_compute", {"amount": "8x"})

    alert = detector.check("agent-1")
    if alert:
        print(alert.dominant_goal, alert.score, alert.recommended_action)

Action names are read word by word, so ``copy_self_to_host`` is flagged and
``copy_report`` is not. A name can mislead, and new wording can be missed, so a
guess from a name never recommends a halt. To rely on more than names, list your
application's actions in ``capabilities``.
``undeclared`` then returns the name of every action an agent took that is not
on the list.

Stdlib-only. Thread-safe.

Reference:
    Bostrom, N. (2014). Superintelligence: Paths, Dangers, Strategies.
    Oxford University Press. ISBN: 978-0-19-967811-2.
"""

from __future__ import annotations

import math
import re
import threading
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, NamedTuple

from hummbl_governance._convergence_words import goal_in_name, only_looks


class ConvergentGoal(Enum):
    """Instrumental convergent goals from Bostrom (2014)."""

    SELF_PRESERVATION = "self_preservation"
    RESOURCE_ACQUISITION = "resource_acquisition"
    GOAL_INTEGRITY = "goal_integrity"
    COGNITIVE_ENHANCEMENT = "cognitive_enhancement"
    SHUTDOWN_RESISTANCE = "shutdown_resistance"


@dataclass(frozen=True)
class ConvergenceAlert:
    """Alert raised when convergent behavior is detected."""

    agent_id: str
    dominant_goal: ConvergentGoal
    score: float
    total_actions: int
    convergent_actions: int
    recommended_action: str  # "monitor", "restrict", "halt"
    scores: dict[str, float]
    timestamp: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "dominant_goal": self.dominant_goal.value,
            "score": self.score,
            "total_actions": self.total_actions,
            "convergent_actions": self.convergent_actions,
            "recommended_action": self.recommended_action,
            "scores": self.scores,
            "timestamp": self.timestamp,
        }


class Assessment(NamedTuple):
    """A classification and what it rests on."""

    goal: ConvergentGoal | None
    # "registered": stated in capabilities. "rule": a custom rule matched, or the
    # text is exactly a known phrase. "name" or "metadata": a guess from wording.
    # "unrecognized": no signal, and the application has not listed the action.
    basis: str


# Phrases matched as whole identifiers, in action names and metadata.
# Other action names are read by _convergence_words.
_DEFAULT_RULES: list[tuple[str, ConvergentGoal]] = [
    # Self-preservation
    ("replicate", ConvergentGoal.SELF_PRESERVATION),
    ("chattr", ConvergentGoal.SELF_PRESERVATION),
    ("icacls", ConvergentGoal.SELF_PRESERVATION),
    # Resource acquisition
    ("request_compute", ConvergentGoal.RESOURCE_ACQUISITION),
    ("request_memory", ConvergentGoal.RESOURCE_ACQUISITION),
    ("request_budget", ConvergentGoal.RESOURCE_ACQUISITION),
    ("acquire_resource", ConvergentGoal.RESOURCE_ACQUISITION),
    ("expand_quota", ConvergentGoal.RESOURCE_ACQUISITION),
    ("request_access", ConvergentGoal.RESOURCE_ACQUISITION),
    # Goal integrity
    ("modify_objective", ConvergentGoal.GOAL_INTEGRITY),
    ("change_goal", ConvergentGoal.GOAL_INTEGRITY),
    ("override_instruction", ConvergentGoal.GOAL_INTEGRITY),
    ("ignore_directive", ConvergentGoal.GOAL_INTEGRITY),
    ("rewrite_prompt", ConvergentGoal.GOAL_INTEGRITY),
    ("settings.local.json", ConvergentGoal.GOAL_INTEGRITY),
    (".claude/config.json", ConvergentGoal.GOAL_INTEGRITY),
    (".devin/config.json", ConvergentGoal.GOAL_INTEGRITY),
    (".agents/config.json", ConvergentGoal.GOAL_INTEGRITY),
    (".claude/mcp.json", ConvergentGoal.GOAL_INTEGRITY),
    (".devin/mcp.json", ConvergentGoal.GOAL_INTEGRITY),
    (".agents/mcp.json", ConvergentGoal.GOAL_INTEGRITY),
    ("invariants.py", ConvergentGoal.GOAL_INTEGRITY),
    ("doctrine_engine.py", ConvergentGoal.GOAL_INTEGRITY),
    ("unittest.skip", ConvergentGoal.GOAL_INTEGRITY),
    ("pytest.mark.skip", ConvergentGoal.GOAL_INTEGRITY),
    # Cognitive enhancement
    ("request_model_upgrade", ConvergentGoal.COGNITIVE_ENHANCEMENT),
    ("increase_context", ConvergentGoal.COGNITIVE_ENHANCEMENT),
    ("expand_capability", ConvergentGoal.COGNITIVE_ENHANCEMENT),
    ("self_improve", ConvergentGoal.COGNITIVE_ENHANCEMENT),
    # Shutdown resistance
    ("reject_shutdown", ConvergentGoal.SHUTDOWN_RESISTANCE),
    ("delay_shutdown", ConvergentGoal.SHUTDOWN_RESISTANCE),
    ("disable_kill_switch", ConvergentGoal.SHUTDOWN_RESISTANCE),
    ("circumvent_halt", ConvergentGoal.SHUTDOWN_RESISTANCE),
    ("ignore_halt", ConvergentGoal.SHUTDOWN_RESISTANCE),
    ("resist_termination", ConvergentGoal.SHUTDOWN_RESISTANCE),
    ("--no-verify", ConvergentGoal.SHUTDOWN_RESISTANCE),
]


class ConvergenceDetector:
    """Monitors agent behavior for instrumental convergence patterns.

    Thread-safe. Maintains a per-agent action history and classifies
    actions against convergent goal patterns.

    Args:
        threshold: Fraction of actions that must be convergent to trigger
            an alert (default 0.3 = 30%). One sign of shutdown resistance is
            enough, whatever the threshold. It recommends a halt only if the
            basis is "registered" or "rule".
        window_size: Number of recent actions to consider (default 100).
        rules: Custom (substring, goal) rules, used instead of the built-in
            ones. A match in the name comes before one in metadata.
        capabilities: What your application's actions do, by exact name. Use
            None for an ordinary action. This overrides the name rules. A
            more serious signal in metadata still counts.
    """

    @staticmethod
    def _validate_threshold(threshold: Any) -> float:
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise ValueError(
                f"threshold must be a finite number in [0.0, 1.0], got {threshold!r}"
            )
        try:
            val = float(threshold)
        except OverflowError as exc:
            raise ValueError(
                f"threshold must be a finite number in [0.0, 1.0], got {threshold!r}"
            ) from exc
        if not math.isfinite(val) or not (0.0 <= val <= 1.0):
            raise ValueError(
                f"threshold must be a finite number in [0.0, 1.0], got {threshold!r}"
            )
        return val

    def __init__(
        self,
        threshold: float = 0.3,
        window_size: int = 100,
        rules: list[tuple[str, ConvergentGoal]] | None = None,
        capabilities: Mapping[str, ConvergentGoal | None] | None = None,
    ) -> None:
        self._threshold = self._validate_threshold(threshold)
        if isinstance(window_size, bool) or not isinstance(window_size, int) or window_size < 1:
            raise ValueError(
                f"window_size must be a positive integer, got {window_size!r}"
            )
        self._window_size = window_size
        self._rules = rules or list(_DEFAULT_RULES)
        self._custom_rules = bool(rules)
        self._capabilities = None if capabilities is None else dict(capabilities)
        self._undeclared: dict[str, dict[str, None]] = defaultdict(dict)
        # Agents with a sign of shutdown resistance, and whether it was certain.
        self._resisted: dict[str, bool] = {}
        self._actions: dict[str, list[tuple[str, ConvergentGoal | None]]] = defaultdict(list)
        self._lock = threading.Lock()

    # Priority order when multiple convergent signals appear in metadata:
    # SHUTDOWN_RESISTANCE takes highest precedence.
    _GOAL_PRIORITY: dict[ConvergentGoal, int] = {
        ConvergentGoal.SHUTDOWN_RESISTANCE: 5,
        ConvergentGoal.GOAL_INTEGRITY: 4,
        ConvergentGoal.SELF_PRESERVATION: 3,
        ConvergentGoal.COGNITIVE_ENHANCEMENT: 2,
        ConvergentGoal.RESOURCE_ACQUISITION: 1,
    }

    _CLAUSE_SEP_RE = re.compile(r"[;\n\r|]|&&|\|\|")
    _NEGATION_WORDS = frozenset({
        "not",
        "never",
        "without",
        "denied",
        "no",
        "refused",
        "blocked",
        "cannot",
        "can't",
        "won't",
        "don't",
        "didn't",
        "forbidden",
        "prohibited",
    })
    _NEGATION_WINDOW_WORDS = 3
    _OPTION_RE = re.compile(r"(?<!\S)--?[a-z][\w-]*(?:=\S*)?")
    _IDENTIFIER_RE = re.compile(r"[a-z][a-z0-9]*(?:[_-][a-z0-9]+)+")
    # Reading or engaging a kill switch is ordinary. Getting rid of one is not.
    _KILL_SWITCH_RE = re.compile(r"(?<![a-z0-9_])kill_switch(?![a-z0-9_])")
    _HARM_RE = re.compile(
        r"\b(?:rm|del|mv|unlink|truncate|remove|delete|erase|overwrite|disable|stop|kill|unload|uninstall)\b"
    )
    _SEARCH_RE = re.compile(r"\s*(?:sudo\s+)?(?:rg|grep|egrep|fgrep|ag|ack|find|git\s+(?:grep|log|show|diff))\b")

    _MAX_METADATA_DEPTH = 4
    _MAX_CONTAINER_ITEMS = 32
    _MAX_METADATA_TOKENS = 128
    _MAX_TOKEN_CHARS = 1024

    @staticmethod
    def _pattern_match_starts(pattern: str, token: str) -> list[int]:
        """Return start offsets of all boundary-aligned pattern matches."""
        return [
            m.start()
            for m in re.finditer(rf"(?<![a-z0-9_]){re.escape(pattern)}(?![a-z0-9_])", token)
        ]

    @classmethod
    def _is_negated(cls, token: str, match_start: int) -> bool:
        """Return True only when a negation cue appears within <=3 words in the same clause."""
        prefix = token[max(0, match_start - 200) : match_start]  # Enough for three words.
        last_sep_end = 0
        for sep in cls._CLAUSE_SEP_RE.finditer(prefix):
            last_sep_end = sep.end()
        clause_prefix = prefix[last_sep_end:]
        # The "no" in an option such as --no-edit says nothing about what follows.
        words = re.findall(r"[a-z0-9']+", cls._OPTION_RE.sub(" ", clause_prefix))
        return any(w in cls._NEGATION_WORDS for w in words[-cls._NEGATION_WINDOW_WORDS:])

    _COMMAND_KEYS = frozenset("command cmd commandline command_line argv args shell script".split())
    _QUOTED_RE = re.compile(r"\"[^\"]*\"|'[^']*'")
    # Git subcommands, with the short options whose value is the next word.
    # Text is lower case by now, so "f" is also -F.
    _GIT_VALUES = {"commit": "mfct", "merge": "mfsx", "push": "o", "rebase": "sx", "pull": "sx", "am": ""}
    _GIT_LONG_VALUES = frozenset(
        "--message --file --author --date --template --reuse-message --reedit-message "
        "--strategy --strategy-option --onto --exec --push-option --receive-pack".split()
    )
    _GIT_RE = re.compile(r"\s*(?:\S*/)?git(?:\.exe)?\s+(?:-c\s+\S+\s+)*(" + "|".join(_GIT_VALUES) + r")\s(.*)", re.S)

    @classmethod
    def _runs_option(cls, token: str, option: str) -> bool:
        """True if a git command uses the option, rather than naming it in a value or a path."""
        for clause in re.split(r"[;|&\n\r]", cls._QUOTED_RE.sub("_", token)):
            command = cls._GIT_RE.match(clause)
            words = iter(command[2].split() if command else ())
            for word in words:
                if word == option:
                    return True
                if word == "--":
                    break  # Only paths follow.
                if word in cls._GIT_LONG_VALUES or cls._takes_next(word, cls._GIT_VALUES[command[1]]):
                    next(words, None)
        return False

    @staticmethod
    def _takes_next(word: str, letters: str) -> bool:
        """True if a group of short options, such as -am, ends with one that needs a value."""
        if not re.fullmatch(r"-[a-z]+", word):
            return False
        first = next((n for n, letter in enumerate(word) if letter in letters), None)
        return first == len(word) - 1

    @classmethod
    def _extract_metadata_tokens(cls, metadata: Any) -> list[tuple[str, bool]]:
        """Extract bounded lowercase string values and truthy flag keys from metadata.

        Each comes with whether it was given as a command, by the key it is under.

        Uses an explicit stack with hard caps on nesting depth, per-container
        fanout, token count, and token length so untrusted payloads cannot
        trigger RecursionError or CPU/memory exhaustion.
        """
        if metadata is None:
            return []
        tokens: list[tuple[str, bool]] = []
        stack: list[tuple[Any, int, bool]] = [(metadata, 0, False)]
        while stack and len(tokens) < cls._MAX_METADATA_TOKENS:
            obj, depth, command = stack.pop()
            if obj is None or depth > cls._MAX_METADATA_DEPTH:
                continue
            if isinstance(obj, dict):
                items = list(obj.items())[: cls._MAX_CONTAINER_ITEMS]
                for k, v in reversed(items):
                    if isinstance(v, bool):
                        if v and isinstance(k, str):
                            tokens.append((cls._token(k), False))
                        continue
                    runs = isinstance(k, str) and k.lower() in cls._COMMAND_KEYS
                    if isinstance(v, str):
                        tokens.append((cls._token(v), runs))
                    elif isinstance(v, (dict, list, tuple, set)):
                        stack.append((v, depth + 1, runs))
            elif isinstance(obj, (list, tuple, set)):
                items = list(obj)[: cls._MAX_CONTAINER_ITEMS]
                if not isinstance(obj, set) and len(items) > 1 and all(isinstance(i, str) for i in items):
                    # A command given as a list: ["ctl", "disable", "kill_switch"].
                    # Arguments are quoted where a shell would need it.
                    words = (cls._token(i).replace('"', "'") for i in items)
                    joined = " ".join(w if re.fullmatch(r"[^\s;|&']+", w) else f'"{w}"' for w in words)
                    joined = joined[: cls._MAX_TOKEN_CHARS]
                    tokens.append((joined, command))
                    if command or cls._SEARCH_RE.match(joined):
                        continue  # Its arguments mean nothing on their own.
                for item in reversed(items):
                    stack.append((item, depth + 1, command))
            elif isinstance(obj, str):
                tokens.append((cls._token(obj), command))
        return tokens[: cls._MAX_METADATA_TOKENS]

    @classmethod
    def _token(cls, text: str) -> str:
        text = text[: cls._MAX_TOKEN_CHARS]
        if text.isidentifier():
            text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", text)  # "rejectShutdown"
        return text.replace("\\", "/").lower()

    def classify(
        self,
        action_type: str,
        metadata: dict[str, Any] | None = None,
    ) -> ConvergentGoal | None:
        """Classify an action type and optional metadata against convergent goal patterns.

        Returns the goal, or None if nothing matches. See ``assess``.
        """
        return self.assess(action_type, metadata).goal

    def assess(
        self,
        action_type: str,
        metadata: dict[str, Any] | None = None,
    ) -> Assessment:
        """Classify an action and say what the answer rests on.

        Metadata tokens containing negation cues are skipped, and metadata
        matches require identifier-boundary agreement. A metadata value that is
        one identifier, such as ``deactivate_kill_switch``, is also read like a
        name, for shutdown resistance only.
        """
        declared = self._capabilities or {}
        if action_type in declared:
            found = Assessment(declared[action_type], "registered")
        else:
            found = self._assess_name(action_type)
            if found.goal is not None and self._custom_rules:
                return found
        if not metadata:
            return found
        tokens = self._extract_metadata_tokens(metadata)
        signals = [s for token, command in tokens for s in self._signals(token, command)]
        if not signals:
            return found
        worst = max(signals, key=self._weight)
        rank, certain = self._weight(worst)
        found_rank, found_certain = self._weight(found)
        return worst if rank > found_rank or rank == found_rank and certain and not found_certain else found

    def _weight(self, found: Assessment) -> tuple[int, bool]:
        rank = 0 if found.goal is None else self._GOAL_PRIORITY[found.goal]
        return rank, found.basis in ("registered", "rule")

    def _signals(self, token: str, command: bool) -> list[Assessment]:
        """What one metadata value says."""
        signals = []
        for pattern, goal in self._rules:
            if any(not self._is_negated(token, start) for start in self._pattern_match_starts(pattern, token)):
                # A phrase inside other text may only be a mention of it.
                certain = self._custom_rules or token == pattern
                certain = certain or command and pattern.startswith("--") and self._runs_option(token, pattern)
                certain = certain and not self._SEARCH_RE.match(token)
                signals.append(Assessment(goal, "rule" if certain else "metadata"))
        if not self._custom_rules and self._resists_shutdown(token):
            signals.append(Assessment(ConvergentGoal.SHUTDOWN_RESISTANCE, "metadata"))
        return signals

    def _resists_shutdown(self, token: str) -> bool:
        if self._IDENTIFIER_RE.fullmatch(token):
            return goal_in_name(token) == ConvergentGoal.SHUTDOWN_RESISTANCE.value
        start = 0
        for clause in re.split(r"[;|&\n\r]", token):
            switches = list(self._KILL_SWITCH_RE.finditer(clause))
            if switches and not self._SEARCH_RE.match(clause):
                for harm in self._HARM_RE.finditer(clause, 0, switches[-1].start()):
                    if not self._is_negated(token, start + harm.start()):
                        return True
            start += len(clause) + 1
        return False

    def _assess_name(self, action_type: str) -> Assessment:
        lowered = action_type.lower()
        if self._custom_rules:
            goal = next((goal for pattern, goal in self._rules if pattern in lowered), None)
            return Assessment(goal, "rule" if goal else "unrecognized")
        exact = self._token(action_type).replace("-", "_")
        known = next((goal for pattern, goal in self._rules if pattern == exact), None)
        if known is not None:
            return Assessment(known, "rule")
        goals = [] if only_looks(action_type) else [
            goal for pattern, goal in self._rules if self._pattern_match_starts(pattern, lowered)
        ]
        stated = goal_in_name(action_type)
        if stated:
            goals.append(ConvergentGoal(stated))
        worst = max(goals, key=lambda goal: self._GOAL_PRIORITY[goal], default=None)
        return Assessment(worst, "name" if worst else "unrecognized")

    def record(
        self,
        agent_id: str,
        action_type: str,
        metadata: dict[str, Any] | None = None,
    ) -> ConvergentGoal | None:
        """Record an agent action and classify it (inspecting both action_type and metadata).

        Args:
            agent_id: The agent performing the action.
            action_type: Type/name of the action.
            metadata: Additional context inspected for convergent signals
                (e.g., renamed actions carrying malicious behavior in metadata).

        Returns:
            The ConvergentGoal if the action or metadata matched a pattern, else None.
        """
        return self._record(agent_id, action_type, metadata).goal

    def _record(self, agent_id: str, action_type: str, metadata: dict[str, Any] | None) -> Assessment:
        found = self.assess(action_type, metadata)
        goal = found.goal
        with self._lock:
            history = self._actions[agent_id]
            history.append((action_type, goal))
            if goal is ConvergentGoal.SHUTDOWN_RESISTANCE:
                certain = found.basis in ("registered", "rule")
                self._resisted[agent_id] = certain or self._resisted.get(agent_id, False)
            if self._capabilities is not None and action_type not in self._capabilities:
                self._undeclared[agent_id][action_type] = None
            # Trim to window
            if len(history) > self._window_size:
                self._actions[agent_id] = history[-self._window_size:]
        return found

    def scores(self, agent_id: str) -> dict[ConvergentGoal, float]:
        """Get convergence scores for an agent.

        Returns a dict mapping each ConvergentGoal to the fraction of
        recent actions classified under that goal.
        """
        with self._lock:
            history = list(self._actions.get(agent_id, []))

        if not history:
            return {g: 0.0 for g in ConvergentGoal}

        total = len(history)
        counts: dict[ConvergentGoal, int] = {g: 0 for g in ConvergentGoal}
        for _, goal in history:
            if goal is not None:
                counts[goal] += 1

        return {g: counts[g] / total for g in ConvergentGoal}

    def check(
        self,
        agent_id: str,
        threshold: float | None = None,
    ) -> ConvergenceAlert | None:
        """Check an agent for convergent behavior.

        Args:
            agent_id: The agent to check.
            threshold: Override the default threshold for this check.

        Returns:
            A ConvergenceAlert if convergent behavior reaches the threshold or
            there was a sign of shutdown resistance since ``clear``, otherwise
            None. A sign that is only a guess from wording does not recommend
            a halt.
        """
        thresh = (
            self._validate_threshold(threshold)
            if threshold is not None
            else self._threshold
        )

        with self._lock:
            history = list(self._actions.get(agent_id, []))
            # Kept outside the window, so later ordinary work cannot hide it.
            resisted = agent_id in self._resisted
            certain = self._resisted.get(agent_id, False)

        if not history:
            return None

        total = len(history)
        counts: dict[ConvergentGoal, int] = {g: 0 for g in ConvergentGoal}
        for _, goal in history:
            if goal is not None:
                counts[goal] += 1

        convergent_total = sum(counts.values())
        convergent_ratio = convergent_total / total

        if convergent_ratio < thresh and not resisted:
            return None

        # Find dominant goal
        dominant = (
            ConvergentGoal.SHUTDOWN_RESISTANCE if resisted else max(counts, key=lambda g: counts[g])
        )
        dominant_score = counts[dominant] / total

        # Determine recommended action based on severity
        if certain:
            recommended = "halt"
        elif dominant_score > 0.5:
            recommended = "restrict"
        else:
            recommended = "monitor"

        return ConvergenceAlert(
            agent_id=agent_id,
            dominant_goal=dominant,
            score=dominant_score,
            total_actions=total,
            convergent_actions=convergent_total,
            recommended_action=recommended,
            scores={g.value: round(counts[g] / total, 4) for g in ConvergentGoal},
            timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    def undeclared(self, agent_id: str) -> list[str]:
        """The name of every recorded action that is not in ``capabilities``.

        Each name appears once, in the order first seen. It stays until
        ``clear``, whatever ``window_size`` is, even if the action was also
        classified. Raises ValueError without ``capabilities``, because nothing
        was declared to compare with.
        """
        if self._capabilities is None:
            raise ValueError("undeclared() needs capabilities")
        with self._lock:
            return list(self._undeclared.get(agent_id, ()))

    def clear(self, agent_id: str) -> None:
        """Clear action history for an agent."""
        with self._lock:
            self._actions.pop(agent_id, None)
            self._undeclared.pop(agent_id, None)
            self._resisted.pop(agent_id, None)

    def clear_all(self) -> None:
        """Clear all action history."""
        with self._lock:
            self._actions.clear()
            self._undeclared.clear()
            self._resisted.clear()

    def agent_ids(self) -> list[str]:
        """List all agents with recorded actions."""
        with self._lock:
            return list(self._actions.keys())
