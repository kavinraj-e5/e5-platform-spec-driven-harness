# qa

| Folder | What | In this repository? |
|---|---|---|
| `suite/` | the QA team's container suite (`element5inc/e5-platform-support-suite`, branch `subsystem-automation`), fetched by `./e5 sync all` or `./e5 qa suite` | no (ignored) |
| `additions/<name>/` | what the harness has written for the suite and upstream has not merged yet: `src/` (scenarios), `services.yaml` (a service entry), `class-map.json` (report mapping), `original.patch` (the full change, for the pull request) | yes |

`suite/` is on a local branch `e5-harness`: the upstream tip plus the additions. Run the
suite only through `./e5 qa gradle`. How to use it: `knowledge/quality/test-tooling.md`.

When upstream merges an addition, delete its folder here.
