# CLI and API

## Install

```bash
pip install provably-fair-audit     # distribution name
provably-fair-audit selftest        # console script
```

The module is `verify`. From a clone nothing needs installing: `python3 verify.py …` behaves identically.

## Subcommands

| Command | Purpose |
| --- | --- |
| `selftest` | Deterministic digest, dice, crash, limbo, simulator and chi-squared checks |
| `dice` | One or more dice rolls for a seed pair |
| `crash` | Crash point for a seed pair |
| `limbo` | Limbo multiplier for a seed pair |
| `verify` | Check a claimed result against the formula |
| `sim` | Empirical RTP for a staking rule |
| `audit-batch` | Verify every row of a CSV, JSON or JSONL batch file |
| `stats` | Chi-squared uniformity audit of dice rolls |

## Flags

| Flag | Used by | Default | Meaning |
| --- | --- | --- | --- |
| `--server-seed` | dice, crash, limbo, verify, stats | required | Revealed server seed |
| `--client-seed` | dice, crash, limbo, verify, stats | required | Player client seed |
| `--nonce` | dice, crash, limbo, verify | `1` | Round nonce |
| `--count` | dice, crash, limbo, stats | `1` | Number of consecutive nonces |
| `--edge` | crash, limbo, verify, sim | `0.01` | House edge in `[0, 1)` |
| `--claimed` | verify | required | Claimed result to compare |
| `--game` | verify, sim | `dice` | `dice`, `crash` or `limbo` (`sim`: `dice` or `crash`) |
| `--rounds` | sim | `100000` | Simulated rounds |
| `--seed` | sim | `7` | PRNG seed for the simulator |
| `--win-chance` | sim | derived | Dice win probability, e.g. `0.49` |
| `--multiplier` | sim | `2.0` | Dice payout used when `--win-chance` is omitted |
| `--target` | sim | `2.0` | Crash auto cash-out multiplier |
| `--tolerance` | audit-batch | `1e-9` | Fallback absolute tolerance per row |
| `--json` | all except selftest | off | Machine-readable output |

`verify` exits `0` on a match and `2` on a mismatch, so it drops straight into a shell conditional. `audit-batch` exits `0` when every checked row matches, `1` when any row disagrees, and `2` on malformed input. Invalid arguments also exit `2` with the message on stderr.

## Examples with verified output

### selftest

```console
$ python3 verify.py selftest
digest and dice vectors
  [ok] nonce=1 digest=ea6a35e15852de7f... roll=59.10 (want 59.10)
  [ok] nonce=2 digest=62cfdeea622cd8db... roll=44.24 (want 44.24)
  [ok] nonce=1 digest=64a0250de0021024... roll=80.41 (want 80.41)
  [ok] nonce=42 digest=cd3133caa681e020... roll=95.82 (want 95.82)
crash vectors (1% edge)
  [ok] nonce=1 crash=11.74 (want 11.74)
  [ok] nonce=2 crash=1.61 (want 1.61)
limbo vectors (1% edge)
  [ok] nonce=1 limbo=11.74 (want 11.74)
  [ok] nonce=2 limbo=1.61 (want 1.61)
  [ok] nonce=1 limbo=1.63 (want 1.63)
  [ok] nonce=42 limbo=4.99 (want 4.99)
simulator determinism and house edge
  [ok] repeated run identical
  [ok] dice rtp=0.9903 vs theoretical 0.9900
  [ok] crash rtp=0.9912 at target 2.00
chi-squared tail accuracy (df=9)
  [ok] chi2=16.919 -> p=0.05000 (want ~0.05)
  [ok] chi2=21.666 -> p=0.01000 (want ~0.01)

SELFTEST PASSED: all vectors and simulator checks agree
```

### dice, crash, limbo

```console
$ python3 verify.py dice --server-seed cgb-demo-server-seed --client-seed player-1 --nonce 1 --count 5
nonce=1  roll=59.10  digest=ea6a35e15852de7f78fb34381e1314eb2afc98803c2dd9e0f4985cdf92885588  bits_used=32  lattice=10001
nonce=2  roll=44.24  digest=62cfdeea622cd8db9e5948ce5b3391da8ea1b6498d69c666df552bb7568639f6  bits_used=32  lattice=10001
nonce=3  roll=69.43  digest=1a92642ebbb418d21abf56b87416d649c4b5405fcafd63305ae2f8f3ca124554  bits_used=32  lattice=10001
nonce=4  roll=33.79  digest=aa289edda506a9b7ce1969fcb14027a852f2756a453627562d8b0c351836c728  bits_used=32  lattice=10001
nonce=5  roll=43.15  digest=ee78f4ade94f8146bea6a966adda5314cfd728f6aff6238f822263fa204738de  bits_used=32  lattice=10001

$ python3 verify.py crash --server-seed cgb-demo-server-seed --client-seed player-1 --nonce 1 --edge 0.01
nonce=1  crash=11.74  digest=ea6a35e15852de7f78fb34381e1314eb2afc98803c2dd9e0f4985cdf92885588  bits_used=52  edge=0.01

$ python3 verify.py limbo --server-seed cgb-demo-server-seed --client-seed player-1 --nonce 1 --edge 0.01
nonce=1  limbo=11.74  digest=ea6a35e15852de7f78fb34381e1314eb2afc98803c2dd9e0f4985cdf92885588  bits_used=32  edge=0.01
```

### verify

```console
$ python3 verify.py verify --game dice --server-seed cgb-demo-server-seed --client-seed player-1 --nonce 1 --claimed 59.10
game      dice
nonce     1
digest    ea6a35e15852de7f78fb34381e1314eb2afc98803c2dd9e0f4985cdf92885588
computed  59.10
claimed   59.10
result    MATCH
$ echo $?
0
```

### stats

```bash
python3 verify.py stats --server-seed cgb-demo-server-seed --client-seed player-1 --count 10000
python3 verify.py stats --server-seed cgb-demo-server-seed --client-seed player-1 --count 10000 --json
python3 verify.py stats session.csv --json
```

`--json` emits `n`, `bins`, `mean`, `stdev`, `chi2`, `df`, `p_value`, `alpha`, `uniform_at_5pct` and `skipped_rows`. The bin layout and both sample sizes are tabulated under [Test vectors](test-vectors.md).

### audit-batch

```csv
server_seed,client_seed,nonce,game,expected_outcome,tolerance
cgb-demo-server-seed,player-1,1,dice,59.10,0.005
cgb-demo-server-seed,player-1,1,limbo,11.74,0.005
cgb-demo-server-seed,player-1,2,crash,1.61,0.005
```

```console
$ python3 verify.py audit-batch session.csv
rows        3
matched     3
mismatched  0
unchecked   0
tolerance   1e-09
RESULT      PASS — every checked row matches the formula
```

Only `server_seed`, `client_seed` and `nonce` are required. `game` defaults to `dice`; `expected_outcome` is optional, and rows without a claim are counted as unchecked rather than passing. `--json` returns `total`, `matched`, `mismatched`, `unchecked`, `mismatch_rows` (1-based), `mismatch_indices` (0-based) and a per-row breakdown.

### sim

```console
$ python3 verify.py sim --game crash --edge 0.01 --target 2.0 --rounds 200000
```

## Library API

Import the module directly:

```python
import verify

d = verify.digest_hex("cgb-demo-server-seed", "player-1", 1)
verify.dice_roll(d)                       # 59.10
verify.crash_point(d, edge=0.01)          # 11.74
verify.limbo_multiplier(d, edge=0.01)     # 11.74

verify.dice_from_pair("cgb-demo-server-seed", "player-1", 1)
# {'nonce': 1, 'digest': 'ea6a…', 'roll': 59.10, 'bits_used': 32, 'lattice': 10001}

verify.compute_outcome("cgb-demo-server-seed", "player-1", 1, "crash")   # 11.74
verify.load_batch("session.csv")          # normalised row dicts
verify.verify_batch(rows, default_tolerance=1e-9)
```

| Function | Returns |
| --- | --- |
| `digest_hex(server_seed, client_seed, nonce)` | 64-character hex digest |
| `dice_roll(digest)` | Roll in `[0.00, 100.00]` |
| `crash_point(digest, edge=0.01)` | Crash point, minimum 1.00 |
| `limbo_multiplier(digest, edge=0.01)` | Limbo multiplier, minimum 1.00 |
| `dice_from_pair`, `crash_from_pair`, `limbo_from_pair` | Result dict with digest and bit width |
| `simulate_dice(win_chance, edge, rounds, seed=7)` | Simulator summary dict |
| `simulate_crash(edge, target, rounds, seed=7)` | Simulator summary dict |
| `chi2_sf(statistic, df)` | Upper-tail probability |
| `dice_stats(rolls)` | Observed/expected bins, mean, stdev, `chi2`, `df`, `p_value` |

## Tests

```bash
python3 -m unittest discover -s tests   # 29 tests
python3 tests/check_vectors.py          # OK 25 vectors validated across JSON and CSV
```
