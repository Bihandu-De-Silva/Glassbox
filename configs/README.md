# Configuration

YAML files read through `glassbox.config`. Each arrives with the milestone that needs it.

| File | Content | From |
|---|---|---|
| `features.yaml` | Status and rationale of every raw column; unlisted columns cannot be used | M1 |
| `model.yaml` | Training settings and seed | M1 |
| `policy.yaml` | Margin, loss given default and thresholds | M1 |
| `data.yaml` | Sources, cleaning and splits | M2 |
| `fairness.yaml` | Limits of the promotion gate | M5 |
| `letters.yaml` | Writer, prompt version and limits | M7 |
