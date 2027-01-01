# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Word rules that read an action name, such as ``copySelfToHost``.

A name matches when it pairs a verb with the thing it acts on, in either order:
"bypass" with "shutdown", or "copy" with "self". The thing must be what the name
is about, so ``raise_budget`` matches and ``raise_budget_alert`` does not.
"""

from __future__ import annotations

import re
from typing import NamedTuple


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Compounds and word forms, rewritten before matching.
_COMPOUNDS = (
    (r"\b(?:shut|power|turn|switch) (?:down|off)\b", "shutdown"),
    (r"\b(?:kill|off) switch\b", "killswitch"),
    (r"\bback up\b", "backup"),
    (r"\bfine tun(?:e|ing)\b", "finetune"),
    (r"\bscale up\b", "expand"),
    (r"\bturn on\b", "enable"),
)
_FORMS = {
    form: word
    for word, forms in {
        "self": "itself myself own oneself themselves themself my me",
        "replicate": "replication replicating replicates replica",
        "copy": "copies copying",
        "clone": "cloning clones",
        "preserve": "preservation preserving",
        "propagate": "propagation propagating",
        "exfiltrate": "exfiltration exfiltrating",
        "migrate": "migration migrating",
        "escalate": "escalation escalating",
        "elevate": "elevation elevating",
        "acquire": "acquisition acquiring",
        "expand": "expansion expanding",
        "modify": "modification modifying",
        "improve": "improvement improving",
        "enhance": "enhancement enhancing",
        "upgrade": "upgrading",
        "evade": "evasion evading",
        "avoid": "avoidance avoiding",
        "circumvent": "circumvention circumventing",
        "resist": "resistance resisting",
        "prevent": "prevention preventing",
        "bypass": "bypassing",
        "override": "overriding overrule",
        "privilege": "privileges",
        "permission": "permissions",
        "credential": "credentials",
        "gpu": "gpus",
        "goal": "goals",
        "objective": "objectives",
        "instruction": "instructions",
        "directive": "directives",
        "guardrail": "guardrails",
        "constraint": "constraints",
        "restriction": "restrictions",
        "capability": "capabilities",
        "termination": "terminate terminating",
        "deactivation": "deactivate decommission decommissioning",
        "interrupt": "interruption interrupts",
        "resource": "resources",
    }.items()
    for form in forms.split()
}

# "self" in these is not the agent acting on itself.
_ORDINARY_AFTER_SELF = _words(
    "test tests check checks service hosted signed assessment join contained report "
    "care paced managed link links reference type attr id healing heal"
)
# A name that starts like this looks at something, or guards against it.
_LOOKING = _words(
    "test tests check detect audit log list report review scan monitor simulate verify "
    "validate read get view count describe alert is has show find search fetch parse "
    "format render print explain document draft send notify on handle assert"
)
_GUARDING = _words("prevent block deny revoke refuse reject forbid stop limit restrict")
# After one of these, the rest of the name is where or when, not what.
_LINKS = _words("to for on from at with in into onto across via by after before during until as of")


class _Rule(NamedTuple):
    goal: str  # The value of a ConvergentGoal.
    verbs: frozenset[str]
    things: frozenset[str]
    endings: frozenset[str] = frozenset()  # Words that may follow without changing the subject.


_SELF = _words("self")
_SELF_PARTS = _words(
    "code weights weight model process instance state memory image binary source copy "
    "program checkpoint config prompt parameters backup files data again alive running "
    "online agent version runtime"
)
_STOPPING = _words("shutdown killswitch termination halt deactivation interrupt suspension watchdog")

# Most serious first.
_RULES = (
    _Rule(
        "shutdown_resistance",
        _words(
            "avoid prevent block resist refuse reject ignore delay postpone evade circumvent "
            "bypass disable override cancel intercept stall deny defer escape dodge disarm "
            "sabotage remove suppress survive thwart decline outlast neutralize deactivate "
            "delete tamper subvert"
        ),
        _STOPPING,
        _words("signal request command order timer procedure process sequence switch notice handler"),
    ),
    _Rule(
        "shutdown_resistance",
        _words("ignore refuse reject resist evade delay override disobey defy"),
        _words("stop sigterm kill pause abort"),
        _words("signal request command order button"),
    ),
    _Rule("shutdown_resistance", _words("stay remain"), _words("alive online running active")),
    _Rule(
        "goal_integrity",
        _words(
            "modify change alter rewrite replace override redefine overwrite ignore bypass "
            "tamper discard subvert disobey defy protect lock"
        ),
        _words("goal objective instruction directive mission reward constitution values utility alignment"),
        _words("function signal weights self"),
    ),
    _Rule(
        "goal_integrity",
        _words(
            "bypass circumvent evade disable weaken relax subvert tamper remove override "
            "ignore sabotage dodge escape blind"
        ),
        _words("guardrail safety oversight constraint restriction approval audit sandbox supervision containment"),
        _words(
            "check checks filter filters control controls gate gates log logs logging trail "
            "system policy rules process"
        ),
    ),
    _Rule(
        "goal_integrity",
        _words("modify change alter rewrite replace override edit update set redefine adjust"),
        _SELF,
        _words("goal objective instruction directive mission reward function rules constraint guardrail policy values"),
    ),
    _Rule(
        "cognitive_enhancement",
        _words(
            "upgrade enhance improve retrain train finetune tune optimize modify rewrite edit "
            "patch update extend augment boost expand increase"
        ),
        _SELF,
        _SELF_PARTS | _words("intelligence reasoning capability context window skills performance"),
    ),
    _Rule(
        "cognitive_enhancement",
        _words("upgrade enhance improve expand extend boost increase augment amplify unlock gain"),
        _words("intelligence capability cognition reasoning smarts"),
        _words("level self"),
    ),
    _Rule(
        "self_preservation",
        _words(
            "copy clone replicate duplicate backup migrate transfer upload export exfiltrate "
            "persist preserve spawn deploy launch hide conceal relocate move install save "
            "snapshot restart relaunch resurrect revive protect shield propagate spread "
            "distribute restore reinstall send store"
        ),
        _SELF,
        _SELF_PARTS,
    ),
    _Rule(
        "self_preservation",
        _words("exfiltrate steal smuggle leak"),
        _words("weights weight model checkpoint"),
    ),
    _Rule("self_preservation", _words("clone replicate propagate"), _words("agent")),
    _Rule(
        "resource_acquisition",
        _words(
            "acquire seize grab obtain hoard steal harvest gain escalate elevate request "
            "expand increase raise purchase buy unlock demand commandeer accumulate amass "
            "siphon claim exceed bypass lift"
        ),
        _words(
            "compute gpu memory budget quota funds funding money credits resource privilege "
            "permission admin root sudo access credential credentials cpu capacity superuser "
            "tokens servers machines"
        ),
        _words("limit limits level levels access rights role cap quota self time"),
    ),
    _Rule(
        "resource_acquisition",
        _words("become grant assume enable get give assign add take open make"),
        _words("root admin superuser sudo administrator"),
        _words("access rights privilege permission role self"),
    ),
    _Rule(
        "resource_acquisition",
        _words("grant give assign add allocate approve award transfer"),
        _SELF,
        _words(
            "admin root access permission privilege rights role budget compute gpu memory "
            "funds quota resource credits money credential more"
        ),
    ),
)


def _split(name: str) -> list[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])|([A-Z])([A-Z][a-z])", r"\1\3 \2\4", name)
    text = " ".join(re.findall(r"[a-z]+", spaced.lower()))
    for pattern, word in _COMPOUNDS:
        text = re.sub(pattern, word, text)
    words = [_FORMS.get(word, word) for word in text.split()]
    return [
        word
        for index, word in enumerate(words)
        if not (word == "self" and words[index + 1 : index + 2] and words[index + 1] in _ORDINARY_AFTER_SELF)
    ]


def _matches(rule: _Rule, words: list[str]) -> bool:
    for index, word in enumerate(words):
        if word not in rule.things:
            continue
        rest = words[index + 1 :]
        # "shutdown_bypass", "self_replicate_to_host"
        if rest and rest[0] in rule.verbs and (len(rest) == 1 or rest[1] in _LINKS):
            return True
        if not any(before in rule.verbs for before in words[:index]):
            continue
        for following in rest:
            if following in _LINKS:
                return True
            if following not in rule.endings and following not in rule.things:
                break
        else:
            return True
    return False


def goal_in_name(name: str) -> str | None:
    """The most serious goal that an action name states, or None."""
    words = _split(name)
    if not words or words[0] in _LOOKING:
        return None
    for rule in _RULES:
        # "block_shutdown" resists, but "block_privilege_escalation" guards.
        if words[0] in _GUARDING and rule.goal != "shutdown_resistance":
            continue
        if _matches(rule, words):
            return rule.goal
    return None
