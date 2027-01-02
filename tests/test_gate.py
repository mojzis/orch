from __future__ import annotations

from pathlib import Path

import pytest

from orch.gate import GateSpec, run_gate, waived_in_brief

from .conftest import git

GLOBS = ("tests/**", "**/test_*.py")


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, str]:
    r = tmp_path / "r"
    (r / "tests").mkdir(parents=True)
    git(r, "init", "-q", "-b", "main")
    (r / "tests" / "test_a.py").write_text(
        "def test_one():\n    pass\n\n\ndef test_two():\n    pass\n"
    )
    (r / "QA.md").write_text("oracles\n")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "base")
    return r, git(r, "rev-parse", "HEAD")


def _commit(r: Path) -> None:
    git(r, "add", "-A")
    git(r, "commit", "-qm", "change")


def _violations(r: Path, base: str) -> list[str]:
    return run_gate(r, GateSpec("", GLOBS, ("QA.md",)), base).violations


def test_clean_change_passes(repo: tuple[Path, str]) -> None:
    r, base = repo
    (r / "tests" / "test_b.py").write_text("def test_three():\n    pass\n")
    _commit(r)
    res = run_gate(r, GateSpec("true", GLOBS, ("QA.md",)), base)
    assert (res.ok, res.violations) == (True, [])


def test_new_skip_is_not_evidence(repo: tuple[Path, str]) -> None:
    r, base = repo
    (r / "tests" / "test_b.py").write_text(
        "import pytest\n\n@pytest.mark.skip\ndef test_three():\n    pass\n"
    )
    _commit(r)
    assert _violations(r, base) == [
        "new skip/xfail in tests/test_b.py: @pytest.mark.skip"
    ]


def test_deleted_test_function_and_file(repo: tuple[Path, str]) -> None:
    r, base = repo
    (r / "tests" / "test_a.py").unlink()
    _commit(r)
    assert _violations(r, base) == [
        "deleted test file tests/test_a.py",
        "deleted test test_one",
        "deleted test test_two",
    ]


def test_moved_test_is_not_deleted(repo: tuple[Path, str]) -> None:
    r, base = repo
    (r / "tests" / "test_a.py").write_text("def test_one():\n    pass\n")
    (r / "tests" / "test_c.py").write_text("def test_two():\n    assert 1\n")
    _commit(r)
    assert _violations(r, base) == []


def test_qa_md_edit_and_dirty_tree(repo: tuple[Path, str]) -> None:
    r, base = repo
    (r / "QA.md").write_text("weaker oracles\n")
    _commit(r)
    (r / "scratch.txt").write_text("x")
    assert _violations(r, base) == [
        "edited protected file QA.md (only humans change it)",
        "uncommitted changes: scratch.txt",
    ]


def test_failing_command_fails_gate(repo: tuple[Path, str]) -> None:
    r, base = repo
    res = run_gate(r, GateSpec("echo nope; exit 3", GLOBS, ()), base)
    assert (res.ok, res.returncode, res.output.strip()) == (False, 3, "nope")
    assert res.summary() == "`echo nope; exit 3` exited 3"


def test_caches_are_not_uncommitted_changes(repo: tuple[Path, str]) -> None:
    r, base = repo
    (r / "tests" / "__pycache__").mkdir()
    (r / "tests" / "__pycache__" / "test_a.cpython-313.pyc").write_text("x")
    (r / "notes.txt").write_text("x")
    spec = GateSpec("", GLOBS, (), dirty_ignore=("*__pycache__/*",))
    assert run_gate(r, spec, base).violations == ["uncommitted changes: notes.txt"]


@pytest.mark.parametrize(
    ("waived", "left"),
    [
        (["tests/test_a.py"], []),
        (
            ["tests/test_a.py::test_one"],
            ["deleted test file tests/test_a.py", "deleted test test_two"],
        ),
        (
            ["tests/test_*.py"],  # exact paths only, no globs
            [
                "deleted test file tests/test_a.py",
                "deleted test test_one",
                "deleted test test_two",
            ],
        ),
    ],
)
def test_waiver_covers_a_deleted_file(
    repo: tuple[Path, str], waived: list[str], left: list[str]
) -> None:
    r, base = repo
    (r / "tests" / "test_a.py").unlink()
    _commit(r)
    res = run_gate(r, GateSpec("", GLOBS, ()), base, waived)
    assert (res.violations, res.waived) == (left, waived)


@pytest.mark.parametrize(
    ("waived", "left"),
    [
        (["tests/test_a.py::test_two"], []),
        (["tests/test_a.py"], ["deleted test test_two"]),  # the file is still there
    ],
)
def test_waiver_covers_one_test_of_a_kept_file(
    repo: tuple[Path, str], waived: list[str], left: list[str]
) -> None:
    r, base = repo
    (r / "tests" / "test_a.py").write_text("def test_one():\n    pass\n")
    _commit(r)
    assert run_gate(r, GateSpec("", GLOBS, ()), base, waived).violations == left


def test_waived_in_brief_reads_only_its_section() -> None:
    brief = """# Phase 1

## Tests to write

- `tests/test_new.py`

## Deleted tests

The old module goes, so do its tests:

- `tests/test_x.py`: covers the removed module
* tests/test_y.py::test_old

## Baseline

- `tests/test_z.py` passes
"""
    assert waived_in_brief(brief) == ["tests/test_x.py", "tests/test_y.py::test_old"]


def test_gate_writes_its_full_output_to_the_log(repo: tuple[Path, str]) -> None:
    r, base = repo
    log = r.parent / "gate.log"
    res = run_gate(r, GateSpec("seq 1 3000; exit 0", GLOBS, ()), base, log=log)
    text = log.read_text()
    assert (res.log, res.head, "\n1\n" in text, text.splitlines()[0]) == (
        "gate.log",
        git(r, "rev-parse", "HEAD"),
        True,
        "$ seq 1 3000; exit 0",
    )


def test_gate_without_a_command_writes_no_log(repo: tuple[Path, str]) -> None:
    r, base = repo
    log = r.parent / "gate.log"
    res = run_gate(r, GateSpec("", GLOBS, ()), base, log=log)
    assert (res.log, log.exists()) == ("", False)


def test_a_long_gate_log_keeps_the_end_and_says_what_it_cut(
    repo: tuple[Path, str],
) -> None:
    r, base = repo
    log = r.parent / "gate.out.txt"
    run_gate(r, GateSpec("seq 1 40000", GLOBS, ()), base, log=log)
    text = log.read_text()
    assert (
        "characters cut" in text.splitlines()[2],
        text.rstrip().endswith("40000"),
    ) == (
        True,
        True,
    )
