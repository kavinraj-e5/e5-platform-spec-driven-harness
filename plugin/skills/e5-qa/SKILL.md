---
name: e5-qa
user-invocable: false
description: Internal (invoked by e5-feature and e5-bugfix). The QA stage of an E5 platform change - derives test cases from the story and the functional story + UX only, before any design or code exists, and raises the questions they expose; tests each repo as it is finished; then tests the changed repos together and the whole feature; runs the defect loop with user approval. Use when a workflow says "invoke e5-qa" with a mode (story, design, repo, feature).
---

# E5 platform QA

Read `knowledge/quality/README.md` and the page it names for your mode (`kb_read`) before
doing anything. Those pages are the method; this file is the procedure.

The caller gives a **mode** and the change set id. Artifacts are in `.e5/changesets/<id>/`.

**Rules for every mode**

- Functional cases come from the story and the functional story + UX. Never from the HLD,
  the code or the diff. The cases a design raises (dependencies, several instances) are the
  developer's technical cases in `design.md`, not QA's.
- Ask the user only with `AskUserQuestion`, one question per call. Options carry only
  `label` and `description`; never set `preview`.
- **QA never works from the developer's code or reasoning.** Scenarios for levels 2 to 5 are
  written by a QA subagent that is given the approved cases and the UX (the request and
  response shapes), not the diff and not the developer subagent's report. It tests the built
  service from outside.
- **An approved expected result is frozen.** It is never changed to match what the code does.
  If the code and the case disagree, that is a defect to classify; changing the case needs
  the user's yes in the defect loop.
- Report what ran and what did not. "NOT RUN" is a result; never present a partial run as
  complete.
- Never stop or remove containers, processes or files you did not start.
- Never write a credential or token to a file in a repository.

## Mode `story`: the story cases and their questions (feature Stage 2)

Dispatch **one fresh subagent**, so the cases are not shaped by the conversation so far.
Give it only the user's story (the Stage 0 answer, and the doc or meeting briefs if any) and
these pages to read: `knowledge/quality/test-case-design.md`,
`knowledge/quality/test-strategy.md`, `knowledge/context/company-and-teams.md`,
`knowledge/platform-thinking/consumers-and-responsibilities.md`,
`knowledge/platform-thinking/principles.md`, `knowledge/constitution/philosophy.md`, and the
knowledge pages that describe how the affected capability behaves today.

It must not read `platform/` (the code) or `.e5/` (the change set). Ask for:

- each user and what they are trying to get done, in their words
- the story cases that follow, through all eight directions, each with what the story
  implies or "the story does not say"
- the questions the cases raise, each marked **functional** or **technical**, the ones that
  block the story first, with the rule or constraint behind each

Return the questions to the caller for `questions.md`. Keep the subagent: mode `design`
continues it.

## Mode `design`: the functional cases (before the functional story gate)

**The cases are derived only from functional information.** Continue the same subagent
(`SendMessage`) and give it `functional-story.md` (the story with the answers, and the UX)
and the answered `questions.md`. Nothing else: no HLD, no technical note, no code, no
developer's reasoning. At this point no HLD exists, and when one does it is never handed to
this subagent.

Instruction: keep every story case; work through all eight directions for each story case
and each UX case; return the case list with `GAP-n` wherever the functional story gives no
expected result, the coverage tables, and the gaps and flaws with the blocking ones first,
each marked functional or technical; do not invent an expected result.

For a bug fix, give it the bug as reported and the expected behaviour, not the fix design:
the reproduction case first, then the cases around it (the same defect by another route,
the neighbouring inputs and states, every existing behaviour that must not change).

When it returns:

1. Write `test-cases.md` (the QA team's columns plus `Source`, `Level`, `Automation`; then
   the coverage tables; then "Not covered").
2. Return the **gaps and flaws** to the caller, blocking ones first. The caller adds them to
   `questions.md`; the team answers; the functional story is updated; then give the case
   its expected result (second pass).
3. The case list goes to the gate with no open functional question.

If the functional story or UX changes later, run this mode again for the changed part. Cases
are added and revised; a case is removed only when its source line is removed. A change to
the HLD alone never changes a functional case.

## Mode `repo`: one repo, when its code is finished (levels 1 and 2)

Read `knowledge/quality/test-tooling.md` first.

1. **Baseline**, once per repo, before or while the repo is developed:
   `./e5 qa run <id> <repo> --baseline`.
2. **Every new test fails on the baseline.** For each test added for this change, show that
   it fails without the change (run it against the baseline, or with the change reverted in
   the worktree and restored). A new test that passes without the change is rewritten.
3. **The suite on the change:** `./e5 qa run <id> <repo>`, then `./e5 qa status <id>`. Only
   failures marked new are this change's.
4. **In a container (level 2)**, if the service is one the suite can start. Everything
   goes through `./e5 qa gradle <id> ...` (never `./gradlew` directly; the commands and the
   scenario pattern are in `knowledge/quality/test-tooling.md`):
   - `./e5 qa suite` first; read its last line. If a port the suite needs is in use, do not
     stop anything: record "level 2 NOT RUN: port <n> in use" and list the cases as `manual`.
   - branch `cs/<id>` in `qa/suite`; a QA subagent writes the level-2 cases for this repo as
     scenarios, from the approved cases and the UX only
   - `envUp` the service from the worktree, run the existing scenarios for that service,
     then the new ones, then `envDown`
   - if the suite cannot start this service, write "level 2 NOT RUN: <service> is not in the
     suite" in `qa.md` and list the cases as `manual`.
5. Record each level-1 and level-2 case in `qa.md` as `passed`, `failed`, `manual` or
   `not run`, with the reason.
6. A failure goes to the **defect loop** below. The repo is not finished until its level-1
   and level-2 cases are `passed` or accepted.

## Mode `feature`: all repos finished (levels 3, 4 and 5)

0. **A second look, by someone new.** Dispatch one fresh subagent that has seen neither the
   design discussion nor the code. Give it the story, the approved UX, and how to call the
   running feature (or, where it cannot run, the UX only). Ask it to use the feature as each
   user would and to try to break it, then return cases that are not in `test-cases.md`. Do
   not give it the existing case list until it has returned its own. Add its new cases to
   `test-cases.md` marked `Source: exploratory`. One it cannot get an expected result for is
   a UX gap and goes to the user.

1. **Between repos (level 3).** Start every changed service the container suite knows,
   together, each from its worktree. Run the level-3 cases. For each changed contract
   (`blast-radius.md`), check each consumer against what the changed repo really sends: a
   real message or response captured from the sender's tests is fed to the consumer's tests.
   For protos run `buf breaking`; for task routes `python3 tools/check_routing.py`.
2. **Whole feature (level 4).** Run each level-4 case that can run in containers. Write the
   rest as `manual` with exact steps, expected results and what to check in the database and
   the logs.
3. **Regression (level 5).** Every repo's full suite has already run in mode `repo`; confirm
   with `./e5 qa status <id>`. Name the environment-suite feature files that cover the
   changed capability, for the person who runs them.
4. Write the result in `qa.md`:

   ```
   ---
   stage: qa
   status: in-progress
   round: 1
   ---
   ```

   then: a table per level (case, result, evidence), the coverage tables with results, the
   defects with their rounds, and **what was not run and why**.
5. **New scenarios go to the suite repository.** They are committed in `qa/suite` on the
   branch `cs/<id>` (local commits). Open the pull request against `subsystem-automation`
   only when the user asks.

## The defect loop

For each failing case:

1. **Classify:** feature defect, wrong test, environment, old failure, or design flaw
   (`knowledge/quality/test-strategy.md`). Check the classification before writing it: read
   the failing assertion, the approved design line the case came from, and the code at the
   failure.
2. **Write the defect in `qa.md`:** `ID, Summary, Severity, Status, BlocksScenario, Steps,
   Expected, Actual`, the evidence, the likely cause with `file:line`, and the proposed
   change with the files it touches.
3. **Ask**, header "Defect", question **"<ID>: <summary>. Apply the proposed fix?"**, after
   writing the defect in your message. Options: **"Yes - apply this fix"**, **"Fix it
   differently"** (typed under Other), **"Accept as known - do not fix"**, and for a design
   flaw **"Go back to the functional story"** or **"Go back to the HLD"**.
4. **On yes:** the fix is made in the repo's worktree by the developer subagent for that
   repo (the plan stays approved; add the fix as a task in `plan.md`). Then rerun the failed
   case and every level the fix can affect: a fix in a repo reruns mode `repo` for it and
   everything above. Increase `round:`.
5. **A wrong test** is fixed in the test. Never change the product to satisfy a test that
   does not match the approved design.
6. **A design flaw** stops the loop. A flaw in the functional story or UX returns to that
   gate, and mode `design` runs again for the changed part. A flaw in the HLD returns to the
   HLD gate and changes no functional case.
7. **Three rounds on the same defect:** stop, and tell the user what was tried.

## Accepting the result

When no case is `failed` and every `manual` and `not run` case has its reason, show the
summary: counts per level, defects found and fixed, what was not run. Then ask, header "QA",
question **"Do you accept this QA result?"**. Options: **"Yes - QA passed"**, **"Run
something more"** (typed under Other), **"Not accepted"**.

Only on the first option, set `status: passed` in `qa.md` and run `./e5 qa check <id>`. It
must exit 0. The push gate reads that file: until it says `passed`, `git push` and
`gh pr create` from the change set's worktrees are blocked.
