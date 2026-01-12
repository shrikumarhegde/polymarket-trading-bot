import argparse
import asyncio
import time

from .follow_tracker import run_follow_tracker


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Track Polymarket trades and align with Binance prices.")
    parser.add_argument("--user", help="Proxy wallet address (0x...)")
    parser.add_argument("--profile", help="Polymarket @handle or profile URL")
    parser.add_argument("--duration-seconds", type=int, default=3600)
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    parser.add_argument("--out", default=f"trade_follow_{int(time.time())}.csv")
    parser.add_argument("--include-history", action="store_true", help="Include existing trades at start.")
    parser.add_argument("--ws-host", default="127.0.0.1")
    parser.add_argument("--ws-port", type=int, default=8765)
    return parser.parse_args()


async def main() -> int:
    args = _parse_args()
    return await run_follow_tracker(
        profile=args.profile or "",
        user=args.user or "",
        duration_seconds=args.duration_seconds,
        poll_seconds=args.poll_seconds,
        out_path=args.out,
        include_history=args.include_history,
        ws_host=args.ws_host,
        ws_port=args.ws_port,
    )


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        print("Follower stopped.")
