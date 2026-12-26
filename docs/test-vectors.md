# Test vectors and uniformity checks

## The 25 vectors

`vectors/test-vectors.json` and `vectors/test-vectors.csv` carry the same 25 rows with the same fields:

| Field | Meaning |
| --- | --- |
| `server_seed_hash` | SHA-256 of `server_seed`, the commitment published before play |
| `server_seed` | Revealed server seed |
| `client_seed` | Player client seed |
| `nonce` | Round nonce |
| `game` | `dice`, `crash` or `limbo` |
| `expected_roll` | Dice roll in `[0, 100]`, or the multiplier at the default 1% edge |
| `algorithm` | Formula string for the family |

Composition: 13 dice rows, 6 crash rows, 6 limbo rows across 5 server/client seed pairs. All 25 rows carry a `server_seed_hash` that equals `sha256(server_seed)`.

## Vector table

| server_seed_hash | server_seed | client_seed | nonce | game | expected_outcome |
| --- | --- | --- | ---: | --- | ---: |
| `3cfac31a5087c948…` | `cgb-demo-server-seed` | `player-1` | 1 | dice | 59.1 |
| `3cfac31a5087c948…` | `cgb-demo-server-seed` | `player-1` | 2 | dice | 44.24 |
| `3cfac31a5087c948…` | `cgb-demo-server-seed` | `player-1` | 7 | dice | 74.48 |
| `83e1c445cdb0acd6…` | `vector-seed-alpha` | `client-a` | 1 | dice | 59.69 |
| `83e1c445cdb0acd6…` | `vector-seed-alpha` | `client-a` | 2 | dice | 1.15 |
| `83e1c445cdb0acd6…` | `vector-seed-alpha` | `client-a` | 7 | dice | 69.71 |
| `034f1c703b2ea1a7…` | `audit-2026-server` | `seed-42` | 1 | dice | 53.36 |
| `034f1c703b2ea1a7…` | `audit-2026-server` | `seed-42` | 2 | dice | 40.75 |
| `034f1c703b2ea1a7…` | `audit-2026-server` | `seed-42` | 7 | dice | 65.54 |
| `11154629114b6140…` | `hmac-test-key` | `nonce-check` | 1 | dice | 83.93 |
| `11154629114b6140…` | `hmac-test-key` | `nonce-check` | 2 | dice | 9.37 |
| `1bbecf7c93bd1bf6…` | `fairness-demo` | `player-7` | 1 | dice | 22.75 |
| `1bbecf7c93bd1bf6…` | `fairness-demo` | `player-7` | 2 | dice | 47.86 |
| `3cfac31a5087c948…` | `cgb-demo-server-seed` | `player-1` | 1 | crash | 11.74 |
| `3cfac31a5087c948…` | `cgb-demo-server-seed` | `player-1` | 1 | limbo | 11.74 |
| `3cfac31a5087c948…` | `cgb-demo-server-seed` | `player-1` | 3 | crash | 1.1 |
| `3cfac31a5087c948…` | `cgb-demo-server-seed` | `player-1` | 3 | limbo | 1.1 |
| `83e1c445cdb0acd6…` | `vector-seed-alpha` | `client-a` | 1 | crash | 2.64 |
| `83e1c445cdb0acd6…` | `vector-seed-alpha` | `client-a` | 1 | limbo | 2.64 |
| `83e1c445cdb0acd6…` | `vector-seed-alpha` | `client-a` | 3 | crash | 2.46 |
| `83e1c445cdb0acd6…` | `vector-seed-alpha` | `client-a` | 3 | limbo | 2.46 |
| `034f1c703b2ea1a7…` | `audit-2026-server` | `seed-42` | 1 | crash | 1.12 |
| `034f1c703b2ea1a7…` | `audit-2026-server` | `seed-42` | 1 | limbo | 1.12 |
| `034f1c703b2ea1a7…` | `audit-2026-server` | `seed-42` | 3 | crash | 1.79 |
| `034f1c703b2ea1a7…` | `audit-2026-server` | `seed-42` | 3 | limbo | 1.79 |

Validation in CI and locally:

```console
$ python3 tests/check_vectors.py
OK 25 vectors validated across JSON and CSV
```

The self-test additionally cross-checks four digest vectors that were produced with OpenSSL rather than with `verify.py`:

```bash
printf 'player-1:1' | openssl dgst -sha256 -hmac 'cgb-demo-server-seed'
# ea6a35e15852de7f78fb34381e1314eb2afc98803c2dd9e0f4985cdf92885588
```

## Chi-squared uniformity

Ten decile bins on `[0, 100]`, `expected = n / 10`, `df = 9`. Ten thousand rolls from `--server-seed cgb-demo-server-seed --client-seed player-1`:

| Bin | Observed | Expected |
| --- | ---: | ---: |
| 0–10 | 967 | 1000.0 |
| 10–20 | 949 | 1000.0 |
| 20–30 | 1016 | 1000.0 |
| 30–40 | 1013 | 1000.0 |
| 40–50 | 1010 | 1000.0 |
| 50–60 | 1003 | 1000.0 |
| 60–70 | 1037 | 1000.0 |
| 70–80 | 997 | 1000.0 |
| 80–90 | 1053 | 1000.0 |
| 90–100 | 955 | 1000.0 |

Summary for two sample sizes, same seed pair:

| Rolls | Mean | Stdev | chi2 | df | p-value | Verdict at 5% |
| ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 10,000 | 50.3233 | 28.5750 | 10.4360 | 9 | 0.316354 | consistent with uniform |
| 100,000 | 50.0733 | 28.8827 | 8.6682 | 9 | 0.468449 | consistent with uniform |

The pure-Python tail function reproduces the `df = 9` critical values:

| chi2 | p-value |
| ---: | ---: |
| 16.919 | 0.05000 |
| 21.666 | 0.01000 |

## Notebook

`notebooks/demo.ipynb` repeats the vector checks and the 10,000-roll histogram with saved outputs:

<https://colab.research.google.com/github/Kuldar-K/provably-fair-verifier/blob/main/notebooks/demo.ipynb>
