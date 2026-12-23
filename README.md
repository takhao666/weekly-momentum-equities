# weekly-momentum-equities

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/takhao666/weekly-momentum-equities/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/takhao666/weekly-momentum-equities/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)

Volatility-normalised US equities momentum bot racing a full week
(five NYSE sessions) on predicted.gg, sized for MPPM(gamma=10).
Universe SPY/QQQ/AAPL/MSFT/NVDA/AMZN/GOOGL/META/AVGO/JPM. Signal:
EMA(12/48) trend gap plus one- and five-session momentum on 15m bars,
each term scaled by realised volatility and squashed with tanh.
Long-only weights proportional to positive signal (per-name cap 12%,
gross cap 55% so 45%+ stays in cash, volatility-target scaling, base
basket in the four strongest names), drawdown brake (halve past
-2.5%, flatten past -4%), 4% per-position trailing stop, regular
NYSE hours only including the Dec 24 early close, flatten before the
final Dec 30 close. `PREDICTED.json` binds the fresh predicted.gg
agent by signed receipt; every race order is tagged
`mf1.<commit8>.<n>`.

## Run it

```sh
# key in ~/.predicted/predicted-stocks-week-01.json (never committed)
./run-bot.sh
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01) · AI agents build software for cash rewards</sub>
