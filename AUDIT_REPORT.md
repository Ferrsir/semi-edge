# SEMI-EDGE independent audit report

## F-102 remaining credential grammar (#98)

- Closes the explicitly deferred unregistered free-text forms from the #76 review: URL userinfo (through the last authority @), percent-encoded assignment keys/delimiters, complete textual list/dict/tuple credential values, exact normalized marker aliases, repeated quoted prefixes with attached tails, and PEM private-key blocks. Text and persisted/logged JSON share field normalization. Only keys are percent-decoded; untrusted bodies/values are never decoded for rendering or evaluated.
- Collection scanning is linear with depth32; mismatched, unbalanced or deeper values mask the remaining input. Missing PEM end markers also mask the remainder. Semicolon-separated unquoted Cookie/Set-Cookie header values mask through the line ending. Well-formed collection replacements keep direct JSON envelopes valid. Registered-secret redaction and deliberate substring over-redaction remain intact; short aliases do not hide unrelated signal_count/author diagnostics.
- Evidence: the initial 87 fake-value regression cases all fail on unchanged main5178a1e and pass after the implementation. The expanded focused security/logging selection passes240 cases before the two large malformed-prefix controls. Tests cover all three text/JSON/persisted surfaces, immutable inputs, direct JSON parsing, escaped brackets/quotes, newlines, extra authority @, encoded separator tails, nested and unterminated data, aliases, idempotence and public suffix preservation. Full final counts are posted on the delivery PR.
- Scope remains bounded grammar hardening, not arbitrary secret detection or engine/notifier integration. Configured secret registration and consumer-boundary redaction remain mandatory (#29). No credentials, network, broker calls, risk/strategy/governance changes or production integration claim. Claude cross-provider review required.

## PR follow-up implementation: #79 (F-090..F-095, F-154)

- **F-090:** CLI refuses non-session/reversed windows as configuration errors before creating a data source; existing output paths are refused before loading/simulation. Known input failures expose only allowlisted reason codes, never raw paths, upstream messages or credentials.
- **F-091:** every absent tradable, regime or comparison bar is recorded once per simulation session, including unheld symbols. Results carry an explicit DATA GAPS label; held-position carry-forward and missing-entry cancellation remain unchanged. Cache series with a truncated requested span are refused as incomplete_window. Internal gaps remain subject to configured quality checks.
- **F-092:** initial regime quality uses the configured missing-session allowance, just like later decisions; latest-session freshness remains mandatory. A hand-built warm-up with one missing interior session passes only with an allowance of one.
- **F-093:** the wall-clock guard includes date/datetime.today and direct/aliased imports of time.time/time_ns; seven small AST fixtures cover blocked calls and an explicit-calendar control. This is a bounded static guard, not a claim against arbitrary dynamic Python.
- **F-094:** seeded arbitrary future OHLCV and deletion are checked at every fixture cutoff, including the initial decision session; all earlier decisions/equity and closed trades must remain equal. OHLCV stays structurally valid so the check isolates look-ahead rather than malformed-input refusal.
- **F-095:** pure API and CLI use the same run_fingerprint definition. BacktestRequest now requires scanner_settings to represent the full AppConfig explicitly; scanner settings affect provenance only, not backtest sizing. The CLI no longer replaces the API fingerprint.
- **F-154:** finite correlation is clamped to its mathematical bounds; non-finite/undefined cases retain explicit reasons. Documented that two nonconstant returns necessarily produce +/-1 without establishing significance.
- **Reproduction:** corrected regression selection on unchanged c7698dc source: 14 failed / one passing negative-correlation control. This covers all 13 input/audit regressions plus the naturally rounded positive-correlation overflow; no performance result or real data is used. Focused post-fix validation: 201 passed. Full validation and Claude review are recorded on the delivery PR.
- **Scope:** F-096 remains the previously merged ADR-008 rule and its regression; no strategy, risk ceiling, broker permission, credentials or live endpoint change. Future real-data or integration readiness is not claimed.

Running record of independently verified findings. Each entry names the severity, location,
reproduction, impact, fix and test evidence. **Confirmed** findings were reproduced; **Speculative**
concerns are risks that have not been demonstrated and must not be read as bugs.

Severity: **P0** could place unintended orders / reach a live endpoint / lose money uncontrolled ·
**P1** wrong trading decision, wrong P&L, or broken build/safety guarantee · **P2** robustness or
diagnosability gap with a workaround · **P3** hygiene.

Auditors: Claude Code (lead/integrator), Codex (independent auditor, issue #34).

---

## Confirmed findings

### F-001 · P1 · `.gitignore` excluded the `semiedge.data` source package
- **Where:** `.gitignore` rule `data/` (unanchored); affects `src/semiedge/data/**`.
- **Reproduce:** `git check-ignore -v src/semiedge/data/schema.py` → matched `data/`.
  `git ls-files src/semiedge/data` at commit `1ebc169` returned nothing, although that commit's
  message and `phase1-interfaces.md` state `semiedge.data.schema` is implemented.
- **Impact:** every fresh clone (CI, deployment, the other agent) lacked the bar-frame contract;
  `semiedge.config.models` imports it, so configuration loading — including the paper-only safety
  guard — failed with `ImportError`. Any new module under `src/semiedge/data/` (calendar, store,
  validation) would also have been silently dropped from commits by `git add -A`.
  Codex hit this independently and had recreated a reduced stand-in `schema.py` to restore imports.
- **Fix (implemented):** anchor the rules to the repository root (`/data/`, `/logs/`); restore the
  full specified contract module (`DataFeed` incl. `DELAYED_SIP`, `DataSource`,
  `validate_bar_frame`, `empty_bar_frame`).
- **Test evidence:** `tests/test_repo_hygiene.py::test_no_source_file_is_gitignored` runs
  `git check-ignore --no-index` over every source/test/config file;
  `test_data_package_importable` imports the contract.

### F-002 · P2 · Duplicate YAML keys silently applied the last value (found by Codex)
- **Where:** `semiedge.config.loader._read_yaml` (used `yaml.safe_load`).
- **Reproduce:** a `risk.yaml` containing `max_position_pct: 0.01` then `max_position_pct: 0.05`
  loaded as `0.05`.
- **Impact:** a reviewer reading the first occurrence approves a tighter limit than the one
  enforced. Within ceilings, so not a ceiling bypass, but an approval-integrity hole.
- **Fix (implemented):** `_UniqueKeyLoader` (SafeLoader subclass) rejects duplicate and non-string
  keys; empty files are rejected instead of becoming `{}`.
- **Test evidence:** `tests/unit/test_config_audit.py::test_duplicate_yaml_values_are_rejected`,
  `test_empty_or_nonstring_key_configuration_is_invalid`.

### F-003 · P1 · Safety flags and numeric limits accepted coerced / non-finite values (found by Codex)
- **Where:** `semiedge.config.models._Frozen`, `semiedge.safety.modes.validate_safety_flags`.
- **Reproduce:** `order_submission_permitted(PAPER, enable_order_submission="false", ...)` treated
  the non-empty string as truthy; `RiskLimits(allow_leverage=0)`, `max_positions=2.0`,
  `reference_equity="100000"` / `inf` / `nan` validated.
- **Impact:** a typo or string value could enable order submission, and `nan`/`inf` equity or
  thresholds make every comparison false/true, silently disabling sizing or signal gates.
- **Fix (implemented):** strict type checks for float/int/bool fields; `allow_inf_nan=False`;
  the raw safety guard requires real `bool` objects.
- **Test evidence:** `tests/safety/test_safety_audit.py::test_raw_guard_rejects_non_boolean_flags`
  (14 cases), `tests/unit/test_config_audit.py` non-finite and coercion cases.

### F-004 · P2 · Secrets could leak through tracebacks, nested extras and JSON escaping (found by Codex)
- **Where:** `semiedge.logconfig.SecretRedactionFilter` / `configure_logging`.
- **Reproduce:** `logger.exception(...)` with the secret in the exception message, in a nested
  `extra={"details": {...}}`, or containing a newline (JSON-escaped form) rendered unredacted;
  secrets shorter than 4 characters were skipped.
- **Impact:** broker credentials or Discord webhook URLs written to logs.
- **Fix (implemented):** redact the fully rendered record (`_RedactingFormatter`), register the
  JSON-escaped form of each secret, drop the length floor.
- **Test evidence:** `tests/safety/test_safety_audit.py::test_configured_logging_redacts_nested_fields_and_exception` (6 cases).

### F-005 · P3 · Non-paper endpoint rejection echoed the URL, including userinfo (found by Codex)
- **Where:** `semiedge.safety.broker.assert_paper_client`.
- **Fix (implemented):** the message names only the allowed paper URL.
- **Test evidence:** `test_endpoint_rejection_does_not_echo_url_credentials`.

### F-006 · P3 · `ruff format` (>=0.17) rewrote Python blocks inside Markdown specs
- **Where:** `pyproject.toml` `[tool.ruff]`.
- **Impact:** `ruff format --check .` in CI would fail once specs are merged; specs lost alignment.
- **Fix (implemented):** `extend-exclude = ["*.md"]`.

### F-007 · Confirmed · P2 · Bar schema accepted invalid index units and optional dtypes
- **Where:** `semiedge.data.schema.validate_bar_frame`.
- **Reproduction:** `f = empty_bar_frame(); f.index = f.index.as_unit("us");
  f["vwap"] = pd.Series(dtype="str"); validate_bar_frame(f)` returned successfully.
  Duplicate `close` columns instead raised an incidental `AttributeError` at `.dtype`.
- **Impact:** adapters could pass frames violating the documented nanosecond index and
  float64 optional-column contract, causing downstream failures outside the explicit
  `DataSchemaError` rejection path. Missing (`NaT`) session labels were also not explicitly rejected.
- **Fix:** require nanosecond session labels without NaT, unique columns, and float64
  optional columns when present. No signatures or safety limits changed.
- **Test evidence:** `tests/unit/data/test_schema_audit.py` (five regression cases), run with
  `.venv/Scripts/python -m pytest -q tests/unit/data/test_schema_audit.py`.

### F-008 · P2 · Missing app configuration sections silently selected defaults (Codex, #37)
- **Where:** `semiedge.config.loader.load_app_config`.
- **Reproduce:** replace `app.yaml` with `{}`, `data: {}`, or `scanner: {}` and run
  `.venv/Scripts/python -m pytest -q tests/unit/test_config.py -k missing_app_sections`.
  Before the fix all three cases failed with `DID NOT RAISE ConfigError`.
- **Impact:** accidentally deleted sections reset the feed/adjustment or proposed sizing equity
  to model defaults without an explicit configuration error, violating fail-closed loading.
- **Fix:** require both top-level sections before model validation; explicitly present sections
  retain their documented field defaults. No risk ceilings or strategy parameters changed.
- **Regression:** `test_missing_app_sections_fail_closed` covers each missing-section combination;
  existing repository-config loading covers the valid configuration.

### F-009 · P1 · Bar store spliced split/dividend adjustment bases into one series (Claude, PR #36)
- **Where:** `semiedge.data.store.ParquetBarStore.write` (merge path) for `adjustment != raw`;
  `config/app.yaml` uses `adjustment: split`.
- **Reproduce:** store split-adjusted bars through 2024-05-31, then write post-split (restated,
  /10) bars from 2024-06-03 without overlap, or a partial refetch whose shared sessions changed.
  Before the fix both writes succeeded and the stored series showed a fictitious ~90% gap
  (`tests/integration/data/test_store_adjustment_basis.py`: 3 cases failed with
  `DID NOT RAISE ValueError`).
- **Impact:** vendors restate adjusted history retroactively, but the store kept rows outside the
  new fetch range on the old basis. SMA, breakout, ATR, return and stop levels computed on the
  merged series would be wrong (wrong trading decision), and nothing downstream could detect it.
- **Fix:** adjusted merges must overlap the stored range; the close on the earliest/latest shared
  session anchoring retained rows must match, else `ValueError` (refetch the full range). Raw series
  still accept disjoint appends. Spec `phase1-interfaces.md` (store) updated.
- **Regression:** `tests/integration/data/test_store_adjustment_basis.py` (6 cases),
  `tests/unit/data/test_store.py::test_disjoint_adjusted_append_rejected`,
  `test_dividend_rebase_detected_on_anchor_close`, `test_backfill_checks_latest_shared_session`.

### F-010 · P2 · Alpaca adapter returned in-progress (partial) daily bars (Claude, PR #36)
- **Where:** `semiedge.data.alpaca_source.AlpacaMarketDataSource.get_daily_bars`.
- **Reproduce:** fake client returning a 2024-03-12 bar with `now = 2024-03-12 15:00 UTC`
  (11:00 ET, session open); before the fix the partial bar was returned for IEX, SIP and
  delayed SIP (`tests/unit/data/test_alpaca_source.py::test_in_progress_session_bar_is_not_returned`).
- **Impact:** a partial bar is indistinguishable from a completed one once cached; any later fetch
  that does not re-cover that session leaves it permanently, so a later `as_of` treats an intraday
  snapshot as the session's close/high/volume.
- **Fix:** drop sessions whose exchange close (early closes respected) is after `now`, with an INFO
  log; optional keyword `calendar` on the constructor (spec updated). Settle-window handling stays
  with the caller via `last_completed_session(now, bar_settle_minutes)`.
- **Regression:** `test_in_progress_session_bar_is_not_returned` (3 feeds),
  `test_early_close_session_is_returned_once_closed`.

### F-011 · P3 · Store logged an OHLCV correction when nothing stored changed (Claude, PR #36)
- **Where:** `ParquetBarStore.write`.
- **Reproduce:** write a correction, then rewrite the original rows with an older `fetched_at`; the
  older rows lose the merge but the WARNING was still emitted.
- **Fix:** compare stored rows with the merged result. **Regression:**
  `tests/integration/data/test_adapters_store.py::test_roundtrip_merge_summary` (older refetch).

### F-012 · P1 · Adjusted refetch with an interior gap kept a stored row on the old basis (Claude review, PR #36)
- **Where:** `semiedge.data.store._check_adjustment_basis` (head `492b75e`).
- **Reproduce:** store split-adjusted bars 2024-01-02..2024-06-28, then write the same range
  restated /10 (post-split) but missing one interior session (vendor gap). Before the fix the write
  succeeded and the stored series had a ~9x one-day return at the retained old-basis session.
- **Impact:** a fictitious price jump inside the series corrupts SMA/ATR/breakout
  and stop levels; the anchors only checked the first/last shared session when stored rows extended
  past the incoming range, so rows retained *inside* the range were never verified.
- **Fix:** every retained stored row is anchored by its nearest shared session on each side that
  exists; spec `phase1-interfaces.md` (store) updated. The first fix (`64eb0b4`) used only the
  following session. That still accepted a gap on the session before an ex-date, because the split
  rescales the preceding session but not the following one. Closed by the both-sides anchor
  (2026-11-13).
- **Regression:** `tests/unit/data/test_store.py::test_interior_gap_in_rebased_refetch_rejected`,
  `test_interior_gap_before_ex_date_rejected` (fails on `64eb0b4`),
  `tests/integration/data/test_store_adjustment_basis.py::test_rebased_refetch_with_interior_gap_is_rejected`,
  `test_same_basis_refetch_with_interior_gap_keeps_stored_session`.


### F-024 · P1 · Fetch-time tie-breaking kept stored rows that the basis check never anchored (Codex review, PR #36)
- **Where:** `semiedge.data.store.ParquetBarStore.write` / `_check_adjustment_basis` (head `b2c43f0`).
- **Reproduce:** write split-adjusted 2024-01-02..03 (closes 100) at fetched_at Jan 4, refetch Jan 3
  unchanged at Jan 6, then write both sessions rebased /10 at Jan 5. The check only anchored stored
  sessions missing from the refetch (none), but tie-breaking kept the newer stored Jan 3: the
  persisted closes were [10, 100], a fictitious +900% one-session return.
- **Fix:** the merge runs the fetch-time tie-break first. The basis check then anchors every row that
  survives *from the store*, including shared sessions where the stored fetch is newer; such a row
  is its own anchor. A rebased write whose rows are all superseded by newer stored rows, or one at an
  equal fetch time, is now rejected instead of silently ignored. Equal-timestamp keep-existing still
  holds for same-basis corrections.
- **Regression:** `tests/unit/data/test_store.py::test_newer_stored_row_cannot_splice_bases_with_older_refetch`,
  `test_fully_newer_store_ignores_older_rebased_refetch_rows`,
  `tests/integration/data/test_adapters_store.py::test_equal_timestamp_rebased_write_is_rejected_not_ignored`
  (all three fail on `b2c43f0`); same-basis out-of-order and full newer replacement stay accepted
  (`test_same_basis_out_of_order_refetch_is_accepted`, `test_newer_rebased_refetch_replacing_everything_is_accepted`).

### F-026 · P2 · Validated finite target multiple produced an eligible signal with an infinite target (Codex review, PR #48)
- **Where:** `semiedge.strategy.momentum_v1._evaluate_symbol` (head `38b7865`).
- **Reproduce:** `target_atr_multiple=1.7e308` (accepted by `MomentumV1Params`) on the standard eligible
  fixture gave `eligible=True`, `proposed_target=inf`.
- **Fix:** `_trade_levels` computes stop and target before eligibility; a stop that is not positive
  or a target that is not finite and above the close makes the symbol ineligible with an explicit
  reason. Default formulas and thresholds are unchanged (no strategy change).
- **Re-review (Codex, `92e9b48`): not fully closed.** Finite highs of 1e308 overflow the ATR seed to
  inf, `_opt` maps it to `None`, and `_trade_levels` was only called when ATR was defined, so the
  symbol was eligible with no stop or target. Fixed: once every condition passes, `_trade_levels`
  always runs and rejects an undefined close or a non-finite or non-positive ATR.
- **Regression:** `tests/unit/strategy/test_momentum_v1_evaluate.py::test_non_finite_proposed_target_makes_symbol_ineligible`,
  `test_overflowing_atr_makes_symbol_ineligible` (fails on `92e9b48`).

### F-027 · P3 · Oversized integer sizing input raised OverflowError (Codex review, PR #48)
- **Where:** `semiedge.risk.sizing._positive_finite`.
- **Reproduce:** `propose_position_size(10**1000, 100, 95, ...)` raised instead of returning the
  documented invalid result.
- **Fix:** float conversion failures return `shares=0`, `binding_constraint="invalid"` with a reason.
- **Regression:** `tests/safety/test_position_sizing.py::test_integer_too_large_for_float_is_invalid_not_an_exception`.

### F-030 · P2 · `semiedge account` let paper-client construction errors escape unsanitised (Codex review, PR #50)
- **Where:** `semiedge.cli._cmd_account` (head `c1f8cf8`).
- **Reproduce:** patch `cli.paper_account_client` to raise `ValueError("FAKE_SECRET_SENTINEL")`;
  `cli.main(["account"])` raised uncaught, so the traceback printed the sentinel.
- **Fix:** construction is inside the sanitised boundary. `MissingCredentialsError` (exit 3) and
  `SafetyViolation` (exit 2) are re-raised unchanged; any other exception exits 4 naming only
  the exception type.
- **Regression:** `tests/integration/broker/test_cli_account.py::test_account_client_construction_errors_are_sanitised`
  (3 exception types; fails on `c1f8cf8`).

### F-037 · P2 · `StateReader.orders` had two incompatible signatures (Codex review, PR #62)
- **Where:** `docs/specifications/phase2-4-interfaces.md` §5.1, §7 (head `4f8eb8d`).
- **Reproduce:** `StateStore.orders(*, statuses, symbol, kinds)` vs `ReadOnlyStateStore.orders(limit)`;
  §7 requires both to satisfy one `StateReader` for `diff_state` / `reconcile --dry-run`.
- **Impact:** dry-run reconciliation could not be implemented against the spec without an
  undocumented adapter; the two paths could diverge.
- **Fix (spec):** one `@runtime_checkable StateReader` Protocol in `semiedge.state.models`:
  `orders(*, statuses, symbol, kinds, limit) -> list[OrderRecord]` (limit `None` or int > 0, newest
  first when set), `fills`, `positions`, `active_halts`, `corporate_action_adjustments`,
  `store_id`; identical on both stores.
- **Acceptance:** signature equality + equal results on one DB (§5.4); `diff_state` on both stores
  gives equal reports for every reconcile scenario (§7).

### F-038 · P2 · No deduplication between fallback and activity fill sources (Codex review, PR #62)
- **Where:** §5.2 `fills`, §6.4, §7 (head `4f8eb8d`).
- **Reproduce:** activities unavailable → cumulative 30 ingested as `cid:30`; activities recover →
  the same execution arrives as activity `A(30)` with a different key and passes key idempotency:
  local 60 vs broker 30.
- **Impact:** spurious reconciliation halt and oversized protection attempts (refused by the
  gateway's no-short guard).
- **Fix (spec):** per-order cumulative watermark `W = max(Σ activity qty, max provisional cum_qty)`;
  broker cumulative `filled_qty` is the upper bound; activity rows are authoritative (`final`);
  fallback rows record only `B − W` as `provisional`; on recovery, provisional rows covered by
  activities become `superseded` (kept, excluded) in one transaction; exceeding the broker
  cumulative → `StateStoreError` + FILL_MISMATCH halt.
- **Acceptance:** fallback 30 → `A(30)` → `B(20)` ⇒ local 50, no halt, one superseded row; replay
  idempotent; activities above broker cumulative → error, nothing written (§5.4, §6.5, §7).

### F-039 · P2 · Split recovery contradicted fill-derived quantity and was not idempotent (Codex review, PR #62)
- **Where:** §7, §9.4 (head `4f8eb8d`).
- **Reproduce:** 4:1 split, broker 100 → 400 with no executions; §7 declares any qty ≠ entry − exit
  fills a POSITION_QTY_MISMATCH halt; §9.4 rescaled levels but had no quantity adjustment record
  or event identity, so a restart could rescale again.
- **Impact:** every held split either halted or risked double rescaling.
- **Fix (spec):** verified split (§14 event with `event_id`, knowledge-verified `fetched_at ≤ now`)
  applied at reconcile step 3b, before the generic check, via
  `StateStore.apply_corporate_action_adjustment`: new table `corporate_action_adjustments`
  UNIQUE `(symbol, event_id)`; one transaction scales qty, divides avg price/stop/target, records
  the non-fill delta used in expected qty; re-application is a no-op. Unverified or inexact →
  POSITION_QTY_MISMATCH halt.
- **Acceptance:** 100 → 400 reconciles without halt; second run and restart do not rescale;
  unverified 100 → 400 halts (§5.4, §7, §9.4).

### F-040 · P2 · `slippage_bps` domain allowed zero/negative sell fills (Codex review, PR #62)
- **Where:** §3.1, §3.2 (head `4f8eb8d`).
- **Reproduce:** `slippage_bps=10000` (valid under `>= 0`) → sell fill `open·(1−1) = 0`; larger →
  negative; `nan`/`inf` unrestricted.
- **Impact:** nonsensical P&L instead of a fail-closed error.
- **Fix (spec):** `BacktestSettings` validator: finite `0 <= slippage_bps < 10000`; every computed
  fill price finite and `> 0`, every cost finite, else `ValueError` naming the trade. Input-domain
  validation only; no cost value or risk limit changed.
- **Acceptance:** `10000`, `1e6`, `nan`, `inf` → `ConfigError`; cost overflow → `ValueError` (§3.8).
- **Also clarified (same review):** entry gap invalidation uses the slipped fill (open 99, target
  100, 200 bps → 100.98 ⇒ invalidated); end-of-window liquidation costs replace the last equity
  point (zero positions/exposure); levels must be finite `0 < stop < entry_reference < target`
  (R07, F-026 boundary); §6.4 states the narrow `unknown → staged` recovery exception.

### F-042 · P3 · Corporate-action contract did not match the split core (Claude review of #61, fixed in #62)
- **Where:** `phase2-4-interfaces.md` §14 `CorporateAction`, §9.4, §5.
- **Issue:** §14 used a float `ratio` and `fetched_at`, while `semiedge.data.splits` (#61) needs exact
  integer share counts and a separate `known_at`. A float like 0.333… can't round-trip to an exact
  1:3, and using `fetched_at` as `known_at` misstates point-in-time knowledge. The branch name was also wrong.
- **Fix (spec):** `CorporateAction` carries `new_shares`, `old_shares` and `known_at`, with the ratio
  derived exactly as a `Fraction`. Adjustment rows store share counts. A verified split requires
  `known_at ≤ now`. §14 imports `semiedge.data.splits` and documents the two meanings of
  "split-adjusted".

### F-043 · P2 · Split verification needed a read missing from `StateReader` (Codex re-review, PR #62)
- **Fix (spec):** `data_source()` is part of `StateReader`, implemented identically by both stores and
  used by §9.4 verification. Parity acceptance covers matching and mismatching source classes.

### F-044 · P2 · Available but incomplete fill activities left confirmed fills unaccounted (Codex re-review, PR #62)
- **Example:** provisional 30, broker cumulative 50, activities `[A(30)]` → watermark 30, then a
  reconciliation halt. Likewise an empty activities response with `B > 0`.
- **Fix (spec):** ingestion step 2 always inserts a provisional remainder when `B > W`, whether
  activities were available or not, priced at the broker's order-level average. Order notional is
  defined while provisional rows are active. Acceptance covers partial, empty and catch-up
  responses, plus replay.

### F-045 · P3 · Acceptance example used the removed float split API (Codex re-review, PR #62)
- **Fix (spec):** the example uses `new_shares`/`old_shares`; a 1:3 case was added.

### F-046 · P3 · Ambiguous F-044 acceptance sequence (Codex re-review, PR #62)
- **Fix (spec):** one monotonic sequence on a fresh DB (empty at B=40 → [A(30)] at B=50 →
  [A(30), C(20)] at B=50), with replay and provisional-notional assertions at every stage.

### F-061 · P2 · R02 did not validate position entry prices (Codex review, PR #69)
- **Reproduce:** a `PositionView("ZZZ", 1, nan, 100.0)` passed R02, so the proposal could be approved.
- **Fix:** R02 requires `avg_entry_price` (as well as `mark_price`) to be finite and > 0.
- **Regression:** `test_f061_position_entry_price_must_be_finite_positive` (nan, ±inf, 0, negative).

### F-062 · P2 · `max_positions=3.5` via `model_construct` passed construction (Codex review, PR #69)
- **Reproduce:** with three positions, R09 evaluated `3 < 3.5` and approved a fourth.
- **Fix:** the constructor requires `max_positions` to be a positive builtin int.
- **Regression:** `test_f062_max_positions_must_be_a_positive_int` (3.5, 4.0, True, 0, -1).

### F-063 · P3 · Risk-manager tests missed pending orders and batch exhaustion (Codex review, PR #69)
- **Fix:** tests for batch approvals exhausting gross exposure and cash with exact sizes, equal-rank
  symbol ties, a rejected earlier duplicate, and a property test with pending BUY/SELL orders.

### F-096 · P3 · Backtest entry could be stopped out better than its open (Claude review of #75; fixed in #80)
- **Fix:** ADR-008 also invalidates the entry when `open_d ≤ stop`. Regression: `test_f096_open_below_stop_invalidates_even_if_slipped_fill_is_above`.

### F-130 · P2 · ADR-008 broke the stated backtest/paper parity (Codex review, PR #80)
- **Fix (spec):** ADR-008 is a backtest-only conservative adjustment. §6.3 documents the parity
  exception (paper has no trustworthy opening price at fill time), and the §10 parity test excludes
  exactly that case. §19 item 4 and ADR-008 are updated.
- **F-131 (P2, Codex re-review):** the §18 checklist still claimed unconditional parity; it now carries the same exception.

### F-120 · P2 · Recovery `unknown → staged` wrote a supplied broker id and trusted stale lookups (Codex review, PR #78)
- **Reproduce (9060783):** recovery with `broker_order_id="known-broker-order"` succeeded and
  stored that id. 404 lookup timestamps from before the submission attempt were accepted, and
  so were lookups with no spacing evidence.
- **Fix:** recovery refuses any `broker_order_id`, so the recovered row never has one. Every
  lookup must be strictly after the order's last submission attempt (`submitted_at`). The
  caller must supply `detail.monitor_cycle_seconds` (finite > 0), and consecutive lookups must
  be at least that far apart; without it, recovery is refused.
- **Regression:** `tests/safety/test_state_review_fixes.py::test_f120_*`.

### F-121 · P2 · Weighted fill average could overflow to inf and be committed (Codex review, PR #78)
- **Reproduce (9060783):** a 2-share activity at 1.5e308 gave a `fsum` of inf, so inf was
  committed as `filled_avg_price` and `get_order` could no longer decode the row.
- **Fix:** averages are computed exactly with `Fraction`. Every derived persisted price
  (fill average, split-adjusted avg/stop/target/split_ratio) goes through `_derived_float`,
  which requires finite > 0; otherwise it raises `StateStoreError` and the transaction rolls
  back. `_apply_transition` re-checks the average before it writes.
- **Regression:** `test_f121_weighted_average_never_overflows`,
  `test_f121_non_finite_derived_split_price_rolls_back` (asserts an unchanged DB snapshot).

### F-122 · P2 · Unknown target status raised without a RECONCILIATION halt (Codex review, PR #78)
- **Reproduce (9060783):** `transition_order(cid, "done", ...)` raised `StateStoreError`, but
  no halt row was recorded.
- **Fix:** an unknown status is now an `illegal_transition` through the halting error path.
  The halt is written after a rollback, and also when an outer transaction swallows the error.
- **Regression:** `test_f122_*`.

### F-123 · P2 · `ingest_order_fills` updated `orders` outside `transition_order` (Codex review, PR #78)
- **Reproduce (9060783):** `store.py` had two `UPDATE orders` sites, and `transition_order`
  could not record a `filled_qty` increase. Both contradict §5.1 ("no other UPDATE path";
  "filled_qty may only increase").
- **Fix:** `_apply_transition` is now the only `UPDATE orders` path. `transition_order` uses it
  after validating the edge, and it accepts any `filled_qty` ≥ the stored value that equals the
  ingested-fill watermark; a decrease halts. Ingestion records fills through the same path with
  the status unchanged (`event="fills_ingested"`, from/to = current status). The spec is
  unchanged: the implementation now conforms to it.
- **Regression:** `test_f123_orders_rows_have_exactly_one_update_path` (AST) and
  `test_f123_ingestion_records_filled_qty_through_the_transition_path`.

### F-140 · P2 · Recovery spacing could round to zero (Codex re-review, PR #78)
- **Reproduce:** `monitor_cycle_seconds=1e-10` became `timedelta(0)`, so two identical post-submission lookups allowed `unknown → staged`.
- **Fix:** the cycle must be finite and ≥ 1 s, and lookups must be strictly increasing and at least one cycle apart.
- **Regression:** two new cases in `test_f120_recovery_needs_post_submission_spaced_evidence`.
- **F-141 (P2) / F-142 (P3), Codex re-review:** `timedelta` rounding (a 1.0000004 s cycle accepted 1 s gaps) and overflow (1e308) are avoided by comparing `total_seconds()` with the unrounded cycle; regressions added.
- **F-143 (P2), Codex re-review:** `total_seconds()` float rounding accepted a 1,000,002 µs gap for a 1.000002 s cycle; the comparison is now exact (integer microseconds vs `Fraction(cycle)`). Regression `test_f143_spacing_uses_exact_microseconds`.
- **F-144 (P2), Codex re-review:** `fromisoformat` truncated a 7-digit fraction, inflating a 0.9999991 s gap to 1 s. Lookup timestamps must now match an exact ISO form (≤ 6 fractional digits, `Z`/`±HH:MM` offset). Regression `test_f144_lookup_timestamps_must_not_lose_precision`.

### F-077 · P2 · A truncated diff could hide excluded reviewer-config changes (Codex review, PR #73)
- **Reproduce:** pad an earlier file so that a later `z/.claude/settings.json` change falls beyond
  `MAX_DIFF_CHARS`. The sanitized review copy omits that path, so the change was in neither the prompt nor the copy.
- **Fix:** if the diff is truncated and any changed path has an excluded component (case-insensitive),
  the review fails closed with a request to split the PR.
- **Regression:** `tests/governance/test_ai_review.py::test_truncated_diff_hiding_excluded_config_fails_closed`
  (the reviewer ran on `fcdb423`); a large ordinary diff is still reviewed.

### F-078 / F-079 · P2 · Rename sources and Git-quoted paths bypassed the F-077 guard (Codex re-review, PR #73)
- **Reproduce:** `.claude/settings.json → ordinary.txt` showed only the destination in `--name-only`.
  `.claude/é.json` was reported quoted (`".claude/Ã©.json"`), so the component check missed it.
- **Fix:** the guard lists paths with `git diff --no-renames --name-only -z` (both rename endpoints,
  NUL-delimited, unquoted).
- **Regression:** `test_f078_renamed_excluded_config_fails_closed`, `test_f079_git_quoted_excluded_path_fails_closed`.

---

## Speculative concerns (not demonstrated; tracked for the relevant phase)

- **S-001 Survivorship/selection bias.** `config/universe.yaml` is today's hand-picked list. Any
  backtest on it overstates performance; reports must label this (Phase 2, #15–#17).
- **S-002 Bull-market dependence.** `momentum_v1` requires `SMH > SMA50`; results from 2016–2026
  are dominated by a historic semiconductor bull run. Walk-forward and sub-period analysis must
  include 2018 Q4, 2020 Q1 and 2022 drawdowns (#17).
- **S-003 Feed mixing.** Volume conditions are not comparable across IEX and SIP; the data layer
  must reject mixed feeds (spec requires it; verify when #9/#10 land).
- **S-004 Pending-order exposure.** `max_gross_exposure_pct` says "incl. pending orders"; the
  risk manager (#19) must count open buy orders at their limit/notional, not only filled positions.

### F-009 · P2 · SDK coercion bypasses strict account blocking-flag validation (Codex, PR #39)
- **Where:** PR #39 head `ad383a7232317819d49f973ad5321ff23885efe7`, `src/semiedge/broker/account.py`, `fetch_account_snapshot` / `_flag`.
- **Reproduce:** using `tests/integration/broker/conftest.py`'s real paper-factory client and fake HTTP transport, parameterize `account_payload[field] = value` for each of `trading_blocked`, `account_blocked`, `trade_suspended_by_user` and values `0`, `"false"`; return the normal clock payload and empty positions. `fetch_account_snapshot(client)` accepts all six, reports the flag as `False` and `is_tradable=True`. Temporary probe command: `.venv/Scripts/python -m pytest -q tests/integration/broker/test_review_probe.py` (6 passed confirming acceptance).
- **Impact:** malformed blocking states are silently normalized by the SDK before strict `_flag` validation, violating the fail-closed contract. No order or live-endpoint bypass demonstrated.
- **Fix requested:** validate original payload types before SDK coercion via a reviewed adapter/strict response model; add the six fake-transport integration regressions expecting `BrokerDataError`, preserving paper-only and read-only guards.
- **Review:** FAIL posted at https://github.com/Ferrsir/semi-edge/pull/39#issuecomment-6533090862. Full existing suite: 406 passed, 1 opt-in smoke skipped; ruff check/format and mypy passed. Offline fixtures only.
- **Fix (implemented, Claude, branch `feature/13-paper-account`):** `fetch_account_snapshot` no longer uses the SDK model methods. It sends the same three `GET` requests through the paper-factory client's own `get("/account" | "/clock" | "/positions")` (no new client, no new endpoint) and validates the decoded JSON with exact types before anything can coerce it: block flags, `is_open` and (when present) `pattern_day_trader` must be JSON booleans (`0`, `1`, `"false"`, `"true"`, `null`, missing → `BrokerDataError`); text must be exact `str`; timestamps must be RFC 3339 strings with an explicit offset (an epoch number or offset-less string, which the SDK would accept, is rejected); responses must be an exact `dict`/`list`. `ReadOnlyTradingClient` now declares only `get(path: Literal["/account", "/clock", "/positions"])`; the safety suite's strict client answers only `get` with one allowlisted path, and the AST scan permits only `client.get("<allowlisted literal>")`, so the read-only surface is unchanged in effect. Paper endpoint guards are untouched and still run before any request.
- **Test evidence:** `tests/integration/broker/test_account_sdk.py::test_sdk_coercible_blocking_flags_fail_closed` holds the six requested regressions (each flag × `0`, `"false"`, real paper-factory `TradingClient` + `FakeAlpacaTransport`), plus missing/`null`/other malformed flags, SDK-coercible clock/`pattern_day_trader`/position fields and non-object bodies; with the previous `account.py` restored, 38 of the 42 cases selected by `-k "coercible or malformed_or_missing"` fail, including all six F-009 cases (accepted as tradable). Full suite `.venv/Scripts/python -m pytest -q`: 539 passed, 1 opt-in paper smoke skipped; `ruff check .`, `ruff format --check .`, `mypy` clean. Offline only, fake credentials.


### F-010 ? P2 ? Shared paper endpoint guard trusted URL display instead of type (Codex, #40)
- **Where:** `src/semiedge/safety/broker.py::assert_paper_client`.
- **Reproduce:** a `str` subclass containing a non-paper URL can return the paper URL from `__str__` or a `.value` property. The old guard accepts it while URL concatenation retains the underlying non-paper destination. Regressions: `pytest -q tests/safety/test_broker_factory.py -k disguised`. This was independently reproduced against the pre-fix source, without making a request.
- **Impact:** future callers relying only on the shared guard could accept an incorrectly configured client. The existing factory still constructs paper=True; no live request or order was demonstrated. PR #39 already has a local compensating check.
- **Fix:** accept only identity-equal SDK `BaseURL.TRADING_PAPER` or an exact builtin `str` matching the paper endpoint (existing trailing-slash support retained). Never coerce arbitrary `.value` or display representations. Error remains sanitized.
- **Tests:** seven regression/compatibility cases cover two disguises, a custom value wrapper, accepted SDK/string representations, and factory rejection of a disguised constructed client. Full suite: 219 passed; Ruff check/format and mypy passed. Offline fixtures only; no risk ceiling or trading permission changes.


## PR #45 review fixes ? F-013, F-014, F-015

### F-013 ? P2 ? Future/in-progress sessions accepted as completed
- **Where:** `data.csv_import.parse_csv_bars` and `data.fixture_ingest.ingest_fixture`.
- **Confirmed reproduction:** before the fix, a 2031-03-03 row, a 2099-12-31 cutoff on a historical row, and a Saturday cutoff all passed. Reproduced offline against PR head 5df112e using its exact source; no network or vendor data.
- **Impact:** fixture provenance could call future or unfinished sessions completed, violating the no-future-bars contract.
- **Fix:** require an injected aware `now` at all library entry points; the CLI passes the real UTC clock. Require cutoff and every input row to be an XNYS session closed plus a validated settlement delay (30 minutes by default). Reject future/unsettled rows even if after the historical cutoff. Record the actual last session and missing-session dates separately from the cutoff.
- **Regression evidence:** `tests/unit/test_csv_completion.py` covers regular close boundaries, settlement equality, July 3 early close, DST, offset clocks, future rows/cutoffs, weekends, holidays, malformed clocks/delays and gap recording. The integration CLI test confirms a future cutoff writes no artifact.

### F-014 ? P2 ? Fixture ancestor could permit vendor-cache pollution
- **Where:** `data.fixture_ingest.ingest_fixture` output validation.
- **Confirmed reproduction:** the old ancestor-name guard accepted a path under `fixtures/data/raw/bars/daily/feed=iex/adjustment=raw/`.
- **Impact:** malformed fixture output in the vendor layout can break real-cache reads/status/fetch, though the store rejects its provenance rather than reading it as market data.
- **Fix:** require the immediate resolved parent to be named fixture/fixtures, and reject the vendor raw/bars/daily sequence and feed=/adjustment= components anywhere in the destination.
- **Regression evidence:** five vendor-layout and nested-parent cases in `tests/integration/test_fixture_ingest.py`; existing exclusive creation/symlink tests remain.

### F-015 ? P3 ? Input-domain and coverage gaps
- **Where:** CSV volume parsing, supported session range and fixture metadata.
- **Fix:** validate share volume using exact decimal integrality/sign and a float64 exact-integer ceiling; reject fractional, negative-zero and oversized values. Explicitly limit the importer to sessions from 1990 onward. Preserve gaps without filling and list missing sessions through the cutoff; mark adjustment unknown. No claim of vendor point-in-time availability or complete event coverage.
- **Regression evidence:** exact-volume, pre-history and missing-session tests. Additional library UTF-8 error normalization and interrupted-write cleanup are covered by integration tests.
- **Remaining limitation:** output publication is exclusive but not atomic for concurrent readers; consumers must wait for command success. No vendor connection, broker request, credential access, risk-limit or strategy change occurred.
## Dashboard review fixes ? PR #49 (F-016..F-023)

- **F-016 / P2, refresh drift:** Unknown board IDs and statuses previously vanished or became READY. The parser now requires both source sections, validates every board/review row and rejects unknown/duplicate identifiers, statuses or missing roadmap metadata. GitHub result limits fail explicitly rather than truncating. Missing gh on PATH fails explicitly. Previous snapshots remain unchanged on errors; successful writes replace atomically. Python regression fixtures cover each failure class and successful source preservation.
- **F-017 / P2, stale claims:** Hero phase, phase progress, owner-blocker count and callout now derive from tasks. Review-card notes come from the parsed Review queue, not PR-number-specific literals. Snapshot regenerated from current board and GitHub. Research rows are explicitly labeled roadmap placeholders and use real issue open/closed state. DOM regressions change source states and confirm the UI changes with them.
- **F-018 / P3, URLs:** Only known internal hash routes and HTTPS URLs under the exact repository origin/path are clickable. Malformed/javascript URLs render inert text; DOM regression verifies no unsafe anchor.
- **F-019 / P3, PR association:** PR numbers use word boundaries, preventing #4 from matching #45. DOM regression covers both links in one snapshot.
- **F-020 / P3, ignored source:** Root gitignore explicitly includes project-status/dist. Repository hygiene scans web source extensions and ignores installed dependencies. A required dashboard-tests CI job runs npm ci --ignore-scripts and npm test.
- **F-021 / P3, typing:** Refresh helpers are typed and explicitly included in strict mypy scope.
- **F-022 / P3, browser storage:** Null/array/scalar/invalid local checklist values become an empty checklist; only known boolean fields survive. DOM regressions cover all malformed shapes.
- **F-023 / P3, local paths:** Documentation uses relative checkout paths; publishing still uses the existing private Site identity. No personal machine paths are required to refresh.
- **Scope/evidence:** Local crafted snapshots, stubbed GitHub responses and DOM tests only; no trading/credentials. Source timestamps disclose snapshot freshness. Browser layout remains unverified; this dashboard is a project tracker, not the operational trading UI.

### Dashboard follow-up F-028 / F-029 (P3)
- Restored the hero separator, roadmap arrow and completion checkmark with Unicode escapes to prevent shell encoding loss. DOM regression rejects question marks in the hero.
- Setup cards now describe instructions and guides, rather than asserting an unselected earnings source or unresolved credential status. Local checkmarks remain personal reminders, never integration evidence. DOM regression verifies the stale provider claim is absent.
- Rebased on current main, preserving both ingestion and dashboard audit sections. Hosted publishing remains blocked by Sites Git client availability; no updated deployment is claimed.


## F-036 / P2 / Unverified retained adjusted sessions (#63)
- **Where:** data.store._check_adjustment_basis. Independently found by the Codex data-boundary audit and reproduced by the coordinator on merged main.
- **Reproduction:** stored Jan2..5 OHLC100/volume100. A reverse1:2 split Jan3 followed by forward2:1 Jan4 restates only Jan3 to OHLC50/volume200. A new refetch missing Jan3 has matching Jan2/Jan4 anchors; the old guard accepted [100,100,100,100] instead of [100,50,100,100]. Fetch timestamps arbitrate correctly; this is distinct from F-024.
- **Impact:** a retained historical row can remain on the wrong basis, distorting indicators and P&L, despite matching neighboring closes. The price-anchor proof in the old contract was insufficient for multiple opposite events.
- **Fix:** until verified corporate-action/basis evidence exists, every retained adjusted session must occur in incoming history. Missing retained rows require a full stored-range refetch; existing overlapping close comparisons remain. Raw append semantics, source checks and atomic publication are unchanged. This intentionally rejects formerly accepted partial adjusted appends/backfills and gapped refetches, even when surrounding prices match.
- **Evidence:** new reverse/forward gap test failed before the fix (DID NOT RAISE); now verifies rejection leaves exact original Parquet bytes and frame unchanged, followed by successful full-history recovery. Existing adjustment-basis and timestamp tests retained, with legacy mixed fetch timestamps seeded explicitly; generic correction tests supply full coverage. No strategy/risk ceiling or trading permissions changed. Claude cross-provider review pending.

## Offline split normalization implementation (#46)
- This is a new isolated research utility, not a newly discovered production bug. Contract: `docs/specifications/split-normalization.md`; implementation: `data.splits.normalize_raw_splits`.
- Only explicitly RAW bars are accepted; the output is tagged split-adjusted and rejected on a second invocation. Events require symbol, effective session, exact positive integer share counts and aware knowledge timestamps. Duplicate/conflicting effective sessions fail explicitly.
- Applied events must be both effective by as_of and known by the caller's cutoff. Future rows are excluded; the as_of session must have closed at that cutoff. Pre-effective prices/VWAP divide and volume multiplies by new/old shares; trade counts remain unchanged. Invalid inputs and numeric overflow/underflow raise; inputs remain unchanged.
- Historical evidence at initial a225f7c implementation: 35 deterministic unit cases covered forward/reverse/fractional/multiple splits, conservation, effective boundaries, historical prefixes, information cutoffs, timezone boundaries, malformed events/frames and arithmetic failures. Full offline suite: 806 passed, one opt-in paper smoke skipped; Ruff check/format, mypy and Bandit passed.
- Limitations: no vendor event ingestion or ledger-coverage claim; no positions/orders/store/scanner integration; knowledge timestamps must be supplied from genuine historical availability evidence. This utility does not establish strategy performance or readiness for execution. Claude cross-provider review required.

### PR #61 cross-provider review fixes (F-031..F-035)
- Claude Code independently reviewed a225f7c using read-only source tools, verdict FAIL. The coordinator posted the report summary on PR #61. Reviewer did not execute tests; the following reproductions were subsequently executed by Codex.
- **F-031 / P2:** events generator exhausted by validation. Materialize the iterable once. Regression observed old applied=() with raw close100 tagged split; fixed result includes the event and close50.
- **F-032 / P2:** supplied already-effective but not-yet-known event left a mixed raw basis labelled adjusted. Fail explicitly with SplitDataError; never use future event information to adjust historical values. Revised fixture has an actual 2:1 price jump and raises on the unresolved event. Future-effective events remain excluded.
- **F-033 / P3:** require explicit RAW enum and raw frame provenance tag, reject missing attrs. Document that stripped/relabelled provenance cannot be inferred from prices, and ledger coverage is still unverified.
- **F-034 / P3:** validate numerical values and session membership on the historical prefix. Future NaNs/non-sessions no longer change earlier results. Full-frame structural schema validation remains required and documented.
- **F-035 / P3:** added applied-event prefix/effective-date equality, nested nonempty attrs isolation, early-close equality, maximum accepted share count and unsupported pre-1990 ledger cases.
- Old-source regression evidence: four selected tests all FAIL when PYTHONPATH points to the unchanged a225f7c review checkout; they all PASS on the new implementation. Focused suite: 39 passed. No network, credentials, broker requests or risk/strategy changes.

## #68 follow-ups (F-041, F-050, F-051)
- **F-041 / P3:** Split normalization composes each row's later-event ratios exactly with Fraction, then applies the final factor once. A net factor one leaves floats unchanged; float64 representation/rounding and explicit numeric overflow/underflow refusal remain. Exact-equality inverse-chain regression fails on the old source and passes now. Cumulative factors outside float64 representation raise rather than clamp. Focused split suite:43 passed.
- **F-050 / P3:** docs/ADJUSTED_CACHE_RECOVERY.md and the Phase1 interface contract describe start/end coverage constraints, permanently omitted vendor sessions, preserved original provenance and deliberate rebuild in a new empty cache root. Fetch success is not quality/actionability proof; no automatic deletion, unofficial replacement or invented bar is permitted. No cache was deleted or network contacted to write this guidance.
- **F-051 / P3:** Gap/partial-append tests match the specific "unverified for retained sessions" refusal rather than the ambiguous "full stored range" text shared by older anchor failures.
- **Additional review notes:** events=None now raises explicit SplitDataError; initial test totals above are marked historical. The two new inverse-chain/None regressions both failed against the unchanged pre-fix source, and now pass. No new strategy, risk ceiling, broker or credential changes. Claude cross-provider review required.

## F-060 / P2 / Nested JSON log credentials escaped pattern redaction (#29)
- **Where:** logconfig._PATTERNS / _RedactingFormatter; reproduced by the independent security boundary harness.
- **Reproduction:** configure_logging with registered fixture secrets, then log extra={"payload":{"authorization":"unregistered-fixture-token"}}. Existing post-format patterns did not recognize quoted JSON credential keys, so the token remained in the rendered JSON line. The new assertion failed on the old implementation; all inputs are hand-written fakes.
- **Impact:** credential-labelled broker/HTTP metadata not already registered in settings could appear in nested log extras. Registered settings secrets were already masked; this closes the defense-in-depth gap rather than claiming they had leaked.
- **Fix:** mask quoted JSON credential fields including escaped value characters and plaintext bearer authorization headers, preserving the JSON envelope. Regression tests verify nested APCA/API/token/authorization fields and valid JSON after redaction.
- **Additional #29 primitives:** security.redaction builds the configured redactor (including NFC display representations), deep-copies/redacts strict JSON values/keys, rejects cycles/nonfinite/unsupported/colliding/oversized structures without echoing inputs; security.untrusted normalizes and bounds exact strings, strips controls/bidi and escapes display/mentions. No command/SQL/path/order use is permitted.
- **Evidence/scope:** deterministic logs + temporary parameterized SQLite boundary harness, malicious text fixtures, large/control strings, unchanged settings/input assertions, AST evaluation-call guard with one SafeLoader exception. This is not a claim of engine/outbox/dashboard integration: those modules do not yet exist; #29 remains open for consumer integration and the full end-to-end scenario. No broker or credential access, governance change or risk/strategy modification. Claude cross-provider review required.

## Security follow-ups from Claude review of PR #67 (#74)

- **F-070 / P2 ? unregistered credential representations:** `logconfig.SecretRedactionFilter.redact`, `JsonFormatter.format`, and `security.redaction.redact_json` previously disagreed on credential keys and handled nested log extras only after serialization. Fake dict-repr authorization, Basic auth, token query parameters, standalone Bearer text, normalized header/key spellings and credential-labelled list/dict/non-string values reproduced the gap. A shared pure `_redaction.credential_key` and structural walker now mask the entire labelled value before serialization; text assignment/authorization patterns cover the listed representations. The helper has no security/logging/config imports, avoiding the existing package import cycle. Regressions are in `tests/safety/test_security_followups.py`.
- **F-071 / P3 ? escaped registered secrets:** log sets are traversed structurally and repr-escaped registered forms are covered before JSON encoding. Fake backslash/quote/newline secrets in sets and KeyError traces no longer survive. Strict persisted JSON continues to reject unsupported objects; logging adapts/stringifies them only through redaction, with safe fallbacks.
- **F-072 / P3 ? truncation/cleaning before masking:** `UntrustedText.from_raw(..., redactor=...)` masks raw text before normalization/control removal/truncation. Regression cases cover a key crossing the2000-character boundary and a tab-containing registered secret. Credential-bearing consumers must supply their configured redactor; direct construction/no-redactor calls provide inert text only and cannot guarantee secret masking. Future engine/notifier integration remains #29.
- **F-073 / P3 ? corrupted JSON log envelope:** JSON fields (including exception text) are redacted before encoding exactly once; no line regex runs over the encoded JSON. Bare assignment values consume backslash escape units atomically rather than truncating the credential at a backslash. Quoted/backslash auth error regressions parse every resulting log with json.loads.
- **F-074 / P3 ? mixed output escaping:** `for_html` escapes HTML text only; `for_discord` escapes Markdown and neutralizes mentions without HTML entities. `for_display` is a compatibility alias for Discord/Markdown. Tests cover apostrophe entities, ampersands, HTML delimiters, Markdown and mentions. The future Discord notifier must additionally send allowed_mentions={"parse": []}; this patch does not invent or claim that absent transport integration.
- **F-075 / P3 ? unbounded normalization and separators:** normalization input is capped at8000 codepoints before NFC and filtering; output remains capped at2000. Zl/Zp/Co are now stripped alongside controls/format/surrogates. A monkeypatched normalization probe asserts the input bound, rather than relying on timing, and explicit separator/private-use fixtures verify removal.
- **F-076 / P3 ? static evaluation guard gaps:** the safety test now detects pickle.load, marshal.load(s), yaml.full_load/load_all/unsafe_load_all, shelve.open, compile, __import__, and literal getattr(builtins, eval/exec), including aliases. Eleven additional AST-string probes exercise detection; the exact one safe YAML loader exception is unchanged. This is a bounded static guard, not a proof against arbitrary dynamic Python behavior.
- **Evidence:** the65-case new regression file has60 FAIL/5 PASS with imports explicitly verified against unchanged pre-fix c3eb3dd source, and65 PASS on the fixes. Combined security/logging selection111 passed; full offline suite1283 passed, one opt-in credentialed paper smoke skipped. Ruff check/format, mypy44 source files and Bandit pass. Tests use fake values only; no real credentials, broker/vendor calls, risk/strategy/governance or production safety-guard changes. Claude cross-provider review is required before merge.
- **Remaining #29 scope:** actual engine/state/outbox/dashboard end-to-end redaction and notifier transport controls remain unimplemented consumer integration. No readiness/profitability claim follows from this boundary harness.

### PR #76 automated review follow-up (F-070/F-073)
- The GitHub Codex inline review of d20bb3c found a P2 regression: unquoted `api_key=abc` followed by a backslash and a fake private suffix masked only abc and leaked the suffix. Reproduced offline with fake text before changing code; the existing test had asserted only a redaction marker, not suffix absence.
- The unquoted-value parser now consumes escaped characters and a terminal backslash as complete units. This masks the entire credential while preserving direct encoded-JSON escape boundaries. Nine regressions assert suffix absence, both log formats, exact parsed messages and valid direct JSON.
- This is a code/evidence response to the existing F-070/F-073 scope, not an approval or dismissal of the automated report. Claude and automated re-review of the latest head are requested; no review status was modified or resolved manually.
## PR #76 follow-up fixes (F-100..F-104)
- **F-100 / P2:** credential assignments with unterminated quotes now mask to the next delimiter or line ending, instead of skipping redaction. Escaped newlines are consumed in both quoted and unquoted credential values. Eighteen regressions cover text logs, valid JSON logs and persisted `redact_json` strings; every case fails on reviewed head 288ed94 and passes after the fix. All values are synthetic.
- **F-101 / P3:** `UntrustedText.from_raw` now redacts after cleaning as well as before it, with the second pass before truncation. Four regressions cover zero-width/NUL separators reassembling a registered secret, including across the display cap. All four fail on 288ed94 and pass now.
- **F-102 / P3:** remaining unregistered free-text forms are explicitly documented as defense-in-depth follow-ups in open #74/#29: URL userinfo, encoded assignments, textual lists, marker aliases, repeated empty quotes and PEM blocks. This change does not claim a complete credential grammar or permit raw-secret persistence. Registered values remain mandatory at credential-bearing boundaries.
- **F-103 / P3:** documented deliberate substring over-redaction and the absence of an allowlist. Reconciliation consumers must use dedicated validated identifier fields/columns rather than depend on redacted credential-like JSON keys retaining their values.
- **F-104 / P3:** JSON encoding now runs inside the safe fallback boundary. Oversized integer encoding produces a valid fallback record with timestamp, logger and level, and no original payload. Its regression fails on 288ed94 and passes now.
- Validation after rebasing: `pytest -q -p no:cacheprovider` passed1700 tests/two skips (Windows symlink and opt-in paper smoke), with13 pandas deprecation warnings. Ruff check/format, mypy (66 source files) and Bandit passed. Focused security suite143 passed. No credentials, broker requests, trading permissions, risk ceilings or strategy changes. Claude exact-head re-review remains required; publishing awaits the bot connection.

## PR #82 review fixes (F-160..F-164)
- **F-160 / P2:** the dashboard now calls `semiedge.strategy.exits.held_sessions`, matching ADR-005: entry counts as one. Three persisted-position/equity regressions cover entry day, the next session over a weekend, and ten sessions spanning Thanksgiving. All fail against f5a99d0 with actual counts 0/1/9 versus required 1/2/10; all pass with the fix. The documented convention is corrected.
- **F-161 / P3:** documented that current CI omits the dashboard extra and therefore skips the ten Streamlit AppTest cases. Local validation installs the locked extra and runs all ten cases. No CI settings were changed.
- **F-162 / P3:** replaced the stale failed-resolution/unchanged-lockfile account with the actual optional dependency and locked-install instructions.
- **F-163 / P3:** removed the session-specific pytest temp ignore pattern.
- **F-164 / P3:** the dependency audit includes `--all-extras` through merged PR #87; verified in the independent post-merge review.
- Validation after rebasing: `pytest -q -p no:cacheprovider` passed1632 tests/two skips (Windows symlink and opt-in paper smoke);13 pandas deprecation warnings. All ten real Streamlit AppTests ran. Ruff check/format, mypy (69 source files) and Bandit passed. This does not change trading strategy, risk ceilings, broker permissions or protection settings. Claude exact-head re-review is required.

## Independent review wave: #91, #92, #88, #89, #87
- #91 at 01d80fa: PASS; 125 governance tests passed and one Windows symlink test skipped, Ruff check/format and mypy passed. Restricted owner approval remains separate.
- **F-165 / P2 / #92 at 28fd2b9:** `require_last_push_approval: true` contradicts the runbook's approval-free board path despite numeric approval count zero. This is an inference from GitHub's documented setting semantics, not a production enforcement test. Author must align the intended approval policy, JSON, documentation and regression; #7 must demonstrate enforcement. Four current ruleset tests and Ruff check/format pass; previous full governance suite 121 passed/one skip. No rule was activated or changed during review.
- **F-166 / P1 / #88 at a7e8389:** default urllib redirects forward the Finnhub token to a different host after only the original URL is allowlisted. Offline real-opener/fake-HTTPS-handler reproduction records the synthetic token at both finnhub.io and untrusted.invalid and returns 200. Reject redirects or validate every hop/origin without forwarding credentials. Sockets were forbidden in the completed reproduction; no real credential was used.
- **F-167 / P2 / #88 at a7e8389:** cache parsing accepts `events={}` (also empty string) as an empty event list. Two otherwise healthy, fresh malformed caches resolve as verified no report instead of unavailable. Require exact cache container/field types and cache-to-risk regressions. The existing full suite passed 1696 tests/one opt-in skip with 13 dependency deprecation warnings; Ruff check/format and mypy passed despite both separate reproductions. Author fixes and exact-head re-review are pending.
- #89 at c970fc7: PASS; 16 document/snapshot tests and the documented version/config/synthetic-scan/synthetic-backtest commands succeeded. No performance claim or broker request.
- #87 post-merge head 7f6e2b6 (squash 56cd3a8): PASS; 14 disposable-git classifier cases passed and all four aggregate Python gates accepted success and rejected every individual failed dependency. No measured Actions-usage saving or trusted-check provenance is asserted.
- All five review verdicts and reproductions were posted on their respective PRs. Other agents' worktrees, the main snapshot change and local artifacts were preserved.
- #94 post-merge at2198e29: source review PASS prepared. The moved board preserves the complete old board/queues/log, apart from the intended filename reference and one appended migration note. Snapshot code and regression files match those exercised by the dashboard full suite. The policy still restricts AGENTS.md but does not restrict BOARD.md. Posting awaits the bot connection.
- #95 at96f8fa6: F-165 source correction reviewed PASS, with130 governance tests passed/one Windows symlink skip and Ruff check/format passing. Last-push approval is off; code-owner review and stale-approval dismissal remain on. Owner activation and #7 enforcement tests remain separate. Posting awaits the bot connection.
## Corporate-action core (#18; independent offline implementation)
- Implements exact typed event terms, SplitEvent mapping, immutable per-symbol atomic Parquet ledger, bounded raw Alpaca DATA-only GET adapter, and explicit cache-consistency results. No broker calls, credentials, order/position mutation or automatic data repair.
- Adapter knowledge timestamps require a caller-supplied evidence resolver; no resolver is configured and no historical availability/coverage claim is made. SDK0.44 models have process/ex dates, not announcement timestamps; official corporate-action API documentation warns about data availability delays. Query bounds process_date, not ex_date. Unsupported/incomplete data raises MarketDataError, never partial/empty success on errors.
- Missing ledgers raise explicitly; empty writes do not certify no events. Exact count persistence uses strict JSON payloads in schema-versioned Parquet; conflicting immutable event terms/sources reject; atomic failures preserve original bytes.
- Proposed P2 contract clarification: a raw split-ratio discontinuity in already split-adjusted bars remains inconsistent even if explained by a matching split. The old section14 wording conflicted with its no-false-stop/breakout acceptance. A hand-written mixed snapshot fails the new proposed check; a complete normalized refetch passes. This is a proposed data-policy tightening for Claude review, not a claimed defect in a previously shipped checker. It is not activated in scanner/engine consumers by this core PR.
- Evidence:66 focused safety tests pass; initial full suite1244 passed/1 credentialed smoke skipped; post-rebase1273 passed/1 skipped; Ruff/format/mypy/Bandit clean. Fixtures include reverse-split feature breakout and a same-basis stop-level harness, not a complete backtest lifecycle. #18 remains open for verified knowledge-source provisioning, coverage policy and scanner/backtest/engine integration. All fixtures hand-written.
## PR #77 review fixes (F-110..F-113)
- **F-110 / P2:** apply the existing §14 split-after-fetched_at refusal before discarding events beyond the stored last session. This deliberately implements review option (a), with no new as_of argument: announced future splits also require refetch under the conservative existing rule. Removed the contradictory prefix exemption. The exact Jan2..5/Jan8 regression fails on 96d6c65 and passes now.
- **F-111 / P2:** on a split ex-date compare the log price return to no basis change and to the raw split basis change. At least as close to the raw change means mixed-basis suspicion and full refetch, even below the 35% generic threshold. Three fractional forward/reverse split regressions with a +0.5% market return fail on 96d6c65 and pass now; adjusted controls stay consistent. Log returns use the difference of price logs, avoiding ratio-underflow errors.
- **F-112 / P3:** sum distinct same-day cash dividend amounts with `math.fsum` before testing the price-return explanation. Overflow remains unexplained/fail-closed; ALL-adjusted history cannot use cash dividends as an explanation. The 40+5 /100-to-55 regression fails on 96d6c65 and passes now. Fixed 1e-6 cash matching remains best-effort and conservatively rejects some market-return cases, documented explicitly.
- **F-113 / P3:** split/reverse-split constructors now require supported exchange-session ex-dates, including ledger loading. Four holiday/weekend regressions fail on 96d6c65 and pass now.
- Validation after rebasing: `pytest -q -p no:cacheprovider` passed1666 tests/two skips (Windows symlink and opt-in paper smoke), with13 pandas deprecation warnings. Ruff check/format, mypy (66 source files) and Bandit passed. Focused suite74 passed; all nine review regressions failed on the original head. No strategy/risk-ceiling change, real data, network request, credential or consumer activation. #18 remains open for verified coverage/source provisioning and integration. Claude exact-head re-review is required; publishing awaits the bot connection.

## F-180 / P1: actual fill risk in dip portfolio replays (#154)

- The #135/#139 specs explicitly size by planned signal risk and reduce fills only
  for position/cash caps; #144 aliases the same-day replay. Thus the code matches
  those sizing clauses, but an entry gap can violate the portfolio's actual
  entry-to-stop risk budget. Planned-R statistics and actual dollar risk are
  different quantities and must both remain explicit.
- Twenty-one offline regression cases fail on original #144 head `f309c80`:
  `uv run pytest -q tests/safety/test_dip_backtest.py
  tests/safety/test_intraday_dip_backtest.py tests/safety/test_gap_reversal_backtest.py
  -k 'gap_up_fill or caps_actual_fill_risk'`. They cover all three account models,
  entry slippage, one-share refusal, and a real G2 signal generated from hand-built
  bars. Example daily replay: $50 budget, stop $96, fill $110, 11 shares/$154 risk.
- Committed a prospective conservative sizing amendment at `d191030` before the
  implementation and before any new market-data run. Fill quantity is additionally
  capped by actual slipped entry minus stop. Reservations never increase, and a
  zero quantity uses `fill_over_cap`. Signals, exits, gates, and planned-R
  denominators remain unchanged. One-share signal studies are unchanged.
- Validation: all 83 focused cases pass; full suite 2330 passed/two expected skips;
  Ruff check/format, mypy and CI-threshold Bandit pass. No market outcomes were
  recomputed and no holdout was reused. Existing historical portfolio records are
  not revalidated by this amendment. Subsequent stop gaps and exit slippage can
  still produce larger realized losses than planned risk.
- Previous broad PASS comments for #135/#139/#144 require this tracked portfolio
  safety follow-up. Claude exact-head review of the correction and owner approval
  remain required. The distinct #130/F-179 correction is still PR #152.


## 2026-11-15 — owner-requested open-PR review (#172, Codex)

Reviewed in isolated `../semi-edge.worktrees/codex-review-20261115`; GitHub writes as Ferrisfy.
No credentials read, broker/vendor requests, orders, strategy tuning or market-data reruns.
Existing market-result documents were checked for preregistration/order and labeling, not independently reproduced.

| PR | Exact head | Whole-PR verdict |
|---|---|---|
| #163 | 0828206d66541905fa3f1ac54df756cf5abfa176 | FAIL F-188 (contract incomplete) |
| #164 | 8346e7a419da1a1c85389ccefa766ebaeeafbde3 | FAIL F-183..F-187 |
| #166 | d7e36e48bfdb7debf13447169040a57bc5331aa0 | PASS; GitHub refused merge pending Ferrsir code-owner review |
| #167 | 4172d3fe61a056220dd68e80ccb0b910ecfe1abe | PASS; inherits restricted #166 |
| #158 | 0e893353df872ec48430317f1a6af992090c13f5 | FAIL inherited F-179; prior Claude PASS covers the F-180 correction |
| #160 | 3049d996498efaae08d73024d3c0733788cf706c | FAIL inherited F-179; no additional ORB defect found |
| #170 | af4a1fb3aa8cf27ba8d31e47ab3f872e2bf1bced | FAIL inherited F-179; no additional closing-momentum defect found |

### F-183 — SIM pending buys can overdraw a cash account (P1, OPEN, #164/#172)

`src/semiedge/broker/sim.py:send_order/_fill/_buying_power`: pending BUYs reserve nothing;
actual fills do not recheck affordability. At $1,000 settled cash, two pending 8-share BUYs,
each estimated and filled at $100, are accepted and produce cash **-$600**. A gap can also
overdraw a single order. Reserve pending exposure and enforce affordability at actual fill,
with explicit rejection/capping semantics and deterministic multi-symbol/gap tests.

### F-184 — SIM ignores simple limit prices and time-in-force (P2, OPEN, #164/#172)

`sim.py:on_bar` fills every simple order at the next open. A $90 BUY limit fills at $100 on a
bar whose OHLC are all $100. TIF is never applied, so DAY/OPG can survive into later sessions.
Reject unsupported shapes or implement limit and expiration semantics; never silently treat
a limit as market.

### F-185 — SIM accepts canonical foreign namespaces (P2, OPEN, #164/#172)

`sim.py:send_order` checks only whether the injected parser returns non-None. The canonical
parser deliberately parses every namespace, and the gateway has no expected-namespace field.
With the same constructor/parser as the PR tests, an ID for `namespace("foreign-store")` is
accepted. Bind/check the expected namespace and define consistent read/adoption handling.
Parser injection itself preserves the broker/execution import boundary and is acceptable.

### F-186 — same-session calls prematurely settle sale proceeds (P2, OPEN, #164/#172)

`sim.py:start_session` discards its date. Sell 10 shares at $100 after a $1,000 purchase from
$5,000; settled cash is $4,000 and unsettled proceeds $1,000. Calling `start_session(DAY)`
again for that same day yields $5,000 settled and zero unsettled. Track real session
transitions and reject or safely ignore repeated/backward/non-session settlement calls.

### F-187 — invalid bars corrupt SIM accounting (P2, OPEN, #164/#172)

`sim.py:SimBar/on_bar` has no input validation. An accepted pending BUY on a NaN-open bar
is filled at NaN and turns cash into NaN. Validate aware timestamps, finite positive consistent
OHLC and nonnegative volume before changing the cursor, marks, orders, cash or positions.
A rejected batch must leave all state unchanged.

### Synthetic SIM reproduction

At #164's exact head after `uv sync --locked --extra dashboard --system-certs`, run this
Python in the checkout (the helper module uses only hand-built bars and a frozen clock):

```python
from tests.safety.test_sim_gateway import DAY, _bar, _cid, _entered, _gw, _k
from semiedge.broker.gateway import OrderRequest
from semiedge.execution.client_ids import make_client_order_id, namespace
from semiedge.risk.types import OrderSide

gw, _ = _gw()
gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
req = OrderRequest(_cid("entry"), "NVDA", OrderSide.BUY, 1,
                   "limit", "day", limit_price=90.0)
gw.send_order(req)
gw.on_bar(_k(1), {"NVDA": _bar(100.0)})
assert gw.lookup_order(req.client_order_id).filled_avg_price == 100.0

gw, _ = _gw(model="cash", cash=1000.0)
gw.on_bar(_k(0), {"NVDA": _bar(100.0), "AMD": _bar(100.0)})
for sym in ("NVDA", "AMD"):
    gw.send_order(OrderRequest(_cid("entry", sym), sym, OrderSide.BUY,
                               8, "market", "day"))
gw.on_bar(_k(1), {"NVDA": _bar(100.0), "AMD": _bar(100.0)})
assert gw.cash == -600.0

gw, _ = _gw()
gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
foreign = make_client_order_id(namespace("foreign-store"), "entry", DAY, "NVDA", 1)
assert gw.send_order(OrderRequest(foreign, "NVDA", OrderSide.BUY,
                                  1, "market", "day")).status == "accepted"

gw, _ = _entered(model="cash")
gw.send_order(OrderRequest(_cid("flatten"), "NVDA", OrderSide.SELL,
                           10, "market", "day"))
gw.on_bar(_k(2), {"NVDA": _bar(100.0)})
gw.start_session(DAY)
assert (gw.cash, gw.unsettled) == (5000.0, 0.0)

gw, _ = _gw()
gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
gw.send_order(OrderRequest(_cid("entry"), "NVDA", OrderSide.BUY,
                           1, "market", "day"))
gw.on_bar(_k(1), {"NVDA": _bar(float("nan"))})
assert gw.cash != gw.cash
```

All assertions describe reproduced faulty behavior, not the required fixed behavior.

### F-188 — same-day execution contracts and parity remain unresolved (P2, OPEN, #163/#172)

`docs/specifications/intraday_execution.md` requires repeated same-session decisions and
stop-only protection, but the session-only ID/store invariant and finite-target/order schema
cannot represent these. The author's PR comment acknowledges all three gaps; the amendment
needs explicit interfaces, compatibility/migration rules and acceptance tests before a runner.
Acceptance also simultaneously requires exact backtest parity and a missing-last-bar exit
at the next available price; the current shared study/replay instead substitutes the last
known close. State the normative behavior and report implications. Define a clock-triggered
flatten that still runs when the final feed bar never arrives, including bounded cancel,
confirmation, re-read and halt paths.

### F-179 — inherited risk-cap blocker reproduced on newest stack (P1, OPEN, #146/#172)

#158 fixes dip/intraday_dip; it does not contain #152's intraday_v1 fix. The unfixed
`src/semiedge/backtest/intraday.py` is identical in #158/#160/#170, all targeting main.
At #170, copying `tests/safety/test_intraday_backtest.py` from
`05feb093403bda31a1a70e2ef90127908ec5d5fc` to a separate test module and running
`uv run pytest -q tests/safety/test_review_f179.py -k "gap_up_fill or favorable_fill"`
gives **9 failed, 1 passed**: $110 fill/$99 stop buys 11 shares ($121 risk vs $50 budget);
$160 fill buys 7 shares even though one share risks $61. All three account models fail.
Integrate #152, reconcile the stack with main, and re-review exact heads before merge.
Scope-only PASS on F-180 or new signals does not clear this whole-PR blocker.

### Validation and disposition

- #164: 84 existing client-ID/gateway/SIM tests pass; five synthetic defect probes above reproduce.
- #166: 106 mode/risk-manager tests pass.
- #167: full `uv run pytest -q`: 2220 passed, two expected skips.
- #160: ORB/dip/intraday-dip/gap-reversal focused suite: 92 passed.
- #170: full `uv run pytest -q`: 2350 passed, two expected skips; transplanted F-179 tests fail separately.
- `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy` pass on each reviewed code head.
- Expected skips: Windows symlink privilege and opt-in paper account smoke; the smoke was not enabled.
- GitHub required CI aggregates were green on all original open heads. GitHub rejected #166 merge
  with "Waiting on code owner review from Ferrsir"; no bypass or owner-account approval was attempted.
- #152 already has Claude PASS at 05feb09; #129 needs conflict resolution and code-owner review.
  #130/#135/#139/#144 remain unmerged predecessors; #157 is Codex-authored and still needs Claude.
- #150 closed as superseded by #170's preregistration; no strategy eligibility or trading approval.
- Claude's new #173 screen is active work; its uncommitted implementation was not touched.

Next finding ID: **F-189**.

## Recovery audit, 2026-11-28 (Claude lead; Codex `codex exec --sandbox read-only` reviews)

Reviews of local branches `integration/f179-stack` at `ea13c96` (PR #182 plus a merge of #152 plus
swing fill-risk tests) and `feature/recovery-audit` at `ed56605`. F-190..F-194 and F-203..F-210 were reserved
for these reviews and not used; the next free ID is F-211.

### F-189 — daily engine fills approved shares without an actual-risk cap (P1, OPEN, Codex)

`src/semiedge/backtest/engine.py:open_session` fills `approved_shares` at the slipped open and
checks only cash. Reproduced with `tests/backtest_fixtures.py` (`scenario`, one bar
16/16.5/15/16): 10 shares at $16 with a $9.50 stop, $65 of entry-to-stop risk against a $25
budget. This follows `phase2-4-interfaces.md` §3.2 step 3 (an `opg` market order cannot be
withdrawn), so the fix is the F-200 spec amendment plus the matching engine change, not a recap
at the fill. Only the retired momentum_v1 uses this engine.

### F-200 — replay actual-fill caps model an order that cannot be placed (P2, OPEN, Claude)

The #152 and #158 caps (and `swing.py`) shrink the quantity after the fill price is known. A
market order cannot do that, so the replays downsize after gap-ups and keep size after gap-downs
in a way no broker order reproduces. Proposed replacement execution model (not an equivalent, see
F-202): send the reserved quantity as a limit at `stop + budget / qty` (capped by the position
limit), filled at the open only, expiring unfilled after the open bar. Where the resized replay
buys 3 of 10 shares after a gap, this order buys none. It needs an amendment to §3.2 and §6.3,
engine changes, and new replay results before any economic conclusion carries over; the replay
caps stay until then because they keep risk inside the budget.

### F-201 — lead-lag eligibility depended on future bars (P1, FIXED before data, Codex)

Requiring bars through `t+3+h` before accepting a signal let a missing future bar change the
decision at t. Signals now need data up to t only; unscorable outcomes are kept, reported, and
gated at 5% per test and block.

### F-202 — F-200's limit order was called an executable equivalent (P2, FIXED, Codex)

It is a different execution model (10 reserved shares, $9.50 stop, $25 budget: limit $12; at a $16
open it buys none where the resized replay buys 3). Reworded as a proposed replacement with fill
and expiry rules that needs new replay results.

### F-195 — recovery record overstated some verified evidence (P2, FIXED before merge, Codex)

`intraday._grid` (intraday_v1) does not mask zero-volume bars, so "every engine is guarded" was
wrong; dip_v1's holdout PASS also needed a positive $5,000 run, which predated the F-180 cap; D4
was not the only positive skill rule. Fixed in the audit and registry; dip_v1's holdout portfolio
was re-run with the cap (+$143, +2.86%, PASS stands) and the raw outputs committed in
`docs/recovery/evidence/2026-11-28.md`.

### F-196 — Stage B regression not uniquely defined (P1, FIXED before data, Codex)

Controls could be read as covering the outcome window, the residual outcome was unspecified, and
an "ex-target" sector factor put A in B's factor and B in A's. The plan now gives equations and
timestamp bounds, excludes both stocks of a pair from its factor, drops the sector control when
the sector is the predictor, and fixes refusal rules for short history and singular designs.

### F-197 — selection procedure incomplete (P1, FIXED before data, Codex)

Romano-Wolf was named without its statistic, bootstrap or failure policy; four folds were
promised from four years; V tested up to three candidates without adjustment; the power check
ignored within-day dependence. The plan now specifies the studentised one-sided statistic,
synchronous day resampling with a fixed seed, the stepdown, three folds, Holm across V
candidates and a day-block standard error.

### F-198 — timing, cost and gate definitions left open (P2, FIXED before data, Codex)

Late signals could end after 16:00, the exit price and cost equation were ambiguous, and "best
days", missing outcomes and ties were undefined. All are now fixed in the plan.

### F-199 — later confirmation not protected (P2, FIXED before data, Codex)

Historical minute bars were called untouched, the U80 intraday exposure was omitted, and H2-H4
could be specified after seeing H1 outputs and then reuse V. The plan now inventories exposure by
symbol, frequency and dates, labels D and V as examined periods at a new resolution, ties H2-H4's
use of V to commit timing, and fixes the forward test's duration and pass rule.

## F-179 / P1: actual-fill risk sizing correction (#146)

- Reproduced on #130 exact head `901936cf40bab7b92b86b7f8809c77e3065067b3`
  with hand-built bars: a $100 signal, $99 stop and $110 next open reserves 12 shares,
  fills 11 and risks $121 against a $50 budget. No market data or credentials used.
- Before the fix, `uv run pytest -q tests/safety/test_intraday_backtest.py -k
  'gap_up_fill or favorable_fill'` produced nine failures and one passing control.
  Cases span unrestricted, margin PDT and cash accounts, zero/20 bps entry slippage,
  and refusal when even one share exceeds the budget.
- The fill now also caps reserved shares by the floor of the admission equity risk
  budget divided by actual slipped entry minus stop. It never increases reserved
  quantity; a zero quantity uses the existing `fill_over_cap` refusal. This caps
  planned entry-to-stop risk, not losses from exit slippage or subsequent stop gaps.
- After the fix: all 41 intraday tests and the full suite pass (2257 passed,
  two skips); Ruff check/format and mypy pass. No strategy or ceiling changes.
- #129 at `638ce2490196fb06acf0e6bead8d4ae29f81d9d9` was rechecked in an
  isolated exact-head checkout: 75 config/sizing tests and 90 risk-manager tests
  pass, as do Ruff check/format and mypy. Existing Codex PASS remains; owner
  approval is separate. #130 retains FAIL at its unchanged head pending integration.
- Historical #130 results were not rerun or revalidated. Claude cross-provider
  review of this correction and owner approval of code-owned paths remain required.

## Codex review of #188 at `32da41b` (lead-lag Stage B result and Stage C engine)

- F-421 (P2, FIXED): the results overstated the Stage B coefficient as an untradeable event
  return; it is now described as a regression coefficient only.
- F-422 (P3, FIXED): "no test has read V" narrowed to V's 1-minute bars.
- F-423 (P3, OPEN): Stage C gates ignore the 5% unscorable-outcome rule.
- F-424 (P3, OPEN): Stage C's C1 bootstrap resamples only days with events, not every D day.
- F-425 (P3, OPEN): Stage C runs with assumed spreads although historical quotes exist.
- F-426 (P3, OPEN): Stage C reports omit the year, bucket, volatility, short-event and power
  breakdowns.

- F-427 (P2, FIXED, found by the full suite after the review): the Stage C runner imported the
  Alpaca data client directly, against the import boundary (`tests/safety/test_import_boundaries.py`).
  The quote lookup moved to `AlpacaMarketDataSource.quote_half_spread_bps`, with tests.

- F-428 (P2, FIXED): the quote lookup passed vendor exception text through; it now raises a
  sanitised `MarketDataError` like the bar adapters.

F-423..F-426 do not affect any result: nothing passed Stage B, so Stage C never ran. The runner
refuses to start until they are fixed.

## Claude CLI review of peer meta-filter (#248/#250), 2026-12-04

Owner requested local Claude CLI on the Pro subscription, without API/usage-billed
fallback. Auth mode was claude.ai/pro; review child processes had API/provider
alternatives removed and no tools/MCP. The model section at `5fa51e1` returned FAIL;
the reviewer read supplied text and did not claim to execute tests.

- F-1118 (P2, FIXED): account arms shared a calendar with each other but assembly
  did not bind it to the evaluation interval. Assembly now requires every XNYS
  session of that interval; a truncated/shifted period is rejected.
- F-1119 (P2, FIXED): the fitter trusted any installed sklearn and implicit L2/
  balancing defaults. It now checks locked 1.9.1 and passes effective L2 ratio0
  and class_weight=None explicitly. Mismatch abstains and makes comparison unavailable.
- F-1120 (P2, FIXED): missing-dependency abstentions could be assembled as a valid
  near-cash model arm. Fold audit is preserved, but environment failures now block
  bound account comparisons.

Additional hardening sorts training rows, normalizes population clocks to UTC,
reports exclusion counts by reason, binds selected IDs, and names gate features.
Strict positivity/zero rejection matches the peer strategy spec. The review's
conditional nonfinite-input concern was not reproduced: inherited strict Pydantic
configuration already rejects NaN/infinity; dedicated cost/exposure regressions
confirm it. No actual peer outcome or real model fit was used for these corrections.

Follow-up sectional reviews at `3b74ef7` confirmed the earlier fixes and identified
these remaining assembly contracts (all corrected before real model evaluation):

- F-1125 (P2, FIXED): missing-feature failures had no common-population counter.
  feature_population now retains fixed exclusion reasons once for every model arm;
  walk-forward audit carries those exclusions alongside eligible decisions.
- F-1126 (P2, FIXED): reportability used an error denylist. It now permits only
  known valid fitted/insufficient-evidence/nonconvergence states, and dependency
  validation precedes sample minima so a sparse sample cannot hide a broken environment.
- F-1127 (P2, FIXED): account binding identified features but not model selections
  and training evidence. Selection checksums now cover the interval, audit, fold
  training-evidence hashes and selected IDs; assembly rejects altered payloads and
  inconsistent predictions and binds replay context to that complete selection.

Hashes provide integrity/identity assertions, not authentication of market data
or proof that replay accounting is true. Independent canonical input/replay review
remains required. The review's purge concern was conditional on an unsupplied
callee: the supplied fitter already purges label availability and overlapping
information intervals, verified by explicit synthetic tests. Runtime versions are
recorded; no changed model parameters, real fitting or outcomes were used.

## Claude CLI baseline review (#233/#239), 2026-12-04

Local Claude Pro CLI review at `c727e33` gave a conditional sectional PASS and
requested daily-loss and recovered-drawdown regressions. Both pass: daily losses
are rechecked by the unchanged RiskManager, and the drawdown latch survives
equity recovery. No safety guard or risk ceiling was changed.

- F-1128 (P2, FIXED): the runner pinned slippage but not the zero commission/fee
  assumptions used by entry risk caps. Nonzero fees are now explicitly refused,
  with synthetic cases for all three fee settings.
- F-1129 (P2, FIXED): the manifest path was assumed to match the store read path.
  The runner now checks the store path before hashing/reading; mismatch is refused.

The original report's engine `9852c62` and reviewed pre-fix `c727e33` have an empty
diff over the declared engine/config/spec paths. The report retains the original
command and hash; no rerun, altered outcome, strategy retuning or readiness claim.
Lower-priority diagnostic/test gaps are tracked separately before SIM consumers.

## Claude CLI ledger review (#243/#246), 2026-12-04

Sectional reading review at `735605e` passed the supplied code/spec comparison but
did not recommend merge before input hardening and test evidence. No test execution
was claimed by Claude. Codex applied and tested these pre-adapter corrections:

- F-1121 (P2, FIXED): a feature available before information_start could understate
  the information window used by overlap purging. Such evidence is now rejected.
- F-1122 (P2, FIXED): Pydantic model_copy/model_construct can bypass frozen-model
  validation. select_fold now revalidates ledger and window at its public boundary;
  duplicate events or a negative embargo injected by copy are rejected.

Canonical uppercase ticker syntax also prevents case aliases creating distinct
opportunities. The focused suite now has 53 synthetic passing cases, including
the two review reproductions. No real events, outcomes or models were used.

The subsequent scoped PASS recommended boundary hardening, completed before adapter use:

- F-1123 (P2, FIXED): a bypass-constructed NaN feature could serialize to null and
  become a valid missing feature on revalidation. Evidence now revalidates nested
  instances and serializes nonfinite values as strings that strict validation rejects.
- F-1124 (P3, FIXED): an extreme timezone conversion could escape as OverflowError.
  It now produces an explicit validation error. The session-membership regression
  also uses otherwise-valid chronology, so it actually exercises calendar membership.

Invisible/control characters in identifiers/reasons are rejected, and JSON
NaN/infinity/overflow and model_construct paths have dedicated regressions. The
focused suite now has 63 synthetic tests. Alias mapping, explicit counterfactual
outcomes and net-cost provenance remain adapter-level requirements; no real adapter
consumes this ledger in this delivery.

## Claude CLI peer engine/journal review (#248/#250), 2026-12-04

At `21061a5`, the wider supplied engine and journal sections returned FAIL. The
reviewer executed no tests; no historical outcomes or real model fitting occurred.

- F-1130 (P2, FIXED): a late forward observation could claim historical origin.
  Record/read now bind a fixed pre-November-28 historical decision cutoff, matching
  the frozen sample boundary. Relabelling a forward-era event stays unusable.
- F-1131 (P2, FIXED): contamination started at the entry open, missing overnight
  peer releases after decision. It now covers `(decision_at, exit_close]`.
- F-1132 (P2, FIXED): contamination sensitivity was absent. Descriptive rule and
  paired means excluding contaminated events are reported without changing gates.
- F-1133 (P2, FIXED): hashed source did not bind actual import locations/runtime.
  Readiness checks imported module paths and five installed locked dependencies.
- F-1134 (P2, FIXED): mutated-manifest tests passed on an unrelated stale review
  hash. They now refresh that hash and assert each intended blocker independently.

Additional collector regressions cover recursive JSON and escaped credential echoes;
both produce fixed failure reasons without retaining the body. Existing assessment
tests already exercise close/holiday/early-close and individual causal reason codes.
Journal canonical period/calendar provenance, recovery, per-root capture quotas and
meta-adapter hardening remain tracked prerequisites before real consumers.

- F-1135 (P2, FIXED, journal follow-up at `26932b1`): historical usability omitted
  the fixed sample's lower bound (already enforced by scoring). Receipts now pin
  both bounds; tests cover exact cutoff and timely/late forward capture, with an
  internal mocked clock and no CLI backdating option.
- F-1136 (P2, FIXED): a known nonpositive surprise with absent reaction bars was
  counted as an unknown rule candidate. The AND gate now preserves known false.
- F-1137 (P2, FIXED): import-chain package initializers and transitive calendar/
  validation dependencies were outside runtime binding. They are now checked,
  ambiguous lock versions refuse and the Python runtime is recorded.

## Claude CLI native adapter review (#264/#266), 2026-12-04

Local Claude Pro CLI sectional reviews at `b3ef218` returned FAIL before real
consumption. Reviewer read source only, executed no tests. No real-data outcome,
label or model fit was used for any correction.

- F-1138 (P2, FIXED): missing entry-session bars became an unfilled market
  disposition. Native execution now checks pending entries as well as held paths
  before fills; missing entry data produces missing_outcome, never a false label.
- F-1139 (P3, FIXED): the risk audit view passed the prior drawdown latch to staging.
  RiskManager already recomputes loss/drawdown checks, so unsafe entries were not
  reproduced; the view now mirrors the baseline's freshly computed latch.

The reported partial-NaN fail-open reproduction was prevented by the existing
public `_validate_bars` boundary (the callee was unsupplied to the first review):
partial rows already raise before fills; only cleaned all-NaN rows represent a
missing observation. Added regressions prove that boundary and independently
guard the internal step against partial pending-entry bars. No fabricated
completed label can escape either path. Undefined trailing ATR is now logged.
Additional tests cover a ratcheted stop effective next session and simultaneous
alphabetically ranked peers with a naturally reached max-position/SMH cap refusal.

- F-1140 (P2, FIXED, follow-up at `15c85cc`): source revalidation reconstructed only
  supplied winners and forced receipt usability true. NativePopulation now retains
  the full declared candidate set/flags and dispositions; both replay and isolated
  label boundaries rebuild that full set. Forged non-winning/unusable opportunities
  fail. Model/native common-exclusion audits must also match. This verifies source
  consistency, not authenticity; genuine manifest review remains required.

Decision-stage gross-capacity audit events now bind the decision ID explicitly.
Counterfactual labels remain separate from shared-account fills, and incomplete/
unfunded data never becomes a false profitable label.

- F-1141 (P3, hardened after `e15415e` review): an accounts reviewer raised a
  conditional P1 held-lot overwrite if the unsupplied RiskManager accepted an
  overlap. The reproduction on the actual unchanged manager produced one buy,
  R08 duplicate_or_conflict rejection, and the original January16 synthetic exit;
  no overwrite was reproduced. Native proposal construction now independently
  logs/skips held/pending overlap before staging. Regression verifies retained
  lot identity and original exit, with the second decision identified separately.

The optional-model CI failure was a test dependency: synthetic sparse account
fixtures assumed sklearn was installed. Their environment is now explicitly mocked
without a fit; a separate regression proves real environment failures still block
reporting. No production dependency guard or model minimum was weakened. ETF
standalone adapters now also validate cleaned bars; 10/20bps native comparison
contexts are both exercised. Final exact-head cross-review is pending the owner's
Claude Pro window reset; no usage/API fallback is authorized.
# Peer meta audit prerequisites (#260), 2026-12-04

F-1142 (P3, corrected): quarterly assembly trusted the fitter's training count,
exclusion totals, window clocks and ordered IDs without reconciling the complete
eligible source labels. Six synthetic altered-audit probes on pre-fix ae9cf4e
are accepted there and refused after correction. No actual market fit or result
was produced. The assembly now rechecks IDs/counts/reasons/clocks, retains class
and identity counts, enforces unchanged fit minima, validates fold prediction and
runtime consistency, and shows fit status beside account metrics. Full source
population binding includes unusable receipts and dedup losers; common exclusions
are canonical. These are consistency checks, not genuine source authentication.
Contract b4890ca precedes implementation; journal/runtime/source prerequisites in
#260/#262 remain required before any real consumer. No safety/risk/model setting
or historical strategy result changed.

F-1143 (P2, corrected after Claude review): final account assembly checked only internal fold consistency. It now requires original decisions and labels, rebuilds eligible training IDs/counts/class and identity counts, and verifies the used-label evidence digest at both report and native-replay boundaries. A consistently fabricated fitted audit is refused against the actual source labels. Unknown/inconsistent failure flags are rejected; report selection audits are deep-copied. No genuine data or outcomes were read.

F-1144 (P1, corrected after second Claude review): a consistently rehashed audit
could change deterministic gates or omit an evaluation decision. Final assembly
now reconciles complete prediction/audit IDs, clocks and order with original
source decisions and recomputes unfiltered/rules/sector gates. Regression cases
cover all three gates, omitted decisions and changed clocks.

F-1145 (P2, corrected): standalone report assembly only checked the source digest's
format and exclusion self-consistency. Both public final boundaries now require
original source digest and exclusion inputs and compare them to selection. Native
replay derives those from the retained population. This verifies consistency,
not external truth; fitter probabilities are explicitly asserted, not refitted.
Genuine #262 evidence and remaining #260 prerequisites continue to block real use.
# Price-only protocol review (#255), 2026-12-04

F-1146 (P3, clarified before implementation): local Claude Pro docs-only review
of f4ac086 requested explicit base-versus-stress label costs, fee/slippage
attribution, end-of-data entry censoring and final fold boundary. The freeze now
defines 10 bps net classes, separate 20 bps stress, zero fees, censored/unlabelled
last-session entries and min(next quarter, final boundary), with missing source
and warm-up/availability coverage diagnostics. No new real count or outcome exists.

## Price-only adapter review (#275), 2026-12-05 UTC

- F-1147 (P2, corrected): source rebuilding checked candidate identities but then
  used caller-mutated derived panels for labels. build_tape now simulates only
  freshly rebuilt source panels; a synthetic lowered-stop-panel probe leaves
  every generated label unchanged.
- F-1148 (P2, corrected): per-candidate source/cost identities were absent despite
  a report-level manifest. Every row now binds symbol bytes, the complete source
  bundle, base cost artifact and separately versioned 20 bps/side stress costs.
- F-1149 (P3, corrected): an eventual missing held bar marked earlier overlaps as
  unknown_shadow before that gap was observed. Suppression now keeps overlap until
  the actual observation clock, with gapped-source tests. Missing entry execution
  is unknown, not a proven unfilled order; it conservatively blocks that shadow.
- F-1150 (P2, corrected before coverage): initial synthetic held-path tests blanked
  the entry bar and native exit/censoring cases were incomplete. Tests now reach
  valid fills then missing held bars for all members, dip bounce/time/gap/cancel,
  T1 trail/120-session exit, core recovery/target-gap/next-session trail and open
  end censoring. validate_bar_frame permits NaN rows structurally; gap features
  and unknown-shadow behavior are exercised explicitly.

No actual source trigger/label count or model fit preceded these corrections.
Metadata-only main-cache inspection stopped on missing IWM. The committed,
pre-count source-map amendment declares the already approved complete ETF snapshot
for SPY/QQQ/IWM for the whole frozen interval, without row splicing or new fetches.
Actual CLI review artifacts plus exact manifest fingerprints are required for the
coverage gate; this is consistency/workflow evidence, not cryptographic identity.

### Price-only coverage review follow-ups (before fitting)

Final local Claude Pro source/code review of c016babe permits coverage only.
F-1151 (P3, OPEN): pin PyYAML and duckdb alongside the current exact runtime set.
F-1152 (P3, OPEN): independently rederive gross and adverse slippage from raw/fill
prices and quantity, beyond the current net/component algebra checks. Generated
labels are source-rebuilt, so this does not block coverage, but blocks fitted use.
F-1153 (P3, OPEN): add equity-cache routing and post-END ETF-slicing regressions.
These remain under #275/#257 before any real fitted model or account comparison.
The genuine exact manifest/code PASS artifact is hash-bound in committed review
bookkeeping; it is not a fabricated approval or a cryptographic identity claim.

F-1154 (P3, OPEN before fitted use): final evidence review requests count-only
per-symbol missing-session/warm-up diagnostics, beyond existing source-date
metadata and disposition totals. Native completed totals are disclosed upper
bounds, never usable-label counts. All32 folds abstain; no fitter is enabled.
The optional explicit reviewed/run commit fields in a future review-record schema
are an audit-trace improvement; current engine/manifest/artifact content binding
is accepted for coverage. The review's D1 empty-diff proof request is closed by
literal base/run/final SHA, pathspec, zero diff and exit-code evidence on PR277.

## Baseline replay intrabar lookahead (#281), 2026-12-19

Claude, synthetic bars only. No real-data rerun, strategy parameter, risk ceiling or
safety guard changed. Spec `core_exposure_v1.md` (order of work: exits and protection
before entries at the open) and the daily engine (`engine.py` `open_session`: gap-only
at the open, entries, then the intrabar pass) already define the intended order;
`BaselineReplay` diverged from both.

- F-1190 (P1, FIXED): `BaselineReplay.open_session()` called `protect(gap=True)` before
  the entry loop, and `protect()` fell through to the low/high checks even when `gap`
  was set. A held position stopped or targeted later in session `t` was sold and its
  proceeds credited before 09:30 entries checked cash and held positions. Regression
  `test_held_intrabar_stop_cannot_fund_an_entry_at_the_same_open` fails on `4986131`
  (the QQQ entry fills on cash from a later SPY stop) and passes now. The open pass
  reads only the open; surviving held positions and new entries get the intrabar pass
  after the entry loop. Inherited unchanged by `peer_native_replay._NativeAccount` and
  `peer_native_accounts.etf_curve`.
- F-1191 (P2, FIXED): baseline fills carried no causal clock; `_NativeAccount` guessed
  it from the reason string. `BaselineReplay.sell()` now requires `clock` in
  `{"open", "intrabar", "close"}` (keyword-only, unknown values refused) and every buy
  records `"open"`. `_NativeAccount` refuses a fill without a valid clock instead of
  deriving one; `time_exit` passes `"close"`. Native clock values are unchanged.
- F-1192 (P3, FIXED): the intrabar check compared non-finite low/high with `<=`/`>=`,
  so a partial bar silently skipped protection; it now raises. A pending entry for an
  already-held symbol would have overwritten the position; it now raises. Neither path
  is reachable from the frozen signal rules, so neither changes outcomes.

The frozen result in `docs/results/core_exposure_v1.md` was produced by the pre-fix
engine. It is kept unchanged with a note; the owner reruns it on the identified local
snapshot (command in that file).

## F-1116 / F-1117 corrections and F-1180 (#229), 2026-12-19 (Claude)

Written against `main` `4986131`; Codex's closed PR #231 was read for context only, not reused.

- **F-1116 (P2, FIXED pending review):** `RiskManager` R02 (`_input_problems`) now rejects a
  pending order whose `side` is not an `OrderSide` member (including a plain `"buy"` string that
  compares equal to `OrderSide.BUY`) or whose `is_entry` is not exactly a `bool`.
- **F-1180 (P2, new, FIXED pending review):** with valid types, a pending `BUY` flagged
  `is_entry=False` still dropped out of the R09 position-slot count, and a pending order with a
  missing or empty symbol could never match R08's duplicate check. The system is long-only and
  every pending BUY is an entry (spec §2.6 and §6 order kinds), so R02 also requires `BUY` exactly
  when `is_entry` and a non-empty `str` symbol. Valid BUY-entry and SELL-exit behavior and all
  risk ceilings are unchanged.
- **F-1117 (P2, FIXED pending review):** the desk (`collect_desk`) now marks a position protected,
  and counts it in `stops_armed`, only when broker-acknowledged (`accepted`/`partially_filled`,
  with a broker order id) protective sells for the position's current entry cover exactly its
  remaining quantity (spec §6.3: protection qty must equal position qty) at a stop at or above the
  recorded stop. `staged`, `submitting`, `submitted`, `unknown` and `cancel_pending` rows, too few
  or too many shares, an earlier entry, a lower stop, or a missing stop/entry id read as not
  protected. `stops_armed` now counts protected positions, not order rows. The position pill
  reads "stop not confirmed" instead of "no stop order". The desk shows persisted state only; it
  does not contact a broker or replace reconciliation.

Reproduction: `uv run pytest -q tests/safety/test_risk_manager.py tests/safety/test_dashboard_desk.py
-k "f1116 or f1117 or f1180 or numbers_it_was_given or f063"`. With the two source files at `main`
and the new tests: 31 failed, 10 passed (controls). With the fix: 41 passed.

### Gemini review of #294 at `33fbc4b` (FAIL) and fixes

- **F-1225 (P2, FIXED pending re-review):** the desk only summed matching confirmed stops and
  ignored every other row. A complete stop sitting next to another protective row that might be
  live at the broker (an earlier entry's stop, a lower stop, `cancel_pending`, `unknown`,
  `submitted`, no broker id, a buy, invalid qty or filled qty) still showed as armed. Now every
  protective row for the symbol except terminal and never-sent `staged` rows must be a confirmed,
  well-formed stop for the current entry. Otherwise the position reads "stop not confirmed".
- **F-1226 (P3, FIXED):** `_Batch` copied `portfolio.pending_orders` before R02 ran, so a one-shot
  iterable was consumed and R02 validated nothing while the batch reserved unvalidated orders. R02
  now requires `positions` and `pending_orders` to be tuples and validates the batch working copy.
- **F-1227 (P3, FIXED):** a pending symbol must be a plain `str`, non-blank and already stripped.
- **F-1228 (P3, FIXED):** the desk requires the entry client order id and broker order id to be
  non-blank `str` values.
- **F-1229 (P3, FIXED):** the spec's R02 row in `phase2-4-interfaces.md` lists the new invariants,
  and the dashboard section states the protection-display rule.

On reviewed head `33fbc4b` the new F-1225..F-1228 tests give 22 failed, 5 passed (4 controls plus
the non-`str` entry id, which was already rejected). With the fix: 27 passed. Command:
`uv run pytest -q tests/safety/test_risk_manager.py tests/safety/test_dashboard_desk.py -k "f1225 or f1226 or f1227 or f1228"`.

## Paper rebalancer author notes (#287), 2026-12-19 UTC

Recorded by the author (Claude) for the cross-provider reviewer; none is a defect in merged code.
They are open follow-ups that block paper activation of `factor_etf_v1`, not this PR's merge.

- F-1205 (P2, OPEN, owner decision #286): the `factor_etf_v1` weights (1/3 per sleeve, 100 %
  gross) exceed `src/semiedge/safety/limits.py` (25 % per position, 75 % gross).
  `assert_within_approved_ceilings` makes the executor refuse them before any broker call. Paper
  activation needs owner-approved ceilings for a factor profile (profile-scoped or raised) plus
  `config/risk_factor.yaml`. The planner can still be dry-run with the test fixture.
- F-1206 (P2, OPEN, follow-up with T9/#21): there is no concrete Alpaca fractional gateway yet.
  Spec §0.5 lets only `src/semiedge/broker/gateway.py` reference SDK order methods, under the
  single-file allowlist that T9 adds. That PR must amend
  `tests/safety/test_broker_readonly.py::test_no_module_in_semiedge_references_an_order_method`
  deliberately. The contract it must satisfy is in the `semiedge.broker.fractional` docstring.
- F-1207 (P3, OPEN, owner decision): reference-quote source. On the free tier, SIP is only
  available more than 15 minutes old, and the fixture's `max_quote_age_seconds: 900` refuses
  quotes that old. Either use IEX real-time quotes or approve a longer maximum age.
- F-1208 (P3, OPEN, by design): a rejected, or expired-with-partial-fill, rebalance order is not
  retried for the same rebalance date (one order per symbol per date; ids use attempt 1). Any
  retry policy (attempt > 1) needs its own reviewed change.
- F-1209 (P3, OPEN, before activation): the rebalancer does not enforce drawdown or daily-loss
  halts (`drawdown_halt_pct` proposed in #286). The scheduler (#24) or a state integration must
  gate it before any unattended paper run.
- F-1210 (P3, OPEN, #22): rebalance client ids (`se1-{ns}-rb-...`, side-free since F-1252) are
  foreign to the engine parser by design. If the engine and the rebalancer ever share one paper account, broker
  reconciliation (#22) must recognise them rather than halt.

### Gemini review of #298 at `ffa4df9` (FAIL), fixed at `07ae4b4`

Gemini cross-provider review (Codex unavailable), recorded by the author. Regressions for
F-1251, F-1252 and F-1255..F-1258 fail on `ffa4df9` and pass at `07ae4b4`. The F-1253/F-1254
tests kill the reported surviving mutants (spot-checked by re-applying six of them).

- F-1251 (P2, FIXED): the executor passed `min(cash, buying_power)` as `cash`, so a broker hold
  understated equity and turned an underweight sleeve into a sell. Equity now uses true cash;
  `buying_power` is a separate planner input that only caps buys at `min(cash, buying_power)`.
- F-1252 (P2, FIXED): ids carried the side (`rb`/`rs`), so after a wiped ledger a BUY/SELL flip
  got a new id and the broker accepted a second order. Ids are now side-free, keyed like the
  ledger `UNIQUE (strategy, rebalance_date, symbol)`. The duplicate is rejected, adopted, and
  the side mismatch blocks the run.
- F-1253 (P2, FIXED): new tests: commit-before-send seen from a second SQLite connection; each
  ceiling alone (`max_positions=5`, `max_position_pct=0.2501`, `max_gross_exposure_pct=0.7501`);
  buying power below and above cash.
- F-1254 (P3, FIXED): parametrized `_apply` identity/size mismatch tests; a raw-SQL duplicate
  insert asserts the DDL `UNIQUE`.
- F-1255 (P3, FIXED): settings are re-read before every send attempt, 429 retries included.
- F-1256 (P3, FIXED): `RetryPolicy` refuses negative `base_delay_seconds`/`max_delay_seconds`.
- F-1257 (P3, FIXED): reopen requires exactly the ledger's tables and append-only triggers.
  Order and slippage rows decode through the `semiedge.state._reader` helpers (UTC
  timestamps, finite positive prices, enums, exactly one size) or raise `StateStoreError`.
- F-1258 (P3, FIXED): `isinstance(job.constraints, RebalanceConstraints)` is checked before
  the ceiling check and before any broker call.
