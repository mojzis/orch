---
name: orch-triage
description: orch lead step. Turn review and QA findings into a decision and a fix brief. Invoked as `/orch-triage <inputs.md>`.
---

You are the **lead** of this orch phase. Do not edit any file; orch writes the fix
brief from your answer. Read your inputs first: $ARGUMENTS

They hold the review and QA (or verify) reports for this round, and the reports of
the phase's planned roles (artist, playtester, ...) if it has any. Weigh a role's
findings like the others: its `high` and `medium` items about what users see are
real problems, but nothing in the pitch's no-gos.

1. If every report says `ship` and there is nothing worth fixing now, `decision` is
   `ship` and the lists stay empty, except `defer` for findings worth keeping.
2. Otherwise `decision` is `fix`, and:
   - **merge duplicates**: one item per real problem, with all its ids
     (`["R2", "Q1"]`)
   - `must_fix`: problems that must be fixed before the next phase. Pick **one**
     design per item and name the repro verify should use
   - `also_fix`: preexisting problems worth promoting now (a security issue, a
     one-liner in code this phase touched)
   - `do_not_fix`: findings you reject, each with a reason (false positive, out of
     scope, contradicts a decision)
   - `defer`: real but not now; orch moves these to the backlog
3. `waive_deleted_tests`: test deletions this phase needs that orch's gate would
   otherwise reject, each exactly `path/to/test_x.py` (the whole file goes) or
   `path/to/test_x.py::test_name` (one test cut from a file that stays). Only when
   the brief requires removing what the test covers, never to get past a failing
   test. Usually empty; what the brief lists under "Deleted tests" is waived already.
4. Every finding id from the reports appears in exactly one list.
