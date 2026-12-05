# Price-only adapter and coverage contract

2026-12-04, #275, before implementation or any actual coverage/label count.
Depends on the reviewed #255 price_collection_prerequisites_v1 freeze. This is
research-only, and does not implement an operational member or a real fitted model.

## Fixed interpretation

Use original signal functions and native exits, not the legacy portfolio resize
paths. Raw base-condition triggers are counted as upper bounds, before held/pending
eligibility and common-feature rejection. Native candidate clocks use one independent
mechanical shadow position per (member,symbol), before cross-member portfolio allocation.
An existing shadow position suppresses overlapping triggers with an explicit audit
reason; filtering does not change this master opportunity tape. Core and T1 may
propose again at the close of their exit session, matching existing implementations;
dip waits through that exit session. Missing held data makes the shadow state unknown
and blocks later candidate admission for that member/symbol rather than pretending
it is flat. Right-censored holds stay open through the end. Unfilled orders release
the shadow at that attempted open; a new close signal is permitted that session.
This distinguishes a refused entry from an actual dip exit, whose post-exit clock
still waits until the following session.

At each admitted clock, independently compute the seven parent numeric features:
SPY simple20-session return, SPY close/SMA200-1, sample standard deviation(ddof1)
of20 daily log returns; own Wilder ATR14/close, own simple20-session return,
own close/SMA200-1, own simple20-session return minus SPY's. Require every close in
the return/SMA windows; no compressed gaps or imputation. Feature availability is
decision close+15minutes. Information starts at the first initialization-history
session open used by any signal/feature (conservatively dataset start). Native
positions are tracked even when common features fail, so a failed feature cannot
create an alternative later trade opportunity or free a held shadow prematurely.

Each admitted shadow entry uses a new standalone USD5000 mechanical counterfactual,
with exact unchanged 1%/25%/75% sizing/cap constraints, original native exit mechanics,
zero fees and10bps adverse slippage per side. Full-size expiry/cancellation is not
an outcome.20bps per side stress is separate and never changes base training labels
or the base opportunity tape. No account PnL/performance summary is emitted.
Keep per-candidate price/quantity/gross/fee/slippage/net reconciliation, source and
cost identities, disposition/reason and conservative exit-close+15minute availability.
Label is exactly (completed base-cost net PnL>0). Source-complete native replay
must reproduce labels; no caller-supplied label or missing candidate may unlock a fit.

Frozen identity mapping is exact-symbol only for the current U16/U80/ETF inventory,
which contains no class-share alias requiring conversion. The alias table is empty,
hashed and versioned; unregistered spellings/collisions refuse, never normalize by
stripping punctuation. Shared-account risk admission, halts and earnings checks are
not simulated by these isolated labels. Keep research_earnings_waiver for stocks;
never write verified earnings or treat it as an order/risk-manager decision.

## Coverage before fitting

Retain raw-trigger, overlap, unknown-shadow, feature, unfillable, completed and
right-censored records. Fold reports count admitted/common-feature-complete
decisions in the frozen trailing window, then observable base labels strictly
before the20-prior-session open cutoff. Pending/unobservable counts are derived
from clocks/status known at cutoff, never eventual classes or net PnL. Missing
outcomes with no declared availability stay unavailable, with reasons. Count class
balance only among genuinely available labels. Report included/excluded members
under the frozen100/member,1000 pool,100/class policy; failed minima are abstentions,
not model results. Raw counts never stand in for completed usable training labels.

The current generic event ledger's stricter historical-feature overlap fold helper
is not silently reused: this collection follows its reviewed evaluation-period
purge rule, with strictly prior common price history permitted. Bind exact calendar,
training/embargo/final-quarter clocks in every fold and report all censored counts.

Controls: accuracy uses (finite probability>=0.55) as the Boolean prediction over
all evaluation cases; a pipeline abstention/missing probability fails the control,
never drops a case. Both controls require100% finite, converged predictions. The
planted control needs>=95% accuracy; shuffled-label null needs<=60%. Constant p=0.5
passes only the null control, and fails planted; both are mandatory. Unknown
identity or a wrong feature-vector schema refuses: do not pass collection features
into the peer-earnings fitter. Early warm-up/sparse-fold abstentions are expected.
These controls and the actual collection fitter are later gates, not asserted as
implemented by a coverage-only runner. A real fit remains unavailable in this stage.

## Source-bound local runner

No network or credentials. Read only the named existing Alpaca SIP split daily
cache and approved config universes. Freeze complete file inventory, raw hashes,
source/feed/adjustment/fetch clocks and coverage metadata before signal parsing.
Pin code/spec/config/lock/runtime identities. Require committed clean reviewed
engine and manifest, refuse input changes during read, and write exclusive outputs.
The independent source/code review covers the precise input inventory and reader
semantics for coverage only; do not manufacture an input approval from a code PASS.
Missing required files block the run. Inception/history/session gaps remain explicit
instead of removing symbols or shortening the common sample. Keep all outcomes local
and ignored; public evidence contains counts/reasons/hashes and reproduction command,
never credentials or raw source payloads. No original cache or report is overwritten.

Before real coverage: synthetic native exit/fee/cap/censoring/prefix tests and all
required static/tests must pass, then an independent exact-code/input review must
PASS. No combined return, model fit, confirmation, broker or paper/SIM activation
is authorized by a coverage report. Its only result is data/training feasibility.

### Pre-count source-map amendment, 2026-12-05 UTC

The first metadata-only manifest attempt stopped on missing IWM in the main raw
split cache. No manifest, signal count, label or return was produced. All three
SPY/QQQ/IWM files exist together in the already approved isolated2026-12-03 core
snapshot. To use the owner's existing dataset, explicitly declare two roots:
equity_cache for U80 and SMH, and etf_snapshot for SPY/QQQ/IWM. Every ETF symbol
uses its single snapshot file for the entire frozen interval in every member,
feature and benchmark. No mixing old/new rows within a symbol, implicit fallback,
new download, period extension or favourable-source selection is permitted.
Both roots are mandatory CLI inputs; their exact file hashes/provenance and fixed
mapping are independently reviewed before any count. The original common sample
still ends2026-11-13. This explicit source assignment supersedes the earlier
main-cache-only restriction for ETFs in #255; all other rules remain unchanged.
Its rationale is source completeness identified without outcomes, not performance.

Review provenance is workflow evidence, not cryptographic reviewer authentication.
The runner additionally requires the actual local CLI review artifact, matches its
hash to the committed record, and requires one successful result explicitly naming
the exact manifest digest and approving coverage. A generic code PASS with no
input digest cannot open the reader. The raw artifact remains local; its authentic
text is posted to the linked PR comment. Never synthesize an approval artifact.
