# ref-prediction-bot

Reference implementation of a prediction market trading bot for Polymarket.

## Architecture

```
Whale Tracking ──►┐
                   ├──► Signal Combiner ──► Executor ──► Telegram
AI Ensemble ──────►┘         │                │
                            ├─ Scoring       ├─ FOK orders
                            ├─ Kelly sizing  ├─ Paper mode
                            └─ Filters       └─ CLOB pricing
```

### Whale Tracking Pipeline

1. **Leaderboard refresh** (every 15 min) — polls Polymarket Data API for top traders by PnL
2. **Wallet monitoring** (every 30 sec) — checks each tracked wallet for new trades
3. **Consensus detection** — when 7+ whales with 60%+ agreement enter the same market, triggers a signal

### AI Probability Engine

Uses Claude Haiku in an **ensemble pattern**:
1. Makes 3 predictions at different temperatures (0.3, 0.5, 0.7)
2. Takes the **median** as the final estimate
3. Derives **confidence from variance** — low variance = high agreement = high confidence
4. Compares AI estimate to market price — the divergence is the estimated edge

### Signal Generation

Signals fire when BOTH whale consensus AND AI divergence exceed thresholds:
- **Composite scoring** (0-100): whale consensus (30 pts), AI divergence (30 pts), liquidity (20 pts), count + AI confidence (20 pts)
- **Position sizing**: Half-Kelly criterion capped at 5% of bankroll
- **Filters**: Dead markets (<10% or >90%), crypto short-term markets excluded

### Key CLOB/negRisk Gotchas

- Almost all active markets are **negRisk** — py-clob-client auto-detects
- **FOK orders at midpoint DON'T fill** — must price at effective ask
- **Price must be rounded to 2 decimals**
- Gamma API `condition_id` param is broken — use `slug` instead

## Stack

- Python 3.12, async throughout
- `py-clob-client` — Polymarket CLOB interaction
- `anthropic` — Claude AI predictions
- `httpx` — REST API calls (Gamma, Data API)
- `aiosqlite` — trade/signal/prediction persistence
- `structlog` — structured logging
- `python-telegram-bot` — alerts with approve/skip buttons
- `APScheduler` — periodic jobs
- `typer` — CLI

## Quick Start

```bash
git clone https://github.com/CShear/ref-prediction-bot.git
cd ref-prediction-bot
python -m venv .venv && source .venv/bin/activate
pip install -e .
cp .env.example .env
# Edit .env with your credentials
python -m pmbot.cli run
```

## Backtesting Methodology

The bot includes infrastructure for backtesting signal quality:
1. Store all signals with timestamps and market prices
2. Track market resolution outcomes
3. Compare signal direction vs actual outcome
4. Compute win rate, ROI, and optimal threshold tuning

Key insight: evaluate at multiple thresholds (edge, confidence, whale count) and find the combination that maximizes risk-adjusted return.

## License

MIT
