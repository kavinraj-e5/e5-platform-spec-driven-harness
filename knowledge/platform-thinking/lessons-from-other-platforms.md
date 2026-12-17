---
type: platform-thinking
name: What other platforms do, and which principle each practice supports
provenance: public documentation, fetched 2026-12-14 by a research agent; practices are paraphrased, not quoted
status: background reading; the rules are in principles.md
verified: 2026-12-14
---

# Lessons from other platforms

Each practice below was read from the linked page and is paraphrased. The number in
brackets is the rule in [principles](principles.md) it supports. Read this page for the
reasoning behind a rule or for a model to copy; the rules themselves are in `principles.md`.

## AWS

- **Service Quotas.** Every service publishes a default for each limit and says whether it
  can be raised. Limits are scoped (account, region, resource). Raising one is a reviewed
  request, and the consumer can see their usage against the limit. [1]
  https://docs.aws.amazon.com/servicequotas/latest/userguide/intro.html
- **Shared responsibility model.** The split between what AWS does and what the customer
  does is written down, and it moves with how much the service abstracts. [2]
  https://aws.amazon.com/compliance/shared-responsibility-model/
- **Least privilege and permission boundaries.** Grant only what a task needs; a boundary
  caps what a delegated party can grant to others. [1]
  https://docs.aws.amazon.com/IAM/latest/UserGuide/best-practices.html
- **Idempotent APIs.** The caller supplies a request token as part of the contract. A retry
  gets an equivalent answer. The same token with different parameters is rejected, not
  guessed at. [8, 7]
  https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/
  https://docs.aws.amazon.com/ec2/latest/devguide/ec2-api-idempotency.html
- **SDK retry behaviour.** A sensible default (a few attempts, backoff with jitter), a
  client-side retry budget so clients cannot overload the service, and a fixed order of
  override: code, environment, file, default. [5, 1, 11]
  https://docs.aws.amazon.com/sdkref/latest/guide/feature-retry-behavior.html
- **Waiters and paginators.** The SDK owns the polling loop and the page-token loop, so the
  consumer does not write them. [11, 5]
  https://docs.aws.amazon.com/sdk-for-java/latest/developer-guide/waiters.html
- No published list of "AWS SDK design tenets" was found. Do not cite one.

## Spring Boot

- **Opinionated, then out of the way.** Defaults work out of the box; when the developer
  defines their own piece, the default for that piece backs off and the rest stays. [5, 3]
  https://docs.spring.io/spring-boot/index.html
  https://docs.spring.io/spring-boot/reference/using/auto-configuration.html
- **Starters.** One dependency brings a tested, compatible set, with uniform naming. [5, 6, 11]
  https://docs.spring.io/spring-boot/reference/using/build-systems.html
- **Typed, validated configuration.** Configuration binds to typed classes and is validated
  at start-up, with a documented order across sources. [4, 7, 1]
  https://docs.spring.io/spring-boot/reference/features/external-config.html
- **Failure analyzers.** A start-up exception becomes a description plus an action to take. [7]
  https://docs.spring.io/spring-boot/how-to/application.html
- **Deprecation with a migration aid.** Deprecated items are kept for a stated period, and a
  tool reports renamed properties at start-up and maps them for a while. [9]
  https://github.com/spring-projects/spring-boot/wiki/Deprecations

## Kubernetes

- **Desired state and observed state.** The consumer writes what they want (`spec`); the
  system reports what is (`status`). Defaults never override a value the user set. Every
  error has one shape with a machine-readable reason and a human message. [4, 6, 7, 10]
  https://github.com/kubernetes/community/blob/master/contributors/devel/sig-architecture/api-conventions.md
- **ResourceQuota and LimitRange.** An administrator caps total use per namespace and sets
  a default, minimum and maximum per object. A request over the limit is rejected at
  admission with a message naming the constraint. [1, 5]
  https://kubernetes.io/docs/concepts/policy/resource-quotas/
  https://kubernetes.io/docs/concepts/policy/limit-range/
- **Admission policy.** Validation runs before anything is stored, and operators add rules
  without changing the core. [1, 7, 3]
  https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/
- **Stability tiers and deprecation policy.** Alpha, beta and stable carry different, stated
  guarantees, so a feature can ship early without a permanent promise. [9]
  https://kubernetes.io/docs/reference/using-api/deprecation-policy/

## Stripe

- **Idempotency keys** on every write; a mismatch in parameters is an error. [8]
  https://docs.stripe.com/api/idempotent_requests
- **One error object everywhere:** a type, a code for programs, a message for people, the
  field at fault, a documentation link, and a link to the caller's own request log. [7, 6, 10]
  https://docs.stripe.com/api/errors
- **Versioning.** A consumer stays on the version they started with until they choose to
  move; additive changes are safe; breaking changes are isolated behind versions. [9]
  https://stripe.com/blog/api-versioning

## Azure SDK guidelines and Google API Improvement Proposals

- **Azure SDK principles:** idiomatic, consistent, approachable, diagnosable, dependable.
  Breaking changes are treated as more harmful than most features are helpful. [5, 6, 7, 9, 10]
  https://azure.github.io/azure-sdk/general_introduction.html
- **Resource-oriented design:** a small set of standard operations; custom ones only where
  they do not fit; every resource can be read back to confirm state. [3, 6, 10]
  https://google.aip.dev/121
- **Errors** carry a machine-readable reason so clients never parse text. [7] https://google.aip.dev/193
- **Compatibility:** adding is allowed; removing, renaming, adding a required field or
  changing a default is breaking. [9] https://google.aip.dev/180
- **Request id** for safe repeats. [8] https://google.aip.dev/155

## Temporal

- The developer writes the business sequence; the engine owns durability, retries and
  recovery. [2, 11] https://docs.temporal.io/workflows
- **No default where none is safe.** The caller must state how long an activity may take;
  the request is rejected without it, because only the caller knows. This is the limit of
  "works with no configuration". [2, 5]
  https://docs.temporal.io/encyclopedia/detecting-activity-failures

## Platform as a product

- **Team Topologies.** A platform exists to reduce the load on the teams that use it; build
  the thinnest platform that does so. [11, 3] https://teamtopologies.com/key-concepts
- **CNCF platforms white paper.** Platform as a product; consistent experience;
  documentation and ready-made starting points; self-service; secure by default; consumers
  do not operate what the platform offers. [4, 5, 6, 10, 11]
  https://tag-app-delivery.cncf.io/whitepapers/platforms/
- **Pit of success.** Design so that consumers fall into the right practice; if they fail,
  the design is at fault. [5] https://blog.codinghorror.com/falling-into-the-pit-of-success/
- **Hyrum's law.** Whatever consumers can observe, someone will depend on. Keep the
  observable surface small and treat it as contract. [9, 11] https://www.hyrumslaw.com/
- **Mistake-proofing (poka-yoke).** Prefer a design that makes the mistake impossible over
  one that detects it afterwards. [1, 7] https://en.wikipedia.org/wiki/Poka-yoke (secondary source)

## What the research changed in the principles

- Rule 1 gained per-consumer limits, least access, and a visible, defined way to ask for more.
- Rule 3 gained "thinnest that serves the need" and "replace one part without leaving the rest".
- Rule 5 was narrowed: no default where only the consumer knows the value.
- Rule 9 gained "a shipped default is contract" and stability marking.
- Rule 11 was narrowed: hide operation, not diagnosis.

## Not covered

Test support for consumers (sandboxes, test modes) was not researched. The Netflix
"paved road" articles could not be fetched and are not cited.
