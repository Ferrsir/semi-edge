# Results: H6, machine-learning filter for multi-day holds on unseen stocks

**Verdict: FAILED in development, for lack of training events.** No model was trained and no
performance statistic exists. The test block (2023-01-03..2026-11-27) was not used.

- Spec: `docs/specifications/h6_ml_multiday.md`, frozen at `e4adf8a` (#204), with change-log
  entries for the 2016 data start (#205) and exits after the last fetched session (#207).
- Engine reviewed by Codex before any statistic (PASS at `f0225c4`, merged `856c8de`).
- Data: `docs/research/evidence/h6-validation.md` (61 symbols, 2,742 sessions each, no missing,
  duplicate, placeholder or invalid bar).
- Development run, at `856c8de`:
  `python -m semiedge.research.run_h6 develop --data-dir data/h6 --output data/reports/h6/develop-856c8de`.
  Report SHA-256 `65e2acc251e535f055e3f261629edacb67679aebe76f271e5314638f70a2841d`.

## What happened

The frozen trigger (a two-sigma up day, at least 1.5 times the 20-session median volume, closing
above the 50-session average) fired 910 times on the 60 stocks in 2016-2022, and all 910 were
scorable for every hold. The first walk-forward fold trains on 2016-2018, where 436 labeled events
exit before 2019. The spec (through H5's model rules) requires at least 1,000 labeled events to
fit a model, so the first fold failed for each of the three holds, and by the spec's failure
branch (F-628) each hold failed in development. With every hold failed, H6 is FAILED and no V
statistic is computed.

## What it means

The test never measured whether holding for days pays more: the trigger was too rare for the
model's minimum training size. That is a design error in the spec (the trigger's frequency was not
estimated before freezing the 1,000-event minimum), not evidence about multi-day holds. Changing the
minimum or the trigger now, after seeing these counts, would be a new hypothesis, not a rescue of
H6.

## What was computed and looked at

Building the event table computed each event's outcome for every hold. Only these counts were
read: 910 events, all scorable for each hold, and 436 labeled events in the first fold. No
aggregate of the outcomes (mean or median R, win rate, AUC) was computed or inspected.
