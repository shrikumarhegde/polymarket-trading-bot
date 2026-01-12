import { useEffect, useMemo, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Terminal, TrendingUp } from "lucide-react";

interface FollowStatus {
  user: string;
  profile?: string;
  csv_path: string;
  started_at: number;
}

interface FollowTrade {
  observed_at: number;
  observed_iso: string;
  trade_timestamp: number;
  trade_iso: string;
  lag_seconds: number;
  asset: string;
  market_slug: string;
  outcome: string;
  side: string;
  user_price: number;
  user_size: number;
  user_amount_usdc: number;
  poly_price: number | null;
  poly_best_bid?: number | null;
  poly_best_ask?: number | null;
  poly_best_bid_trade?: number | null;
  poly_best_ask_trade?: number | null;
  binance_price: number | null;
  binance_price_trade?: number | null;
  binance_momentum_30s?: number | null;
  binance_momentum_60s?: number | null;
  binance_delta_window_start?: number | null;
  tx_hash: string;
}

const FOLLOW_WS_URL = "ws://localhost:8765";

export default function FollowDashboard() {
  const [status, setStatus] = useState<FollowStatus | null>(null);
  const [connected, setConnected] = useState(false);
  const [trades, setTrades] = useState<FollowTrade[]>([]);
  const [latestBinance, setLatestBinance] = useState<Record<string, number>>({});

  useEffect(() => {
    const ws = new WebSocket(FOLLOW_WS_URL);
    ws.onopen = () => setConnected(true);
    ws.onclose = () => setConnected(false);
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.type === "status") {
        setStatus(msg.data);
      }
      if (msg.type === "trade") {
        const trade: FollowTrade = msg.data;
        setTrades((prev) => [trade, ...prev].slice(0, 200));
        const latestBinance = trade.binance_price_trade ?? trade.binance_price;
        if (latestBinance !== null && trade.asset) {
          setLatestBinance((prev) => ({ ...prev, [trade.asset]: latestBinance }));
        }
      }
    };
    return () => ws.close();
  }, []);

  const headerLabel = useMemo(() => {
    if (status?.profile) {
      return `Tracking ${status.profile}`;
    }
    if (status?.user) {
      return `Tracking ${status.user.slice(0, 6)}...${status.user.slice(-4)}`;
    }
    return "Waiting for tracker...";
  }, [status]);

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-200 p-6 font-mono">
      <div className="flex flex-wrap items-center justify-between gap-4 mb-8">
        <div className="flex items-center gap-3">
          <Terminal className="h-8 w-8 text-emerald-500" />
          <div>
            <h1 className="text-2xl font-bold tracking-tight">Follower Terminal</h1>
            <p className="text-xs text-zinc-500">
              {connected ? "LIVE STREAM" : "OFFLINE"} • {headerLabel}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-sm">
          <TrendingUp className="h-4 w-4 text-amber-400" />
          <span className="text-zinc-300">WS: {connected ? "Connected" : "Disconnected"}</span>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-6">
        <Card className="bg-zinc-900 border-zinc-800">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm text-zinc-400">CSV Output</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="text-xs text-zinc-300 break-all">
              {status?.csv_path ?? "Waiting for tracker..."}
            </div>
          </CardContent>
        </Card>

        <Card className="bg-zinc-900 border-zinc-800">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm text-zinc-400">Latest Lag</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-amber-400">
              {trades[0] ? `${trades[0].lag_seconds.toFixed(1)}s` : "--"}
            </div>
            <p className="text-xs text-zinc-500">Observed vs trade timestamp</p>
          </CardContent>
        </Card>

        <Card className="bg-zinc-900 border-zinc-800">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm text-zinc-400">Latest Binance</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="space-y-2 text-sm">
              {Object.keys(latestBinance).length === 0 && (
                <div className="text-zinc-500 text-xs">Waiting for prices...</div>
              )}
              {Object.entries(latestBinance).map(([asset, price]) => (
                <div key={asset} className="flex items-center justify-between">
                  <span className="text-zinc-400">{asset}</span>
                  <span className="font-bold">
                    ${price.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                  </span>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      </div>

      <Card className="bg-zinc-900 border-zinc-800">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <TrendingUp className="h-4 w-4" /> Live Trade Feed
          </CardTitle>
        </CardHeader>
        <CardContent>
          <ScrollArea className="h-[560px] w-full rounded-md border border-zinc-800 bg-zinc-950 p-4">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-[90px]">Time</TableHead>
                  <TableHead>Market</TableHead>
                  <TableHead>Outcome</TableHead>
                  <TableHead>User</TableHead>
                    <TableHead>Poly</TableHead>
                    <TableHead>Binance</TableHead>
                    <TableHead>Lag</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {trades.map((trade) => (
                  <TableRow key={trade.tx_hash}>
                    <TableCell className="text-xs text-zinc-500">
                      {new Date(trade.trade_timestamp * 1000).toLocaleTimeString()}
                    </TableCell>
                    <TableCell className="text-xs">
                      {trade.market_slug ? (
                        <a
                          href={`https://polymarket.com/event/${trade.market_slug}`}
                          target="_blank"
                          rel="noreferrer"
                          className="text-emerald-400 hover:text-emerald-300 underline underline-offset-2"
                        >
                          {trade.asset} {trade.market_slug}
                        </a>
                      ) : (
                        trade.asset
                      )}
                    </TableCell>
                    <TableCell>
                      <Badge
                        variant="outline"
                        className={
                          trade.outcome.toLowerCase() === "up"
                            ? "bg-emerald-500/10 text-emerald-400 border-emerald-500/20"
                            : "bg-red-500/10 text-red-400 border-red-500/20"
                        }
                      >
                        {trade.outcome || "--"}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-xs">
                      ${trade.user_price.toFixed(2)} • {trade.user_size.toFixed(2)} sh
                    </TableCell>
                    <TableCell className="text-xs">
                      {trade.poly_best_ask_trade !== null && trade.poly_best_ask_trade !== undefined ? (
                        <>
                          ${trade.poly_best_ask_trade.toFixed(2)}
                          {trade.poly_best_bid_trade !== null && trade.poly_best_bid_trade !== undefined && (
                            <div className="text-[10px] text-zinc-500">
                              Bid ${trade.poly_best_bid_trade.toFixed(2)}
                            </div>
                          )}
                        </>
                      ) : trade.poly_best_ask !== null && trade.poly_best_ask !== undefined ? (
                        <>
                          ${trade.poly_best_ask.toFixed(2)}
                          {trade.poly_best_bid !== null && trade.poly_best_bid !== undefined && (
                            <div className="text-[10px] text-zinc-500">Bid ${trade.poly_best_bid.toFixed(2)}</div>
                          )}
                        </>
                      ) : trade.poly_price !== null ? (
                        `$${trade.poly_price.toFixed(2)}`
                      ) : (
                        "--"
                      )}
                    </TableCell>
                    <TableCell className="text-xs">
                      {trade.binance_price_trade !== null && trade.binance_price_trade !== undefined
                        ? `$${trade.binance_price_trade.toFixed(2)}`
                        : trade.binance_price !== null
                          ? `$${trade.binance_price.toFixed(2)}`
                          : "--"}
                      {trade.binance_momentum_30s !== null && trade.binance_momentum_30s !== undefined && (
                        <div className="text-[10px] text-zinc-500">
                          Δ30s {trade.binance_momentum_30s >= 0 ? "+" : ""}
                          {trade.binance_momentum_30s.toFixed(2)}
                        </div>
                      )}
                      {trade.binance_delta_window_start !== null &&
                        trade.binance_delta_window_start !== undefined && (
                          <div className="text-[10px] text-zinc-500">
                            Δwin {trade.binance_delta_window_start >= 0 ? "+" : ""}
                            {trade.binance_delta_window_start.toFixed(2)}
                          </div>
                        )}
                    </TableCell>
                    <TableCell className="text-xs text-zinc-500">
                      {trade.lag_seconds.toFixed(1)}s
                    </TableCell>
                  </TableRow>
                ))}
                {trades.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={7} className="text-center text-zinc-500 py-8">
                      Waiting for live trades...
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </ScrollArea>
        </CardContent>
      </Card>
    </div>
  );
}
