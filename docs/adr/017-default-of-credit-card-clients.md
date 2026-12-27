# ADR-017: Default of Credit Card Clients instead of Home Credit

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** sections 5, 8.2 to 8.4, 20.2

## Context

The project was designed for the data of the Kaggle competition Home Credit Default Risk. The [rules of the competition](https://www.kaggle.com/competitions/home-credit-default-risk/rules), read on 27 December 2026, let a participant "access and use the Competition Data only for the purposes of the Competition". This replaces the general rule 7.A, which would also have allowed research and education. The rules do not mention publishing results. Glassbox is not an entry in the competition, so its use of the data does not appear to be covered. This is a plain reading of the text, not legal advice.

The data was never downloaded.

## Decision

Use [Default of Credit Card Clients](https://archive.ics.uci.edu/dataset/350/default+of+credit+card+clients) from the UCI Machine Learning Repository. Its licence, CC BY 4.0, allows sharing and adapting it for any purpose, with credit to the source.

## Alternatives

- **Ask Home Credit for permission.** Not chosen: the answer could take long or never come, and M2 to M5 depend on it.
- **Use the Home Credit data and publish nothing.** Rejected: the use itself is the problem, and the project exists to show its results.
- **Synthetic data only.** Rejected: results on invented data say nothing about real people, so the fairness audit and the price of restraint would have no meaning.

## Consequences

- Results, the fairness report and a trained model may be published with attribution. Rows still stay out of the repository, because they describe real people.
- Anyone can download the file without an account and check the results.
- The table has 24 columns besides the ID instead of 122, and 30,000 rows instead of 307,511. Intervals become wider, and people of 60 and over are too few for separate statistics.
- The data has no income, employment, loan amount or term. Reasons and counterfactuals built on them have to change. What an applicant applies for is open (Q7 in section 20.2).
- The data describes existing card customers. The credit limit in it is an earlier decision of the bank, and customers with higher limits default less.
- The code of M1 still has the columns of Home Credit, on synthetic data only. It moves once Q7 is answered.
- ADR-003 and ADR-004 stay valid. Where they mention Kaggle or 122 columns, they describe the earlier dataset. The premise of ADR-013, that amount and term are the two actionable inputs, no longer holds. The answer to Q7 confirms or replaces that record.
