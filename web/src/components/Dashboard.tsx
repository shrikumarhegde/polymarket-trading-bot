import { useEffect, useState, useRef } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Progress } from "@/components/ui/progress";
import { Terminal, Zap } from 'lucide-react';

interface Signal {
  timestamp: number;
  market: string;
  market_slug: string;
  asset: string;
  outcome: string;
  price: number;
  momentum: number;
  entry_price: number;
  window_start: number;
  window_end: number;
  pnl_percent: number;
  mode: string;
}

interface MarketWindow {
  asset: string;
  market: string;
  market_slug: string;
  market_url?: string;
  window_start: number;
  window_end: number;
  best_ask: number;
  strike_price?: number | null;
}

interface LogMessage {
    id: number;
    text: string;
    type: 'info' | 'warning' | 'error' | 'success';
}

export default function Dashboard() {
  const [connected, setConnected] = useState(false);
  
  // Real-time Metrics
  const [latestPrices, setLatestPrices] = useState<Record<string, number>>({});
  const [latestMomentum, setLatestMomentum] = useState<Record<string, number>>({});
  const [lastTickAsset, setLastTickAsset] = useState<string | null>(null);
  
  // History & Logs
  const [signals, setSignals] = useState<Signal[]>([]);
  const [logs, setLogs] = useState<LogMessage[]>([]);
  const [marketWindows, setMarketWindows] = useState<MarketWindow[]>([]);
  const [entryLimit, setEntryLimit] = useState<number | null>(null);
  const [momentumWindow, setMomentumWindow] = useState<number | null>(null);
  const [priceBuffer, setPriceBuffer] = useState<number | null>(null);
  const [entryProbHigh, setEntryProbHigh] = useState<number | null>(null);
  const [entryProbLow, setEntryProbLow] = useState<number | null>(null);
  const [neutralProbLow, setNeutralProbLow] = useState<number | null>(null);
  const [neutralProbHigh, setNeutralProbHigh] = useState<number | null>(null);
  
  const scrollRef = useRef<HTMLDivElement>(null);

  // Auto-scroll logs
  useEffect(() => {
    if (scrollRef.current) {
        scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [logs]);

  const addLog = (text: string, type: 'info' | 'warning' | 'error' | 'success' = 'info') => {
    setLogs(prev => [...prev.slice(-99), { id: Date.now(), text, type }]);
  };

  useEffect(() => {
    const ws = new WebSocket('ws://localhost:8000/ws');

    ws.onopen = () => {
      setConnected(true);
      addLog("System connected to Sniper Backend.", 'success');
    };

    ws.onclose = () => {
      setConnected(false);
      addLog("Connection lost. Reconnecting...", 'error');
    };

    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      
      if (msg.type === 'tick') {
        setLatestPrices(prev => ({ ...prev, [msg.data.asset]: msg.data.price }));
        setLatestMomentum(prev => ({ ...prev, [msg.data.asset]: msg.data.momentum }));
        setLastTickAsset(msg.data.asset);
      } else if (msg.type === 'signal') {
        setSignals(prev => [msg.data, ...prev]);
        addLog(`SIGNAL: ${msg.data.asset} ${msg.data.outcome} | Δ$${msg.data.momentum.toFixed(2)}`, 'success');
      } else if (msg.type === 'log') {
        const level = msg.data?.level ?? 'info';
        const message = msg.data?.message ?? 'Log update';
        addLog(message, level);
      } else if (msg.type === 'markets') {
        setMarketWindows(msg.data.markets ?? []);
        setEntryLimit(msg.data.entry_limit ?? null);
        setMomentumWindow(msg.data.momentum_window ?? null);
        setPriceBuffer(msg.data.price_buffer ?? null);
        setEntryProbHigh(msg.data.entry_prob_high ?? null);
        setEntryProbLow(msg.data.entry_prob_low ?? null);
        setNeutralProbLow(msg.data.neutral_prob_low ?? null);
        setNeutralProbHigh(msg.data.neutral_prob_high ?? null);
      }
    };

    return () => ws.close();
  }, []);

  const lastMomentum = lastTickAsset ? latestMomentum[lastTickAsset] ?? 0 : 0;

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-200 p-6 font-mono">
      {/* Header */}
      <div className="flex justify-between items-center mb-8">
        <div className="flex items-center gap-3">
            <Terminal className="h-8 w-8 text-emerald-500" />
            <div>
                <h1 className="text-2xl font-bold tracking-tight">Arb Sniper Terminal</h1>
                <p className="text-xs text-zinc-500">v1.0.0 | System Status: {connected ? <span className="text-emerald-500">ONLINE</span> : <span className="text-red-500">OFFLINE</span>}</p>
            </div>
        </div>
        <div className="flex items-center gap-4 bg-zinc-900 p-2 rounded-lg border border-zinc-800">
            <span className="text-sm font-bold text-emerald-500">🟢 LIVE TRADING</span>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-6 mb-6">
        {/* Metric Cards */}
        <Card className="bg-zinc-900 border-zinc-800">
            <CardHeader className="pb-2"><CardTitle className="text-sm text-zinc-400">Live Prices (Binance)</CardTitle></CardHeader>
            <CardContent>
                <div className="space-y-2 text-sm">
                    {Object.keys(latestPrices).length === 0 && (
                        <div className="text-zinc-500 text-xs">Waiting for ticks...</div>
                    )}
                    {Object.entries(latestPrices).map(([asset, price]) => (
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
        
        <Card className="bg-zinc-900 border-zinc-800">
            <CardHeader className="pb-2"><CardTitle className="text-sm text-zinc-400">Latest Momentum (Δ)</CardTitle></CardHeader>
            <CardContent>
                <div className={`text-2xl font-bold ${lastMomentum >= 0 ? 'text-emerald-500' : 'text-red-500'}`}>
                    {lastTickAsset ? `${lastTickAsset} $${lastMomentum.toFixed(2)}` : "--"}
                </div>
                <Progress value={Math.min((Math.abs(lastMomentum) / 500) * 100, 100)} className="h-1 mt-2" />
            </CardContent>
        </Card>

        <Card className="bg-zinc-900 border-zinc-800">
            <CardHeader className="pb-2"><CardTitle className="text-sm text-zinc-400">Active Signals</CardTitle></CardHeader>
            <CardContent>
                <div className="text-2xl font-bold text-amber-500">
                    {signals.length}
                </div>
            </CardContent>
        </Card>

        <Card className="bg-zinc-900 border-zinc-800">
            <CardHeader className="pb-2"><CardTitle className="text-sm text-zinc-400">Prob Gates</CardTitle></CardHeader>
            <CardContent>
                <div className="text-lg font-bold text-emerald-500">
                    {entryProbHigh !== null && entryProbLow !== null
                        ? `Long ≥ ${(entryProbHigh * 100).toFixed(0)}% | Short ≤ ${(entryProbLow * 100).toFixed(0)}%`
                        : "--"}
                </div>
                <div className="text-xs text-zinc-500 mt-2">
                    {neutralProbLow !== null && neutralProbHigh !== null
                        ? `Neutral ${(neutralProbLow * 100).toFixed(0)}–${(neutralProbHigh * 100).toFixed(0)}%`
                        : ""}
                </div>
            </CardContent>
        </Card>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-6">
        <Card className="lg:col-span-3 bg-zinc-900 border-zinc-800">
            <CardHeader>
                <CardTitle className="flex items-center gap-2">
                    <Zap className="h-4 w-4" /> Active 15m Windows
                </CardTitle>
            </CardHeader>
            <CardContent>
                <div className="flex flex-wrap gap-4 text-xs text-zinc-400 mb-3">
                    <span>Entry Limit: {entryLimit !== null ? `$${entryLimit.toFixed(2)}` : "--"}</span>
                    <span>Momentum Window: {momentumWindow !== null ? `${momentumWindow}s` : "--"}</span>
                    <span>Price Buffer: {priceBuffer !== null ? `$${priceBuffer.toFixed(2)}` : "--"}</span>
                </div>
                <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead>Asset</TableHead>
                            <TableHead>Market</TableHead>
                            <TableHead>Window</TableHead>
                            <TableHead>Best Ask</TableHead>
                            <TableHead>Strike</TableHead>
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {marketWindows.map((market) => (
                            <TableRow key={market.market_slug}>
                                <TableCell className="font-medium">{market.asset}</TableCell>
                                <TableCell className="text-xs">
                                    {market.market_url ? (
                                        <a
                                            href={market.market_url}
                                            target="_blank"
                                            rel="noreferrer"
                                            className="text-emerald-400 hover:text-emerald-300 underline underline-offset-2"
                                        >
                                            {market.market}
                                        </a>
                                    ) : (
                                        market.market
                                    )}
                                </TableCell>
                                <TableCell className="text-xs text-zinc-500">
                                    {new Date(market.window_start * 1000).toLocaleTimeString()}-
                                    {new Date(market.window_end * 1000).toLocaleTimeString()}
                                </TableCell>
                                <TableCell>${(market.best_ask ?? 0).toFixed(2)}</TableCell>
                                <TableCell>
                                    {market.strike_price !== null && market.strike_price !== undefined
                                        ? `$${market.strike_price.toLocaleString(undefined, { minimumFractionDigits: 2 })}`
                                        : "--"}
                                </TableCell>
                            </TableRow>
                        ))}
                        {marketWindows.length === 0 && (
                            <TableRow>
                                <TableCell colSpan={5} className="text-center text-zinc-500 py-6">
                                    Waiting for active window snapshot...
                                </TableCell>
                            </TableRow>
                        )}
                    </TableBody>
                </Table>
            </CardContent>
        </Card>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Signal Table */}
        <Card className="lg:col-span-2 bg-zinc-900 border-zinc-800">
            <CardHeader><CardTitle className="flex items-center gap-2"><Zap className="h-4 w-4" /> Trade Signals</CardTitle></CardHeader>
            <CardContent>
                <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead className="w-[100px]">Time</TableHead>
                            <TableHead>Market</TableHead>
                            <TableHead>Outcome</TableHead>
                            <TableHead>Momentum</TableHead>
                            <TableHead>Entry</TableHead>
                            <TableHead>Window</TableHead>
                            <TableHead>ROI</TableHead>
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {signals.map((s, i) => (
                            <TableRow key={i}>
                                <TableCell className="text-xs text-zinc-500">{new Date(s.timestamp * 1000).toLocaleTimeString()}</TableCell>
                                <TableCell className="font-medium text-xs">
                                    {s.asset} {s.market}
                                </TableCell>
                                <TableCell className={s.outcome === 'Up' ? 'text-emerald-500' : 'text-red-500'}>
                                    {s.outcome}
                                </TableCell>
                                <TableCell className={s.momentum >= 0 ? "text-emerald-500" : "text-red-500"}>
                                    ${s.momentum.toFixed(2)}
                                </TableCell>
                                <TableCell>${s.entry_price.toFixed(2)}</TableCell>
                                <TableCell className="text-xs text-zinc-500">
                                    {new Date(s.window_start * 1000).toLocaleTimeString()}-
                                    {new Date(s.window_end * 1000).toLocaleTimeString()}
                                </TableCell>
                                <TableCell>
                                    <Badge variant="outline" className="bg-emerald-500/10 text-emerald-500 border-emerald-500/20">
                                        +{s.pnl_percent.toFixed(1)}%
                                    </Badge>
                                </TableCell>
                            </TableRow>
                        ))}
                        {signals.length === 0 && (
                            <TableRow>
                                <TableCell colSpan={6} className="text-center text-zinc-500 py-8">No signals detected yet...</TableCell>
                            </TableRow>
                        )}
                    </TableBody>
                </Table>
            </CardContent>
        </Card>

        {/* Live Logs */}
        <Card className="bg-zinc-900 border-zinc-800">
            <CardHeader><CardTitle className="flex items-center gap-2"><Terminal className="h-4 w-4" /> System Logs</CardTitle></CardHeader>
            <CardContent>
                <ScrollArea className="h-[400px] w-full rounded-md border border-zinc-800 bg-zinc-950 p-4">
                    <div className="space-y-2">
                        {logs.map((log) => (
                            <div key={log.id} className="text-xs font-mono break-all">
                                <span className="text-zinc-600">[{new Date(log.id).toLocaleTimeString()}]</span>{" "}
                                <span className={
                                    log.type === 'error' ? 'text-red-500' :
                                    log.type === 'success' ? 'text-emerald-500' :
                                    log.type === 'warning' ? 'text-amber-500' : 'text-zinc-300'
                                }>
                                    {log.text}
                                </span>
                            </div>
                        ))}
                         <div ref={scrollRef} />
                    </div>
                </ScrollArea>
            </CardContent>
        </Card>
      </div>
    </div>
  );
}
