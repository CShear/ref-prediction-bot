"""Message formatting for Telegram alerts."""

from pmbot.data.models import TradingSignal, ExecutedTrade, DailyReport


def format_trading_alert(signal: TradingSignal) -> str:
    """Format a trading signal as a Telegram message."""
    if signal.confidence_score >= 80:
        header = "STRONG SIGNAL"
    elif signal.confidence_score >= 60:
        header = "TRADING SIGNAL"
    else:
        header = "WEAK SIGNAL"

    edge_pct = signal.expected_edge * 100

    msg = (
        f"--- {header} ---\n\n"
        f"Market: {signal.market_question}\n"
        f"https://polymarket.com/event/{signal.market_slug}\n\n"
        f"Current Price: {signal.current_price:.1%}\n"
        f"Recommended: BUY {signal.recommended_side}\n\n"
        f"AI Analysis:\n"
        f"  Estimated Prob: {signal.ai_probability:.1%}\n"
        f"  Edge: {edge_pct:+.1f} pp\n"
        f"  Reasoning: {signal.ai_reasoning[:200]}\n\n"
        f"Whale Consensus:\n"
        f"  {signal.whale_count} whales on {signal.recommended_side}"
        f" ({signal.whale_consensus_pct:.0%})\n\n"
        f"Confidence: {signal.confidence_score:.0f}/100\n"
        f"Suggested Size: ${signal.suggested_position_size:.0f}\n\n"
        f"Expires in {_minutes_left(signal)} min"
    )
    return msg


def _minutes_left(signal: TradingSignal) -> int:
    from datetime import datetime
    if signal.expires_at:
        delta = signal.expires_at - datetime.utcnow()
        return max(0, int(delta.total_seconds() / 60))
    return 30


def format_execution_confirmation(trade: ExecutedTrade) -> str:
    """Format trade execution confirmation."""
    mode = "PAPER TRADE" if trade.paper_trade else "TRADE EXECUTED"
    price_str = f"${trade.executed_price:.4f}" if trade.executed_price else "pending"
    return (
        f"--- {mode} ---\n\n"
        f"Market: {trade.market_question}\n"
        f"Side: BUY {trade.side}\n"
        f"Size: ${trade.size:.2f}\n"
        f"Price: {price_str}\n"
        f"Status: {trade.status}\n"
        f"ID: {trade.trade_id}"
    )


def format_daily_report(report: DailyReport) -> str:
    """Format daily performance report."""
    win_rate = f"{report.win_rate:.0%}" if report.win_rate is not None else "N/A"
    brier = f"{report.brier_score:.4f}" if report.brier_score is not None else "N/A"
    return (
        f"--- DAILY REPORT ({report.date}) ---\n\n"
        f"Signals: {report.signals_generated} generated, "
        f"{report.signals_approved} approved, {report.signals_skipped} skipped\n"
        f"Trades: {report.trades_executed}\n"
        f"P&L: ${report.total_pnl:+.2f}\n"
        f"Volume: ${report.total_volume:.2f}\n"
        f"Win Rate: {win_rate}\n"
        f"Bankroll: ${report.current_bankroll:.2f}\n"
        f"Open Positions: {report.open_positions}\n"
        f"Brier Score: {brier}"
    )


def format_trade_resolution(trade: dict) -> str:
    """Format a trade resolution notification."""
    outcome = trade["outcome"]
    pnl = trade["pnl"]
    icon = "WIN" if outcome == "won" else "LOSS"
    entry = trade["entry_price"]
    edge = trade.get("expected_edge", 0)
    mode = "PAPER" if trade.get("paper_trade") else "LIVE"

    return (
        f"--- {mode} TRADE {icon} ---\n\n"
        f"Market: {trade['market_question'][:80]}\n"
        f"Side: BUY {trade['side']}\n"
        f"Entry: {entry:.3f} | Size: ${trade['size']:.2f}\n"
        f"Result: {outcome.upper()} | P&L: ${pnl:+.2f}\n"
        f"Edge claimed: {edge:+.1%} | Conf: {trade.get('confidence_score', 0):.0f}"
    )


def format_resolution_summary(resolved: list[dict]) -> str:
    """Format a batch resolution summary."""
    wins = [t for t in resolved if t["outcome"] == "won"]
    losses = [t for t in resolved if t["outcome"] == "lost"]
    total_pnl = sum(t["pnl"] for t in resolved)
    live = [t for t in resolved if not t.get("paper_trade")]
    paper = [t for t in resolved if t.get("paper_trade")]

    lines = [f"--- RESOLUTIONS ({len(resolved)} trades) ---\n"]
    if live:
        live_pnl = sum(t["pnl"] for t in live)
        lines.append(f"Live: {len(live)} trades, P&L: ${live_pnl:+.2f}")
    if paper:
        paper_pnl = sum(t["pnl"] for t in paper)
        lines.append(f"Paper: {len(paper)} trades, P&L: ${paper_pnl:+.2f}")
    lines.append(f"Wins: {len(wins)} | Losses: {len(losses)} | Net: ${total_pnl:+.2f}")
    return "\n".join(lines)


def format_daily_insights(stats: dict) -> str:
    """Format daily report with performance insights."""
    lines = [f"--- DAILY REPORT ({stats['date']}) ---\n"]

    # Today's activity
    lines.append(f"Signals: {stats.get('signals_today', 0)}")
    lines.append(f"Trades today: {stats.get('trades_today', 0)}")
    if stats.get("pnl_today") is not None:
        lines.append(f"P&L today: ${stats['pnl_today']:+.2f}")

    # Overall performance
    lines.append(f"\n-- All-Time ({stats.get('mode', 'paper')}) --")
    total = stats.get("total_trades", 0)
    resolved = stats.get("resolved_trades", 0)
    wins = stats.get("wins", 0)
    losses = stats.get("losses", 0)
    lines.append(f"Total trades: {total} ({resolved} resolved, {total - resolved} open)")
    if resolved > 0:
        wr = wins / resolved * 100
        lines.append(f"Win rate: {wins}W / {losses}L ({wr:.0f}%)")
    lines.append(f"Total P&L: ${stats.get('total_pnl', 0):+.2f}")
    lines.append(f"Total volume: ${stats.get('total_volume', 0):.2f}")

    # Bankroll
    bankroll = stats.get("bankroll", 0)
    pnl = stats.get("total_pnl", 0)
    lines.append(f"Bankroll: ${bankroll:.2f} (started ${stats.get('initial_bankroll', bankroll):.0f})")

    # Open positions
    open_count = stats.get("open_positions", 0)
    open_exposure = stats.get("open_exposure", 0)
    if open_count:
        lines.append(f"Open: {open_count} positions, ${open_exposure:.2f} exposed")

    # Insights
    insights = stats.get("insights", [])
    if insights:
        lines.append("\n-- Insights --")
        for insight in insights:
            lines.append(f"- {insight}")

    return "\n".join(lines)


def format_whale_entries(entries: list[dict], our_side: str, our_price: float) -> str:
    """Format whale entry details for a market.

    Shows each whale's latest trade with price comparison to our entry.
    """
    if not entries:
        return ""

    from datetime import datetime

    lines = ["-- Whale Entries --"]
    # Filter to whales on same side as our trade
    same_side = []
    other_side = []
    for e in entries:
        outcome = e["outcome"].upper()
        side = e["side"].upper()
        # Normalize: BUY YES / SELL NO = YES side, BUY NO / SELL YES = NO side
        if (side == "BUY" and outcome in ("YES", "Y")) or (side == "SELL" and outcome in ("NO", "N")):
            whale_side = "YES"
        elif (side == "BUY" and outcome in ("NO", "N")) or (side == "SELL" and outcome in ("YES", "Y")):
            whale_side = "NO"
        else:
            whale_side = "YES" if side == "BUY" else "NO"

        if whale_side == our_side.upper():
            same_side.append(e)
        else:
            other_side.append(e)

    # Show whales on our side (most relevant)
    for e in same_side[:6]:
        name = e["username"][:14]
        price = e["price"]
        ts = e["timestamp"]
        count = e.get("trade_count", 1)
        # Time ago
        try:
            dt = datetime.fromisoformat(ts)
            delta = datetime.utcnow() - dt
            hours = delta.total_seconds() / 3600
            if hours < 1:
                ago = f"{int(delta.total_seconds() / 60)}m ago"
            elif hours < 24:
                ago = f"{hours:.0f}h ago"
            else:
                ago = f"{hours / 24:.0f}d ago"
        except (ValueError, TypeError):
            ago = ts[:10] if ts else "?"

        # Price comparison
        diff = our_price - price
        if abs(diff) < 0.005:
            cmp = "="
        elif diff > 0:
            cmp = f"+{diff:.2f}"
        else:
            cmp = f"{diff:.2f}"

        lines.append(f"  {name:14s} @ {price:.3f} ({ago}, {count}x) [{cmp}]")

    if other_side:
        lines.append(f"  ({len(other_side)} whale(s) on other side)")

    return "\n".join(lines)


def format_status(bankroll: float, exposure: float, open_count: int) -> str:
    """Format current status message."""
    from pmbot.config import settings
    mode = "Paper" if settings.enable_paper_trading else "Live"
    return (
        f"--- BOT STATUS ---\n\n"
        f"Bankroll: ${bankroll:.2f}\n"
        f"Exposure: ${exposure:.2f} ({exposure/bankroll*100:.1f}%)\n"
        f"Open Positions: {open_count}\n"
        f"Mode: {mode}"
    )
