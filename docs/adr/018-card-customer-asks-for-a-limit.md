# ADR-018: A card customer asks for a credit limit

- **Status:** Accepted
- **Date:** 2026-12-30
- **Specification:** sections 5.4, 7.1, 8.3, 20.2 (Q7)

## Context

The data describes people who already have a card. It has no income, loan amount or term, so an application for a loan would have nothing to do with it. Its only amount that somebody could ask for is the credit limit, which is an earlier decision of the bank: customers with a high limit default less, because the bank gave it to people it trusted. A model that sees the limit learns this and would reward asking for more.

## Decision

An existing card customer asks for a new credit limit. The model scores how the account was used under the present limit. The present limit is only the yardstick for bills and payments. The limit asked for is not a model input. The policy sends every request of more than 50% above the present limit to a person (`max_auto_raise`).

## Alternatives

- **Put the requested limit in place of the present one.** Rejected: the same debt would look smaller under a higher limit, so asking for more would lower the risk.
- **Use the limit as a feature.** Rejected for the same reason. It would also make a past decision of the bank a reason for the next one.
- **Approve any amount when the score is good.** Rejected: nothing in the data says what happens under a much higher limit.
- **Send every raise to a person.** Rejected for now: the automatic lane would be left without a use. Setting `max_auto_raise` to 0 does this.

## Consequences

- The system answers yes, or passes the case to a person. It does not choose a limit, and pricing and setting limits stay out of scope.
- The 50% is an illustrative assumption, like the margin and the loss. It changes only together with the policy version.
- A counterfactual may change recent repayment, never a limit. The grid search of ADR-013 stays, with payments and months behind in place of amount and term.
- No feature is an amount of money, so the currency of an application does not matter.
- Until M3-01 settles where the service gets the history, the applicant types it in. The service cannot check it, which is acceptable for a demo and for nothing else.
