import argparse
import csv
from collections import defaultdict
from statistics import mean


def _to_float(value: str):
    if value is None:
        return None
    text = str(value).strip()
    if text == "" or text.lower() == "none":
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _load_rows(path: str):
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader)


def _summarize(rows):
    by_outcome = defaultdict(list)
    lag_values = []
    match_values = []
    at_ask = 0
    at_bid = 0
    book_checks = 0
    window_offsets = []
    window_direction = []
    for row in rows:
        outcome = (row.get("outcome") or "Unknown").lower()
        by_outcome[outcome].append(row)
        lag = _to_float(row.get("lag_seconds"))
        if lag is not None:
            lag_values.append(lag)
        momentum = _to_float(row.get("binance_momentum_30s"))
        if momentum is not None and outcome in {"up", "down"}:
            match = (momentum > 0 and outcome == "up") or (momentum < 0 and outcome == "down")
            match_values.append(1 if match else 0)
        seconds_into_window = _to_float(row.get("seconds_into_window"))
        if seconds_into_window is not None:
            window_offsets.append(seconds_into_window)
        delta_window_start = _to_float(row.get("binance_delta_window_start"))
        if delta_window_start is not None and outcome in {"up", "down"}:
            match = (delta_window_start >= 0 and outcome == "up") or (
                delta_window_start < 0 and outcome == "down"
            )
            window_direction.append(1 if match else 0)
        best_ask = _to_float(row.get("poly_best_ask_trade")) or _to_float(row.get("poly_best_ask"))
        best_bid = _to_float(row.get("poly_best_bid_trade")) or _to_float(row.get("poly_best_bid"))
        user_price = _to_float(row.get("user_price"))
        if best_ask is not None and best_bid is not None and user_price is not None:
            book_checks += 1
            if abs(user_price - best_ask) <= 0.011:
                at_ask += 1
            elif abs(user_price - best_bid) <= 0.011:
                at_bid += 1
    return {
        "total": len(rows),
        "lag_avg": mean(lag_values) if lag_values else None,
        "momentum_match_rate": mean(match_values) if match_values else None,
        "book_checks": book_checks,
        "at_ask_rate": (at_ask / book_checks) if book_checks else None,
        "at_bid_rate": (at_bid / book_checks) if book_checks else None,
        "window_offset_avg": mean(window_offsets) if window_offsets else None,
        "window_direction_match": mean(window_direction) if window_direction else None,
        "by_outcome": by_outcome,
    }


def _outcome_stats(rows):
    stats = {}
    for outcome, items in rows.items():
        prices = [_to_float(row.get("user_price")) for row in items if _to_float(row.get("user_price")) is not None]
        sizes = [_to_float(row.get("user_size")) for row in items if _to_float(row.get("user_size")) is not None]
        momentum = [_to_float(row.get("binance_momentum_30s")) for row in items if _to_float(row.get("binance_momentum_30s")) is not None]
        stats[outcome] = {
            "count": len(items),
            "avg_price": mean(prices) if prices else None,
            "avg_size": mean(sizes) if sizes else None,
            "avg_momentum_30s": mean(momentum) if momentum else None,
        }
    return stats


def _print_report(summary, stats):
    print(f"Trades: {summary['total']}")
    if summary["lag_avg"] is not None:
        print(f"Avg lag: {summary['lag_avg']:.2f}s")
    if summary["momentum_match_rate"] is not None:
        print(f"Momentum match (30s): {summary['momentum_match_rate'] * 100:.1f}%")
    if summary["at_ask_rate"] is not None:
        print(f"At ask rate: {summary['at_ask_rate'] * 100:.1f}%")
    if summary["at_bid_rate"] is not None:
        print(f"At bid rate: {summary['at_bid_rate'] * 100:.1f}%")
    if summary["window_offset_avg"] is not None:
        print(f"Avg seconds into 15m window: {summary['window_offset_avg']:.1f}s")
    if summary["window_direction_match"] is not None:
        print(f"Window start direction match: {summary['window_direction_match'] * 100:.1f}%")
    print("")
    for outcome, info in stats.items():
        print(f"Outcome: {outcome} ({info['count']})")
        if info["avg_price"] is not None:
            print(f"  Avg price: ${info['avg_price']:.2f}")
        if info["avg_size"] is not None:
            print(f"  Avg size: {info['avg_size']:.2f} shares")
        if info["avg_momentum_30s"] is not None:
            print(f"  Avg momentum 30s: {info['avg_momentum_30s']:+.2f}")
        print("")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate follower CSV for signal patterns.")
    parser.add_argument("--csv", required=True, help="Path to follower CSV output")
    args = parser.parse_args()

    rows = _load_rows(args.csv)
    if not rows:
        print("No trades found in CSV.")
        return 1
    summary = _summarize(rows)
    stats = _outcome_stats(summary["by_outcome"])
    _print_report(summary, stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
