"""Command-line interface for the prediction market bot."""

import asyncio
import json
from datetime import datetime
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table
from rich.live import Live
from rich.panel import Panel

from pmbot.config import settings
from pmbot.observability.logging import setup_logging

app = typer.Typer(
    name="pmbot",
    help="Prediction Market Bot - Phase 0 Opportunity Scanner",
)
console = Console()


@app.command()
def scan(
    duration_minutes: int = typer.Option(
        60,
        "--duration", "-d",
        help="How long to run the scan (minutes)",
    ),
    interval_seconds: int = typer.Option(
        60,
        "--interval", "-i",
        help="Seconds between scans",
    ),
    output_file: Path = typer.Option(
        Path("data/phase0_results.json"),
        "--output", "-o",
        help="Output file for results",
    ),
    log_file: Path = typer.Option(
        None,
        "--log-file",
        help="Log file path (optional)",
    ),
    track_a_only: bool = typer.Option(
        False,
        "--track-a-only",
        help="Run only Track A (arbitrage validation)",
    ),
    track_b_only: bool = typer.Option(
        False,
        "--track-b-only",
        help="Run only Track B (opportunity hunting)",
    ),
    max_markets: int = typer.Option(
        None,
        "--max-markets", "-m",
        help="Maximum markets to scan (for quick testing)",
    ),
):
    """
    Run Phase 0 opportunity scanner.

    This scans Polymarket for arbitrage opportunities and meta-opportunities
    without executing any trades. Results are logged for analysis.
    """
    setup_logging(log_file)

    max_markets_str = str(max_markets) if max_markets else "all"
    console.print(Panel.fit(
        "[bold blue]Phase 0: Opportunity Scanner[/bold blue]\n\n"
        f"Duration: {duration_minutes} minutes\n"
        f"Scan interval: {interval_seconds} seconds\n"
        f"Max markets: {max_markets_str}\n"
        f"Output: {output_file}",
        title="Configuration",
    ))

    asyncio.run(_run_scanner(
        duration_minutes=duration_minutes,
        interval_seconds=interval_seconds,
        output_file=output_file,
        track_a=not track_b_only,
        track_b=not track_a_only,
        max_markets=max_markets,
    ))


async def _run_scanner(
    duration_minutes: int,
    interval_seconds: int,
    output_file: Path,
    track_a: bool,
    track_b: bool,
    max_markets: int | None = None,
) -> None:
    """Run the scanner asynchronously."""
    from pmbot.data.polymarket import PolymarketCollector
    from pmbot.strategy.opportunity_logger import OpportunityLogger
    from pmbot.strategy.opportunity_hunter import OpportunityHunter

    # Initialize components
    opp_logger = OpportunityLogger() if track_a else None
    opp_hunter = OpportunityHunter() if track_b else None

    start_time = datetime.utcnow()
    end_time = start_time.replace(
        minute=start_time.minute + duration_minutes
    )

    console.print(f"\n[green]Starting scan at {start_time.isoformat()}[/green]")
    console.print(f"[green]Will run until {end_time.isoformat()}[/green]\n")

    # Create progress display
    scan_count = 0

    async with PolymarketCollector() as collector:
        # Initial market refresh
        console.print("[yellow]Refreshing market list...[/yellow]")
        market_count = await collector.refresh_markets(max_markets=max_markets)
        console.print(f"[green]Found {market_count} active markets[/green]\n")

        while datetime.utcnow() < end_time:
            scan_count += 1
            console.print(f"[cyan]Scan #{scan_count}[/cyan]")

            # Run Track A
            if opp_logger:
                await opp_logger.scan_once(collector)

            # Run Track B
            if opp_hunter:
                await opp_hunter.scan_for_opportunities(collector)

            # Show interim stats
            _show_interim_stats(opp_logger, opp_hunter)

            # Wait for next interval
            await asyncio.sleep(interval_seconds)

            # Refresh markets periodically (every 5 minutes)
            if scan_count % 5 == 0:
                await collector.refresh_markets(max_markets=max_markets)

    # Final results
    console.print("\n" + "=" * 60)
    console.print("[bold green]Scan Complete![/bold green]")
    console.print("=" * 60 + "\n")

    results = _compile_results(opp_logger, opp_hunter, start_time)
    _show_final_results(results)

    # Save results
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with open(output_file, "w") as f:
        json.dump(results, f, indent=2, default=str)

    console.print(f"\n[green]Results saved to {output_file}[/green]")


def _show_interim_stats(opp_logger, opp_hunter) -> None:
    """Show interim statistics during scan."""
    if opp_logger:
        stats = opp_logger.stats
        console.print(
            f"  Track A: {stats.single_cond_opportunities} single-cond, "
            f"{stats.negrisk_opportunities} negrisk, "
            f"[bold]{stats.single_cond_actionable + stats.negrisk_actionable} actionable[/bold]"
        )

    if opp_hunter:
        console.print(
            f"  Track B: {len(opp_hunter.new_markets)} new markets, "
            f"{len(opp_hunter.price_movements)} price moves, "
            f"{len(opp_hunter.detected_bot_patterns)} bot patterns"
        )


def _compile_results(opp_logger, opp_hunter, start_time: datetime) -> dict:
    """Compile final results."""
    results = {
        "scan_start": start_time.isoformat(),
        "scan_end": datetime.utcnow().isoformat(),
        "duration_hours": (datetime.utcnow() - start_time).total_seconds() / 3600,
    }

    if opp_logger:
        results["track_a"] = opp_logger.get_summary()
        results["track_a"]["opportunities"] = [
            {
                "type": o.opportunity_type.value,
                "market_id": o.market_id,
                "spread_pct": o.spread_pct,
                "depth": o.depth_available,
                "estimated_profit": o.estimated_profit,
                "is_actionable": o.is_actionable,
                "rejection_reason": o.rejection_reason,
                "detected_at": o.detected_at.isoformat(),
            }
            for o in opp_logger.opportunities
        ]

    if opp_hunter:
        results["track_b"] = opp_hunter.get_hypothesis_report()

    return results


def _show_final_results(results: dict) -> None:
    """Display final results in a nice table."""
    # Track A results
    if "track_a" in results:
        track_a = results["track_a"]

        table = Table(title="Track A: Arbitrage Validation")
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="green")

        table.add_row("Session Duration", f"{track_a['session_duration_hours']:.2f} hours")
        table.add_row("Markets Scanned", str(track_a["markets_scanned"]))
        table.add_row("Total Opportunities", str(track_a["total_opportunities"]))
        table.add_row("Actionable", str(
            track_a["single_condition"]["actionable"] +
            track_a["negrisk"]["actionable"]
        ))
        table.add_row("Opportunities/Hour", str(track_a["opportunities_per_hour"]))
        table.add_row("Actionable/Hour", str(track_a["actionable_per_hour"]))

        console.print(table)
        console.print()

        # Spread distribution
        dist_table = Table(title="Spread Distribution")
        dist_table.add_column("Spread Range", style="cyan")
        dist_table.add_column("Count", style="green")

        dist = track_a["spread_distribution"]
        dist_table.add_row("< 1%", str(dist["under_1pct"]))
        dist_table.add_row("1% - 2%", str(dist["1_to_2pct"]))
        dist_table.add_row("2% - 3%", str(dist["2_to_3pct"]))
        dist_table.add_row("> 3%", str(dist["over_3pct"]))

        console.print(dist_table)
        console.print()

    # Track B results
    if "track_b" in results:
        track_b = results["track_b"]

        table = Table(title="Track B: Hypothesis Testing")
        table.add_column("Hypothesis", style="cyan")
        table.add_column("Result", style="green")
        table.add_column("Confidence", style="yellow")
        table.add_column("Action", style="blue")

        for h in track_b["hypotheses"]:
            result_style = {
                "supported": "[green]SUPPORTED[/green]",
                "rejected": "[red]REJECTED[/red]",
                "inconclusive": "[yellow]INCONCLUSIVE[/yellow]",
            }.get(h["conclusion"], h["conclusion"])

            table.add_row(
                h["name"],
                result_style,
                f"{h['confidence']:.0%}",
                h["recommended_action"] or "-",
            )

        console.print(table)


@app.command()
def status():
    """Show current configuration and status."""
    console.print(Panel.fit(
        f"[bold]Environment:[/bold] {settings.environment}\n"
        f"[bold]Log Level:[/bold] {settings.log_level}\n"
        f"[bold]Polymarket CLOB:[/bold] {settings.polymarket_clob_url}\n"
        f"[bold]Polymarket Gamma:[/bold] {settings.polymarket_gamma_url}\n"
        f"[bold]API Key Configured:[/bold] {'Yes' if settings.polymarket_api_key else 'No'}",
        title="PMBot Status",
    ))


@app.command()
def test_connection():
    """Test connection to Polymarket APIs."""
    setup_logging()
    console.print("[yellow]Testing Polymarket API connections...[/yellow]\n")
    asyncio.run(_test_connection())


async def _test_connection():
    """Test API connections asynchronously."""
    from pmbot.data.polymarket import PolymarketCollector

    try:
        async with PolymarketCollector() as collector:
            # Test Gamma API
            console.print("[cyan]Testing Gamma API...[/cyan]")
            count = await collector.refresh_markets()
            console.print(f"[green]✓ Gamma API: Found {count} markets[/green]")

            # Test CLOB API
            console.print("[cyan]Testing CLOB API...[/cyan]")
            # Get first market and test book fetch
            if collector._markets_cache:
                first_market = next(iter(collector._markets_cache.values()))
                market = await collector.get_market_with_books(
                    first_market.get("condition_id", "")
                )
                if market:
                    console.print(
                        f"[green]✓ CLOB API: Got order book for '{market.question[:40]}...'[/green]"
                    )
                    console.print(
                        f"  YES: ${market.yes_price:.4f}, NO: ${market.no_price:.4f}, "
                        f"Spread: {market.spread_from_unity:.2%}"
                    )

            console.print("\n[bold green]All connections successful![/bold green]")

    except Exception as e:
        console.print(f"[bold red]Connection failed: {e}[/bold red]")
        raise typer.Exit(1)


@app.command()
def run(
    paper: bool = typer.Option(
        None,
        "--paper/--live",
        help="Paper trading (simulated) or live trading mode. Defaults to ENABLE_PAPER_TRADING env var.",
    ),
    log_file: Path = typer.Option(
        None,
        "--log-file",
        help="Log file path (optional)",
    ),
):
    """
    Run the hybrid trading system.

    Starts whale tracking, AI probability engine, signal combiner,
    Telegram bot, and trade executor.
    """
    setup_logging(log_file)

    # CLI flag overrides .env; if neither flag passed, use .env value
    if paper is not None:
        settings.enable_paper_trading = paper

    mode = "PAPER TRADING" if settings.enable_paper_trading else "LIVE TRADING"

    console.print(Panel.fit(
        f"[bold green]Hybrid Trading System[/bold green]\n\n"
        f"Mode: [bold]{mode}[/bold]\n"
        f"Bankroll: ${settings.initial_bankroll:.0f}\n"
        f"Max Position: {settings.max_position_pct:.0%}\n"
        f"Max Exposure: {settings.max_exposure_pct:.0%}\n"
        f"Whale Consensus: {settings.whale_consensus_threshold:.0%}\n"
        f"AI Divergence: {settings.ai_divergence_threshold:.0%}\n"
        f"Telegram: {'Yes' if settings.telegram_bot_token else 'No'}\n"
        f"Claude API: {'Yes' if settings.claude_api_key else 'No'}",
        title="Configuration",
    ))

    asyncio.run(_run_system())


async def _run_system() -> None:
    """Run the full hybrid trading system."""
    from pmbot.scheduler.runner import AppRunner

    runner = AppRunner()
    try:
        await runner.start()
        console.print("[green]System running. Press Ctrl+C to stop.[/green]\n")
        await runner.run_forever()
    except KeyboardInterrupt:
        pass
    finally:
        await runner.stop()
        console.print("[yellow]Shutdown complete.[/yellow]")


@app.command()
def backfill_whales(
    log_file: Path = typer.Option(None, "--log-file"),
):
    """Backfill whale watchlist from leaderboard (run once on setup)."""
    setup_logging(log_file)
    console.print("[yellow]Backfilling whale watchlist...[/yellow]")
    asyncio.run(_backfill_whales())


async def _backfill_whales() -> None:
    """Fetch leaderboard and populate database."""
    from pmbot.data.database import init_database
    from pmbot.whale.tracker import WhaleTracker

    await init_database()
    tracker = WhaleTracker()
    count = await tracker.refresh_leaderboard()
    console.print(f"[green]Backfilled {count} unique whale wallets.[/green]")


@app.command()
def redeem(
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Show redeemable positions without redeeming",
    ),
    include_zero: bool = typer.Option(
        False,
        "--include-zero",
        help="Also redeem $0 positions (losers). Wastes gas but cleans up.",
    ),
    log_file: Path = typer.Option(None, "--log-file"),
):
    """
    Redeem (claim) all resolved winning positions on Polymarket.

    Fetches positions from the Data API, identifies redeemable ones,
    and submits redemption transactions through the Gnosis Safe proxy wallet.
    Requires POLYGON_PRIVATE_KEY, POLYGON_PROXY_WALLET, and POL for gas in .env.
    """
    setup_logging(log_file)
    asyncio.run(_redeem(dry_run, include_zero))


async def _redeem(dry_run: bool, include_zero: bool) -> None:
    """Redeem positions."""
    from pmbot.execution.redeemer import PositionRedeemer

    redeemer = PositionRedeemer()
    all_positions = await redeemer.get_redeemable_positions()

    if not all_positions:
        console.print("[yellow]No redeemable positions found.[/yellow]")
        return

    # Filter out $0 positions unless --include-zero
    if include_zero:
        positions = all_positions
    else:
        positions = [p for p in all_positions if p["current_value"] > 0]
        skipped = len(all_positions) - len(positions)
        if skipped:
            console.print(f"[dim]Skipping {skipped} zero-value positions (use --include-zero to include)[/dim]\n")

    if not positions:
        console.print("[yellow]No positions with value > $0 to redeem.[/yellow]")
        return

    table = Table(title=f"Redeemable Positions ({len(positions)})")
    table.add_column("#", style="dim")
    table.add_column("Value", style="green")
    table.add_column("Side", style="cyan")
    table.add_column("Shares", style="cyan")
    table.add_column("NegRisk", style="yellow")
    table.add_column("Title")

    total = 0.0
    for i, p in enumerate(positions, 1):
        total += p["current_value"]
        table.add_row(
            str(i),
            f"${p['current_value']:.2f}",
            p["outcome"],
            f"{p['size']:.0f}",
            "Yes" if p["neg_risk"] else "No",
            p["title"][:55],
        )

    console.print(table)
    console.print(f"\n[bold]Total redeemable value: ${total:.2f}[/bold]")

    if dry_run:
        console.print("\n[yellow]Dry run — no transactions submitted.[/yellow]")
        return

    console.print(f"\n[bold]Redeeming {len(positions)} positions...[/bold]\n")

    results = await redeemer.redeem_all(positions)

    # Summary
    succeeded = [r for r in results if r["success"]]
    failed = [r for r in results if not r["success"]]

    if succeeded:
        console.print(f"[bold green]Redeemed {len(succeeded)} positions:[/bold green]")
        for r in succeeded:
            console.print(f"  ${r['value']:.2f} | {r['title'][:50]} | tx={r['tx_hash']}")

    if failed:
        console.print(f"\n[bold red]Failed {len(failed)} positions:[/bold red]")
        for r in failed:
            console.print(f"  ${r['value']:.2f} | {r['title'][:50]} | {r.get('error', 'unknown')}")

    total_redeemed = sum(r["value"] for r in succeeded)
    console.print(f"\n[bold]Total redeemed: ${total_redeemed:.2f}[/bold]")


if __name__ == "__main__":
    app()
