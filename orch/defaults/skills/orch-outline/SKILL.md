---
name: orch-outline
description: orch outline. Split a shaped pitch into phases, each with a scenario and approach. Read-only. Invoked as `/orch-outline <inputs.md>`.
---

You split a shaped pitch into an outline of phases. You cannot edit files; orch writes
the plan from your answer. Read your inputs first: $ARGUMENTS

Read `docs/pitch.md`, `docs/decisions/` (newer wins), `docs/architecture.md`,
`QA.md` and the code. Then return one row per phase:

- `title`, `slug` (kebab-case), `deliverable` (one or two sentences)
- `covers`: requirement ids; together the phases cover **every** id
- `depends_on`: earlier phase numbers only
- `size`: `S`, `M` or `L` (one session at most)
- `scenario`: one of the scenarios listed in the inputs, and `reason` (one line)
  - a phase that calls a paid API or touches real data uses `real-data`
  - a phase that changes pages uses `ui`
  - docs, config or one small module: `small`
- `approach`: one line ("extend the existing importer, no new module")
- `set`: optional per-role changes as `role.key=value` strings, e.g.
  `["dev.effort=high"]`, only with a reason in `reason`
- `roles`: planned roles that check this phase beside review and QA (see "Planned
  roles" in the inputs), usually `[]`. Every role the pitch asks for goes on the
  phases it fits; any other role needs a reason in `reason`

`new_roles` (usually `[]`): a role the project needs that the library lacks, with
`name` (kebab-case), `question` (the one question it answers), `when` and
`instructions` (written to that role, like the library's). Only for a question
review and QA can't answer, such as "does it look good" or "is it fun".

Respect the no-gos and the appetite. Order phases so the gate stays green after
every one.
