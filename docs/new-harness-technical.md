# The new E5 harness (v2, branch `redesign`): technical reference

How the redesigned harness works, from fetching the code to answering a question inside Claude Code. It is written for engineers who will ask "how exactly does it do that?". Every mechanism names the file (and line where useful) that implements it.

- Folder: `platform-whole-context/e5-harness/`, branch `redesign`. Nothing on this branch is committed yet.
- Numbers come from `graph/platform.db` as built on 2026-12-08 from the newest release of each repo.
- The old harness is described separately in `docs/old-harness-technical.md`. The comparison is in `docs/harness-old-vs-new.md`.

---

## 1. What it is, in one picture

The new harness is the old harness plus a **graph layer**. It keeps the old sync chain, because two tools and several gates still read its output. After that chain, it builds one SQLite graph of every fact in every repo, joins the repos together, and indexes it for search. Most MCP tools answer from that graph.

```
 ./e5 sync all
   │
   ├─ OLD CHAIN (unchanged; tools/)            ── writes graph/*.jsonl, knowledge READMEs
   │    mirrors → checkouts → [compile] → declared facts → entry points → task routes →
   │    RPCs → GraphQL→task → call graph → build deps → consumer repos → JFrog versions → READMEs
   │
   ├─ NEW GRAPH BUILD (python3 -m harness.build) ── writes graph/platform.db
   │    pipeline: 10 surfaces × 29 repos, each isolated, cached by commit
   │    link:     components, global Rpc/Table/Library nodes, channels, library calls
   │    search:   FTS5 index (+ optional embeddings)
   │
   └─ GATES (./e5 check)                        ── 12 old gates + channels + graph-flows

 Claude Code ── plugin (hooks, skills, commands) ── MCP server tools/mcp_server.py
                                                      ├─ query/kb_nav.py  (8 graph tools)
                                                      └─ tools/kb_nav.py  (kb_overview, kb_dependencies)
```

### Folder layout

| Path | Holds | New? |
|---|---|---|
| `harness/` | `repo.py` (registry, checkouts, commits), `model.py` (fact model), `store.py` (SQLite), `pipeline.py` (surface runner), `link.py` (cross-repo joins), `search.py` + `semantic.py` (search), `build.py` (entry point) | new |
| `extract2/` | the 10 surfaces + `sinks.yaml` (library APIs for Kafka and tasks) | new |
| `query/kb_nav.py` | the graph tools | new |
| `gates/` | `channels.py`, `flows.py`, `baseline/` | new |
| `evals/` | ground truth, held-out set, scorer `run.py`, `REPORT.md`, `results/` | new |
| `tests/` | `test_core.py`, `test_gate.py`, `test_query_smoke.py` (11 tests) | new |
| `catalog/channels.yaml` | the 11 declared Kafka channels | new |
| `tools/`, `extract/` | the old chain, the old gates, the MCP server, setup | inherited (MCP server and `e5` modified) |
| `knowledge/` | 112 authored pages, flows, routing table | inherited (frontmatter re-stamped) |
| `plugin/` | Claude Code plugin | modified (gate fix, `e5-audit`, skill changes) |
| `registry.yaml`, `catalog/*.yaml` | repos and pins; System → Component catalog | pins moved to the newest releases |
| `graph/` | generated output (git-ignored except citation anchors) | `platform.db` new |
| `platform/` | the checkouts (git-ignored) | inherited |

---

## 2. Sources: where the code comes from

This layer is inherited unchanged from the old harness; `docs/old-harness-technical.md` §2–3 has the detail. Summary:

- **`registry.yaml`** lists the 29 platform repos. Each entry has `id`, `language`, `build`, `remote`, `branch` (the pin, a `release/vX.Y.Z` branch), `commit`, `deployment`, `deployed_in_qa` and `status`. A repo can opt out of files with `files_exclude` (used for workflow-config).
- **`catalog/*.yaml`** maps 43 Components to Systems. A component names its repo and, for multi-role repos like platform-core, the `source.paths` globs that belong to it and its `worker_mode`.
- **Bare mirrors:** `~/.e5/cache/<id>.git`, one per repo, fetched with all heads by `tools/mirror.py`.
- **Checkouts:** git worktrees of the mirrors under `platform/<system>/<area>/<repo>`, detached at the pinned branch (`tools/checkouts.py`). A checkout with local edits is reported DIRTY and left alone.
- **Moving pins:** `python3 tools/registry_update.py` shows what the newest release branches are (dry run), and `--apply` rewrites `branch` and `commit`. Nothing runs it automatically.
- **Credentials:** `~/.e5/credentials.md` (GitHub token, JFrog login), read on every call and never written.
  - The mirror's `origin` is reset to a plain URL right after `clone`, and `./e5 init` blocks if any mirror's origin holds a credential.
  - **The token never appears on a command line or in a URL** (fixed 2026-12-10). `credentials.git_env()` passes it to git as an `Authorization` header through `GIT_CONFIG_*` environment variables, and the URL is plain. The old harness passed `https://user:token@…` as an argument, visible through `ps`.

**What the new code reads.**
- `harness/repo.py` reads the **checkout**, not the mirror.
- `commit(repo)` is `git rev-parse HEAD` in the checkout, and every fact is stamped with that full SHA.
- `checkout(repo)` finds `platform/*/<repo>` or `platform/*/*/<repo>`.
- `component_of(repo, path)` picks the component whose `source.paths` glob is the longest match, so platform-core's facts land on the right role.
- `is_test(path)` excludes `src/test`, `tests/`, `test_*`, `*Test.java`, `*_test.py` and similar.

---

## 3. The fact model (`harness/model.py`)

Every fact is a **node** or an **edge**:

```
node(id, kind, repo, component, commit, path, line, end_line, name, props)
edge(src, dst, kind, repo, commit, path, line, props)
```

**Node kinds (15).**
- Component, Method, EntryPoint, Rpc, Message, Table, Channel, TopicKey, TaskType, ConfigKey, Library, DeployUnit, Constant, Gap.
- ExternalEndpoint is defined but nothing produces it yet.

**Edge kinds (18).**
- CALLS, SERVES, CALLS_RPC, PRODUCES, CONSUMES, SENDS_TASK, HANDLES_TASK, READS, WRITES, READS_CONFIG, DEPENDS_ON, DECLARES, CONTAINS, ENTERS, USES.
- CALLS_HTTP, DEPLOYED_AS and UNRESOLVED are defined but not produced yet.

**Id scheme.** `nid(kind, repo, name) = "kind:repo:name"`, for example `Method:workflow-manager:com.e5.grpc.WorkflowManagerTaskHandler#processScaleAppWorkerTask`.
- **The line number is never part of the id**, so a link survives when code moves (`tests/test_core.py` checks this).
- **Global things have `repo=""`:** `Rpc::DeploymentManagementService.GetFbWorkerPodDetails`, `Table::deployment`, `TaskType::TaskCreate`, `Library::e5-task-sdk-java`. Two repos that mention the same RPC or task type therefore point at the **same node**, and that is how most cross-repo joins happen without any join code.
- **A few ids do carry a line:**
  - overloads (`#method~2`)
  - run-time topic sites (`dynamic@path:line`)
  - Dockerfile images (`image:path:line`)
- **Unknown kinds are rejected.** Constructing a Node or Edge of an unknown kind raises `ValueError`.
- **Dangling edges are allowed.** An edge's `dst` may name a node another repo or the link stage creates.

Adding a new kind of fact is one line in `model.py`; storage and queries need no change.

---

## 4. Storage (`harness/store.py`)

One SQLite file, `graph/platform.db` (66 MB). SQLite is in Python's standard library, so there is no server, and FTS5 full-text search is built in.

| Table | Columns | Purpose |
|---|---|---|
| `node` | id, kind, repo, name, component, commit_, path, line, end_line, props (JSON text), surface | facts |
| `edge` | src, dst, kind, repo, commit_, path, line, props, surface | relations |
| `run` | repo, surface, commit_, status, detail, nodes, edges (PK repo+surface) | commit cache and failure record |
| `chunk` | repo, surface, kind, component, path, line, end_line, title, body | text of non-code files, for search |
| `fts` | FTS5 virtual table (created by `search.build`) | word search |
| `vec` | key, v (float16 BLOB) (created by `semantic.build`) | optional embeddings |

**Indexes.** `node_id`, `node_kind(kind,name)`, `node_owner(repo,surface)`, `node_file(repo,path,line)`, `edge_src(src,kind)`, `edge_dst(dst,kind)`, `edge_owner(repo,surface)`, `chunk_owner`. Traces and impact walk `edge_src` / `edge_dst`.

**Props** are stored as sorted JSON text. Queries reach into them with `json_extract`.

**Atomic writes.** `replace(repo, surface, nodes, edges, chunks)` (`store.py:45-64`) runs in one transaction. It:
1. deletes that (repo, surface)'s rows
2. inserts the new ones
3. upserts the `run` row with status `ok` and counts

A crash rolls back, and the previous facts stay. The link stage uses `replace_surface("link", ...)` the same way across all repos.

**Failure record.** `failed(repo, surface, detail)` marks the run row `failed` with the error (first 2,000 characters), and **keeps the previous facts**. `done(repo, surface, commit)` is true only when the stored commit equals the current one and the status is `ok`.

**Concurrency.** No WAL mode or busy timeout is set. A reader (the MCP server) during a rebuild sees the old or the new data, but can get "database is locked" in the commit window.

---

## 5. The pipeline (`harness/pipeline.py`, `harness/build.py`)

### Surfaces

A **surface** is a function `(repo) -> (nodes, edges[, chunks])` registered with `@surface("name", after=[...])`. A surface never writes a file and never imports another surface. It may read facts an earlier surface stored this run, through `pipeline.STORE`. That is what `after=` declares; for example, `tasks` runs after `calls` because it needs Method line ranges.

### `run(store, repos, surfaces, force)`

For each registry repo, in sorted order:
1. `commit = git rev-parse HEAD` in the checkout.
2. **No checkout:** every surface gets a `failed` row ("no checkout under platform/ (run ./e5 sync all)"), and the loop moves on.
3. For each surface, in dependency order (calls, async, build, data, declared, entry, files, rpc, sites, tasks):
   - **Commit cache:** skip if `done(repo, surface, commit)` and not `--force`.
   - Call the surface, then set each node's and chunk's `component` with `component_of(repo, path)`.
   - Write with `store.replace(...)` and log the counts and seconds.
   - **Isolation:** any exception is stored with `store.failed(...)`, including the type, message and a 4-frame traceback. The loop continues with the next surface and repo.

`enclosing(repo, path, line)` finds the innermost Method whose line range contains a line. It is the SQL `line<=? and end_line>=? order by line desc limit 1`. Every surface that finds a "site" (a task send, a Kafka call, a table access, a config read) uses it to attach the site to a method.

### `python3 -m harness.build [--repo R] [--surface S] [--force]`

1. Import the surface modules, which registers them.
2. `pipeline.run(...)`.
3. `link.run(store)`.
4. `search.build(store)`: a full FTS rebuild.
5. If the embedding libraries are installed, `semantic.build(store)`. Any error, such as no network for the first model download, is caught, and search stays word-only.

It prints one summary line plus a `FAILED` line per failed surface, and exits 1 if anything failed. The whole graph rebuilds in about 40 s when commits have moved. **The cache key is only the repo commit.** After changing an extractor, run `python3 -m harness.build --force` (or `./e5 sync all --force`).

---

## 6. The ten surfaces (`extract2/`)

### 6.1 `calls` (`extract2/code.py`)

The method-level call graph, using the old parsers live on the checkout (`tools/call_graph.py`).

**Java** (tree-sitter, `tools/java_ast.py`):
- Indexes every class, field, method, local variable and import.
- For each method call it works out the receiver's type from:
  - local variables and parameters
  - fields of the class and its in-repo superclasses
  - a capitalised name, treated as a static call
- **Result buckets:**
  - receiver typed to a class in the repo → `calls` (an in-repo CALLS edge)
  - receiver typed to a class outside the repo → `ext` as `Type.method`, for example `KafkaOutboundEndpoint.send`
  - receiver not typeable (chained calls `a.b().c()`, `var`, lambda parameters) → `unresolved`, by name only
- Overloads are matched by argument count. A call on an interface goes to every in-repo implementation (class-hierarchy analysis).

**Python:** pyright, the type checker, run as a language server over LSP (`tools/lsp_client.py`). For each function it asks for the call hierarchy's `outgoingCalls`. A missing `pyright-langserver` fails that repo's `calls` surface, which is recorded and the rest continues.

**Output:**
- **Method nodes:** id `Owner#name`, `~2`/`~3` for overloads by line order; `path`, `line`, `end_line`; props `{lang, owner, simple, ext:[[name,line]], unresolved:[[name,line]]}`.
- **CALLS edges** at the call line.
- Test files are dropped.

Today: 9,400 methods (8,142 Java, 1,258 Python); 13,121 in-repo CALLS; 27,751 outside call sites; 17,956 unresolved call sites.

### 6.2 `rpc` (`extract2/code.py`)

Who serves and who calls each gRPC method (old `tools/rpc_graph.py`).
- **Serve:** every method of a class extending `XGrpc.XImplBase` (Java), or a `Servicer` subclass's public methods (Python).
- **Call:** a call whose receiver is a `XBlockingStub` / `XFutureStub` / `XStub`, or a method returning one. In Python, `stub.Rpc(...)` and `.call("Rpc")`.
- **Correction added in v2:** a serve is kept only if that `(service, rpc)` is declared in some `.proto` in any checkout. This drops private helper methods of the implementation class that the old extractor listed as RPCs.
- **Output:** SERVES and CALLS_RPC edges from the enclosing method to `Rpc::Service.Method` (method name upper-cased first letter). A site with no enclosing method becomes a Gap node (0 today).

### 6.3 `declared` (`extract2/code.py`)

Runs the old declared extractors that each component's **profile** selects (`tools/profiles.py`, `extract/declared/`):
- **proto** through grpcio-tools descriptor sets: exact lines, fully qualified request and response types
- **GraphQL** through graphql-core
- **SQL migrations** through sqlglot, with a regex fallback that is counted
- **YAML** deployment configs: env var names only, never values
- task routing switches, worker roles, handlers, SDK imports, DB bindings, events and RPA keywords

They are mapped into the graph as:

| Old fact | Graph |
|---|---|
| Table, TableChange | DECLARES `Component::<c>` → `Table::<name>` with columns and op (create/add/drop) |
| GrpcRpc | DECLARES `Component::<c>` → `Rpc::Svc.M` with request and response |
| ProtoMessage, ProtoEnum, GraphQLType | Message nodes |
| ConfigKey | ConfigKey nodes with `declared_kind`, `declared_in` (env files) |
| GraphQLRootField | EntryPoint `graphql:<field>` |
| RpaKeyword, Handler, WorkerRole | EntryPoint nodes |
| RoutingRule, EventType, DbBinding | Constant nodes (`Kind:label@path:line`) |

### 6.4 `entry` (`extract2/code.py`)

Where work enters a service: gRPC implementations, GraphQL resolvers, Kafka listeners, task handlers and pollers, `main`. It comes from the old `tools/codegraph.py`, patched to read the checkout. The output is `EntryPoint:<repo>:<mechanism>:<name>` plus an ENTERS edge to the method that implements it.

### 6.5 `build` (`extract2/code.py`)

Build files up to 3 directory levels deep (old `tools/build_graph.py` helpers):
- `build.gradle` / `pom.xml` / `pyproject.toml` dependencies → DEPENDS_ON `Component` → `Library::<artifact>` with `{version, group, configuration}`
- what this repo publishes → DECLARES `Component` → `Library::<artifact>`
- Dockerfile `FROM` → DeployUnit `image:<path>:<line>` with `{image, tag}`

The Library id is the artifact name only. That matters for the library join in §7.

### 6.6 `tasks` (`extract2/tasks.py`)

The polled task queue (AKST) is how most subsystems hand work to each other. A task carries three identifiers, and the graph keeps all three:

| Field | Example | Meaning |
|---|---|---|
| task **type** | `E5_WF_MANAGER`, `fb-pod-scale-v2` | the queue selector: which service picks it up |
| task **name** (`fbName`) | `FbWorkerPodScaleAppWorker` | what work to do |
| **command** | `TaskCreate`, `TaskComplete` | the protocol step |

**Which calls count** comes from `sinks.yaml: tasks`: the setter and getter names for each field (`setTaskType` / `getTaskType`, …).

**Java algorithm** (tree-sitter, `tasks.py:60-109`):
- Only files containing `ask`, `ommand` or `bName` are parsed.
- **Send:**
  - a setter call (`setTaskType(X)`, `.taskType(X)`) with one argument
  - or `put("fbName", X)` into a payload map
- **Handle:**
  - `X.equals(task.getTaskType())` or `equalsIgnoreCase`, with the getter on either side
  - `==` / `!=`
  - a `switch` on a getter, with each `case` label
- **Resolving `X` to a value:**
  1. a string literal
  2. `Enum.MEMBER` or `X.name()` → the member name
  3. `Owner.FIELD` or `FIELD` → looked up in a table of every `static final` constant in the repo (`sites.py:131-141`)
- **Following a value through parameters:** if `X` is a parameter of the enclosing method, the harness looks at every call to that method and evaluates the argument in that position. It repeats this up to **3 rounds** of callers, matching by method name and argument position. A send found this way carries `expr: "via buildTaskRequestV1()"`.
- **Values only known at run time** (a value from a response, a variable not traceable to a constant) become `TaskType::dynamic` with `expr` naming the expression. They are never guessed.

**Python algorithm** (stdlib `ast`):
- Constants come from every module in the repo (`NAME = "literal"`). **A name with different values in different modules is dropped rather than guessed**; that is how cross-module constants are resolved safely.
- Sends are `x.set_taskType(v)`-style calls and dict literals with a task field key.
- Handles are comparisons (`==`, `!=`, `in` a tuple of values) against a getter.

**Output:** SENDS_TASK / HANDLES_TASK edges from the enclosing method to the global `TaskType::<value>`, with `{field: type|name|command, expr?}`.
- Today: 151 sends (56 type, 30 name, 65 command; 8 dynamic) and 85 handles (32 type, 28 name, 25 command).
- Example: `workflow-manager WorkflowManagerTaskHandler#pollForTask` HANDLES `TaskType::FbWorkerPodScaleAppWorker` {field: name} at line 126.

**The join is free:** a sender and a handler of the same value point at the same `TaskType::` node.

### 6.7 `async` (`extract2/async_sites.py`): Kafka

**The problem.** One physical Kafka topic has a different name in every service, and the real values are injected at deploy time. So the harness extracts, per service, **which config key names the topic at each send or listen site** (a `TopicKey`), and joins services through declared channels (§7).

**`sinks.yaml` lists the library APIs** through which code reaches Kafka:
- Java: `KafkaTemplate.send`, `KafkaOutboundEndpoint.send`, `OutboundEndpoint.send`, `KafkaProducer.send`, `KafkaMessagePublisher.publish`, `StreamsBuilder.stream`, `KafkaAsyncInboundEndpoint.listen`, `AsyncInboundEndpoint.listen`, `TaskProcessor.routeTask`, and the `@KafkaListener(topics=...)` annotation
- Python: `produce`, `send_and_wait`, `subscribe`, `KafkaConsumer`
- shell and Groovy: `kafka-console-producer.sh --topic`

Each entry says which argument holds the topic.

**Java algorithm:**
1. Candidates are the method's `ext` calls whose type and method match a sink. A regex over `Type var` declarations backs this up where the call graph could not type the receiver.
2. **Topic argument resolution** (`_resolve`, `async_sites.py:60-99`), up to depth 4:

| Argument | Recorded as |
|---|---|
| `"${kafka.topic.x:default}"` | key `kafka.topic.x`, source `property`, with the default |
| `#{...}` | source `spel` |
| a string literal | source `literal` |
| `cfg.getTopics().getAkstInbound()` | key `akstInbound`, source `getter` (last no-argument call, `get`/`is` stripped) |
| a local variable | followed to its initialiser |
| a field | its `@Value(...)` or initialiser; else source `field`, "set elsewhere" |
| a method parameter | source `dynamic`, "see the callers" |

3. **Post-passes:**
   - For a getter- or field-sourced key, find the single place in the repo where it is set (`.setAkstInbound(cfg.get("akstCmdQEndpoint"))`), and record `set_from` / `set_at`.
   - Do the same through constructor arguments.

**Output:** PRODUCES / CONSUMES edges from the enclosing method to `TopicKey:<repo>:<key>` (or `dynamic@path:line`), with `{api, source, default?, set_from?}`. A shell site has no method, so its edge source is a Gap id.
- Today: 73 produce and 20 consume sites over 74 TopicKeys (27 dynamic).
- Example: `interface KafkaProducerService#sendRequestToTaskManager` PRODUCES `TopicKey:interface:kafka.topic.producer.task-manager` {api: KafkaTemplate.send, source: property}.

### 6.8 `data` (`extract2/data.py`): method → table (Java)

1. **Entities:** any non-test file with `@Entity` / `@Table`. The table is the `@Table(name=...)` value, else the class name.
2. **Per method:** only methods whose body shows persistence:
   - `createQuery` / `createNativeQuery`
   - `session.` / `entityManager.`
   - `CriteriaBuilder`, `jdbcTemplate.`
   - a `Repository`
3. **Read or write, per method:** the method is WRITES if its body contains `.save`, `update`, `persist`, `merge`, `delete`, `remove`, `executeUpdate(`, or a string starting `UPDATE` / `DELETE` / `INSERT`. Otherwise READS.
4. **Which tables:** a line mentioning an entity class, or a table name inside a quoted query string.

**Output:** READS / WRITES edges to `Table::<name>` with `via` (the word matched).
- Today: 275 READS and 143 WRITES, almost all in deployment-mgmt, the main database owner.
- Example: `PlanExecutionRepositoryImpl#save` WRITES `Table::plan_execution` (via PlanExecutionEntity).

This is name matching, not data-flow analysis (marked `ponytail:` in the code).

### 6.9 `sites` (`extract2/sites.py`): entry annotations, constants used, config read

**Java** (tree-sitter):
- `@Value("${key:default}")` fields → ConfigKey nodes `{read_by, via:"@Value"}`.
- Method annotations become EntryPoints with an ENTERS edge:
  - `@KafkaListener`, `@Scheduled`, `@*Mapping`
  - `@Query` / `@Mutation` / `@SchemaMapping`
  - `@EventListener`, `@PostConstruct`
- `static void main(String[])` → EntryPoint `main:Class.main`.
- **USES edges:** every constant (`Owner.FIELD`, UPPER names, enum members) and every identifier-like string literal used in a method, with its resolved value. This is what lets `kb_contract` and `kb_flow` find "every place that uses `fb-pod-scale-v2`" across repos.
- **READS_CONFIG:** calls to `getenv`, `getEnv`, `getProperty`, `getConfigValue`, `getRequiredProperty` with a literal or constant key.

**Python:** framework decorators (`.get`, `.post`, `.route`, `.on_event`, `.task`, …) become EntryPoints; `os.getenv`, `environ.get` and `environ[...]` become READS_CONFIG; USES as for Java.

USES targets are not stored as nodes (dangling by design); queries match their `value` prop.

### 6.10 `files` (`extract2/files.py`): config, deploy and build files

- **File kinds:** yaml, properties, templates (`.j2`/`.tpl`), shell, Gradle/TOML/`pom.xml`, Groovy pipelines, `.env`, Dockerfile, Jenkinsfile, Makefile.
- **Skipped:** test paths, files over 300 KB, and registry `files_exclude`.
- **One `DeployUnit:<repo>:<path>` node per file**, with:
  - `keys`: top-level-style keys, first 80
  - `names`: `$VAR` / `${VAR}` / `name: x`, first 80
  - `facts`: up to 40 notable lines
    - Dockerfile `FROM`, `ENTRYPOINT`, `CMD`, `EXPOSE`, `ENV`, `ARG`, `USER`, `HEALTHCHECK`
    - pipeline `stage('x')` and `sh 'x.sh'`
    - build `mainClass` / `shadowJar`
    - yaml/properties keys injected from `${...}`
- **Search chunks:** every file is cut into 60-line chunks for search.

There is **no Helm-specific model**. Replicas, probes and resources appear as keys and are found by search and `kb_component`, not as structured fields. There are no DEPLOYED_AS edges yet.

Today: 431 DeployUnits (171 yaml, 51 build, 51 script, 44 pipeline, 44 properties, 33 images, 18 Dockerfiles, …).

---

## 7. The link stage (`harness/link.py`)

Runs after every surface. It reads only the store and rewrites all its own output in one transaction (`replace_surface("link")`).

1. **Components.** One `Component::<name>` per catalog entry, with system, kind, repo, role, worker_mode, language and **coverage**:
   - `indexed`
   - `checkout missing`
   - `no repository supplied`
   - `checkout present, nothing extracted`

   Today: 35 indexed, 5 checkout missing, 2 no repository, 1 nothing extracted.
2. **Global nodes.** One node for every distinct `Rpc::`, `Table::` or `Library::` an edge points to. An Rpc node gets `served` (has a SERVES edge) and `declared` (has a DECLARES edge). Today: 168 RPCs, 8 called but served by no indexed repo.
3. **RPC and task joins need no step.** Callers and servers point at the same `Rpc::` id, and senders and handlers at the same `TaskType::` id.
4. **Library calls** (`_library_calls`):
   1. Map each `Library::` to the repo that DECLARES (publishes) it.
   2. For each repo that DEPENDS_ON a library published by another indexed repo, index that library repo's Methods by `(class simple name, method name)`.
   3. Match every `ext` call of the consumer (`GenericJsonSchemaValidator.validate`) and add CALLS edges with `{via: library, library_repo, overloads}`. Every overload matches.

   Today: 243 edges, for example platform-core → state-service 102, wf-scaffolding → platform-core 60, platform-core → task-sdk-java 56. 73 of them have more than one overload.
5. **Channels** (`catalog/channels.yaml`):

   ```yaml
   channels:
     - name: task-manager-inbound
       purpose: ...
       producers: [{component: interface, key: kafka.topic.producer.task-manager}, ...]
       consumers: [{component: akst, key: ...}]
       verified: ["read both ends in code on ..."]
   ```

   - For each declared producer or consumer, map the component to its repo and find the TopicKey by name or by `set_from`.
   - A hit gives `CONTAINS Channel::<name> → TopicKey {role, component}`. A miss is a **stale entry**.
   - **Fallback:** TopicKeys with the same literal value or default in more than one repo get `Channel::topic:<value>`.
   - Nothing is matched by name similarity.
   - Writes `graph/channels-report.json` `{declared, stale_entries, unmapped_keys, dynamic_sites}`. Today: 11 declared, 0 stale, 15 unmapped (baselined), 27 dynamic.

---

## 8. Search (`harness/search.py`, `harness/semantic.py`)

Search finds **where to start** from plain words. Its hits are pointers, never evidence.

### Corpora

| Corpus | Rows | Contents |
|---|---|---|
| `code` | 8,517 | every method: title `Owner#name`, body = its source (first 3,000 chars) |
| `fact` | 1,352 | entry points, config keys, constants, components (with role), RPCs, tables |
| `file` | 688 | 60-line chunks of config, deploy and build files |
| `page` | 575 | authored knowledge pages split at headings (not `in-flight/`) |

### Word search (always on)

- **Index:** SQLite FTS5 with columns `title`, `body` and `split`.
  - `split` holds identifiers split into words: `ScaleAppWorkerService` → `scale app worker service`, via `[A-Za-z][a-z0-9]+|[A-Z]+(?![a-z])|\d+`.
  - So "scale app worker" in a request meets `ScaleAppWorkerService` in code.
- **Query:**
  - Words are split the same way and stop words dropped.
  - Terms over 3 characters use prefix match (`"term"*`), and terms are ORed.
  - Ranking is BM25 with column weights title 6, body 1, split 3. A snippet shows the match.

### Search by meaning (optional)

- **Model:** `BAAI/bge-small-en-v1.5` (384 dimensions, about 130 MB), downloaded once through `huggingface_hub`.
- **Runs:** in ONNX Runtime on the CPU (`CPUExecutionProvider`). Text is truncated to 256 tokens; the CLS vector is L2-normalised.
- **Indexed text:** title + split words + the first 1,200 characters of the body. Queries get BGE's instruction prefix.
- **Storage:** `vec(key = sha1(text), v = float16 bytes)` in the same database: 10,749 vectors, about 8 MB. **Only new text is embedded on a rebuild**, because the key is a content hash, and orphans are deleted.
- **Search:** brute-force cosine, one matrix-vector product, with the matrix cached until the database file changes. No approximate index is needed at this size.

### Fusion

- **Method:** reciprocal rank fusion, `score += 1/(60 + rank)` per list, over the word top 180 and the meaning top 180.
- **Mode:** `E5_SEARCH=lexical|semantic|hybrid` forces one. The default is hybrid when the libraries are importable and `vec` exists, else lexical.
- **Likely components:** `likely_components` uses the meaning ranking alone. On 32 development requests, meaning put the right component first 18 times, words 10, fusion 13 (`search.py:122-129`, `evals/locate_dev.py`).

**Measured on held-out locate questions:** word search 82%, with meaning 92%. On all held-out questions, meaning adds 4 facts. It is optional (`pip install -r tools/requirements-search.txt`).

---

## 9. The query tools (`query/kb_nav.py`)

### Common envelope

Every graph tool returns:

```
{ok, <head fields>, items: [...], total_items, next_page, gaps: [...]}
```

- **Budget:** items are added while their JSON stays within `BUDGET_CHARS = 14,000` (about 3,500 tokens). The first item is always included.
- **Paging:** `next_page` is an **item offset**; pass it back as `page` to continue.
- **Path prefix:** a long shared path prefix is stated once in the head (`at_prefix`) and cut from every item.
- **`gaps`** list what the answer does not cover:

| Gap | Emitted by | Meaning |
|---|---|---|
| `coverage` | component | the component is not indexed ("an empty list means NOT EXTRACTED") |
| `unresolved_calls` | component | how many call sites could not be typed |
| `extractor_failed` | component | a surface failed for this repo |
| `unserved_rpc` | trace, impact, contract | called, but no indexed repo serves it |
| `ambiguous_name` | trace | more than one method matched |
| `stale_authored_step` | flow | an authored hop no longer shows in its method |
| `dynamic_values` | flow | always: some values are only known at run time |
| freshness strings | freshness | behind newest release, no checkout, pin ≠ checkout, graph from another commit, failed surface, page not re-read |

### The tools

**`kb_search(query, kinds?)`**
- Ranked hits (default 60).
- Code hits become method cards; the first 12 are full.
- File and page hits carry a snippet; the first 4 carry 1,800 characters of text.
- The head has `likely_components` and the note "pointers, not evidence".

**`kb_component(name)`**
- Takes a catalog name or repo id. Every surface of the component, in this order:
  - entry points
  - RPCs served (grouped by service)
  - RPCs called (with who serves them)
  - Kafka produce and consume (per key: source, API, sites, `set_from`, default, channel and the other ends)
  - tasks sent and handled (with who handles or sends them)
  - outbound effects: HTTP clients, DB sessions and Kafka found from `ext` types
  - declared routing rules and events
  - protos declared
  - libraries depended on and published
  - config keys (declared, read, and read-but-not-in-any-deploy-file)
  - deploy units
  - authored pages
- Gaps: coverage, unresolved calls, failed surfaces.
- Tables the component creates are listed; who reads and writes them comes from `kb_impact`, `kb_contract` and traces.

**`kb_trace(name, repo?, depth=4)`**
- **Root:** accepts `Class#method`, `Class.method`, `mod:func` or a bare method name. It prefers an exact owner, drops test code, and takes up to 4 roots.
- **Walk:** depth-first. Each step records the method, location, how it was reached, and its **effects** (Kafka sends, table reads/writes, task sends, RPC calls, constants used, config read, outside calls).
- **What it follows, in order:**
  1. **RPC:** a CALLS_RPC → the method that SERVES it, in whichever repo. No server gives the gap `unserved_rpc`.
  2. **Kafka:** a produce site in a channel → every consumer method on that channel.
  3. **Task:** a send of a known type or name → the handlers of that TaskType (first 4).
  4. **CALLS:** including library edges into another repo.
- **Pruning:** below depth 2, helper subtrees with no effects are collapsed into `also_calls`. At the depth limit, `deeper: "depth limit reached"`.
- **Order:** nearest first.
- **Example:** `WorkflowManagerTaskHandler#processScaleAppWorkerTask` yields 84 items. It crosses into deployment-mgmt through `GetFbWorkerPodDetails` and `SaveWorkflowManagerRunStatus`, down to `GetFbWorkerPodDetailsUseCase#execute`.

**`kb_impact(name, repo?, depth=4)`**: the reverse of trace.
- **For a Method:** walks incoming CALLS recursively (crossing repos through library edges), and lists ENTERS (which entry points reach it). If the method serves an RPC, it adds every caller of that RPC in every repo and continues from them.
- **For a Table:** every READS, WRITES and DECLARES (migrations with op and column).
- **For an Rpc:** served_by and called_by.
- It does not walk backwards over Kafka or tasks.

**`kb_contract(identifier)`**
- **Rpc:** where declared (request/response), served_by, called_by, plus `server_does` (the first 40 steps of a trace from each server).
- **Message, ConfigKey, Table, Library, TopicKey, Channel:** every declaration and use.
- **`_uses(key)`:** every method in every repo that uses that constant or string, and every deploy file that mentions it. This is the cross-repo join for strings like a task type or an env var.

**`kb_flow(name)`**
- **Takes:** a flow name (`scale-app-worker`), a task name, an fbName or a task type.
- **Returns, in order:**
  1. **Authored hops** from `knowledge/flows/task-flows.yaml`. Each hop is re-checked: its evidence `<repo> <path>:<line>` is mapped to the enclosing method (`symbol`), and `verified` is true if the hop's `shows` token is in that method's source or constants.
  2. Extracted senders and handlers of the TaskType (sends first).
  3. **`entered_from`:** walks callers up from each sender to the entry points that reach it, for example the GraphQL mutation that triggers the send.
  4. Sites that use the name.
  5. The routing row's task name, type and fbName.
  6. Up to 24 method cards for the evidence locations.
- **Gaps:** `stale_authored_step` per stale hop, and always `dynamic_values`.

**`kb_read(path)`**
- An authored page, split into sections.
- For a component page, a **generated header** comes first: live counts of entry points, RPCs, Kafka sites, tables and the indexed commit, with the rule "where the page disagrees, the page is out of date".
- Paths outside `knowledge/` are refused.

**`kb_freshness()`**
- **Per repo:** branch, pinned commit, checkout HEAD, the commits the graph was built from, the version deployed in QA, and the newest `release/vX.Y.Z` in the bare mirror (numeric version sort).
- **Gaps:** one line for each repo that is behind, each mismatch, each failed surface, and each page whose `prose_reviewed_at_commit` is not the current commit.

**Still on the old code path:**
- `kb_overview` returns `knowledge/00-overview.md`.
- `kb_dependencies` needs the newest library versions from JFrog (`graph/library-versions.json`) and the customer repos (`graph/consumer-build-facts.jsonl`), which the graph doesn't hold.

**Command-line access:** `python3 -m query.kb_nav <tool> <arg> [--repo R] [--depth N] [--page P]`. Note that `./e5 kb ...` still runs the **old** tools.

---

## 10. MCP server and plugin

### MCP server (`tools/mcp_server.py`)

- Built on the MCP Python SDK. Each tool is registered with a description that tells the model when to use it.
- stdio by default, launched by `plugin/mcp_launch.sh` → `tools/mcp_launch.sh`. That launcher picks the first Python with the `mcp` package: `.venv-mcp`, then `.venv`, then system `python3`.
- `--http` serves Streamable HTTP. It refuses to start without `E5_MCP_TOKEN` (16 or more characters), and checks the bearer token in constant time. On the installed MCP SDK 1.29 it would fail after the token check: it calls `streamable_http_app(host=…)` (`mcp_server.py:215`), which takes no arguments in 1.x. stdio, which Claude Code uses, is unaffected.
- `--selftest` calls all 10 tools once and estimates their tokens.
- All SQL is parameterised.

### Plugin (`plugin/`)

**Hooks (`hooks/hooks.json`):**
- **SessionStart** (`session_start.py`): injects `knowledge/00-overview.md` and one freshness line. 
- **PreToolUse on Edit|Write|NotebookEdit** (`gate.py`): the edit gate.
  - **In scope:** any file under `<harness>/platform/` or the change-set worktrees (`$E5_TREES`, default `~/.e5/worktrees`).
  - **Allowed** when some `.e5/changesets/<id>/plan.md` has `approved: true`, or an unexpired `./e5 unlock --reason "..."` exists. Unlocks and the edits they allow are logged to `.e5/audit.log`.
  - **Otherwise** the edit is denied with the reason.
  - **The fix:** the old gate returned early for every path inside the harness folder (where `platform/` lives) and read a registry key that no longer exists, so it never blocked anything. `tests/test_gate.py` now proves deny and allow.
  - **Limits:** it reads only `file_path`, so `NotebookEdit` (`notebook_path`) and shell commands are not gated.
- **PreCompact** (`pre_compact.py`): carries the overview and the active change set through a context compaction.

**Finding the knowledge base** (`hooks/e5_root.py`), in order:
1. `$E5_KB_ROOT`
2. `hooks/kb_root.txt`
3. the plugin's parent folders
4. the current directory

The installed plugin is a copy without `tools/`, so the root has to be found.

**Commands:** `/e5-init`, `/e5-sync`, `/e5-feature`, `/e5-bugfix`, `/e5-update-knowledge-base`.

**Skills:**

| Skill | What it does |
|---|---|
| `e5-feature` | **0** intake, two questions: a Confluence page or meeting recordings, and "describe what you want". **1** silent read: `kb_search` first when the request names nothing, then the tools, then the real code under `platform/`; every `gap` is read or named under Assumptions. **2** UX + high-level design gate → `design.md`. **3** blast-radius gate → `blast-radius.md` (callers via `kb_impact`). **4** low-level design gate → `lld.md` + `plan.md` (`approved: false` until the user approves). **5** `e5-implement`. **6** verify, including `tools/scan.py`. **7** `e5-correct` if the knowledge was wrong. All files go under `.e5/changesets/<id>/`. |
| `e5-bugfix` | root cause (`root-cause.md`) → fix and blast radius (`fix-design.md`) → `lld.md` + `plan.md`, each gated; then code with a failing test first. Callers via `kb_impact`. |
| `e5-implement` | one sub-agent per repo in its own git worktree, merge order: contract owner first. **New checklist** before touching a Dockerfile, Helm values or pipeline, `.env`/application config, a migration, a proto or GraphQL schema, a Kafka site or a task value. |
| `e5-audit` (new) | read-only component audit. Builds a worklist from `kb_component` and `kb_freshness` (every entry point, RPC, Kafka site, deploy file, gap), reads each, runs `tools/scan.py` on deploy files, and reports findings with `path:line` plus a coverage list of what was not read. |
| `e5-correct`, `e5-update-kb` | record a correction or onboard a service into the knowledge base |

**Scanners (`tools/scan.py <folder>`):**
- `gitleaks dir --redact=100` (committed secrets)
- `hadolint` (Dockerfiles)
- `kube-linter lint` (Kubernetes and Helm)
- `semgrep scan --config rules/` (known issues)

A scanner not on PATH prints `NOT RUN (not installed)` and never counts as clean. On this machine only semgrep is installed.

---

## 11. Gates (`./e5 check`)

The 12 gates of the old harness still run (`docs/old-harness-technical.md` §9). Two new ones are added:

**`gates/channels.py`** (blocking):
- a channel entry whose key is no longer at any send or listen site (stale declaration)
- a repo that imports a Kafka library (`sinks.yaml: imports`) but produced no PRODUCES or CONSUMES edge, which means an extractor is missing a coding style
- **Ratchet:** unmapped keys not in `gates/baseline/channels-unmapped.txt` fail. `--accept` rewrites the baseline.

**`gates/flows.py`** (blocking):
- every authored hop in `knowledge/flows/task-flows.yaml` is resolved to its enclosing method and must still show its token there
- **Report only:** routing rows in `task-names.yaml` with no extracted handler for any of their identifiers

**Hop format:**

```yaml
- from: workflow-manager
  to: deployment-mgmt
  via: grpc
  carries: getFbWorkerPodDetails
  shows: getFbWorkerPodDetails
  evidence: "workflow-manager src/main/java/com/e5/grpc/WorkflowManagerTaskHandler.java:263"
```

The method anchor is computed, not written in the YAML. A line shift inside the method passes; a hop moved to another method fails. After the 2026-12-08 sync, the old line check flagged 18 hops (16 only shifted) and this gate flagged 2 real changes.

**Blocking vs advisory.**
- Advisory gates describe the platform's own state: library skew, estate drift, semgrep card patterns, unserved RPCs, staleness. They report but don't fail.
- Everything else blocks, because it means the harness is wrong.

---

## 12. Evaluation (`evals/`)

**Question format:**

```
{id, category: surface|chain|deploy|locate, component, question,
 probes: [{tool, arg}], expect: [{fact, all: [...], near_line?}]}
```

**Sets:**
- `evals/ground-truth/*.yaml`: 106 questions, 483 facts.
- `evals/held-out.yaml`: about 50 questions, 154 facts. Written separately, never read while building, protected by sha256 in `evals/results/question-checksums.txt`.

**Scorer (`evals/run.py --harness <root> --adapter v1|v2 [--set held-out]`):**
- Runs each probe through that harness's own query functions. No model is involved.
- v2 follows `next_page` up to `E5_EVAL_PAGES` pages (default 8), and also reads pages a component or contract answer links to.
- v1 is credited with every page its answers link to.
- **A fact is found** when every `all` string occurs, case-insensitive, **in one page of output**. With `near_line`, a number within ±5 must appear within 300 characters of the first string.

**Results (2026-12-08, latest code):**

| | old | new |
|---|---|---|
| held-out | 27/154 (18%) | 111/154 (72%); 107 with word search only |
| build-time | 123/483 (25%) | 307/483 (64%) |
| held-out locate | 0/39 | 36/39 |
| tokens, held-out | ~197k | ~800k all pages; ~279k first page (89 facts) |

A run takes a few seconds. The full report is `evals/REPORT.md`.

**Tests (`python3 -m pytest tests`, 11 tests; `python3 -m pytest tests tools extract` runs all 322):**
- `test_core.py`: ids don't depend on line; `replace` touches only its (repo, surface); the commit cache skips; a failure keeps the old facts.
- `test_gate.py`: the edit gate denies and allows correctly.
- `test_query_smoke.py`: every component answers and pages; every tool runs; the scale-down flow joins sender to handler; freshness flags pin drift.

There is no direct test of link, search or the individual surfaces. All tests pass as of 2026-12-10.

---

## 13. Graph contents today

**Nodes:**

| Kind | Rows |
|---|---|
| Method | 9,400 |
| Message | 1,274 |
| TaskType | 56 |
| ConfigKey | 544 |
| EntryPoint | 468 (grpc 161, graphql 92, rpa-keyword 65, task-handler 40, main 40, …) |
| DeployUnit | 431 |
| Rpc | 168 (8 unserved) |
| TopicKey | 74 |
| Table | 73 |
| Constant | 56 |
| Component | 43 |
| Library | 26 |
| Channel | 11 |

**Edges:**

| Kind | Rows |
|---|---|
| USES | 14,942 |
| CALLS | 13,364 (243 via library) |
| DECLARES | 619 |
| READS_CONFIG | 331 |
| ENTERS | 329 |
| CALLS_RPC | 282 |
| READS | 275 |
| SERVES | 163 |
| SENDS_TASK | 151 |
| WRITES | 143 |
| HANDLES_TASK | 85 |
| PRODUCES | 73 |
| CONTAINS | 35 |
| DEPENDS_ON | 25 |
| CONSUMES | 20 |

**Runs:** 290 (29 repos × 10 surfaces), all `ok`.
- Largest: platform-core (1,772 nodes / 4,944 edges), deployment-mgmt (1,766 / 4,434), interface (1,642 / 1,662).
- rf-fb-base-image yields nothing: its Dockerfile is named `fedora-ver-38-Dockerfile`, which no file rule matches.

---

## 14. Operating it

| Task | Command |
|---|---|
| first-time setup | `./e5 setup`, fill `~/.e5/credentials.md`, `./e5 init` |
| everything | `./e5 sync all` (`--no-fetch` to skip fetching; `--with-build` to compile, +30 min) |
| graph only (about 40 s) | `python3 -m harness.build` |
| graph after changing an extractor | `python3 -m harness.build --force` |
| one repo or surface | `python3 -m harness.build --repo interface --surface tasks` |
| ask a tool | `python3 -m query.kb_nav trace WorkflowManagerTaskHandler.processScaleAppWorkerTask` |
| next page | add `--page <next_page>` |
| what's out of date | `./e5 fresh` |
| move pins to newest releases | `python3 tools/registry_update.py` then `--apply`, then `./e5 sync all` |
| gates | `./e5 check`; one gate: `python3 gates/channels.py` (`--accept` to rebaseline) |
| known issues | `./e5 patterns` |
| scan a change set | `python3 tools/scan.py <worktree>` |
| score | `python3 evals/run.py --harness . --adapter v2 --set held-out` |
| MCP server check | `python3 tools/mcp_server.py --selftest` |
| inside Claude Code | `E5_KB_ROOT=$PWD claude --plugin-dir ./plugin` |

**Troubleshooting:**
- **A surface `FAILED`:** `./e5 fresh` names it. The previous facts are still served. Fix the cause and rerun `harness.build --repo R --surface S`.
- **`kb_search` is word-only:** the embedding libraries are not importable by the Python the MCP server uses. On this machine the system Python lacks `tokenizers` and there is no `.venv-mcp`.
- **Answers look stale after a sync:** restart Claude Code. The MCP server caches the registry, commits and flow files for its lifetime.

---

## 15. Known limits and bugs (with evidence)

**Secrets in platform code.** One platform repo has a GitHub token committed in a workflow file. Anything secret-shaped (GitHub tokens, AWS key ids, Slack tokens, `user:password@` in URLs) is replaced with `<REDACTED>` before it is stored in the graph or the search index (`Store.redact`), and a test checks it.

**Bugs found in review (fixed ones are marked):**
1. **Fixed 2026-12-10:** `./e5 sync all --force` now also forces the graph build.
2. **Fixed 2026-12-10:** TaskType nodes used to pile up on every rebuild (679 rows for 59 ids). The link stage now makes them once each.
3. **Fixed 2026-12-10:** `kb_component` now lists the tables a component creates.
4. **The MCP server's caches** (`lru_cache` on registry, commits, flow files) aren't refreshed after a sync; restart it.
5. **Fixed 2026-12-10:** the GitHub token was a git command-line argument. It now travels in the git process environment (`credentials.git_env()`), with a plain URL.
6. **`--http` transport** breaks on MCP SDK 1.x (§10). stdio is fine.
7. **The old gates still read the branch tip.** `evidence.py` (task-flows) reads `refs/heads/<branch>` in the mirror, not the pinned commit. When a branch moves after indexing, the old line check can fail on code the graph hasn't seen yet.

**Coverage limits by design:**
- **Not compiled:**
  - `var`, chained calls and lambdas → 17,956 unresolved call sites
  - Lombok-generated methods (`TaskInfo.setTaskType`) have no method to join to
  - the library join goes to the **newest release's source**, not the version the caller pins (credential-monitor pins task-sdk-java 0.5.2; the index holds 0.7.7)
  - overloads fan out (73 of 243 library edges)
- **Libraries not in the registry** (`com.e5.common.utils`, which provides `KafkaOutboundEndpoint`) aren't joined. The Kafka and task extractors still catch those calls by API name.
- **Artifact names must match:** rf-fb-worker-core depends on `e5_task_sdk_python` but task-sdk-python publishes `e5-task-sdk-python`, so there are no Python library edges.
- **Tables:** name matching, Java only, read/write decided per method.
- **Deploy files:** generic keys plus notable lines; no Helm object model, no DEPLOYED_AS.
- **Not walked backwards:** impact doesn't reverse over Kafka or tasks. Trace follows the first 4 handlers of a task.
- **C# (ui-synthesizer) and YAML-only (workflow-config)** have no call graph.
- **A task send outside any method** (field initialiser, static block) is dropped.
- **The commit cache ignores extractor code, `sinks.yaml` and the catalog.**
- **Eval matching is per page,** so a fact split across two pages is missed (wf-worker). Reading every page costs about 4× the old harness's tokens.

---

## 16. Questions the team may ask

**Why SQLite, not Neo4j or another graph database?**
- At about 13k nodes and 31k edges, a trace step is a few indexed lookups.
- SQLite gives one file, no server, transactions per (repo, surface), FTS5 search, and room for the vectors in the same file.

**Why not a vector database?**
- 10.7k vectors × 384 dimensions in float16 is about 8 MB. Brute force is one matrix product; an approximate index would add a service for no gain.
- Search is also only for finding a start point. Relations come from the graph, because similarity can't give a complete "who calls this".

**Why not compile and use SCIP, CodeQL or Joern?**
- Measured at most 1.4% more resolvable call sites, for about 30 minutes per sync.
- CodeQL's licence excludes private code.
- Compiling stays available with `--with-build`.

**How can you follow a call into a library without compiling it?**
- The library's own repo is indexed from source.
- The caller's receiver type comes from declarations.
- The build file says which repo publishes that library.
- The link stage matches class name plus method name (§7).

**Kafka topic names are injected at deploy time. How do you join producer to consumer?**
- The per-service config key is extracted at each send and listen site.
- `catalog/channels.yaml` declares which keys mean the same channel. A gate fails when a declared key disappears, when a Kafka-using repo yields no site, or when a new key is not declared.
- Topic values are never stated as fact.

**What if a task name is only known at run time?**
- It becomes `TaskType::dynamic` with the expression recorded, and `kb_flow` always lists `dynamic_values`. It isn't guessed.
- Values passed through parameters are followed up to 3 callers.

**What happens when an extractor crashes on one repo?**
- That (repo, surface) is marked failed with the traceback, and its previous facts are kept. Everything else builds.
- The build exits 1, and `kb_component` and `kb_freshness` show the failure.

**What if the process is killed mid-build?**
- Each (repo, surface) write, the link stage and the FTS rebuild are single transactions.
- Embeddings commit per 32 rows and resume, because keys are content hashes.

**How do you stop stale line numbers making pages wrong?**
- Ids carry no line numbers.
- Authored flow hops are checked by enclosing method, not by line.
- Pages record the commit they were last read against, and `kb_freshness` lists those to re-read.
- Counts live in the generated header of `kb_read`, not in prose.

**How big is an answer?**
- At most about 3,500 tokens per page, with `next_page`.
- Trace collapses helper subtrees with no effects.
- Nothing is cut silently.

**How do I add support for a new way of sending to Kafka? A new repo? A new kind of fact?**
- New way of sending to Kafka: one row in `extract2/sinks.yaml`. The coverage gate tells you which repo needs it.
- New repo: one `registry.yaml` entry and a catalog component.
- New kind of fact: one line in `model.py`, and a new `@surface` function if it needs an extractor.
- New known issue: a semgrep rule in `rules/`.

**Is it safe to expose the MCP server?**
- stdio by default.
- HTTP requires a bearer token of 16 or more characters, checked in constant time.
- `kb_read` refuses paths outside `knowledge/`.
- SQL is parameterised.
- No credential is stored in the graph; config facts are key names only.

**Can the agent change platform code on its own?**
- No. The PreToolUse hook denies edits under `platform/` and the worktrees until a human sets `approved: true` in the change set's plan.
- The escape hatch, `./e5 unlock --reason`, expires and is logged.

**How do you know the 72% isn't overfitted?**
- The held-out set was written separately and never opened while building, and its checksum is recorded.
- The scorer is deterministic, with the same matcher for both harnesses.
- The old harness is given every page its answers link to.

**What doesn't the score measure?**
- What an agent does with the answers. The agent-level test (six tasks run headless with each plugin, graded independently) hasn't been run.
