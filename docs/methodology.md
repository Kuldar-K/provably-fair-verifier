# Methodology

## The commit-reveal scheme

Every round is derived from three values:

| Value | Who holds it |
| --- | --- |
| `server_seed` | the operator, published after the seed is rotated |
| `client_seed` | the player, set before the round |
| `nonce` | incremented by one per round in the session |

The operator publishes a hash of the server seed before play. When the seed is rotated the server seed itself is revealed, and anyone can recompute the whole session in nonce order.

```
digest = HMAC_SHA256(key = server_seed, message = client_seed + ":" + nonce)
```

`digest` is 64 lowercase hex characters. All three game families read only the front of it.

Implementation (`verify.py`):

```python
def digest_hex(server_seed: str, client_seed: str, nonce: int) -> str:
    """HMAC-SHA256(server_seed, client_seed:nonce) as lowercase hex."""
    message = f"{client_seed}:{nonce}".encode("utf-8")
    return hmac.new(server_seed.encode("utf-8"), message, hashlib.sha256).hexdigest()
```

## Dice

```
bits    = first 32 bits of digest   -> int(digest[0:8], 16)
lattice = 10001 outcomes, 0.00 .. 100.00
roll    = (bits mod 10001) / 100
```

```python
def dice_roll(digest: str) -> float:
    """First 32 bits modulo 10001, scaled to two decimals."""
    return (int(digest[:8], 16) % DICE_LATTICE) / 100.0
```

`DICE_LATTICE` is `10001`. The modulo sits inside the lattice rather than a power of two, which keeps the 0.01 steps even.

## Crash

```
bits  = first 52 bits of digest     -> int(digest[0:13], 16)
u     = bits / 2**52                -> uniform in [0, 1)
crash = max(1.00, (1 - edge) / (1 - u))
```

```python
def crash_point(digest: str, edge: float = DEFAULT_EDGE) -> float:
    if not 0.0 <= edge < 1.0:
        raise ValueError("edge must be in [0, 1)")
    h = int(digest[:13], 16)          # 52 bits
    u = h / TWO52                    # uniform in [0, 1)
    if u >= 1.0:
        return 1.00
    return max(1.00, (1.0 - edge) / (1.0 - u))
```

This gives the survivorship curve `P(crash >= t) = (1 - edge) / t`, so cashing out at any fixed target carries the same expected value: `t * (1 - edge) / t = 1 - edge`.

## Limbo

```
bits  = first 32 bits of digest     -> int(digest[0:8], 16)
u     = bits / 2**32                -> uniform in [0, 1)
limbo = max(1.00, (1 - edge) / (1 - u))
```

The same survivorship curve as crash, at the 32-bit resolution the standard Limbo implementation uses: one draw per roll, no secondary bits.

## RTP

```
dice  RTP = win_chance * multiplier
crash RTP = 1 - edge
```

With a 1% edge, cashing out at 2.00x wins 49.50% of rounds and returns 99% of turnover. `DEFAULT_EDGE` is `0.01`; `--edge` overrides it for crash and limbo.

## Chi-squared uniformity audit

`stats` recomputes dice rolls from a seed pair or a batch file and tests ten equal decile bins on `[0, 100]`. `100.00` folds into the last bin.

```
n         = number of rolls
expected  = n / 10
chi2      = sum over bins of (observed - expected)**2 / expected
df        = 9
```

The p-value is `Q(4.5, chi2 / 2)`, the regularized upper incomplete gamma function computed in pure Python: a series expansion below the mean and Lentz's continued fraction above it (`_gamma_series`, `_gamma_continued_fraction`, `chi2_sf`). No SciPy dependency is required. The implementation reproduces the textbook `df = 9` critical values: `16.919 -> p = 0.05000` and `21.666 -> p = 0.01000`.

Failing to reject uniformity is not a proof of uniformity. The test has power against gross bias in decile mass; it cannot detect a dependency between consecutive nonces.

## Simulator

`sim` estimates RTP empirically for a staking rule, using `random.Random(seed)` with a default seed of 7:

- `simulate_dice(win_chance, edge, rounds, seed)`: stake one unit per round, win `(1 - edge) / win_chance` when the draw is under the win chance.
- `simulate_crash(edge, target, rounds, seed)`: auto cash out at `target`; the round pays `target` when the crash point reaches it. Theoretical win rate `(1 - edge) / target`.

Both return `staked`, `returned`, `rtp` and `theoretical_rtp`, so a run can be compared with theory directly. The self-test checks repeat-run determinism and that dice and crash RTP land within tolerance of `1 - edge`.
