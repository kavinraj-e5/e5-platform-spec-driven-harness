# The old E5 harness (v1): technical reference

How the original harness works, from fetching the code to answering a question inside Claude Code. It is written for engineers who will ask "how exactly does it do that?". Every mechanism names the file (and line where useful) that implements it.

- Folder: `platform-whole-context/e5-harness-v1-backup-2026-12-06/`. That is commit `91db6fd` plus the uncommitted work of 2026-12-06 (listed in its `BACKUP.md`).
- **It is frozen and must not be edited or synced**, because it is the baseline for the comparison.
- Numbers come from its `graph/` files, generated on 2026-12-06.
- The new harness is described in `docs/new-harness-technical.md`. The comparison is in `docs/harness-old-vs-new.md`.

---

## 1. What it is, in one picture

A Claude Code **plugin** plus a **knowledge base** about the 29 repos of the E5 platform:
- **Code:** Java, Python, one C# repo and YAML-only repos.
- **Communication:** gRPC, Kafka, and a polled task queue called AKST.

It has three jobs:
1. **Extract facts from the code** into files under `graph/`: RPCs, messages, tables, config keys, entry points, task routes, call graphs, library dependencies.
2. **Serve those facts, and authored pages, to Claude** through 8 MCP tools that look things up by exact name.
3. **Enforce a workflow:** feature and bugfix work goes through human-approved stages before code. That is backed by an edit gate, which in practice never blocked (§8.3).

```
 GitHub (your token)                         JFrog (your login)
      │                                            │
 tools/mirror.py ─► ~/.e5/cache/<repo>.git (bare mirrors, all heads)
      │
 tools/checkouts.py ─► platform/<system>/<area>/<repo> (worktrees at the release branch)
      │
 ./e5 sync all: 13 extraction steps, each a script writing one file in graph/
      │   facts.jsonl  code-facts.jsonl  async-facts.jsonl  rpc-facts.jsonl  gql-task-facts.jsonl
      │   call-facts.jsonl  layer-facts.jsonl  build-facts.jsonl  consumer-build-facts.jsonl
      │   library-versions.json  + generated READMEs
      ▼
 ./e5 check: 12 gates
      ▼
 tools/kb_nav.py + tools/kb_core.py  ─►  tools/mcp_server.py (8 tools)  ─►  Claude Code
                                                                              │
 plugin/: hooks (SessionStart, PreToolUse edit gate, PreCompact), 5 commands, 5 skills
```

### Folder layout

| Path | Holds |
|---|---|
| `e5` | the CLI (Python) |
| `registry.yaml` | the 29 repos, each pinned to a release branch |
| `catalog/*.yaml` | 7 Systems and 43 Components (what each component is, which repo and paths it lives in) |
| `tools/` | every extractor, the query layer, the MCP server, the gates, setup, workspace and meeting tools |
| `extract/` | the declared-fact parsers (proto, GraphQL, SQL, YAML, Java, Python) |
| `knowledge/` | 112 Markdown pages plus `flows/*.yaml` |
| `rules/` | semgrep rules for known issues |
| `plugin/` | the Claude Code plugin |
| `graph/` | generated facts (git-ignored except `citation-anchors.json` and `deployed.json`) |
| `templates/` | credentials template, component page template, meeting-brief prompt |
| `docs/` | HTML guides and the user guide |

---

## 2. Registry and catalog

### `registry.yaml`: where each repo comes from

Each of the 29 entries under `repos:` has:

| Field | Meaning |
|---|---|
| `id` | the registry id, e.g. `workflow-manager`, `akst-service` |
| `language`, `build` | java/python/csharp/dockerfile/yaml; gradle/poetry/msbuild/docker. These switch extractors on and off. |
| `remote` | GitHub URL (forced to the `element5inc` org) |
| `branch` | **the pin**: a `release/vX.Y.Z` branch |
| `commit` | informational; written only by `registry_update.py` |
| `deployment` | the QA deployment name, matched against `graph/deployed.json` |
| `deployed_in_qa`, `deployment_lag`, `status` | what QA runs, how far behind, and `ok` / `no-release-branch` / … |

**Important:**
- **Extractors read the branch tip** (`refs/heads/<branch>` in the mirror), not the recorded `commit`. Because the mirror is re-fetched, facts follow the branch as it moves.
- The `commit` field, the page frontmatter and the evidence checks can therefore describe different commits. For example, deployment-mgmt facts are at `25c5d347` while the registry and its page say `f555f121`.
- Repos without semantic-version release branches keep a hand-set branch with `status: no-release-branch`: ui-synthesizer `release-2.0.0`, task-sdk-python `master`, rf-fb-base-image `fedora-v8`.

### `catalog/*.yaml`: what each component is

- `00-systems.yaml` defines 7 Systems; the other files define 43 Components.
- **Component kinds:** Library, Deployable, **Role** (one image run in a mode chosen by the `WORKER_MODE` environment variable), BaseImage, Config, Tooling, External.
- **Fields extraction uses:**
  - `system`
  - `profile`: which extractors to run
  - `source.repo` and `source.paths` (globs)
  - `worker_mode`
  - `unindexed`
  - `indexed_from: artifact|composed`
  - `artifact` / `pinned_version`
- **One repo, many components:** platform-core backs six roles (wf-engine, wf-worker, wf-aggregator, wf-trigger, rpa-gateway, akst). Each owns the files matching its deepest `source.paths` glob.

---

## 3. Fetching the code and credentials

### Credentials (`tools/credentials.py`)

- **Where they come from,** in order: `$E5_GIT_CRED_FILE`, `~/.e5/credentials.md` (created mode 0600 from `templates/credentials.md` by `./e5 setup`), or a legacy file.
  - The file has a `git` section (`username`, `token`) and a `jfrog` section (`user_name`, `pwd`).
  - Values that still look like `<placeholder>` are ignored.
  - The file is read on every use and never written.
- **GitHub:**
  - `authed_url()` builds `https://<user>:<token>@github.com/element5inc/<repo>.git`, and `mirror.py` passes it to `git ls-remote`, `git fetch` and `git clone --mirror`.
  - A clone writes the URL into the mirror's config, so `scrub_origin()` immediately resets `origin` to the plain URL. The comment records that a PAT was once written to 22 mirrors this way.
  - `./e5 init` blocks if any mirror's origin still holds a credential.
  - `mask()` removes the token and `gh*_` patterns from any git error it prints.
- **JFrog:**
  - Credentials go in an HTTP `Authorization` header for REST calls. The header is dropped on a redirect to another host, such as S3 presigned URLs.
  - For builds they go in environment variables `JFROG_USER` / `JFROG_TOKEN`; Maven `settings.xml` holds only `${env.…}` placeholders.
- **Known exposures:**
  1. The GitHub token is a **command-line argument** to git during fetch (`mirror.py:66-68, 178-186`), so other users of the machine can see it with `ps` while a fetch runs. The module docstring promises an askpass script, but the code builds a URL.
  2. Between `clone` and `scrub_origin` the token sits in the mirror's config. If the clone times out (600 s), it stays there until `init` flags it.
  3. Gradle and Maven builds of platform repos run with the JFrog secret in their environment.

### Mirrors (`tools/mirror.py`)

- One bare mirror per registry id at `~/.e5/cache/<id>.git` (`$E5_CACHE` overrides).
- `sync` clones if missing, else `git fetch --prune <url> +refs/heads/*:refs/heads/*`. Tags are not fetched.
- Timeouts: ls-remote 90 s, fetch 300 s, clone 600 s.
- It prints `ok` / `FAIL` / `TIMEOUT` per repo and **always exits 0**, so a failed fetch never stops the sync.
- **Newest release:** branches matching `^release/v(\d+(\.\d+)*)$` are sorted as integer tuples, so `v1.3.10` sorts above `v1.3.6` and four-part versions work.

### Checkouts (`tools/checkouts.py`)

- **What they are:** git worktrees of the mirrors at `platform/<knowledge-folder>/<area>/<repo>`. The folder comes from the System, so a component's page and its code sit at the same relative place.
- **How they are made:** `git worktree add --detach <path> refs/heads/<branch>`. Detached, so fetching into the mirror is never refused.
- **States:**
  - `ok`: HEAD equals the branch and there is no diff
  - `behind`: re-checked out
  - `missing`, `no-mirror`
  - `dirty`: local edits; **left alone and reported**
- **Why a dirty checkout can't pollute facts:** extractors read the bare mirror, never the checkout. The one exception, the call graph, uses a checkout only when it is `ok`.

### Moving to a new release (`tools/registry_update.py`)

- `plan()` resolves the newest release per repo over the network and computes `branch`, `commit`, `remote`, `status`, `deployed_in_qa` and `deployment_lag`.
- `rewrite()` edits `registry.yaml` line by line, so hand comments survive. It is a dry run unless `--apply`.
- **Nothing calls it.** A new release stays invisible until someone runs it by hand.

---

## 4. The sync chain (`./e5 sync all`)

Steps run in order (`e5:85-97`), each `python3 tools/<script>`:

| # | Step | Script | Output |
|---|---|---|---|
| 1 | fetch mirrors | `mirror.py sync` | `~/.e5/cache` |
| 2 | check out | `checkouts.py sync` | `platform/` |
| 3 | compile JVM repos, read bytecode (on by default; `--no-build` skips) | `build_step.py` | `layer-facts.jsonl`, `build-state.json` |
| 4 | declared facts per profile | `sync.py run` → `extract/` | `facts.jsonl` |
| 5 | entry points and component calls | `codegraph.py extract` | `code-facts.jsonl` |
| 6 | task routes | `async_graph.py extract` | `async-facts.jsonl` |
| 7 | RPC serve/call | `rpc_graph.py extract` | `rpc-facts.jsonl` |
| 8 | GraphQL operation → task | `gql_tasks.py extract` | `gql-task-facts.jsonl` |
| 9 | method call graph | `call_graph.py extract` | `call-facts.jsonl` |
| 10 | build dependencies | `build_graph.py extract` | `build-facts.jsonl` |
| 11 | customer repos (GitHub API) | `consumers.py extract` | `consumer-build-facts.jsonl` |
| 12 | newest library versions (JFrog) | `lib_versions.py extract` | `library-versions.json` |
| 13 | generated READMEs | `gen_system_readmes.py` | `knowledge/**/README.md`, `dependencies.md` |

Then `cite_relocate.py` runs as a dry run, then `./e5 check`.

**Failure behaviour:**
- Steps 2, 3 and 9 are **advisory**: a failure is noted and the chain continues.
- **Any other step that fails stops everything after it** ("sync stopped … Nothing after it ran.").
  - In practice `sync.py` stops it on any extractor error, profile violation or catalog error.
  - `gql_tasks.py` stops it if the archive fails.
  - `consumers.py` stops it on a GitHub org-listing failure, such as no network or no token.
- There is no transaction across steps, so a stop at step 11 leaves steps 4–10 new and 12–13 old.

**Flags:**
- `--no-fetch` skips step 1; `--no-build` skips step 3.
- `--force` is passed only to `build_step.py` and `call_graph.py`, so it does **not** force `sync.py`.

**`tools/sync.py`** (step 4), the incremental loop:
- **State:** `graph/sync-state.json` (`{component: {commit, ref, indexed_at, facts}}`), saved only if the run had no errors.
- **Plan:** for each catalog Component, skip it if `unindexed`, if its profile runs nothing, or if its commit has not moved (unless `--force`). `./e5 sync status` prints this plan as a dry run.
- **Tree:** one `git archive | tar` per (repo, ref) into a temporary folder, shared by every component of that repo.
- **Scope:**
  - A repo with one component gets the whole tree. The comment records that naive package scoping once dropped 3,260 of 3,852 facts.
  - A multi-component repo uses `source.paths`, and a file belongs to the **deepest** matching glob. For example, wf-worker `wre/engine/worker/**` beats wf-engine `wre/engine/**`.
- **Profiles:** run the `runs` extractors of the component's profile. Then run its `na` extractors; any hit is an **error** ("asserts NO …").
- **Roles:** WorkerRole facts are re-attributed to the component whose `worker_mode` matches. An unclaimed mode is "ROLE DRIFT", an error.
- **Carry-forward:** facts of components not re-extracted are kept, including those of components removed from the catalog.
- **Output:** written sorted with sorted keys, so it is deterministic.

---

## 5. Declared facts (`extract/`, `tools/profiles.py`) → `facts.jsonl`

### Fact shape

```
{"id": "kind:repo:path:line:name", "contract_key": "kind:name", "kind", "name", "repo",
 "path", "line", "provenance", "confidence": "EXTRACTED", "props": {...},
 + component, system, commit, branch (added by sync.py)}
```

`id` names one occurrence; `contract_key` is the identity across repos. A proto copied into 4 repos gives 4 ids and 1 contract key.

### Profiles

`tools/profiles.py` has 11 profiles, each listing the extractors it `runs` and those that are `na` (must find nothing). For example:
- `subsystem/control` runs proto, routing, events, config, handlers and sdk_imports; graphql and migrations are N/A.
- `workflow/execution` runs worker_roles, handlers, sdk_imports, db_bindings, rf_keywords, config and events.

`tools/probe.py --repo ID` measures signals in a new repo and **proposes** a profile, never decides one. Signals include protos, GraphQL files, SQL, Kafka references, `WORKER_MODE` reads vs declarations, gRPC `ImplBase`, Spring controllers and JFrog coordinates.

### The parsers

| Extractor | How | Emits |
|---|---|---|
| **proto** | Each `.proto` is compiled with **grpcio-tools** (`protoc`) into a descriptor set with source info. The include path covers the file's own dir, every proto dir and every ancestor. Lines come from `SourceCodeInfo`, so every RPC gets its own line (the regex once put 118 on one line). Types are fully qualified. A file protoc can't compile becomes a `ProtoParseError` fact. | GrpcService, GrpcRpc (request/response/streaming), ProtoMessage (fields), ProtoEnum (top-level only; enums nested in messages are missed) |
| **graphql** | **graphql-core** parses `.graphqls` (and `.graphql`/`.gql` under `resources`). A syntax error becomes a `GraphQLParseError` fact. | GraphQLType, GraphQLRootField (Query/Mutation/Subscription field, args, return) |
| **migrations** | SQL in `migration`/`flyway` paths is split into statements (comment-blanked, `$$` and quote aware). Each is parsed with **sqlglot** (postgres). Opaque statements fall back to a regex, marked `parsed_by: regex-fallback`, and counted in a `SqlParseGap` fact (47 of 294 statements). | Table (columns), TableChange (add/drop column) |
| **config** | YAML in `deployment-config*` is read with PyYAML's composer, so line numbers survive. A key named `name` under `…env[i]` is an environment variable. **Values are never read.** A key missing from some environments becomes a `ConfigKeyGap`. | ConfigKey (declared_in env files, binding value/valueFrom) |
| **routing** | tree-sitter over Java files named like `*TaskManagerHelper*`, `*Routing*`, `*TaskHandler*`, … that contain a `switch`. Constant case labels are resolved repo-wide. | RoutingRule (task names, sets task_type/fbName/virtual-queue field), RoutingRisk (no default branch, mixed keys) |
| **worker_roles** | Every `switch` in a file mentioning `"WORKER_MODE"` | WorkerRole |
| **handlers** | Class names containing TaskHandler, ActionHandler, Aggregator, … | Handler |
| **db_bindings**, **sdk_imports**, **events**, **rf_keywords** | `DBAccessType.X` reads; imports under SDK roots; `e5.platform.event.*` literals; public functions in Robot Framework keyword modules (`ast`) | DbBinding, SdkDependency, EventType, RpaKeyword |

Today: 2,740 rows, including ProtoMessage 1,112, GrpcRpc 510, ConfigKey 438, SdkDependency 172, GraphQLType 110, RpaKeyword 65 and Table 52.

**Deliberately not extracted:**
- Kafka topic and queue names: the extractors were deleted because the values are injected at deploy time. 7 of 10 queue literals named queues that don't run, and 31% came from test fixtures.
- Config values.

---

## 6. Code-level facts

### Entry points (`tools/codegraph.py` → `code-facts.jsonl`, 243 rows)

**EntryPoints**, found by regex:
- `@MutationMapping` / `@QueryMapping` / `@SchemaMapping`
- every `@Override public void X(` in a class extending `XGrpc.XImplBase`
- Python `Servicer` classes
- `@KafkaListener`
- curated poller rows from `task-names.yaml`

**CallsComponent edges** between components come from:
- `ServiceType.X` literals
- `*ServiceBlockingStub` types
- `x_pb2_grpc.YStub`
- `getenv("…SERVICE…")`

They are mapped through a hand-written alias table and counted as "confirmations".

### Task routes (`tools/async_graph.py` → `async-facts.jsonl`, 28 rows)

- `TaskRouting` (10): built from the **RoutingRule** facts in `facts.jsonl`, so it depends on step 4. Each gives task_name → task_type, fb_name and the Java field naming the virtual queue (never its value).
- `TaskRoute` (18): **copied from the authored** `knowledge/flows/task-names.yaml` (`provenance: authored-join`, `confidence: CURATED`).
- Kafka extraction here was removed on 2026-11-14; `_kafka_sites` returns `[]`. The loop still reads every Java file for nothing.

### RPCs (`tools/rpc_graph.py` → `rpc-facts.jsonl`, 472 rows)

- **ServesRpc:** every method of a class extending `XGrpc.XImplBase` (tree-sitter). Private helper methods are included, which overcounts. Python `Servicer` methods count too.
- **CallsRpc:** a call whose receiver resolves, through `with*` chains, getters, fields and parameters, to `XGrpc.X[Blocking|Future]Stub`. In Python, `stub.Rpc(...)` and `.call("Rpc")`, including one-hop wrapper functions.
- Facts carry the **registry** commit.
- **`check`:** lists RPCs called on a service that has some server but not for that method. It is advisory and always exits 0.

### GraphQL → task (`tools/gql_tasks.py` → `gql-task-facts.jsonl`, 12 rows)

1. Only the `interface` repo.
2. From each `@MutationMapping` / `@QueryMapping` method, a breadth-first walk (depth 6) over resolved calls looks for a method that sends a task: `setTaskType(` with a token from `task-names.yaml`.
3. A method naming 3 or more tasks is treated as a dispatch table and ignored.
4. A task missing from the curated YAML can never be found.

### Method call graph (`tools/call_graph.py`, `tools/java_ast.py`, `tools/lsp_client.py` → `call-facts.jsonl`, 9,246 methods)

**Which repos:** Java and Python repos only.
- **Commit cache:** keyed by the full commit of the branch; `--force` re-reads.
- **Source:** the `ok` checkout, else an export from the mirror.
- **Skipped:** test folders and files, `build/`, `target/`, and generated code (protoc or `@Generated` banners).
- **Write:** atomic, via `.tmp` then rename. A failed repo keeps its old rows.

**Java (tree-sitter, `java_ast.py`):**
1. **Index per repo:** package, imports, every type including nested (`Outer$Inner`) with its supertypes and field types, every method and constructor with argument count, local variables (no block scoping), and every call (name, receiver text, argument count, line).
2. **Resolve each call:**

| Receiver | Class | Rule |
|---|---|---|
| none / `this` | `own-class` | look up name + argument count on the class |
| `super` | `super` | on the first superclass |
| a simple name | `declared-type` | its type from locals, else fields of the class and its in-repo supertypes |
| …type not in this repo | `external-type` | recorded as `Type.method` |
| a capitalised name with no declaration | `static` / `external-static` | a class name |
| a chain `a.b().c()`, `this.a.b`, array/index | `name-only` | cannot be typed |

3. **Interface calls:** a call on an interface goes to every in-repo implementation (class-hierarchy analysis). Overloads are matched by **argument count only**.
4. **Buckets:**
   - in-repo targets → `calls`
   - outside types → `ext`
   - `name-only` → `unresolved`, never followed
   - A typed call that finds no matching method, such as one inherited from a library supertype, lands in **no** bucket. `var x = …` records type `var`, which counts as external.

**Python (pyright over LSP):**
- `pyright-langserver` is started with type checking off. The harness must send `workspace/didChangeConfiguration` first, or pyright waits forever.
- For each function: `prepareCallHierarchy`, then `callHierarchy/outgoingCalls`. In-repo targets go to `calls`; outside targets go to `ext` (e.g. `subprocess.run`).
- The repo's own dependencies are not installed, so third-party types are mostly unknown.
- `unresolved` is always empty for Python.

**Row:** `{id: "pkg.Class#method@line" | "module:func", repo, path, line, end, calls:[[id,line]], ext:[[Type.method,line]], unresolved:[[name,line]], commit, branch}`.

**Measured:** 37.7% of Java call records are unresolved (17,738 of 47,019), ranging from 24.6% (event-processor) to 66.8% (wf-scaffolding). Overall 30.9%, because Python reports none.

### Compile tier (`build_step.py`, `scip_pilot.py`, `check_compiles.py`)

- **What runs:** step 3 compiles each JVM repo whose commit moved, into `~/.e5/scip/<repo>-<branch>`.
  - Gradle runs with `--no-daemon`; Maven uses `~/.e5/m2`.
  - JFrog credentials are passed in the environment.
  - Timeout 30 min per repo.
- **Trust:** only a tree with an `.e5-build-ok` marker is trusted. A partial build once produced 683 of 838 classes.
- **Reading the bytecode:** `javap -p -c` in batches of 50. Constant-pool method references give **class → class edges inside the repo**, with layer labels from `extract/config/layer-maps.yaml`. The result is `layer-facts.jsonl` (3,830 CodeUnits, 5,282 CodeCalls).
- **Limits:** line 0, nested classes skipped, no cross-repo edges, and it does **not** feed the call graph.
- **Cost:** about 30 minutes for a full pass (`build_step.py:5`).
- `check_compiles.py` is a stand-alone compile gate (main and test), not run by sync or `check`.

### Libraries (`build_graph.py`, `consumers.py`, `lib_versions.py`)

- **`build_graph.py`:**
  - Reads `build.gradle(.kts)`, `pom.xml`, `pyproject.toml`, `settings.gradle` and `Dockerfile*` up to 2 levels deep.
  - Emits Publishes, DependsOnArtifact (internal artifacts only), BuildsFromImage (with `ARG` defaults substituted) and BuildFileScanned. BuildFileScanned exists so "none found" and "not read" differ.
  - **Missed:** versions written as variables (`${v}`) and version catalogs.
  - **`check`** is the library-skew gate: an artifact used at more than one version is an ERROR for `task-sdk`, else a warning. Today task-sdk-java is at 4 versions (0.5.2, 0.6.2, 0.7.4, 0.7.7).
- **`consumers.py`:** lists every `element5inc` repo outside the platform through the GitHub REST API, reads its build files at its newest release, and records which platform libraries and base images it uses (92 rows).
- **`lib_versions.py`:** asks JFrog for every published version of each library (Maven GAVC search; PyPI storage listing). It records `latest_by_major` and which consumers are behind in their major line, and ignores outliers such as 111.5.0.

---

## 7. The query layer

### `tools/kb_core.py`: shared state

- **Loads:** the facts files, registry and catalog.
- **`refresh_if_stale()`:** fingerprints them (`mtime`, size) and reloads when anything changed. The MCP server calls it before every tool call, so a long-running server picks up a sync.
- **`freshness()`:** counts components and repos and flags repos whose branch is not `release/vX.Y.Z`. That is all it checks.
- **`merge_order`:** a static rank, contract owners first. It uses the component name `task-manager`, not the repo id `akst-service`, so AKST sorts last by mistake.

### `tools/kb_nav.py`: the 8 tools

Rule (`kb_nav.py:15-16`): return exactly what a page or an extracted fact says; never rank, score or infer. **There is no search.** Word-overlap tools (locate, impact, fits, ask, …) were removed on 2026-11-14 after scoring 15–40% on real stories.

| Tool | Reads | Returns |
|---|---|---|
| `kb_overview()` | `knowledge/00-overview.md` | the text (about 2.5k tokens) |
| `kb_read(path)` | a page or folder under `knowledge/` | the page; a folder's README and contents; on a miss, the nearest folder's contents (never a guess). Path traversal refused. |
| `kb_component(name)` | catalog + facts + code-facts + rpc + gql + async + build | catalog fields, documents, `serves_rpcs`, `calls_rpcs`, extracted facts grouped by kind (≤40 each), `graphql_sends_task`, `task_routes`, `dependencies`, and a note that a missing kind means "not extracted", not "absent". Exact name or a hard-coded alias (dss, dms, wfm, …). |
| `kb_dependencies(name)` | build, consumer and library-version files | publishes, depends_on (with `latest_in_line`, `behind`), used_by inside and outside the platform, inherited_by (Gradle `api`), base images |
| `kb_flow(name)` | `task-flows.yaml`, `task-names.yaml`, async and gql facts | the authored steps of a flow (`from`, `to`, `via`, `carries`, `evidence`), the routing row, the GraphQL mutation that triggers it. Matches a flow name, task name or fbName exactly. |
| `kb_contract(id)` | facts + rpc facts + contract/table pages | where declared (every copy), `served_by`, `called_by`, `unserved` |
| `kb_freshness()` | kb_core | indexed counts and repos not on a release branch |
| `kb_trace(name, repo, depth=3, direction)` | `call-facts.jsonl` (+ rpc facts for labels) | a depth-first walk of the call graph (below) |

**`kb_trace` in detail:**
- **Index:** `{id: row}` plus a reverse caller map. Ids don't include the repo, so 47 ids shared across repos (e.g. `com.e5.MonitoringEngine#main@10`) keep only one copy.
- **Name:** exact forms only: `Class#method`, `Class.method`, a full id, a bare method name, or `module:func`. If the matches span more than one (repo, class), it answers `ambiguous` with up to 40 candidates; `main` matches 57 classes.
- **Walk:** `out` follows `calls`; `in` follows callers. Each step shows what leaves the service within that method's lines:
  - `calls_rpc` (stub calls)
  - `sends` (Kafka, HTTP, Jenkins, AWS clients from `ext` types)
  - `calls_outside_repo` (other `ext`, noise removed)
  - `unresolved_calls` (count)
- **Pruning:** callees whose subtree never reaches an RPC or send fold into `also_calls`. The walk stops at 120 steps (`truncated: true`).
- **Why it stops at the repo boundary:**
  - The call graph is built per repo; anything outside is only an `ext` label.
  - The walk recurses only into methods in the index.
  - It never joins a `calls_rpc` to the server in another repo. You have to use `kb_contract` to find `served_by` and then trace the server separately.
  - Kafka and task hops are only in `kb_flow`'s authored steps.

**The 20,000-character cut:** the command line prints `json.dumps(result)[:20000]` (`kb_nav.py:517`). Large answers come out as invalid JSON. `kb_component workflow-manager` is 23,939 characters, so the CLI loses `task_routes`, `dependencies` and the note. The MCP path returns the full answer. The CLI also can't pass `repo`, `depth` or `direction`.

### `tools/mcp_server.py`

- A thin wrapper over kb_nav and kb_core, which use only the standard library. The only dependency is `mcp>=1.2.0`.
- **SDK:** it tries the MCP SDK 2.x server class, then 1.x `FastMCP`. With neither it exits non-zero on purpose, because exiting 0 made a dead server look like a clean shutdown.
- **Tools:** each tool is wrapped to call `refresh_if_stale()` first. Descriptions tell the model to start at `kb_overview`, to read by path, and that "declared is not served".
- **Transport:** stdio by default. `--http` refuses to start without `E5_MCP_TOKEN` (16 or more characters), uses constant-time bearer checks, exempts `/healthz`, and binds to loopback unless told otherwise. On the installed mcp 1.29, `--http` would fail with a TypeError (`streamable_http_app(host=…)`).
- **`--selftest`:** calls each tool once and estimates tokens: 8 tools, about 11k tokens if every one were called once.

### How Claude Code starts it

1. `plugin.json` names `${CLAUDE_PLUGIN_ROOT}/mcp_launch.sh`.
2. That script finds the harness from `$E5_KB_ROOT` or `plugin/hooks/kb_root.txt`, then runs `tools/mcp_launch.sh`.
3. That launcher picks the first Python with the `mcp` package (`.venv-mcp`, then `.venv`, then `python3`) and fails loudly if none has it.
4. `plugin/hooks/e5_root.py` finds the harness for the hooks: `$E5_KB_ROOT`, then `kb_root.txt`, then the development layout, then the current directory. A folder counts only if it has `registry.yaml` and `tools/kb_core.py`.

This exists because `claude plugin install` copies only the plugin folder, not `tools/`.

---

## 8. The knowledge base and the workflow plugin

### Knowledge (`knowledge/`, 112 pages)

**Layers:**

| Layer | What |
|---|---|
| L0 | `00-overview.md`, loaded every session. It holds the 7 philosophy rules, the area map, the subsystem picture and how to traverse, and is kept just under 2,500 tokens by a test. |
| L1 / L2 | System and area READMEs. Their member tables are generated by `gen_system_readmes.py`. |
| L3 | component pages |
| L4 | `kb_component` facts |

**Folders:**
- `constitution/` (philosophy, ownership, glossary, status vocabulary)
- `context/` (company, teams, how a workflow runs)
- `contracts/` (13)
- `tables/` (23)
- `flows/`
- `runbooks/` (6)
- `known-issues/` (5, each backed by a semgrep rule)
- `in-flight/` (designs not yet released)
- `dependencies.md` (generated)

**Frontmatter:**
- `type`, `repo`, `branch`, `commit`, `provenance`
- `verified`: date of the last human review
- `prose_reviewed_at_commit`: the commit the body was last read against
- `deployed_in_qa`, `deployment_lag`

**Flows:**
- **`flows/task-flows.yaml`:** 9 authored flows, 46 steps. Each step is `{from, to, via: task|grpc|kafka|response|poll|http, carries, shows, evidence: "<repo> <path>:<line>"}`. `shows` is the token the evidence gate looks for.
- **`flows/task-names.yaml`:** the authored routing table, 18 rows of `task_name, task_type, fb_name, produced_by, produced_at, handled_by, site, line`. "A null means the code does not show it."

**`graph/citation-anchors.json`:** 1,164 anchors, one per verified `file:line` cited in a page. Each records the SHA-1 of the cited line's text at the commit it was verified.

### Plugin (`plugin/`)

**Hooks:**
- **SessionStart:** injects the overview, one freshness line ("43 components across 28 repos | 4 repo(s) not on a release branch …"), and an instruction listing the commands and tools, ending "never guess".
- **PreToolUse** on `Edit|Write|NotebookEdit`: the edit gate (below).
- **PreCompact:** re-injects the overview and the most recent change set's `design.md`, `blast-radius.md`, `lld.md` and `plan.md` (4,000 characters each), so a context compaction doesn't drop them. The bugfix files are not included.

**The edit gate (`gate.py`) never blocked.**
- **The intent:** deny edits inside a platform repo unless some `.e5/changesets/<id>/plan.md` has `approved: true`, or an unexpired `./e5 unlock --reason "..."` exists (logged to `.e5/audit.log`).
- **The two faults:**
  1. It returns early for any path inside the harness folder (`gate.py:77`), and `platform/` is inside it.
  2. It reads a `workspace_root` key the registry no longer has; the exception is swallowed and the edit allowed.
- **The registry's `path:` values** are legacy paths that match neither `platform/` nor `~/.e5/worktrees`.
- **Simulated** edits to a checkout, a worktree and a legacy path were all allowed.
- **Even if it worked:**
  - Bash edits bypass it.
  - Any approved plan unlocks every repo.
  - The model writes `approved: true` itself.
- **Tests:** there is no behavioural test. Three docs say the gate blocks.

**Commands:** `/e5-init`, `/e5-sync`, `/e5-feature`, `/e5-bugfix`, `/e5-update-knowledge-base`.

**Skills:**

| Skill | Stages |
|---|---|
| `e5-feature` | **0** intake: a Confluence page or meeting recordings (transcribed locally), and "describe what you want". **1** silent read: overview → READMEs → component pages → `kb_component` / `kb_flow` / `kb_contract` / `kb_dependencies` / `kb_trace` / `kb_freshness`, then the real code under `platform/`. **2** UX + high-level design gate → `design.md`. **3** blast-radius gate → `blast-radius.md` (with merge order). **4** low-level design gate → `lld.md` + `plan.md` (`approved: false` until the user approves). **5** `e5-implement`. **6** verify: routing check, `buf breaking`, `atlas migrate lint`, PRs in merge order. **7** `e5-correct` if the knowledge was wrong. Questions are asked one at a time. |
| `e5-bugfix` | **1** intake (Jira, description, environment and version). **2** locate. **3** root-cause gate → `root-cause.md`. **4** fix and blast-radius gate → `fix-design.md`. **5** `lld.md` + `plan.md`. **6** implement with a failing test first. **7** verify; propose a known issue only with a semgrep rule. |
| `e5-implement` | one git worktree per repo (`~/.e5/worktrees/<changeset>/<repo>`, branch `e5/<changeset>`, based on the release branch), one sub-agent per repo returning a diff summary and test results, merge order contract-owner first; checks before each PR |
| `e5-correct` | records a correction with `./e5 contest new …` into `contests/`. Nothing reads `contests/` afterwards. |
| `e5-update-kb` | onboard a service or feature: registry row, `./e5 probe`, catalog entry, routing rows and flows (evidence must pass), component page from the template; diff shown before writing |

**`tools/workspace.py`:** change sets and worktrees.
- `cs new` writes `changeset.json`, `intake.md` and `plan.md` (`approved: false`).
- `add` makes the worktree from the mirror and refuses a non-release base without a reason.
- `order` prints the merge order.

**Meeting tools:**
- `meeting_video.py` extracts the audio and the distinct screens from a recording (ffmpeg; changes detected block by block; pointer movement ignored).
- `meeting_transcript.py` transcribes it with faster-whisper large-v3 on the CPU, translating non-English speech.
- Both run locally; the model (about 3 GB) downloads once.

---

## 9. The gates (`./e5 check`)

| Gate | Script | Checks | Blocking? |
|---|---|---|---|
| plumbing | `check_plumbing.py` | every `graph/` file a tool reads is written by some tool; every fact kind compared is produced | yes |
| injected-values | `check_no_injected_values.py` | no fact carries a deploy-time value: forbidden field names (topic, queue, …), `_vq` / `_qa_` shapes, a list of known fictional values | yes |
| catalog | `catalog.py check` | structure: required fields, enums, Role needs `worker_mode`, source rules | yes |
| routing | `check_routing.py` | the two interface routing switches agree: every task name maps to a task type and fbName **and** to a virtual queue | yes |
| card-provenance | `check_card_provenance.py` | page frontmatter vs registry. E1 branch/commit differs; E2 not a release branch; E3 status; E4 missing `deployed_in_qa`. W1 `verified` older than 30 days; W2 `prose_reviewed_at_commit` ≠ `commit`. | yes (E only) |
| library-skew | `build_graph.py check` | an internal library at more than one version | advisory |
| task-flows | `task_flows.py check` + `evidence.py` | flow structure, and that each evidence line shows its token: the cited line ±2, whole word, or a constant whose value is the token, read at the **branch tip** in the mirror | yes |
| citations | `citations.py check` | every `file:line` in a page resolves to a file at the page's commit and the line is within the file | yes |
| estate-drift | `estate.py check` | NEW / GONE / CHANGED subjects since a snapshot (no snapshot exists, so it reports nothing) | advisory |
| card-patterns | `patterns.py` + `rules/*.yaml` | semgrep verdicts on known issues | advisory |
| unserved-rpcs | `rpc_graph.py check` | called RPCs with no server | advisory |
| staleness | `check_staleness.py` | registry branch version vs the QA image tag in `graph/deployed.json` | advisory |

**Why some are advisory:** they describe the platform, not the harness. A gate that fails every build for a condition already present gets deleted (`e5:173-175`).

### semgrep and the known issues

- Each `known-issues/` card claims "the code does X here", for example "event-store's gRPC handler swallows errors".
- A rule in `rules/` encodes that claim as a code shape. Its metadata names the card and where the defect is expected (`e5-at`).
- **`./e5 patterns`:**
  1. Unpacks every repo from the mirrors into one folder.
  2. Runs `semgrep --config rules/ --json --metrics=off` once.
  3. Gives each rule a verdict:

| Verdict | Meaning | Action |
|---|---|---|
| CONFIRMED | still where the card says | none |
| DRIFT | same file, more than 3 lines away | re-anchor |
| MOVED | another file in the same repo | re-anchor |
| **FIXED** | matches nowhere | **re-read and retire the card** |
| SPREAD | also somewhere the card doesn't name | widen the card |

- **Why semgrep:**
  - Rules are declarative YAML with a test case, readable by any engineer.
  - Matching is syntactic, so a comment mentioning the pattern doesn't match.
  - One runner covers Java, Python and YAML.
- **How it is invoked:** as a binary (install with `pipx`, because `pip` breaks the pinned FastAPI). A missing semgrep prints "NOT CHECKED. This is a skip, not a pass."
- A test requires every known-issue card to have a rule.

### Citations, anchors and moved lines

- **`citations.py check`:**
  - Finds `path.ext:line[-end]` citations in pages and works out the repo (path prefix, repo name, the page's repos, then every repo).
  - Checks that the file exists and is long enough at the page's commit.
  - **It does not compare the line's content.**
- **`citations.py drift`:** compares each anchor's line text with the current commit. It is advisory and not part of `check`.
- **`citations.py bless --new-only`:** records anchors for new citations and carries existing ones forward by their text, so a shifted page doesn't silently re-verify.
- **`cite_relocate.py`:**
  - If an anchored line's old text appears exactly once in the new file, it is a MOVE, and `--apply` rewrites the citation.
  - Anything else is listed for a person to READ.
  - `sync all` runs it as a dry run.
- **`sync_card_provenance.py --apply`:** re-stamps page frontmatter to the registry. It records `prose_reviewed_at_commit` when the commit moved, never touches `verified` or the body, and turns E1 into W2 for a person to resolve.

### State on the frozen backup

At the 2026-12-06 data:
- **Clean:** plumbing, injected-values, catalog, routing (10 routed names, 3 structural risks) and citations (1,164 verified, 0 errors).
- **card-provenance:** 0 errors and 44 warnings.
- **task-flows:** 4 errors **against today's mirrors**. rf-fb-worker-core's branch moved after the backup, and `evidence.py` reads the branch tip. This is the line-number fragility the new harness addresses.

---

## 10. Operating it (on the frozen backup)

| Task | Command |
|---|---|
| a tool | `./e5 kb component workflow-manager` (also `read`, `dependencies`, `flow`, `contract`, `trace`, `overview`) |
| freshness | `./e5 fresh` |
| gates | `./e5 check` |
| known issues | `./e5 patterns` |
| MCP server check | `python3 tools/mcp_server.py --selftest` |
| tests | `python3 -m pytest tools extract` (data-dependent tests skip without `graph/`) |
| score | from the new harness folder: `python3 evals/run.py --harness ../e5-harness-v1-backup-2026-12-06 --adapter v1 --set held-out` |
| inside Claude Code | `E5_KB_ROOT=$PWD claude --plugin-dir ./plugin` |

**Do not run `./e5 sync all` here.** It rewrites `graph/` and `knowledge/` READMEs, and this folder is the frozen baseline.

---

## 11. Known weaknesses (with evidence)

1. **Answers stop at every repo boundary.** No RPC, Kafka, task or library join in `kb_trace`. Kafka isn't extracted at all.
2. **No search.** Every tool needs an exact name.
3. **Facts, pages and evidence describe different commits.** Extractors and `evidence.py` read the branch tip, the registry and pages pin a commit, and citations check at the pinned commit.
4. **The edit gate never blocked** (§8).
5. **Line-number evidence:** a shift above a cited line makes the flow check fail; 18 hops after the 2026-12-08 sync, 16 of them only shifted.
6. **Command-line output is cut at 20,000 characters** into invalid JSON.
7. **47 method ids collide across repos** in the trace index.
8. **37.7% of Java call sites are unresolved;** Python's unresolved share is invisible.
9. **The sync chain stops at the first non-advisory failure,** with no transaction across steps. A network step (consumers) sits in the middle.
10. **`--force` doesn't reach `sync.py`,** and no cache includes the extractor's own version.
11. **Hand-maintained data is load-bearing:** `task-names.yaml` feeds TaskRoute, gql_tasks and poller entry points. A task missing from it is invisible to all three.
12. **`kb_freshness` only checks branch names.** QA versions come from a committed kubectl snapshot from July 2026.
13. **Corrections are write-only:** nothing reads `contests/`.
14. **Credentials:** the token is in git's command line during fetch (§3).
15. **Docs disagree with code** in several places:
    - "the gate blocks"
    - "ux.md/spec" (the skills write design/blast-radius/lld/plan)
    - worktrees "under ~/.e5/workspace" (they are under `~/.e5/worktrees`)
    - "kb_freshness compares with deployed"

---

## 12. Questions the team may ask

**How does Claude find the right place without search?**
- It starts from the overview injected at session start and walks by path (`kb_read`) or exact name (`kb_component`, `kb_flow`, `kb_contract`, `kb_trace`).
- A miss returns the valid names or the folder contents, never a guess.

**Can it follow a gRPC call into the other service?**
- Not in one call. `kb_trace` labels the stub call `calls_rpc`.
- `kb_contract <rpc>` gives `served_by`, and then you trace that method.

**Where do Kafka hops come from?**
- Only from authored `task-flows.yaml` steps.
- Topic and queue extraction was removed because their values are injected at deploy time, and a blocking gate keeps such values out of the facts.

**How is a task's route known?**
- The routing switches in interface are extracted (RoutingRule → TaskRouting).
- The handler side comes from the authored `task-names.yaml`, verified by `evidence.py` against the code.

**What does a "verified" citation prove?**
- That the file exists and the line is in range at the page's commit.
- Content is compared only by `cite drift` and the flow evidence check.

**What stops deploy-time values (topic names, queue names) getting in?**
The blocking injected-values gate: forbidden field names, environment-shaped values and a list of known fictional defaults.

**What happens if one repo fails to extract?**
- In the call graph: that repo keeps its old rows and the step is advisory.
- In `sync.py`: the whole step writes nothing and the chain stops.

**Is the token ever on disk?**
- Not by design: the mirror origin is scrubbed after clone and audited by `init`.
- It is briefly in the mirror's config during a clone, and on git's command line during every fetch.

**How do I add a repo?**
`/e5-update-knowledge-base`:
1. registry row
2. `./e5 probe --repo` proposes a profile
3. catalog entry
4. routing rows and flows (evidence must pass)
5. component page
6. `/e5-sync`
