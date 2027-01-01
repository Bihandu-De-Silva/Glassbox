# Progress

**Milestone:** M7, Letters. Next: M7-01, complete letters from templates.

**Done in M6**

- The state machine: one table of steps in `policy/states.py`, the same table as a trigger in the database, and an audit event for each step. Of two people who decide at once, only one succeeds
- Staff accounts for officers, auditors and administrators: `POST /v1/auth/staff`, endpoints for the administrator, `glassbox staff`, and demo accounts that work in the demo only. One table says which roles may call which endpoint, and a test tries every role on every endpoint
- The review API: a queue that is sorted by age and never by risk, a view before the score for borderline cases, and a decision with a category and a written reason. The decision, the step of the case and the audit events are one transaction. When a colleague was faster, the answer shows what they decided
- Contesting a decline: `POST /v1/decisions/{id}/contest` and a form on "My decision", without having to give a reason. The case goes back to the queue, but not for the officer who declined it. The service and the database both refuse that officer. The applicant also reads which point the officer named as decisive
- The pages for officers at `/staff`, in English and German: sign-in, the queue with filters, and a case in the order facts, own view, what the model says, decision. Nothing is preselected, and approving takes as many steps as declining. A case that a colleague has decided shows who, when and why. What an applicant wrote is shown as plain text
- Replay: `POST /v1/audit/decisions/{id}/replay` and `glassbox replay <id>` compute a decision again with the model and the policy of then, and compare the stored inputs with the audit log. A test replays 100 decisions about invented customers, and all match. The timeline of a decision and the check of the audit log are endpoints for auditors
- The pages for auditors: find a decision, read what happened in order, compute it again, check the audit log, and see the active model with its performance, its fairness for each group and its limits. Nothing can be edited. Every chart has a sentence and a table, small groups are named as too small, and the page says that fairness was measured offline
- Figures about the human reviews: how often a proposal is overruled, how long a case takes, and how often the decision equals the first view. Auditors see them for all officers together, officers only their own. After 50 confirmations in a row, both are told, without blaming anybody, and the audit log records it
- The emergency stop: `glassbox ops pause-auto` sends every new application to a person, without a restart. A switch that cannot be read counts as on
- The proof from end to end: one test follows a case from the application to the replay, `uv run pytest -m oversight` collects the tests of the core claim, and the README shows the work of officers and auditors

**Done in M5**

- `glassbox data synth --bias-strength`, which plants a known disparity in invented customers without touching gender or age, and the test that the gate must pass
- Group metrics by gender, by age and by both together: five metrics with 95% intervals, the largest difference of each, and the ratio of approval rates. Groups with fewer than 200 people or 50 defaults are named and not measured. The results agree with Fairlearn
- The fairness gate: `glassbox model promote` compares the groups with the limits in `configs/fairness.yaml` and with the active model. A failure names the metric and the groups and leaves no bundle. A warning needs a written answer, which travels with the bundle
- The CI job `fairness-gate`: a fair model must pass, a model with planted bias must fail, and the published `docs/fairness.json` must match its model, its hash and the limits
- `glassbox model mitigate`, which compares five ways to treat groups more equally, and ADR-020, which keeps the model and the limits. No option that the service may use passes the gate
- The fairness report, `docs/fairness_report.md`, written by `glassbox model report` or `make audit MODEL=<folder>`. It opens with the main finding and shows every group, metric, limit and interval. The model card and the README repeat the result

**Done in M4**

- Reasons for a result: the contributions of the model, grouped, with sentences in English and German from `locales/reason_codes.yaml`
- A search for changes that would have led to automatic approval: a larger latest payment, fewer months behind, or both
- The weight of the latest repayment status: the model without it, and a mark for cases in which it supplies more than half of what raised the risk
- `glassbox model compare-dice`, which asks the search and the library DiCE about the same customers and writes `docs/dice_comparison.json`
- `GET /v1/decisions/{id}/explanation`: sentences and alternatives for the applicant once the decision is final, all details for the staff at any time. Each explanation is stored, recorded in the audit log and erased together with the application
- "My decision": the outcome first, then the reasons, then what would have changed it, in English and German. The page says it plainly when no change was found, when time ran out and when the reasons cannot be shown
- The explanation gate: `glassbox model promote` checks 500 explanations from all lanes and refuses a model when one of them is wrong. The counts are in the bundle and in the model card

**Done in M3**

- Fifteen features from all six months of an account. The service looks the history up in `configs/sample_accounts.yaml` and stores it with the application (ADR-019)
- Metrics with 95% bootstrap intervals, a paired comparison of two models, and `glassbox model baselines`, which measures a constant prediction and a logistic regression and logs both to MLflow
- `glassbox model train`, or `make train`: LightGBM with a direction for each feature, tuned with 50 random combinations on `valid`, calibrated on `calib`, measured on `policy` beside both baselines, logged and written as a bundle. `--source synthetic` does it with invented customers
- A comparison of four calibration methods, and `glassbox model report`, which copies the metrics of a bundle to `docs/model_metrics.json` and draws `docs/reliability.svg`
- Thresholds derived from the assumptions in `configs/policy.yaml` and the scores of the `policy` split, the share and default rate of each lane, and a table for other margins and losses
- Flags for applications that are unlike the training data or lack too much of it. They go to a person at any probability
- `glassbox model benchmark`, which measures the price of restraint and writes `docs/price_of_restraint.json`
- `glassbox model promote`, which checks the gates, repeats 100 decisions with the finished bundle, asks for a reason and writes the bundle. Training alone only leaves a candidate in `runs/`
- The model card, `docs/model_card.md`. `glassbox model report` writes its tables from the metrics of the bundle, and a test compares them

**Done in M2**

- `glassbox data prepare`, which checks the raw file against a schema for all 25 columns and records its SHA-256 in `lineage.json`
- Cleaning, which counts each quirk of spec section 5.3, marks rows that repeat another one and writes `data/interim/customers.parquet`
- The vault: `data/vault/` holds gender and age, and `glassbox.data.audit_vault` is the only code that opens it. Each opening needs a reason and is logged with the date, the commit and the number of rows
- The five splits in `data/splits/`, as lists of IDs with their hashes. Opening `test` needs a reason and is logged
- A status and a reason for each of the 25 raw columns in `configs/features.yaml`
- Eight features from the latest three months, limits for extreme values that come from the training rows and travel with the bundle, and a second schema for the built features
- `make data`, or `uv run glassbox data prepare` without `make`, which runs all of this. `make data SOURCE=synthetic` does it with invented customers, and the tests do the same in CI
- The data card, `docs/data_card.md`, and `notebooks/explore_data.ipynb`, which shows aggregates of the training split only

**Done in M1**

- Domain types. A decision that is declined without a reviewer, or approved automatically despite a flag, cannot be built
- Policy settings from `configs/policy.yaml`, and service settings from `configs/service.yaml` and the environment. Mistakes are reported with the file and the key
- Feature registry in `configs/features.yaml`, at first with five features, and the one feature builder for training and the service
- `glassbox data synth`, which writes invented card customers in the format of the real file
- `glassbox model train`, which trains a small calibrated LightGBM model and writes it as a bundle, and a loader that checks the file list and every hash before LightGBM opens the model
- `glassbox.policy.decide`, which turns a probability and its flags into a lane. It can approve or propose a decline, never decline
- The SQLite database, built by the first Alembic migration: `applications`, `decisions` and `audit_events`. It refuses a decline without a reviewer and any change to an audit event, also through direct SQL
- Repository functions for decisions and applications, which leave the commit to the caller
- The audit chain: `append` and `verify` in `glassbox.audit`, the table behind them in `glassbox.store.SqlAuditLog`, and `glassbox audit verify` and `glassbox audit anchor`
- The service, which refuses to start without an intact bundle, and `POST /v1/applications`. The decision, the application and the audit event are written together or not at all
- Applicant sign-in with reference and access code, `GET /v1/applications/{reference}` for that applicant only, and the health checks `/healthz` and `/readyz`
- The first page, in English and German: an applicant applies, keeps the reference and the access code, and sees the status
- `make demo`, or `uv run glassbox demo` without `make`: one command from a fresh clone to a decision in the browser. A test follows applications through its real processes to the audit log, and runs it twice
- `docs/openapi.json`, written by `glassbox openapi` and compared with the code in the tests

**Done in M0**

- Python 3.12 project with dependency groups and a lock file
- One package per module, with the import rules of spec section 4.3 enforced and tested
- Ruff, mypy, pytest, import-linter, gitleaks and pip-audit behind `make check`
- Git hooks that block data files and secrets
- CI workflow with the `lint`, `test` and `security` jobs, green on GitHub
- ADR template and ADRs 001 to 013

**Decisions since the last update**

- A role that may not use an endpoint now gets 403 instead of 401. Until M6 no such role could sign in.
- An administrator could create an officer account and use it. The audit log records who created which account. Single sign-on would keep the two apart in a real deployment.
- The states and the reviewer rule are in the database since M1, so there was nothing to migrate. New is the trigger that refuses a step the state machine does not know.
- The reviewer of a case stays the person who made the first decision, also after somebody else looks at a contested one. The second person will have a place of their own.
- **The real model does not pass the fairness gate.** Of the customers of `policy` who repaid, it would approve 66.5% of the men under 30 and 74.5% of the women from 30 to 44. This gap of 8.0 points (1.2 to 15.3) is above the limit of 5, and `valid` and `calib` show about the same. Its calibration also misses the limit for three groups. Gender alone (2.3 points) and age alone (4.7) stay below. The limits were not changed, so the model stays a candidate.
- **No usable way to reduce unfairness passes the gate (ADR-020).** The best of them, an exponentiated gradient, lowers the gap from 8.0 to 6.8 points, which could be chance. Removing the strongest proxies makes it larger. Thresholds per group reach 4.0 points, but need gender and age at every decision.
- The options of the study are recorded in MLflow with the role `mitigation`, which the promotion refuses. The study returns numbers and never a model.
- The published report lives in `docs/fairness.json`, beside the other published results. It says that the model was refused, and the CI job is green all the same: the job is about the gate and the honesty of the report. A report that calls such a model promoted turns it red.
- `glassbox model report runs/<run id>` publishes the results of a refused model, as `bundles/<name>` does for a promoted one.
- Each check is written in `fairness.json` with its limit and its groups. A refused candidate gets `rejected.json`, because an unfavourable result is a result too.
- The demo trains on 6,000 of 60,000 invented customers. The others are for calibration and for comparing the groups: with 5,000 in total, no comparison was possible. The first start takes about 20 seconds longer.
- A second model needs the first one for the regression check. With several bundles in the folder, `--active` names the one in use.
- Bundles from before this change have no `fairness.json`. The service and the promotion refuse them, so delete them, and `data/demo/` as well.
- **All 500 checked cases pass.** Among them, an alternative exists for 63% of the borderline cases and for 19% of the proposed declines.
- The checks work the results out in another way than the code they check: they write each alternative into the raw columns by hand, and try the whole grid where the search found nothing.
- The sample takes a third from each lane, so its shares say something about each lane and nothing about all applicants.
- The demo checks 30 explanations and the tests fewer, because 500 take about a minute. The number is part of the gate and of the bundle.
- The tab "See the status" is now "My decision". It still asks for the reference and the access code each time, and keeps no token.
- The page fetches the reasons in both languages at once, so that a switch needs no second sign-in.
- After an approval the page shows no reasons, and while a person is looking it shows none either.
- **Nobody can reach "Not approved" in the demo yet,** because only an officer can decline, and the officer's pages arrive in M6. Until then the tests set the state in the database.
- **Explaining never touches the decision.** The decision is stored first. The explanation follows in a transaction of its own, and a failure leaves the decision as it is. The first measurement: an application with its explanation takes about 0.2 seconds at the 95th percentile on a development machine, below the target of 0.5.
- An applicant who asks too early gets 409, which says that a person is still looking. A contested case counts as open again.
- The answer says what became of the search, so the page can tell "no change would have been enough" from "this could not be computed".
- No reasons are shown after an approval, also when a person approved against the proposal. The staff still sees them.
- Tokens carry a role. Officers and auditors can read explanations, admins cannot. Until M6-02 nothing issues a staff token, so only the tests have one.
- **For M6:** the reasons explain the model and not the officer. When a person declines for another reason, the page must say that too, so M6-04 has to store it.
- **The grid search stays, now confirmed on the real model (ADR-013).** It solved all 16 solvable cases of 60, DiCE 8. DiCE never ends when nothing leads to approval, so our comparison stops it after 10 seconds.
- **The latest repayment status matters more than any denied column.** Without `PAY_0` the model loses 0.024 ROC-AUC (0.014 to 0.034). In 10% of the proposed declines it supplies more than half of what raised the risk. These cases will carry a mark for staff only.
- The mark counts the feature `months_late` alone. Two more features contain the latest status together with five earlier ones, so the mark appears slightly too rarely, and never without reason.
- The model without `PAY_0` is trained by `glassbox model benchmark`, beside the others that are only measured.
- **Most proposed declines have no alternative.** On a first sample of 100 proposed declines from `policy`, a change in the latest month would have been enough for 20. The five months before count as well, and nobody can change those any more. "None found" is therefore the usual answer, and the page must say it plainly. M4-07 measures this on more cases.
- A larger latest payment also lowers the latest bill by the same amount, because money that is paid is no longer owed. The largest one tried is the bill before, or what is still owed if that is less.
- Both values that an alternative may change belong to the latest month. Nothing earlier, no limit and no bill as such can change.
- A request that is itself flagged, such as one for a much higher limit, has no alternative. A person looks at it whatever the payments are. Asking for less is not suggested, because the data does not support it (ADR-018).
- One search takes about 0.04 seconds. After 3 seconds it stops, and "none found in time" is kept apart from "none found".
- **A reason states a fact only when the fact is true.** The specification had one sentence per reason, such as "A large part of the credit limit is already in use". On the `policy` split, 205 of the 461 proposed declines with this reason use less than 30% of their limit, many of them nothing at all: the model compares each case with the average customer. Each reason now has a specific sentence and a general one, and the code checks which is true.
- "Large part" means at least half of the limit, and "small compared with the amounts billed" means less than half of the last two bills. Both are choices of this project. The owner should confirm them.
- There are three groups of features, so there can never be more than three reasons at present. The limit of four stays for later groups.
- The service calls LightGBM's contribution prediction from now on, which the open advisory CVE-2026-92786 is about. It needs a crafted model file. The loader refuses every file whose hash does not match, and the service accepts promoted bundles only.
- The model card shows results on `policy`. The `test` split stays closed until the release candidate, and the card says so.
- `docs/model_metrics.json`, `docs/price_of_restraint.json` and `docs/reliability.svg` are committed. They hold aggregates only, as the licence of the data allows. After a change that affects the model, run `train`, `promote`, `benchmark` and `report` again. The report refuses numbers of two different models.
- **The calibration gate allows for chance.** It passes at an error of at most 0.01, or when a perfectly calibrated model would show the same error in 5% of samples as large. With 3,000 rows that is 0.024. The owner decided this on 30 December 2026. In a small sample the gate therefore stops only gross errors.
- A bundle trained on invented customers stays that way for good. The service refuses such a bundle unless `GLASSBOX_ENV=demo`, and it refuses a candidate always.
- The bundle gets its name only when it is complete. The service ignores what an interruption leaves behind.
- `runs/<run id>/` holds the candidate and the 100 decisions for the replay, which are named by the ID of a customer. Git ignores the folder, and it stays on the machine that holds the data.
- A benchmark or a baseline is refused by its role in MLflow, and has no folder in `runs/` either.
- Building the features of one customer takes about 17 ms instead of 23, because each raw column is converted once.
- **The price of restraint is 0.011 ROC-AUC (0.002 to 0.020).** That is what a LightGBM with every column and no fixed directions gains on `policy`, with the same rows and the same search. Its profit is 0.0013 higher, with an interval from 0.0014 lower to 0.0038 higher, so a gain in profit is not shown.
- The number does not say what gender or age alone are worth. The unrestricted model also sees marital status, education, the present limit and every raw amount, and follows no directions.
- **The directions cost little.** The same features without any fixed direction gain 0.002 ROC-AUC (0.003 lower to 0.009 higher). With a free direction for the three features of limit use alone, the gain is also 0.002 (0.002 lower to 0.007 higher). `limit_use` therefore keeps its direction, although customers who use the least of their limit default more often than the next fifth.
- The benchmark code returns numbers and never a model. A bundle is refused when its model has other features than the registry allows. The import rules keep the benchmark away from the service and from training.
- Each run of the benchmark opens the vault, which its log records. Rows of the `test` split are not among them.
- A case is unusual when one of its features lies beyond what about one in a thousand training customers had in that direction. This flags 0.8% of the `policy` split and sends 8 more of its 3,000 cases to a person. It looks at one feature at a time, so it does not notice a strange combination of ordinary values.
- At least ten customers lie at or beyond every limit in `reference_stats.json`, and a group with fewer than ten is left out. Nobody can be recognised in the file.
- A case lacks too much when more than a quarter of its features are missing. An account without a bill lacks 3 of 15, which is normal. The real file has no missing value, so this flag never fired on it.
- The flags use the features before extreme values are cut. Afterwards nothing would be unusual.
- **More than four in ten cases need a person.** The thresholds are now 0.166 and 0.198 around the break-even of 0.182. On `policy`, 57% of cases are approved automatically and 10% of these default. Another 10% are borderline, and 33% are proposed for decline, of whom 43% default. The 10% review capacity covers only the band in the middle: a person has to look at the proposed declines as well.
- The result depends strongly on the assumed margin and loss. With a margin of 5% instead of 10%, 19% of cases are approved automatically. With a loss of 30% instead of 45%, 68% are.
- `configs/policy.yaml` now holds assumptions only. Training derives the thresholds and writes both into the bundle, so a change there takes effect with the next bundle. The version of a policy is a hash of its content and changes with every threshold.
- The band is as wide below break-even as above it, and its thresholds have four decimals.
- The lanes are counted on the split that the thresholds were chosen on. That is fair for the share per lane, and slightly optimistic for the default rates. The `test` split will show the difference.
- **The calibration error is 0.016 and misses the target of 0.01.** A perfectly calibrated model would exceed 0.024 in 5% of samples of 3,000 rows, so this error can be chance alone. ADR-006 is confirmed: the sigmoid keeps 2,627 distinct scores, isotonic calibration 51, and neither is clearly better calibrated.
- The sigmoid on log-odds and the one that scikit-learn fits on probabilities give the same results to four decimals. The bundle keeps the log-odds, because a perfect model then needs no correction.
- **LightGBM beats the logistic regression in ranking, but not in profit.** On `policy` of the real data its ROC-AUC is 0.767 (0.745 to 0.786), which is 0.011 more (0.002 to 0.020). That is just above the 0.01 of spec section 6.1. Its log loss is lower by 0.012. Its profit at break-even is lower by 0.0014 (0.0034 lower to 0.0005 higher), so the profit target of section 6.3 is missed, or at least not shown. The model card says so.
- LightGBM stays the candidate because it also brings the directions and handles missing values. The simpler model is a fair alternative, and the owner may prefer it.
- Tuning keeps the combination with the lowest log loss, not the highest ROC-AUC, because the policy acts on probabilities.
- LightGBM runs on one thread, so that the same seed gives the same model. All 50 combinations take about 15 seconds.
- The bundle holds only the trees up to the best round.
- `src/glassbox/pipeline.py` joins the offline steps for the command line and the demo. It lies beside the packages, like `demo.py`, because the packages may not import each other.
- The demo runs the same steps as real data: check, clean, split, tune, calibrate, measure.
- **Review of the logistic regression, before any work on LightGBM.** On the 3,000 rows of the real `policy` split it reaches a ROC-AUC of 0.757 (0.734 to 0.777) and a PR-AUC of 0.520 (0.482 to 0.564) next to a base rate of 22.1%. Months behind now and the number of months with a delay weigh the most. Approving everybody below break-even would approve 65%, of whom 11.4% default. A few small coefficients have the "wrong" sign, such as a higher share paid, because the features overlap. LightGBM must beat 0.757 by at least 0.01 to justify itself, and its constraints prevent wrong signs.
- Results are measured on `policy`. It is the only split besides `test` that nothing is fitted or tuned on. Thresholds are chosen on it later, so profit is measured at break-even, which does not depend on data.
- Equal scores always share a bin of the calibration error. Otherwise a constant prediction would show an error that depends on the order of the rows.
- The interval of the calibration error can lie above its value, because resampling adds noise to it.
- MLflow stores its data in `mlflow.db`, which Git ignores, and its usage reports are switched off.
- An applicant chooses an invented account and types in only the limit asked for. An account that the model was not checked for is refused with 422, and the page asks for another one.
- `GET /v1/sample-accounts` is public because nobody behind these accounts exists. It must go before a real account is used.
- An account without a bill has no share that was paid. That is a missing value and not 0, so it never looks like somebody who paid nothing.
- In the synthetic data, each month with a delay now raises the risk a little, so that the six months matter there too.
- The project uses Default of Credit Card Clients from UCI instead of Home Credit (ADR-017). Its licence, CC BY 4.0, allows publishing results and a model with credit to the source. The Home Credit data was never downloaded.
- `configs/data.yaml` holds the hash of the file of 27 December 2026. A file with another hash is refused, because every later result would change with it.
- Real and synthetic data go through the same code into separate folders, `data/` and `data/synthetic/`.
- An error names the column, the rule and the number of rows. A column that is not known is named by its position only, because in a file without a header the first row takes the place of the names.
- The schema accepts the codes that the source does not explain, and counts each one.
- Cleaning changes no value, because no quirk is certainly an error. It adds the column `SAME_AS`, the lowest ID among rows that are equal in everything else.
- Marital status and education stay in the working data, because the benchmark of the price of restraint needs them in M3. The builder refuses them.
- Existing splits are never replaced. The same data and settings leave them alone, and anything else stops before a file is written.
- Each split has the same share of defaults, up to the rounding of a few rows. The 35 rows that repeat another one stay in the split of that row.
- Of the 25 columns, 19 are allowed, gender and age are audit only, and four are denied: the ID, education, marital status and the outcome. No ADR argues for education, so it stays out. The list needs the owner's approval.
- Winsorising cuts four ratios at the 0.5% and 99.5% quantiles of the rows that fit the model. The limits are in `limits.json` in the bundle. Bundles without that file no longer load.
- The ranges of the registry are checked before winsorising: training stops, and the service answers 422. Afterwards nothing could be out of range any more.
- `CreditModel.score` takes raw rows and applies the limits itself, so that no caller can forget them.
- The notebook reads the training split only, leaves out small groups and is stored without outputs. A test runs it on synthetic data. Jupyter is not a dependency: `uv run --with jupyterlab` brings it for one run.
- On 30 December 2026 `glassbox data prepare` passed on the real file. Its counts match spec section 5.3, each split has 22.1% defaults, and all eight features are within their ranges.
- **For M3:** customers who use the least of their limit default more often than the next fifth, 21.8% against 15.0% of the training split. `limit_use` may only raise the risk (`monotone: 1`), so the model cannot follow this. `limit_use_before` behaves the same way. M3-05 measured what this costs.
- `glassbox.validation` is a file beside the packages, because `data` and `features` both need it and may not import each other.
- An existing card customer asks for a credit limit (ADR-018, which answers Q7). The model scores how the account was used, and the limit asked for is not an input. The policy sends a request of more than 50% above the present limit to a person.
- Every field of an application is required. LightGBM reads a missing value as 0 when no training row lacked one, so a missing delay would count as no delay.
- The codes -2 and 0 of the repayment status count as "no delay". The source does not explain them, and the raw column keeps them apart.
- Paying more than the bill counts as paying all of it. Without a bill, the share that was paid is missing.
- An application stored before the change has other fields. Migration 0003 stops when it finds one. Delete `data/demo/` once after updating.
- `Counterfactual` can hold a larger payment or a shorter delay in place of amount and term. The reason codes are the three of spec section 8.2.
- The file is UCI's CSV export. It was compared with the original Excel workbook, and all values are equal, so no Excel reader is needed.
- The counts in spec sections 5.2 and 5.3 come from the whole file, before any split. One quick model, scored on a random fifth of the rows and trained on the rest without gender, age, marital status and education, reached a ROC-AUC of about 0.78. It only checked that the targets in section 6.3 are plausible. Nothing was tuned on it.
- The demo keeps its key, model and database in `data/demo/` and passes them to its processes as variables, which win over `.env`. It never reads or changes what a developer uses.
- Later starts use the same model. A change in `configs/` or in the training code reaches the demo only after `data/demo/` is deleted. A damaged bundle stops the demo and is not replaced silently.
- The key of the demo is created once and never printed. If it is lost while the database is still there, the demo stops, because a new key would make the audit log look forged.
- The model is moved into place only when it is complete, so an interrupted first start can be repeated.
- If port 8000 or 8501 is taken, the demo uses a free one and prints the address.
- The page sends what it cannot read as a number unchanged, and the service refuses it. The service is therefore the only place that checks an application, and the page translates its codes.
- 12.000 is twelve thousand in German and twelve in English. The page reads numbers in the language it shows and accepts at most two decimals, so it asks again instead of guessing. Switching the language rewrites the numbers.
- When an answer gets lost, the page says that it does not know whether the application was saved, and offers to send the same one again with the same key. It says "not saved" only when the request never left or the service reported it.
- The page forgets the answers when the application is stored, and the access code when the applicant confirms having kept it. Reloading the page forgets both at once.
- `httpx2`, `pydantic`, `pydantic-settings` and `pyyaml` are now in the `ui` group too, with the versions of the other groups.
- Streamlit listens on this machine only, sends no usage statistics and shows visitors no error details. This is set in `.streamlit/config.toml`.
- The German text is a draft until a native speaker has reviewed it.
- Gaps in accessibility are listed in `docs/accessibility.md`.
- PyJWT signs the tokens (ADR-016). They last 15 minutes, which the spec left open as "short-lived". The signing key is derived from the audit key, so there is no new secret to set.
- A contested case shows as `in_review` again, because a second person is looking at it. The spec did not say which public status it has.
- A missing, expired or changed token gives 401, and a valid one for another application gives 404. An unknown reference and a wrong code give the same text, and the check takes as long for both.
- A sign-in stays possible while the application is stored. After it is erased, only a token that was issued before still shows the status, for at most 15 minutes.
- `/readyz` asks the database for every table and column that the code knows, so it also notices a migration that has not run. The bundle needs no check there, because the service does not start without an intact one.
- FastAPI added an error format to `docs/openapi.json` that the service never sends. It is taken out.
- A test calls every endpoint with a reference in its path with the token of somebody else. A new endpoint is included without changing the test.
- A repeated request gets the same access code although only its hash is stored: the code is computed from the audit key, the idempotency key and the reference. Spec section 11.2 has the details. Changing the audit key breaks this for older requests.
- The idempotency key must be a random UUID, because it leads to the access code. The database stores only its hash.
- Two requests with the same key count as equal when they mean the same, so 12000 and 12000.0 do not conflict.
- A repeated request gets the status of the first answer. The answer to a submission can only be `approved` or `in_review`. The status endpoint has the third one, `not_approved`.
- The service starts only when it is clear which bundle to use. With several in the folder, `GLASSBOX_BUNDLE_ID` must name one, so that training another model never changes the decisions by itself.
- The transaction that records a decision starts with a write. Simultaneous requests then wait for each other for up to five seconds, and SQLite has no reason to refuse one halfway. The search for an earlier request runs in a transaction of its own.
- Ranges belong to features, and most features are ratios. A ratio out of range names every field it was computed from.
- Numbers must be sent as numbers. `true` and `"12000"` were accepted before, and `true` counted as 1.
- Error texts of the API are in English. The interface translates by `code`.
- Migration 0002 stops if `applications` already has rows. No service has written any so far.
- There is no rate limit yet (M8), so the service must not be reachable from outside.
- `httpx2` is new in the `dev` group. The test client of FastAPI needs it, and warns about the older `httpx`.
- `glassbox audit verify` takes an optional `--anchor`. A chain whose newest entries were removed is still a valid, shorter chain, so only an anchor stored elsewhere reveals that. The same goes for a chain rebuilt with the key.
- `glassbox audit anchor` checks the chain first and refuses to anchor a broken one.
- The canonical form is JSON with sorted keys, ASCII only, and times in UTC with microseconds. A whole number is written without a decimal point, so that a payload read back from JSON keeps its hash. Changing the form breaks every existing chain, so a test holds it fixed.
- An entry also counts as changed when a value has the same meaning in another spelling, such as a decision ID in capitals. A search for the decision would no longer find it.
- `append` takes SQLite's write lock before it reads the last entry, so simultaneous writers wait for each other. A transaction that has read something before its first write can still be refused with "database is locked", and must then start over.
- `audit` defines what it needs from a log and `store` provides it, because neither may import the other. `AuditEvent` is a domain type for the same reason.
- There is one audit key and no way to change it yet: entries written with an older key fail the check.
- The two property tests of the feature builder have no deadline any more. One example builds up to 12 tables, about 50 ms on a free machine, and passed Hypothesis's 200 ms on a busy one. The builder itself takes about 4 ms.
- `applications` points at `decisions` and not the other way round. An application can be erased without touching its decision or its audit events, and none can be stored without a decision. The decision is therefore written first.
- The submitted fields are stored as one JSON value, so that a new field in M2 or M3 needs no migration.
- The database holds every oversight rule of the `Decision` type, not only the one about declines: approving outside the automatic lane needs a reviewer, and a flagged case cannot be in that lane. A test compares database and type for every combination.
- `INSERT OR REPLACE` would remove an audit event without calling the delete trigger, so a third trigger refuses it.
- The triggers are written for SQLite, and the migration stops on any other database instead of leaving them out. Moving to PostgreSQL needs its version of them.
- The triggers stop mistakes. Somebody with the file can remove them, which the audit chain is there to reveal.
- SQLite runs with real transactions for schema changes, so a failed migration leaves nothing behind.
- `alembic upgrade head` reads the service settings, so it needs `GLASSBOX_AUDIT_KEY` although it does not use it.
- A flagged case at or above `t_high` stays in `DECLINE_PROPOSED`, because spec section 7.1 did not say which lane wins. A person decides in both.
- `decide` takes the policy settings as an argument instead of reading a file, so that replay can pass the policy a decision was made with.
- A threshold may now be equal to break-even. It was rejected before.
- The manifest carries a hash of its own content, because no other file can vouch for it. Every byte of a bundle is therefore checked. Anybody who can write to the folder can still build a consistent bundle.
- The loader refuses any extra file, also harmless ones that an operating system adds.
- A bundle folder is named after the day and the commit, and is never replaced. To promote again on the same day and commit, use another `--out` or delete the folder. The manifest says when there were uncommitted changes.
- Ruff refuses pickle and joblib in the code.
- Typer is the command-line library (ADR-014).
- The synthetic file has the 25 columns, the names and the quirks of the real one, so the same code reads both.
- Every number in the generator is an assumption. The base rate is about 22%. Gender, age, education and marital status have no effect on any other column, so the fairness gate gets a clean starting point for M5.
- The same seed gives the same file with the locked library versions. Line endings are fixed, so that Windows does not change it.
- The label "synthetic" is in the command output and the folder name, not inside the file, because an extra column or comment line would break the schema.
- `GLASSBOX_ENV` is `production` or `demo`, and `production` when it is not set, so that nothing runs in demo mode by accident.
- The feature builder refuses a raw table that still contains audit-only or unlisted columns. The caller selects `allowed_columns` first.
- A ratio with a limit or a bill of zero is missing. A whole column that is absent is an error, not a missing value.
- The feature ranges are generous assumptions until M2 checks them on the real data.
- `pandas-stubs` is new in the `dev` group, because pandas has no types of its own.
- The environment cannot override the policy file, because every decision records its version.
- PyYAML is now a direct dependency. It was already installed through other packages. Its type stubs are new in the `dev` group.
- `domain` and `config` may be imported by every module except `ui`, and `domain` by `config`. The table in spec section 4.3 leaves them out for `modeling`, `explain`, `fairness` and `monitoring`, which need the shared types.
- The `docker` CI job arrives with M8, so that no job passes without checking anything.
- argon2-cffi hashes the access codes (ADR-015). The rate-limiter library is chosen when first needed.
- The LLM provider for letters is open until M7 (spec question Q5).

**Known problems**

- The data has no income or employment, and higher credit limits go with fewer defaults, so neither can be part of a suggestion to an applicant. M4-02 needs a new text for this.
- LightGBM 4.7.0 has an advisory without a fixed release, CVE-2026-92786: a crafted text model can corrupt memory during contribution prediction. The loader checks the bundle hashes before LightGBM opens the file. No model from elsewhere may be loaded.
- Pillow 13.0.0, a dependency of Streamlit and Matplotlib, has CVE-2026-137940, also without a fix. It affects ImageMath, which this project does not use.
- Both are listed in the `Makefile` as reviewed exceptions. Any other advisory fails `make security`.
