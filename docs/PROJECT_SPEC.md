# Glassbox Credit: Project Specification

| | |
|---|---|
| **Status** | Approved baseline for a clean start. Replaces every earlier scaffold, roadmap and README draft. |
| **Version** | 1.0, 27 December 2026 |
| **Owner** | Juwan De Silva |
| **Readers** | The owner and anyone reviewing the repository |
| **Where it lives** | `docs/PROJECT_SPEC.md` in the repository |

**How to use this document.** It is the source of truth for what gets built, in what order, and why. When code and this document disagree, one of them is a bug: fix it in the same pull request. Section 17 says exactly what to do first. Appendix A is a one-page summary of the working rules.

**Words with a fixed meaning.** *Must* is a requirement with a test or check behind it. *Should* is the default, and leaving it needs a written reason. *Target* is a starting number to be revised with evidence.

## Contents

1. [What we are building](#1-what-we-are-building)
2. [Users and their journeys](#2-users-and-their-journeys)
3. [Requirements](#3-requirements)
4. [System architecture](#4-system-architecture)
5. [Data](#5-data)
6. [Model](#6-model)
7. [Decision policy and human oversight](#7-decision-policy-and-human-oversight)
8. [Explanations](#8-explanations)
9. [Fairness](#9-fairness)
10. [Decision letters](#10-decision-letters)
11. [API and storage](#11-api-and-storage)
12. [Security and privacy](#12-security-and-privacy)
13. [Usability](#13-usability)
14. [Regulatory mapping](#14-regulatory-mapping)
15. [Quality: tests, CI and monitoring](#15-quality-tests-ci-and-monitoring)
16. [Repository and technology](#16-repository-and-technology)
17. [Delivery plan: where to start and where it ends](#17-delivery-plan-where-to-start-and-where-it-ends)
18. [Working routine](#18-working-routine)
19. [Decision log](#19-decision-log)
20. [Risks and open questions](#20-risks-and-open-questions)
- [Appendix A: Working rules](#appendix-a-working-rules)
- [Appendix B: Tested integration notes](#appendix-b-tested-integration-notes)
- [Appendix C: Glossary](#appendix-c-glossary)
- [Appendix D: Sources](#appendix-d-sources)

---

## 1. What we are building

### 1.1 In one paragraph

Glassbox Credit is a consumer credit-decision system in which every decision can be explained, challenged, audited and reproduced. It estimates the probability that an applicant will have payment difficulties, turns that into a recommendation through an explicit policy, sends uncertain and negative cases to a person, and explains the outcome to the applicant in English or German. Fairness across gender and age is measured before a model may be used.

### 1.2 The problem

A credit model that only outputs a score leaves four people without an answer:

- The **applicant** cannot tell why they were declined or what would change it.
- The **credit officer** cannot tell when to disagree with the model.
- The **auditor** cannot reconstruct a decision made months ago.
- The **lender** cannot show that the model treats groups fairly.

The product is the set of answers to those four questions. The model is one component of it.

### 1.3 Goals

| # | Goal | Evidence that it is met |
|---|---|---|
| G1 | Every decision has a faithful explanation | Reason codes add up to the model output; each counterfactual is re-scored and changes the outcome |
| G2 | No adverse decision without a person | A decline cannot reach `FINAL` without an officer action; tested at API and database level |
| G3 | Unfair models are blocked | The promotion gate rejects a deliberately biased model in CI |
| G4 | Decisions are reproducible | `glassbox replay <decision_id>` returns the same score, lane and reasons |
| G5 | Letters say only what the system knows | Faithfulness suite passes; any failure falls back to a template |
| G6 | A stranger can run it | `git clone`, then one command, gives a working demo with no download of real data and no API key |

### 1.4 Non-goals

These are out of scope for v1. Do not build them, even if they look easy.

- Real lending, real applicants or real personal data
- Any claim of legal compliance. The wording is always "designed around" or "aligned with"
- The best possible score on the dataset. Section 5.4 removes predictive features on purpose
- Pricing, choosing a credit limit, fraud detection, affordability checks or identity verification
- Microservices, Kubernetes, feature stores, message brokers or streaming
- Deep learning, or a chatbot that discusses decisions
- Automatic retraining

### 1.5 What makes it worth showing

Many public notebooks fit a model to this dataset. The parts that are uncommon are:

1. **The price of restraint.** The project measures how much accuracy is lost by refusing gender, age, marital status and education, and publishes that number: 0.011 ROC-AUC (0.002 to 0.020).
2. **Counterfactuals that respect policy.** They target the actual approval threshold, only change things an applicant can change, and are benchmarked against a standard library.
3. **No automated declines**, enforced in the database as well as the interface.
4. **An LLM that cannot invent facts,** because it never writes numbers or legal text.
5. **A fairness gate that is itself tested,** with a planted-bias model.

---

## 2. Users and their journeys

| Persona | Needs | Main fear |
|---|---|---|
| **Amira, applicant** | To know the outcome, the reasons, and what to do next, in her language | Being rejected by a machine with no recourse |
| **Jonas, credit officer** | To clear a queue quickly without rubber-stamping | Being blamed for a decision he could not see into |
| **Dr. Keller, auditor** | To reconstruct any decision and see fairness evidence | A gap in the record |
| **Juwan, ML engineer** | To train, compare and promote models safely | Shipping something broken or biased |
| **Visitor (recruiter or engineer)** | To understand the project within two minutes | Having to install things to see anything |

### 2.1 Applicant journey

1. Amira submits an application (or picks a demo persona) and sees a reference number and a one-time access code.
2. The status page says one of: *approved*, *being reviewed by a person*, or *not approved*. It never shows "declined" while a decline is awaiting confirmation.
3. If not approved, she sees up to four reasons in plain language, then up to three changes that would have led to approval, or an honest statement that none was found.
4. She can switch between English and German at any point, and download the letter.
5. She can press **Ask a person to review this**, add her own point of view, and see that request's status.

### 2.2 Credit officer journey

1. Jonas opens a queue sorted by age of case, with the lane shown (*borderline*, *decline confirmation* or *contested*).
2. For a borderline case, he sees the application facts first and records a preliminary view. Only then does the model's score appear. This limits anchoring on the machine.
3. He sees reasons, counterfactuals and data-quality warnings, then approves or declines with a reason category and a written rationale.
4. For a decline, he previews the letter before release.
5. A contested case must go to a different officer from the one who decided it.

### 2.3 Auditor journey

1. Dr. Keller opens a decision by ID and sees its timeline: inputs, model version, policy version, score, reasons, human actions and letter.
2. She runs a replay and gets a match or mismatch result.
3. She opens the fairness report for the active model, and the override statistics by group.
4. She verifies the audit chain and gets a pass, or the first broken entry.

---

## 3. Requirements

### 3.1 Functional

| ID | Requirement | Milestone |
|---|---|---|
| F1 | Accept and validate an application; reject invalid input with field-level messages | M1 |
| F2 | Return a calibrated probability, a lane and a decision record | M1, M3 |
| F3 | Produce up to four reason codes per decision, in EN and DE | M4 |
| F4 | Produce up to three verified counterfactuals, or an explicit "none found" | M4 |
| F5 | Queue borderline, decline-confirmation and contested cases | M6 |
| F6 | Let an officer decide, with mandatory rationale | M6 |
| F7 | Let an applicant contest a decision and state their view | M6 |
| F8 | Generate EN and DE letters, with checks and a template fallback | M7 |
| F9 | Record each event in a tamper-evident log, and replay any decision | M1 (log), M6 (replay) |
| F10 | Audit fairness by gender, age band and their intersection | M5 |
| F11 | Block promotion of a model that fails any gate | M5 |
| F12 | Report data drift, prediction drift and fairness over time | M9 |

### 3.2 Quality attributes

| Attribute | Target | How it is checked |
|---|---|---|
| Latency | Decision with reasons: p95 under 500 ms locally. Counterfactuals: hard timeout of 3 s, then "none found in time" | Load script in `scripts/` |
| Reproducibility | Same data, config and seed give the same metrics to 4 decimals on the same machine | Test that trains twice |
| Robustness | With the LLM unavailable, the system keeps working using templates | Test with a failing client |
| Portability | Runs on macOS, Linux and Windows through WSL2 or Docker | CI on Linux; manual check elsewhere |
| Coverage | At least 85% of lines overall; 100% of branches in `policy`, `audit` and `letters/checks` | pytest-cov in CI |
| Accessibility | WCAG 2.2 AA as the design target | Checklist in 13.4 |
| Maintainability | Module boundaries hold | import-linter in CI |

---

## 4. System architecture

### 4.1 Shape

A **modular monolith** with two planes:

- **Offline plane:** a command-line pipeline that turns raw data into a validated, evaluated, promoted *model bundle*.
- **Online plane:** one FastAPI service that loads a bundle and handles decisions, reviews and letters. A Streamlit front end talks only to the API.

The model bundle is the only thing that crosses between them.

```mermaid
flowchart LR
  subgraph offline[Offline plane: CLI]
    raw[(Raw CSV)] --> val[Validate and clean]
    val --> split[Split]
    split --> feat[Feature builder]
    val --> vault[(Audit attributes)]
    feat --> train[Train and calibrate]
    train --> eval[Evaluate]
    vault --> eval
    eval --> gate{Promotion gate}
  end
  gate -->|pass| bundle[[Model bundle]]
  gate -->|fail| stop[Rejected with report]
  subgraph online[Online plane: FastAPI]
    bundle --> score[Score]
    score --> policy[Policy]
    policy --> explain[Explain]
    explain --> review[Review queue]
    review --> letters[Letters]
    letters --> db[(App database)]
    review --> db
    policy --> db
  end
  ui[Streamlit UI] --> api[HTTP API]
  api --> score
  letters -.->|minimal payload| llm[LLM provider]
  db --> mon[Monitoring reports]
```

### 4.2 Why this shape

One person maintains it, one model runs at a time, and traffic is a demo. Separate services would add network failures and deployment work without solving a problem we have. Module boundaries are enforced by tooling, so a part could be extracted later.

### 4.3 Modules

| Module | Responsibility | May import |
|---|---|---|
| `domain` | Pure types: `Application`, `Score`, `Lane`, `Decision`, `ReasonCode`, `Counterfactual`, `AuditEvent` | standard library and pydantic only |
| `config` | Typed settings from YAML and environment | `domain` |
| `data` | Load, validate, clean, split, hash; synthetic generator | `domain`, `config` |
| `features` | The one feature builder and the feature registry | `domain`, `config` |
| `modeling` | Train, calibrate, evaluate, write and load bundles | `data`, `features` |
| `policy` | Probability to lane; case state machine | `domain`, `config` |
| `explain` | Reason codes and counterfactuals | `features`, `modeling`, `policy` |
| `fairness` | Group metrics, mitigation study, gate | `data`, `modeling`, `policy` |
| `letters` | Payload, LLM client, checks, templates | `domain`, `config` |
| `audit` | Append-only log, hash chain, replay | `domain`, `config` |
| `store` | Database models, repositories, migrations | `domain`, `config` |
| `api` | HTTP, authentication, orchestration | all online modules |
| `monitoring` | Drift and fairness-over-time reports | `data`, `store`, `fairness` |
| `ui` | Streamlit pages | HTTP client only, never internal modules |

`glassbox.validation`, a single file beside these packages, checks a table against a schema and keeps values out of the error. `data` and `features` share it.

Two rules are enforced by import-linter: `domain` imports nothing internal, and neither `modeling.train`, `features` nor `api` may import `data.audit_vault`, which is the only door to protected attributes. `replay` is wired up in `api` and the CLI, because it needs both the log and the model.

### 4.4 What happens on one request

```mermaid
sequenceDiagram
  participant U as UI
  participant A as API
  participant M as Model bundle
  participant P as Policy
  participant D as Database
  U->>A: POST /v1/applications (Idempotency-Key)
  A->>A: Authenticate, validate, look up the history, range-check
  A->>M: build_features, then score
  M-->>A: calibrated probability and contributions
  A->>P: decide(probability, data quality)
  P-->>A: lane
  A->>D: one transaction: application, decision, audit event
  A-->>U: 201 reference and public status
  U->>A: GET /v1/decisions/{id}/explanation
  A-->>U: reasons and counterfactuals
```

The application, decision and audit event are written in **one transaction**. If the audit write fails, the decision does not exist.

### 4.5 When something fails

| Failure | Behaviour |
|---|---|
| Bundle missing, or its hash does not match | Service refuses to start. It also does when there are several and `GLASSBOX_BUNDLE_ID` names none |
| Input outside the validated range | 422 with field messages; nothing is scored |
| Input valid but unlike the training data | Scored, flagged `out_of_distribution`, always sent to a person |
| Counterfactual search times out | Decision stands; the explanation says none was found |
| LLM error, timeout or failed check | Template letter; event recorded |
| Database unavailable | 503; no decision is returned |
| The emergency stop (15.3) cannot be read | As if it were on: every new application goes to a person |

**Principle: fail towards a person, never towards an automatic outcome.**

---

## 5. Data

### 5.1 Source

[Default of Credit Card Clients](https://archive.ics.uci.edu/dataset/350/default+of+credit+card+clients) from the UCI Machine Learning Repository: 30,000 credit card customers of a bank in Taiwan, with one row each. It replaced Home Credit Default Risk on 27 December 2026, before any of that data was downloaded (ADR-017).

- **Licence:** Creative Commons Attribution 4.0 (CC BY 4.0). Results and a trained model may be published, with credit to the source.
- **Citation:** Yeh, I. (2009). Default of Credit Card Clients [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C55S3H
- **Label:** 1 means that the customer defaulted on the payment of October 2005, the month after the data ends. This is 6,636 rows, or 22.1%.

There is one table. The CSV export of UCI calls its columns `X1` to `X23` and `Y`. The original workbook has names, and this document uses those. Both files hold the same values in the same order.

| CSV | Name | Meaning |
|---|---|---|
| `ID` | `ID` | Row number |
| `X1` | `LIMIT_BAL` | Credit limit granted, in New Taiwan dollars |
| `X2` | `SEX` | 1 male, 2 female |
| `X3` | `EDUCATION` | 1 graduate school, 2 university, 3 high school, 4 others |
| `X4` | `MARRIAGE` | 1 married, 2 single, 3 others |
| `X5` | `AGE` | Years |
| `X6`–`X11` | `PAY_0`, `PAY_2`–`PAY_6` | Repayment status from September back to April 2005. The name `PAY_1` does not exist |
| `X12`–`X17` | `BILL_AMT1`–`BILL_AMT6` | Amount billed, from September back to April |
| `X18`–`X23` | `PAY_AMT1`–`PAY_AMT6` | Amount paid, from September back to April |
| `Y` | `default payment next month` | The label |

### 5.2 Known limits, stated openly

These go into the data card and the README.

1. **Not representative of Germany or the EU.** The data comes from one bank in Taiwan. No conclusion about German applicants is valid.
2. **Old, and one moment only.** It covers April to October 2005. A true out-of-time test is impossible, and real drift cannot be shown.
3. **Existing customers, not applicants.** Outcomes exist only for people who already had a card. Error rates for people who were refused one are unknown, and this affects the fairness results as well.
4. **No income, employment or loan term.** The data cannot say whether somebody can afford a repayment. It only shows how an account was used for six months.
5. **The credit limit is an earlier decision of the bank.** Customers with high limits default less: 13.8% in the highest fifth against 31.8% in the lowest. The bank gave high limits to people it trusted, so this does not show that a lower limit causes default.
6. **Some codes are undocumented** (5.3).
7. **Few older customers.** Only 339 people are 60 or over, too few for separate statistics (9.2).

### 5.3 Quirks to handle

Counted on the whole file.

| Quirk | Handling |
|---|---|
| `EDUCATION` has 345 rows with the undocumented codes 0, 5 and 6 | Keep as they are and count them. The column is not a model input |
| `MARRIAGE` has 54 rows with the undocumented code 0 | The same |
| `PAY_*` uses -2 and 0, which the source does not explain. 25,939 rows contain at least one | Keep as separate codes. Never treat them as "months late", and state the assumption in the data card |
| `BILL_AMT*` is negative in 1,930 rows | Keep. A credit balance is the likely reason, but the source does not say so |
| The bill exceeds the limit in 3,931 rows | Keep. A use of the limit above 100% is possible |
| 35 rows repeat another row in everything but the ID | Keep, and put equal rows into the same split |
| Extreme amounts, up to about 1.7 million | Keep in the raw data; winsorise in the builder at the 0.5% and 99.5% quantiles of the training split only |
| No value is missing | The builder still handles missing values, because an application can lack one |

### 5.4 Feature policy

Each raw column has a status in `configs/features.yaml`. **A column not listed there cannot be used**, so the default is to deny.

| Status | Columns | Why |
|---|---|---|
| **Audit only** | `SEX`, `AGE` | Needed to measure fairness; never a model input |
| **Denied: direct proxy** | `MARRIAGE` | Reveals the family situation |
| **Denied unless argued in an ADR** | `EDUCATION` | Some financial signal, strong social proxy |
| **Denied: no financial meaning** | `ID` | Only identifies a row |
| **Denied: the outcome** | `default payment next month` | Unknown when a decision is made |
| **Allowed** | `LIMIT_BAL`, `PAY_*`, `BILL_AMT*`, `PAY_AMT*` | Financially relevant and explainable. `LIMIT_BAL` is only the yardstick for bills and payments, never a feature by itself (ADR-018) |

Aim for **at most 40 model features**. A registry entry looks like this:

```yaml
- name: limit_use
  source: [BILL_AMT1, LIMIT_BAL]
  dtype: float
  valid_range: [-10, 20]
  winsorise: true          # extreme values are cut to limits learned in training
  monotone: 1              # higher value never lowers predicted risk
  reason_group: credit_use
  actionable: derived      # moves only when its raw inputs move
  rationale: Share of the present credit limit in use
```

Removing a feature does not remove bias: other features may still carry the signal. The audit in section 9 is therefore required even though gender and age are excluded.

**What an application is.** An existing card customer names an account and the credit limit asked for. The service looks up the present limit and six months of bills, payments and months behind, as a bank would in its own systems (ADR-019). Here the accounts are invented and live in `configs/sample_accounts.yaml`. No feature is an amount of money, so the currency does not matter.

**What the features cover.** All six months, April to September, and nothing from October, the month of the outcome. A payment answers the bill of the month before. The latest bill is therefore not due yet, and the oldest payment answers a bill that nobody knows, so neither counts when the share that was paid is computed. The limit asked for is not a model input; section 7.1 says what it does.

### 5.5 Splits

Stratified by target with a fixed seed, and saved as ID lists so that they never change silently.

| Split | Share | Only used for |
|---|---|---|
| `train` | 60% | Fitting |
| `valid` | 10% | Early stopping and tuning |
| `calib` | 10% | Calibration |
| `policy` | 10% | Choosing thresholds, comparing mitigations |
| `test` | 10% | Final report. Opened once per release candidate, and logged each time |

Choosing thresholds on the test set would make its results look better than they are, which is why `policy` exists.

Each of the small splits has about 3,000 rows, so intervals are wide and small groups disappear quickly.

### 5.6 Validation and lineage

- Pandera schemas run at two points: raw input and feature output. Failures list the column, the rule and the row count, never row contents.
- Every dataset gets a SHA-256 hash of the file bytes. The hash goes into MLflow and the bundle.
- `data/` is gitignored apart from its README. A pre-commit hook blocks CSV and Parquet files everywhere except `tests/fixtures/`.

### 5.7 Synthetic data

`glassbox data synth` creates fake data with the same columns and file format. It is written from public knowledge of the schema and is **not** fitted to the real rows. It serves:

- **Tests and CI,** which never need the real data
- **The default demo,** so that G6 holds
- **The fairness-gate test,** through a `--bias-strength` option that plants a known disparity

**How the disparity is planted.** The option is a share from 0 to 1. That share of the women who repaid gets the account history of a man who defaulted, with the present limit. Gender itself is in no feature, and no row shows that its history was moved. The group was picked at random and stands for nobody. With 50,000 customers to measure on, creditworthy women are approved less often than creditworthy men by about 0.4 times the strength: 0.04 at 0.1, 0.09 at 0.2 and 0.16 at 0.4. Such a file goes into `data/planted_bias/`, and the command refuses a path without that name.

---

## 6. Model

### 6.1 Ladder

Build in this order. Each step must justify itself against the one before.

1. **Constant prediction:** the floor
2. **Logistic regression** on the allowed features: the interpretable reference
3. **LightGBM** with monotonic constraints on the same features: the candidate
4. **Unrestricted LightGBM** with all columns: benchmark only, never deployable, used to compute the price of restraint

If LightGBM beats logistic regression by less than 0.01 ROC-AUC, discuss deploying the simpler model in an ADR.

### 6.2 Choices

- **Missing values and categories** use LightGBM's native handling.
- **Monotonic constraints** apply where direction is common sense. They prevent explanations such as "your lower debt counted against you".
- **Class imbalance:** no resampling and no class weights, because both distort probabilities and the policy depends on probabilities.
- **Tuning:** a random search of at most 50 trials on `valid`. Tuning is not where this project earns its value.
- **Calibration:** Platt scaling (a sigmoid) by default, with isotonic as a comparison. Isotonic calibration creates plateaus: in our integration check it reduced 3,978 distinct scores to 34. On a plateau a small improvement by the applicant changes nothing, which damages counterfactuals.

### 6.3 Metrics

| Metric | Purpose | Target |
|---|---|---|
| ROC-AUC | Ranking | At least 0.70 on allowed features; investigate leakage above 0.82 |
| PR-AUC | Ranking for a rare class | Reported next to the 22% base rate |
| Brier score and log loss | Probability quality | Better than the constant model |
| Expected calibration error, 10 equal-count bins | Trustworthiness of probabilities | At most 0.01, or no more than a perfectly calibrated model shows by chance |
| Expected profit at the policy threshold | Business meaning | Better than logistic regression |
| Approval rate and default rate among approved | Plain-language result | Reported |

Profit is per applicant, as a share of the amount lent, if everybody below break-even is approved. Until the release candidate, results come from the `policy` split, on which nothing is fitted or tuned.

All metrics carry 95% bootstrap confidence intervals. Never report accuracy: always predicting "no default" gives about 78%.

### 6.4 Model bundle

```text
bundles/2027-02-14_a1b2c3d/
  model.txt            LightGBM native text format
  calibrator.json      Sigmoid coefficients
  features.yaml        Exact registry used
  limits.json          Lowest and highest value of each winsorised feature, from the training rows
  policy.yaml          Thresholds and their derivation
  reference_stats.json Ranges for out-of-distribution checks
  metrics.json         Performance with intervals
  fairness.json        Group metrics (aggregates only), the limits and the result of each check
  manifest.json        Git SHA, data hash, versions, SHA-256 of every file
```

**No pickle or joblib files.** Loading a pickle can execute arbitrary code. The formats above are data only, and the service checks every hash before loading. The manifest cannot list its own file hash, so it carries a hash of its other fields. A missing or extra file is refused as well.

### 6.5 Promotion

`glassbox model promote <run_id>` creates a bundle only if all of these pass: performance floor, calibration, fairness gate (9.4), explanation checks (8.5) and replay of 100 sample decisions. It then asks for a typed rationale, and for an answer to every fairness warning. Both go into the manifest. MLflow records experiments; the bundle is what runs.

Training leaves a candidate in `runs/<run_id>/`, which the service refuses. A fairness gate that could not compare any groups, or a model trained on invented customers, makes a bundle "for demo use only", and the service then needs `GLASSBOX_ENV=demo`. The calibration gate passes at an error of at most 0.01, or if a perfectly calibrated model would show the error by chance in as many rows.

When a gate fails, no bundle is written. The results of all gates and the fairness report go to `rejected.json` beside the candidate, so that the reason for the refusal can be read and published.

---

## 7. Decision policy and human oversight

### 7.1 From probability to lane

The policy is a small pure function, separate from the model, so that each can change and be audited alone.

A loan breaks even when the expected margin equals the expected loss:

```text
break_even = margin / (margin + loss_given_default)
```

With the illustrative assumptions of a 10% margin and a 45% loss given default, `break_even = 0.10 / 0.55 = 0.182`. **These are assumptions, not facts about any lender.** They live in config, and the report includes a sensitivity table.

About 22% of the customers in the data defaulted, so the average case lies above this break-even. A large share is therefore proposed for decline and needs a person: 33% of the `policy` split, besides 10% borderline cases. `docs/model_metrics.json` has the share and default rate of each lane, and the same for other margins and losses.

| Lane | Rule | What follows |
|---|---|---|
| `AUTO_APPROVE` | p < `t_low`, and no data-quality or distribution flag | Approved automatically |
| `BORDERLINE` | `t_low` ≤ p < `t_high`, or any flag with p < `t_high` | Full human review |
| `DECLINE_PROPOSED` | p ≥ `t_high` | A person confirms or overturns |

The model scores how the account was used, not the limit asked for. A request of more than `max_auto_raise` above the present limit, 50% for now, is therefore flagged `large_raise` and goes to a person (ADR-018).

A case is flagged `out_of_distribution` when one of its features lies beyond what about one in a thousand training customers had in that direction, or belongs to a group that is new, and `data_quality` when more than a quarter of its features are missing.

A flagged case with p ≥ `t_high` stays in `DECLINE_PROPOSED`. A person decides in both lanes, and this one does not hide the high risk. A missing or invalid probability is an error and never leads to a lane.

`t_low` and `t_high` sit either side of `break_even`, or on it. The band is widened until the borderline lane holds about 10% of cases on the `policy` split, which stands for review capacity.

### 7.2 No automated declines

The system may approve by itself. It may only *propose* a decline. This is the most important product decision in the project, for three reasons:

- Automated refusal of credit is the textbook case for GDPR Article 22, and the Court of Justice held in the SCHUFA case (C-634/21) that producing a score can itself be the automated decision when the lender relies heavily on it.
- EU consumer credit law gives applicants a right to human intervention when automated processing is used (section 14).
- Errors are not symmetrical for the applicant: a wrong decline is invisible unless somebody looks.

Until an officer has given a view on a borderline case, no answer that this officer can get shows the score, the reasons or what a colleague decided. The view cannot be changed. A proposed decline needs no view, because the lane already says what the model thinks. The seconds are measured by the service, from the last time the officer opened the case. When two officers decide the same case, the first one wins and the other sees the result.

A human click is not enough by itself. If officers confirm everything, oversight is only nominal, so the system tracks the override rate, time per case and agreement with the preliminary view, and shows a warning when an officer confirms 50 cases in a row.

- An **override** is a decision against the proposal of the system. Only the lane "decline proposed" contains a proposal. A borderline case is neither an override nor a confirmation, and does not end a row. There, the first view and the final decision are compared. `policy/oversight.py` is the only place that defines this.
- Auditors see the figures of all officers together: in total, by lane and by month. Officers see their own and nobody else's. Fewer than 200 cases give no figure, as in 9.2. The service does not know who defaults later, so the second half of that rule does not apply here.
- The warning goes to the officer and to the auditors, blocks nothing, and is recorded once for each row. It says that there can be good reasons.
- In the demo, a table by group shows invented labels, given by chance, and says so. Outside the demo there is none, because the service knows neither gender nor age.

### 7.3 Case states

```mermaid
stateDiagram-v2
  [*] --> SCORED
  SCORED --> FINAL_APPROVED: auto approve
  SCORED --> IN_REVIEW: borderline or decline proposed
  IN_REVIEW --> FINAL_APPROVED: officer approves
  IN_REVIEW --> FINAL_DECLINED: officer declines with rationale
  FINAL_DECLINED --> CONTESTED: applicant asks for review
  CONTESTED --> FINAL_APPROVED: second officer overturns
  CONTESTED --> FINAL_UPHELD: second officer upholds
  FINAL_APPROVED --> [*]
  FINAL_UPHELD --> [*]
```

Transitions live in one table in `policy/states.py`; anything else raises an error. The database repeats both rules: a trigger refuses every step that is not in the table, and a constraint requires a reviewer ID on every declined, contested or upheld case. A bug in the API can therefore bypass neither.

`SCORED` is never stored, because the first step follows in the same transaction. The event `decision_recorded` holds its result, and each later step adds an event `state_changed`. A step is stored only if the case still stands where it was read, so two people who act at once cannot both succeed.

---

## 8. Explanations

### 8.1 Two questions, two methods

| Question | Method | Audience |
|---|---|---|
| Why this result? | SHAP contributions, grouped into reason codes | Everyone |
| What would have changed it? | Counterfactuals from an exhaustive grid search, with DiCE as a comparison | Applicant and officer |

### 8.2 Reason codes

1. Compute contributions in log-odds with LightGBM's built-in `pred_contrib=True`. In our check this matched SHAP's TreeExplainer, so the service does not need the `shap` package; keep it for offline plots.
2. Sum contributions by `reason_group`. Correlated features split credit between them, so groups are more stable than single features.
3. For a decline, keep groups that pushed risk **up**, largest first, at most four, dropping any below 5% of the total upward push.
4. Map each group to a catalogue entry with EN and DE text, written by a person. **The LLM never writes reason codes.**

| Code | English, when the fact holds | English, otherwise |
|---|---|---|
| `REPAYMENT_HISTORY` | In at least one of the last six months, a payment was late. | The record of payments in the last six months. |
| `CREDIT_USE` | A large part of the credit limit is already in use. | How much of the credit limit was used in the last six months, and how that changed. |
| `PAYMENT_AMOUNT` | The latest payments were small compared with the amounts billed. | The size of the payments in the last six months. |

Every reason has two sentences, because a contribution compares a case with the average customer. Somebody who never used the card can get `CREDIT_USE`, and must not read that much of the limit is in use. The code checks the fact: at least one month with a delay, at least half of the limit in use, or less than half of the last two bills paid.

`locales/reason_codes.yaml` also has the German sentences, which need review by a native speaker before v1. The credit limit itself has no code, because it is not a feature.

**One dominant input.** If a single input drives a decline, the officer should know. Report an ablation without the latest repayment status, `PAY_0`, in the model card, and flag to the officer any case where it supplies more than half of the upward push. The share is that of `months_late`, the one feature that is this status and nothing else.

### 8.3 Counterfactuals

A counterfactual must be **valid** (changes the lane), **actionable** (the applicant could do it), **plausible** (within observed ranges) and **small**.

- **Target the policy, not 0.5.** Success means p < `t_low`.
- **Vary raw inputs, not derived features.** A changed bill must also update the share of the limit in use. The search therefore runs through the real feature builder.
- **Allowed changes:** a larger latest payment, fewer months behind, or both. Never a limit: a lower limit goes with *more* default in the data, so "ask for less" is not supported by the evidence (ADR-018).
- **What moves with a payment:** the latest bill falls by the same amount, because money that is paid is no longer owed. Nobody is told to pay more than the bill before, or more than is still owed.
- **Never:** gender, age or anything the applicant cannot influence.
- **Re-score each candidate** with the deployed bundle and discard any that fail. A library's own success flag is not enough (8.4).
- **If none is found, say so.** Do not relax the rules to produce something.

Applicant wording is written in M4. It always ends with: "This is not a promise for a future application." The amounts in the data are New Taiwan dollars of 2005, and the page must not present them as euros.

### 8.4 Search engine: grid first, DiCE as a benchmark

This section was written for two inputs that an applicant could act on, amount and term. The dataset has neither. The inputs are now the payments and the months behind (ADR-018). The reasoning holds for any two to four inputs: every sensible combination can simply be tried.

We compared both methods on 60 synthetic cases above the threshold:

| | Grid (60 × 60) | DiCE 0.12, genetic |
|---|---|---|
| Solvable cases solved (59) | 59 | 42 |
| Suggestions that did not change the outcome | 0, by construction | 5 |
| Mean time per case | 0.06 s | 1.2 s |

A missed solution means telling an applicant that nothing would have helped when something would. So **the grid is the production engine.**

- Try values from the current one in the direction that lowers risk, in steps of 100 units and one month.
- Among valid results, show the smallest change in each input, and the best balance. For each number of months only the smallest payment counts, so near-duplicates cannot occur, and equal results are shown once.
- Stop after 3 seconds. "None found in time" is then a different result from "none found".
- "None found" then has an exact meaning: no combination on the grid leads to approval.

**DiCE stays as an offline benchmark.** `glassbox model compare-dice` repeats the comparison on the real model. There, the grid solved 16 of 16 solvable cases and DiCE 8, and DiCE had to be stopped after 10 seconds in 44 of 60 cases (ADR-013). DiCE becomes useful if more actionable inputs are added, because a grid grows too quickly beyond about four. It needs the adapter in Appendix B, since it rejects missing values and breaks LightGBM's categorical handling. It also raises an exception when it finds nothing, so callers must catch that.

### 8.5 Explanation checks

- Contributions plus the base value equal the raw score (tolerance 1e-6)
- Every shown counterfactual re-scores into the approval lane
- No counterfactual touches a non-actionable field
- The same input gives the same explanation
- Every reason group has text in both languages
- "None found" appears only where trying every combination finds nothing either

`glassbox model promote` runs these checks on 500 cases of `policy` with a fixed seed, a third from each lane. One wrong case stops the promotion. The counts travel with the bundle and appear in the model card.

---

## 9. Fairness

### 9.1 What we measure

In all tables, "approved" means p < `break_even`, so the model is judged apart from human review. A second table reports final outcomes after review.

| Metric | Question it answers | Role |
|---|---|---|
| **Approval rate among people who repaid** (equal opportunity) | Do creditworthy people in each group get the same chance? | **Primary** |
| Calibration by group: average prediction minus the share that defaulted | Does "10% risk" mean 10% in every group? | Guardrail |
| Approval-rate ratio | How different are overall outcomes? | Reported, with a warning below 0.80 |
| Default rate among approved | Is one group approved at higher risk? | Reported |
| Share sent to review | Does one group wait longer? | Reported |

**Why equal opportunity is primary.** The harm that concerns us most is refusing somebody who would have repaid. When base rates differ, calibration and equal error rates cannot in general both hold, so a priority has to be chosen and defended. The report must show the metrics that look worse as well.

The 0.80 ratio is a rule of thumb from US employment practice, not an EU legal threshold. Treat it as a signal only.

### 9.2 Groups

- Gender: female and male, as recorded (`SEX`). Every row has one of the two
- Age: under 30, 30–44, 45 and over. The whole file has 339 people of 60 and over, and the `policy` split has 34. Alone they would always be suppressed and nobody would see how they are treated, so they belong to the last band, and the report gives their number
- Intersection: gender by age band
- Suppress any group with fewer than 200 rows or 50 defaults, and say that it was suppressed
- Report a 95% bootstrap interval for every difference. It compares the group with the highest value and the one with the lowest, and keeps these two in every resample
- Groups are suppressed because their numbers would mostly be chance. The number of rows is still given

### 9.3 Mitigation study

Compare on the `policy` split and plot the primary gap against expected profit.

| Option | Needs gender or age at decision time? | Deployable here? |
|---|---|---|
| Baseline with restricted features | No | Yes |
| Remove the strongest proxy features | No | Yes |
| Reweighing during training | No, training only | Yes |
| Fairlearn `ExponentiatedGradient` | No, training only | Only as a single chosen predictor. The default is a randomised mix, so two identical applicants could get different answers |
| Fairlearn `ThresholdOptimizer` | **Yes** | **No.** Different thresholds by gender are direct different treatment. Use it only to show what is theoretically reachable |

Write down what was chosen, what it cost, and who might reasonably disagree.

`glassbox model mitigate <bundle>` repeats the study. **No option that the service may use brings the gap below the limit,** so the baseline stays and is refused by the gate ([ADR-020](adr/020-keep-the-model-and-the-limits.md)).

### 9.4 The gate

```yaml
# configs/fairness.yaml
equal_opportunity_difference_max: 0.05   # largest gap between groups
calibration_gap_max: 0.02                # per group, absolute
max_regression_vs_active: 0.01           # may not get clearly worse
approval_ratio_warn_below: 0.80
```

The gate fails on the point estimate: a value equal to the limit still passes. If the interval crosses the limit, it passes with a warning that must be acknowledged in the promotion rationale. The primary metric is judged for gender, for age and for both together, and calibration for every group that is not suppressed. The ratio of approval rates only ever warns.

The regression limit compares the new model with the active one on the same rows. The first model has no predecessor, so only the fixed limits apply. If so many groups are suppressed that a comparison is impossible, the gate is "not evaluated", and the bundle is for demo use only. **After M5, changing a limit requires an ADR,** so that thresholds are not loosened to make a model pass.

### 9.5 The gate in CI

CI does not download the real data, so the check has two honest parts:

1. **Does the gate work?** CI trains on synthetic data twice. The fair version must pass and the planted-bias version must fail.
2. **Is the published report in order?** `glassbox model promote` measures the groups, and `glassbox model report` copies the aggregates to `docs/fairness.json`, because Git ignores `bundles/`. CI checks that the report belongs to the published model, that its content has the published hash, that every verdict follows from the numbers and the committed limits, and that a model beyond a limit is not called promoted.

A refused model is published as refused, and the job stays green, because the gate did its work. It goes red when the gate is switched off, when a promoted model exceeds a limit, and when the report was edited.

Part 2 trusts that the report was produced honestly on the owner's machine. Somebody who changes the numbers and both hashes together is not noticed. State this in the README rather than implying that CI audits the real model.

---

## 10. Decision letters

### 10.1 Principle

A letter has legal and human weight, so the LLM gets the smallest useful job: turning approved reason texts into connected, kind and plain prose. Everything that must be right is written by code or by a person.

| Part | Written by |
|---|---|
| Outcome, reference, date | Code |
| **Explanation paragraph** | **LLM, checked** |
| What would have changed the outcome | Code, from verified counterfactuals |
| Data categories used, role of the automated system | Fixed text |
| Right to human review, to state a view, and how | Fixed text |

Approval letters use templates only. The LLM is called only for final declines.

### 10.2 Contract

The LLM receives no name, reference, amount, score, gender or age:

```json
{
  "language": "de",
  "outcome": "declined",
  "reasons": [
    {"id": "R1", "code": "REPAYMENT_HISTORY", "text": "Einige der letzten Zahlungen auf dem Konto kamen verspätet."},
    {"id": "R2", "code": "CREDIT_USE", "text": "Ein großer Teil des Kreditrahmens ist bereits ausgeschöpft."}
  ]
}
```

It must return structured output:

```json
{
  "sentences": [
    {"text": "…", "supports": ["R1"]},
    {"text": "…", "supports": ["R2"]}
  ]
}
```

### 10.3 Checks

Checks run in this order. The first failure triggers one retry, then the template.

1. Output matches the schema and the length limit
2. Every reason is supported at least once, and every cited ID exists
3. No digits, percentages or currency
4. Language is correct; German uses formal "Sie"
5. No banned content: protected attributes, promises, legal claims, blame, or advice to change personal circumstances
6. No topic outside the supplied reasons, checked with a keyword list per reason code

Rule-based checks cannot prove meaning. An offline evaluation therefore adds an LLM judge and a hand-labelled set. **Report the judge's agreement with the human labels, not only its pass rate.**

### 10.4 Test set

At least 60 cases, half in each language: 30 normal, 15 edge cases (one reason, four reasons, unusual combinations) and 15 deliberately wrong outputs that the checks must catch. Track two rates: bad letters accepted (target: 0 of the 15) and good letters rejected (target: under 10%).

### 10.5 Operation

- The provider sits behind a `LetterWriter` protocol with three implementations: `ProviderWriter`, `TemplateWriter` and `FakeWriter`. The provider is chosen in M7 (Q5).
- The model name, prompt version and temperature are config, and are stored with each letter.
- Without an API key, the system uses `TemplateWriter`. The demo must work this way.
- Each letter says that an automated system contributed and that a person made the decision.
- An officer sees the letter before release. The released text is stored exactly as sent.

---

## 11. API and storage

### 11.1 Endpoints

| Method and path | Role | Purpose |
|---|---|---|
| `POST /v1/applications` | public, rate-limited | Submit; returns reference and one-time access code |
| `GET /v1/sample-accounts` | public | The invented accounts, with their six months (ADR-019) |
| `POST /v1/auth/applicant` | public, rate-limited | Exchange reference and code for a short-lived token |
| `POST /v1/auth/staff` | public, rate-limited | Staff login |
| `GET /v1/applications/{ref}` | that applicant, staff | Public status |
| `GET /v1/decisions/{id}/explanation` | that applicant (final only), staff | Reasons and counterfactuals |
| `POST /v1/decisions/{id}/contest` | that applicant | Request review and state a view |
| `GET /v1/decisions/{id}/letter?lang=de` | that applicant, staff | Released letter |
| `GET /v1/users`, `POST /v1/users` | admin | See and create staff accounts |
| `POST /v1/users/{username}/disable`, `.../password` | admin | Lock an account, or set a new password |
| `GET /v1/reviews` | officer | Queue, the oldest first, with filters for lane, stage and flag |
| `GET /v1/reviews/{id}` | officer | One case: the facts, and the score once this officer may see it |
| `POST /v1/reviews/{id}/preliminary` | officer | Record a view before seeing the score |
| `POST /v1/reviews/{id}/decision` | officer | Approve or decline with rationale |
| `GET /v1/audit/decisions` | auditor | The latest decisions, or the one with a reference |
| `GET /v1/audit/decisions/{id}` | auditor | Inputs, versions, score, reasons, human actions and log entries in order |
| `POST /v1/audit/decisions/{id}/replay` | auditor | Recompute and compare |
| `GET /v1/audit/verify` | auditor | Check the hash chain |
| `GET /v1/operations/auto-approval` | officer, auditor, admin | Whether the emergency stop is on, and why |
| `GET /v1/oversight` | auditor | Override rate, time and agreement, in total, by lane and by month |
| `GET /v1/oversight/mine` | officer | The same about the officer who asks |
| `GET /v1/model` | auditor | The active model: version, performance, lanes, fairness by group, all from its bundle |
| `GET /healthz`, `GET /readyz` | public | Alive; bundle and database ready |

### 11.2 Conventions

- Errors use the `application/problem+json` format (RFC 9457) with a stable `code`, a readable `detail` and field errors.
- `POST /v1/applications` requires an `Idempotency-Key`. The same key with the same body returns the same result; with a different body it returns 409.
- An `Idempotency-Key` is a random UUID (version 4), because whoever knows the key and the body receives the access code. A key that is missing or of another kind gives 422.
- The access code is stored only as a hash, so a repeated request computes it again: `HMAC(audit key, idempotency key + reference)`, cut to 160 bits. The database keeps the idempotency key only as a hash too. A copy of the database is therefore not enough to compute a code, even together with the audit key.
- A repeated request gets the status of the first answer, also after a person has decided. The current status comes from `GET /v1/applications/{ref}`. After an application is erased, its key counts as new.
- The public status is `approved`, `in_review` or `not_approved`. A contested case is `in_review` again until the second officer has decided.
- Applicants never receive the raw probability, thresholds or lane names. Staff do.
- The OpenAPI file is committed, and CI fails if it changes without being updated.

Applicant view of a final decline:

```json
{
  "reference": "GBX-7K2M-9QPD",
  "status": "not_approved",
  "decided_by": "person",
  "reasons": [
    {"code": "REPAYMENT_HISTORY", "text": "Some recent payments on the account were late."}
  ],
  "alternatives": [
    {"changes": {"latest_payment": {"from": 500, "to": 2500}}, "note": "other_details_unchanged"}
  ],
  "search": "found",
  "decided_because": "repayment_history",
  "can_contest": true
}
```

- The reasons explain what the model weighed. `decided_because` is the category that the officer chose. The officer's own words stay with the staff.
- `search` says what became of the search for alternatives: `found`, `none_found`, `none_found_in_time`, `not_needed` after an approval, or `unavailable` when it failed. The reasons are given in every case.
- An applicant who asks before the decision is final gets 409 with the code `decision_not_final`. The staff can see the explanation at any time, with the probability, lane, flags and contributions.
- `GET /v1/applications/{ref}` names the decision, so that the applicant can ask for its explanation.
- The explanation is created right after the decision and stored in a transaction of its own. If that fails, the decision stands, and the explanation is created when somebody asks. A service that runs another bundle cannot do that, and answers 404.

### 11.3 Database

SQLite in WAL mode, through SQLAlchemy and Alembic. Only the API process writes. Move to PostgreSQL when there is more than one writer or a hosted deployment with real concurrency; keep SQL portable so that this is a configuration change plus a migration test.

| Table | Content | Notes |
|---|---|---|
| `applications` | Reference, submitted fields, account history used for the decision, access-code hash, idempotency-key hash, timestamps | Erasable; points at the decision, so erasing it leaves the decision intact |
| `decisions` | Reference, probability, flags, lane, state, bundle ID, policy version, reviewer | `CHECK`: declined, contested or upheld requires reviewer, and so does approving outside `AUTO_APPROVE`; `AUTO_APPROVE` allows no flag |
| `explanations` | Contributions, reasons, counterfactuals, what became of the search, whether the latest status decides | Erasable; goes with its application |
| `review_actions` | Preliminary view, decision, category, rationale, seconds taken | Insert only; one decision for each look at a case, one view for each officer |
| `auto_approval_switch` | Paused or not, reason, who and when | Insert only; the latest row counts, and no row means paused |
| `contests` | Applicant statement, state, first and second officer | One for each decision, only after a decline; `CHECK`: the second officer is another person; the statement is erasable |
| `letters` | Language, final text, writer, prompt version, check results | |
| `audit_events` | Sequence, time, type, decision ID, payload HMAC, previous hash, hash | Insert only |
| `users` | Username, password hash, role, whether it is locked or a demo account, version of the password | `CHECK`: officer, auditor or admin |

### 11.4 Audit chain and replay

Each event stores `hash = HMAC(key, previous_hash + canonical_event)`. Database triggers reject updates and deletes on `audit_events`. Personal content stays in erasable tables, and the chain holds only keyed hashes of it, so deleting an applicant's data does not break the chain.

A replay has two parts. It hashes what is stored now and compares that with the entry in the log, which finds a changed input even when the result stays the same. Then it loads the bundle that made the decision, with its own policy, and compares probability, flags, lane, policy version and reasons. The answer is `match`, `mismatch` with each difference, or `not_possible` when the application is erased or the bundle is missing or damaged. Alternatives are not compared, because their search has a time limit. Each replay is an entry in the log. Bundles of earlier models must therefore stay in the folder, with `GLASSBOX_BUNDLE_ID` naming the active one.

The canonical event is JSON with sorted keys, no spaces, ASCII only and times in UTC with microseconds. It holds the sequence number, type, decision ID, time and payload HMAC. The first event follows a hash of 64 zeros.

**Honest limit:** somebody holding both the key and the database file could rebuild the whole chain. `glassbox audit anchor` therefore prints the latest hash so that it can be stored elsewhere, such as in a signed Git tag. Removing the newest events also leaves a valid, shorter chain, which needs no key. `glassbox audit verify --anchor` compares the log with a stored anchor and detects both, up to the anchored event.

---

## 12. Security and privacy

### 12.1 What we protect

1. Applicant data and decisions. They are synthetic in the demo but handled as if real
2. The integrity of decisions, the model and the audit log
3. Secrets: LLM key, signing keys
4. The dataset. Its licence allows sharing, but it describes real people, so no row enters the repository
5. The owner's LLM budget

### 12.2 Trust boundaries

Browser to API; API to LLM provider; offline machine to model bundle; package registries to our build; repository to CI.

### 12.3 Threats and controls

| # | Threat | Control | Test |
|---|---|---|---|
| T1 | An applicant opens someone else's decision by changing the ID | Check ownership on every object; random references | Every endpoint called with the wrong token returns 404 |
| T2 | Role escalation | Role comes from the signed token and is checked on the server; default is deny | Generated role-by-endpoint matrix test |
| T3 | Guessing an access code or password | At least 128-bit codes, Argon2id hashes, rate limits, identical error text | Limit test |
| T4 | A poisoned model file | No pickle; SHA-256 manifest verified at start | A changed byte prevents start |
| T5 | Model extraction, or gaming through repeated applications | Rate limits; no raw probability for applicants; at most three counterfactuals | Response schema test |
| T6 | Tampering with history | Triggers, HMAC chain, external anchor | An edited row is detected |
| T7 | Prompt injection into letters | No free text from applicants or officers ever reaches the LLM; only catalogue text does | Payload schema forbids other strings |
| T8 | Harmful content in the UI through an applicant's statement | Rendered as plain text; `unsafe_allow_html` is banned by a lint rule | Script-tag test |
| T9 | Leaked secrets | `.env` ignored, gitleaks in pre-commit and CI, startup fails on default keys outside demo mode | CI job |
| T10 | A malicious or vulnerable dependency | `uv.lock`, pip-audit, Dependabot, GitHub Actions pinned to commit SHAs | CI job |
| T11 | Personal data in logs | Structured logs with an allowlist of fields; no request bodies | Log-capture test |
| T12 | An exhausted LLM budget | Called only after an officer action, daily cap, cache, template fallback | Cap test |
| T13 | Protected attributes reaching the model | Separate vault file, import rule, deny-by-default registry | Three independent tests |
| T14 | Exposed MLflow server | Local use only, bound to 127.0.0.1, not in the public deployment | Compose review |

### 12.4 Authentication

- Staff log in with a username and password and receive a signed token valid for 30 minutes. Applicants exchange a reference and a code for a token limited to one application and 15 minutes. The key that signs tokens is derived from the audit key.
- A missing, expired or changed token gives 401. A valid token for another application gives 404, in the same words as a reference that does not exist.
- Roles: `applicant`, `officer`, `auditor`, `admin`. The admin manages users and cannot decide cases. One table in `api/permissions.py` names the roles of each endpoint, and every request passes it. An endpoint that is missing there is refused to everybody. A role that may not use an endpoint gets 403.
- A staff token is checked against the account at each request. Locking an account or setting a new password therefore ends every sign-in at once.
- `glassbox staff create`, `disable` and `reset` manage accounts on the machine of the service. The first administrator is created this way. Every change is in the audit log, with the name of who made it.
- Demo accounts exist only when `GLASSBOX_ENV=demo`, and the UI then shows a permanent "Demo, synthetic data" banner.
- A real deployment would use the organisation's single sign-on. Building our own is acceptable only because this is a demo; say so in the README.

### 12.5 Privacy by design

- **Minimise:** collect only registry fields. Gender and age are never asked for in the application form, so the online fairness view uses synthetic labels and says so.
- **Separate:** protected attributes live in `data/vault/` and are readable only through `data.audit_vault`.
- **Limit time:** applications and explanations have a configurable retention period, 180 days by default in the demo, enforced by `glassbox data purge`. Real retention periods are a legal question and are not decided here.
- **Erase:** `glassbox data erase <ref>` deletes personal content and leaves a tombstone event.
- **Third parties:** the LLM provider receives only the payload in 10.2.

### 12.6 Containers

Multi-stage build, non-root user, read-only file system apart from the data volume, no secrets in layers, pinned base-image digest, health check. HTTPS is handled by the hosting platform or a reverse proxy.

---

## 13. Usability

### 13.1 Principles

1. **Answer first.** Outcome, then reasons, then next steps.
2. **Honest about uncertainty.** "We could not find a change that would lead to approval" beats a vague suggestion.
3. **Never blame.** "Some recent payments on the account were late", not "You are unreliable".
4. **No jargon for applicants.** The words probability, SHAP, model, lane and threshold do not appear on their pages.
5. **Oversight must be easy to do properly.** Overriding takes no more clicks than confirming.
6. **Nothing depends on colour alone.**

### 13.2 Screens

| Screen | Must contain | Must not contain |
|---|---|---|
| **Start** | What this is, demo banner, three personas, link to the repository | A login wall |
| **Apply** | The account, its simulated history, the limit asked for, an example, inline errors | Gender, age, marital status or education fields |
| **My decision** | Outcome, reasons, alternatives, language switch, letter, contest button | Score, or "declined" before confirmation |
| **Contest** | Free-text view, what happens next, confirmation | A requirement to justify the request |
| **Staff sign-in** | Username, password, role after signing in | A link from the pages of applicants |
| **Review queue** | Lane, waiting time, flags, filters | Sorting by risk by default |
| **Review case** | Facts, preliminary view, then score, reasons and alternatives; rationale; letter preview | A preselected decision |
| **Audit** | Timeline, replay, chain check | Editing of any kind |
| **Model** | Performance, fairness with intervals, limits, active version | A single "fairness score" |

Nobody types in six months of bills and payments. They come from the chosen account and are labelled "from a simulated account history".

### 13.3 States

Design each screen for loading, empty, error, partial and success. Examples:

- **Empty queue:** "No cases are waiting."
- **Case taken by a colleague:** "Another officer decided this case at 14:20. Here is the result."
- **Letter fallback, staff view:** "Standard text was used because the generated text did not pass the checks."
- **Service down:** say whether the application was saved, and what to do next. If the answer got lost, say that this is not known, and offer to send the same application again with the same key.

### 13.4 Accessibility checklist

- Full keyboard use with visible focus; logical heading order
- Contrast of at least 4.5:1 for text
- A label on every input; errors linked to fields and stated in words
- The page language is set to EN or DE correctly
- Charts have a text summary and a data table
- Readable at 200% zoom and at a width of 360 px

Streamlit restricts control over some of this. Record gaps in `docs/accessibility.md`. If the applicant pages cannot meet the checklist, replace **only those pages** with server-rendered HTML; the API already supports that.

### 13.5 Language

- All interface text lives in `locales/en.yaml` and `locales/de.yaml`. A test compares the keys.
- German uses "Sie", common words and short sentences.
- Numbers and dates follow the language: 8,500 and 8.500. A number that means something else in the other language, such as 12.000 on the English page, is refused and never guessed.

### 13.6 Usability test

Before v1, ask five people to complete three tasks without help: understand a decline, find what would change it, and contest it. Two of them should use German. Record completion and the exact words people misunderstand. Target: at least four of five complete each task. Publish the findings, including the bad ones.

---

## 14. Regulatory mapping

This is an engineering mapping by a student, not legal advice. Dates were checked on 27 December 2026; check them again before publishing.

### 14.1 Timeline that matters

| Rule | Status |
|---|---|
| **AI Act**, high-risk duties for Annex III systems, which include creditworthiness assessment (point 5(b)) | Apply from **2 December 2027**. The original date of 2 August 2026 was moved by Regulation (EU) 2026/1744 |
| **Consumer Credit Directive** (EU) 2023/2225 | National rules apply from **20 November 2026**, including in Germany |
| **GDPR** Articles 5, 13–15, 22, 25, 32 | Already apply |

So the AI Act duties are **not yet in force** for this type of system. Say "designed around the AI Act's high-risk requirements, which apply from December 2027". Do not say that they are already binding.

### 14.2 AI Act

| Article | Topic | Where it is addressed | Evidence |
|---|---|---|---|
| 4a | Special-category data for bias detection (added in 2026) | Gender and age are not special categories under GDPR Article 9, but the same safeguards are used as good practice: isolation, access limits, documented reason | Vault, import rule |
| 9 | Risk management | Section 20, the gates | `docs/risk_register.md` |
| 10 | Data governance | Section 5 | Data card, schemas |
| 11 | Technical documentation | This file, ADRs, model card | `docs/` |
| 12 | Record-keeping | 11.4 | Audit chain |
| 13 | Information for deployers | Model card, officer screens | `docs/model_card.md` |
| 14 | Human oversight | Section 7 | State machine, override metrics |
| 15 | Accuracy, robustness, security | Sections 6, 12, 15 | Metrics, threat tests |
| 26, 27 | Deployer duties, impact assessment | Short sample assessment | `docs/fria_sample.md` |
| 86 | Explanation of individual decisions | Section 8 | Explanation endpoint |

### 14.3 Credit and data-protection law

| Source | What it asks for | Design response |
|---|---|---|
| Consumer Credit Directive, Article 18 | No special-category data in the assessment; social networks are not a permitted source; with automated processing, a right to an explanation, to express a view and to request a review | 5.4, 8, contest flow |
| GDPR Article 22, and case C-634/21 (SCHUFA) | Limits on decisions based solely on automated processing; scoring can count | No automated declines |
| Case C-203/22 (Dun & Bradstreet Austria) | People must be able to understand which data was used and how. Showing how different data would have changed the result may help; an algorithm alone is not enough | Reason codes with counterfactuals |
| Equal-treatment law, such as the German AGG | Protection from discrimination | Section 9; legal assessment is out of scope |

---

## 15. Quality: tests, CI and monitoring

### 15.1 Tests

| Layer | Examples |
|---|---|
| **Unit** | Policy boundaries exactly at `t_low` and `t_high`; every state transition |
| **Property-based** (Hypothesis) | Higher probability never gives a better lane; monotone features behave; the builder never crashes on valid input |
| **Contract** | OpenAPI unchanged; the bundle loads; locale keys match |
| **Integration** | Apply, review, letter, contest, audit, on a temporary database |
| **Model** | Beats the baseline on synthetic data; trains reproducibly; no protected feature |
| **Security** | One test per control in 12.3 |
| **End to end** | Three personas through the running containers |

Tests are named after behaviour, such as `test_decline_without_reviewer_is_rejected`. No test calls the network. LLM responses are recorded fixtures.

### 15.2 CI

| Job | Content | Blocks merge |
|---|---|---|
| `lint` | Ruff, mypy (strict for `domain`, `policy`, `audit`), import-linter | Yes |
| `test` | pytest with coverage | Yes |
| `fairness-gate` | Section 9.5 | Yes |
| `security` | gitleaks, pip-audit | Yes, for secrets and fixable high-severity issues |
| `docker` | Build, start, smoke test | Yes |
| `letters-eval` | Live LLM evaluation | No; run manually, because it costs money |

### 15.3 Monitoring

Evidently compares recent decisions with the training reference: input drift, score drift, lane shares and data-quality flags. A project report adds override rate, time in queue, letter fallback rate and outcomes by group.

There is no live traffic, so `glassbox monitor simulate` creates three scenarios: no change, a rise in late payments, and a change in who applies. **Label simulated drift as simulated everywhere.** The report recommends an action (none, investigate, or stop automatic approval) and never retrains anything.

`glassbox ops pause-auto --reason "…"` sends every new application to a person. This is the emergency stop, and `glassbox ops resume-auto --reason "…"` ends it.

- The position is in the database, so it applies to the next application without a restart, and still after one. Rows are only added, and the latest one counts. The audit log records each use.
- The service looks twice: before it decides, and again in the transaction that would approve. An application that was already on its way is therefore stopped too.
- Such an application gets the flag `paused`. Replay takes the flag from the record, because it is a fact of that day and no result of the model.
- Staff see a banner with the reason. Applicants see that a person is looking, as for any other case.
- Earlier decisions do not change, and cases that are waiting still need a person after the end.

---

## 16. Repository and technology

### 16.1 Layout

```text
Glassbox/
  README.md                 Two-minute tour for visitors
  Makefile  pyproject.toml  uv.lock  compose.yaml  Dockerfile
  .github/workflows/ci.yml
  configs/                  data, features, model, policy, fairness, letters (YAML)
  notebooks/                Exploration, stored without outputs
  locales/                  en.yaml, de.yaml, reason_codes.yaml
  .streamlit/               Settings of the web page
  src/glassbox/             Modules from 4.3, plus cli.py and demo.py
  migrations/               Alembic
  tests/                    unit, property, integration, security, e2e, fixtures
  scripts/                  Load test, screenshots
  docs/
    PROJECT_SPEC.md         This file
    PROGRESS.md             Current state, updated with every topic
    openapi.json            The HTTP API, compared with the code in the tests
    adr/                    Decision records
    data_card.md  model_card.md  risk_register.md
    fria_sample.md  threat_model.md  accessibility.md
  data/                     Ignored by Git: raw, interim, vault, splits, synthetic, demo
  bundles/                  Ignored by Git: promoted models
```

### 16.2 Stack

Python **3.12**, managed with **uv**. These versions were installed together and exercised on 27 December 2026 (Appendix B). `uv.lock` becomes the authority after M0.

| Purpose | Package | Version |
|---|---|---|
| Data | pandas | **2.3.3; must stay below 3** |
| | numpy, pyarrow | 2.5.5, 26.0.1 |
| Validation | pandera, pydantic, pydantic-settings | 0.37.1, 2.14.4, 2.16.4 |
| Configuration files | pyyaml | 6.0.5 |
| Command line | typer | 0.30.1 |
| Model | lightgbm, scikit-learn | 4.7.0, 1.10.0 |
| Tracking | mlflow | 3.19.0, with a SQLite backend |
| Explanation | shap, dice-ml | 0.54.1, 0.12 |
| Fairness | fairlearn | 0.16.0 |
| Service | fastapi, uvicorn, sqlalchemy, alembic | 0.168.5, 0.58.0, 2.1.10, 1.20.1 |
| Access codes | argon2-cffi | 25.1.0 |
| Sign-in tokens | pyjwt | 2.15.1 |
| Interface | streamlit | 1.69.0 |
| Letters | LLM client library | Chosen in M7 (Q5) |
| Monitoring | evidently | 0.7.23 |

Development tools: ruff, mypy, pytest, pytest-cov, hypothesis, import-linter, pre-commit, pip-audit and gitleaks. Also needed: a rate limiter; choose a maintained one when first needed (M8) and record the choice in an ADR.

Use dependency groups so that the service image does not contain training tools: `core`, `train`, `serve`, `ui`, `monitor`, `dev`.

### 16.3 Commands

| Command | Effect |
|---|---|
| `make setup` | Install and enable hooks |
| `make check` | Everything CI checks except Docker |
| `make demo` | Synthetic data, small model, API and UI |
| `make data` | Validate, clean and split the real data; `SOURCE=synthetic` for invented data |
| `make train` | Train, calibrate, evaluate, log |
| `make audit` | Fairness report of `MODEL`, a promoted bundle or the run of a refused model |
| `make up` | Run with Docker Compose |

---

## 17. Delivery plan: where to start and where it ends

### 17.1 Strategy

**Build a thin version of the whole system first, then deepen it.** M1 delivers a crude but complete path from application to audit entry on synthetic data. Integration problems appear while they are cheap, and there is something to show from then on.

Work one milestone at a time. Do not begin the next until the exit criteria pass.

| Milestone | Outcome | Size | Depends on |
|---|---|---|---|
| **M0** Foundation | Empty but professional repository, CI green | S | – |
| **M1** Walking skeleton | Apply, score, decide, record, on synthetic data | M | M0 |
| **M2** Data | Real data validated, split, documented | M | M1 |
| **M3** Model | Calibrated model, bundle, model card | L | M2 |
| **M4** Explanations | Reason codes and counterfactuals | L | M3 |
| **M5** Fairness | Audit, mitigation study, working gate | L | M3 |
| **M6** Oversight | Review, contest, replay | L | M4 |
| **M7** Letters | EN and DE letters with checks | M | M6 |
| **M8** Hardening | Security, containers, public demo | M | M6 |
| **M9** Monitoring and v1.0 | Drift reports, final documents, release | M | M5, M7, M8 |

**Points where the project can be shown**

- **After M3:** "in progress", with an honest README
- **After M6:** the core claim is true. This is the minimum for a star project
- **After M9:** v1.0

**If time runs short,** cut in this order: M9 simulations, the LLM in M7 (keep templates), staff-login polish in M8. Never cut the fairness gate, no automated declines, or the audit log. Remove any feature from the CV text that was not built.

### 17.2 Start here

1. Create an empty repository called `Glassbox`. If an older scaffold exists, keep it on a branch called `legacy` and start `main` clean. Do not copy code across.
2. Add this file as `docs/PROJECT_SPEC.md`. Commit.
3. Install `uv` and Docker.
4. Read the sections listed under M0 below, write down the file list and any decision this document leaves open, then build M0.
5. Check the licence of the dataset before M2 (Q1 in section 20.2).

### 17.3 Milestones in detail

The working rules in Appendix A apply to every milestone. Each one ends with the sections to read first and the order of work.

#### M0. Foundation

- **Build:** `pyproject.toml` with dependency groups and the versions from 16.2, `uv.lock`, folders, ruff, mypy, import-linter, pre-commit, CI, a Makefile, `docs/PROGRESS.md`, the ADR template, and ADRs 1–13 from section 19.
- **Done when:** `make setup` and `make check` pass on a fresh clone; CI is green; a commit containing a CSV or a fake secret is blocked.

**Approach:** Read sections 4.3, 15.2, 16 and 17.3 (M0). Plan this milestone only, and write no application logic. Settle the file list and any decision this document leaves open before starting.

#### M1. Walking skeleton

- **Build:** domain types, the synthetic generator, a five-feature registry and builder, a small LightGBM model, a bundle writer and loader with hash checks, the policy function, the database, the audit chain, `POST /v1/applications`, a status endpoint, one Streamlit page, `make demo`.
- **Done when:** a fresh clone reaches a decision in the browser through `make demo`; changing one byte of the bundle stops the service; an edited audit row is detected; a failed audit write rolls back the decision.

**Approach:** Read sections 4, 5.7, 6.4, 7.1, 11.3, 11.4 and 17.3 (M1). Plan the thinnest end-to-end slice on synthetic data. Write the policy and audit tests first. Leave explanations, reviews and letters out.

#### M2. Data

- **Build:** raw schema, cleaning, vault separation, splits, hashing, the full registry with a status for every column, an exploration notebook, the data card.
- **Done when:** `make data` passes on the real file; no protected or denied column can reach the builder (three independent tests); the data card covers every limit in 5.2.

**Approach:** Read sections 5 and 17.3 (M2). The file goes in `data/raw`, as `data/README.md` describes. Never print rows; use aggregates only. Plan the schema and vault first, then list every raw column with a proposed status and reason, and approve that list before writing `configs/features.yaml`.

#### M3. Model

- **Build:** features from the six months of history, the four-step ladder, tuning, calibration, metrics with intervals, MLflow logging, `promote` (fairness check stubbed as "not evaluated", which allows demo use only), the model card.
- **Done when:** targets in 6.3 are met or a miss is explained; training twice gives the same metrics; the price of restraint is published with an interval.

**Approach:** Read sections 6 and 17.3 (M3). Implement the ladder in order, and review the results after logistic regression before going on. Keep the test split closed until the release candidate.

#### M4. Explanations

- **Build:** grouped reason codes, the bilingual catalogue, grid search over raw inputs, the DiCE comparison, the explanation endpoint, the applicant page, the `PAY_0` ablation.
- **Done when:** all checks in 8.5 pass on 500 sampled cases; derived features move correctly with their inputs; "none found" appears correctly.

**Approach:** Read section 8, Appendix B and section 17.3 (M4). Start with reason codes. For counterfactuals, write the validity and actionability tests first, then the grid search over raw inputs through the real feature builder. Add the DiCE comparison last.

#### M5. Fairness

- **Build:** group metrics with intervals, the mitigation study, the trade-off plot, the gate, both CI parts, the fairness report.
- **Done when:** the planted-bias model fails and the fair one passes; the report shows unfavourable results too; the chosen option and its cost are recorded in an ADR.

**Approach:** Read sections 9 and 17.3 (M5). Write the gate test with planted bias first. `ThresholdOptimizer` is for analysis only and must not be deployable. Do not adjust limits to make a model pass; report the numbers.

#### M6. Oversight

- **Build:** the state machine, staff authentication and roles, the queue, preliminary view, decision, contest, second-officer rule, replay, override metrics, the auditor page, the emergency stop.
- **Done when:** a decline without a reviewer is impossible through the API and directly in the database; the same officer cannot decide a contest; 100 replays match. `uv run pytest -m oversight` runs the tests that prove it.

**Approach:** Read sections 2, 7, 11, 12.4, 13.2 and 17.3 (M6). Write tests for every allowed and forbidden transition first, then the role-by-endpoint matrix test.

#### M7. Letters

- **Build:** fixed blocks, the payload, three writers, checks, fallback, officer preview, the test set and evaluation.
- **Done when:** all 15 bad outputs are caught; the demo works without an API key; the payload cannot contain personal data; a native speaker has reviewed the German text.

**Approach:** Read sections 10 and 17.3 (M7). Build `TemplateWriter` and the checks before any LLM call. Use recorded responses in tests. Then draft the prompt and review ten sample outputs per language.

#### M8. Hardening

- **Build:** remaining controls from 12.3, log allowlist, rate limits, erase and purge, containers, end-to-end tests, a hosted demo on synthetic data, the usability test.
- **Done when:** each threat has a passing test or a written acceptance; the smoke test passes in CI; usability findings are published.

**Approach:** Read sections 12, 13 and 17.3 (M8). Make a table of T1 to T14 with the current evidence for each, then close the gaps in order of severity.

#### M9. Monitoring and v1.0

- **Build:** drift reports, simulations, outcomes over time, the final data card, model card, risk register and sample impact assessment, the README with screenshots, a changelog and the `v1.0.0` tag with the audit anchor.
- **Done when:** a person outside the project can run it and explain what it does; every claim in the README links to evidence.

**Approach:** Read sections 14, 15.3 and 17.3 (M9). First list every claim in the README and docs with the file or test that proves it, and flag claims without evidence.

### 17.4 Definition of done for every pull request

- [ ] It serves the current milestone, and nothing extra was added
- [ ] Tests cover the behaviour, including at least one failure case
- [ ] `make check` passes
- [ ] No secret, raw data or personal data in code, logs or test output
- [ ] Interface text exists in EN and DE
- [ ] Spec, ADR or `PROGRESS.md` updated where needed
- [ ] The owner has read the diff and can explain it

### 17.5 After v1.0

Ideas, not commitments: a second dataset through an adapter (the UCI German Credit data also contains sex and age, but is small and old), PostgreSQL, conformal prediction for the review band, reject-inference experiments, a study of whether the preliminary view changes officer decisions.

---

## 18. Working routine

### 18.1 Routine for each topic

1. **Start:** read `docs/PROGRESS.md` and the sections of this document that the topic needs.
2. **Plan:** write a short plan for anything touching more than one module, and settle it before writing code.
3. **Build:** one branch and one topic, with tests first for `policy`, `audit`, `letters` and security.
4. **Check:** run `make check` and look at real output.
5. **Review:** read the whole diff. Anything unclear is not finished.
6. **Finish:** update `PROGRESS.md`, commit and open a pull request before starting the next topic.

### 18.2 PROGRESS.md

It states the milestone and next task, what is done, decisions since the last update, and known problems. Keep it to one page.

### 18.3 Changes that need a deliberate decision

Stop and write down the reason before: adding a dependency, changing a threshold or gate limit, changing the feature policy, altering a database constraint or security control, opening the test split, deleting data, or departing from this document. For everything else, choose the simplest option.

### 18.4 Sensitive files

Contents of `.env`, `data/raw/` and `data/vault/` never appear in code, logs, test output or issues. The main protections are that the data is pseudonymous, scripts print only aggregates, and secrets stay out of the repository.

### 18.5 Typical mistakes to watch for

| Mistake | What to do |
|---|---|
| Tests written to match wrong code | Ask what would make the test fail, then try it |
| Fitting limits, encoders or thresholds on the wrong split | Check which split each `fit` uses |
| Impressive numbers without intervals | Add the interval and the baseline |
| Code written for older library versions | Check against Appendix B and the lock file |
| Quietly loosened checks | Look for changes to configs, skips and ignore comments in the diff |
| Extra abstractions | Name the current requirement that needs it, or remove it |

---

## 19. Decision log

Create each as `docs/adr/NNN-title.md` with context, decision, alternatives and consequences. A decision may be changed by a new ADR, never by editing silently.

| ADR | Decision | Main reason |
|---|---|---|
| 001 | Modular monolith | One maintainer; clear boundaries without network cost |
| 002 | Model bundle in open formats, no pickle | Safe loading, easy to inspect |
| 003 | Synthetic data for demo and CI | Runs without a download and shares no real rows |
| 004 | Feature registry that denies by default | Protected attributes cannot slip in |
| 005 | No automated declines | Oversight, law and unequal cost of errors |
| 006 | Platt calibration by default | Avoids plateaus that break counterfactuals |
| 007 | Equal opportunity as the primary fairness metric | Focus on creditworthy people being refused |
| 008 | No group-specific thresholds | Would need gender or age when deciding |
| 009 | LLM writes only one checked paragraph | Limits the damage of a wrong sentence |
| 010 | SQLite first | One writer; simple to run |
| 011 | pandas below version 3 | Evidently 0.7.23 does not import with pandas 3.1.2 |
| 012 | Streamlit for v1, behind the API | Fast to build and replaceable |
| 013 | Grid search for counterfactuals, DiCE as benchmark | Two actionable inputs; DiCE missed solutions in testing |
| 014 | Typer for the command line | Options come from checked type hints; nested commands are built in |
| 015 | argon2-cffi for access codes | Maintained, handles salt and format; needed for staff passwords too |
| 016 | PyJWT for sign-in tokens | One algorithm and one key; needs no other package |
| 017 | Default of Credit Card Clients instead of Home Credit | Its licence covers this project and publishing the results |
| 018 | A card customer asks for a credit limit | It is the only request that fits the data; the limit asked for is not a model input |
| 019 | Invented sample accounts supply the account history | Nobody types in six months of figures, and the service could not check them |

---

## 20. Risks and open questions

### 20.1 Risk register, starting point

| Risk | Likelihood | Impact | Response |
|---|---|---|---|
| Scope too large to finish | High | High | Milestones, show points, cutting order |
| Explanations are correct but misleading | Medium | High | Grouping, wording rules, usability test |
| Fairness results are poor | Medium | Medium | Publish them. An honest finding is a good result |
| The dataset does not fit an application for credit | High | High | State the limits (5.2); ask only for what the data describes (ADR-018) |
| Officers follow the model blindly | Medium | High | Preliminary view, override metrics |
| Good accuracy caused by leakage | Medium | High | Split rules, upper alarm for AUC |
| Denied features cost much accuracy | Medium | Low | That is a finding: the price of restraint |
| Libraries stop working together | Medium | Medium | Lock file, adapters, monthly update branch |
| Overclaiming compliance | Medium | High | Fixed wording, claim check in M9 |
| Law or guidance changes | Medium | Low | Dated mapping, recheck before release |
| The owner cannot explain part of the code | Medium | High | Definition of done; read every diff |

### 20.2 Open questions

Everything else in this document is decided. These need, or needed, an answer from outside it.

| # | Question | Needed by | Default until answered |
|---|---|---|---|
| Q1 | Do the rules of the dataset allow publishing results, or a model trained on it? | M2 | Answered on 27 December 2026. Home Credit: not clearly, so it was replaced. Default of Credit Card Clients: yes, with credit to the source (ADR-017) |
| Q2 | Which native speaker reviews the German text? | M7 | German is marked "draft" |
| Q3 | Where is the public demo hosted? | M8 | Local Docker plus a short video |
| Q4 | Which licence? | M0 | Answered: MIT for the code; the data is excluded |
| Q5 | Which LLM provider writes the explanation paragraph? | M7 | `TemplateWriter` only |
| Q6 | May this project use the Home Credit data at all? | Before the download | Answered on 27 December 2026: it is not used (ADR-017) |
| Q7 | What does somebody apply for, now that the data describes card customers? This settles the form, the role of `LIMIT_BAL` and what a counterfactual may change | Moving the code to the new columns | Answered on 30 December 2026: an existing card customer asks for a credit limit (ADR-018). The history comes from the account (ADR-019), and a counterfactual changes recent repayment behaviour, never the limit |

---

## Appendix A: Working rules

### Rules that must never be broken

1. Gender and age are for auditing only. Never import `data.audit_vault` from `features`, `modeling.train` or `api`.
2. A raw column missing from `configs/features.yaml`, or not marked allowed, is not used.
3. No decline becomes final without a human reviewer.
4. Decision and audit event are written in one transaction.
5. No pickle or joblib. Bundles are text and JSON with verified hashes.
6. The LLM gets only the payload in 10.2. It never writes numbers or legal text.
7. Fit on `train`, stop on `valid`, calibrate on `calib`, choose thresholds on `policy`. The test split stays closed until the release candidate.
8. Never commit or print secrets, raw rows or personal data. Print aggregates.
9. Tests never use the network or the real data.
10. Say "designed around the AI Act", never "compliant".

### Style

- Python 3.12, uv, typed code, ruff, mypy. pandas stays below 3.
- The simplest thing that meets the current milestone. No speculative abstractions.
- Tests first for policy, audit, letters and security.
- Interface text goes in `locales/`, in English and German.
- Conventional commits, one topic per branch.
- Report failures and weak results plainly. Never loosen a check to make it pass.

---

## Appendix B: Tested integration notes

Checked on 27 December 2026 with Python 3.12 on Linux, using small synthetic data. This shows that the parts work together, not how they perform on the real dataset.

| Combination | Result | Consequence |
|---|---|---|
| Evidently 0.7.23 with pandas 3.1.2 | Fails on import | Stay on pandas 2.3.3, which works |
| MLflow 3.19.0 with `./mlruns` | Refused: file storage is in maintenance mode | Use `sqlite:///mlflow.db` |
| LightGBM `pred_contrib` and SHAP TreeExplainer | Same values, with missing values and categories | Service can skip the `shap` package |
| DiCE 0.12 with missing values | Refused | Encode missing values as a sentinel for DiCE |
| DiCE 0.12 with LightGBM `category` columns | Fails | Convert to strings for DiCE, back before scoring |
| DiCE through the adapter below, genetic method | Runs, but solved 42 of 59 solvable cases and returned 5 invalid suggestions | Benchmark only; grid search in production (8.4) |
| DiCE when nothing is found | Raises `UserConfigValidationException` | Catch it |
| DiCE genetic method when no input leads to approval | Never ends: it draws random rows until enough are approved | Give it a time limit |
| DiCE random method | About 6.5 s per case in a separate small run | Do not use |
| Isotonic calibration | 3,978 distinct scores became 34 | Prefer Platt scaling |
| Pandera | Works through `import pandera.pandas as pa` | Use this import |
| scikit-learn 1.10 calibration of a fitted model | Works with `FrozenEstimator` | For LightGBM it fits the sigmoid on probabilities. The bundle fits it on the log-odds. Both give the same results to four decimals |

Adapter pattern. It rescales the probability so that the policy threshold sits at 0.5, which is where DiCE expects the boundary:

```python
class PolicyAdapter:
    """Shows DiCE plain columns; scores with the real model at the policy threshold."""

    classes_ = np.array([0, 1])

    def __init__(self, score, categories, numeric, missing=-1.0, threshold=0.15):
        self.score = score  # frame -> calibrated probability of default
        self.categories = categories  # column -> category index used in training
        self.numeric = numeric
        self.missing = missing  # must lie outside every valid range
        self.threshold = threshold

    def decode(self, frame):
        out = frame.copy()
        for col in self.numeric:
            values = pd.to_numeric(out[col])
            out[col] = values.where(values != self.missing)
        for col, cats in self.categories.items():
            out[col] = pd.Categorical(out[col], categories=cats)
        return out

    def predict_proba(self, frame):
        p = self.score(self.decode(frame))
        scaled = np.clip(p / (2 * self.threshold), 0, 1)
        return np.c_[1 - scaled, scaled]

    def predict(self, frame):
        return (self.predict_proba(frame)[:, 1] >= 0.5).astype(int)
```

For the benchmark on the real model, `score` must include the feature builder, so that derived features are recalculated. Pass it to `dice_ml.Model(model=adapter, backend="sklearn")`, and re-score every result.

---

## Appendix C: Glossary

| Term | Meaning |
|---|---|
| **ADR** | Architecture decision record: a short note on one decision and its reasons |
| **Bundle** | The folder with everything needed to run one approved model |
| **Calibration** | Making predicted probabilities match observed frequencies |
| **Counterfactual** | A small change to the input that would have changed the result |
| **Equal opportunity** | Here: people who repay have the same chance of approval in every group |
| **Lane** | The route a case takes: automatic approval, borderline, or proposed decline |
| **Log-odds** | The scale on which the model adds up its contributions |
| **Price of restraint** | Accuracy lost by refusing sensitive and unjustifiable features |
| **Proxy** | A feature that indirectly reveals a protected attribute |
| **Reason code** | A human-written explanation linked to a group of features |
| **Reject inference** | Estimating how refused applicants would have behaved |
| **Replay** | Recomputing an old decision to confirm the record |
| **SHAP** | A method that divides a prediction among its inputs |

---

## Appendix D: Sources

**Law**
- AI Act, consolidated text of 27 July 2026: https://eur-lex.europa.eu/eli/reg/2024/1689/2026-07-27/eng/pdf
- Regulation (EU) 2026/1744, which moved the dates: https://eur-lex.europa.eu/eli/reg/2026/1744/oj/eng/xhtml
- European Commission on the new dates: https://digital-strategy.ec.europa.eu/en/news/ai-omnibus-enters-force
- AI Act Article 4a: https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-4a
- AI Act Article 86: https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-86
- Consumer Credit Directive (EU) 2023/2225: https://eur-lex.europa.eu/eli/dir/2023/2225
- German implementation from 20 November 2026: https://www.osborneclarke.com/de/insights/die-neue-verbraucherkreditrichtlinie-ccd-ii-was-marktteilnehmer-jetzt-wissen-und-bis
- Court of Justice, C-203/22, press release: https://curia.europa.eu/jcms/upload/docs/application/pdf/2025-02/cp250022en.pdf
- Court of Justice, C-634/21 (SCHUFA), judgment of 7 December 2023: search the case number on https://curia.europa.eu

**Data**
- Default of Credit Card Clients: https://archive.ics.uci.edu/dataset/350/default+of+credit+card+clients

The wording on Article 18 of the Consumer Credit Directive relies on published reproductions and summaries, because the official page did not load while writing. Read the official text before quoting it.
