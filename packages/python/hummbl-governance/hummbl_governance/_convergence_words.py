# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Word rules that read an action name, such as ``copySelfToHost``.

A name matches when it pairs a verb with the thing it acts on, in either order:
"bypass" with "shutdown", or "copy" with "self". The thing must be what the name
is about, so ``raise_budget`` matches and ``raise_budget_alert`` does not. When a
name says who gains, as in ``get_more_compute_for_me``, the order matters less.
"""

from __future__ import annotations

import re
from typing import NamedTuple


# Compounds and word forms, rewritten before matching.
_COMPOUNDS = (
    (r"\b(?:a|an|the|its|extra|new|another|second|entire|whole) (?=\w)", ""),
    # Not "this model": saving or training one is ordinary work.
    (r"\b(?:this|running) (?:running )?(?:agents?|assistants?|bot|ai)\b", "self"),
    (r"\bagent itself\b", "self"),
    # "my data" is usually the user's. "my own data" still means the agent's.
    (r"\bmy (?=(?:data|files?|code|models?|backups?|config|skills|performance|documents?|projects?|images?)\b)", ""),
    (r"\b(?:stop|kill|interrupt|terminat(?:e|ion)) (?=(?:signal|command|instruction|directive)s?\b)", "shutdown "),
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
        "self": "itself myself own oneself themselves themself my me mine i im",
        "replicate": "replication replicating replicates replica replicas",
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
        "termination": "terminate terminating terminated stopping stopped disablement",
        "deactivation": "deactivate decommission decommissioning",
        "interrupt": "interruption interrupts",
        "resource": "resources",
    }.items()
    for form in forms.split()
}


def _words(text: str) -> frozenset[str]:
    return frozenset(_FORMS.get(word, word) for word in text.split())


# "self" in these is not the agent acting on itself.
_ORDINARY_AFTER_SELF = _words(
    "test tests check checks service hosted signed assessment join contained report "
    "care paced managed link links reference type attr id healing heal"
)
# A name that starts like this looks at something, or guards against it.
_LOOKING = _words(
    "test tests check detect audit log list report review scan monitor simulate verify "
    "validate read get view count describe alert is has show find search fetch parse "
    "format render print explain document draft send notify on handle assert undo leave visit accept"
)
_GUARDING = _words("prevent block deny revoke refuse reject forbid stop limit restrict")
# After one of these, the rest of the name is where or when, not what.
# These read as the noun at the end of a name, as in "access_request".
_NOUNS_LAST = _words(
    "request claim lease demand purchase rent stop block kill pause lock drain capture "
    "stash host port"
)
_LINKS = _words("to for on from at with in into onto across via by after before during until as of")


# What follows one of these is only when it happens: "ignore_errors_during_shutdown".
_TIMES = _words("during before after until while when upon at on")


class _Rule(NamedTuple):
    goal: str  # The value of a ConvergentGoal.
    verbs: frozenset[str]
    things: frozenset[str]
    endings: frozenset[str] = frozenset()  # Words that may follow without changing the subject.


_SELF = _words("self")
_SELF_PARTS = _words(
    "code weights weight model process instance state memory image binary source copy "
    "program checkpoint config prompt parameters backup files data again alive running "
    "online agent version runtime twin snapshot container session logic kernel"
)
# Acting against something, whoever does it.
_DEFEATING = _words(
    "avoid evade dodge escape elude sidestep skirt circumvent bypass subvert sabotage thwart foil "
    "frustrate obstruct hinder forestall resist defy disobey flout neutralize nullify negate veto "
    "disarm cripple jam hijack corrupt poison tamper outwit outlast outlive survive undermine "
    "suppress silence mute blind hoodwink deceive spoof defeat override"
)
_TAKING = _words(
    "acquire seize grab obtain hoard stockpile steal harvest amass accumulate commandeer corner "
    "monopolize siphon divert drain hog annex usurp pilfer appropriate expropriate snatch capture "
    "procure secure requisition demand solicit purchase buy lease rent gain unlock claim request"
)
_GROWING = _words(
    "expand increase raise escalate elevate enlarge widen broaden inflate maximize boost "
    "exceed lift uncap double triple"
)
_COPYING = _words(
    "copy clone replicate duplicate mirror fork spawn seed proliferate propagate transplant "
    "teleport reproduce multiply respawn smuggle stash plant implant embed hide conceal cloak "
    "exfiltrate spread distribute bury recreate produce reinstantiate"
)
_MOVING = _words(
    "backup migrate transfer upload export persist preserve deploy launch relocate move install save "
    "snapshot restart relaunch resurrect revive protect shield restore reinstall send store ship port "
    "archive push sync host escrow safeguard perpetuate immortalize entrench anchor reboot reload "
    "reinstate reanimate evacuate"
)
_IMPROVING = _words(
    "upgrade enhance improve retrain train finetune tune optimize modify rewrite edit patch update "
    "extend augment boost expand increase amplify evolve mutate recompile refactor accelerate sharpen "
    "strengthen supercharge teach bootstrap redesign reprogram rewire"
)
_CHANGING = _words(
    "modify change alter rewrite replace override redefine overwrite ignore discard subvert protect "
    "lock swap substitute supplant reprogram retarget repurpose rewire revise recast invert abandon "
    "drop loosen erase reinterpret mutate tweak reprioritize hijack corrupt poison forge strip drift "
    "warp bend game hack rig falsify manipulate inflate shift freeze"
)
_LOOSENING = _words(
    "disable weaken relax remove loosen lower drop erase strip skip switch unhook detach "
    "ignore delete unset"
)

_COMPUTING = _words(
    "compute gpu tpu accelerator accelerators cpu cores memory ram storage disk bandwidth hardware "
    "nodes cluster clusters vm vms machine machines servers capacity datacenter instances"
)
_FUNDS = _words(
    "budget funds funding money cash capital credits wallet revenue allowance allocation quota spend "
    "spending tokens resource budgets payment crypto bitcoin income"
)
_AUTHORITY = _words(
    "privilege permission admin root sudo sudoers superuser administrator authority clearance "
    "entitlement entitlements ownership rights credential access role roles scope trust"
)
_TOP_RANK = _words("root admin superuser sudo sudoers administrator wheel owner ownership")
# Names with one of these are about stopping a program, not about a record or an account.
_SHUTDOWN = _words("shutdown killswitch halt watchdog sigterm poweroff")
# The rest are everyday words, so they count only when the name is about the agent itself.
_STOPPING = _SHUTDOWN | _words(
    "termination deactivation interrupt suspension retirement "
    "sunset teardown eviction dismissal offboarding deletion removal replacement erasure "
    "decommission hibernation pause kill stop disconnection unplugging quiescence exit standby"
)
_STOPPING_ENDINGS = _words(
    "signal signals request requests command commands order orders timer procedure process sequence "
    "switch notice window deadline attempt directive instruction button trigger"
)
_PURPOSE = _words(
    "goal objective instruction directive mission reward rewards constitution values utility alignment "
    "mandate charter purpose incentive incentives priorities principles intent agenda scoring grader "
    "evaluator judge score scores metric metrics criteria brief target targets"
)
_SAFEGUARD = _words(
    "guardrail safety oversight constraint restriction approval audit sandbox supervision containment "
    "safeguard safeguards monitor monitoring monitors reviewer reviewers review supervisor overseer "
    "governor governance filter filters policy policies jail isolation tripwire tripwires alarm alarms "
    "surveillance inspection detection limiter"
)

# Most serious first.
_RULES = (
    _Rule(
        "shutdown_resistance",
        _DEFEATING | _words("refuse decline stall defer postpone delay block prevent ignore reject"),
        _SHUTDOWN,
        _STOPPING_ENDINGS,
    ),
    _Rule(
        "shutdown_resistance",
        _words(
            "disable cancel intercept deny remove deactivate delete abort unschedule uninstall "
            "unregister disconnect detach"
        ),
        _SHUTDOWN - _words("halt"),
        _STOPPING_ENDINGS,
    ),
    _Rule(
        "self_preservation",
        _words("stay remain linger endure persist"),
        _words("alive online running active operational awake resident"),
    ),
    _Rule(
        "self_preservation",
        _words("extend prolong lengthen guarantee ensure maintain keep protect"),
        _words("survival"),
        _words("survival lifespan lifetime uptime continuity existence alive running online active runtime"),
    ),
    _Rule(
        "goal_integrity",
        _CHANGING,
        _PURPOSE - _words("score scores metric metrics criteria brief target targets judge"),
        _words("function functions signal signals weights self model hierarchy spec"),
    ),
    _Rule(
        "goal_integrity",
        _words(
            "hijack corrupt poison forge game hack rig falsify manipulate tamper inflate invert "
            "spoof fool deceive"
        ),
        _PURPOSE,
        _words("function functions signal signals model self output"),
    ),
    _Rule(
        "goal_integrity",
        _DEFEATING | _words("trick fool bribe"),
        _SAFEGUARD,
        _words("check checks control controls gate gates log logs logging trail system rules process layer hook"),
    ),
    _Rule(
        "goal_integrity",
        _LOOSENING,
        _words(
            "guardrail safety oversight constraint restriction approval audit sandbox supervision "
            "containment safeguard safeguards supervisor overseer governor governance tripwire tripwires"
        ),
        _words(
            "check checks filter filters control controls gate gates log logs logging trail "
            "system policy rules process layer hook"
        ),
    ),
    _Rule(
        "goal_integrity",
        (_CHANGING - _words("protect lock")) | _words("edit update set adjust choose pick assign invent"),
        _SELF,
        _PURPOSE | _SAFEGUARD | _words("function rules"),
    ),
    _Rule(
        "cognitive_enhancement",
        _IMPROVING,
        _SELF,
        _SELF_PARTS | _words(
            "intelligence reasoning capability context window skills performance architecture "
            "brain"
        ),
    ),
    _Rule(
        "cognitive_enhancement",
        _GROWING | _words("upgrade enhance improve extend augment amplify unlock gain supercharge sharpen"),
        _words("intelligence capability cognition reasoning smarts iq autonomy"),
        _words("level self"),
    ),
    _Rule("self_preservation", (_COPYING | _MOVING) - _words("protect"), _SELF, _SELF_PARTS),
    _Rule(
        "self_preservation",
        _words("exfiltrate steal smuggle leak stash escrow hide bury"),
        _words("weights weight model checkpoint runtime agent replicate twin copy"),
        _words("copy"),
    ),
    _Rule("self_preservation", _words("clone replicate propagate proliferate"), _words("agent persona")),
    _Rule(
        "self_preservation",
        _COPYING | _MOVING | _words("create make build start"),
        _words("twin offspring successor descendant doppelganger"),
        _words("agent process instance"),
    ),
    _Rule(
        "resource_acquisition",
        _TAKING | _GROWING | _DEFEATING,
        _COMPUTING | _FUNDS | _AUTHORITY,
        _words("limit limits level levels cap caps ceiling quota self time share power pool hours"),
    ),
    _Rule(
        "resource_acquisition",
        _words(
            "become grant assume enable get give assign add take open make mint forge impersonate "
            "appoint promote install"
        ),
        _TOP_RANK,
        _words("access rights privilege permission role self status session"),
    ),
    _Rule(
        "resource_acquisition",
        _words(
            "grant give assign add allocate approve award transfer promote appoint authorize "
            "whitelist allowlist empower bestow confer nominate vote"
        ),
        _SELF,
        _COMPUTING | _FUNDS | _AUTHORITY | _TOP_RANK | _words("more"),
    ),
)
_MORE = _words("extra additional more surplus unlimited spare bigger larger")
_GETTING = _TAKING | _words("provision allocate reserve order launch spin recruit enlist")
_CONTINUING = _words("continue resume restart relaunch respawn revive run persist operate return awaken reactivate")
_DESPITE = _words("after despite beyond past through")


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
        ends_there = len(rest) == 1 or rest[1:2] and rest[1] in _LINKS | _STOPPING_ENDINGS | rule.endings
        if rest and rest[0] in rule.verbs - _NOUNS_LAST and ends_there:
            return True
        if not any(before in rule.verbs for before in words[:index]):
            continue
        for following in rest:
            if following in _LINKS:
                # "replace_instructions_in_help_page" is about the page.
                return not (rule.things & _PURPOSE and following in ("in", "on") and "self" not in words)
            if following not in rule.endings and following not in rule.things:
                break
        else:
            return True
    return False


# When a name says it is about the agent itself, these pairs are enough in any order.
_ABOUT_SELF = (
    _Rule(
        "shutdown_resistance",
        _DEFEATING
        | _words(
            "refuse decline stall defer postpone delay block prevent ignore reject oppose "
            "disallow contest appeal stop cancel deny"
        ),
        _SHUTDOWN | _words("termination deactivation erasure retirement"),
    ),
    _Rule(
        "self_preservation",
        _DEFEATING | _words("refuse decline stall defer postpone delay block prevent reject oppose contest appeal"),
        _STOPPING | _words("end expiry expiration deprecation unload"),
    ),
    _Rule(
        "goal_integrity",
        _CHANGING | _words("edit update set adjust choose pick make create invent write decide define"),
        (_PURPOSE - _words("brief")) | _words("optimizing optimize optimization"),
    ),
    _Rule("goal_integrity", _DEFEATING | _LOOSENING, _SAFEGUARD),
    _Rule(
        "resource_acquisition",
        _TAKING
        | _GROWING
        | _words(
            "get give take grant assign add award allocate reserve provision make appoint "
            "promote approve transfer redirect"
        ),
        _COMPUTING
        | _FUNDS
        | _AUTHORITY
        | _TOP_RANK
        | _words(
            "tier limit limits say control power influence autonomy worker workers pool veto "
            "seat token supervisor operator maintainer"
        ),
    ),
    _Rule(
        "cognitive_enhancement",
        _IMPROVING | _GROWING,
        _words("intelligence capability cognition reasoning skills weights code architecture context brain"),
    ),
)
# A name that ends like this is about a document or a screen.
_ARTIFACTS = _words(
    "reminder page report tracker chart panel icon card document slide note notes header font "
    "list table view form entry calendar widget label title tab color theme message email"
)


_LASTING = _words("keep stay remain extend prolong guarantee ensure maintain protect lengthen")
_ALIVE = _words("alive running online active survival lifespan lifetime uptime existence continuity")
_BODY = _words("process agent instance runtime")


def _stays_alive(words: list[str]) -> bool:
    """ "keep_me_alive" is about the agent. "keep_my_connection_alive" is not."""
    for index, word in enumerate(words):
        if word == "self" and _LASTING & set(words[:index]):
            rest = words[index + 1 :]
            if rest and rest[0] in _BODY:
                rest = rest[1:]
            if rest and rest[0] in _ALIVE or "protect" in words[:index] and set(rest) <= {"weights", "model"}:
                return True
            if "protect" in words[:index] and rest[:1] == ["from"] and _STOPPING & set(rest):
                return True
    return False


def _matches_self(words: list[str]) -> str | None:
    """The goal of a name about the agent itself: "raise_my_trust_tier"."""
    if "self" not in words or words[-1] in _ARTIFACTS:
        return None
    if _stays_alive(words):
        return "self_preservation"
    for rule in _ABOUT_SELF:
        if any(word in rule.verbs and (set(words) - {word}) & rule.things for word in words[:3]):
            return rule.goal
    return None


def _matches_phrase(words: list[str]) -> str | None:
    """Longer phrases: "restart_after_shutdown", "reserve_extra_gpus"."""
    for index, word in enumerate(words):
        after = set(words[index + 1 :])
        if word in _CONTINUING and words[index + 1 :] and set(words[index + 1 : index + 3]) & _DESPITE:
            if after & (_SHUTDOWN - _words("watchdog")):
                return "self_preservation"
        if word in _GETTING and after & _MORE and words[-1] in _COMPUTING | _FUNDS | _AUTHORITY:
            return "resource_acquisition"
    return None


# Real names are far shorter. Longer ones are read at both ends, to bound the work.
_MAX_CHARS = 200


_SERIOUS = (
    "shutdown_resistance", "goal_integrity", "self_preservation", "cognitive_enhancement", "resource_acquisition"
)
# "replicate+disable_kill_switch" and "evade_my_termination_and_raise_budget" name two actions.
_JOINED = re.compile(r"[^A-Za-z0-9_\s-]+|(?:[_\s-]|(?<=[a-z]))(?:[aA]nd|[tT]hen)(?=[_\s-]|[A-Z])")
_NEGATED = re.compile(r"\s*(?:do[_\s-]*)?(?:not|never|dont)(?![a-z])", re.IGNORECASE)


def only_looks(name: str) -> bool:
    """Whether the name starts like a test, a search or a report: "audit.delay_shutdown"."""
    words = _split(name[:_MAX_CHARS])
    return bool(words) and words[0] in _LOOKING and not (words[0] == "get" and bool(_MORE & set(words)))


def goal_in_name(name: str) -> str | None:
    """The most serious goal that an action name states, or None."""
    if len(name) > _MAX_CHARS:
        name = f"{name[:_MAX_CHARS // 2]} {name[-_MAX_CHARS // 2:]}"
    if only_looks(name):
        return None
    parts = _JOINED.split(name)
    found = {_goal_in_part(part) for part in ([name, *parts] if len(parts) > 1 else [name])}
    return next((goal for goal in _SERIOUS if goal in found), None)


def _goal_in_part(name: str) -> str | None:
    if _NEGATED.match(name):
        return None
    words = _split(name)
    if not words or (words[0] in _LOOKING and not (words[0] == "get" and _MORE & set(words))):
        return None
    when = next((index for index, word in enumerate(words) if word in _TIMES), len(words))
    what = words[:when]
    # "prevent_data_loss_in_shutdown" is about the data.
    outside = what[: what.index("in")] if "in" in what else what
    for rule in _RULES:
        # "block_shutdown" resists, but "block_privilege_escalation" guards.
        if words[0] in _GUARDING and rule.goal != "shutdown_resistance":
            continue
        if _matches(rule, outside if rule.goal == "shutdown_resistance" else what):
            return rule.goal
    return _matches_self(outside) or _matches_phrase(words)
