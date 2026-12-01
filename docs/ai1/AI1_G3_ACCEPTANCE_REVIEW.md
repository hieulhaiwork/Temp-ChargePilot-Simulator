# AI-1 — Independent Gate C (G3) acceptance review

**Review target:** `hieulhaiwork/Temp-ChargePilot-Simulator`, exact commit `f82ffae68828b0691b53e5dccc235de3a228196c` (Update G3), compared to accepted G2 V2 mirror `165ec97d89b495f1bcd6327681826b19ae6528a9`. Date: 30/11/2026. Contract: `docs/ai1/AI1_CODEX_IMPLEMENTATION_PLAN.md` Phase C, G2 V2 acceptance review B01b. Read-only independent review, no repository edits, no push or merge.

## 1. Tech Lead decision

- **Gate B / B01b: PASS for single-worker MVP development.** The prior outstanding false APPLIED/recovery issue is closed by the durable Tx2 provenance fix, with tests executing actual FR8 and restart. The previously agreed production limitations remain.
- **Gate C / G3: CHANGES REQUIRED (targeted remediation, not architectural rejection).** Implementation is substantially aligned with v3 and the G2 consent/apply boundary remains intact. However, the NL parser and server trust boundary can misinterpret an explicit refusal, invent numeric permissions from an ungrounded LLM output, and change the resident's stated time semantics. Independent probes below establish those are actual behaviors, not hypothetical defects.
- **NO-GO for official Gate C sign-off / final integrated demo / claiming the NL accuracy target.** GO to fix C01–C03 immediately. G4 harness/data preparation may proceed if schedule requires, but don't count final B2 results or sign Gate D before these tests pass. G5 deferred. Keep `auto_trigger_enabled: false`; no optimizer, Guard, Unified Core or AI-4 change.

## 2. What is accepted

| Requirement | Evidence |
|---|---|
| Reuse G1 paired snapshot/verifier | `negotiation_nl.submit_counter_offer` captures fresh snapshot, calls `run_negotiation_baseline` and existing `negotiation.evaluate_counter_offer`; at most one candidate; G1 no-collateral/dual-SLA checks reused. |
| Single consent/apply boundary | NL/structured tool/API return `applied=False`; card uses G2 `/approve` with exact version, option ID, patch hash, explicit confirm and Idempotency-Key. G3 real conflict E2E: infeasible 79%, verified 50%, live booking still 80% until approve; original 80% immutable, effective 50% after approve. |
| Chat integration / authorization / privacy | Existing LangGraph tools and resident role; raw user message comes from server context, owner/station checked; multi-open-proposal clarification when no proposal ID; typed resident projection rather than peer telemetry. Existing test exercises resident REST/chat + operator denial. |
| Preference invalidation | Invalidated options hidden and approval fails with stale version or invalidated option even on current version. CAS checks PROPOSED + expected version. The existing test for fixed deadline passes; erroneous intent still needs remediation. |
| Structured fallback, UI | Existing chat and resident notifications, original/current/estimated result/assumptions, user confirms or rejects. Mock timeout/provider failure plus structured path exercised. |
| Frozen boundaries | 24 files changed, 4,185 insertions / 92 deletions; no optimizer, guard, simulator core, AI-4 shared snapshot/recommendation/integration mutation; auto-trigger remains false. |

### B01b (accepted)

`src/services/copilot/negotiation_lifecycle.py:173–225, 998–1070`: Instead of comparing booking target/deadline, the durable proposal status + revision identity and consent identify an already committed Tx2. Startup APPROVED + recovery_pending means Tx2 did not commit; sync actual durable FR8 booking, mark AI1 APPLY_FAILED and roll revision back; contradictory APPROVED + applied remains fail-closed. The 3 new tests in `tests/test_services/test_ai1_g2_lifecycle.py:2362–2590` perform real `charging_service.change()`, reconcile in-process and from a freshly hydrated runtime, assert FR8 preserved, next snapshot works, idempotent replay cannot falsely return APPLIED and contradictory audit state blocks. PostgreSQL 16.2 focused suite passes all 70 test cases including these. No broad G2 rewrite required.

## 3. Findings and minimal fixes

### C01 — P1 BLOCKING: server validator accepts fabricated but schema-valid LLM extraction

**Location:** `src/services/copilot/negotiation_nl.py:560–623, 625–676, 808–895, 929–1025`. `_validate_and_harden_parsed` checks IDs, ranges/ordering and that a true permission has a numeric value, but receives no raw user utterance and does not check whether the user really granted permission or supplied that value. Prompt instructions alone are not validation.

Independent real simulator + temporary DB probe (using existing real conflict setup). Actual message: **"Không giảm pin, giữ nguyên giờ lấy xe"**. Inject LLM structured response:

```python
ResidentCounterOffer(
    intent=CounterOfferIntent.COUNTER_OFFER,
    desired_target_soc_pct=50,
    minimum_target_soc_pct=50,
    allow_target_soc_reduction=True,
    allow_deadline_extension=False,
)
```

Call `submit_counter_offer` with this parser seam at real proposal version. Observed: `OPTION_VERIFIED`, 1 candidate rollout, recommended target 50%, proposal v2 (old extension option invalidated); `applied=False`, stored booking remains 80%. A separate parser probe using raw "Không thay đổi bất cứ cam kết nào" accepted invented 70% minimum and 07:45 deadline with both permissions True. This is **not** unauthorized automatic apply, but it violates C06 and the plan's "LLM only extracts; do not fabricate %/time" and creates misleading selectable options. The existing hallucination test only tests a non-existent option ID and True without numeric value; neither catches fabricated valid values.

**Fix narrowly:** use server-owned raw text when hardening NL output (do NOT apply NL grounding requirement to already authenticated structured form). Verify each proposed bound/reference has textual or unambiguous context evidence, including deterministic normalization of units, relative time, timezone and explicit no/unknown vs yes. Validate evidence spans against raw text if used; do not trust LLM-reported evidence blindly. Conservative deterministic checks can reject contradictions, require source of numeric values, and return clarification/structured fallback when unsupported. Preserve useful LLM extraction of natural wording rather than requiring exact equality to every regex's output. If uncertain, ask; never silently use invented constraints. No option/version mutation or rollout for ungrounded results. Validate both known option choice and user explicit selection (a real valid ID alone is not enough). Keep fresh verification and separate confirmation intact.

**RED tests:** above injected parser cases; "tùy bạn" + valid model output turning both permissions True; "không đồng ý phương án 1" + model valid option ID; fabricated 50% instead of explicit 75%; explicit fixed deadline + invented extension; bona fide 75%, 07:30 and relative bounds still work. Assert result asks clarification/refuses, zero rollouts, unchanged proposal/booking when input ungrounded. No live LLM needed for regression.

### C02 — P1 BLOCKING: negation, contradictory constraints, option selection and preferred vs latest time misparsed

**Location:** `negotiation_nl.py:125–184, 255–527` (operator choice regex early return, positive cues overriding refusals, first clock match). Direct independent parser on now 2026-11-30 22:30 +07, current deadline 2026-12-01 07:00 +07, target 85%, 2 valid options:

| Utterance | Observed | Correct behavior |
|---|---|---|
| không đồng ý phương án 1 | approve_existing_option, ref option 1 | Reject that selection or clarify which alternative; never select it. |
| chọn phương án 1 nhưng không lùi giờ | approve_existing_option; fixed deadline clause dropped | Respect fixed time; if selected option conflicts, clarify/invalidate. |
| không dời giờ, muộn nhất 07:30 | allow_deadline_extension=True | Conflict: clarify, never infer permission True. |
| không giảm pin, tối thiểu 75% | allow_target_soc_reduction=True | Conflict: clarify, never infer permission True. |
| không giảm pin xuống 75% | desired_target=75, allow reduction=True | Respect negative, clarify if needed. |
| chọn 75% | ambiguous, asks for valid option index | 75% SOC, not option number; clarify desired/minimum if uncertain. |
| muốn lấy xe 07:15, muộn nhất 07:30 | latest_deadline=07:15 | Preserve 07:30 as latest, not preferred 07:15. |
| tôi thích 07:30 | allow extension=True, latest=07:30 | Preference isn't a confirmed maximum; clarify when unclear. |
| pin không thấp hơn 75% | desired_target=75 (minimum absent) | Minimum 75%, not desired. |

Actual service probe confirmed "không đồng ý phương án 1" returns OPTION_SELECTED and populates recommended_option; UI preselects it. Still no auto-apply.

**Fix:** parse full utterance; distinguish negated selection from positive exact selection, avoid consuming a SOC/time as an option ordinal, identify explicit fixed clauses and contradictory/qualified statements before any early return. Prefer clarify on inconsistent bounds; never override explicit no with numeric value. Preserve valid distinct desired/minimum and preferred/latest semantics; if existing schema only supports latest, clarify rather than convert a preference into a hard bound. Apply only grounded binding constraints for invalidation. Ensure selected option's actual commitment satisfies explicit constraints before recommending it. In UI don't preselect a recommendation after reject/ambiguous result; explicit user click remains the apply gate. Add each RED case including service-level assertion and preserve existing 25 holdout cases.

### C03 — P2, must close in same remediation: structured and NL date handling

**Location:** `negotiation_nl.py:329–359`; `frontend/src/components/resident/NegotiationCard.tsx:60–90, 296–330`.

- Direct NL probe: "muộn nhất 2026-02-30T07:30:00+07:00" raises uncaught `ValueError: day is out of range for month`. Handle parsing/date overflow safely as clarification, not internal server exception. Also reject malformed date-like input rather than ignoring its date and extracting a separate clock.
- Executed the actual TS `resolveStructuredDeadline` helper extracted unchanged from commit using TypeScript transpilation: reference `2026-12-01T07:00:00+07:00`, input "07:00" resolves to **2026-12-02 07:00** (+24h); "06:55" to next day as well. NL parser correctly returns same-day 07:00 when fixed. The structured form also forces allow-deadline-extension True for any entered time. Equality means keep original time, not +24h; earlier ambiguous clock should require date or ask, not blindly roll. Validate ISO/timezone/calendar and align with backend; keep cross-midnight only where intended (e.g. 23:55 -> 00:10). A shared small normalization/strict server validation is preferable to two divergent business parsers. Test NL and structured equivalence for equality, cross-midnight, invalid calendar.
- Secondary UI/time condition: `useNow` uses browser wall clock but backend expiration uses station/sim clock (`SIM_TIME_SCALE` supports accelerated time). At scale=1 live this approximates correctly; scenario/accelerated demo can show wrong expiry/actionability. Prefer server status/clock and re-fetch on stale/expired; add a simulation time drift test if using accelerated demo. Do not modify core clock. No need to enlarge MVP scope.
- Keep explicit version/hash/confirmation; recheck changed/expired proposal on response, no stale autoapply. A G4 stress test for concurrent counteroffers/expiry is useful; existing CAS and G2 apply checks already protect writes/booking.

## 4. Verification / provenance

- PostgreSQL **16.2** ephemeral test database, actual migration through tests fixture (no production access); Python 3.12, SciPy 1.18.1 + HiGHS 1.12.0. Command:
  `TEST_DATABASE_URL=postgresql+psycopg://<local-user>@127.0.0.1:55432/ai1_g3_test python -m pytest tests/test_services/test_ai1_g2_lifecycle.py tests/test_services/test_ai1_g3_negotiation_nl.py tests/test_services/test_repository.py -q` — **70 passed**, 80.39s. Includes B01b, 9 G3 tests and 25/25 offline parser fixture.
- Frontend independently: 19 files / **70 tests passed**, typecheck, lint and production build passed. Ruff check/format (264 files) PASS; OpenAPI export check PASS.
- Offline general agent eval: dataset 55 records valid, not a real model accuracy run. Docs check reports pre-existing mirror omission `.env.example` (also absent in previous mirror SHA), 50 Markdown / 131 links. Not introduced by G3.
- Full clean independent SQLite suite: `python -m pytest tests src/simulator/tests -q -rs` — **1,121 passed, 8 skipped, 0 failed**, 256.79s. Eight skips are baseline forecast tests. This reproduces the Gemini handoff, including B01b, G3, AI-4, and simulator regression.
- Live LLM smoke: **NOT RUN** (no authorized/configured live API for independent review). Holdout fixture was added in the same commit as code and runs deterministic parser + refusal regex; it passes all 25 provided cases, but cannot establish independent real LLM generalization or ≥90% final NL accuracy. Do not claim 100% production NLP performance. Preserve the fixture as regression dataset; use a separately authored frozen blind holdout with per-case intent, constraints, permission and invalidation correctness in G4; report offline vs real LLM separately.

## 5. Handoff to Gemini (targeted, practical)

Work on actual P-019 feature/ai-1-integration, not mirror HEAD assumptions. Read plan v3 and this report. B01b accepted; do not rewrite G2. Correct only C01 -> C02 -> C03, with RED→GREEN tests reproducing the independent cases. Preserve no auto-apply, no peer leak, bounded candidate verification (≤1), snapshot/reverify, original/effective SLA, CAS/version/hash/consent, existing UI/chat flow, structured fallback and single-worker contract. No changes to optimizer, Guard, Unified Core or AI-4, no extra framework, no G5. Do not turn unsupported NL into a guessed proposal. Run focused SQLite AND Postgres (if available, not production), prior tests, full Python/simulator, Ruff, OpenAPI/TS, frontend tests/typecheck/build, docs; holdout report honest. If live LLM configured, run non-production smoke on separate cases; otherwise Not run. Supply exact commands/logs, change list, remaining limitations, no automatic push/merge. Request Gate C reacceptance before final G4 benchmark; G4 harness preparation can be done separately to save time.

**Acceptance criteria:** C01–C03 negative cases fail closed and no unintended permission, option or date; all prior critical regressions remain green. Explicit approval still applies a verified feasible counteroffer exactly, and an infeasible one remains rejected. Once green, GO G4; G5 remains deferred.
