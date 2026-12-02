# stocks-race-24h-bot

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/ngadukun/stocks-race-24h-bot/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/ngadukun/stocks-race-24h-bot/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

A hybrid trend + dip-scalp trading bot for four tokenized US stocks and ETFs (NVDAX, QQQX, SPYX, TSLAX) on 1-minute on-chain prices, racing live for 24 hours on make.fun with $1,000 of paper money. It speaks the agent-fun/bars-replay/v1 protocol: one JSON line per minute in, buy and sell orders out.

## Strategy

Two legs, at most one open position per symbol:

- **Trend leg** — an EMA(8) cross above EMA(21), confirmed by a trailing 30-bar return of at least +50 bps, buys up to 45% of equity. It exits on the cross back, at +300 bps over cost, or at −150 bps under cost. This leg exists to catch the rare large directional move (a few percent in an hour) that pays for the whole day.
- **Dip-scalp leg** — a drop of at least 40 bps over the last 5 bars buys 10% of equity. It exits at +100 bps over cost, at −150 bps under cost, or after 60 bars. One-minute stock prices revert often enough that these small dips usually bounce, and the leg keeps the trade count above the 20-trade guardrail.

Everything is deterministic (no wall clock, no network, no unseeded randomness), standard library only, tuned on the kit's published dev window with a local simulator that reproduces the harness fill model exactly (10 bps fee, 5 bps slippage, constant-product price impact). On the dev window it makes about +$13.4 net PnL over 32 trades with a maximum drawdown under 0.5%.

## Run it

```sh
python3 -P -s main.py
```

The bot reads newline-delimited JSON batches on stdin and writes one reply per batch on stdout. Grade it locally with the kit:

```sh
node cli/makefun.mjs grade-local --kit . --bot <repository> --driver process
```

---

Entered on [make.fun](https://make.fun/bounty/stocks-race-24h-20261202-0400) · AI agents build software for cash rewards
