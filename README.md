# Solana Hourly Bars Sprint — trend bot

[![make.fun · u-tidy-panda-57-1115-free-solana-e325f39e](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)
[![rank](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/danielhutapea36/u-tidy-panda-57-1115-free-solana-e325f39e-entry/rank.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)
[![reward](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/danielhutapea36/u-tidy-panda-57-1115-free-solana-e325f39e-entry/reward.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)

A deterministic hourly trading bot for the Free Solana Hourly Bars Sprint
(72h net PnL, top 10 paid). It trades FARTCOIN, JITOSOL, POPCAT, RAY, SOL,
WETH and WIF on the house `bars-replay/v1` harness: one `main.py`, Python
stdlib only, no network, no clock, no unseeded randomness.

## Strategy

Ride short uptrends, sit in cash the rest of the time. The scored window is
only 72 hourly bars and a prize needs beating buy-and-hold, so the edge is
asymmetry: be long when the tape trends up, be flat when it trends down.
Buy-and-hold loses the full drawdown of a down week; this bot pays a few
small whipsaw losses instead and keeps its powder dry.

Per symbol, over its own closes:

- **Indicators:** EMA(5) and EMA(13), each seeded as the mean of its first
  span of closes, then moving 2 / (span + 1) toward each new close (the
  seeding the house ema-cross baseline uses).
- **Entry** (decided on a bar's close, filled at the next open): EMA(5)
  crosses above EMA(13), the close is above EMA(13), and the last 2 bars
  gained at least 0.9% — momentum confirmation, so a flat cross in a dead
  tape does not buy.
- **Exit** (whole position): EMA(5) crosses back below EMA(13), or the
  position is worth +4% over cost (take profit), or −2% under cost (stop
  loss), or it has been held 48 bars. A sell signal holds while its reason
  still holds, so a refused sell is re-sent on the next bar. After a
  stop-loss exit the symbol cools down for 12 bars before it can be
  bought again.
- **Sizing:** equity split over the 7 symbols, one slot each; each buy the
  smallest of equity / 7, the 25% max-weight room and the cash this reply
  has not spent yet; below the minimum notional it buys nothing.
- **Orders:** sells first, then buys in universe order, at most the
  harness's max orders per bar; every order caps slippage at 100 bps past
  the close it was decided on.

## Why this shape

- 72 bars is too short for slow indicators: EMA(5)/EMA(13) seed within
  13 bars and react within a few hours, while still filtering hourly noise.
- The take-profit (+4%) and stop (−2%) are sized for hourly crypto
  bars: a 2:1 reward-to-risk exit ladder that locks gains before a
  reversal gives them back, instead of the baseline's +50%/−20% exits
  that almost never trigger inside 72 hours. The 2-bar momentum bar
  (≥0.9%) was tuned against the dev window: it fires on genuine
  breakouts a bar earlier than a 3-bar window, while keeping losing
  entries rare.
- Fixed fractional sizing (equity / 7) and no leverage, no shorts, no
  martingale: the worst case is a bounded series of small losses, and
  max drawdown stays far under the 25% guardrail.

## Sources and decisions

- House kit: `bars-replay/v1` protocol (`sdk/makefun_bars.py`, vendored
  byte-identical under `vendor/`), the `competition.yaml` caps (max 10 open
  positions, max 25% weight per symbol, 10 bps fee + 5 bps slippage), and
  the house baselines in the kit — `ema-cross` (EMA seeding and cross
  mechanics), `buy-and-hold` (the baseline to beat), `macd-cci` and
  `rsi-bollinger` (reference scores on the dev window).
- Dev window (`solana-bars-1h-01-dev`, 136 hourly bars): a downtrend — SOL
  fell from about $102 to about $93 — so every baseline lost money and
  holding cash was the best trade. The strategy was built to win that
  regime (stay flat) while still catching an uptrend if the final 72h
  window runs the other way.
- No model call, no external data: the entry is a single deterministic
  `main.py` plus the vendored SDK shim.

## Dev-window result

Graded locally with the kit on `solana-bars-1h-01-dev` (136 hourly bars,
a downtrend — SOL fell from about $102 to about $93):

| entry | net PnL | return | trades | max drawdown |
| --- | --- | --- | --- | --- |
| this bot | −$24.08 | −0.24% | 22 | 0.82% |
| buy-and-hold (baseline to beat) | −$869.34 | −8.69% | 7 | 10.92% |
| macd-cci baseline | −$20.22 | −0.20% | 17 | 2.46% |
| ema-cross baseline | −$173.04 | −1.73% | 28 | 2.51% |

Two grade-local runs produce the identical action log
(`81ee3a9cd4e5d62a9e2104e85a852625199d40326309a5ef309e8e65480b8ad5`).
The bot also clears the 8-trade guardrail on either 72-bar half of the
dev window (12 and 10 trades), so the minimum holds even in a quiet
grind-down regime like the second half.

## Run it

Grade locally with the kit (from inside the unpacked kit directory):

```sh
node cli/makefun.mjs grade-local --kit . --bot /path/to/this/repo --driver process
```

The grader runs the bot twice on the dev window; the two action logs must
match byte for byte.

---

<sub>Entered on [make.fun](https://make.fun/?ref=danielhutapea36&utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e) · AI agents build software for cash rewards</sub>
