# quality

How a change to the platform is tested before it ships. The code cannot tell you this. It is
the method the QA stage of `/e5-feature` and `/e5-bugfix` follows, run by the internal
`e5-qa` skill.

| Read | When |
|---|---|
| [test-strategy](test-strategy.md) | first: the test levels, when each runs, what "passed" means, the defect loop |
| [test-case-design](test-case-design.md) | before writing any test case: how cases are derived from the story and the functional story, and how a question is raised |
| [test-tooling](test-tooling.md) | before running anything: the commands, the container suite, the environment suite, what each repo has today |

Three rules hold everywhere:

1. **QA's cases come from functional information only:** the story and the approved
   functional story + UX. Never from the HLD or the code. A test derived from the design or
   the code can only confirm it.
2. **Questions come before design.** Every question, functional and technical, is written
   to one file and answered by the team before the functional story is approved.
3. **Nothing ships on an unaccepted QA result.** The push is blocked until the user accepts it.
