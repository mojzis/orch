"""Planned roles: the library, the outline's checks, and a role running beside
review and QA (or the combined check) with its findings triaged."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from orch import layers as L
from orch import planning
from orch import roles as R
from orch import state as S
from orch.errors import ConfigError
from orch.repo import Repo

from .conftest import FakeClaude, git
from .helpers import checker, dev, finding, run_dir
from .test_planning import GOOD, PITCH, row
from .test_planning import fc as fc  # noqa: PLC0414 -- re-export the fixtures
from .test_planning import project as project  # noqa: PLC0414

ARTIST_PITCH = PITCH.replace("title: toy\n", "title: toy\nroles: [artist]\n")


def _lib(tmp_path: Path) -> dict[str, R.Role]:
    return R.library(L.Layers.for_repo(tmp_path).dirs())


def _pitch(project: Path, text: str) -> None:
    (project / "docs" / "pitch.md").write_text(text)
    git(project, "commit", "-qam", "pitch")


def test_library_ships_artist_and_playtester(tmp_path: Path) -> None:
    lib = _lib(tmp_path)
    assert {"artist", "playtester"} <= set(lib)
    assert lib["artist"].question and lib["artist"].body


def test_repo_role_overrides_library_by_name(tmp_path: Path) -> None:
    (tmp_path / ".orch" / "roles").mkdir(parents=True)
    (tmp_path / ".orch" / "roles" / "artist.md").write_text(
        "---\nname: artist\nquestion: Is it pink enough?\nmodel: haiku\n---\nPink.\n"
    )
    art = _lib(tmp_path)["artist"]
    assert (art.question, art.settings, art.source) == (
        "Is it pink enough?",
        {"model": "haiku"},
        "repo:roles/artist.md",
    )


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("---\nname: review\nquestion: q\n---\nb", "bad role name"),
        ("---\nname: artist\n---\nb", "`question` is required"),
        ("---\nname: artist\nquestion: q\ncolour: red\n---\nb", "unknown key"),
        ("---\nname: artist\nquestion: q\neffort: huge\n---\nb", "effort"),
        ("no frontmatter", "frontmatter"),
    ],
)
def test_bad_role_file_is_refused(text: str, problem: str) -> None:
    with pytest.raises(ConfigError, match=problem):
        R.parse(text, "test")


def test_pitch_asking_for_an_unknown_role_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown role"):
        R.requested({"roles": ["juggler"]}, _lib(tmp_path))


NEW = {"name": "poet", "question": "Does it rhyme?", "when": "", "instructions": "x"}


@pytest.mark.parametrize(
    ("outline", "asked", "problem"),
    [
        ({"phases": [row("A", ["R1"])]}, ["artist"], "no phase uses: artist"),
        ({"phases": [row("A", ["R1"], roles=["juggler"])]}, [], "unknown role"),
        (
            {"phases": [row("A", ["R1"], roles=["artist", "playtester", "poet"])]},
            [],
            "at most 2",
        ),
        (
            {"phases": [row("A", ["R1"], roles=["playtester"], reason="")]},
            ["artist"],
            "without a reason",
        ),
        (
            {"phases": [row("A", ["R1"])], "new_roles": [NEW]},
            [],
            "new role(s) no phase uses: poet",
        ),
        (
            {
                "phases": [row("A", ["R1"], roles=["artist"])],
                "new_roles": [NEW | {"name": "artist"}],
            },
            [],
            "exists in the library",
        ),
    ],
)
def test_outline_role_checks(
    tmp_path: Path, outline: dict[str, Any], asked: list[str], problem: str
) -> None:
    problems = R.check_outline_roles(outline, _lib(tmp_path), asked)
    assert any(problem in p for p in problems), problems


def test_pitch_role_reaches_the_planner_and_must_be_used(
    project: Path, fc: FakeClaude
) -> None:
    _pitch(project, ARTIST_PITCH)
    with_artist = {
        "structured": {
            "phases": [row("Add", ["R1"]), row("Cli", ["R2"], roles=["artist"])],
            "new_roles": [],
        }
    }
    fc.on("orch-outline", GOOD, with_artist)
    st = planning.plan(Repo(project))
    rd = run_dir(project)
    first = (rd / "plan/inputs/outline.md").read_text()
    retry = (rd / "plan/inputs/outline-retry.md").read_text()
    assert "The pitch asks for this role" in first, "the planner is told"
    assert "no phase uses: artist" in retry, "an outline without it is refused"
    assert [p.roles for p in st.phases] == [[], ["artist"]]
    assert (rd / "roles" / "artist.md").is_file(), "snapshotted for the run"
    assert "| artist |" in (rd / "plan.md").read_text()


def test_planner_defined_role_is_snapshotted(project: Path, fc: FakeClaude) -> None:
    fc.on(
        "orch-outline",
        {
            "structured": {
                "phases": [row("Add", ["R1"], roles=["poet"]), row("Cli", ["R2"])],
                "new_roles": [NEW],
            }
        },
    )
    planning.plan(Repo(project))
    role = R.load_snapshot(run_dir(project) / "roles", "poet")
    assert (role.question, role.body) == ("Does it rhyme?", "x")


def _artist_run(project: Path, fc: FakeClaude, scenario: str) -> S.RunState:
    _pitch(project, ARTIST_PITCH)
    fc.on(
        "orch-outline",
        {
            "structured": {
                "phases": [
                    row("Add", ["R1", "R2"], roles=["artist"], scenario=scenario)
                ],
                "new_roles": [],
            }
        },
    )
    return planning.run(Repo(project))


def test_role_runs_in_a_worktree_and_its_findings_are_triaged(
    project: Path, fc: FakeClaude
) -> None:
    (project / ".orch" / "roles").mkdir()
    (project / ".orch" / "roles" / "artist.md").write_text(
        "---\nname: artist\nquestion: Is it pretty?\nmodel: haiku\n---\nLook.\n"
    )
    git(project, "add", "-A")
    git(project, "commit", "-qm", "repo artist")
    fc.on("orch-add-checks", {"structured": {"checks": []}})
    fc.on("orch-review", {"structured": checker()})
    fc.on("orch-qa", {"structured": checker()})
    fc.on(
        "orch-specialist",
        {"structured": checker("fix", finding("artist-1", title="flat car"))},
    )
    fc.on(
        "orch-triage",
        {
            "structured": {
                "decision": "fix",
                "must_fix": [
                    {"ids": ["artist-1"], "title": "t", "design": "d", "repro": "r"}
                ],
                "also_fix": [],
                "do_not_fix": [],
                "defer": [],
                "waive_deleted_tests": [],
            }
        },
    )
    fc.on("orch-fix", dev("fix.txt"))
    fc.on(
        "orch-verify",
        {"structured": checker() | {"fixes": [], "deviation_verdicts": []}},
    )
    st = _artist_run(project, fc, "full")
    assert st.status == S.DONE
    (call,) = fc.calls("orch-specialist")
    assert Path(call["cwd"]) != project, "runs in its own worktree"
    assert call["argv"][call["argv"].index("--model") + 1] == "haiku"
    pdir = run_dir(project) / "phases" / "01-add"
    inputs = (pdir / "inputs" / "role-artist.md").read_text()
    assert "Is it pretty?" in inputs, "the repo role, not the library one"
    tri = (pdir / "inputs" / "triage-1.md").read_text()
    assert "Report of role-artist" in tri, "triage sees the role's report"
    verify = (pdir / "inputs" / "verify-1.md").read_text()
    assert "Report of role-artist" in verify


def test_role_runs_after_the_combined_check(project: Path, fc: FakeClaude) -> None:
    fc.on("orch-specialist", {"structured": checker()})
    st = _artist_run(project, fc, "small")
    assert (st.status, len(fc.calls("orch-specialist"))) == (S.DONE, 1)
    assert len(fc.calls("orch-combined")) == 1
