# The E5 platform harness: how it works, old and new

A technical guide for the demo. It explains what the harness does and how it works inside, the tools it is built on, when to use each part, and how the redesigned harness (new, branch `redesign`) differs from the original (old, the frozen backup). Every number comes from a command you can re-run (section 11). They were measured on 2026-12-08, with the newest release branch of every platform repo indexed.

---

## 1. In one paragraph

The E5 platform is 29 repositories (Java, Python, a few C# and YAML) that talk to each other over gRPC, Kafka and a polled task queue. A change that looks like one service usually touches four. The harness is a **Claude Code plugin plus a knowledge base built from the code**. It clones every platform repo, extracts facts from the source (who serves an RPC, who sends a task, which method writes which table, what Helm deploys), and gives Claude a set of tools to ask about those facts by exact name. It also enforces a workflow: no edit to platform code before a human approves a plan.

The **old** harness did this with about nine separate fact files and hand-written pages. The **new** harness puts every fact into one connected graph, joins the repos together, searches in plain words and tells you what each answer does not cover.

| | old | new |
|---|---|---|
| held-out questions answered (154 facts, never used for tuning) | 18% | **72%** |
| cross-repo chain questions (183 facts) | 26% | **64%** |
| deployment questions (89 facts) | 2% | **58%** |
| finding the right place from plain words | no tool | **92%** |

---

## 2. What it does for a developer (functional view)

### The problem it solves

- **Nobody holds the whole platform in their head.** Task names are set at run time, Kafka topic names differ in every service and are injected at deploy time, and a GraphQL mutation in `interface` ends as a database write in `deployment-mgmt` three hops later.
- **An AI agent left alone explores.** Opening five repos costs 100k+ tokens and still misses the hop that goes through Kafka.
- **Documentation drifts.** A page that says "93 RPCs" is wrong the day someone adds one (the code had 140).

### What a developer gets

| Need | What the harness gives |
|---|---|
| "Where does this live?" | `kb_search`: the likeliest components, methods and files, from a request in plain words |
| "What does this service expose and call?" | `kb_component`: every RPC, entry point, Kafka topic key, task, config key and deploy unit (tables come through `kb_impact` and `kb_contract`) |
| "What happens after this method?" | `kb_trace`: across repos via RPC, Kafka, task queue and libraries, down to tables |
| "Who breaks if I change this?" | `kb_impact`: everything that reaches a method, RPC or table |
| "How does task X flow end to end?" | `kb_flow`: sender → task type → handler, with file:line and what triggers each send |
| "Who declares, serves and calls this RPC?" | `kb_contract` |
| "Is this knowledge current?" | `kb_freshness`: indexed commit vs pinned vs newest release vs what QA runs |
| "Build a feature safely" | `/e5-feature`: UX → design → blast radius → plan, each gated by a human yes, then code |
| "Fix a bug safely" | `/e5-bugfix`: root cause → blast radius → low-level design, gated, then code |
| "Review a component" | `e5-audit` (new): read-only findings list, with what was not read |

### The five commands (same in both)

| Command | When to use it |
|---|---|
| `/e5-init` | once per machine, and whenever something fails: checks credentials and tools, changes nothing |
| `/e5-sync` | when the platform moved (a new release, a merge you need): fetch, check out, extract, rebuild, run the gates |
| `/e5-feature` | any new behaviour on the platform |
| `/e5-bugfix` | any defect on the platform |
| `/e5-update-knowledge-base` | a new service or feature to onboard, or the harness told you something wrong |

---

## 3. Architecture (both versions share the outer shape)

```
 GitHub (element5inc)          JFrog (private libraries)
        │  your own token              │
        ▼                              ▼
 [1 Sources]  registry.yaml ── bare mirrors ~/.e5/cache/<repo>.git ── checkouts platform/<system>/<repo>
        ▼
 [2 Extract]  read the source tree at the indexed release → facts
        ▼
 [3 Link]     (new only) join facts across repos: RPC, Kafka channel, task type, library
        ▼
 [4 Store]    old: graph/*.jsonl (9 files)      new: graph/platform.db (one SQLite graph)
        ▼
 [5 Knowledge] knowledge/*.md authored pages: purpose, ownership, pitfalls, flows
        ▼
 [6 Query]    MCP server (tools/mcp_server.py) → kb_* tools inside Claude Code
        ▼
 [7 Workflow] plugin: hooks, skills, commands; edit gate; changesets and worktrees
        ▼
 [8 Quality]  gates (./e5 check), semgrep rules, evals (./evals/run.py)
```

**No platform source code and no credential is ever stored in the harness repo.** Each person's `/e5-sync` clones with their own token, read from `~/.e5/credentials.md`, which is never printed or committed. `platform/` is git-ignored.

---

## 4. The old harness (v1) in detail

Folder: `platform-whole-context/e5-harness-v1-backup-2026-12-06/` (commit `91db6fd` plus the uncommitted work of that day). It is frozen and must not be edited, because it is the baseline for the comparison.

### 4.1 Sync: a chain of scripts

`./e5 sync all` ran these steps in order. **The first one that failed stopped everything after it**, except three that were marked advisory.

| # | Step | Script | Writes |
|---|---|---|---|
| 1 | fetch bare mirrors | `tools/mirror.py sync` | `~/.e5/cache/*.git` |
| 2 | check out each repo at its release | `tools/checkouts.py sync` | `platform/<system>/<repo>` |
| 3 | compile JVM repos (on by default) | `tools/build_step.py` | bytecode, `~/.e5/scip` |
| 4 | declared facts: proto, GraphQL, SQL, YAML | `tools/sync.py run` → `extract/` | `graph/facts.jsonl` |
| 5 | entry points and calls | `tools/codegraph.py` | `graph/code-facts.jsonl` |
| 6 | task routes | `tools/async_graph.py` | `graph/async-facts.jsonl` |
| 7 | who serves and calls each RPC | `tools/rpc_graph.py` | `graph/rpc-facts.jsonl` |
| 8 | which task each GraphQL operation sends | `tools/gql_tasks.py` | `graph/gql-task-facts.jsonl` |
| 9 | method-level call graph | `tools/call_graph.py` (tree-sitter, pyright) | `graph/call-facts.jsonl` |
| 10 | build dependencies | `tools/build_graph.py` | `graph/build-facts.jsonl` |
| 11 | consumer repos | `tools/consumers.py` | `graph/consumer-build-facts.jsonl` |
| 12 | newest library releases | `tools/lib_versions.py` (JFrog) | `graph/library-versions.json` |
| 13 | generated READMEs | `tools/gen_system_readmes.py` | `knowledge/**/README.md`, `dependencies.md` |
| 14 | gates | `./e5 check` | report |

### 4.2 Storage

There were nine JSONL/JSON fact files in about five different shapes. Each tool read the files it needed and joined them in Python. **Nothing joined an RPC caller to the server method in another repo, a Kafka send to its listener, or a method to a table.**

### 4.3 Query: 8 tools, exact names only

`tools/kb_nav.py` and `tools/kb_core.py`, served by `tools/mcp_server.py`:

`kb_overview`, `kb_read`, `kb_component`, `kb_dependencies`, `kb_flow`, `kb_contract`, `kb_freshness`, `kb_trace`

- No search: every tool needs an exact name.
- No reverse lookup ("who reaches this?").
- `kb_trace` follows calls **inside one repo** and stops at its boundary.
- The command-line output was cut at 20,000 characters with no warning. In the demo the JSON breaks mid-string.
- No answer said what it did not cover.

### 4.4 Knowledge

- 112 Markdown pages: overview, constitution (philosophy, ownership, name collisions), one page per component, contracts, runbooks, known issues.
- Pages carried hand-typed counts and descriptions.
- Task flows were authored in `knowledge/flows/task-flows.yaml` with **bare line numbers** as evidence. A line shift anywhere above them made them "stale".

---

## 5. The new harness (v2) in detail

Folder: `platform-whole-context/e5-harness/`, branch `redesign`. It reuses the old harness's sources, mirrors, parsers, pages and plugin, and adds a graph layer, a link stage, search and new tools on top.

### 5.1 One fact model (`harness/model.py`)

Every fact is a **node** or an **edge** with the same fields:

```
node(id, kind, repo, component, commit, path, line, end_line, name, props)
edge(src, dst, kind, repo, commit, path, line, props)
```

- **Node kinds:** Component, Method, EntryPoint, Rpc, Message, Table, Channel, TopicKey, TaskType, ConfigKey, ExternalEndpoint, Library, DeployUnit, Constant, Gap
- **Edge kinds:** CALLS, SERVES, CALLS_RPC, PRODUCES, CONSUMES, SENDS_TASK, HANDLES_TASK, READS, WRITES, READS_CONFIG, CALLS_HTTP, DEPENDS_ON, DEPLOYED_AS, DECLARES, CONTAINS, ENTERS, USES, UNRESOLVED

The id is `kind:repo:qualified-name`, for example `Method:workflow-manager:com.e5.grpc.WorkflowManagerTaskHandler#processScaleAppWorkerTask`. **It does not change when code moves to another line**, so a line shift never breaks a link.

Adding a new kind of fact is one line in `model.py`. Storage and query need no change.

### 5.2 Storage (`harness/store.py`): one SQLite file

`graph/platform.db` (66 MB, built, git-ignored):

| Table | Holds |
|---|---|
| `node`, `edge` | the graph |
| `run` | one row per (repo, surface): commit, status, detail, counts. This is the commit cache and the failure record. |
| `chunk` | text for search: method bodies, page sections, file chunks |
| `fts` | SQLite FTS5 full-text index (BM25) over `chunk` |
| `vec` | optional embeddings for search by meaning |

SQLite is in the Python standard library, so there is no server to run. Recursive SQL makes traces and impact queries cheap.

Graph today (29 repos, 290 repo × surface runs, 0 failed):
- **Nodes:** 9,400 methods, 1,274 messages, 56 task types, 544 config keys, 468 entry points, 431 deploy units, 168 RPCs, 74 topic keys, 73 tables
- **Edges:** 13,364 calls, 282 RPC calls, 163 RPC servers, 151 task sends, 85 task handlers, 275 table reads, 143 table writes, 73 Kafka produces, 20 Kafka consumes, 331 config reads

### 5.3 Extraction: per repo, per surface (`harness/pipeline.py`, `extract2/`)

A **surface** is a function `(repo) → (nodes, edges)` registered with `@surface("name")`. Surfaces never write files and never import each other; the pipeline owns storage.

| Surface | File | What it extracts |
|---|---|---|
| `calls` | `extract2/code.py` | Method nodes with line ranges; CALLS edges (tree-sitter for Java, `ast` + pyright for Python) |
| `rpc` | `extract2/code.py` | SERVES (methods of the `*ImplBase` class, kept only if the proto declares them) and CALLS_RPC (stub calls); the Rpc nodes themselves are made by the link stage |
| `declared` | `extract2/code.py` | proto messages and enums, GraphQL fields, SQL migrations |
| `entry` | `extract2/code.py` | where work enters: `main`, gRPC implementation, REST route, GraphQL resolver, Kafka listener, scheduler, task poller |
| `build` | `extract2/code.py` | DEPENDS_ON (gradle, maven, pyproject) and DECLARES (the library this repo publishes) |
| `async` | `extract2/async_sites.py` | Kafka send and listen sites, through the API table in `extract2/sinks.yaml`, with the config key that names the topic |
| `tasks` | `extract2/tasks.py` | SENDS_TASK and HANDLES_TASK, with task name, task type and command, constants resolved, `dynamic` when only known at run time |
| `data` | `extract2/data.py` | READS and WRITES from repository methods to tables (Hibernate entities, native SQL; name matching, Java only) |
| `sites` | `extract2/sites.py` | entry-point annotations, constants and strings each method uses (USES), config keys read (`getenv`, `@Value`, `getProperty`) |
| `files` | `extract2/files.py` | one DeployUnit per config, deploy or build file: its keys (e.g. `replicaCount`, `resources`), env names, notable lines (Dockerfile directives, pipeline stages, `${…}` injections), and 60-line chunks for search. No structured Helm model. |

**Failure isolation:**
- Each (repo, surface) runs on its own.
- An exception is stored in `run` as `failed` with its message, and every other repo and surface is still built. In the old chain, one failure stopped the sync.

**Commit cache:** a (repo, surface) whose commit has not moved is skipped. A rebuild takes about 40 seconds. `--force` re-reads everything, which is needed after changing an extractor.

**`extract2/sinks.yaml`** lists the library APIs through which code reaches Kafka:
- Java: `KafkaTemplate.send`, `KafkaOutboundEndpoint.send`, `@KafkaListener`, `StreamsBuilder.stream`, …
- Python: `produce`, `subscribe`, …
- shell: `kafka-console-producer.sh`

Services write very different code, but they all go through about ten APIs. Supporting a new way of sending or listening is one row in this file.

### 5.4 Link: joining across repos (`harness/link.py`)

This stage only joins what the extractors produced. It never guesses by similar names.

| Join | How |
|---|---|
| RPC caller → server method | the `CALLS_RPC` target is the Rpc node; the repo that `SERVES` it gives the server method |
| Kafka producer → channel → consumer | `catalog/channels.yaml` declares which per-service config keys mean the same topic (11 channels); otherwise an identical literal topic |
| task sender → task type → handler | the same TaskType node (name, type or command) on both ends |
| call into a library → the library's method | see below |

**How a library call is followed without compiling:**
1. The library repo (task-sdk-java, state-service, platform-core) is indexed from **source** like any service.
2. In the calling repo, tree-sitter works out the receiver's type from declarations: local variable type, field type, or a static class name. A call to a type the repo doesn't own is kept as an outside call (`ext`).
3. The build file says the caller `DEPENDS_ON` `e5-task-sdk-java`, and the task-sdk-java repo `DECLARES` it. The link stage looks up a method with the same class and method name in that repo and adds a `CALLS` edge marked `via: library`.

There are 243 such edges today, for example:
- platform-core → state-service: 102
- wf-scaffolding → platform-core: 60
- platform-core → task-sdk-java: 56

What this doesn't reach:
- methods Lombok generates (`TaskInfo.setTaskType`)
- libraries whose source isn't in the registry (`com.e5.common.utils`)
- `var`, chained calls and lambdas
- the exact library version: the join goes to the newest release's source

The task and Kafka extractors still catch those sends by API name.

**Why channels are declared, not extracted:**
- One physical topic has a different name in every service: `kafka.topic.producer.task-manager` in interface, `taskManagerInboundEndPoint` in workflow-manager, `TASK_MANAGER_INBOUND_TOPIC` in workflow-ops, …
- The real values are injected at deploy time.

So the equivalence is declared once in `catalog/channels.yaml`. `gates/channels.py` fails the build when a declared key disappears from the code, or when a repo imports a Kafka library and no site was extracted.

### 5.5 Search (`harness/search.py`, `harness/semantic.py`)

Search is only for **finding where to start**. A search hit is a pointer, never evidence.

- **Word search:**
  - SQLite FTS5 with BM25 ranking over four corpora: method source, facts (entry points, RPCs, tables, config keys), non-code files in chunks, and authored page sections.
  - Identifiers are also indexed split into words (`ScaleAppWorkerService` → `scale app worker service`), so plain words meet code names.
- **Search by meaning (optional):**
  - The BAAI `bge-small-en-v1.5` embedding model (about 130 MB) runs through ONNX Runtime on the CPU. Nothing leaves the machine.
  - Vectors are stored in the same SQLite file and searched by brute force. Tens of thousands of rows need no vector-database server.
- **Fusion:** the two rankings are merged with reciprocal rank fusion (RRF).
- **Measured** on the held-out `locate` questions:
  - word search alone: 82%
  - word search plus meaning: 92%
  - overall, meaning adds 4 held-out facts in total and is level on the build-time set

  Meaning search is therefore optional: `pip install -r tools/requirements-search.txt`.

### 5.6 Query: 10 tools, paged, with `gaps` (`query/kb_nav.py`)

| Tool | New? | Answers |
|---|---|---|
| `kb_overview` | | the platform map |
| `kb_search` | **new** | plain words → components, methods, files to start from |
| `kb_read` | paged | an authored page |
| `kb_component` | graph | every inbound and outbound surface, deploy units, coverage |
| `kb_dependencies` | | libraries and versions, including customer repos (still the old data) |
| `kb_trace` | graph, cross-repo | from a method onward through RPC, Kafka, task, library, down to tables |
| `kb_impact` | **new** | reverse: everything that reaches a method, RPC or table |
| `kb_flow` | graph + authored | one task end to end, each authored hop verified against the code, plus what enters it |
| `kb_contract` | graph | an RPC, message, table, topic or config key: who declares, serves, calls, reads, writes |
| `kb_freshness` | **rebuilt** | per repo: branch, pin, checkout, graph commit, newest release, QA version; failed extractors; pages to re-read |

- **Token budget:** each page of an answer is at most 14,000 characters (about 3,500 tokens), and `next_page` continues it. Nothing is cut silently.
- **`gaps`:** every answer lists what it does not cover: unresolved calls, repos not indexed, run-time values, stale flow hops, failed surfaces. The skills tell the agent to read every gap in the code or name it as an assumption.

### 5.7 Knowledge pages: only what code cannot say

- Pages keep purpose, ownership rules, rationale and pitfalls. Counts and lists point to `kb_component`.
- Authored flow hops in `knowledge/flows/task-flows.yaml` are now checked by **the method around the line**, not the bare line number. After today's sync:
  - the old line check reported 18 stale hops, 16 of which only shifted
  - the new check (`gates/flows.py`) reported 2, and both are real code changes
- A page's frontmatter records the commit it was last read against (`prose_reviewed_at_commit`). `kb_freshness` lists every page whose repo has moved since.

### 5.8 Workflow plugin: what changed

- **Edit gate fixed** (`plugin/hooks/gate.py`):
  - The old gate returned early for every path inside the harness folder, which is where `platform/` lives. It also read a `workspace_root` registry key that no longer existed. **It never blocked anything.**
  - The new gate blocks edits under `platform/` and the change-set worktrees until `plan.md` says `approved: true`, and has a test (`tests/test_gate.py`).
- **`e5-audit` skill (new):** a read-only component audit. It builds its worklist from the graph, reads every surface, and lists what it did not read.
- **`e5-feature`:**
  - starts from `kb_search` when the request names nothing
  - must handle every `gap`
  - uses `kb_impact` for callers
  - runs `tools/scan.py` before shipping
- **`e5-bugfix`:** uses `kb_impact` for the callers of a suspect method.
- **`e5-implement` checklists:** what to check when a change touches a Dockerfile, Helm values, a migration, a proto or GraphQL schema, or a Kafka site.

---

## 6. Tools and technologies, and why each is there

| Tool | Used for | Where | Installed here? |
|---|---|---|---|
| **git bare mirrors + worktrees** | one fetch per repo; every checkout and change set is a worktree of the mirror, so no credential is written into a checkout | `tools/mirror.py`, `tools/checkouts.py`, `tools/workspace.py` | yes |
| **tree-sitter** (+ Java grammar) | parsing Java into a syntax tree: which method holds a call, the receiver's declared type, constant values | `tools/java_ast.py`, `tools/call_graph.py`, `extract2/` | yes |
| **Python `ast` + pyright** (language server) | Python functions, and resolving Python calls by type inference | `tools/call_graph.py`, `tools/lsp_client.py` | yes |
| **grpcio-tools** | parsing `.proto` through descriptor sets, following `import` so types join across repos | `extract/` | yes |
| **graphql-core** | parsing GraphQL schemas | `extract/` | yes |
| **sqlglot** (+ regex fallback, counted as a gap) | SQL migrations → tables and columns | `extract/declared/migrations.py` | yes |
| **PyYAML** | registry, catalog, Helm values, channels | everywhere | yes |
| **SQLite + FTS5** | the graph store and word search, with no server | `harness/store.py`, `harness/search.py` | stdlib |
| **ONNX Runtime + bge-small-en-v1.5** | optional search by meaning, on the CPU | `harness/semantic.py` | optional |
| **MCP Python SDK** | serving the `kb_*` tools to Claude Code over stdio, or HTTP with `--http` | `tools/mcp_server.py` | yes |
| **Claude Code plugin** (hooks, skills, commands) | SessionStart loads the platform overview (`knowledge/00-overview.md`); PreToolUse is the edit gate; PreCompact keeps the rules through a compaction | `plugin/` | yes |
| **semgrep** | re-checks the **known issues**. Each rule in `rules/` encodes one claim a knowledge card makes ("event-store swallows gRPC errors here"). `./e5 patterns` gives a verdict per rule (see below). | `rules/*.yaml`, `tools/patterns.py` | yes (`pipx install semgrep`; **not** `pip`, which breaks the pinned fastapi) |
| **gitleaks** | committed secrets in a change set, with values redacted | `tools/scan.py` | no: reported "not run" |
| **hadolint** | Dockerfile lint | `tools/scan.py` | no: reported "not run" |
| **kube-linter** | Helm and Kubernetes manifest lint | `tools/scan.py` | no: reported "not run" |
| **buf** (`buf breaking`) | proto backward compatibility before merging | `e5-implement` checklist | no |
| **atlas** (`atlas migrate lint`) | migration safety | `e5-implement` checklist | no |
| **gradle / JDK** (opt-in), SCIP | compiling JVM repos for a compiled call index | `tools/build_step.py`, `tools/scip_pilot.py` | gradle and java yes; off by default |
| **JFrog** | private libraries; newest library versions | `tools/lib_versions.py`, the build | your credentials |

**semgrep verdicts:**
- `CONFIRMED`: the issue is still where the card says
- `FIXED`: it matches nowhere, so retire the card
- `SPREAD`: it was copied somewhere new
- `MOVED`: it was refactored to another file

Only `FIXED` tells you a known issue went away. A citation check only notices that a line changed.

**Why semgrep and not the extractors for this:**
- Extractors answer "what does this repo declare" and produce facts.
- semgrep rules answer "does this code shape still occur" and produce a verdict.
- A rule is declarative YAML with a test case next to it, so any engineer can write or review one. It reads Java, Python and YAML with one runner.
- It runs as a binary and is never imported.

**`tools/scan.py`** runs gitleaks, hadolint, kube-linter and semgrep over one checkout or worktree. A scanner that isn't installed is reported as "not run", never as clean.

**Deliberately not used:**
- Joern, CodeQL, Serena: at most 1.4% more resolved calls. CodeQL's licence excludes private code, and Serena builds no index.
- A vector-database server or a graph-database server: SQLite covers it.
- AI-written summaries per method: a cost on every sync, and a second source that can drift from the code.
- Compiling by default: 30 minutes per sync for that same 1.4%.

---

## 7. The gates (`./e5 check`)

| Gate | Checks | Blocking? |
|---|---|---|
| plumbing | every integration point has a producer (no dead wiring) | yes |
| injected-values | no fact is keyed on a value injected at deploy time | yes |
| catalog | System → Component catalog is valid | yes |
| routing | the two task-routing switches in interface agree | yes |
| card-provenance | a page doesn't cite a commit the registry doesn't index | yes |
| task-flows | old line-number check of authored flow hops | yes |
| citations | every `file:line` cited in a page still shows the cited text | yes |
| **channels** (new) | declared channel keys exist in code; every Kafka-using repo produced a site | yes |
| **graph-flows** (new) | each authored hop's method still shows its token; every routing row has both ends | yes |
| library-skew | one library used at several versions | advisory |
| estate-drift | what moved in the platform since the last snapshot | advisory |
| card-patterns | the semgrep verdicts | advisory |
| unserved-rpcs | RPCs called but served by no indexed repo | advisory |
| staleness | indexed checkout vs what is deployed | advisory |

Blocking means a harness defect: the harness itself is wrong. Advisory means a condition already present in the platform. It is reported, but doesn't fail the build, so nobody is tempted to delete the gate.

**State on 2026-12-10:** `./e5 check` exits 0 and all tests pass.
- On 2026-12-08, right after moving to the newest releases, the old line check (task-flows) flagged 18 hops, 16 of them only shifted, and graph-flows flagged the 2 real changes from workflow-manager's "Fix/race condition (#110)". Those hops were re-read in the code and corrected.
- card-provenance still shows warnings: 18 pages were re-stamped and their prose needs a human re-read against the new commits.
- library-skew still reports e5-task-sdk-java at 4 versions (advisory).

The sync rule is to read the moved code before editing the evidence, not to edit until the gate passes.

---

## 8. How and when to use it

### Daily use (inside Claude Code)

1. Open Claude Code in the harness folder. The SessionStart hook loads `knowledge/00-overview.md` and one freshness line.
2. Describe the change in plain words, or type `/e5-feature` or `/e5-bugfix`. The skill drives the tools for you; you don't pick tools.
3. Approve each gate (UX, design, plan). The plan's `approved: true` unlocks edits, and only in that change set's worktrees under `~/.e5/worktrees`.
4. `e5-implement` runs one sub-agent per repo, in merge order: contract owner first, then consumers.
5. If the harness was wrong, `/e5-update-knowledge-base` records the correction.

### Picking a tool directly

| Situation | Tool |
|---|---|
| you have only a description | `kb_search` |
| you know the service | `kb_component` |
| you know the method and want the downstream path | `kb_trace` |
| you are about to change a method, RPC or table | `kb_impact` |
| it is about a task type | `kb_flow` |
| it is about an RPC, message, table, topic key or config key | `kb_contract` |
| before trusting any answer about behaviour | `kb_freshness` |

### When to sync

- after a release branch is cut
- before starting a change set
- when `kb_freshness` shows `newer release in mirror`

To move the registry pins to the newest releases, run `python3 tools/registry_update.py` (dry run), then add `--apply`.

---

## 9. Old versus new, side by side

| Area | Old | New | Effect |
|---|---|---|---|
| fact storage | 9 JSONL/JSON files, ~5 shapes | one SQLite graph, one node/edge schema | one query walks GraphQL → RPC → table |
| extraction | 13-step chain; first failure stops the sync | per (repo, surface), failures recorded, commit cache | 0 failures today; about 40 s rebuild |
| cross-repo | trace stops at the repo boundary | link stage: RPC, Kafka channel, task, library | chain questions 26% → 64% |
| tasks | hand-written routing table | 151 sends, 85 handlers extracted, all three identifiers, `dynamic` marked | `kb_flow` with file:line and triggers |
| Kafka | invisible | sinks table + declared channels + gate | producer → consumer, renamed key fails loudly |
| tables, deploy, config | not extracted | READS/WRITES, deploy files (Helm values, Docker, pipelines) as keys and notable lines, config keys | deploy 2% → 58% |
| query output | cut at 20,000 characters silently | 3,500-token pages + `next_page` + `gaps` | the agent knows what is missing |
| search | none | FTS5 + optional local embeddings, RRF | locate 0% → 92% |
| impact | none | `kb_impact` | blast radius from the graph |
| freshness | branch-name check | pin, checkout, graph, newest release, QA, failed surfaces, stale pages | caught 5 wrong pins and 13 repos behind |
| flow evidence | bare line numbers | method-anchored | 18 → 2 stale after a sync |
| edit gate | never blocked (bug) | blocks `platform/` and worktrees; tested | "plan before code" is enforced |
| measurement | reviews | deterministic scorer, held-out set | 18% → 72% held-out |

### The numbers

Same code, same 156 questions (637 facts), same matcher. The held-out third was written separately and never opened while building.

| Category | Old | New |
|---|---|---|
| held-out `chain` (53) | 17% | 62% |
| held-out `deploy` (15) | 7% | 53% |
| held-out `locate` (39) | 0% | 92% |
| held-out `surface` (47) | 36% | 72% |
| **held-out total (154)** | **18%** | **72%** |
| build-time total (483) | 25% | 64% |

Biggest component gains:
- devops-pipeline: 0% → 73%
- event-processor: 33% → 92%
- monitoring-service: 26% → 84%
- workflow-manager: 18% → 58%

The only component that scores lower is wf-worker (5/5 → 4/5). The fact is in the answer, but split across two pages.

Token cost:
- reading every page of an answer: about 4× the old harness
- first page only: 1.4× the tokens, for 3.3× the facts

Full per-component tables: `evals/REPORT.md`.

---

## 10. Demo script (about 15 minutes)

Run each pair from the two folders. Terminal A in the old folder, terminal B in the new one.

```
A: cd platform-whole-context/e5-harness-v1-backup-2026-12-06
B: cd platform-whole-context/e5-harness
```

**1. Both servers start: same 8 base tools.**
```
A: python3 tools/mcp_server.py --selftest
B: python3 tools/mcp_server.py --selftest
```
The self-test exercises the 8 shared tools only. `kb_search` and `kb_impact` are shown in steps 4 and 5.

**2. A trace that crosses a repo: the headline difference.**
```
A: ./e5 kb trace WorkflowManagerTaskHandler.processScaleAppWorkerTask
B: python3 -m query.kb_nav trace WorkflowManagerTaskHandler.processScaleAppWorkerTask
B: python3 -m query.kb_nav trace WorkflowManagerTaskHandler.processScaleAppWorkerTask --page 2
```
- Old: 31 steps, **all in workflow-manager**. The output stops at 20,000 characters in the middle of a JSON string, with no warning.
- New: 84 items over pages. It follows the gRPC calls `GetFbWorkerPodDetails` and `SaveWorkflowManagerRunStatus` **into deployment-mgmt** (`DeploymentManagementServiceImpl` → `GetFbWorkerPodDetailsUseCase`), with `next_page` and `gaps`.

**3. A task flow.**
```
A: ./e5 kb flow scale-app-worker
B: python3 -m query.kb_nav flow SCALE_APP_WORKER
```
New: each authored hop shows `symbol` (the method) and `verified: true` against today's code, plus extracted sends and handlers and where each send is entered from.

**4. Plain-words search (old: no tool).**
```
B: python3 -m query.kb_nav search "stop pods being killed mid task on deploy"
```
The top hit is the safe-deployment rules page; then methods and files to open.

**5. Blast radius of a table (old: no tool).**
```
B: python3 -m query.kb_nav impact deployment
```
Returns 34 items: the migration that adds a column, each repository method that reads or writes the table, and the paths that reach them.

**6. Contract.**
```
A: ./e5 kb contract GetFbWorkerPodDetails
B: python3 -m query.kb_nav contract GetFbWorkerPodDetails
```

**7. Freshness.**
```
A: ./e5 fresh        # branch-name check only
B: ./e5 fresh        # per repo pin / QA / newer release, then every gap
```

**8. Gates.**
```
B: ./e5 check
```
Show `channels` and `graph-flows`. The 2 graph-flows errors are real code changes. The old task-flows check flags 18, most of them line shifts.

**9. The score.**
```
B: python3 evals/run.py --harness . --adapter v2 --set held-out
B: python3 evals/run.py --harness ../e5-harness-v1-backup-2026-12-06 --adapter v1 --set held-out
```
Each run takes a few seconds (about 5 s new, 2 s old) and prints facts found per category and per component:
- old: 27 of 154
- new, word search only: 107 of 154 (69%)
- new, with the search-by-meaning packages installed: 111 of 154 (72%)

The saved results are in `evals/results/latest-*.json`.

**10. Inside Claude Code** (optional; see 11.3). Ask the same question, "what happens when an app worker is scaled up, end to end?", in a session on each harness and compare the tool calls and the answer.

---

## 11. How to run each harness

### 11.1 New harness

```
cd platform-whole-context/e5-harness
./e5 setup                               # once: environment, credentials template, plugin
#   fill ~/.e5/credentials.md (GitHub token, JFrog login); never commit or paste it
./e5 init                                # verify credentials and tools; changes nothing
./e5 sync all                            # fetch, check out, extract, link, search index, gates
./e5 sync all --no-fetch                 # rebuild from mirrors already fetched
./e5 sync all --with-build               # also compile the JVM repos (about +30 min)
python3 -m harness.build                 # graph only, about 40 s (repos whose commit moved)
python3 -m harness.build --force         # graph only, everything
python3 -m query.kb_nav <tool> <arg> [--repo R] [--depth N] [--page P]
                                         # tools: component contract flow freshness impact read search trace
./e5 check                               # every gate
./e5 fresh                               # freshness table
./e5 patterns                            # semgrep known-issue verdicts
python3 tools/scan.py <worktree>         # scanners over one change set
python3 tools/registry_update.py [--apply]   # move pins to the newest releases
python3 -m pytest tests                  # 11 tests
python3 evals/run.py --harness . --adapter v2 [--set held-out]
```

Optional search by meaning: `pip install -r tools/requirements-search.txt`, then `python3 -m harness.build`. The first build downloads the model and embeds every row (about 10 minutes); after that, only changed rows.

### 11.2 Old harness

```
cd platform-whole-context/e5-harness-v1-backup-2026-12-06
./e5 kb overview | read <path> | component <name> | dependencies <name> | flow <name> | contract <id> | trace <method>
./e5 fresh
./e5 check
python3 tools/mcp_server.py --selftest
python3 evals/run.py --harness . --adapter v1 [--set held-out]     # run from the NEW folder, pointing --harness here
```

**Do not run `./e5 sync all` in the backup folder.** It rewrites its `graph/` and `knowledge/`, and the backup is the frozen baseline. Its graph is from the 2026-12-06 code. On the latest code the old harness scores the same on held-out (27 of 154 facts).

To score the old harness on the latest code, copy the backup elsewhere, give the copy the fact files its own extractors produce, and run the scorer on the copy. That is how `evals/results/latest-v1-*.json` were made.

### 11.3 Running each inside Claude Code

Both plugins are called `e5-platform`. Each finds its knowledge base in this order:
1. `$E5_KB_ROOT`
2. `plugin/hooks/kb_root.txt`
3. the folder the plugin sits in
4. the current directory

Run one at a time:

```
# old
cd platform-whole-context/e5-harness-v1-backup-2026-12-06
E5_KB_ROOT=$PWD claude --plugin-dir ./plugin

# new
cd platform-whole-context/e5-harness
E5_KB_ROOT=$PWD claude --plugin-dir ./plugin
```

The installed `e5-platform@e5-platform-harness` plugin is a copy from another folder (`~/e5-test`). It doesn't have the new `e5-audit` skill or the gate fix. Disable it for the demo so it doesn't load alongside: `claude plugin disable e5-platform@e5-platform-harness`, then `enable` afterwards. **Try this once before the demo.**

Credentials and cache are shared (`~/.e5/credentials.md`, `~/.e5/cache`). That is safe: both only read them.

---

## 12. Limits and open items (say these before someone asks)

- **Tool-level, not agent-level.** The scores measure what the tools return. The planned agent test (six tasks run headless on each plugin, graded independently) has not been run.
- **Tokens.** Reading every page costs about 4× the old harness. The first page alone costs 1.4× and still finds 3.3× the facts.
- **Not compiled.** About 1,680 call sites in workflow-manager are unresolved by name (`var`, chained calls, lambdas). Lombok-generated methods and libraries without source in the registry aren't joined, and library joins point at the newest release's source.
- **Repos with no call graph** (C# and YAML-only) score low in both harnesses: ui-synthesizer, workflow-config, task-sdk-python and app-sdk.
- **Still on the old data path:** `kb_overview`, `kb_dependencies` (JFrog and customer repos) and several old gates. That's why `sync all` still runs the old steps before building the graph.
- **MCP `--http` mode** fails on the installed MCP library 1.x. Claude Code uses stdio, which works.
- **After today's sync:** 18 pages need re-reading and 2 workflow-manager flow hops need a person to read the moved code (section 7).
- **Nothing is committed yet** on the `redesign` branch.

---

## 13. Questions the team is likely to ask

**Why not a vector database or RAG for everything?**
Similarity search can't give a complete or exact answer to "who calls this" or "which table". The graph answers those. Search is used only to find a starting point, and its hits are never cited as evidence.

**Why not compile and use a real code index (SCIP, CodeQL, Joern)?**
They were measured: at most 1.4% more resolved calls, for about 30 minutes per sync, and CodeQL's licence excludes private code. Compiling stays available with `--with-build`.

**Kafka topic names are injected at deploy time. How can you join them?**
Through `catalog/channels.yaml`, which says which per-service config keys mean the same channel. A gate fails on every sync if a key disappears, or if a repo uses Kafka with no extracted site. Topic values are never stated as fact.

**What if a task name is only known at run time?**
The send site is recorded as `dynamic`, with the cases it can take, and shown in `gaps`. It is not guessed.

**How do you know an answer is current?**
Every node carries the commit it came from. `kb_freshness` compares the pin, the checkout, the graph, the newest release in the mirror and what QA runs, and lists failed extractors and pages not re-read.

**Can it change code on its own?**
No. The PreToolUse hook denies every edit under `platform/` and the worktrees until a human sets `approved: true` in the change set's plan. `./e5 unlock --reason "..."` is the audited escape hatch: it expires and is logged to `.e5/audit.log`.

**Does any code or credential leave the machine?**
Repos are cloned with each person's own token, which is never printed or committed. The graph, search and embedding model run locally on the CPU. Only the normal Claude Code conversation goes to the model.

**How do we add something?**

| To add | Touch |
|---|---|
| a repo | one `registry.yaml` entry |
| a way of sending to Kafka | one row in `extract2/sinks.yaml` |
| a channel | one entry in `catalog/channels.yaml` |
| a node or edge kind | one line in `harness/model.py` |
| a surface | one `@surface` function |
| a known issue | one semgrep rule in `rules/` |
