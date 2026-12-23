---
name: e5-feature
description: THE entry point for any change to the E5 platform. Use whenever the user describes something they want the platform to do, stop doing, or do differently - "I want X to happen when Y", "can we add", "customers need" - even if they never say the word feature. Orchestrates the whole gated workflow and invokes the internal e5 skills itself. Use BEFORE opening any repository.
---

# E5 platform feature workflow

The platform overview (`knowledge/00-overview.md`) is already in context from session start.
If it is not, call `kb_overview` first.

Work the stages in order. Each gate needs an explicit yes from the user. Artifacts go in
`.e5/changesets/<id>/`.

## Every run does every stage, in front of the user

What you already know, from an earlier conversation, a memory, another session, or files
left in a change set, is **knowledge, not progress**. Use it to ask better questions and
to read faster. It never lets you skip a stage, skip a question, or treat something as
answered or approved.

- **A stage is done only when its file in this change set says so.** Each gate file starts
  with frontmatter `approved: false` and is set to `approved: true` only on the user's yes
  at that gate, in this run: `functional-story.md`, `design.md`, `blast-radius.md`,
  `plan.md` (and `status: passed` in `qa.md`). `questions.md` is done when every blocking
  functional question has an answer with who gave it and the date.
- **Nothing remembered counts as an answer.** An answer you recall, or find in another
  change set, is offered to the user as a suggestion on that question; they confirm or
  change it. Do not fill it in.
- **Show the work of every stage.** Even when you already know the result, write the stage's
  output in your message and its file, and ask its gate. Never say a stage was "already
  covered".

**Starting.** Run `./e5 workspace status`. If a change set exists whose intent matches this
request, do not continue it silently. Ask with `AskUserQuestion`, header "Change set",
question **"A change set for this already exists (<id>, last stage approved: <stage>).
Start a new one or resume it?"**. Options: **"Start a new one"** (a new id; the old one is
left untouched and may be read as knowledge) and **"Resume <id>"**.

**Resuming.** Show the user a table of every stage with its file and whether it is
approved (`./e5 workspace status <id>` gives the flags). Continue at the earliest stage that
is not approved, and do that stage in full: a file that exists without `approved: true` is
a draft to be redone or confirmed with the user, not a finished stage. Never rename, move
or overwrite another run's files; write your own.

**Never guess.** Every claim about the platform must come from a document you read
(`kb_read`) or an extracted fact (`kb_component`, `kb_flow`, `kb_contract`,
`kb_dependencies`, `kb_trace`), and you cite it. If nothing says it, say it is unknown and ask.

## How to talk to the user

**Every question is asked with the `AskUserQuestion` tool**: the user picks an option, and
can always type their own answer under "Other". **One question per call, then wait for the
answer.** Never put questions in plain text, never ask several at once, and never answer
your own question. Every question about the capability goes into `questions.md` (Stage 2);
nothing is settled by assumption that a user would feel. The dialog may be all the user sees, so make each question stand on
its own.

**Show it in the terminal, then name the file.** The user reads the terminal, not the
change-set folder. Before every gate question, put the thing being approved **in your
message, in full**: the UX per case, the HLD, the repo list, the per-repo LLD. A summary or
"design.md is written" is not enough to approve on. Whenever you write or update a file,
give its **absolute path** on a line of its own (`./e5 workspace status <id>` prints the
change-set folder). Only the long lists stay in the file alone (the test case table, the
code-read list, the full question list): for those give the counts and the path.

## Stage 0: intake (exactly two questions, one at a time)

1. `AskUserQuestion`, header "Inputs", question **"Do you have a Confluence doc or meeting
   recordings for this?"**, options:
   - **"Confluence doc"**: description "Type the link or page title under Other"
   - **"Meeting recordings"**: description "Under Other, one per line: `product: <path>`,
     `technical: <path>`, `workshop: <path>`. Leave out any you don't have. A path is a
     Meet recording (.mp4) or a folder already processed."
   - **"Both"**: description "Type the doc link, then the recordings, under Other"
   - **"Neither"**: description "Go on without them"

   If they give a link or title, fetch it with the Atlassian MCP (`getConfluencePage`, or
   search Confluence by title). Do not summarise it back yet.

   For each recording, the folder is `.e5/changesets/<id>/meetings/<kind>/` (kind is
   `product`, `technical` or `workshop`):
   - **A folder that already has `brief.md`:** copy it there as is.
   - **A video:** say it takes about twice the call's length on a laptop CPU, then run in
     the background: `python3 tools/meeting_video.py extract <video> <folder>`, then
     `python3 tools/meeting_transcript.py transcribe <folder>/audio.ogg <folder>/transcript.jsonl`
     (resumable: run it again if it is stopped), then
     `python3 tools/meeting_transcript.py text <folder>/transcript.jsonl > <folder>/transcript.md`.
     Then hand `templates/meeting-brief-prompt.md` (fill `{kind}`, and `{screens}` from
     `index.json` times and labels) and `transcript.md` to a subagent that writes
     `brief.md`. The transcript never enters this context, only the brief.
2. `AskUserQuestion`, header "Request", question **"Describe what you want me to do."**
   This is asked every time, even when a doc was given.
   - If the command was started with text, offer it as the first option:
     **"As I typed it"**, with the text quoted in the description. Add a second option,
     **"I'll describe it differently"**, telling them to type under Other.
   - With no text, offer **"I'll type it"** and **"Use the Confluence doc as the
     description"** (the second only if a doc was given), or **"Use the meetings as the
     description"** (only if recordings were given). The user types under Other.

   The command's text is context; the answer to this question is the description.

Do not ask anything else in Stage 0.

## Stage 1: read (silent, no message to the user)

Use the overview's **"Features that span areas"** table to decide which areas the change
touches; a feature often touches several. When the request names no component or identifier,
call `kb_search("<the request in its own words>")` first: it returns the likeliest components
and the methods and files to start from. A search hit is a pointer, never evidence.

Every graph answer is cut to a budget: `next_page` continues it, and `gaps` lists what the
answer does not cover. Read each gap in the code or name it under Assumptions; never ignore one.

Then read **only** those areas, top-down:

1. `kb_read("<system>/README.md")`, then the area README: pick the components.
2. `kb_read` the component documents those READMEs link to.
3. `kb_component(name)` for each candidate: role, documents, extracted entry points, RPCs,
   outbound calls, tables, task routes and dependencies.
4. `kb_flow(task)` for any task path the change rides on. Use `kb_contract(identifier)` for
   any RPC, message, table or event the story names, and `kb_dependencies` for any library.
5. `kb_trace("<Class#method>")` for a handler the change goes through: the method-level
   path to every RPC and send it makes, with file:line.
6. `kb_freshness` before describing anything as current behaviour.
7. **Read the code.** The knowledge pages and facts tell you *where* to look; the code tells
   you what is true. For every component the change touches, open in
   `platform/<system>/<area>/<repo>` (checked out at the indexed release):
   - the user-facing surface: the GraphQL schema, proto messages, REST routes, SDK config
     classes or function-block contract, whichever the UX is about: every input field,
     output field, error and config key with its default
   - the handler for each entry point (the file:line from `kb_trace` or `kb_component`),
     and what it calls, as far as the behaviour the change alters
   - the validation and error paths of those handlers

   Use `./e5 checkouts path <repo>` for the folder. Read only those files, not whole repos.

**If you have no code to read, stop.** If `platform/` is missing, a repo you need is
missing, or `./e5 checkouts status` reports it `dirty` or `behind`, or if `kb_trace`
says there is no call graph, tell the user to run `/e5-sync` and stop here. Do not design
from the knowledge pages alone: a code reference inside a page is a summary, not evidence.

**If the code is already in context**, do not read it again. It counts as read when all of
these hold:
- you read it in this session with the Read tool (or grep), from `platform/`, not from a
  change-set worktree, another branch or a page that quotes it
- the actual lines are still in context, not only a summary of them (after a compaction
  only the summary is left, so read it again)
- `/e5-sync` has not run since, and the checkout is still `ok`

Code that fails any of these is read again before you cite it. Read only the files you do
not already have.

8. **Meetings, if given.** Read each `meetings/<kind>/brief.md`, and nothing else from
   the folder by default. Every bullet carries its `[mm:ss]`.
   - When a bullet is unclear, or the design depends on its exact wording, read only those
     lines of `transcript.md`.
   - When a bullet has `[screen mm:ss]` and you need what was on screen, run
     `python3 tools/meeting_video.py frames <folder> <mm:ss>` and Read the image it names
     (about 800 tokens each). Do not open screens for points the speech already makes.
   - Precedence: the code says what is true today. For what is wanted, the later meeting
     beats the earlier one (workshop > technical > product), and a meeting beats the
     Confluence doc. List every conflict under Assumptions with both sources.
   - An `unclear:` bullet is never a fact; it goes under Assumptions. Cite a meeting as
     `(technical 47:50)`.

Record every file you read, with the line ranges, under **Code read** in `design.md`. On a
resume, that list tells you what was read before; check it against the rules above, since
the lines themselves may no longer be in context.

Do not message the user during this stage; go straight to Stage 2 (questions).

## Stage 2: questions (no gate; nothing is designed yet)

The platform is a techno-functional product. Its UX is not decided by the developer alone,
so the questions come **before** any design. Do not draft the UX or the HLD in this stage.

1. From the story and what you read in Stage 1, list every question that must be answered
   before the capability can be described. Use `knowledge/platform-thinking/principles.md`,
   `capability-design-checklist.md`, `consumers-and-responsibilities.md` and
   `knowledge/constitution/philosophy.md` (`kb_read`): each rule and each platform constraint
   you found in the code is a prompt for a question.
2. **QA is not asked here.** A bare story is too thin to test: every case comes back as
   "the story does not say" and floods the list. QA reads the drafted functional story +
   UX in Stage 3, before its gate, and raises its questions there.
3. Write **all** questions into one file, `questions.md`, in two sections:
   - **Functional:** what the capability does for its users, who may use it, a limit a user
     feels, what counts as a business outcome, what a user is told
   - **Technical:** a fact about the platform, a constraint, or a choice in how it is built

   Sort by kind, not by who should answer: the team decides who answers what. Each question
   has: the question in the user's terms, why it is a question (the story line, `philosophy
   <n>`, `principle <n>`, or the constraint with its `file:line`), the options, your
   recommendation, and an empty **Answer** column (answer, who, date). Put the questions that
   block the story first in each section.
4. Tell the user how many questions each section has and the absolute path of
   `questions.md`. Then ask with
   `AskUserQuestion`, header "Questions", question **"How do you want to answer the
   questions in questions.md?"**. Options: **"I answered them in the file"**, **"Ask me one
   by one here"**, **"Not yet - the team is answering"** (stop here; resume when asked).
   - One by one: one `AskUserQuestion` per question, functional first, each with the option
     **"Leave open for the team"**. Write each answer into the file.
   - Never fill an Answer yourself, and never treat your recommendation as an answer. A
     technical question you can settle by reading code is not a question: read the code and
     record the finding with its `file:line` under "Found in the code".
5. A functional question left open blocks Stage 3. A technical question left open is
   carried into Stage 4 as an assumption.

## Stage 3: functional story + UX (gate, approved by the team)

Write `functional-story.md`. It is the story with every answer worked in, readable by a
product owner with no knowledge of the code:

- **Story:** the user's request, in their words.
- **Who uses it and what each is trying to get done.**
- **What the capability does**, case by case, in the users' terms, with every answer from
  `questions.md` applied and marked with its question number.
- **UX**, per case: what the user provides, what they get back, the errors, the limits, the
  defaults. Show the current UX first, from the code you read (`platform/...:line`). Follow
  `knowledge/constitution/philosophy.md` rule 5.
- **Platform thinking:** the filled-in table from `capability-design-checklist.md`. A line
  that fails means the UX changes. A line you cannot settle becomes a new question in
  `questions.md`; it is not decided here.
- **Not in this version**, and **Assumptions** (each with its source or marked "assumed").
- **Approvals:** a table with a row for product, development and QA: name, date, decision.

No service names, tables, classes or mechanisms in this file, except in the "current UX"
citations.

**Test cases, before the gate.** Show the drafted UX in your message first (in full, per
case), so the user sees what QA is about to read. Then invoke **`e5-qa`** in mode `design`.
It works **only** from `functional-story.md` (the story and the UX). It is not given the HLD, the code or any
technical note, and no HLD exists yet. It returns the case list and the gaps it found: a case
the functional story gives no expected result for. Only those are QA's questions. Add them
to `questions.md` under a heading "Raised by QA on the functional story" and get them answered as in Stage 2; update the
functional story; let QA complete the cases. Repeat until no functional question is open.

Then ask with `AskUserQuestion`, header "Functional story", question **"Does the team
approve this functional story, UX and test case list?"**. First write in your message:
the capability in 3-5 lines; **the UX in full, per case** (what the user provides, what they
get back, the errors, the limits, the defaults), exactly as in the file; the case count per
level and "Not covered"; who still has to approve; and the absolute paths of
`functional-story.md` and `test-cases.md`. Options carry only `label` and `description`;
never set `preview`. Options:
- **"Yes - approved by the team"**: fill the Approvals table from what the user says
- **"Change the story or UX"**: they type what to change under Other; run `e5-qa` mode
  `design` again for the changed part and ask again
- **"Waiting for an approver"**: stop; resume when asked

Move on **only** on an explicit yes (the first option).

## Stage 4: HLD and the remaining UX (gate)

Now design. Write `design.md`:

- **Today:** how it works now, each line citing the code you read (`platform/...:line`). A
  line you can only source from a knowledge page goes under Assumptions, marked "from
  <page>, not checked in code".
- **Code read:** the files and line ranges from Stage 1 step 7.
- **HLD:** which system and service does what, and **why that one and not the others**,
  citing `knowledge/constitution/ownership.md`. Say whether a new service is needed (usually
  not: find the protocol role). High level only, no code.
- **Remaining UX:** anything a user will see that the functional story did not cover and
  the design brings with it: a new setting, an operator's step, a deployment value, a
  behaviour under load or with several instances. Before drafting, read
  `knowledge/platform-thinking/current-conventions.md`.
- **Technical questions** still open from `questions.md`, each with the option taken and why.
- **Technical cases:** the cases the design itself raises (each arrow between services and
  each dependency: slow, down, answers twice; several instances; roll-back). These are the
  developer's, written here and implemented in the LLD. They are **not** given to the QA
  case-design agent and never change a functional case.

**The functional story leads.** If the HLD cannot deliver a line of the approved functional
story or UX, do not bend the UX quietly: stop, show the conflict, and return to Stage 3. If
the remaining UX adds something a user will feel, it goes back to `functional-story.md` and
through `e5-qa` mode `design` for that part before this gate.

Then ask with `AskUserQuestion`, header "HLD", question **"Do you agree with this HLD and
the remaining UX?"**, after writing in your message **the HLD in full** (the table of which service does what
and why that one, and the flow), the remaining UX in full, the assumptions, and the
absolute path of `design.md`.
Options: **"Yes - approve and move to blast radius"**, **"Change the HLD"**, **"Change the
remaining UX"**, **"Change an assumption"** (typed under Other). Move on **only** on an explicit yes (the first option).

## Stage 5: blast radius (gate)

List every repo that changes and every consumer that must be checked. Build the list by
**following the extracted graph, not by guessing**:
- the outbound calls and task routes in `kb_component`
- for a changed RPC: its server and **every caller** (`kb_contract` -> `served_by`,
  `called_by`, with file:line). `declared` alone is not enough: repos copy protos
- for a changed message or enum: every declarer (`kb_contract` -> `declared`)
- for a changed library: **every consumer, platform and customer repos**, with its pin and
  whether it is behind (`kb_dependencies` -> `used_by`, `inherited_by`); each consumer must
  bump and rebuild
- every hop of the affected flow (`kb_flow`)
- inside each changed handler or method: every caller (`kb_impact(name)`)
  and everything it reaches (`kb_trace(name)`), across the files of that repo
- for a table: deployment-mgmt plus every reader of that table

For each repo give the reason and its evidence. Give the merge order: the contract owner
first (deployment-mgmt schema and protos), then stub regeneration, then consumers. Name the
deployment impact.

Anything the graph does not cover (for example, a step `kb_trace` marks `unresolved_calls`, or a csharp or yaml repo with no call graph),
mark as **unverified** and say what would confirm it. Write `blast-radius.md`. Then ask with `AskUserQuestion`,
header "Blast radius", question **"Do you agree with this blast radius?"**. Write the repo list
and merge order in your message before asking. Options carry only `label` and `description`; never set `preview` (the client rejects it). Options: **"Yes - approve and move to LLD"**
and **"Change something"** (typed under Other). Move on only on the approve option.

## Stage 6: LLD (gate)

Per repo: the classes and methods, proto, schema and migrations, and tests. The tests are
the cases in `test-cases.md` and the technical cases in `design.md`: for each repo, list the
case IDs it implements and at which level, and say where a case has no existing test to extend. Name each
method that changes from `kb_trace` and read it in `platform/<system>/<repo>` (the indexed
release) before writing its change. Use the team's
PIP template: `Status` / `Motivation` / `Interfaces Changes` / `Proposed Changes` /
`Compatibility, Deprecation, and Migration Plan` / `Rejected Alternatives`.

Write `lld.md` and `plan.md` (the per-repo task DAG) with `approved: false` in the
frontmatter. The PreToolUse hook blocks every edit until it is `true`. Then ask with `AskUserQuestion`,
header "LLD", question **"Do you approve this LLD?"**, after writing the per-repo summary in
your message. Options carry only `label` and `description`; never set `preview` (the client rejects it). Options: **"Yes - approve and start coding"** and **"Change something"**.
Only on the approve option, set `approved: true`.

## Stage 7: code

Invoke the internal **`e5-implement`** skill: one worktree per repo from the bare mirrors,
TDD, and merge order. A repo is finished only when **`e5-qa`** mode `repo` has passed for it
(its own suite against the baseline, then the repo in a container).

## Stage 8: QA (gate)

When every repo is finished, invoke **`e5-qa`** mode `feature`: the changed repos together,
the whole feature, regression, and the defect loop. A defect returns to the code stage only after
the user approves the proposed fix; a flaw in the functional story or UX returns to Stage 3,
a flaw in the HLD to Stage 4. The stage ends when the
user accepts the QA result and `./e5 qa check <id>` exits 0.

## Stage 9: verify and ship

- `./e5 qa check <id>` exits 0. Pushing from the change set's worktrees is blocked until it does

- `python3 tools/check_routing.py` if a task type changed
- `python3 tools/scan.py <worktree>` per changed repo: secrets, Dockerfile, Kubernetes and the
  known-issue rules. Report each scanner's result, including any that was "NOT RUN"
- `buf breaking` for protos
- `atlas migrate lint` for migrations
- coordinated PRs, in merge order

## Stage 10: was the knowledge base right?

If anything you read turned out wrong, invoke the internal **`e5-correct`** skill before you
finish.

## Rules that are not negotiable

- **Never infer rationale.** If no document gives the reason, write `rationale: unexplained`.
- **`release/vX.Y.Z` is the latest code; `main` is not.**
- **Kafka topic values are deploy-time configuration.** Never state one as a fact.
- **`knowledge/in-flight/` is not released behaviour.** Use it only as design input, and say so.
