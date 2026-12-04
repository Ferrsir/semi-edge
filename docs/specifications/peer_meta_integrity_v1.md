# Peer meta audit integrity prerequisites

2026-12-04, #260, frozen before implementation or real outcomes. This tightens
evidence consistency only; features, model, threshold, sample minima, dates,
embargo, costs, strategy rules and risk limits remain unchanged.

Every selection must bind an explicitly supplied SHA256 identifying the full
declared source population, including unusable receipts, dedup losers and common
feature exclusions. Native adapters derive that identity from their retained
candidate observations, receipt flags and dispositions and require equality at
the account boundary. This is a consistency identifier, not source authentication
or a substitute for the genuine independently reviewed archive/manifest.

Canonicalize common exclusions by UTC decision clock then event identity; reject
duplicates and overlap with eligible decisions. Bind their complete audit to the
selection checksum. Equivalent input ordering must yield identical selection.

At the assembly boundary, independently rebuild the eligible training population
using the frozen trailing window, observable labels, embargo and interval purge.
Require the fitter's ordered unique training IDs and count, exclusion totals and
reason counts, cutoff and start to match. Successful fits must satisfy the frozen
1000 rows, 100 per class and 100 per identity minima; abstentions must remain
consistent with environment, sample and convergence status. Revalidate prediction
probabilities/gates and retained fold audits when assembling account results.
The final public assembly requires the original decisions, native labels, source
population digest and feature exclusions explicitly. Rebuild eligible training
evidence and its checksum there; reconcile every evaluation ID/clock in order and
recompute unfiltered/rules/sector gates from the source features. Native replay
supplies its full retained population. Probabilities remain fitter assertions:
they are checked for finite values, threshold/status and audit consistency, not
refitted at reporting time. These checks do not authenticate external assertions.

Surface fitted-fold count and FITTED / NO_FITTED_FOLDS beside account metrics so
an abstaining logistic arm cannot be described as a trained-model result.
Synthetic tests must reach an actual fitted fold and reject altered count/IDs,
fold audit/runtime/status and population/exclusion claims. Synthetic fits are
controls only, never economic evidence. No real-data run or approval is added.

Remaining #260 journal identity/calendar/crash-recovery/acquisition-root and
runner/runtime prerequisites remain separately blocked before real consumers.
