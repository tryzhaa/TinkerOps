# Agents and AI usage (includes evaluation)

Last updated: 2026-10-05 · Tags: **[Decided]** **[Open]** **[To verify]**

## Summary (plain language)
Five agents in month one. The **command box** turns a sentence into a brief. The **planner** proposes which jobs this particular event needs, from a fixed menu, for the lead to approve. Three **specialists** write the copy, choose the poster's layout and colour, and word the letter's extra details — each with its own prompt and its own small set of tools. The **brainstorming agent** and **knowledge assistant** come later.

Three things keep this cheap and safe. Many steps are mostly fixed templates, so the free AI tier is used as little as possible — the base letter needs no AI call at all. A model may only ever **pick from an enumerated list**, never invent an action. And every agent's output passes a human approval gate before anything is built on it or published. All AI code talks to one adapter, so the model can be swapped.

## Hard rules [Decided]
1. **Never put personal data in a prompt.** The free tier's terms say content is used to improve Google's products and human reviewers may read it (checked 2026-10-03). No student emails, no feedback text with names, no OTPs, no keys. Treat every prompt as if it could be read by a stranger.
2. AI output is **never trusted to act**: it is parsed into a typed structure, validated, then passed through the approval gate.
3. Dates are resolved by **code**, not by the model ("next Friday" → a date with the chapter timezone).
4. **Tracing is two-level.** Every *event run* opens one Langfuse root trace; every AI call is a generation nested inside it with prompt id and version, latency, tokens and the outcome (approved, edited, rejected). A per-call trace with no parent is a bug — see Tracing below.
5. **An agent plans; code executes.** Model output may select from an enumerated catalogue and may propose an order of work. It never invents an action, and it never executes one.

## Model adapter [Decided: model-agnostic; provider Open]
One interface in `apps/api/ai/`:
- `generate(messages, tools=None, schema=None, vision=False) -> Result`
- Provider config by environment variable; capability flags per provider (`tools`, `json_schema`, `vision`).
- Providers to evaluate: a Gemini free-tier model (candidate), an open-model host with a free tier (candidate). **[Open: provider]**, chosen after running the first golden scenarios against two or three candidates (see Evaluation section below).
- A vision-capable option is required for later timetable photos. [Decided]
- Rate-limit handling: central queue, backoff, response caching for identical prompts, and a visible "AI limit reached, try later or edit by hand" state. Free-tier limits are shown in AI Studio, not in docs **[To verify]** at build time.

## Prompt management [Decided]
Prompts are files in `apps/api/prompts/<name>.md` with a front-matter `id` and `version`. Code never builds prompts from scattered strings. Changing a prompt triggers the eval workflow.

## Agent 1: Command box (month one)
**Job:** turn an instruction like "Study jam on Git, next Friday 3pm, Lab 2, mentor Arjun" into a complete brief, and apply follow-up edits.
**Pattern:** tool-calling loop with a hard step limit (e.g. 6).
**Tools:**
| Tool | Does | Deterministic? |
|---|---|---|
| `resolve_date(text)` | "next Friday 3pm" → timestamp in chapter timezone | Yes (code) |
| `lookup_mentor(name)` / `lookup_venue(name)` | match against directory names and aliases | Yes |
| `get_brief(event_id)` | current brief | Yes |
| `propose_brief(patch)` | validate and stage a brief or a patch | Yes |
| `ask_user(question, fields)` | return a clarifying question | Yes |
**Behaviour** [Decided]:
- Required fields (all): title, type, date and time, venue or online link, mentor, budget, target departments and years. The agent asks **only** for what is missing or ambiguous, ideally in one question that lists everything missing.
- A follow-up such as "move it to 4pm" produces a **patch**; only the named field changes.
- Unknown mentor or venue: ask whether to add it to the directory or store as free text; never silently invent.
- Never guesses a missing required value.
- The completed brief is shown for confirmation before the event is created.
- Timetable-conflict checks are a later feature (`features/timetable-scheduling.md`); stubbed in month one.
**Input:** typed text or browser speech recognition output. Voice is just text by the time it reaches the agent. [Decided]

## Agent 2: Planner (month one) [Decided 2026-10-05]
**Job:** once the brief is confirmed, propose the **task graph** for this event — which jobs it needs, in what order — instead of the code assuming a fixed one.

**Why it exists:** the stage order is fixed, but which *tasks* an event needs is not. An online event needs no principal's letter; a talk may not warrant a LinkedIn post; a time-only brief change needs a re-render, not a fresh layout decision. All of that was previously hardcoded or handled by the blunt staleness rule.

**Pattern:** one call, structured output, no loop. It is the coordinating agent, but it coordinates by proposing a plan, not by calling other agents at run time.

**Output:** a list of `(task_type, stage, depends_on, due_offset)`.

**The catalogue is the safety rail** [Decided]: `task_type` must be a member of an enumerated catalogue defined in code (`apps/api/workflow/task_catalogue.py`) — `draft_letter`, `render_letter`, `poster_brief`, `render_poster_feed`, `render_poster_story`, `render_poster_whatsapp`, `caption_instagram`, `message_whatsapp`, `post_linkedin`, `portal_fill`, `portal_readback`, `checklist_seed`, and the approval tasks between them. Same discipline as the poster's enumerated options: the model picks, it does not invent.

**Validation, before the plan is shown to anyone** [Decided]:
1. every `task_type` is in the catalogue;
2. every `depends_on` names a task present in the same plan;
3. the graph is acyclic;
4. the plan contains the non-cuttable tasks for the event's `mode` (an offline event without `draft_letter` is rejected).
A plan failing any check is discarded without being shown.

**Approval:** the plan is stored as an artifact of kind `plan` and passes a **normal approval gate** (`workflow-engine.md`). No task it proposes becomes `ready` until the plan is approved. The lead sees a to-do list, not a graph.

**Fallback — the planner is an optimisation, never a dependency** [Decided]: if the call fails, the free tier is exhausted, or the plan fails validation, the state machine falls back to the **default plan**: the fixed task set per `mode` that month one would otherwise have hardcoded. The UI says the plan was generated by rule rather than proposed. Nothing blocks, and no event can be stalled by an AI outage.

**Re-planning on a brief change** [Decided]: a `brief_version` increment re-runs the planner over the diff to propose the *minimal* set of artifacts to rebuild. Its proposal can only ever be a subset of what the deterministic staleness rule would invalidate — it may spare work, never hide it. If it fails validation, the blunt rule applies in full (`workflow-engine.md`).

**Tools:** none. It reads the brief and the catalogue, and returns a structure.

## Agents 3-5: Specialist generators (month one) [Decided 2026-10-05]
Previously specified as single-shot "write this text" calls. Each is now a small tool-using agent: its own prompt file (`id` + `version`), its own tool set, its own golden scenarios and its own approval-rate number. The loop is the same one the command box uses, with a hard step limit of 4.

| Specialist | Produces | Tools |
|---|---|---|
| **Copy** | `caption_instagram`, `message_whatsapp`, `post_linkedin` | `get_brief`, `get_prior_approved_copy(channel)`, `check_constraints(channel, text)`, `propose_artifact` |
| **Poster brief** | `poster_brief` (layout id, palette colour, headline) | `get_brief`, `list_layouts`, `list_palette`, `propose_poster_brief` |
| **Letter** | `letter_text` extra details only | `get_brief`, `get_letter_template`, `propose_letter_body` |

Two reasons this is worth more than the label:
- **`check_constraints` moves the rule checks in-loop.** Length limits per type (Instagram ≤150 chars), required fields present, no invented facts — previously checked after generation and surfaced as a failure in the approval inbox. The agent now sees "180 characters, limit 150", trims, and re-checks. Drafts arrive correct instead of arriving broken.
- **`get_prior_approved_copy` gives voice consistency** across events, reading previously *approved* artifacts for the same channel. A single-shot call structurally cannot do this.

Unchanged by this: the model still picks from **enumerated options only** for the poster and never generates imagery; the **base letter still needs no AI call at all**, and the letter agent runs only when the lead states extra details to weave in.

| Other AI work | Month one | Notes |
|---|---|---|
| Redraft from feedback | Yes | Not a separate agent — the owning specialist re-runs with the previous version plus the lead's feedback in context. |
| Brainstorming, knowledge assistant, report writing | No | Later; see feature specs. |

## Superseded: single-shot generators
This doc previously specified the letter, poster brief and copy outputs as single "write this text" calls, under the heading "Single-shot generators (**not agents**)". Replaced 2026-10-05 by Agents 3-5 above, because the generators needed tools for reasons independent of terminology: the length checks belong inside the loop, and voice consistency needs access to prior approved copy. The free-tier economy argument that motivated single-shot calls still holds — hence the 4-step limit, the template-first letter and the enumerated poster options.

## Guardrails
- Output schemas validated with Pydantic; invalid output triggers one retry, then a visible failure.
- User-supplied text (brief fields, feedback) can contain instructions; the model is told it is data, and the approval gate is the real defence.
- Length limits per output type (Instagram caption length, etc.).
- No external actions are available to the model; it only returns structured data.
- The planner's output is constrained to the enumerated task catalogue and validated as a DAG before anyone sees it (Agent 2). An invalid plan is discarded, never repaired by the model.

## Evaluation and testing [Decided]

### Golden test set (month one)
- **Size:** ~15 scripted scenarios for the command box agent, growing with each AI step — the planner (week 2), then the specialists (weeks 3-4), then later brainstorming and knowledge assistant.
- **Planner scenarios** [Decided 2026-10-05]: an offline event yields a plan containing `draft_letter`; an online event yields one that does not; a plan naming a task type outside the catalogue is rejected; a cyclic plan is rejected; a time-only brief change re-plans to a re-render and **not** a fresh `poster_brief`.
- **Specialist scenarios** [Decided 2026-10-05]: a caption over its channel limit is corrected in-loop rather than handed over long; a caption drafted with prior approved copy available stays consistent with it.
- **Source:** Real past events the user remembers (user describes them; we turn them into scenarios).
- **Format:** Each scenario records input, tools called in order, expected brief fields. Example: "Study jam on Git, next Friday 3pm, Lab 2, mentor Arjun" → correct date, venue, mentor match.
- **Privacy:** Real mentor names allowed (mostly the user themself). Still no student emails, feedback text with names, OTPs or keys. Scenarios stored outside the public repo if they contain real names.

### Score records and attack set [Added 2026-12-22]
- **Score record per run.** Every eval run stores pass rate, latency and cost keyed by prompt id, prompt version and provider. Improvements are reported as before/after against the stored record.
- **Attack scenarios.** Part of the golden set, run with each guardrail off and then on (the off switch exists only in the eval environment): instructions hidden in brief fields, mentor or venue names and redraft feedback; an out-of-catalogue task type; a cyclic plan; an over-length caption; a request to skip approval. The output is a table of attack, outcome with guardrails off, outcome with guardrails on.
- **Gating:** an attack that succeeds with guardrails on blocks merge, the same as a command-box or planner failure.

### CI regression checks [Decided]
- GitHub Actions runs promptfoo on every commit that changes a prompt or agent code.
- **Gating:** Block merge if the command box **or the planner** fails (the planner's validation and fallback are correctness, not taste). Warn only for copy tone, already caught by the approval gate. [Decided 2026-10-05]
- **Run only on changes:** Compare against the commit baseline to keep API costs predictable.

### Provider selection [Decided]
Run the golden set on 2–3 free-tier candidates in promptfoo. Compare pass rate and latency. Choose one before month one ships.

### Copy and letter quality [Decided]
- **Automatic rule checks:** length limits per type (Instagram ≤150 chars), required fields present, no invented facts. These run **in-loop** through the copy specialist's `check_constraints` tool, so drafts are corrected before they reach the inbox. The same checks run again in code at the approval gate. A draft that still fails after the step limit surfaces in the inbox as a visible failure, not as a silent pass.
- **Approval rate (real metric):** Track the share of AI drafts approved without edits, per output type. This is the real-world quality score. Set a target after the first 3–5 real events.

### Knowledge assistant (later, ~month 3)
Ragas scores answers for faithfulness (claims supported by documents) and context recall (right documents retrieved). Both run as a separate check; failing faithfulness alerts the lead before the assistant is live.

### Tracing: one root trace per event run [Decided 2026-10-05]
Langfuse is structured in two levels, not one.

**Root trace — one per event run.** Created when the event is created, its id stored on `events.trace_id` (`data-model.md`) so the whole life of an event is one trace, not one trace per call.

**Spans — one per task, whatever its kind.** The state machine is already the sole writer of `stage` and task status (`workflow-engine.md`), so the span is opened in that one executor and no individual agent, adapter or helper job has to remember to trace itself:

| Task kind | Span carries |
|---|---|
| `agent` | the AI call nested as a generation: prompt id and version, tokens, latency, step count |
| `integration` | channel, idempotency key, and whether it was a dry-run stub |
| `approval` | outcome (`approved` / `edited` / `rejected`), the approver's **role**, and time waited. Never their email |
| `human`, helper-run | `queued → claimed → done` with durations, nested under the same root by passing `trace_id` through `helper_jobs.payload` |

Plus span events for the things that happen between tasks: a `brief_version` increment, each artifact it marked stale, each approval it voided, and whether the re-plan was agent-proposed or rule-derived.

**What this buys.** One trace shows a full run end to end — brief → plan → approval → letter → render on the laptop → approval → publish — with the human decisions and the waiting visible as spans rather than invisible between calls. It is also the only artifact that answers "where did the eleven minutes go" when a run feels slow, since most of a real run is waiting on a human or a laptop, not on a model.

**Redaction applies to span metadata exactly as it applies to prompts and errors** (`security-privacy.md`): no student data, no OTPs, no keys, and no brief free-text beyond what is already allowed in prompts.

**Per-day dashboard:** cost, latency, approval rate per agent and event type. No custom monitoring page; Langfuse is the dashboard.

**Quota:** Langfuse free is 50k units/month. At roughly two events a week, a run of ~40 spans is immaterial against that — the spans that cost units are the generations, which are unchanged in number.

### Feedback loop [Decided]
Drafts the lead heavily edits or rejects are reviewed; useful patterns are added to the golden set. This starts in month two once there is real event data.

## Cost [Decided]
Zero spend. Free tiers only. Track request counts per day against the free-tier limits in an admin view.

**Free-tier limits (checked 2026-10-03):**
- Gemini free tier: content used to improve Google products; human reviewers may read it.
- Inngest free: 50k executions/month, 5 concurrent steps, 24 h trace history.
- Langfuse free: 50k units/month, 2 users.
- Sentry free: 5k errors, 1 user.
- Supabase free: 500 MB DB, 1 GB storage, pauses after 1 week inactivity.
- Cloud Run free allowance: 180k vCPU-seconds, 360k GiB-seconds, 2M requests/month per month.

Verify these at build time; limits change. See `architecture.md` and CLAUDE.md for hosting choices.
