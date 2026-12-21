// import React, { useState, useEffect, useCallback } from 'react';
// import './App.css';

// const ENDPOINTS = [
//   { id: 'port5001', label: 'Strategy A', url: 'http://192.168.29.247:5001/fetch_balance' },
//   { id: 'port5002', label: 'Strategy B', url: 'http://192.168.29.247:5002/fetch_balance' },
// ];

// const fmt = (n, digits = 2) =>
//   n === null || n === undefined || isNaN(n)
//     ? '—'
//     : Number(n).toLocaleString(undefined, {
//         minimumFractionDigits: digits,
//         maximumFractionDigits: digits,
//       });

// function StatCard({ label, value, sub, tone = 'neutral' }) {
//   return (
//     <div className={`stat-card tone-${tone}`}>
//       <div className="stat-label">{label}</div>
//       <div className="stat-value">{value}</div>
//       {sub && <div className="stat-sub">{sub}</div>}
//     </div>
//   );
// }

// function PositionCard({ position, lastPrice }) {
//   if (!position || position.status !== 'ACTIVE') {
//     return (
//       <div className="position-card empty">
//         <h4>No Active Positions</h4>
//       </div>
//     );
//   }

//   const isLong = position.type === 'LONG';
//   const unrealized = isLong
//     ? (lastPrice - position.entry_price) * position.shares
//     : (position.entry_price - lastPrice) * position.shares;

//   const distToTarget = isLong
//     ? position.target_price - lastPrice
//     : lastPrice - position.target_price;

//   const distToSL = isLong
//     ? lastPrice - position.sl_price
//     : position.sl_price - lastPrice;

//   // Bar spans SL (0%) -> Target (100%); works for both LONG and SHORT
//   const toPct = (price) => {
//     const range = position.target_price - position.sl_price;
//     if (!range) return 0;
//     return Math.max(0, Math.min(100, ((price - position.sl_price) / range) * 100));
//   };
//   const entryPct = toPct(position.entry_price);
//   const progress = toPct(lastPrice);
//   const fillLeft = Math.min(entryPct, progress);
//   const fillWidth = Math.abs(progress - entryPct);
//   const inProfit = unrealized >= 0;

//   return (
//     <div className={`position-card ${isLong ? 'long' : 'short'}`}>
//       <div className="position-header">
//         <span className={`badge ${isLong ? 'badge-long' : 'badge-short'}`}>
//           {position.type}
//         </span>
//         <span className="status-badge">{position.status}</span>
//         <span className="order-id">{position.order_id}</span>
//       </div>

//       <div className="progress-wrap">
//         <div className="progress-labels">
//           <span>SL {fmt(position.sl_price)}</span>
//           <span className="progress-entry-label" style={{ left: `${entryPct}%` }}>Entry {fmt(position.entry_price)}</span>
//           <span>Target {fmt(position.target_price)}</span>
//         </div>
//         <div className="progress-track">
//           <div
//             className={`progress-fill ${inProfit ? 'profit' : 'loss'}`}
//             style={{ left: `${fillLeft}%`, width: `${fillWidth}%` }}
//           />
//           <div className="progress-marker entry" style={{ left: `${entryPct}%` }} />
//           <div
//             className="progress-marker current"
//             style={{ left: `${progress}%` }}
//             title={`Current: ${fmt(lastPrice)}`}
//           />
//         </div>
//       </div>

//       <div className="position-grid">
//         <div><span>Entry Price</span><strong>{fmt(position.entry_price)}</strong></div>
//         <div><span>Last Price</span><strong>{fmt(lastPrice)}</strong></div>
//         <div><span>Shares / Lots</span><strong>{position.shares} / {position.lots}</strong></div>
//         <div><span>Capital Used</span><strong>{fmt(position.capital_used)}</strong></div>
//         <div><span>Stop Loss</span><strong className="neg">{fmt(position.sl_price)}</strong></div>
//         <div><span>Target</span><strong className="pos">{fmt(position.target_price)}</strong></div>
//         <div><span>R:R Ratio</span><strong>{position.rr_ratio}</strong></div>
//         <div>
//           <span>Unrealized P&L</span>
//           <strong className={unrealized >= 0 ? 'pos' : 'neg'}>{fmt(unrealized)}</strong>
//         </div>
//         <div><span>Dist. to Target</span><strong>{fmt(distToTarget)}</strong></div>
//         <div><span>Dist. to SL</span><strong>{fmt(distToSL)}</strong></div>
//         <div><span>Alert High</span><strong>{fmt(position.alert_high)}</strong></div>
//         <div><span>Alert Low</span><strong>{fmt(position.alert_low)}</strong></div>
//       </div>
//       <div className="entry-time">Entry: {position.entry_time}</div>
//     </div>
//   );
// }

// function StrategyPanel({ endpoint, data, error, loading }) {
//   if (loading && !data) {
//     return (
//       <div className="panel">
//         <h2>{endpoint.label}</h2>
//         <div className="loading">Loading…</div>
//       </div>
//     );
//   }

//   if (error && !data) {
//     return (
//       <div className="panel">
//         <h2>{endpoint.label}</h2>
//         <div className="error">⚠ {error}</div>
//       </div>
//     );
//   }

//   if (!data) return null;

//   const pnlPositive = data.pnl >= 0;
//   const pnlPct = data.initial_capital
//     ? (data.pnl / data.initial_capital) * 100
//     : 0;
//   const equityPct = data.initial_capital
//     ? (data.balance / data.initial_capital) * 100
//     : 0;

//   return (
//     <div className="panel">
//       <div className="panel-head">
//         <h2>{endpoint.label}</h2>
//         <span className={`mode-badge ${data.paper_trading ? 'paper' : 'live'}`}>
//           {data.paper_trading ? 'PAPER' : 'LIVE'}
//         </span>
//         {error && <span className="stale-badge" title={error}>STALE</span>}
//       </div>

//       <div className="stats-grid">
//         <StatCard label="Balance" value={fmt(data.balance)} sub={`${fmt(equityPct)}% of capital`} />
//         <StatCard label="Initial Capital" value={fmt(data.initial_capital)} />
//         <StatCard
//           label="Total P&L"
//           value={fmt(data.pnl)}
//           sub={`${fmt(pnlPct)}%`}
//           tone={pnlPositive ? 'pos' : 'neg'}
//         />
//         <StatCard label="Last Price" value={fmt(data.last_price)} />
//       </div>

//       <h3 className="section-title">Active Position</h3>
//       <PositionCard position={data.position} lastPrice={data.last_price} />
//     </div>
//   );
// }

// export default function App() {
//   const [state, setState] = useState(() =>
//     ENDPOINTS.reduce((acc, e) => {
//       acc[e.id] = { data: null, error: null, loading: true, updatedAt: null };
//       return acc;
//     }, {})
//   );
//   const [autoRefresh, setAutoRefresh] = useState(true);
//   const [lastRefresh, setLastRefresh] = useState(null);

//   const fetchAll = useCallback(async () => {
//     setState((prev) => {
//       const next = { ...prev };
//       for (const e of ENDPOINTS) next[e.id] = { ...next[e.id], loading: true };
//       return next;
//     });

//     await Promise.all(
//       ENDPOINTS.map(async (e) => {
//         try {
//           const res = await fetch(e.url, { cache: 'no-store' });
//           if (!res.ok) throw new Error(`HTTP ${res.status}`);
//           const json = await res.json();
//           setState((prev) => ({
//             ...prev,
//             [e.id]: { data: json, error: null, loading: false, updatedAt: new Date() },
//           }));
//         } catch (err) {
//           setState((prev) => ({
//             ...prev,
//             [e.id]: {
//               ...prev[e.id],
//               error: err.message || 'Fetch failed',
//               loading: false,
//             },
//           }));
//         }
//       })
//     );
//     setLastRefresh(new Date());
//   }, []);

//   useEffect(() => {
//     fetchAll();
//   }, [fetchAll]);

//   useEffect(() => {
//     if (!autoRefresh) return;
//     const t = setInterval(fetchAll, 10000);
//     return () => clearInterval(t);
//   }, [autoRefresh, fetchAll]);

//   const totals = ENDPOINTS.reduce(
//     (acc, e) => {
//       const d = state[e.id]?.data;
//       if (d) {
//         acc.balance += d.balance || 0;
//         acc.initial += d.initial_capital || 0;
//         acc.pnl += d.pnl || 0;
//       }
//       return acc;
//     },
//     { balance: 0, initial: 0, pnl: 0 }
//   );

//   return (
//     <div className="app">
//       <header className="app-header">
//         <div>
//           <h1>Trading Dashboard</h1>
//           <p className="subtitle">
//             {lastRefresh ? `Last refresh: ${lastRefresh.toLocaleTimeString()}` : 'Loading…'}
//           </p>
//         </div>
//         <div className="controls">
//           <label className="toggle">
//             <input
//               type="checkbox"
//               checked={autoRefresh}
//               onChange={(e) => setAutoRefresh(e.target.checked)}
//             />
//             <span>Auto-refresh (10s)</span>
//           </label>
//           <button onClick={fetchAll} className="refresh-btn">
//             Refresh Now
//           </button>
//         </div>
//       </header>

//       <section className="totals-bar">
//         <div>
//           <span>Combined Balance</span>
//           <strong>{fmt(totals.balance)}</strong>
//         </div>
//         <div>
//           <span>Combined Initiall</span>
//           <strong>{fmt(totals.initial)}</strong>
//         </div>
//         <div>
//           <span>Combined P&L</span>
//           <strong className={totals.pnl >= 0 ? 'pos' : 'neg'}>
//             {fmt(totals.pnl)}
//           </strong>
//         </div>
//       </section>

//       <main className="panels">
//         {ENDPOINTS.map((e) => (
//           <StrategyPanel
//             key={e.id}
//             endpoint={e}
//             data={state[e.id].data}
//             error={state[e.id].error}
//             loading={state[e.id].loading}
//           />
//         ))}
//       </main>
//     </div>
//   );
// }

import React, { useState, useEffect, useCallback } from 'react';
import './App.css';

const ENDPOINTS = [
  { id: 'port5001', label: 'Strategy A', url: 'https://alternative-divide-ways-decor.trycloudflare.com/fetch_balance' },
  { id: 'port5002', label: 'Strategy B', url: 'https://updates-craig-disciplines-starring.trycloudflare.com/fetch_balance' },
];

const fmt = (n, digits = 2) =>
  n === null || n === undefined || isNaN(n)
    ? '—'
    : Number(n).toLocaleString(undefined, {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      });

// "2026-12-18 10:35" -> "10:35"
const hhmm = (s) => (s ? String(s).split(' ')[1] || s : '—');

function StatCard({ label, value, sub, tone = 'neutral' }) {
  return (
    <div className={`stat-card tone-${tone}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  );
}

function AlertCard({ alert, lastPrice }) {
  if (!alert) {
    return (
      <div className="alert-card empty">
        <h4>No Alert Candle</h4>
        <p>Waiting for a green candle that stays below EMA5.</p>
      </div>
    );
  }

  const waiting = alert.status === 'WAITING_FOR_NEXT_CANDLE';
  const distance =
    alert.distance_to_trigger !== undefined && alert.distance_to_trigger !== null
      ? alert.distance_to_trigger
      : lastPrice !== null && lastPrice !== undefined
      ? alert.trigger_price - lastPrice
      : null;

  return (
    <div className="alert-card active">
      <div className="alert-header">
        <span className="badge badge-alert">ALERT</span>
        <span className={`status-badge ${waiting ? 'alert-waiting' : 'alert-watching'}`}>
          {waiting ? 'WAITING FOR NEXT CANDLE' : 'WATCHING FOR BREAKOUT'}
        </span>
        <span className="alert-time">Candle {hhmm(alert.time)}</span>
      </div>

      <div className="alert-trigger">
        <span>Entry triggers at</span>
        <strong>{fmt(alert.trigger_price)}</strong>
        <em>
          {distance === null
            ? ''
            : distance > 0
            ? `${fmt(distance)} to go`
            : 'trigger level reached'}
        </em>
      </div>

      <div className="alert-grid">
        <div><span>Open</span><strong>{fmt(alert.open)}</strong></div>
        <div><span>High</span><strong>{fmt(alert.high)}</strong></div>
        <div><span>Low</span><strong>{fmt(alert.low)}</strong></div>
        <div><span>Close</span><strong>{fmt(alert.close)}</strong></div>
        <div><span>EMA5</span><strong>{fmt(alert.ema_5)}</strong></div>
        <div><span>Gap to EMA5</span><strong>{fmt(alert.ema_gap)}</strong></div>
        <div><span>Planned SL</span><strong className="neg">{fmt(alert.sl_price)}</strong></div>
        <div><span>Last Price</span><strong>{fmt(lastPrice)}</strong></div>
      </div>

      <div className="alert-window">
        Breakout window: {hhmm(alert.valid_candle_start)} – {hhmm(alert.expires_at)}
      </div>
    </div>
  );
}

function PositionCard({ position, lastPrice }) {
  if (!position || position.status !== 'ACTIVE') {
    return (
      <div className="position-card empty">
        <h4>No Active Positions</h4>
      </div>
    );
  }

  const isLong = position.type === 'LONG';
  const unrealized = isLong
    ? (lastPrice - position.entry_price) * position.shares
    : (position.entry_price - lastPrice) * position.shares;

  const distToTarget = isLong
    ? position.target_price - lastPrice
    : lastPrice - position.target_price;

  const distToSL = isLong
    ? lastPrice - position.sl_price
    : position.sl_price - lastPrice;

  // Bar spans SL (0%) -> Target (100%); works for both LONG and SHORT
  const toPct = (price) => {
    const range = position.target_price - position.sl_price;
    if (!range) return 0;
    return Math.max(0, Math.min(100, ((price - position.sl_price) / range) * 100));
  };
  const entryPct = toPct(position.entry_price);
  const progress = toPct(lastPrice);
  const fillLeft = Math.min(entryPct, progress);
  const fillWidth = Math.abs(progress - entryPct);
  const inProfit = unrealized >= 0;

  return (
    <div className={`position-card ${isLong ? 'long' : 'short'}`}>
      <div className="position-header">
        <span className={`badge ${isLong ? 'badge-long' : 'badge-short'}`}>
          {position.type}
        </span>
        <span className="status-badge">{position.status}</span>
        <span className="order-id">{position.order_id}</span>
      </div>

      <div className="progress-wrap">
        <div className="progress-labels">
          <span>SL {fmt(position.sl_price)}</span>
          <span className="progress-entry-label" style={{ left: `${entryPct}%` }}>Entry {fmt(position.entry_price)}</span>
          <span>Target {fmt(position.target_price)}</span>
        </div>
        <div className="progress-track">
          <div
            className={`progress-fill ${inProfit ? 'profit' : 'loss'}`}
            style={{ left: `${fillLeft}%`, width: `${fillWidth}%` }}
          />
          <div className="progress-marker entry" style={{ left: `${entryPct}%` }} />
          <div
            className="progress-marker current"
            style={{ left: `${progress}%` }}
            title={`Current: ${fmt(lastPrice)}`}
          />
        </div>
      </div>

      <div className="position-grid">
        <div><span>Entry Price</span><strong>{fmt(position.entry_price)}</strong></div>
        <div><span>Last Price</span><strong>{fmt(lastPrice)}</strong></div>
        <div><span>Shares / Lots</span><strong>{position.shares} / {position.lots}</strong></div>
        <div><span>Capital Used</span><strong>{fmt(position.capital_used)}</strong></div>
        <div><span>Stop Loss</span><strong className="neg">{fmt(position.sl_price)}</strong></div>
        <div><span>Target</span><strong className="pos">{fmt(position.target_price)}</strong></div>
        <div><span>R:R Ratio</span><strong>{position.rr_ratio}</strong></div>
        <div>
          <span>Unrealized P&L</span>
          <strong className={unrealized >= 0 ? 'pos' : 'neg'}>{fmt(unrealized)}</strong>
        </div>
        <div><span>Dist. to Target</span><strong>{fmt(distToTarget)}</strong></div>
        <div><span>Dist. to SL</span><strong>{fmt(distToSL)}</strong></div>
        <div><span>Alert High</span><strong>{fmt(position.alert_high)}</strong></div>
        <div><span>Alert Low</span><strong>{fmt(position.alert_low)}</strong></div>
      </div>
      <div className="entry-time">Entry: {position.entry_time}</div>
    </div>
  );
}

function StrategyPanel({ endpoint, data, error, loading }) {
  if (loading && !data) {
    return (
      <div className="panel">
        <h2>{endpoint.label}</h2>
        <div className="loading">Loading…</div>
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="panel">
        <h2>{endpoint.label}</h2>
        <div className="error">⚠ {error}</div>
      </div>
    );
  }

  if (!data) return null;

  const pnlPositive = data.pnl >= 0;
  const pnlPct = data.initial_capital
    ? (data.pnl / data.initial_capital) * 100
    : 0;
  const equityPct = data.initial_capital
    ? (data.balance / data.initial_capital) * 100
    : 0;

  // New backend field is `alert_candle`; `alert` is the older name
  const alert = data.alert_candle || data.alert || null;

  return (
    <div className="panel">
      <div className="panel-head">
        <h2>{endpoint.label}</h2>
        <span className={`mode-badge ${data.paper_trading ? 'paper' : 'live'}`}>
          {data.paper_trading ? 'PAPER' : 'LIVE'}
        </span>
        {alert && <span className="alert-pill">ALERT</span>}
        {error && <span className="stale-badge" title={error}>STALE</span>}
      </div>

      <div className="stats-grid">
        <StatCard label="Balance" value={fmt(data.balance)} sub={`${fmt(equityPct)}% of capital`} />
        <StatCard label="Initial Capital" value={fmt(data.initial_capital)} />
        <StatCard
          label="Total P&L"
          value={fmt(data.pnl)}
          sub={`${fmt(pnlPct)}%`}
          tone={pnlPositive ? 'pos' : 'neg'}
        />
        <StatCard label="Last Price" value={fmt(data.last_price)} />
      </div>

      <h3 className="section-title">Alert Candle</h3>
      <AlertCard alert={alert} lastPrice={data.last_price} />

      <h3 className="section-title">Active Position</h3>
      <PositionCard position={data.position} lastPrice={data.last_price} />
    </div>
  );
}

export default function App() {
  const [state, setState] = useState(() =>
    ENDPOINTS.reduce((acc, e) => {
      acc[e.id] = { data: null, error: null, loading: true, updatedAt: null };
      return acc;
    }, {})
  );
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [lastRefresh, setLastRefresh] = useState(null);

  const fetchAll = useCallback(async () => {
    setState((prev) => {
      const next = { ...prev };
      for (const e of ENDPOINTS) next[e.id] = { ...next[e.id], loading: true };
      return next;
    });

    await Promise.all(
      ENDPOINTS.map(async (e) => {
        try {
          const res = await fetch(e.url, { cache: 'no-store' });
          if (!res.ok) throw new Error(`HTTP ${res.status}`);
          const json = await res.json();
          setState((prev) => ({
            ...prev,
            [e.id]: { data: json, error: null, loading: false, updatedAt: new Date() },
          }));
        } catch (err) {
          setState((prev) => ({
            ...prev,
            [e.id]: {
              ...prev[e.id],
              error: err.message || 'Fetch failed',
              loading: false,
            },
          }));
        }
      })
    );
    setLastRefresh(new Date());
  }, []);

  useEffect(() => {
    fetchAll();
  }, [fetchAll]);

  useEffect(() => {
    if (!autoRefresh) return;
    const t = setInterval(fetchAll, 10000);
    return () => clearInterval(t);
  }, [autoRefresh, fetchAll]);

  const totals = ENDPOINTS.reduce(
    (acc, e) => {
      const d = state[e.id]?.data;
      if (d) {
        acc.balance += d.balance || 0;
        acc.initial += d.initial_capital || 0;
        acc.pnl += d.pnl || 0;
      }
      return acc;
    },
    { balance: 0, initial: 0, pnl: 0 }
  );

  const activeAlerts = ENDPOINTS.filter((e) => {
    const d = state[e.id]?.data;
    return d && (d.alert_candle || d.alert);
  }).length;

  return (
    <div className="app">
      <header className="app-header">
        <div>
          <h1>Trading Dashboard</h1>
          <p className="subtitle">
            {lastRefresh ? `Last refresh: ${lastRefresh.toLocaleTimeString()}` : 'Loading…'}
          </p>
        </div>
        <div className="controls">
          <label className="toggle">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
            />
            <span>Auto-refresh (10s)</span>
          </label>
          <button onClick={fetchAll} className="refresh-btn">
            Refresh Now
          </button>
        </div>
      </header>

      <section className="totals-bar">
        <div>
          <span>Combined Balance</span>
          <strong>{fmt(totals.balance)}</strong>
        </div>
        <div>
          <span>Combined Initial</span>
          <strong>{fmt(totals.initial)}</strong>
        </div>
        <div>
          <span>Combined P&L</span>
          <strong className={totals.pnl >= 0 ? 'pos' : 'neg'}>
            {fmt(totals.pnl)}
          </strong>
        </div>
        <div>
          <span>Active Alerts</span>
          <strong>{activeAlerts}</strong>
        </div>
      </section>

      <main className="panels">
        {ENDPOINTS.map((e) => (
          <StrategyPanel
            key={e.id}
            endpoint={e}
            data={state[e.id].data}
            error={state[e.id].error}
            loading={state[e.id].loading}
          />
        ))}
      </main>
    </div>
  );
}
