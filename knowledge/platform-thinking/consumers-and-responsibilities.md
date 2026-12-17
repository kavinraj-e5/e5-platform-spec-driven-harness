---
type: platform-thinking
name: Who consumes the platform, and which side owns each responsibility
provenance: owner statements (session 2026-12-14) and context/company-and-teams.md
status: DRAFT, awaiting owner review
verified: 2026-12-14
---

# Consumers and responsibilities

The teams and what each uses are listed in
[company-and-teams](../context/company-and-teams.md). This page adds what matters for
design: what each consumer knows, what they should decide, and what they must never have
to do.

## The dividing rule

> **A decision belongs to the side that has the knowledge to make it.**
> Consumers have business knowledge. The platform has technology knowledge.

- If the right value depends on the business process, the consumer sets it, and the
  platform gives them a clear, bounded way to do so.
- If the right value depends on how the platform works inside, the platform sets it, and
  the consumer never sees it.
- If the platform would have to guess business intent to act, the design is wrong: hand
  that step to the consumer through a defined extension point.
- If the consumer would have to write technology code (storage, messaging, conversions,
  orchestration engine details) to use the capability, the design is wrong: the platform
  does that work.

## The consumers

| Consumer | They know | They should decide | They must never need to |
|---|---|---|---|
| Workflow team | the business process: its steps, order, waiting, what to do when a step fails | business behaviour, business timing, their own data and state shape, business clean-up | write persistence, messaging, engine or protocol code; know which subsystem does what |
| App team | the target application and how to automate it | what a function block does, its inputs and outputs, its business failures | handle task transport, queueing, scaling, or credentials distribution |
| Support | what is running for a client and what the client needs now | when to act on a running workflow or app, within the actions offered | call services directly, know internal ids, or fix state by hand |
| DevOps | environments, capacity, cost | environment values, capacity ceilings | understand workflow business logic to deploy safely |
| Credential management | the credential pool and its rules | how credentials are shared | know how workers scale |
| Automation Hub / Neos | what users need to see and do | presentation | reconstruct state from raw internal events |

The table is a starting point, not a complete list. When a design does not fit a row, ask
the product owner; do not stretch a row.

## Questions to settle for every capability

1. Who is the consumer? Name one row. If there are two, design each one's part separately.
2. Through which surface do they reach it (SDK, config, API, Neos)? Use the one they
   already use.
3. For each setting and each step: who has the knowledge? Put it on that side.
4. What can this consumer do with it that would hurt another consumer or the platform?
   (See [principles](principles.md) rule 1.)
5. Does a setting belong to a different team from the one asking? Then that team's owner
   approves it.
