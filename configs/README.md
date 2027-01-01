# Configuration

## Files

YAML files read through `glassbox.config`. Each arrives with the milestone that needs it. So far there are `data.yaml`, `fairness.yaml`, `features.yaml`, `model.yaml`, `policy.yaml`, `sample_accounts.yaml` and `service.yaml`.

| File | Content | From |
|---|---|---|
| `features.yaml` | Status and rationale of every raw column; unlisted columns cannot be used | M1 |
| `model.yaml` | Seed, training settings, the values that tuning may combine and the limits of the promotion gate | M1, M3 |
| `policy.yaml` | Assumptions: margin, loss given default, review capacity and the largest automatic raise | M1, M3 |
| `service.yaml` | Defaults for the values that differ between machines | M1 |
| `data.yaml` | Raw files, their hash and the folders made from them | M2 |
| `sample_accounts.yaml` | Invented accounts with six months of history, which an application can name | M3 |
| `fairness.yaml` | Limits that a model must keep for every group to be promoted | M5 |
| `letters.yaml` | Writer, prompt version and limits | M7 |

A missing file, an unknown key or a wrong value stops the program with a message that names the file and the key.

The environment can override `service.yaml` and no other file. Training derives the thresholds from `policy.yaml` and writes them into the bundle. Every decision records their version.

## Environment

Values that differ between machines are read in this order, and the first one found wins:

1. A `GLASSBOX_*` variable
2. A `.env` file in the working directory, which Git ignores
3. `service.yaml`

`glassbox demo` sets all of these variables for the processes it starts, so neither your variables nor your `.env` file reach the demo.

| Variable | Meaning | Default |
|---|---|---|
| `GLASSBOX_AUDIT_KEY` | Secret key of the audit chain, the access codes and the sign-in tokens, at least 32 characters | None: the settings are rejected without it |
| `GLASSBOX_ENV` | `production` or `demo`; the pages show a banner in `demo` | `production` |
| `GLASSBOX_BUNDLE_DIR` | Folder with the promoted model bundles | `bundles` |
| `GLASSBOX_BUNDLE_ID` | Name of the bundle to use | None: needed only when the folder holds several |
| `GLASSBOX_API_URL` | Address of the service, for the pages | `http://127.0.0.1:8000` |
| `GLASSBOX_DATABASE_URL` | SQLAlchemy address of the app database | `sqlite:///glassbox.sqlite3` |

`python -c "import secrets; print(secrets.token_hex(32))"` creates a key. A key in `service.yaml` is rejected, so that it cannot be committed there. Keep the audit key: with a different one, `glassbox audit verify` fails for every entry written before, a repeated request gets an access code that does not work, and everybody has to sign in again.
