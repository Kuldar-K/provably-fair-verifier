#!/usr/bin/env python3
"""
Provably Fair verifier and RTP simulator for HMAC-SHA256 Originals.

Zero dependencies: standard library only. Python 3.8+.

Supported game families
-----------------------
dice   roll in [0.00, 100.00] derived from the first 32 bits of the digest
crash  crash point derived from the first 52 bits of the digest
limbo  multiplier derived from the first 32 bits of the digest

All families share the same commit-reveal scheme:

    digest = HMAC_SHA256(key = server_seed, message = "<client_seed>:<nonce>")

The operator publishes a hash of the server seed before play, and the seed itself
after the seed is rotated. Recomputing the digest with the published seed must
reproduce every result in the session, in nonce order. The commitment is checked
with SHA-256: `seed_hash(server_seed)` is the hex digest to compare against the
published hash, `verify --server-seed-hash` takes it on the command line, and
`audit-batch` verifies a `server_seed_hash` column automatically.

Subcommands
-----------
  selftest     run the built-in deterministic vectors
  dice         print one or more dice results for a seed pair
  crash        print the crash point for a seed pair
  limbo        print the limbo multiplier for a seed pair
  verify       check a claimed result against the formula
  sim          empirical RTP for a staking rule
  audit-batch  verify a CSV/JSON/JSONL file of claimed results
  stats        chi-squared uniformity audit of dice rolls

Examples
--------
  python3 verify.py selftest
  python3 verify.py dice --server-seed demo --client-seed player-1 --nonce 1 --count 5
  python3 verify.py crash --server-seed demo --client-seed player-1 --nonce 1 --edge 0.01
  python3 verify.py limbo --server-seed demo --client-seed player-1 --nonce 1 --edge 0.01
  python3 verify.py verify --game dice --server-seed demo --client-seed player-1 \
      --nonce 1 --claimed 59.10
  python3 verify.py sim --game crash --edge 0.01 --target 2.0 --rounds 200000
  python3 verify.py audit-batch session.csv --json
  python3 verify.py stats --server-seed demo --client-seed player-1 --count 10000
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import hmac
import io
import json
import math
import os
import random
import sys

__version__ = "1.1.0"

TWO32 = 2 ** 32
TWO52 = 2 ** 52
DICE_LATTICE = 10001          # 0.00 .. 100.00 in steps of 0.01
DEFAULT_EDGE = 0.01           # 1% house edge -> 99% RTP
GAMES = ("dice", "crash", "limbo")
DICE_BINS = 10                # equal deciles on [0, 100)


# --------------------------------------------------------------------------- core

def digest_hex(server_seed: str, client_seed: str, nonce: int) -> str:
    """HMAC-SHA256(server_seed, client_seed:nonce) as lowercase hex."""
    message = f"{client_seed}:{nonce}".encode("utf-8")
    return hmac.new(server_seed.encode("utf-8"), message, hashlib.sha256).hexdigest()


def dice_roll(digest: str) -> float:
    """First 32 bits modulo 10001, scaled to two decimals.

    roll = (int(digest[0:8], 16) mod 10001) / 100
    """
    return (int(digest[:8], 16) % DICE_LATTICE) / 100.0


# ------------------------------------------------------------------- commitment

def seed_hash(server_seed: str) -> str:
    """SHA-256 of the server seed, lowercase hex: the commitment published before play."""
    return hashlib.sha256(server_seed.encode("utf-8")).hexdigest()


def _normalise_hash(value):
    """Strip and lowercase a hex commitment; blank values mean "no commitment supplied"."""
    if value is None:
        return None
    text = str(value).strip().lower()
    return text or None


def seed_hash_matches(server_seed: str, expected_hash: str) -> bool:
    """Constant-time check that SHA-256(server_seed) equals the published commitment."""
    expected = _normalise_hash(expected_hash)
    if not expected:
        return False
    return hmac.compare_digest(seed_hash(server_seed), expected)


def crash_point(digest: str, edge: float = DEFAULT_EDGE) -> float:
    """Crash point from the first 52 bits, with a survivorship curve P(crash >= t) = (1 - edge) / t.

    h = int(digest[0:13], 16)          # 52 bits
    u = h / 2**52                      # uniform in [0, 1)
    crash = max(1.00, (1 - edge) / (1 - u))
    """
    if not 0.0 <= edge < 1.0:
        raise ValueError("edge must be in [0, 1)")
    h = int(digest[:13], 16)
    u = h / TWO52
    if u >= 1.0:
        return 1.00
    return max(1.00, (1.0 - edge) / (1.0 - u))


def dice_from_pair(server_seed: str, client_seed: str, nonce: int) -> dict:
    d = digest_hex(server_seed, client_seed, nonce)
    return {"nonce": nonce, "digest": d, "roll": round(dice_roll(d), 2),
            "bits_used": 32, "lattice": DICE_LATTICE}


def crash_from_pair(server_seed: str, client_seed: str, nonce: int, edge: float) -> dict:
    d = digest_hex(server_seed, client_seed, nonce)
    return {"nonce": nonce, "digest": d, "crash": round(crash_point(d, edge), 2),
            "bits_used": 52, "edge": edge}


def limbo_multiplier(digest: str, edge: float = DEFAULT_EDGE) -> float:
    """Limbo multiplier from the first 32 bits, with the same survivorship curve as crash.

    h = int(digest[0:8], 16)          # 32 bits
    u = h / 2**32                     # uniform in [0, 1)
    limbo = max(1.00, (1 - edge) / (1 - u))

    Limbo reads 32 bits where crash reads 52, which is the resolution the
    standard implementation uses: one draw per roll, no secondary bits.
    """
    if not 0.0 <= edge < 1.0:
        raise ValueError("edge must be in [0, 1)")
    u = int(digest[:8], 16) / TWO32
    if u >= 1.0:
        return 1.00
    return max(1.00, (1.0 - edge) / (1.0 - u))


def limbo_from_pair(server_seed: str, client_seed: str, nonce: int,
                    edge: float = DEFAULT_EDGE) -> dict:
    d = digest_hex(server_seed, client_seed, nonce)
    return {"nonce": nonce, "digest": d, "limbo": round(limbo_multiplier(d, edge), 2),
            "bits_used": 32, "edge": edge}


# --------------------------------------------------------------------------- simulator

def simulate_dice(win_chance: float, edge: float, rounds: int, seed: int = 7) -> dict:
    """Stake a unit every round, win (1 - edge) / win_chance when the roll lands under the chance."""
    if not 0.0 < win_chance < 1.0:
        raise ValueError("win chance must be strictly between 0 and 1")
    multiplier = (1.0 - edge) / win_chance
    rng = random.Random(seed)
    returned = 0.0
    wins = 0
    stake = 1.0
    for _ in range(rounds):
        if rng.random() < win_chance:
            wins += 1
            returned += stake * multiplier
    staked = stake * rounds
    return {
        "game": "dice", "rounds": rounds, "win_chance": win_chance,
        "multiplier": round(multiplier, 6), "wins": wins,
        "win_rate": round(wins / rounds, 6),
        "staked": round(staked, 2), "returned": round(returned, 2),
        "rtp": round(returned / staked, 6), "edge": edge,
        "theoretical_rtp": round(1.0 - edge, 6),
    }


def simulate_crash(edge: float, target: float, rounds: int, seed: int = 7) -> dict:
    """Auto cash out at `target`; the round pays `target` when the crash point reaches it."""
    if target < 1.0:
        raise ValueError("target must be 1.00 or higher")
    if not 0.0 <= edge < 1.0:
        raise ValueError("edge must be in [0, 1)")
    rng = random.Random(seed)
    returned = 0.0
    wins = 0
    stake = 1.0
    for _ in range(rounds):
        u = rng.random()
        crash = max(1.0, (1.0 - edge) / (1.0 - u)) if u < 1.0 else 1.0
        if crash >= target:
            wins += 1
            returned += stake * target
    staked = stake * rounds
    return {
        "game": "crash", "rounds": rounds, "target": target,
        "wins": wins, "win_rate": round(wins / rounds, 6),
        "staked": round(staked, 2), "returned": round(returned, 2),
        "rtp": round(returned / staked, 6), "edge": edge,
        "theoretical_win_rate": round((1.0 - edge) / target, 6),
        "theoretical_rtp": round(1.0 - edge, 6),
    }


# --------------------------------------------------------------------------- statistics

GAMMA_EPS = 3e-14
GAMMA_FPMIN = 1e-300
GAMMA_ITMAX = 10000


def _gamma_series(a: float, x: float) -> float:
    """Regularized lower incomplete gamma P(a, x) by series expansion."""
    gln = math.lgamma(a)
    ap = a
    total = 1.0 / a
    delta = total
    for _ in range(GAMMA_ITMAX):
        ap += 1.0
        delta *= x / ap
        total += delta
        if abs(delta) < abs(total) * GAMMA_EPS:
            break
    return total * math.exp(-x + a * math.log(x) - gln)


def _gamma_continued_fraction(a: float, x: float) -> float:
    """Regularized upper incomplete gamma Q(a, x) by Lentz's continued fraction."""
    gln = math.lgamma(a)
    b = x + 1.0 - a
    c = 1.0 / GAMMA_FPMIN
    d = 1.0 / b
    h = d
    for i in range(1, GAMMA_ITMAX + 1):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < GAMMA_FPMIN:
            d = GAMMA_FPMIN
        c = b + an / c
        if abs(c) < GAMMA_FPMIN:
            c = GAMMA_FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < GAMMA_EPS:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def chi2_sf(statistic: float, df: int) -> float:
    """Upper-tail probability P(X >= statistic) for a chi-squared with df degrees of freedom.

    Pure-Python regularized upper incomplete gamma Q(df/2, statistic/2); no scipy.
    """
    if df <= 0:
        raise ValueError("df must be positive")
    if statistic < 0:
        raise ValueError("statistic must be non-negative")
    if statistic == 0:
        return 1.0
    a = df / 2.0
    x = statistic / 2.0
    if x < a + 1.0:
        value = 1.0 - _gamma_series(a, x)
    else:
        value = _gamma_continued_fraction(a, x)
    return max(0.0, min(1.0, value))


def dice_bin(roll: float) -> int:
    """Decile index for a dice roll: 0 for [0, 10), 9 for [90, 100] (100.00 folds in)."""
    return min(int(roll // 10), DICE_BINS - 1)


def dice_stats(rolls) -> dict:
    """Chi-squared uniformity audit over ten equal decile bins on [0, 100]."""
    n = len(rolls)
    if n == 0:
        raise ValueError("at least one roll is required")
    counts = [0] * DICE_BINS
    for roll in rolls:
        if not 0.0 <= roll <= 100.0:
            raise ValueError("roll out of range: %r" % (roll,))
        counts[dice_bin(roll)] += 1
    expected = n / float(DICE_BINS)
    statistic = sum((c - expected) ** 2 / expected for c in counts)
    mean = sum(rolls) / float(n)
    if n > 1:
        stdev = math.sqrt(sum((r - mean) ** 2 for r in rolls) / (n - 1))
    else:
        stdev = 0.0
    p_value = chi2_sf(statistic, DICE_BINS - 1)
    return {
        "n": n,
        "bins": [{"low": i * 10, "high": (i + 1) * 10,
                  "observed": counts[i], "expected": expected}
                 for i in range(DICE_BINS)],
        "mean": round(mean, 6),
        "stdev": round(stdev, 6),
        "chi2": round(statistic, 6),
        "df": DICE_BINS - 1,
        "p_value": p_value,
        "alpha": 0.05,
        "uniform_at_5pct": p_value >= 0.05,
    }


# --------------------------------------------------------------------------- batch input

def _read_text(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        return handle.read()


def _rows_from_csv(text: str):
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if not reader.fieldnames:
        raise ValueError("CSV has no header row")
    return [(row, reader.line_num) for row in reader]


def _rows_from_jsonl(text: str):
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError("line %d: %s" % (number, exc))
        if not isinstance(item, dict):
            raise ValueError("line %d: each JSONL row must be an object" % number)
        rows.append((item, number))
    return rows


def _rows_from_json(text: str):
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("invalid JSON: %s" % exc)
    if isinstance(payload, dict):
        rows_value = payload.get("rows")
        data = rows_value if isinstance(rows_value, list) else [payload]
    elif isinstance(payload, list):
        data = payload
    else:
        raise ValueError("JSON must be an array of rows or an object")
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("each JSON row must be an object")
    return [(item, None) for item in data]


def _optional_float(value, label: str, line):
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError("row %s: %s must be a number" % (line, label))


def _coerce_row(raw: dict, line=None) -> dict:
    row = {}
    for key, value in raw.items():
        if key is None:
            continue
        row[str(key).strip().lower()] = value
    game = str(row.get("game") or "dice").strip().lower()
    if game not in GAMES:
        raise ValueError("row %s: unknown game %r (expected one of %s)"
                         % (line, game, ", ".join(GAMES)))
    server_seed = str(row.get("server_seed") or "").strip()
    client_seed = str(row.get("client_seed") or "").strip()
    if not server_seed or not client_seed:
        raise ValueError("row %s: server_seed and client_seed are required" % (line,))
    try:
        nonce = int(row.get("nonce", 1))
    except (TypeError, ValueError):
        raise ValueError("row %s: nonce must be an integer" % (line,))
    return {
        "server_seed": server_seed,
        "client_seed": client_seed,
        "nonce": nonce,
        "game": game,
        "edge": _optional_float(row.get("edge"), "edge", line),
        "expected_outcome": _optional_float(row.get("expected_outcome"), "expected_outcome", line),
        "tolerance": _optional_float(row.get("tolerance"), "tolerance", line),
        "server_seed_hash": _normalise_hash(row.get("server_seed_hash")),
        "line": line,
    }


def load_batch(path: str):
    """Load a CSV, JSON or JSONL batch file into normalised row dicts."""
    text = _read_text(path)
    suffix = os.path.splitext(path)[1].lower() if path != "-" else ""
    if suffix == ".csv":
        raw_rows = _rows_from_csv(text)
    elif suffix in (".jsonl", ".ndjson"):
        raw_rows = _rows_from_jsonl(text)
    elif suffix == ".json":
        raw_rows = _rows_from_json(text)
    else:
        stripped = text.lstrip()
        if stripped[:1] in ("[", "{"):
            try:
                raw_rows = _rows_from_json(text)
            except ValueError:
                raw_rows = _rows_from_jsonl(text)
        else:
            raw_rows = _rows_from_csv(text)
    if not raw_rows:
        raise ValueError("no data rows in %s" % (path,))
    return [_coerce_row(row, line) for row, line in raw_rows]


def compute_outcome(server_seed: str, client_seed: str, nonce: int,
                    game: str, edge=None) -> float:
    """The displayed result for a row: dice roll, crash point or limbo multiplier."""
    edge = DEFAULT_EDGE if edge is None else edge
    if game == "dice":
        return dice_from_pair(server_seed, client_seed, nonce)["roll"]
    if game == "crash":
        return crash_from_pair(server_seed, client_seed, nonce, edge)["crash"]
    if game == "limbo":
        return limbo_from_pair(server_seed, client_seed, nonce, edge)["limbo"]
    raise ValueError("unknown game %r" % (game,))


def verify_batch(rows, default_tolerance: float = 1e-9, require_seed_hash: bool = False) -> dict:
    """Compare every row's computed outcome against its claim (when one is present).

    When a row carries a non-empty ``server_seed_hash``, SHA-256(server_seed) is
    compared with it as well; a disagreement fails the batch just like an outcome
    mismatch. Rows without the field are counted as missing (and fail the batch
    when ``require_seed_hash`` is true).
    """
    results = []
    matched = 0
    unchecked = 0
    mismatched = []
    hash_checked = 0
    hash_verified = 0
    hash_mismatched = []
    hash_missing = 0
    for index, row in enumerate(rows):
        actual = compute_outcome(row["server_seed"], row["client_seed"], row["nonce"],
                                 row["game"], row["edge"])
        expected = row["expected_outcome"]
        tolerance = row["tolerance"] if row["tolerance"] is not None else default_tolerance
        if expected is None:
            status = "unchecked"
            delta = None
            unchecked += 1
        else:
            delta = actual - expected
            if abs(delta) <= tolerance:
                status = "match"
                matched += 1
            else:
                status = "mismatch"
                mismatched.append(index)

        expected_hash = row.get("server_seed_hash")
        actual_hash = None
        hash_ok = None
        if expected_hash:
            actual_hash = seed_hash(row["server_seed"])
            hash_ok = hmac.compare_digest(actual_hash, expected_hash)
            hash_checked += 1
            if hash_ok:
                hash_verified += 1
            else:
                hash_mismatched.append(index)
        else:
            hash_missing += 1

        entry = {
            "row": index + 1,
            "line": row["line"],
            "game": row["game"],
            "nonce": row["nonce"],
            "computed": actual,
            "expected": expected,
            "delta": None if delta is None else round(delta, 12),
            "tolerance": tolerance,
            "status": status,
            "seed_hash_match": hash_ok,
        }
        if expected_hash:
            entry["seed_hash_expected"] = expected_hash
            entry["seed_hash_computed"] = actual_hash
        results.append(entry)
    return {
        "total": len(rows),
        "matched": matched,
        "mismatched": len(mismatched),
        "unchecked": unchecked,
        "mismatch_rows": [i + 1 for i in mismatched],
        "mismatch_indices": mismatched,
        "default_tolerance": default_tolerance,
        "seed_hash_checked": hash_checked,
        "seed_hash_verified": hash_verified,
        "seed_hash_mismatched": len(hash_mismatched),
        "seed_hash_mismatch_rows": [i + 1 for i in hash_mismatched],
        "seed_hash_mismatch_indices": hash_mismatched,
        "seed_hash_missing": hash_missing,
        "require_seed_hash": bool(require_seed_hash),
        "rows": results,
    }


# --------------------------------------------------------------------------- self test

# Digest vectors were produced independently with:
#   printf '<client_seed>:<nonce>' | openssl dgst -sha256 -hmac '<server_seed>'
# so this file is checked against an implementation it does not share code with.
VECTORS = [
    ("cgb-demo-server-seed", "player-1", 1,
     "ea6a35e15852de7f78fb34381e1314eb2afc98803c2dd9e0f4985cdf92885588", 59.10),
    ("cgb-demo-server-seed", "player-1", 2,
     "62cfdeea622cd8db9e5948ce5b3391da8ea1b6498d69c666df552bb7568639f6", 44.24),
    ("second-test-seed", "player-1", 1,
     "64a0250de00210242442dddf16e2c1536af89104028699aa248d457dddd220d0", 80.41),
    ("seed-alpha", "alpha", 42,
     "cd3133caa681e020f175c74dfb8473bffbc5d1974e12688ab18f6252f3900ae5", 95.82),
]

CRASH_VECTORS = [
    ("cgb-demo-server-seed", "player-1", 1, 0.01, 11.74),
    ("cgb-demo-server-seed", "player-1", 2, 0.01, 1.61),
]

LIMBO_VECTORS = [
    ("cgb-demo-server-seed", "player-1", 1, 0.01, 11.74),
    ("cgb-demo-server-seed", "player-1", 2, 0.01, 1.61),
    ("second-test-seed", "player-1", 1, 0.01, 1.63),
    ("seed-alpha", "alpha", 42, 0.01, 4.99),
]


def selftest() -> int:
    failures = 0
    print("digest and dice vectors")
    for server_seed, client_seed, nonce, want_digest, want_roll in VECTORS:
        got = dice_from_pair(server_seed, client_seed, nonce)
        ok = got["digest"] == want_digest and abs(got["roll"] - want_roll) < 0.005
        failures += 0 if ok else 1
        print(f"  [{'ok' if ok else 'FAIL'}] nonce={nonce} digest={got['digest'][:16]}... "
              f"roll={got['roll']:.2f} (want {want_roll:.2f})")

    print("crash vectors (1% edge)")
    for server_seed, client_seed, nonce, edge, want in CRASH_VECTORS:
        got = crash_from_pair(server_seed, client_seed, nonce, edge)
        ok = abs(got["crash"] - want) < 0.005
        failures += 0 if ok else 1
        print(f"  [{'ok' if ok else 'FAIL'}] nonce={nonce} crash={got['crash']:.2f} (want {want:.2f})")

    print("limbo vectors (1% edge)")
    for server_seed, client_seed, nonce, edge, want in LIMBO_VECTORS:
        got = limbo_from_pair(server_seed, client_seed, nonce, edge)
        ok = abs(got["limbo"] - want) < 0.005
        failures += 0 if ok else 1
        print(f"  [{'ok' if ok else 'FAIL'}] nonce={nonce} limbo={got['limbo']:.2f} (want {want:.2f})")

    print("simulator determinism and house edge")
    a = simulate_dice(0.495, 0.01, 200000, seed=11)
    b = simulate_dice(0.495, 0.01, 200000, seed=11)
    same = a == b
    failures += 0 if same else 1
    print(f"  [{'ok' if same else 'FAIL'}] repeated run identical")
    near = abs(a["rtp"] - 0.99) < 0.01
    failures += 0 if near else 1
    print(f"  [{'ok' if near else 'FAIL'}] dice rtp={a['rtp']:.4f} vs theoretical {a['theoretical_rtp']:.4f}")

    c = simulate_crash(0.01, 2.0, 50000, seed=3)
    near_crash = abs(c["rtp"] - 0.99) < 0.02
    failures += 0 if near_crash else 1
    print(f"  [{'ok' if near_crash else 'FAIL'}] crash rtp={c['rtp']:.4f} at target {c['target']:.2f}")

    print("chi-squared tail accuracy (df=9)")
    for statistic, want in ((16.919, 0.05), (21.666, 0.01)):
        p_value = chi2_sf(statistic, 9)
        ok = abs(p_value - want) < 5e-4
        failures += 0 if ok else 1
        print(f"  [{'ok' if ok else 'FAIL'}] chi2={statistic:.3f} -> p={p_value:.5f} (want ~{want})")

    print()
    if failures:
        print(f"SELFTEST FAILED: {failures} check(s)")
        return 1
    print("SELFTEST PASSED: all vectors and simulator checks agree")
    return 0


# --------------------------------------------------------------------------- cli

def emit(payload, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return
    if isinstance(payload, list):
        for row in payload:
            print(format_row(row))
    else:
        print(format_row(payload))


def format_row(row: dict) -> str:
    parts = []
    for key in ("nonce", "roll", "crash", "limbo", "digest", "bits_used", "lattice", "edge",
                "multiplier", "wins", "win_rate", "win_chance", "target", "staked",
                "returned", "rtp", "theoretical_rtp", "theoretical_win_rate", "rounds",
                "game"):
        if key in row:
            value = row[key]
            parts.append(f"{key}={value:.2f}" if key in ("roll", "crash", "limbo", "staked",
                                                        "returned", "multiplier", "target")
                         else f"{key}={value}")
    extras = {k: v for k, v in row.items() if k not in parts}
    return "  ".join(parts)


def cmd_dice(args) -> int:
    rows = [dice_from_pair(args.server_seed, args.client_seed, args.nonce + i)
            for i in range(args.count)]
    emit(rows if args.count > 1 else rows[0], args.json)
    return 0


def cmd_crash(args) -> int:
    rows = [crash_from_pair(args.server_seed, args.client_seed, args.nonce + i, args.edge)
            for i in range(args.count)]
    emit(rows if args.count > 1 else rows[0], args.json)
    return 0


def cmd_limbo(args) -> int:
    rows = [limbo_from_pair(args.server_seed, args.client_seed, args.nonce + i, args.edge)
            for i in range(args.count)]
    emit(rows if args.count > 1 else rows[0], args.json)
    return 0


def cmd_verify(args) -> int:
    if args.game == "dice":
        got = dice_from_pair(args.server_seed, args.client_seed, args.nonce)
        actual, claimed = got["roll"], args.claimed
    elif args.game == "crash":
        got = crash_from_pair(args.server_seed, args.client_seed, args.nonce, args.edge)
        actual, claimed = got["crash"], args.claimed
    else:
        got = limbo_from_pair(args.server_seed, args.client_seed, args.nonce, args.edge)
        actual, claimed = got["limbo"], args.claimed
    match = abs(actual - claimed) < 0.005

    expected_hash = _normalise_hash(getattr(args, "server_seed_hash", None))
    computed_hash = seed_hash(args.server_seed)
    hash_match = None
    if expected_hash:
        hash_match = hmac.compare_digest(computed_hash, expected_hash)

    result = {"game": args.game, "nonce": args.nonce, "digest": got["digest"],
              "computed": actual, "claimed": claimed, "match": match,
              "server_seed_hash": computed_hash}
    if expected_hash:
        result["seed_hash_expected"] = expected_hash
        result["seed_hash_match"] = hash_match

    ok = match and hash_match is not False
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"game      {args.game}")
        print(f"nonce     {args.nonce}")
        print(f"digest    {got['digest']}")
        print(f"computed  {actual:.2f}")
        print(f"claimed   {claimed:.2f}")
        if expected_hash:
            print(f"seed_hash {computed_hash}")
            print(f"expected  {expected_hash}")
            print(f"hash      {'MATCH' if hash_match else 'MISMATCH'}")
        print(f"result    {'MATCH' if ok else 'MISMATCH'}")
    if hash_match is False:
        print("error: server seed hash mismatch — SHA-256(server_seed) is %s, expected %s"
              % (computed_hash, expected_hash), file=sys.stderr)
    return 0 if ok else 2


def cmd_sim(args) -> int:
    if args.game == "dice":
        win_chance = args.win_chance if args.win_chance is not None else (1.0 - args.edge) / args.multiplier
        result = simulate_dice(win_chance, args.edge, args.rounds, args.seed)
    else:
        result = simulate_crash(args.edge, args.target, args.rounds, args.seed)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        for key in ("game", "rounds", "win_chance", "multiplier", "target", "wins",
                    "win_rate", "staked", "returned", "rtp", "theoretical_rtp"):
            if key in result:
                print(f"{key:<18}{result[key]}")
    return 0


def cmd_audit_batch(args) -> int:
    try:
        rows = load_batch(args.path)
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    report = verify_batch(rows, args.tolerance,
                          require_seed_hash=getattr(args, "require_seed_hash", False))
    hash_failed = (report["seed_hash_mismatched"] > 0
                   or (report["require_seed_hash"] and report["seed_hash_missing"] > 0))
    failed = bool(report["mismatched"] or hash_failed)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("rows        %d" % report["total"])
        print("matched     %d" % report["matched"])
        print("mismatched  %d" % report["mismatched"])
        print("unchecked   %d" % report["unchecked"])
        print("tolerance   %g" % report["default_tolerance"])
        print("seed hashes %d verified, %d mismatched, %d missing"
              % (report["seed_hash_verified"], report["seed_hash_mismatched"],
                 report["seed_hash_missing"]))
        for row in report["rows"]:
            if row["status"] == "mismatch":
                print("  mismatch  row %d  line %s  %s nonce=%d  computed=%.2f  expected=%.2f  delta=%+.2f"
                      % (row["row"], row["line"], row["game"], row["nonce"],
                         row["computed"], row["expected"], row["delta"]))
        for row in report["rows"]:
            if row["seed_hash_match"] is False:
                print("  hash mismatch  row %d  line %s  expected=%s  computed=%s"
                      % (row["row"], row["line"], row["seed_hash_expected"],
                         row["seed_hash_computed"]))
        if report["mismatched"] or report["seed_hash_mismatched"]:
            reasons = []
            if report["mismatched"]:
                reasons.append("%d of %d row(s) disagree with the formula"
                               % (report["mismatched"], report["total"]))
            if report["seed_hash_mismatched"]:
                reasons.append("%d seed hash(es) do not match SHA-256(server_seed)"
                               % report["seed_hash_mismatched"])
            print("RESULT      FAIL — " + "; ".join(reasons))
        elif report["require_seed_hash"] and report["seed_hash_missing"]:
            print("RESULT      FAIL — %d row(s) have no server_seed_hash and --require-seed-hash was given"
                  % report["seed_hash_missing"])
        elif report["seed_hash_verified"]:
            print("RESULT      PASS — every checked row matches the formula and every server seed hash matches")
        else:
            print("RESULT      PASS — every checked row matches the formula")
    return 1 if failed else 0


def cmd_stats(args) -> int:
    if args.path is not None:
        if args.server_seed or args.client_seed or args.count is not None:
            print("error: use either a batch file or --server-seed/--client-seed/--count",
                  file=sys.stderr)
            return 2
        try:
            rows = load_batch(args.path)
        except (OSError, ValueError) as exc:
            print("error: %s" % exc, file=sys.stderr)
            return 2
        rolls = []
        skipped = 0
        for row in rows:
            if row["game"] != "dice":
                skipped += 1
                continue
            rolls.append(round(dice_roll(digest_hex(row["server_seed"], row["client_seed"],
                                                    row["nonce"])), 2))
    else:
        if not args.server_seed or not args.client_seed or args.count is None:
            print("error: provide --server-seed, --client-seed and --count, or a batch file",
                  file=sys.stderr)
            return 2
        if args.count < 1:
            print("error: --count must be at least 1", file=sys.stderr)
            return 2
        rolls = [round(dice_roll(digest_hex(args.server_seed, args.client_seed, nonce)), 2)
                 for nonce in range(1, args.count + 1)]
        skipped = 0
    try:
        report = dice_stats(rolls)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    report["skipped_rows"] = skipped
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    print("dice uniformity — %d rolls" % report["n"])
    print("  %-12s %10s %10s" % ("bin", "observed", "expected"))
    for bucket in report["bins"]:
        print("  %-12s %10d %10.1f" % ("%.0f-%.0f" % (bucket["low"], bucket["high"]),
                                       bucket["observed"], bucket["expected"]))
    print()
    print("mean         %.4f" % report["mean"])
    print("stdev        %.4f" % report["stdev"])
    print("chi-squared  %.4f  (df=%d)" % (report["chi2"], report["df"]))
    print("p-value      %.6g" % report["p_value"])
    print("verdict      %s" % ("consistent with uniform at the 5% level"
                                if report["uniform_at_5pct"]
                                else "evidence against uniformity at the 5% level"))
    if skipped:
        print("skipped      %d non-dice row(s)" % skipped)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="verify.py",
        description="Verify HMAC-SHA256 provably fair rolls and estimate RTP.",
        epilog="Formulas are documented in README.md.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("selftest", help="run deterministic vectors")

    d = sub.add_parser("dice", help="compute dice rolls for a seed pair")
    d.add_argument("--server-seed", required=True)
    d.add_argument("--client-seed", required=True)
    d.add_argument("--nonce", type=int, default=1)
    d.add_argument("--count", type=int, default=1)
    d.add_argument("--json", action="store_true")
    d.set_defaults(func=cmd_dice)

    c = sub.add_parser("crash", help="compute crash points for a seed pair")
    c.add_argument("--server-seed", required=True)
    c.add_argument("--client-seed", required=True)
    c.add_argument("--nonce", type=int, default=1)
    c.add_argument("--count", type=int, default=1)
    c.add_argument("--edge", type=float, default=DEFAULT_EDGE)
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=cmd_crash)

    l = sub.add_parser("limbo", help="compute the limbo multiplier for a seed pair")
    l.add_argument("--server-seed", required=True)
    l.add_argument("--client-seed", required=True)
    l.add_argument("--nonce", type=int, default=1)
    l.add_argument("--count", type=int, default=1)
    l.add_argument("--edge", type=float, default=DEFAULT_EDGE)
    l.add_argument("--json", action="store_true")
    l.set_defaults(func=cmd_limbo)

    v = sub.add_parser("verify", help="check a claimed result")
    v.add_argument("--game", choices=GAMES, default="dice")
    v.add_argument("--server-seed", required=True)
    v.add_argument("--client-seed", required=True)
    v.add_argument("--nonce", type=int, default=1)
    v.add_argument("--claimed", type=float, required=True)
    v.add_argument("--edge", type=float, default=DEFAULT_EDGE)
    v.add_argument("--server-seed-hash", default=None,
                   help="expected SHA-256 hex digest of the server seed (the published commitment)")
    v.add_argument("--json", action="store_true")
    v.set_defaults(func=cmd_verify)

    s = sub.add_parser("sim", help="empirical RTP for a staking rule")
    s.add_argument("--game", choices=("dice", "crash"), default="dice")
    s.add_argument("--edge", type=float, default=DEFAULT_EDGE)
    s.add_argument("--rounds", type=int, default=100000)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--win-chance", type=float, default=None,
                   help="dice: probability of a win, e.g. 0.49")
    s.add_argument("--multiplier", type=float, default=2.0,
                   help="dice: payout used when --win-chance is omitted")
    s.add_argument("--target", type=float, default=2.0,
                   help="crash: auto cash out multiplier")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_sim)

    b = sub.add_parser("audit-batch", help="verify every row of a CSV/JSON/JSONL batch")
    b.add_argument("path", help="batch file, or - for stdin")
    b.add_argument("--tolerance", type=float, default=1e-9,
                   help="default absolute tolerance when a row has no tolerance column")
    b.add_argument("--require-seed-hash", action="store_true",
                   help="fail when a row has no server_seed_hash, instead of only counting it as missing")
    b.add_argument("--json", action="store_true")
    b.set_defaults(func=cmd_audit_batch)

    st = sub.add_parser("stats", help="chi-squared uniformity audit of dice rolls")
    st.add_argument("path", nargs="?", default=None,
                    help="batch file, or omit to generate rolls from a seed pair")
    st.add_argument("--server-seed")
    st.add_argument("--client-seed")
    st.add_argument("--count", type=int, default=None)
    st.add_argument("--json", action="store_true")
    st.set_defaults(func=cmd_stats)

    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "selftest":
        return selftest()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
