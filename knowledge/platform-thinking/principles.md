---
type: platform-thinking
name: Principles for designing a platform capability
provenance: owner statements (session 2026-12-14) generalised; supported by the sources in lessons-from-other-platforms.md
status: DRAFT, awaiting owner review
verified: 2026-12-14
---

# Principles

Read these before drafting any UX. Each rule has the questions it makes you ask. Answer the
questions in the design; a rule you cannot answer is an open point, not a pass.

Rules 1 to 3 come first because they are the ones most often missed. They are the platform
owner's own.

## 1. Design against misuse

Consumers will use a capability in ways nobody planned: by mistake, in a hurry, or because
it was the quickest way to get something done. The platform is shared, so one consumer's
mistake can become everyone's outage.

**Rule:** every input a consumer controls has a bound, and the platform enforces it. A
limit that exists only in documentation is not a limit.

Ask:
- What happens at the largest value this input accepts? At zero? At a negative or empty value?
- What happens if it is called a thousand times in a minute, or twice at the same moment?
- What does one call cost in shared resources (compute, queue space, credentials, money)?
- What is the most damage one call can do, and to whom? Only the caller, or others too?
- Where is the limit enforced, who may raise it, and how?
- Can someone use this to get around a control that exists elsewhere?
- Who is allowed to call it? Is that checked, or assumed? Give the least access that does the job.
- Can one consumer's use starve or slow another consumer? Limits are per consumer, not only per call.
- Can the consumer see how close they are to the limit, and is there a defined way to ask for more?

A violation looks like: a numeric input with no maximum; a bulk action with no scope; a
limit checked only in the UI; an action any team can run on another team's deployment.

## 2. Put each responsibility with the side that has the knowledge

**Rule:** the consumer owns business decisions; the platform owns technology work. Expose a
setting only when the consumer is the one who knows its right value.

Ask:
- For each setting: who knows the right value, and why them?
- Is the platform guessing something only the business knows? Hand it to the consumer.
- Is the consumer doing work only the platform understands? Take it back.
- Does the consumer have to learn an internal concept to use this? Then it is leaking.
- Does this setting really belong to a different team from the one asking for it?

A violation looks like: a platform-internal tuning value exposed as consumer config; a
business rule hard-coded in a platform service; a consumer writing storage or messaging
code to complete a platform feature.

See [consumers-and-responsibilities](consumers-and-responsibilities.md).

## 3. Provide a capability, not a shortcut

A requirement usually arrives as one specific outcome. The quick design does exactly that
outcome inside the platform. It works once, and then the next variation needs another
change, and the platform ends up making decisions it has no knowledge to make.

**Rule:** find the general capability the requirement is an instance of. Provide that, and
define how consumers use it. Where the consumer knows something the platform does not (what
must happen before, after, or instead), leave that step to them through a defined extension
point.

Ask:
- What is the general capability behind this request? What are two other requests it would
  also serve?
- If the platform does this directly, what business knowledge is it assuming?
- Should the platform perform this action at all, or should it carry an action the consumer
  defines? When what must happen depends on the business process, the platform provides the
  way to define, trigger and track the action, and the consumer writes what it does.
- What does the consumer need to do around this action that the platform cannot know?
- Is there an existing capability this should extend instead of a new one beside it?
- Is the general form still small? Generalise the shape, not the scope: do not build
  options nobody asked for. The platform should be the thinnest one that serves the need.
- Can the consumer replace the platform's default behaviour for one part without giving
  up the rest?

A violation looks like: a platform operation that force-completes a business action with no
chance for the consumer's own clean-up; a new special-case path beside an existing general
mechanism; an enum value or column reused to avoid proper modelling (philosophy rule 6).

## 4. Define how it is used

A capability without a defined way of use is not finished.

**Rule:** every capability has a written contract.

State:
- inputs, with type, bounds and default
- outputs, and when they become available
- errors, each with its cause and what the consumer should do
- limits and who can change them
- lifecycle: states, what happens to work already in flight, how it ends
- who may call it
- one minimal working example
- for a long action: a way to read the current state, separate from the request that asked for it

The written contract and the example are part of the capability, not something added later.

## 5. Make the right way the easy way

**Rule:** the simplest use is the safe and correct one. Give a safe default wherever one
exists. Where only the consumer can know the value, there is no default: make them choose,
and reject the request if they do not. Advanced options exist but do not have to be
understood first.

Ask:
- What does a consumer get if they configure nothing? Is that safe?
- How many things must they learn before the first success?
- Is the unsafe option harder to reach than the safe one?
- If the consumer sets their own value, does the platform default step aside cleanly?
- When the same setting can come from several places, is the order of precedence stated?
- Is there a value here that has no safe default? Then it must be required, not guessed.

## 6. Be consistent

**Rule:** the same idea has the same name, the same shape and the same error style on every
surface. Check [current-conventions](current-conventions.md) before naming anything.

Ask:
- Does this idea already exist on another surface? Use its name and its identifier fields.
- Would a consumer who knows one platform operation guess how this one works?

## 7. Fail early, with an error the consumer can act on

**Rule:** validate at the entry point, before any work starts. The error is in the
consumer's terms, says what was wrong, and says what to change.

Ask:
- Can every invalid input be rejected before a side effect happens?
- Does the message name the field, the value received and the allowed range?
- Does it avoid internal names (services, tables, topics) the consumer never sees?
- Is a configuration mistake caught at build or deploy time instead of at run time?

## 8. Safe to repeat

**Rule:** say what happens when the same request arrives twice, and design so that the
answer is harmless.

Ask:
- If the consumer retries after a timeout, does the action happen twice?
- What happens when the same action is requested while the first is still running?
- Can the consumer tell "already done" from "failed"?

## 9. Do not break existing consumers

**Rule:** a consumer who changes nothing keeps working. Changes are additive by default.
When that is impossible, there is a version, a migration path and a warning period.

Ask:
- Which consumers use this today, and at which library version?
- What happens to a consumer on an older version when this ships?
- Is a new field optional with a default that keeps the old behaviour?
- Does this change an existing default? A shipped default is part of the contract; changing
  it is a breaking change.
- Consumers come to depend on anything they can observe (message text, ordering, timing).
  Is this change altering something observable?
- Is the capability new and likely to change? Say so: mark it as not yet stable instead of
  making a promise the platform cannot keep.

## 10. Every capability can be observed

**Rule:** the consumer can see the state, the progress and the reason for failure without
asking the platform team.

Ask:
- After calling it, how does the consumer know it worked?
- For a long action: where is the status, and what are its values?
- When it fails, is the reason visible to the consumer in their terms?
- Is the action recorded (who, what, when) where it needs to be?
- Does an error carry a reference the consumer can give to the platform team to find the
  same event?

## 11. Hide the mechanics

**Rule:** consumers never see transport, storage or orchestration details
(philosophy rule 7). Hide how the platform operates, not the diagnosis: the consumer still
gets the state and the reason (rule 10). If an internal change would force consumers to change, the boundary is
in the wrong place.

Ask:
- Could the platform replace the technology behind this without the consumer noticing?
- Does any name in the contract come from an internal component?

## When rules pull against each other

- Bounded (1) against flexible (3): give the capability, and bound it. A general capability
  with no limits fails rule 1; a safe one that only fits one case fails rule 3.
- Simple (5) against complete (4): the contract is complete; the first use is simple.
  Defaults carry the difference.
- If two rules still conflict, it is an owner decision. State both options and what each
  means for the consumer, recommend one, and ask.
