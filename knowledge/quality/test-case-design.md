---
type: quality
name: Deriving test cases from the story and the functional story
provenance: owner statements (session 2026-12-21); platform-thinking/principles.md; constitution/philosophy.md
status: DRAFT, awaiting owner review
verified: 2026-12-21
---

# Test case design

## The source rule

QA's cases are derived from **functional information only**: the user's **story**, and the
**functional story + UX** (`functional-story.md`: the story with the team's answers worked
in, and what each user provides, gets back and is told). They are written before any design
or code exists, by an agent that is never given the HLD, a technical note or the
implementation. A case list built from the design tests the designer's idea of the feature;
one built from the code covers what was written and misses what should have been.

The cases a design raises (an arrow between two services, a dependency that is slow or
down, several instances, a roll-back) are **technical cases**. They belong to the developer,
are written in `design.md` after the functional story is approved, and are implemented
through the LLD. They add to the test effort; they never change a functional case.

The aim is every case a user of the capability can raise, not only the cases the change's
own code handles. That includes behaviour the change does not touch but the user will meet
on the same surface.

**What may be read.** The knowledge pages that describe how the platform behaves today
(component, flow and contract pages) may be read, to learn the states, the neighbours and
the existing behaviour the change sits in. The HLD, the LLD and the code of the change may not. A weakness that
exists today and defeats the story (for example a limit that is kept per pod) is raised as a
gap marked **inherited**: the user decides whether the change must deal with it.

## Keeping the cases independent

Three things keep a case list from only confirming what was built:

1. **It is written before the design and the code.** The team approves the functional
   story, the UX and the case list together. The HLD is drafted after that, and coding after
   the HLD. There is no design or implementation to be influenced by.
2. **It reads only functional information.** The case-design agent starts when the
   functional story and UX are drafted, and is handed only those. A bare story is too thin
   to test, so it is not asked before that. It asks the team nothing: the gaps it finds
   are kept in the case list and reported when the cases are run. It is never handed the HLD.
3. **Some cases are held back, and a new reader looks again.** The developer agent receives
   only the level 1 cases for its repo. The level 2 to 5 cases stay with QA. When the code is
   finished, an agent that has seen neither the design discussion nor the code uses the
   feature as each user would, tries to break it, and adds what it finds (`Source:
   exploratory`).

## Work through eight directions

Ask every question below of each line of the story and each UX case. Each answer is one or more
test cases, or a question for the team.

| # | Direction | Ask | Typical cases |
|---|---|---|---|
| 1 | **Each user** | Who uses this (`context/company-and-teams.md`, `platform-thinking/consumers-and-responsibilities.md`)? What is each one trying to get done, in their words? | one group of cases per consumer; the same action as the workflow team, the app team, support, a partner |
| 2 | **Each input** | For every field and config the user provides: valid, each limit, just past each limit, empty, missing, wrong type, too large, unknown value | boundaries and invalid input; the default when nothing is given |
| 3 | **Each state** | What states can the target be in when the request arrives (from the pages that describe today's behaviour)? | the same request against a target that is running, paused, finished, failed, never existed, already in the requested state |
| 4 | **When the platform lets the user down** | What does the user see, and what state is left behind, when the platform is slow, unavailable, answers late, or answers twice? Ask it in the user's terms; which component failed is not the question | failure, timeout and recovery as the user meets them |
| 5 | **Order and repetition** | Sent twice? By two users at once? Out of order? Again after a failure? | repeat, concurrency, ordering, retry |
| 6 | **Who may not** | A team without the right, another tenant, an expired or missing credential | access cases; the error must not reveal what exists |
| 7 | **Existing users** | Does every request, config and message shape that worked before still work unchanged? Who consumes it (`kb_contract`, `kb_dependencies`)? | compatibility cases, one per existing consumer of a changed contract |
| 8 | **Platform rules** | Does the behaviour hold each principle and each philosophy rule? | the principles table below |

"All possible cases" is never literally complete. Show what was covered and what was not, so
the gap is chosen by the user and not hidden.

**When to stop splitting.** One case per distinct expected result. Five invalid values that
are all refused the same way are one case with five data rows, not five cases.

## The principles table

Platform tests follow the same standards as platform design. Read
`platform-thinking/principles.md`, `platform-thinking/capability-design-checklist.md` and
`constitution/philosophy.md` before writing cases, and fill this table in `test-cases.md`.
Every row names the cases that test it, or says why it does not apply.

| Rule | A test for it looks like |
|---|---|
| Principle 1. Design against misuse | the largest value, zero, a thousand calls, the wrong team: the platform refuses, and one call cannot damage another consumer |
| Principle 2. Responsibility with the side that has the knowledge | the consumer can set what only they know, and is never asked for a technology detail |
| Principle 3. A capability, not a shortcut | the capability works for a second, different use of it, not only the request that prompted it |
| Principle 4. Define how it is used | every documented input, output, default, error and limit is exercised and matches the UX |
| Principle 5. The right way is the easy way | it works with no optional setting given; the default is the safe one |
| Principle 6. Be consistent | names, shapes and error style match the neighbouring capabilities (`platform-thinking/current-conventions.md`) |
| Principle 7. Fail early, with an error the consumer can act on | invalid input is refused at the entry point, in the consumer's terms, and says what to change |
| Principle 8. Safe to repeat | the same request twice; a retry after a timeout |
| Principle 9. Do not break existing consumers | the old request and the old message still work |
| Principle 10. Every capability can be observed | the consumer can see state, progress and the failure reason without asking the platform team |
| Principle 11. Hide the mechanics | no topic, table, class, queue or stack trace appears in a response or an error |
| Philosophy 1. Event-driven, over Kafka | a subsystem-to-subsystem effect is checked on the topic, not by a direct call |
| Philosophy 2. Transport task protocol v2 | a task message is checked against the published contract (`contracts/transport-task-protocol-v2.md`), not against the sender's code |
| Philosophy 3. AKST is not preemptive; most tasks are non-idempotent | a duplicate delivery does not run the task twice, or the case records that it does; a deadline is respected, not enforced |
| Philosophy 4. Roles come from the protocol | the work is done by the role that owns it; no new channel was added for it |
| Philosophy 6. No shortcuts | no special value with a hidden meaning, no back door that skips the checks the front door applies |

Philosophy 5 (UX first) is this page; philosophy 7 is principle 11.

## UX gaps

A direction often produces a question the design does not answer: the UX says what a
successful request returns, and says nothing about a target already in that state. That is a
**UX gap**. Do not invent the expected result and do not write a test that guesses it.

Report each gap as:

- **the case** that exposed it, in the user's terms
- **what the design says**, quoted, and what it leaves open
- **why it matters**, by the principle it touches
- **blocks the story:** yes if the user's goal is not met until this is decided, otherwise no.
  List the blocking ones first
- **kind:** `functional` (what the capability does for its users, who may use it, a limit a
  user feels, what counts as a business outcome, what a user is told) or `technical` (a
  fact about the platform, a constraint, or a choice in how it is built). Sort by kind, not
  by who should answer; the team decides who answers what
- **the options**, with a recommendation

**Gap or flaw.** A **gap** is a question the design does not answer. A **flaw** is a design
that answers wrongly: two statements that cannot both hold, a statement that defeats the
story, or a statement that breaks a principle outright. A missing bound is a gap; "the limit
is per client" next to "the bucket is kept per pod" is a flaw.

Other findings that are reported as gaps:

- **An actor that is not in `platform-thinking/consumers-and-responsibilities.md`** (for
  example "an administrator"): who they are and what they may do is an open question.
- **Something the UX should state and does not.** "No limit is stated" is the finding; show
  it in the UX coverage table as a row with the gap ID, not as an empty row.
- **A process question** (who approves, who is told): record it as a gap with
  `Level: process`. It is decided by the owner and is not a test.

**A functional question is never answered by a default.** The platform is a
techno-functional product: its UX is not decided by the developer alone. Every question,
functional and technical, goes into one file, `questions.md`, with the rule or constraint
that makes it a question, the options and a recommendation, and is answered by the team.
The functional story is not written while a blocking functional question is open, and not
approved while any functional question is open.

That rule is about the questions of the questions stage. A gap QA finds while writing cases
is not a question to the team: it stays in the case list and is reported when the cases run.

**The order.** (1) The team answers the functional and technical questions in
`questions.md`; QA takes no part and adds no questions. (2) The functional story and UX are
drafted from the story and the answers. (3) The case list is derived from the functional
story, with `GAP-n` wherever it gives no expected result; the gaps are listed under "Gaps
found" in `test-cases.md` and are not put to the team. (4) After development the cases are
run; a gap or a flaw is reported then, with what was seen and what needs to change.

## The shape of a case

Use the QA team's columns so their engineers and the harness read one format:

`TestCaseID, Component, Scenario, Preconditions, TestData, MockScenario, TestSteps, ExpectedResult, TestType, Priority`

Add three columns:

- **Source:** the line of the story or the functional story the case comes from, or `principle <n>` /
  `philosophy <n>` for a case that exists because of a rule, or `exploratory`. A case with
  no source is removed.
- **Level:** 1 to 5 from [test-strategy](test-strategy.md): the lowest level at which the
  result **as the user sees it** can be proven. The arithmetic of a rate limit is level 1;
  "the caller receives the refusal" is level 2. A level with no case says "none" and why
  (a single-service change has no level 3 link); do not invent a case to fill it.
- **Automation:** `automated`, or `manual` with the reason (needs an environment, needs S3).

Fixed values, so every list reads the same:

- **TestCaseID:** `TC-<short change-set name>-<nnn>`.
- **Priority:** `P1` the story fails without it; `P2` a user meets it in normal use; `P3` rare.
- **TestType:** `functional`, `validation`, `access`, `failure`, `concurrency`,
  `compatibility`, `observability`, `misuse`.

Write the scenario in the user's terms ("a partner submits the same request twice"), not in
the code's ("`SubmissionService.submit` is called twice").

## Coverage tables in `test-cases.md`

1. **UX coverage:** every UX case and every stated error, default and limit, with its case IDs.
2. **Story coverage:** every line of the story, with the case IDs it became or the question it
   raised.
3. **The principles table** above.
4. **Not covered:** what was left out and why. The user accepts or rejects each line at the gate.

A row with no case and no reason means the list is not finished.
