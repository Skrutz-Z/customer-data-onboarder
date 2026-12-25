# Evaluation

300 generated exports, 3000 field decisions, headers from the held-out test pool.

## Column matching

| Approach | Correct | Wrong, silently | Missed | Sent to a person |
|---|---|---|---|---|
| Headers only, always pick the best | 61.6% | 14.9% | 23.5% | 0.0% |
| Values only, always pick the best | 54.8% | 44.4% | 0.8% | 0.0% |
| Headers + values, always pick the best | 77.2% | 17.9% | 4.9% | 0.0% |
| **Headers + values, ask when unsure** | 50.1% | 0.0% | 0.0% | 49.9% |

When it asks, the suggested column is right 812 times out of 1496.

## Rows, end to end

The naive script is given the correct column mapping. The onboarder has to find it, and a simulated reviewer answers its questions correctly.

| Outcome | Naive script | Onboarder |
|---|---|---|
| Correct | 8636 (56.4%) | 14761 (96.3%) |
| **Silently wrong** | 6294 (41.1%) | 0 (0.0%) |
| Corrupted row held back | 394 (2.6%) | 563 (3.7%) |
| Good row held back | 0 (0.0%) | 0 (0.0%) |

Questions asked per file: 5.0 about columns and 0.00 about formats. Plans refused because of a conflict: 0.
