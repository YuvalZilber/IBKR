#!/usr/bin/env python3
"""Main entry point for the algorithmic trading system."""

import argparse
import logging
import sys
from pathlib import Path

from config import load_config
from orchestrator import Orchestrator

# Default configuration path
DEFAULT_CONFIG = "config/strategies.yaml"


def setup_logging(log_level: str, log_file: str | None = None) -> None:
    """Set up logging configuration."""
    level = getattr(logging, log_level.upper(), logging.INFO)

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]

    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_path))

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
    )


def print_banner() -> None:
    """Print application banner."""
    print("=" * 60)
    print("ALGO TRADING BOT")
    print("=" * 60)


def print_menu(config_path: str) -> None:
    """Print interactive menu."""
    print(f"\nConfig: {config_path}\n")
    print("Select a mode:\n")
    print("  1) Health Check    - Verify all systems work")
    print("  2) Dry Run         - Validate config only (no connection)")
    print("  3) Status          - Show positions and P&L")
    print("  4) Run Once        - Execute one trading cycle")
    print("  5) Run Interactive - Start trading loop")
    print("  q) Quit")
    print()


def print_health_check(results: dict) -> None:
    """Print health check results."""
    print("\n" + "=" * 60)
    print("HEALTH CHECK RESULTS")
    print("=" * 60)

    all_ok = True
    for component, result in results.items():
        status = result["status"]
        message = result["message"]
        icon = "[OK]" if status == "ok" else "[SKIP]" if status == "skipped" else "[FAIL]"
        print(f"{icon} {component.upper()}: {message}")
        if status == "error":
            all_ok = False

    print("=" * 60)
    if all_ok:
        print("All checks passed!")
    else:
        print("Some checks failed. Please review the errors above.")

    return all_ok


def print_status(status: dict) -> None:
    """Print status information."""
    print("\n" + "=" * 60)
    print("TRADING STATUS")
    print("=" * 60)

    # Print strategy details
    for strategy_id, strategy_status in status["strategies"].items():
        print(f"\n[{strategy_status['mode'].upper()}] Strategy: {strategy_id}")
        print(f"  Type: {strategy_status['type']}")
        print(f"  Symbols: {', '.join(strategy_status['symbols'])}")
        print(f"  Initial Budget:  ${strategy_status['initial_budget']:>12,.2f}")
        print(f"  Cash Available:  ${strategy_status['cash_available']:>12,.2f}")
        print(f"  Total Invested:  ${strategy_status['total_invested']:>12,.2f}")
        print(f"  Current Value:   ${strategy_status['current_value']:>12,.2f}")
        print(f"  Realized P&L:    ${strategy_status['realized_pnl']:>+12,.2f}")
        print(f"  Unrealized P&L:  ${strategy_status['unrealized_pnl']:>+12,.2f}")
        print(f"  Daily P&L:       ${strategy_status['daily_pnl']:>+12,.2f}")

        if strategy_status["positions"]:
            print("  Positions:")
            for pos in strategy_status["positions"]:
                current = pos["current_price"]
                price_str = f"${current:.2f}" if current else "N/A"
                print(
                    f"    {pos['symbol']}: {pos['shares']} shares @ ${pos['avg_cost']:.2f} "
                    f"(current: {price_str})"
                )

    # Print totals
    total = status["total"]
    print("\n" + "-" * 60)
    print("TOTALS")
    print(f"  Initial Budget:  ${total['initial_budget']:>12,.2f}")
    print(f"  Current Value:   ${total['current_value']:>12,.2f}")
    print(f"  Realized P&L:    ${total['realized_pnl']:>+12,.2f}")
    print(f"  Unrealized P&L:  ${total['unrealized_pnl']:>+12,.2f}")
    print("=" * 60)


def confirm_live_trading(config) -> bool:
    """Require confirmation for live trading."""
    has_live = any(s.mode == "live" for s in config.strategies if s.enabled)

    if not has_live:
        return True

    if not config.require_confirmation_for_live:
        return True

    print("\n" + "!" * 60)
    print("WARNING: You have strategies configured for LIVE trading!")
    print("This will execute real trades with real money.")
    print("!" * 60)
    print()

    response = input("Type 'YES I UNDERSTAND' to continue: ").strip()
    return response == "YES I UNDERSTAND"


def run_health_check(config_path: str) -> int:
    """Run health check mode."""
    orchestrator = Orchestrator(config_path)
    results = orchestrator.health_check()
    all_ok = print_health_check(results)
    return 0 if all_ok else 1


def run_dry_run(config_path: str) -> int:
    """Run dry run mode (config validation only)."""
    print("Validating configuration...")
    try:
        config = load_config(config_path)
        print(f"[OK] Configuration loaded successfully")
        print(f"     IBKR Paper: {'Configured' if config.ibkr.paper else 'Not configured'}")
        print(f"     IBKR Live:  {'Configured' if config.ibkr.live else 'Not configured'}")
        print(f"     Strategies: {len(config.strategies)}")
        for s in config.strategies:
            status = "enabled" if s.enabled else "disabled"
            print(f"       - {s.id} ({s.type}) [{s.mode}] ${s.budget:.2f} [{status}]")
        return 0
    except Exception as e:
        print(f"[FAIL] Configuration error: {e}")
        return 1


def run_status(config_path: str) -> int:
    """Run status mode."""
    orchestrator = Orchestrator(config_path)
    if not orchestrator.initialize():
        print("Failed to initialize orchestrator")
        return 1

    status = orchestrator.get_status()
    print_status(status)
    return 0


def run_once(config_path: str) -> int:
    """Run single trading cycle."""
    orchestrator = Orchestrator(config_path)

    config = orchestrator.load_config()
    if not confirm_live_trading(config):
        print("Cancelled.")
        return 1

    if not orchestrator.initialize():
        print("Failed to initialize orchestrator")
        return 1

    if not orchestrator.connect_brokers():
        print("Failed to connect to brokers")
        return 1

    try:
        results = orchestrator.run_cycle()
        print(f"\nCycle complete:")
        print(f"  Signals: {len(results['signals'])}")
        print(f"  Orders: {len(results['orders'])}")
        print(f"  Errors: {len(results['errors'])}")

        if results["errors"]:
            print("\nErrors:")
            for error in results["errors"]:
                print(f"  - {error}")

        return 0 if not results["errors"] else 1

    finally:
        orchestrator.disconnect_brokers()


def run_interactive(config_path: str) -> int:
    """Run interactive trading loop."""
    orchestrator = Orchestrator(config_path)

    config = orchestrator.load_config()
    if not confirm_live_trading(config):
        print("Cancelled.")
        return 1

    if not orchestrator.initialize():
        print("Failed to initialize orchestrator")
        return 1

    if not orchestrator.connect_brokers():
        print("Failed to connect to brokers")
        return 1

    orchestrator.run_interactive(interval_seconds=60)
    return 0


def interactive_menu(config_path: str) -> int:
    """Run interactive menu."""
    print_banner()

    while True:
        print_menu(config_path)
        choice = input("Enter choice [1-5, q]: ").strip().lower()

        if choice == "q":
            print("Goodbye!")
            return 0
        elif choice == "1":
            run_health_check(config_path)
        elif choice == "2":
            run_dry_run(config_path)
        elif choice == "3":
            run_status(config_path)
        elif choice == "4":
            return run_once(config_path)
        elif choice == "5":
            return run_interactive(config_path)
        else:
            print("Invalid choice. Please try again.")


def main() -> int:
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Algorithmic Trading System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "-c", "--config",
        default=DEFAULT_CONFIG,
        help=f"Path to configuration file (default: {DEFAULT_CONFIG})",
    )
    parser.add_argument(
        "--health-check",
        action="store_true",
        help="Run health check and exit",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate configuration only",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Show current positions and P&L",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run single trading cycle",
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="Run interactive trading loop",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level (default: INFO)",
    )

    args = parser.parse_args()

    # Resolve config path relative to script directory
    script_dir = Path(__file__).parent
    config_path = script_dir / args.config

    # Set up logging
    setup_logging(args.log_level)

    # Run appropriate mode
    if args.health_check:
        return run_health_check(str(config_path))
    elif args.dry_run:
        return run_dry_run(str(config_path))
    elif args.status:
        return run_status(str(config_path))
    elif args.once:
        return run_once(str(config_path))
    elif args.run:
        return run_interactive(str(config_path))
    else:
        return interactive_menu(str(config_path))


if __name__ == "__main__":
    sys.exit(main())
