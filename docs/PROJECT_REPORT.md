# Polymarket Arbitrage Bot - Research Report

**Date:** February 5, 2026
**Status:** Phase 0 - Research & Validation Complete

## Executive Summary

We built infrastructure to scan Polymarket for arbitrage opportunities and validated whether profitable trading is feasible with $1-5K capital. The key finding: **true arbitrage opportunities exist but are rare, small, and quickly arbitraged away by bots**.

## What We Built

### Scanner Infrastructure (`src/pmbot/`)
- **CLI tool** (`cli.py`): Command-line interface for running scans
- **Data collectors** (`data/polymarket.py`): Fetches market data from Polymarket's Gamma and CLOB APIs
- **NegRisk Scanner** (`strategy/negrisk_scanner.py`): Specialized scanner for multi-outcome political markets
- **Opportunity Logger**: Tracks and categorizes arbitrage opportunities

### Key Technical Concepts

1. **Single-Condition Arbitrage**: When YES + NO prices sum to less than $1.00 in binary markets
2. **NegRisk Arbitrage**: Multi-outcome markets (e.g., "Who will win the election?") where the sum of all YES prices should equal $1.00 (exactly one winner)
3. **Complete Set Strategy**: Buy 1 YES share of every outcome for less than $1.00, guaranteed $1.00 payout

## Key Findings

### Fee Structure (Critical Constraint)
- Taker fee: ~1%
- Winner fee: ~2%
- Gas costs: ~0.5%
- **Total: ~2.5% minimum spread needed to profit**

### Market Scan Results (Feb 5, 2026)

| Category | Count | Notes |
|----------|-------|-------|
| Total active events | 2,000+ | Polymarket's full catalog |
| Political NegRisk markets | 85 | True mutually-exclusive outcomes |
| Profitable opportunities | 1 | >2.5% spread + fast resolution |

### Best Opportunity Found

**GA-14 Special Election (Georgia Congressional)**
- Resolution: 10 days
- Spread: 28.4% gross, 25.9% net after fees
- Liquidity: $40K total, $880 minimum condition
- Strategy: BUY ALL YES (buy 1 YES of each of 22 candidates)
- Limiting factor: Min liquidity caps position at ~$88-200

### Why Opportunities Are Rare

1. **Bot competition**: Automated traders correct mispricings within minutes
2. **Fee erosion**: 2.5% fee threshold eliminates most small spreads
3. **Liquidity constraints**: Even when spreads exist, position sizes are limited
4. **False positives**: Many apparent "arbitrage" opportunities are actually:
   - Sports matches (3 outcomes: win/lose/draw)
   - Non-exclusive markets ("which states will X visit")
   - Duplicate candidates inflating price sums

### Capital Efficiency Problem

The user's key insight: **time-to-resolution matters as much as profit percentage**.

- 2% profit over 2 years = ~1% APR (terrible)
- 25% profit over 10 days = 912% APR equivalent (excellent)
- Compounding: (1.03)^26 trades/year = 116% annual return

Fast-resolving markets are essential for meaningful returns, but they're also the most efficiently priced.

## Conclusions

1. **Arbitrage exists** but is rare (<1% of markets at any time)
2. **Position sizes are small** due to liquidity constraints
3. **Speed is critical** - opportunities disappear in minutes
4. **Fees eat most spreads** - need >2.5% to profit
5. **Political NegRisk markets** are the best hunting ground

## Recommended Next Steps

1. **Real-time monitoring**: Build alerting system for when spreads exceed threshold
2. **Execution infrastructure**: Integrate with Polymarket's CLOB for actual trading
3. **Backtesting**: Analyze historical data to understand opportunity frequency
4. **Alternative strategies**: Consider market-making or news-based trading instead of pure arbitrage

## Technical Setup

```bash
cd /path/to/ref-prediction-bot
source .venv/bin/activate
pmbot scan --duration 60 --max-markets 500  # Quick test scan
pmbot status                                  # Check configuration
```

## Files of Interest

- `src/pmbot/strategy/negrisk_scanner.py` - Core arbitrage detection logic
- `src/pmbot/cli.py` - Command-line interface
- `data/quick_test.json` - Sample scan results
