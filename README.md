# provably-fair-verifier

[![PyPI](https://img.shields.io/pypi/v/provably-fair-audit.svg)](https://pypi.org/project/provably-fair-audit/)

Recompute HMAC-SHA256 provably fair results for dice and crash Originals, and price the house edge with a deterministic RTP simulator.

- `verify.py`: zero-dependency Python 3 CLI (standard library only)
- `docs/index.html`: the same maths in the browser, via the Web Crypto API, for GitHub Pages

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

`digest` is 64 lowercase hex characters, and both game families read only the front of it.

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

# does a claimed result follow from the seeds?
python3 verify.py verify --game dice --server-seed cgb-demo-server-seed --client-seed player-1 \
  --nonce 1 --claimed 59.10

# empirical RTP for a staking rule
python3 verify.py sim --game dice --win-chance 0.49 --rounds 200000
python3 verify.py sim --game crash --target 2.0 --edge 0.01 --rounds 200000
```

`verify` exits `0` on a match and `2` on a mismatch, so it drops straight into a shell conditional. Every subcommand accepts `--json` for machine-readable output.

Example output:

```
nonce=1  roll=59.10  digest=ea6a35e15852de7f...  bits_used=32  lattice=10001
```

## Browser verifier

`docs/index.html` is a single file: open it locally or serve it from GitHub Pages. It needs the Web Crypto API, which browsers expose over https and on localhost. It recomputes a range of nonces, compares a claimed value against the formula, and simulates RTP with a seeded PRNG so the same inputs always produce the same curve.

Live browser demo (runs the PyPI package locally via Pyodide): https://huggingface.co/spaces/Kuldar-K/provably-fair-audit

## What a match proves

A match proves the result follows from that seed pair and nonce. It does not prove the seed was fixed before the round. To close that gap, compare the hash the operator published up front with the hash of the revealed seed. If those agree, the round order is settled.

## Tests

`python3 verify.py selftest` checks four digest vectors, two crash points, simulator determinism, and that the simulated RTP converges on the theoretical value. The digest vectors were generated with an independent HMAC implementation, not with this script, so the check is not circular.

## License

MIT. See `LICENSE`.

## Links

- Originals RTP Lab: https://cryptogambling.best/tools/originals-rtp-lab/
- How to check a licence before you deposit: https://cryptogambling.best/posts/curacao-cga-vs-anjouan-license-2027/
