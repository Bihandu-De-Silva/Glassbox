# ADR-020: Keep the model as it is, and the fairness limits too

- **Status:** Accepted
- **Date:** 2026-12-31
- **Specification:** sections 9.3, 9.4

## Context

The model trained on real data does not pass the fairness gate. Among the customers of the `policy` split who repaid, it would approve fewer men under 30 than women from 30 to 44, and the gap is larger than the limit of 5 points. `glassbox model mitigate` compared five ways to deal with that, on the same 3,000 customers. The gap is the largest one between the six groups of gender and age together.

<!-- table: mitigation -->
| Option | Gap | Change | Expected profit | Change | Needs gender or age | Usable |
| --- | --- | --- | --- | --- | --- | --- |
| Baseline with restricted features | 0.080 (0.012 to 0.153) |  | 0.0226 (0.0171 to 0.0277) |  | never | Yes |
| Without the strongest proxies | 0.115 (0.048 to 0.187) | +0.035 (+0.005 to +0.068) | 0.0237 (0.0185 to 0.0286) | +0.0011 (-0.0004 to +0.0028) | to find them | Yes |
| Reweighing | 0.101 (0.034 to 0.170) | +0.021 (-0.004 to +0.051) | 0.0228 (0.0176 to 0.0276) | +0.0002 (-0.0012 to +0.0015) | in training | Yes |
| Exponentiated gradient, one predictor | 0.068 (0.001 to 0.144) | -0.011 (-0.035 to +0.014) | 0.0244 (0.0193 to 0.0288) | +0.0017 (+0.0001 to +0.0034) | in training | Yes |
| Thresholds per group | 0.040 (-0.031 to 0.115) | -0.039 (-0.145 to +0.060) | 0.0237 (0.0186 to 0.0285) | +0.0011 (-0.0012 to +0.0031) | at every decision | **No** |
<!-- end: mitigation -->

![The largest gap and the expected profit of each option](../mitigation.svg)

"Change" is the difference to the baseline on the same customers. All intervals hold 95%. The numbers are in [mitigation.json](../mitigation.json).

- **No option that the service may use reaches the limit.** The exponentiated gradient comes closest. Its gap is smaller than that of the baseline, but the interval of the change includes zero.
- **Removing proxies made it worse.** The three features that say most about gender or age describe how much of the limit is used and how much of a bill is paid. Each says little about a person: the strongest tells an age group from the others only a little better than a guess. They also say a lot about the risk, and without them the model approves fewer of the young men who repaid.
- **Reweighing did not help either.** The default rates of the groups are not far apart, so the weights stay between 0.8 and 1.2 and change little.
- **Thresholds per group would reach the limit** at no visible cost. They need gender and age at every decision, and are ruled out by [ADR-008](008-no-group-specific-thresholds.md).

## Decision

The baseline stays the candidate, the limits stay as they were written before the result was known, and the gate refuses the model. It is published with that verdict. From now on, any change of a limit in `configs/fairness.yaml` needs a new ADR.

## Alternatives

- **Exponentiated gradient, one predictor.** The strongest objection to this decision: it earns slightly more and has a smaller gap. Not chosen because it still fails the gate, the gain in fairness could be chance, and the training would have to open the vault with gender and age, which the project otherwise keeps apart. Its usual result, a random mix of several models, could answer two identical applicants differently and is never used.
- **Raising the limit, or judging only gender and age one by one.** The model would pass: the gaps by gender alone and by age alone are below 5 points. Rejected, because a limit that moves when a model misses it is no limit, and because the finest groups show who is treated worst.
- **Judging the interval instead of the number.** With 3,000 customers, the interval of the gap begins just above 1 point, so even a fair model can miss the limit by chance. Rejected for the same reason. A larger sample is the honest way to a clearer answer.

## Consequences

- No bundle trained on real data exists for productive use. The demo runs on invented customers and is not affected.
- **Who might disagree:** a lender, because the model that is refused would earn as much as the others. A young man who would have repaid, because publishing the gap does not close it. A statistician, because the largest of fifteen gaps is always a little larger than the truth.
- A new attempt would be worth it with more data, more features that say something about young customers, or other training rules. It has to pass the same limits.
