---
type: platform-thinking
name: Platform vision and the standard a capability must meet
provenance: owner statements (platform owner, session 2026-12-14), drafted by the harness
status: DRAFT, awaiting owner review. Correct this page before relying on it.
verified: 2026-12-14
---

# Vision and standards

## What the platform is

The platform is a product. Its users are other teams: the workflow team, the app team,
support, DevOps, credential management, and the Automation Hub (see
[consumers-and-responsibilities](consumers-and-responsibilities.md)). They build and run
automation on it. They did not build it, and they should not need to understand how it
works inside.

## What it aims to be

The goal is the experience of a mature SDK, such as the AWS SDK or Spring Boot:

- a consumer finds a capability, reads how to use it, and uses it without asking the
  platform team
- the common case works with little or no configuration
- a mistake is caught early and the error says what to change
- nothing a consumer does through the platform can harm the platform or another team
- a capability added today still works after the next platform release

## The standard: when is a capability ready

A capability is ready to ship only when all of these are true. Each links to the rule in
[principles](principles.md).

1. It is a capability, not a one-off answer to one request (rule 3).
2. It names its consumer and gives that consumer only decisions they have the knowledge to
   make (rule 2).
3. Every input the consumer controls has a bound that the platform enforces (rule 1).
4. Its way of use is written down: inputs, outputs, defaults, errors, limits, who may call
   it (rule 4).
5. It follows the names, shapes and error style of the surfaces that already exist (rule 6).
6. The consumer can see what it did and why it failed without the platform team (rule 10).
7. It does not break a consumer who has not changed anything (rule 9).

## What the platform will not do

- Take a shortcut because the clean design is harder (philosophy rule 6).
- Push technology work onto a consumer to save platform effort.
- Decide a business question on a consumer's behalf.
- Ship a setting with no limit, or an action with no defined effect on work in flight.

## Who decides

The product owner decides how a capability feels to its consumer. The agent proposes and
shows its reasoning against the checklist. Where the checklist says "owner decision", the
agent asks; it does not choose.
