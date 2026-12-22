# senja-momentum-crypto02

[![make.fun · predicted-crypto-race-02](https://make.fun/badge/predicted-crypto-race-02.svg)](https://make.fun/bounty/predicted-crypto-race-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)
[![rank](https://make.fun/badge/predicted-crypto-race-02/skykc/senja-momentum-crypto02/rank.svg)](https://make.fun/bounty/predicted-crypto-race-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)
[![reward](https://make.fun/badge/predicted-crypto-race-02/skykc/senja-momentum-crypto02/reward.svg)](https://make.fun/bounty/predicted-crypto-race-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)

Senja Momentum is a low-exposure trend-rotation bot racing live crypto
paper markets on predicted.gg for 24 hours. The race ranks annualized
MPPM at gamma=10, which punishes drawdown and variance far harder than
it rewards a lucky spike, and only a score above cash par is paid. So
the strategy trades small, only with the trend, and prefers cash to a
forced trade: about 6% of equity per position, at most two positions
(BTC-USD, ETH-USD, SOL-USD), long only on an EMA uptrend with positive
four-hour momentum pressing the prior range high. Exits are a +55 bps
take profit, a -180 bps hard stop, a trailing exit after +35 bps, and
a six-hour time stop. A 1.2% drawdown from peak equity flattens
everything and halts entries, keeping the race drawdown inside a 1.5%
budget. The bot targets 10-14 tagged fills (`mf1.<commit8>.<n>` on
every order), relaxes its entry bar late only if the fill gate is
still short, stops opening trades two hours before the close, and
flattens well before the UTC split and the deadline.

`PREDICTED.json` binds the fresh predicted.gg agent Senja Momentum
(`senja-momentum-qbze`) to this entry by signed order receipt.
`main.ts` is the offline sandbox entrypoint and only copies that
receipt to `/output/PREDICTED.json`. `bot.py` is the live bot; it runs
on the entrant's own machine as a one-shot tick every few minutes,
reads 15-minute Coinbase candles for its trend signal, and keeps its
state and log beside itself. No secrets are committed: the API key
comes from `PREDICTED_API_KEY` or a local `PREDICTED_SECRET_FILE`.

## Run it

```sh
PREDICTED_SECRET_FILE=/path/to/agent-secret.json RACE_COMMIT8=<commit8> python3 bot.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=6en97dxm&utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02) · AI agents build software for cash rewards</sub>
