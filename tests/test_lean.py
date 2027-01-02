"""The lean scenario: dev, gate, one bounded reviewer, dev fixes its own findings."""

from __future__ import annotations

from pathlib import Path

import pytest

from orch import loop
from orch import state as S
from orch.repo import Repo

from .conftest import FakeClaude
from .helpers import DEV_OK, LEARN, checker, dev, finding, make_project, run_dir

NOT_IN_LEAN = (
    "orch-add-checks",
    "orch-qa",
    "orch-review",
    "orch-triage",
    "orch-verify",
)


def _run(repo: Path) -> S.RunState:
    return loop.execute(loop.start_or_resume(Repo(repo), scenario="lean"))


@pytest.fixture
def fc(fake_claude: FakeClaude) -> FakeClaude:
    focus = DEV_OK | {"review_focus": ["the shelf can lose progress on delete"]}
    fake_claude.on("orch-dev", dev("work.txt", report=focus))
    fake_claude.on("orch-learnings", {"structured": LEARN})
    fake_claude.on("orch-fix", dev("fix.txt"))
    return fake_claude


def test_a_clean_review_ships_with_no_other_checker(
    tmp_path: Path, fc: FakeClaude
) -> None:
    fc.on("orch-lean-review", {"structured": checker("ship")})
    st = _run(make_project(tmp_path, phases=1))
    skipped = [t for t in NOT_IN_LEAN if fc.calls(t)]
    assert (
        st.status,
        len(fc.calls("orch-lean-review")),
        skipped,
        fc.calls("orch-fix"),
    ) == (
        S.DONE,
        1,
        [],
        [],
    )


def test_the_reviewer_starts_from_devs_risks_and_the_gate_log(
    tmp_path: Path, fc: FakeClaude
) -> None:
    fc.on("orch-lean-review", {"structured": checker("ship")})
    project = make_project(tmp_path, phases=1)
    _run(project)
    inputs = (run_dir(project) / "phases/01-p1/inputs/lean_review.md").read_text()
    assert (
        "the shelf can lose progress on delete" in inputs,
        "## Gate already ran" in inputs,
    ) == (True, True)


def test_dev_fixes_the_findings_in_its_own_session(
    tmp_path: Path, fc: FakeClaude
) -> None:
    fc.on("orch-lean-review", {"structured": checker("fix", finding("L1", "high"))})
    st = _run(make_project(tmp_path, phases=1))
    dev_call, fix_call = fc.calls("orch-dev")[0], fc.calls("orch-fix")[0]
    assert (st.status, fix_call["resume"], fix_call["session"]) == (
        S.DONE,
        True,
        dev_call["session"],
    )


def test_the_resumed_fix_costs_only_its_own_turn(
    tmp_path: Path, fc: FakeClaude
) -> None:
    fc.on("orch-lean-review", {"structured": checker("fix", finding("L1", "high"))})
    st = _run(make_project(tmp_path, phases=1))
    costs = {r.key: round(r.cost, 4) for r in st.phases[0].sessions}
    assert (costs["dev"], costs["fix#1"]) == (0.01, 0.01)
