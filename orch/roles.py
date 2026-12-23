"""Planned roles: extra checkers the outline adds to phases, beside review and QA.

A role is a markdown file with frontmatter (`name`, `question`, `when`, optional
`model`, `effort`, `max_budget_usd`) and a body of instructions. orch ships a
library in `defaults/roles/`; the user (`~/.config/orch/roles/`) and the repo
(`.orch/roles/`) add or override roles by name. The pitch asks for roles with
`roles: [artist]` in its frontmatter; the outline puts roles on phases and may
define new ones. Code checks the outline against the caps below and snapshots
every role the run uses into the run dir, so a resumed run reads the same text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from orch.errors import ConfigError
from orch.layers import check_roles
from orch.scenario import ROLES

MAX_ROLES_PER_PHASE = 2
MAX_NEW_ROLES = 3
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
SETTING_KEYS = ("model", "effort", "max_budget_usd")
_FRONT = re.compile(r"^---\n(.*?)\n---\n?(.*)$", re.DOTALL)


@dataclass(frozen=True)
class Role:
    name: str
    question: str
    body: str
    when: str = ""
    settings: dict[str, Any] = field(default_factory=dict)
    source: str = ""  # layer it came from, or "outline" for a new role

    def to_md(self) -> str:
        front: dict[str, Any] = {"name": self.name, "question": self.question}
        if self.when:
            front["when"] = self.when
        front |= self.settings
        head = yaml.safe_dump(front, sort_keys=False, allow_unicode=True).strip()
        return f"---\n{head}\n---\n\n{self.body.strip()}\n"


def parse(text: str, src: str) -> Role:
    m = _FRONT.match(text)
    if not m:
        raise ConfigError(f"{src}: a role file starts with --- frontmatter ---")
    data = yaml.safe_load(m.group(1)) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{src}: frontmatter must be a mapping")
    name = str(data.get("name") or "")
    if not NAME_RE.match(name) or name in ROLES:
        raise ConfigError(
            f"{src}: bad role name {name!r}",
            hint="kebab-case, 2-31 chars, not a built-in role such as review or qa",
        )
    if not str(data.get("question") or "").strip():
        raise ConfigError(f"{src}: `question` is required (what the role answers)")
    if unknown := sorted(set(data) - {"name", "question", "when", *SETTING_KEYS}):
        raise ConfigError(
            f"{src}: unknown key(s) {', '.join(unknown)}",
            hint=f"keys: name, question, when, {', '.join(SETTING_KEYS)}",
        )
    settings = {k: data[k] for k in SETTING_KEYS if k in data}
    check_roles({"specialist": settings}, src)
    return Role(
        name=name,
        question=str(data["question"]).strip(),
        body=m.group(2).strip(),
        when=str(data.get("when") or "").strip(),
        settings=settings,
        source=src,
    )


def library(dirs: list[tuple[str, Path]]) -> dict[str, Role]:
    """Every role in `roles/*.md` of each layer, a higher layer winning by name."""
    found: dict[str, Role] = {}
    for layer, d in dirs:
        for p in sorted((d / "roles").glob("*.md")):
            role = parse(p.read_text(encoding="utf-8"), f"{layer}:roles/{p.name}")
            if role.name != p.stem:
                raise ConfigError(
                    f"{role.source}: name {role.name!r} differs from the file name"
                )
            found[role.name] = role
    return found


def requested(pitch: dict[str, Any], lib: dict[str, Role]) -> list[str]:
    """Roles the pitch asks for in its frontmatter; each must exist."""
    raw = pitch.get("roles") or []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise ConfigError("pitch: `roles` must be a list of role names")
    if unknown := [r for r in raw if r not in lib]:
        raise ConfigError(
            f"pitch asks for unknown role(s): {', '.join(unknown)}",
            hint=f"known roles: {', '.join(lib) or '(none)'}; add one as "
            ".orch/roles/<name>.md",
        )
    return list(dict.fromkeys(raw))


def new_roles(outline: dict[str, Any]) -> list[Role]:
    return [
        Role(
            name=str(r.get("name") or ""),
            question=str(r.get("question") or "").strip(),
            body=str(r.get("instructions") or "").strip(),
            when=str(r.get("when") or "").strip(),
            source="outline",
        )
        for r in outline.get("new_roles") or []
    ]


def check_outline_roles(
    outline: dict[str, Any],
    lib: dict[str, Role],
    asked: list[str],
    first_n: int = 1,
) -> list[str]:
    """New roles well formed and few; every phase role known, at most a few per
    phase; every role the pitch asked for used; a role the pitch did not ask for
    needs the phase's reason."""
    made = new_roles(outline)
    problems = _check_new(made, lib)
    names = [r.name for r in made]
    known = set(lib) | set(names)
    used: set[str] = set()
    for i, p in enumerate(outline.get("phases") or []):
        roles = list(p.get("roles") or [])
        used |= set(roles)
        problems += _check_phase(
            f"phase {first_n + i} ({p.get('title', '?')})",
            roles,
            known,
            asked,
            has_reason=bool(str(p.get("reason") or "").strip()),
        )
    if missing := [r for r in asked if r not in used]:
        problems.append(
            f"the pitch asks for role(s) no phase uses: {', '.join(missing)}"
        )
    if unused := [n for n in names if n not in used]:
        problems.append(f"new role(s) no phase uses: {', '.join(unused)}")
    return problems


def _check_new(made: list[Role], lib: dict[str, Role]) -> list[str]:
    problems = []
    if len(made) > MAX_NEW_ROLES:
        problems.append(f"{len(made)} new roles, at most {MAX_NEW_ROLES}")
    for r in made:
        if not NAME_RE.match(r.name) or r.name in ROLES:
            problems.append(f"new role {r.name!r}: kebab-case, not a built-in role")
        elif r.name in lib:
            problems.append(f"new role {r.name!r} exists in the library: use it")
        if not (r.question and r.body):
            problems.append(f"new role {r.name!r} needs a question and instructions")
    names = [r.name for r in made]
    if len(set(names)) != len(names):
        problems.append("new role names are not unique")
    return problems


def _check_phase(
    label: str, roles: list[str], known: set[str], asked: list[str], *, has_reason: bool
) -> list[str]:
    problems = []
    if unknown := [r for r in roles if r not in known]:
        problems.append(f"{label}: unknown role(s) {', '.join(unknown)}")
    if len(roles) > MAX_ROLES_PER_PHASE:
        problems.append(f"{label}: {len(roles)} roles, at most {MAX_ROLES_PER_PHASE}")
    if len(set(roles)) != len(roles):
        problems.append(f"{label}: a role is listed twice")
    if (unasked := [r for r in roles if r not in asked]) and not has_reason:
        problems.append(f"{label} adds role(s) {', '.join(unasked)} without a reason")
    return problems


def snapshot(dest: Path, roles: list[Role]) -> None:
    """Write the run's roles to `dest/<name>.md`; a role already there stays."""
    dest.mkdir(parents=True, exist_ok=True)
    for r in roles:
        p = dest / f"{r.name}.md"
        if not p.exists():
            p.write_text(r.to_md(), encoding="utf-8")


def load_snapshot(dest: Path, name: str) -> Role:
    p = dest / f"{name}.md"
    if not p.is_file():
        raise ConfigError(
            f"role {name!r} has no definition at {p}",
            hint="replan with `orch plan --from N`",
        )
    return parse(p.read_text(encoding="utf-8"), f"run:roles/{p.name}")


def describe_library(lib: dict[str, Role], asked: list[str]) -> str:
    if not lib:
        return "(none)"
    lines = []
    for r in lib.values():
        flag = " **The pitch asks for this role.**" if r.name in asked else ""
        when = f" Use for: {r.when}" if r.when else ""
        lines.append(f"- `{r.name}`: {r.question}{when}{flag}")
    return "\n".join(lines)
