# Failure modes

Last updated: 2026-12-25 · Tags: **[Seen]** happened and was fixed · **[Designed]** handled by design and tested, not yet seen in the field · **[Unverified]** the handling has not met the real thing

One entry per failure: cause, how it was detected, what the fallback did, what changed. Seen failures come from building and rehearsing; the first real event will add to this log. Retry numbers in `apps/api/src/workflow/retry.py` are revised from it.

## Seen

### A dry-run event called the real model [Seen, 2026-12-25]
- **Cause:** the planner ran at event creation with the configured provider even when the event was a dry run, so a rehearsal would have spent free-tier quota and sent brief text to the provider.
- **Detected by:** the rehearsal test, which installs a provider that records every call and fails the test if it is used.
- **Fallback:** none; this was a leak, not a handled failure.
- **Changed:** a dry-run event's plan now comes from the rule (`routes/events.py`), and every agent task of a dry-run event uses the fixture provider (`workflow/runner.py`). The rehearsal test runs for all three event types, online and offline.

### Checklist audit trigger built an array literal from text [Seen, 2026-12-24]
- **Cause:** in PL/pgSQL, `changed || 'due'` was parsed as an array literal and failed at runtime.
- **Detected by:** the integration test that changes an item's due date.
- **Fallback:** none; the edit was refused with a database error.
- **Changed:** migration 0007 uses `array_append`.

### A render task read the wrong helper-job state after a requeue [Seen, 2026-12-25]
- **Cause:** after a silent claim was requeued by the tick, the task stayed `running` while its job was `queued`, so the event page said nothing was waiting.
- **Detected by:** the silent-helper integration test.
- **Changed:** `helper_service.reconcile` runs on every tick and brings the task back to `blocked_on_helper`, or to `failed` once the job has used its attempts.

## Designed, tested, not yet seen

### The AI provider is down, rate-limited or returns an unusable draft [Designed]
- **Detected by:** `ProviderError`, or a draft that fails its checks (length, links, invented numbers).
- **Fallback:** the task uses the template (letter text, poster defaults, channel copy) and the artifact is marked `source = rule`. Nothing blocks. The usage page shows the fallback rate per agent.
- **Revisit when:** the fallback rate on real events is above a few percent; that means the prompt or provider is the problem.

### The planner proposes an invalid plan [Designed]
- **Detected by:** the validator (unknown task type, missing dependency, cycle, missing required task).
- **Fallback:** the plan is discarded unseen and the default plan is used; the page says it was made by rule.

### The helper is offline, asleep or out of date [Designed]
- **Detected by:** the heartbeat. After 2 minutes without one the event page says the helper is offline; a job waiting more than 15 minutes adds a warning. A helper below the minimum version gets a 426 and the page says it needs updating.
- **Fallback:** jobs stay queued; nothing is lost. Portal registration can be done by hand from `/events/{id}/portal`.

### The helper crashes or its laptop sleeps mid-job [Designed]
- **Detected by:** no job heartbeat for 10 minutes (the tick), or an error report from the helper.
- **Fallback:** the job is requeued; after 3 attempts the job and its task fail visibly. Only the error's class name is stored, never its text.

### A brief edit lands while artifacts are approved [Designed]
- **Detected by:** the `brief_version` bump.
- **Fallback:** affected artifacts become stale and their approvals void; the lead confirms the list before saving; nothing stale can be sent (`outbound.send` refuses it).

### Two requests race to send or claim the same thing [Designed]
- **Fallback:** the outbound key `event:artifact:channel` is unique, so a retry cannot double-post; helper jobs are claimed with `FOR UPDATE SKIP LOCKED`.

## Unverified

### The portal form changed, or the selectors are wrong [Unverified]
- **Why unverified:** the real TinkerHub portal has not been inspected; the selectors in `apps/helper/portal.example.json` are placeholders, and the code has only met a local fake page.
- **Expected detection:** a field that cannot be found is not filled; if the lead never reaches the confirmation element the job reports `submitted: false` and the task needs the lead; a differing read-back names the fields.
- **Fallback:** the manual copy-and-paste screen and "I registered it myself".
- **Before relying on it:** one supervised session on the real form, and TinkerHub's permission for automated access.

### Supabase Storage, Langfuse, Sentry and a real model [Unverified]
- All four are implemented behind interfaces and tested against fakes; none has talked to a live account. The first deploy should be watched for: storage `401`s (wrong key or a public bucket), dropped Langfuse batches, and the Sentry event count in the first minutes.
