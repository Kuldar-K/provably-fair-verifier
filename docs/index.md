# Provably Fair Verifier

Recompute HMAC-SHA256 provably fair results for dice, crash and limbo Originals, audit a whole session in one pass, and test dice uniformity with a chi-squared statistic. Standard-library Python only, Python 3.8+, MIT licensed.

The repository is named `provably-fair-verifier`; the PyPI distribution is `provably-fair-audit`, the module it installs is `verify`, and the command on your `PATH` is `provably-fair-audit`.

## Install

```bash
pip install provably-fair-audit
provably-fair-audit selftest
```

An earlier 1.0.1 release was published as `provably-fair-verifier`. Running `python3 verify.py …` from a clone works identically with nothing installed.

## Quickstart

```bash
# deterministic self-test
python3 verify.py selftest

# five dice results from one seed pair
python3 verify.py dice --server-seed cgb-demo-server-seed --client-seed player-1 --nonce 1 --count 5

# crash point for a single nonce at a 1% edge
python3 verify.py crash --server-seed cgb-demo-server-seed --client-seed player-1 --nonce 1 --edge 0.01

# chi-squared uniformity audit over ten decile bins
python3 verify.py stats --server-seed cgb-demo-server-seed --client-seed player-1 --count 10000
```

Expected output of the last command, from the committed implementation:

```
dice uniformity — 10000 rolls
  bin            observed   expected
  0-10                967     1000.0
  10-20               949     1000.0
  20-30              1016     1000.0
  30-40              1013     1000.0
  40-50              1010     1000.0
  50-60              1003     1000.0
  60-70              1037     1000.0
  70-80               997     1000.0
  80-90              1053     1000.0
  90-100              955     1000.0

mean         50.3233
stdev        28.5750
chi-squared  10.4360  (df=9)
p-value      0.316354
verdict      consistent with uniform at the 5% level
```

## What is in the repository

| Path | Contents |
| --- | --- |
| `verify.py` | Zero-dependency Python 3 CLI and library |
| `vectors/test-vectors.csv`, `vectors/test-vectors.json` | 25 deterministic dice, crash and limbo vectors |
| `tests/test_verify.py` | 29 unit tests, standard library only |
| `tests/check_vectors.py` | Validates the vector files in CI |
| `docs/index.html` | Single-file browser verifier using the Web Crypto API |
| `notebooks/demo.ipynb` | Executed notebook: vector checks and uniformity histogram |

## What a match proves

A match proves the result follows from that seed pair and nonce. It does not prove the seed was fixed before the round. To close that gap, compare the hash the operator published up front with the hash of the revealed seed — the `server_seed_hash` column in the vector files is exactly that check.

## Archive, citation and companion tools

- Source code (MIT): <https://github.com/Kuldar-K/provably-fair-verifier>
- Zenodo archive, concept DOI: <https://doi.org/10.5281/zenodo.25626749> — release v1.2.1: <https://doi.org/10.5281/zenodo.25626750>
- Software Heritage snapshot: `swh:1:snp:3a035ec457f2b6e770b5c9bfaa384db36e44a57f`
- Browser verifier (Web Crypto): <https://kuldar-k.github.io/provably-fair-verifier/>
- Browser demo (Pyodide): <https://huggingface.co/spaces/Kuldar-K/provably-fair-audit>
- Interactive verifier: <https://cryptogambling.best/tools/provably-fair-verifier/>
- Colab notebook: <https://colab.research.google.com/github/Kuldar-K/provably-fair-verifier/blob/main/notebooks/demo.ipynb>
