---
type: platform-thinking
name: Capability design checklist
provenance: derived from principles.md
status: DRAFT, awaiting owner review
verified: 2026-12-14
---

# Capability design checklist

Fill this in for every design that changes what a consumer provides, gets back, configures
or is allowed to do. Copy the table into `design.md` under the heading "Platform thinking".

How to answer:
- **pass**: say how, in one line, with the code or design reference.
- **fail**: change the design until it passes.
- **owner decision**: you cannot settle it from the requirement or the code. State the
  options and a recommendation and ask the owner. Do not choose.
- **n/a**: only with a reason.

An empty answer, or "pass" with no explanation, counts as fail.

| # | Question | Rule |
|---|---|---|
| 1 | Who is the consumer, and through which existing surface do they use this? | [consumers](consumers-and-responsibilities.md) |
| 2 | What is the general capability, and what two other needs would it also serve? | 3 |
| 3 | Does the platform assume any business knowledge to do this? Should the platform perform the action, or carry an action the consumer defines? | 2, 3 |
| 4 | For each setting: who knows its right value, and is it on that side? | 2 |
| 5 | Does any setting or behaviour belong to a team other than the one asking? Who approves it? | 2 |
| 6 | For each input: what are the bounds, and where does the platform enforce them? | 1 |
| 7 | What is the worst one call, or many calls, can do, and to whom? | 1 |
| 8 | Who may call it, and where is that checked? | 1 |
| 9 | What happens with no configuration? Is that the safe choice? | 5 |
| 10 | Do the names, identifier fields and error style match existing surfaces? | 6, [conventions](current-conventions.md) |
| 11 | Is every invalid input rejected before any side effect, with a message that says what to change? | 7 |
| 12 | What happens if the request is repeated, or arrives while the first is running? | 8 |
| 13 | What happens to work already in flight? | 4 |
| 14 | How does the consumer see progress, the result and the failure reason? | 10 |
| 15 | Does a consumer who changes nothing keep working, including on older library versions? | 9 |
| 16 | Does the contract show any internal name or mechanism? | 11 |
| 17 | Is the contract written: inputs, outputs, defaults, errors, limits, lifecycle, one example? | 4 |

## Review of the checklist itself

When the product owner corrects a design for a reason this checklist did not prompt, add a
question here. That is how the platform's way of thinking is taught.
