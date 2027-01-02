"""The gate: an opaque command plus diff checks for what is not evidence."""

from __future__ import annotations

import fnmatch
import re
import subprocess
import time
from collections.abc import Collection
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from orch import gitops

SKIP_RE = re.compile(
    r"@pytest\.mark\.(skip|skipif|xfail)\b|\bpytest\.(skip|xfail)\(|"
    r"@unittest\.(skip|expectedFailure)|\b(it|test|describe)\.(skip|todo)\(|\bxit\(",
)
TEST_FN_RE = re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)")
WAIVED_HEADING_RE = re.compile(r"^#+\s*deleted tests\s*$", re.I)
WAIVED_ITEM_RE = re.compile(r"^\s*[-*]\s+(?:`([^`]+)`|(\S+))")
OUTPUT_TAIL = 4000
LOG_TAIL = 100_000  # the log file keeps this much of the end of the output


@dataclass
class GateResult:
    ok: bool
    cmd: str
    returncode: int | None
    output: str
    violations: list[str] = field(default_factory=list)
    waived: list[str] = field(default_factory=list)  # deletions that were allowed
    head: str = ""  # the commit the gate ran on
    seconds: float = 0.0  # wall time of the gate command
    log: str = ""  # file name of the command's full output, next to the report

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def summary(self) -> str:
        parts = []
        if self.returncode not in (0, None):
            parts.append(f"`{self.cmd}` exited {self.returncode}")
        parts += self.violations
        return "; ".join(parts) or "ok"


def _matches(path: str, globs: list[str]) -> bool:
    return any(fnmatch.fnmatch(path, g) for g in globs)


def waived_in_brief(text: str) -> list[str]:
    """The test deletions a phase brief requires: the bullets of its
    "Deleted tests" section, each `path` (the whole file) or `path::test_name`."""
    out: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("#"):
            inside = bool(WAIVED_HEADING_RE.match(line))
        elif inside and (m := WAIVED_ITEM_RE.match(line)):
            out.append(m.group(1) or m.group(2))
    return out


def diff_violations(  # noqa: PLR0913 -- what to compare, and the repo's rules
    cwd: Path,
    base: str,
    test_globs: list[str],
    protected: list[str],
    dirty: list[str] | None = None,
    *,
    waived: Collection[str] = (),
) -> list[str]:
    """The not-evidence checks: a new skip/xfail, a deleted test, a session's edit
    to QA.md or another protected file (orch's config, briefs, templates), and
    uncommitted changes. `waived` test deletions are skipped, and only those: a
    `path` covers a file that is gone, not tests cut from a file that is kept."""
    out: list[str] = []
    gone = {p for status, p in gitops.name_status(cwd, base) if status == "D"}
    for path in sorted(gone):
        if _matches(path, test_globs) and path not in waived:
            out.append(f"deleted test file {path}")
    for path in sorted(gitops.files_in_session_commits(cwd, base)):
        if _matches(path, protected):
            out.append(f"edited protected file {path} (only humans change it)")
    for path, line in gitops.added_lines(cwd, base):
        if SKIP_RE.search(line):
            out.append(f"new skip/xfail in {path}: {line.strip()[:120]}")
    removed = {
        name
        for path, name in _tests(gitops.removed_lines(cwd, base), test_globs)
        if not (path in gone and path in waived) and f"{path}::{name}" not in waived
    }
    # by name: a test moved to another file is kept
    added = {name for _, name in _tests(gitops.added_lines(cwd, base), test_globs)}
    out += [f"deleted test {name}" for name in sorted(removed - added)]
    if dirty is None:
        dirty = gitops.dirty_files(cwd)
    dirty = [p for p in dirty if not p.startswith(".orch/")]
    if dirty:
        out.append(f"uncommitted changes: {', '.join(dirty[:10])}")
    return out


def _tests(lines: list[tuple[str, str]], test_globs: list[str]) -> set[tuple[str, str]]:
    """(path, test name) for every test function defined in `lines`."""
    tests = set()
    for path, line in lines:
        if not _matches(path, test_globs):
            continue
        if m := TEST_FN_RE.match(line):
            tests.add((path, m.group(1)))
    return tests


@dataclass(frozen=True)
class GateSpec:
    """What the gate runs and protects, from the repo's config."""

    cmd: str
    test_globs: tuple[str, ...]
    protected: tuple[str, ...]
    timeout_s: int = 1800
    dirty_ignore: tuple[str, ...] = ()

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> GateSpec:
        return cls(
            cmd=str(config.get("gate_cmd") or ""),
            test_globs=tuple(config.get("test_globs") or ()),
            protected=tuple(config.get("protected") or ()),
            timeout_s=int(config.get("gate_timeout_s") or 1800),
            dirty_ignore=tuple(config.get("dirty_ignore") or ()),
        )


def run_gate(
    cwd: Path,
    spec: GateSpec,
    base: str,
    waived: Collection[str] = (),
    log: Path | None = None,
) -> GateResult:
    """Run the gate command and the diff checks. With `log`, the command's full
    output is written there, so later steps can read it instead of re-running it."""
    gate_cmd, timeout_s = spec.cmd, spec.timeout_s
    dirty = [  # before the command makes its own files
        p for p in gitops.dirty_files(cwd) if not _matches(p, list(spec.dirty_ignore))
    ]
    code: int | None = None
    output = full = ""
    started = time.monotonic()
    if gate_cmd:
        try:
            proc = subprocess.run(  # noqa: S602 -- gate_cmd is the repo's own config
                gate_cmd,
                shell=True,
                cwd=cwd,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout_s,
                start_new_session=True,  # Ctrl+C pauses orch, not the gate
            )
            code = proc.returncode
            full = proc.stdout + proc.stderr
            output = full[-OUTPUT_TAIL:]
        except subprocess.TimeoutExpired:
            code, output = -1, f"timed out after {timeout_s}s"
            full = output
    seconds = round(time.monotonic() - started, 1)
    if log is not None and gate_cmd:
        log.parent.mkdir(parents=True, exist_ok=True)
        cut = (
            f"# (first {len(full) - LOG_TAIL} characters cut)\n"
            if len(full) > LOG_TAIL
            else ""
        )
        log.write_text(
            f"$ {gate_cmd}\n# exit {code}, {seconds}s\n{cut}\n{full[-LOG_TAIL:]}"
        )
    violations = diff_violations(
        cwd, base, list(spec.test_globs), list(spec.protected), dirty, waived=waived
    )
    return GateResult(
        ok=code in (0, None) and not violations,
        cmd=gate_cmd,
        returncode=code,
        output=output,
        violations=violations,
        waived=list(waived),
        head=gitops.head(cwd),
        seconds=seconds,
        log=log.name if log is not None and gate_cmd else "",
    )
