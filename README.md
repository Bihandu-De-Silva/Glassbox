# Glassbox Credit

[![CI](https://github.com/Bihandu-De-Silva/Glassbox/actions/workflows/ci.yml/badge.svg)](https://github.com/Bihandu-De-Silva/Glassbox/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**A consumer credit-decision system in which every decision can be explained, challenged, audited and reproduced.**

Glassbox Credit estimates the probability that a card customer who asks for a new limit will default, turns it into a recommendation through an explicit policy, sends uncertain and negative cases to a person, and explains the outcome in English or German. It is designed around the EU AI Act's requirements for high-risk systems.

> **Status: data, model, explanations and the fairness audit built (milestones M1 to M5).** One command starts a thin version of the whole system on synthetic data: apply in the browser, get a decision, and have it recorded in the audit log. A model trained on real data is measured in the [model card](docs/model_card.md). **It does not pass its own fairness gate, so it is not promoted,** and the demo uses a model of invented customers. There is no review by an officer yet. [What exists today](#what-exists-today) separates what is built from what is planned.

## The problem

A credit model that only outputs a score leaves four people without an answer:

| Who | The question a score cannot answer |
|---|---|
| **Applicant** | Why was I declined, and what would change it? |
| **Credit officer** | When should I disagree with the model? |
| **Auditor** | How was this decision made, months ago? |
| **Lender** | Does the model treat groups fairly? |

The product is the set of answers to those four questions. The model is one component of it.

## What makes it different

These are the design commitments. Each links to the reasoning behind it.

- **No automated declines.** The system may approve by itself, but it may only *propose* a decline. A person decides, and the database enforces that as well as the code. ([ADR-005](docs/adr/005-no-automated-declines.md))
- **The price of restraint.** Gender, age, marital status and education are not model inputs. A model that uses every column and follows no rules gains 0.011 ROC-AUC (0.002 to 0.020). ([ADR-004](docs/adr/004-deny-by-default-feature-registry.md))
- **Counterfactuals that respect policy.** Suggestions aim at the real approval threshold, change only what an applicant can change, and are re-scored before anyone sees them. ([ADR-013](docs/adr/013-grid-search-for-counterfactuals.md))
- **A fairness gate that is itself tested.** CI trains a model with planted bias, and the gate must reject it. ([ADR-007](docs/adr/007-equal-opportunity-as-primary-metric.md))
- **Letters that cannot invent facts.** A language model may phrase one checked paragraph. Numbers, legal text and reasons come from code or from a person. ([ADR-009](docs/adr/009-llm-writes-one-checked-paragraph.md))

## What the fairness audit found

The model trained on real data would approve 66.5% of the men under 30 who repaid, but 74.5% of the women 30 to 44. This gap of 8 points is larger than the 5 that were allowed before the result was known, so the gate refuses the model. For gender alone the gap is 2.3 points, and for age alone 4.7. Five ways to reduce it were compared, and none that may be used is enough ([ADR-020](docs/adr/020-keep-the-model-and-the-limits.md)). The [fairness report](docs/fairness_report.md) shows every group and every metric, with intervals.

## How it will work

The design is a modular monolith with two planes. An offline pipeline turns raw data into a validated, promoted *model bundle*. An online service loads the bundle and handles decisions, reviews and letters. Nothing else crosses between them.

```mermaid
flowchart TB
  subgraph offline[Offline: command line]
    raw[(Raw data)] --> prep[Validate, clean, split]
    prep --> train[Train and calibrate]
    prep --> vault[(Audit attributes)]
    train --> eval[Evaluate]
    vault --> eval
    eval --> gate{Promotion gate}
  end
  gate -->|fail| stop[Rejected with report]
  gate -->|pass| bundle[[Model bundle]]
  subgraph online[Online: FastAPI]
    bundle --> score[Score]
    score --> policy{Policy}
    policy -->|low risk| approved[Approved]
    policy -->|borderline or high risk| person[Human review]
    person --> letter[Explanation and letter]
    letter -.->|applicant contests| second[Second officer]
  end
  policy --> log[(Tamper-evident audit log)]
  person --> log
  second --> log
```

When something fails, it fails **towards a person, never towards an automatic outcome**. The full design, including the request flow and failure table, is in [section 4 of the specification](docs/PROJECT_SPEC.md#4-system-architecture).

## What exists today

| Area | State |
|---|---|
| Specification and 20 architecture decision records | ✅ Written |
| Locked Python 3.12 environment, split into dependency groups | ✅ Works |
| Module boundaries, enforced by import-linter and tested with planted violations | ✅ Works |
| Linting, type checks, tests, secret and dependency scans in one command | ✅ Works |
| Git hooks that block data files and secrets | ✅ Works |
| Domain types that refuse a decline without a reviewer, and typed settings | ✅ Works |
| Feature registry that denies by default, and one builder for training and service | ✅ Works, with 15 features from six months |
| Synthetic card customers from the command line | ✅ Works |
| `make data`: check, clean, put gender and age aside, and split | ✅ Works on the real file |
| Calibrated model on real data, with a [model card](docs/model_card.md) and the price of restraint | ✅ Works; one target is missed, and the card says which |
| `glassbox model promote`, which checks the gates and writes the only bundles the service accepts | ✅ Works |
| Policy that can approve or propose a decline, but never decline | ✅ Works, with thresholds derived from stated assumptions |
| Database that refuses a decline without a reviewer and a change to an audit event | ✅ Works |
| Audit chain that names the first entry somebody changed, removed, inserted or reordered | ✅ Works |
| `POST /v1/applications`, which scores, decides and records in one transaction | ✅ Works, without rate limits |
| Applicant sign-in, and a status that only this applicant can open | ✅ Works |
| Page in English and German where an applicant applies and sees the decision, its reasons and what would have changed it | ✅ Works |
| `make demo`, which starts all of this with one command and synthetic data | ✅ Works |
| Reasons and alternatives, checked on 500 real cases before a model may run | ✅ Works; the German sentences need a native speaker |
| Fairness gate, tested in CI with a model of planted bias, and a [fairness report](docs/fairness_report.md) | ✅ Works; it refuses the model trained on real data |
| Staff accounts with roles, and one table that says who may call which endpoint | ✅ Works; no limit on sign-in attempts yet |
| The review API: queue, a view before the score, a decision with a reason | ✅ Works |
| Contesting a decline, with a second officer | ✅ Works |
| Pages for officers: queue, case, decision, in English and German | ✅ Works; German is a draft |
| Replaying a decision with the model of then, through the API or `glassbox replay` | ✅ Works |
| Pages for auditors: timeline, replay, audit log, active model | ✅ Works; German is a draft |
| Figures that show whether people really decide, and a note after 50 confirmations in a row | ✅ Works |
| Emergency stop: one command sends every new application to a person | ✅ Works |
| Letters | ⏳ Planned |

In `src/glassbox/`, `domain`, `config`, `features`, `data`, `modeling`, `explain`, `fairness`, `policy`, `audit`, `store`, `api`, `ui` and the files beside them contain code. The other packages contain only their descriptions for now.

### Roadmap

Work goes one milestone at a time, starting with a thin version of the whole system that is then deepened.

| Milestone | Outcome | State |
|---|---|---|
| **M0** Foundation | Professional repository with automated checks | ✅ Built |
| **M1** Walking skeleton | Apply, score, decide and record, on synthetic data | ✅ Built |
| **M2** Data | Real data validated, split and documented | ✅ Built |
| **M3** Model | Calibrated model, bundle and model card | ✅ Built |
| **M4** Explanations | Reason codes and counterfactuals | ✅ Built |
| **M5** Fairness | Audit, mitigation study and working gate | ✅ Built |
| **M6** Oversight | Review, contest and replay | ✅ Built |
| **M7** Letters | English and German letters with checks | Planned |
| **M8** Hardening | Security, containers and public demo | Planned |
| **M9** Monitoring and v1.0 | Drift reports, final documents and release | Planned |

[PROGRESS.md](docs/PROGRESS.md) has the current state, and [section 17](docs/PROJECT_SPEC.md#17-delivery-plan-where-to-start-and-where-it-ends) has the exit criteria for each milestone.

## Getting started

You need [Git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python 3.12 if it is missing. The full environment takes about 1.5 GB. The demo needs no download of real data and no API key.

### Try the demo

**macOS, Linux or WSL2**

```bash
git clone https://github.com/Bihandu-De-Silva/Glassbox.git
cd Glassbox
make demo
```

**Windows PowerShell, without `make`**

```powershell
git clone https://github.com/Bihandu-De-Silva/Glassbox.git
cd Glassbox
uv run glassbox demo
```

The first start installs the environment and trains a small model. When the command prints an address, normally `http://127.0.0.1:8501`, open it and apply. You are a card customer who asks for a new credit limit: choose one of the invented accounts and say what limit you would like. These two examples end differently:

| Account | Limit you would like | Result |
|---|---|---|
| Pays every bill in full | 60000 | **Approved** |
| Close to the limit and two months behind | 60000 | **A person decides** |

Both have a limit of 50000 now. A request of more than 75000 goes to a person in both cases, because the score says nothing about a much higher limit ([ADR-018](docs/adr/018-card-customer-asks-for-a-limit.md)).

Ctrl+C stops everything. The demo keeps its own key, model and database in `data/demo/`, which Git ignores, and never touches your `.env` file, your bundles or your database. The next start uses them again, so earlier applications are still there. Delete `data/demo/` to start afresh, for example after changing a file in `configs/` or updating the code. If another program uses port 8000 or 8501, the demo takes a free one and prints it.

#### As an officer

Open the address for staff that the demo prints, normally `http://127.0.0.1:8501/staff`, and sign in as `officer.one` with the password `glassbox-demo`. The accounts and this password exist [in the demo only](tests/integration/test_staff.py).

1. The queue shows the oldest case first, and [never sorts by risk](tests/integration/test_reviews_api.py).
2. A borderline case shows the facts and asks for your view. Only then does it [show what the model says](tests/integration/test_reviews_api.py).
3. You decide, name the main point and write why. Nothing is preselected.
4. After a decline, the applicant can ask for a second look on "My decision", with the reference and the access code. The case comes back to the queue, but [not for you](tests/integration/test_contests.py): sign in as `officer.two`.

<img src="docs/images/officer_case.png" width="500" alt="A case as an officer sees it: the facts of six months, the estimated risk with three reasons, the note that the system only proposes a decline, and an empty form for the decision">

#### As an auditor

Sign in as `auditor`. Choose a decision to read everything that happened to it in order, and let the service [compute it again](tests/integration/test_audits_api.py) with the model and the rules of that time. The other sections check the audit log, show the active model with its limits, and show [whether people really decide](src/glassbox/policy/oversight.py) or only confirm.

<img src="docs/images/auditor_record.png" width="500" alt="The record of one decision: the second computation matches, one officer declined, the applicant asked for a second look, and another officer approved">

#### Commands for the running demo

The demo has its own key and database, so a command needs to know where they are. Open a second terminal in the same folder.

**macOS, Linux or WSL2**

```bash
export GLASSBOX_ENV=demo GLASSBOX_AUDIT_KEY="$(cat data/demo/audit.key)"
export GLASSBOX_BUNDLE_DIR=data/demo/bundles GLASSBOX_DATABASE_URL=sqlite:///data/demo/glassbox.sqlite3
```

**Windows PowerShell**

```powershell
$env:GLASSBOX_ENV = "demo"; $env:GLASSBOX_AUDIT_KEY = Get-Content data/demo/audit.key
$env:GLASSBOX_BUNDLE_DIR = "data/demo/bundles"; $env:GLASSBOX_DATABASE_URL = "sqlite:///data/demo/glassbox.sqlite3"
```

Then, in both:

```text
uv run glassbox ops pause-auto --reason "Many approvals look wrong today."
uv run glassbox ops resume-auto --reason "The cause was found and repaired."
uv run glassbox audit verify
uv run glassbox replay NUMBER
```

After the first command, the application that was approved above [goes to a person](tests/integration/test_emergency_stop.py), and staff see a banner. An auditor finds the `NUMBER` of a decision in its record. Close this terminal afterwards, because these settings win over your `.env` file.

### What proves it

| Claim | Proof |
|---|---|
| The service never answers with a decline, and nobody but an officer can cause one | [test_oversight_proof.py](tests/integration/test_oversight_proof.py) |
| The domain types and the database refuse a decline without a person too | [test_domain.py](tests/unit/test_domain.py), [test_database.py](tests/integration/test_database.py) |
| The officer who declined cannot decide the second look | [test_contests.py](tests/integration/test_contests.py) |
| Each role can call its own endpoints and no others | [test_staff.py](tests/integration/test_staff.py) |
| 100 of 100 decisions come out the same when they are computed again | [test_audits_api.py](tests/integration/test_audits_api.py) |

`uv run pytest -m oversight` runs these tests in about a minute. CI runs them with all others.

### Set up for development

**macOS, Linux or WSL2**

```bash
git clone https://github.com/Bihandu-De-Silva/Glassbox.git
cd Glassbox
make setup    # install everything and enable the Git hooks
make check    # run everything CI checks
```

**Windows PowerShell, without `make`**

```powershell
git clone https://github.com/Bihandu-De-Silva/Glassbox.git
cd Glassbox
uv sync --locked
uv run pre-commit install

uv run pre-commit run --all-files
uv run mypy
uv run lint-imports
uv run pytest --cov
```

To generate synthetic card customers in `data/synthetic/`, which Git ignores:

```bash
uv run glassbox data synth --rows 10000 --seed 0
```

To check, clean and split them, as `make data` does with the real file:

```bash
uv run glassbox data prepare --source synthetic
```

[data/README.md](data/README.md) shows how to do this with the real file.

To measure a constant prediction and a logistic regression, the first two steps every other model must beat:

```bash
uv run glassbox model baselines --source synthetic
```

Each result has a 95% interval and is logged to `mlflow.db`, which Git ignores. This shows the runs at `http://127.0.0.1:5000`, on this machine only:

```bash
uv run mlflow server --backend-store-uri sqlite:///mlflow.db --host 127.0.0.1
```

To tune and train the model on them, and compare it with both baselines:

```bash
uv run glassbox model train --source synthetic
```

Without `--source` it uses the real data, once that is prepared. The search takes less than a minute. The result is a candidate in `runs/`, and the last line names the command that checks it:

```bash
uv run glassbox model promote <run id>
```

`make train` and this command on the real data gave the numbers in the [model card](docs/model_card.md). `glassbox model benchmark`, `glassbox model mitigate` and `glassbox model report` update them after a change. All three take the folder of a promoted bundle or of a candidate; `report` takes `runs/<run id>` for a model that the gates have refused. `make audit MODEL=<folder>` is short for `report`, which also writes the [fairness report](docs/fairness_report.md).

`promote` checks 500 explanations, which takes about a minute, prints every gate, asks why the model may run and writes a bundle to `bundles/`. Git ignores both folders. The fairness gate is one of them: it measures men and women, three age groups and both together against the limits in `configs/fairness.yaml`. When a gate fails, there is no bundle, and `rejected.json` beside the candidate says why. A model trained on invented customers is always for demo use only.

To measure what the rules of the project cost, name the bundle. This trains three models that must not be used, and opens the vault with gender and age:

```bash
uv run glassbox model benchmark bundles/<name> --source synthetic --docs .
```

To compare five ways to treat groups more equally:

```bash
uv run glassbox model mitigate bundles/<name> --source synthetic --docs .
```

To create the database `glassbox.sqlite3`, which Git ignores too, or bring it up to date, set the audit key described in [configs/README.md](configs/README.md#environment) and run:

```bash
uv run alembic upgrade head
```

To start the service on `http://127.0.0.1:8000`, with the same audit key, the bundle from above and `GLASSBOX_ENV=demo`:

```bash
uv run uvicorn --factory glassbox.api:create_app
```

`http://127.0.0.1:8000/docs` has a form for sending an application. To see its status there, exchange the reference and the access code for a token at `/v1/auth/applicant`, and enter the token under **Authorize**. `/readyz` says whether the database is ready. The same description of the API is in [docs/openapi.json](docs/openapi.json); `uv run glassbox openapi` updates it after a change. With more than one bundle, `GLASSBOX_BUNDLE_ID` names the one to use.

To open the page for applicants, leave the service running and start this in a second terminal:

```bash
uv run streamlit run src/glassbox/ui/app.py
```

The page is at `http://127.0.0.1:8501`. With `GLASSBOX_ENV=demo` it shows a banner that all data is synthetic.

To give somebody a staff account, as `officer`, `auditor` or `admin`. The command asks for a password:

```bash
uv run glassbox staff create jonas.weber --role officer
```

With `GLASSBOX_ENV=demo`, `uv run glassbox staff demo` creates two officers, an auditor and an administrator with a public password. The service refuses them outside the demo.

To check that nobody rewrote the audit log, and to print its latest number and hash:

```bash
uv run glassbox audit verify
uv run glassbox audit anchor
```

Keep the printed anchor somewhere else and pass it to `verify --anchor` later. Without one, the check cannot notice that the newest entries were removed, or that somebody with both the key and the database file rebuilt the whole chain.

`make` on its own lists every command. `make train` trains on the real data, or with `SOURCE=synthetic` on the invented. `make up` is reserved for a later milestone, and says so when run.

## Repository layout

```text
src/glassbox/     One package per module, the command line in cli.py, the demo in demo.py and the offline steps in pipeline.py, promotion.py, report.py and fairness_report.py; allowed imports are set in pyproject.toml
tests/            Unit, property, security and integration tests, with a folder ready for end to end
configs/          Data, features, model, policy, fairness and letters (from M1)
notebooks/        Exploration of the training data, stored without outputs
locales/          English and German interface text
.streamlit/       Settings of the web page
migrations/       Database migrations, run by Alembic
scripts/          Load test and screenshots (later)
data/             Never committed, apart from its README
docs/
  PROJECT_SPEC.md   What gets built, in what order, and why
  PROGRESS.md       Current state
  openapi.json      The HTTP API
  adr/              Architecture decision records
```

## Technology

| Purpose | Choice |
|---|---|
| Data | pandas, NumPy, PyArrow, Pandera |
| Model and tracking | LightGBM, scikit-learn, MLflow |
| Explanation and fairness | LightGBM contributions, SHAP, DiCE, Fairlearn |
| Service | FastAPI, SQLAlchemy, Alembic, SQLite |
| Interface | Streamlit |
| Command line | Typer |
| Monitoring | Evidently |
| Quality | uv, Ruff, mypy, pytest, Hypothesis, import-linter, pre-commit, gitleaks, pip-audit |

These are locked and installable now. Apart from the quality tools, they come into use as the milestones reach them.

## Data

The project uses [Default of Credit Card Clients](https://archive.ics.uci.edu/dataset/350/default+of+credit+card+clients) from the UCI Machine Learning Repository: 30,000 credit card customers of a bank in Taiwan in 2005, of whom 22.1% defaulted in the following month. Its licence allows publishing results and a trained model with credit to the source. It replaced the Home Credit competition data, whose rules did not appear to cover this project ([ADR-017](docs/adr/017-default-of-credit-card-clients.md)).

**What this means today:** the model of the [model card](docs/model_card.md) was trained and measured on this data. The demo, its model and the tests use synthetic data.

The data is **not** in this repository, because it describes real people, and hooks stop it from being added by accident. [data/README.md](data/README.md) shows how to download it without an account. Tests, CI and the default demo use synthetic data.

The limits of this dataset shape what the project can claim:

1. **It does not represent Germany or the EU.** It comes from one bank in Taiwan.
2. **It is old and covers one moment.** It ends in October 2005. A true out-of-time test is impossible, and real drift cannot be shown.
3. **It describes customers, not applicants.** Outcomes exist only for people who already had a card, which affects the fairness results too.
4. **It has no income, employment or loan term.** It cannot show whether somebody can afford a repayment.
5. **The credit limit is an earlier decision of the bank.** Customers with higher limits default less, which does not mean that a lower limit causes default.
6. **Some codes are undocumented,** among them two common values of the repayment status.
7. **Few customers are 60 or over:** 339, too few for separate statistics.

## Honest limits

- This is a portfolio project, not a lending product. It involves no real applicants or real lending decisions.
- "Designed around the AI Act" is not a claim of legal compliance. The high-risk duties for creditworthiness assessment apply from 2 December 2027. The [regulatory mapping](docs/PROJECT_SPEC.md#14-regulatory-mapping) is an engineering exercise, not legal advice.
- Removing gender and age from the inputs does not remove bias, because other features can carry the same signal. That is why the fairness audit is required.
- CI does not audit the model trained on real data, because it does not download that data. It proves on invented customers that the gate lets a fair model pass and stops a biased one. It also checks that [docs/fairness.json](docs/fairness.json) belongs to the published model, was not edited and draws the right conclusions from its numbers. That the numbers were measured honestly, on the maintainer's machine, is something it has to trust.
- The staff sign-in was built for the demo. A real deployment would use the organisation's single sign-on. There is no limit on attempts yet; it arrives with M8.

## Documentation

- [Project specification](docs/PROJECT_SPEC.md): the source of truth
- [Architecture decision records](docs/adr/README.md): what was decided, and what it costs
- [Data card](docs/data_card.md): where the data comes from, how it is prepared and what it cannot show
- [Model card](docs/model_card.md): what the model is for, how good it is and where it should not be trusted
- [Fairness report](docs/fairness_report.md): how the model treats groups, and why it is refused
- [Accessibility](docs/accessibility.md): what is still missing on the pages
- [Progress](docs/PROGRESS.md): where the work stands

## Licence

The code is available under the [MIT License](LICENSE), © 2026 Juwan Bihandu De Silva.

The data is not part of this repository and has its own licence, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/): Yeh, I. (2009). Default of Credit Card Clients [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C55S3H
