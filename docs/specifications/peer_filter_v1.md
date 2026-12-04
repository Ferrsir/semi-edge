# Peer earnings common-feature filter contract

2026-12-03, #248, before real peer outcomes or any real-data model fitting.
This extends the experiment with synthetic-testable model infrastructure only.
It does not unlock either historical study or change its entry/exit/cost rules.

One shared feature vector is supplied to the rules gate and pooled logistic:
reported EPS minus verified pre-release consensus; announcer reaction minus SPY;
SMH reaction minus SPY; peer reaction minus SPY; SPY trailing 20-session log return;
SPY trailing 20 daily-log-return sample standard deviation; peer ATR14/close;
peer trailing 20-session log return minus SMH's matching return. All rolling
inputs end at reaction close. Missing any feature rejects the common comparison
row in every model arm, counted separately; there is no imputation or substitution.
The rules gate uses the first two signs; the sector gate uses the third sign.
Both receive the same available vector and rows, though their rules ignore the
other coordinates. Logistic may use the whole vector, plus strategy identity.
ATR14 here is the simple mean of the 14 true ranges, divided by reaction close;
it is not Wilder smoothing. This makes the existing pre-outcome implementation explicit.

These are earnings-study features, prospectively chosen for this new hypothesis;
they are not an undocumented change to #234's original dip/trend collection.
That old collection is not rerun. U60H PEAD's revised records cannot enter causal
training or be presented as a historical point-in-time strategy identity.

Pooled logistic settings inherit #234: L2, C=1, probability threshold >=0.55,
no class balancing, training-only standardization and fixed identity one-hot.
Pin solver lbfgs, tolerance 1e-8, max_iter=1000, seed 20261203 and the locked
scikit-learn version. Failure to converge means abstention, not different settings.
An unavailable or mismatched dependency is an environment failure: retain its
abstentions for audit but do not assemble an account-performance comparison from it.
No threshold, model or feature search. Current supported identity is only
peer_earnings_v1 (pooled across its peers); broader pooling needs reviewed adapters.

Each evaluation is a New York calendar quarter. Use exactly the trailing three
calendar years of decisions, purging all labels unavailable before fit, all
overlapping information/label intervals and a 20-XNYS-session boundary embargo.
Keep at least 1000 usable training rows, 100 of each label and 100 per included
identity. Insufficient evidence makes every prediction in the fold an explicit
abstention. Never shrink the embargo/window or minima after counting observations.

Training labels must eventually come from the separately reviewed executable
native-exit replay with the same costs for every arm; ties are class 0. The
current event engine alone does not supply those executable account labels.
Therefore no real fitting or portfolio model comparison is authorized yet.
The fitter accepts a declared label-availability clock, feature-availability
clock and information-start clock; validated source adapters remain responsible
for their truth. No label, realized fill or outcome column is a feature.

Synthetic tests must cover known planted information, shuffled labels, future
label exclusion, training-only scaling, insufficient sample abstention, calendar
embargo and invariance of a prediction to changing its own unknown label.
Actual model evaluation reports net return and drawdown using the same account
replay, expenses and test periods as all comparator arms. AUC alone cannot pass.
No neural network is implemented or trained until simpler versions show repeatable
after-cost evidence and a separately frozen challenger protocol exists.
