"""Scenarios: which steps a phase runs, and the rules every scenario keeps."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from orch.errors import ConfigError

# Steps in the only order the loop runs them. A scenario picks a subsequence.
STEP_ORDER = (
    "brief",
    "dev",
    "gate",
    "add_checks",
    "review_qa",
    "review_combined",
    "review_lean",
    "triage",
    "fix",
    "verify",
    "probe",
    "record",
)

# Steps where a session other than dev checks dev's work; a scenario has one.
CHECK_STEPS = ("review_qa", "review_combined", "review_lean")

# Session roles and the step they belong to. `review_qa` runs two sessions.
ROLES = (
    "outline",
    "outline_review",
    "brief",
    "plan_review",
    "dev",
    "add_checks",
    "review",
    "qa",
    "combined",
    "lean_review",  # the lean scenario's one bounded reviewer
    "triage",
    "fix",
    "verify",
    "probe",
    "learnings",
    "specialist",  # a planned role (orch/roles.py), beside review and QA
)


@dataclass(frozen=True)
class Scenario:
    name: str
    steps: tuple[str, ...]
    description: str = ""
    # role -> settings, each tagged with the layer it came from, lowest first
    role_settings: tuple[tuple[str, str, dict[str, Any]], ...] = field(
        default_factory=tuple
    )
    sources: tuple[str, ...] = ()  # files, lowest layer first

    def has(self, step: str) -> bool:
        return step in self.steps


def validate(s: Scenario) -> None:
    """Refuse a scenario that breaks a rule every scenario keeps."""
    unknown = [x for x in s.steps if x not in STEP_ORDER]
    if unknown:
        raise ConfigError(
            f"scenario {s.name!r}: unknown step(s) {', '.join(unknown)}",
            hint=f"steps are: {', '.join(STEP_ORDER)}",
        )
    positions = [STEP_ORDER.index(x) for x in s.steps]
    if positions != sorted(positions) or len(set(positions)) != len(positions):
        raise ConfigError(
            f"scenario {s.name!r}: steps out of order or repeated",
            hint=f"keep this order: {' -> '.join(STEP_ORDER)}",
        )
    rules = [
        ("dev" in s.steps, "every scenario has a dev step"),
        (
            "dev" not in s.steps or _next(s, "dev") == "gate",
            "the gate runs right after dev (it runs after fix automatically)",
        ),
        (
            len(checked := [x for x in CHECK_STEPS if x in s.steps]) >= 1,
            "dev's work is checked by a different session (review_qa, "
            "review_combined or review_lean)",
        ),
        (
            len(checked) <= 1,
            "pick one of review_qa, review_combined and review_lean",
        ),
        (
            "review_lean" not in s.steps
            or not {"add_checks", "triage", "verify"} & set(s.steps),
            "review_lean has no add_checks, triage or verify: dev fixes its findings",
        ),
        (s.steps[-1:] == ("record",), "every phase ends with record"),
        (
            "triage" not in s.steps or "fix" in s.steps,
            "triage needs a fix step",
        ),
        (
            "verify" not in s.steps or "fix" in s.steps,
            "verify needs a fix step",
        ),
    ]
    for ok, rule in rules:
        if not ok:
            raise ConfigError(f"scenario {s.name!r} breaks a rule: {rule}")


def _next(s: Scenario, step: str) -> str | None:
    i = s.steps.index(step)
    return s.steps[i + 1] if i + 1 < len(s.steps) else None
