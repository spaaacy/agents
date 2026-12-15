# Review instructions (envoyai-backend)

Loaded by the shared `/review` skill when the reviewed checkout's origin remote is `envoyai-backend`. Keep to rules that change review behavior; project context lives in the repo's `CLAUDE.md`.

## Blocking here means

Wrong carrier-facing behavior; a prompt or tool change with no eval scenario in the same PR; a migration that cannot apply on a fresh chain, forks the Alembic head, or contains a manual COMMIT/BEGIN; data written outside a transaction or the event outbox; a compliance, booking, or outreach path that bypasses its single chokepoint (`ComplianceService`, `OfferService.book_offer`, `CarrierOutreachService.initiate_email_outreaches`); a tenant-unscoped query; a str-Enum column stored without `values_callable`.

## Product surfaces to treat as behavior changes

- Anything under `envoy/comms/voice/prompts/**`, `envoy/comms/voice/ai/agents/**`, `envoy/logistics/agents/email_load_booking/**` prompt or node text, and `envoy/logistics/ai_disclosure.py`.
- `LoadBookingModel.from_load_model` and `envoy/logistics/customization` (what the agent may share).
- Negotiation tier math in `envoy/logistics/negotiation/tiers.py` and offer notes / sentinels.
- Bookability and covered-load logic (`is_load_bookable`, `is_load_covered`, `BOOKABLE_LOAD_STATUSES`).
- Compliance block flags and `FLAG_SCOPED_SOURCES`.
- Outreach eligibility, daily caps, schedule, and template grounding rules.
- Escalation result strings (`ESCALATION_RESULT_*`) and notification wording: the clients classify from them.

## Always check

- The activity log is for people to read, never business state (ENG-2669): every row in it is shown on the load timeline, so nothing internal is written there, and no send, booking, collection, restoration or alert decision may depend on a timeline row. Domain records and database uniqueness own those decisions; display-only history deduplication is allowed. Writing an internal record to the activity log, or reading one back to decide something, is a finding: it belongs in a domain table.
- A change to `_handle_carrier_response`, the voice session bootstrap, or tracking `handle_inbound` updates the mirroring adapter in `evals/harness/adapters/`.
- New enum values ship an `ALTER TYPE ... ADD VALUE IF NOT EXISTS` migration; a value added and used in one migration recreates the type.
- `scripts/check_single_migration_head.py` passes; a re-parented migration is called out in the PR body.
- The PR adds at most one migration, and no migration writes rows (`UPDATE`, `INSERT`, `DELETE`, a data fill in `upgrade()`). Rows go in a `scripts/database/` backfill with a runbook ticket linked from the PR body. A second migration or a data write in one is a finding, with the fix: fold the schema into one revision, move the rows to a script.
- A `/api/v1` schema change regenerates `openapi-v1.json`; internal features stay off v1.
- Find-then-create upserts take the shared advisory lock key (`envoy/logistics/carrier/upsert_lock.py`, `_load_upsert_lock_keys`) and are backed by a unique index.
- Services called inside a caller's UnitOfWork flush only; side effects go through the outbox or `on_commit`, never fire-and-forget.
- Celery tasks use `@task` on async functions; no hand-rolled event loops.
- No `hasattr`/`getattr` probing; no "Ellie" in identifiers, comments, logs, or metrics.
- Any `az` invocation added to a script or poe target is called out.
- A `CLAUDE.md` sentence made stale by the change is a finding.

## Running the touched tests

`ENVIRONMENT=test poetry run pytest -n 8 -m "unit and not external" <the test files for the changed code>`, in one call; `-m "integration and not db and not external"` runs the same way. Tests marked `db` need a migrated Postgres, which a review checkout does not have: list them under Not verified. Never a bare `pytest tests/` (an unmarked sweep calls real outside services), and no other runner (`uv run`, `.venv/bin/pytest`, `python -m pytest`): an unattended review is allowed this one command.

## Do not report

The `Eval gate` check's status. It is not a required check: never call it required, never ask for a re-run, never repeat its failures. The exception is a failing scenario the PR adds or changes, or one that exercises a prompt, tool or agent entrypoint the PR touches: that is a finding about the PR. A gate that is red only on run errors ("Listener lost the hosted turn detector", an HTTP 429 from the turn detector) is the LiveKit development quota and says nothing about the PR.

Anything ruff, mypy, bandit, the str-enum lint, the import-order hook, or `poe evals validate` already enforces. Generated files under `evals/harness/coverage/`. The content of `openapi-v1.json`, only whether it was regenerated. Pre-existing repo-wide FK/index drift. Formatting of `.svelte` or lockfile churn in sibling repos.
