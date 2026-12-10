# Evals: is the harness right about the platform?

Ground truth is written from the CODE under `platform/`, before the harness is asked, and is
the same for every harness version. `e5 eval` asks each question through the harness's own
tools and checks the expected facts are in the answers.

## Question format (`ground-truth/*.yaml`, `held-out.yaml`)

```yaml
- id: wm-chain-01                  # unique
  category: surface | chain | deploy | locate
  component: workflow-manager      # catalog component the question is about
  question: One sentence, as an engineer would ask it.
  probes:                          # what an agent would ask the harness; tool-neutral
    - {tool: component, arg: workflow-manager}
    - {tool: trace, arg: "ScaleAppWorkerService#sendRedeployTask"}
  expect:                          # one entry per fact; each is found or not
    - fact: sends TaskCreate to the task-manager inbound topic
      all: [ScaleAppWorkerService.java, TaskCreate]
      near_line: 572               # optional
  evidence: [platform/subsystems/workflow-manager/src/main/java/com/e5/service/scaling/ScaleAppWorkerService.java:572]
```

Probe tools: `component` (a component name), `trace` (Class#method or function), `contract`
(an RPC, message, table, topic or config key), `flow` (a task name), `impact` (a method,
contract or table: who reaches it), `search` (plain words), `read` (a knowledge page path is
NOT allowed here: pages are what is being tested).

A fact is found when every string in `all` occurs (case-insensitive) in the output of one
probe. So `all` holds only identifiers that come from the code: file names, class, method,
RPC, table, topic-key and constant names. Never prose, never a page's wording.
`near_line`, when given, must appear within 5 lines in that same output.

`held-out.yaml` is written by a separate reviewer and is not read while the harness is built.
