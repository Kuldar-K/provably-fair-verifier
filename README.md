# provably-fair-verifier

[![Docs](https://readthedocs.org/projects/provably-fair-verifier/badge/?version=latest)](https://provably-fair-verifier.readthedocs.io/en/latest/)
[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Kuldar-K/provably-fair-verifier/blob/main/notebooks/demo.ipynb)

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25626749.svg)](https://doi.org/10.5281/zenodo.25626749)

[![PyPI](https://img.shields.io/pypi/v/provably-fair-audit.svg)](https://pypi.org/project/provably-fair-audit/)

Recompute HMAC-SHA256 provably fair results for dice, crash and limbo Originals, verify a whole session in one pass, and audit dice uniformity with a chi-squared test.

- `verify.py`: zero-dependency Python 3 CLI (standard library only)
- `docs/index.html`: the same maths in the browser, via the Web Crypto API, for GitHub Pages
- `notebooks/demo.ipynb`: executed Colab notebook — 25 vector checks and a 10,000-roll uniformity histogram

Documentation (MkDocs Material, source in `docs/*.md`): https://provably-fair-verifier.readthedocs.io/en/latest/

Nothing phones home. The page has no external requests, no fonts, no analytics, and no dependencies.

## The scheme

Every Originals round is derived from three values:

| Value | Who holds it |
| --- | --- |
| `server_seed` | the operator, published after the seed is rotated |
| `client_seed` | the player, set before the round |
| `nonce` | incremented by one per round in the session |

The operator publishes a hash of the server seed before play. When the seed is rotated the server seed itself is revealed, and anyone can recompute the whole session in nonce order. If every result matches, the operator could not have changed the outcome after the fact.

```
digest = HMAC_SHA256(key = server_seed, message = client_seed + ":" + nonce)
```

`digest` is 64 lowercase hex characters, and all three game families read only the front of it.

## Formulas

### Dice

```
bits      = first 32 bits of digest          -> int(digest[0:8], 16)
lattice   = 10001 outcomes, 0.00 .. 100.00
roll      = (bits mod 10001) / 100
```

### Crash

```
bits      = first 52 bits of digest          -> int(digest[0:13], 16)
u         = bits / 2^52                      -> uniform in [0, 1)
crash     = max(1.00, (1 - edge) / (1 - u))
```

This gives the survivorship curve `P(crash >= t) = (1 - edge) / t`, which is why cashing out at any fixed target carries the same expected value: `t * (1 - edge) / t = 1 - edge`.

### Limbo

```
bits      = first 32 bits of digest          -> int(digest[0:8], 16)
u         = bits / 2^32                      -> uniform in [0, 1)
limbo     = max(1.00, (1 - edge) / (1 - u))
```

The same survivorship curve as crash, at the 32-bit resolution the standard Limbo implementation uses. A 1% edge gives a 99% RTP; the edge is configurable with `--edge`.

### RTP

```
dice  RTP = win_chance * multiplier
crash RTP = 1 - edge
```

With a 1% edge, cashing out at 2.00x wins 49.50% of rounds and returns 99% of turnover.

## Install

```bash
pip install provably-fair-audit
provably-fair-audit selftest
```

The distribution is `provably-fair-audit`, the module it installs is `verify`, and the command on
your `PATH` is `provably-fair-audit`. Python 3.8 or newer, standard library only, no network access.

Running `python3 verify.py …` from a clone works identically with nothing installed.

## CLI

```bash
# deterministic self-test: digests cross-checked against an independent implementation
python3 verify.py selftest

# five dice results from one seed pair
python3 verify.py dice --server-seed cgb-demo-server-seed --client-seed player-1 --nonce 1 --count 5

# the crash point for a single nonce, at a 1% edge
python3 verify.py crash --server-seed cgb-demo-server-seed --client-seed player-1 --nonce 1 --edge 0.01

# the limbo multiplier for a single nonce, at a 1% edge
python3 verify.py limbo --server-seed cgb-demo-server-seed --client-seed player-1 --nonce 1 --edge 0.01

# does a claimed result follow from the seeds, and does the revealed seed
# match the SHA-256 commitment the operator published before play?
python3 verify.py verify --game dice --server-seed cgb-demo-server-seed --client-seed player-1 \
  --nonce 1 --claimed 59.10 \
  --server-seed-hash 3cfac31a5087c94846427e92046e793adb2a6ea5cb51d338c129ce8e21e71c74

# empirical RTP for a staking rule
python3 verify.py sim --game dice --win-chance 0.49 --rounds 200000
python3 verify.py sim --game crash --target 2.0 --edge 0.01 --rounds 200000

# verify every claim in a session file (a server_seed_hash column is checked automatically)
python3 verify.py audit-batch session.csv --json

# chi-squared uniformity audit over ten decile bins
python3 verify.py stats --server-seed cgb-demo-server-seed --client-seed player-1 --count 10000
```

`verify` exits `0` on a match and `2` on a mismatch — including a server seed hash mismatch when `--server-seed-hash` is given — so it drops straight into a shell conditional. Every subcommand accepts `--json` for machine-readable output.

Example output:

```
nonce=1  roll=59.10  digest=ea6a35e15852de7f...  bits_used=32  lattice=10001
```

## Batch verification

`audit-batch` reads a CSV, JSON array/object or JSONL file and recomputes every row locally:

```csv
server_seed_hash,server_seed,client_seed,nonce,game,expected_outcome,tolerance
3cfac31a5087c94846427e92046e793adb2a6ea5cb51d338c129ce8e21e71c74,cgb-demo-server-seed,player-1,1,dice,59.10,0.005
3cfac31a5087c94846427e92046e793adb2a6ea5cb51d338c129ce8e21e71c74,cgb-demo-server-seed,player-1,1,limbo,11.74,0.005
3cfac31a5087c94846427e92046e793adb2a6ea5cb51d338c129ce8e21e71c74,cgb-demo-server-seed,player-1,2,crash,1.61,0.005
```

Only `server_seed`, `client_seed` and `nonce` are required. `game` defaults to `dice`; `expected_outcome` is optional, and rows without a claim are counted as unchecked rather than passing. `tolerance` is an absolute float per row, with `--tolerance` as the fallback. If a row carries a non-empty `server_seed_hash`, the batch also checks `SHA-256(server_seed)` against it and fails on any mismatch; `--require-seed-hash` makes a missing column a failure too. The command exits `0` when every checked row (and every supplied seed hash) matches, `1` when any row or hash disagrees, and `2` on malformed input.

`--json` returns `total`, `matched`, `mismatched`, `unchecked`, `mismatch_rows` (1-based), `mismatch_indices` (0-based) and a per-row breakdown.

## Uniformity audit

`stats` recomputes dice rolls from a batch file or a generated nonce range and runs a chi-squared test over ten equal decile bins on `[0, 100]`:

```bash
python3 verify.py stats --server-seed cgb-demo-server-seed --client-seed player-1 --count 10000
python3 verify.py stats session.csv --json
```

It reports observed vs expected counts, sample mean and standard deviation, the chi-squared statistic with `df = 9`, and the exact p-value from a pure-Python regularized upper incomplete gamma. `100.00` folds into the last bin; non-dice rows in a batch are skipped and counted. The implementation reproduces the df=9 critical values: `16.919 -> p = 0.05`, `21.666 -> p = 0.01`.

## Browser verifier

`docs/index.html` is a single file: open it locally or serve it from GitHub Pages. It needs the Web Crypto API, which browsers expose over https and on localhost. It recomputes a range of nonces, compares a claimed value against the formula, and simulates RTP with a seeded PRNG so the same inputs always produce the same curve.

Live browser demo (runs the PyPI package locally via Pyodide): https://huggingface.co/spaces/Kuldar-K/provably-fair-audit

## What a match proves

A match proves the result follows from that seed pair and nonce. It does not prove the seed was fixed before the round. That gap is what the commitment closes: the operator publishes `SHA-256(server_seed)` before play, and `verify --server-seed-hash <hex>` (or a `server_seed_hash` column in `audit-batch`) recomputes it from the revealed seed and refuses the claim if the two disagree. If they agree, the round order is settled for that seed.

## Tests

`python3 verify.py selftest` checks four digest vectors, two crash points, four limbo points, simulator determinism, and the chi-squared tail at df=9. The digest vectors were generated with an independent HMAC implementation, not with this script, so the check is not circular.

The unit suite runs on the standard library alone:

```bash
python3 -m unittest discover -s tests
```

It covers the v1.0.1 surface unchanged, Limbo vectors and edge handling, `audit-batch` across CSV/JSON/JSONL with clean and tampered rows, and the p-value against the known df=9 critical values plus uniform and deliberately biased samples.

## Test vectors

`vectors/test-vectors.json` and `vectors/test-vectors.csv` carry 25 deterministic
dice, crash and limbo vectors with the same fields in both files:
`server_seed_hash`, `server_seed`, `client_seed`, `nonce`, `game`, `expected_roll`,
`algorithm`. For dice, `expected_roll` is the 0-100 roll; for crash and limbo it is
the multiplier at the default 1% house edge. The `server_seed_hash` is SHA-256 of the
server seed, so each vector also proves the published commitment matches the revealed
seed. CI runs `tests/check_vectors.py` on every push and weekly schedule.

## License

MIT. See `LICENSE`.

## Links

- Browser verifier tool: https://cryptogambling.best/tools/provably-fair-verifier/
- Originals RTP Lab: https://cryptogambling.best/tools/originals-rtp-lab/
- Hugging Face Space (browser demo): https://huggingface.co/spaces/Kuldar-K/provably-fair-audit
- How to check a licence before you deposit: https://cryptogambling.best/posts/curacao-cga-vs-anjouan-license-2027/

## Citation

Archived on Zenodo: concept DOI (all versions) https://doi.org/10.5281/zenodo.25626749 — this release v1.2.1: https://doi.org/10.5281/zenodo.25626750
Archived source snapshot on Software Heritage: `swh:1:snp:3a035ec457f2b6e770b5c9bfaa384db36e44a57f`
