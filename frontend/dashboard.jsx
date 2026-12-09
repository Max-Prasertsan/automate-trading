import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {Performance} from './performance';
import {api, money, reportUrl, strategies} from './reports';
import './dashboard.css';

const clock = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium', timeStyle: 'medium', timeZone: 'Asia/Bangkok',
});
const states = {
  idle: 'No active job', running: 'Job running', completed: 'Job completed',
  failed: 'Job failed', interrupted: 'Job interrupted', unavailable: 'Dashboard unavailable',
};
const commands = {demo: 'Synthetic demo', backtest: 'Imported candles', 'import-set': 'SET data import'};
const downloads = {
  'summary.md': 'Summary', 'trades.csv': 'Trades CSV', 'sessions.csv': 'Sessions CSV',
  'equity.csv': 'Equity CSV', 'metrics.json': 'Metrics JSON',
};
const columns = [
  {key: 'screened_sessions', label: 'Sessions'},
  {key: 'closed_trades', label: 'Closed trades'},
  {key: 'unresolved_sessions', label: 'Unresolved'},
  {key: 'net_thb_closed', label: 'Net (THB)', money: true, signed: true},
  {key: 'stress_net_thb_closed', label: 'Net at 1.5× costs (THB)', money: true, signed: true},
  {key: 'net_thb_per_closed_trade', label: 'Net per trade (THB)', money: true, signed: true},
  {key: 'max_realized_drawdown_thb_closed', label: 'Max drawdown (THB)', money: true},
];

function JobStatus({status}) {
  const stamp = status?.finished || status?.started;
  const detail = [commands[status?.command], stamp && clock.format(new Date(stamp)) + ' Bangkok time',
    status?.error].filter(Boolean).join(' · ');
  const error = ['failed', 'unavailable'].includes(status?.state);
  return <div className="status" role="status" data-state={status?.state}>
    <strong>{states[status?.state] ?? 'Checking job status'}</strong>
    <span className={error ? 'error' : undefined}>{detail}</span>
  </div>;
}

function ReplayForm({defaults, disabled, onReplay}) {
  const [preset, setPreset] = useState('demo');
  const [error, setError] = useState('');
  const imported = preset === 'backtest';

  async function submit(event) {
    event.preventDefault();
    setError('');
    try {
      await onReplay(Object.fromEntries(new FormData(event.currentTarget)));
    } catch (failure) {
      setError(failure.message);
    }
  }

  return <section className="replay-panel" aria-labelledby="launch-title">
    <h2 id="launch-title">New replay</h2>
    <form onSubmit={submit}>
      <label>Preset
        <select name="preset" value={preset} onChange={event => setPreset(event.target.value)}>
          <option value="demo">Synthetic demo</option>
          <option value="backtest">Imported candles</option>
        </select>
      </label>
      <p className="muted">{imported
        ? 'Run a new report from a directory with candles.csv, calendar.csv, and contracts.csv.'
        : 'Run a new report on deterministic sample candles.'}</p>
      <div className="dates" hidden={!imported}>
        <label>Dataset directory <input name="input" placeholder="data/set50" required={imported} disabled={!imported} /></label>
        <label>First session <input name="start" type="date" required={imported} disabled={!imported} /></label>
        <label>Last session <input name="end" type="date" required={imported} disabled={!imported} /></label>
        <label>Holdout starts <input name="holdout" type="date" required={imported} disabled={!imported} /></label>
      </div>
      <label>Round-trip fee (THB) <input name="fee" type="number" min="0" step="any" defaultValue={defaults?.fee} required /></label>
      <label>Round-trip friction (points) <input name="friction" type="number" min="0" step="0.2" defaultValue={defaults?.friction} required /></label>
      <label>Reference capital (THB) <input name="capital" type="number" min="0" step="any" defaultValue={defaults?.capital} required /></label>
      <label>Scheduled exit (Bangkok) <input name="exit_time" type="time" min="16:26" max="16:54" step="60" defaultValue={defaults?.exit_time} required /></label>
      <button disabled={disabled}>Run replay</button>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  </section>;
}

function StrategyTable({metrics}) {
  const table = useRef(null);
  const [overflows, setOverflows] = useState(false);
  useEffect(() => {
    const region = table.current;
    const measure = () => setOverflows(region.scrollWidth > region.clientWidth);
    const observer = new ResizeObserver(measure);
    observer.observe(region);
    observer.observe(region.firstElementChild);
    measure();
    return () => observer.disconnect();
  }, []);

  return <>
    <h3 className="comparison-title">Strategy comparison</h3>
    {overflows && <p id="strategy-scroll-hint" className="muted table-hint">Scroll across to see more columns.</p>}
    <div ref={table} className="table" role="region" aria-label="Strategy results"
      aria-describedby={overflows ? 'strategy-scroll-hint' : undefined} tabIndex={0}>
      <table>
        <thead><tr>
          <th scope="col">Strategy</th>
          {columns.map(column => <th key={column.key} scope="col">{column.label}</th>)}
        </tr></thead>
        <tbody>{Object.entries(metrics).map(([name, values]) => <tr key={name}>
          <th scope="row">{strategies[name] ?? name}</th>
          {columns.map(column => {
            const value = values[column.key];
            const tone = column.signed && Math.sign(Number(value));
            return <td key={column.key} className={tone === 1 ? 'gain' : tone === -1 ? 'loss' : undefined}>
              {value == null ? '—' : column.money ? money.format(value) : value}
            </td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>
  </>;
}

function ReplayReports({reports, error, selected, setSelected}) {
  const [mode, setMode] = useState('equity');
  const previousChart = useRef(null);
  const report = reports?.find(row => row.name === selected) ?? reports?.[0];
  return <section aria-labelledby="reports-title">
    <div className="report-head">
      <h2 id="reports-title">Replay reports</h2>
      {report && <label className="report-picker">Replay report
        <select value={report.name} onChange={event => setSelected(event.target.value)}>
          {reports.map(row => <option key={row.name} value={row.name}>{row.name}</option>)}
        </select>
      </label>}
    </div>
    <div className="report-body">
      {error && <p className="error report-error" role="status">{error}</p>}
      {report ? <>
        <h3 className="report-identity" aria-live="polite">{report.name}</h3>
        <p className="muted" id="metadata">{[
          report.source === 'synthetic' ? 'Synthetic demo' : 'Imported candles',
          report.start + ' to ' + report.end,
          'Exit ' + (report.settings.exit_time ?? '16:54') + ' Bangkok',
          'Holdout from ' + report.holdout_start_inclusive + ' (' + report.reserved_sessions + ' reserved)',
          Number.isFinite(report.modified) && 'Saved ' + clock.format(new Date(report.modified * 1000)) + ' Bangkok',
        ].filter(Boolean).join(' · ')}</p>
        <Performance key={report.name} report={report} mode={mode} setMode={setMode} previousChart={previousChart} />
        <StrategyTable metrics={report.metrics} />
        <nav className="downloads" aria-label="Report downloads">
          {Object.entries(downloads).map(([file, label]) => <a key={file} href={reportUrl(file, report.name)}>{label}</a>)}
        </nav>
      </> : !error && <p className="muted" role="status">{reports
        ? 'No reports yet. Run the synthetic demo or screen an imported dataset.'
        : 'Loading reports…'}</p>}
    </div>
  </section>;
}

function App() {
  const [defaults, setDefaults] = useState(null);
  const [status, setStatus] = useState(null);
  const [reports, setReports] = useState(null);
  const [reportsError, setReportsError] = useState('');
  const [selected, setSelected] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const launched = useRef(null);
  const replayRevision = useRef(0);

  useEffect(() => {
    const controller = new AbortController();
    const options = {signal: controller.signal};
    let initialized = false;
    let lastStatus;
    let lastReports;
    let reportsDue = 0;
    let timer;

    async function refreshStatus(revision) {
      try {
        if (!initialized) {
          setDefaults(await api('/api/defaults', options));
          initialized = true;
        }
        const next = await api('/api/status', options);
        if (revision !== replayRevision.current) return;
        const signature = JSON.stringify(next);
        if (lastStatus !== signature) {
          if (next.state !== 'running') reportsDue = 0;
          lastStatus = signature;
          setStatus(next);
        }
        return next.state;
      } catch {
        if (!controller.signal.aborted && revision === replayRevision.current && lastStatus !== 'unavailable') {
          lastStatus = 'unavailable';
          setStatus({state: 'unavailable', error: 'Check that the local dashboard server is running.'});
        }
      }
    }

    async function refreshReports(revision, state) {
      try {
        const rows = await api('/api/reports', options);
        if (revision !== replayRevision.current) return;
        const signature = JSON.stringify(rows);
        if (signature !== lastReports) {
          setReports(rows);
          lastReports = signature;
        }
        setReportsError('');
        const name = launched.current;
        if (rows.some(row => row.name === name)) {
          setSelected(name);
          launched.current = null;
        } else {
          setSelected(previous => rows.some(row => row.name === previous) ? previous : rows[0]?.name ?? '');
          if (state && state !== 'running') launched.current = null;
        }
      } catch {
        if (!controller.signal.aborted && revision === replayRevision.current) {
          setReportsError('Replay reports could not be loaded. The dashboard will retry automatically.');
        }
      }
    }

    async function poll() {
      const revision = replayRevision.current;
      const state = await refreshStatus(revision);
      if (!controller.signal.aborted && revision === replayRevision.current && Date.now() >= reportsDue) {
        await refreshReports(revision, state);
        reportsDue = Date.now() + 8000;
      }
      if (!controller.signal.aborted) timer = setTimeout(poll, state === 'running' ? 1000 : 4000);
    }

    poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, []);

  async function runReplay(payload) {
    setSubmitting(true);
    try {
      const result = await api('/api/replay', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
      });
      launched.current = result.name;
      replayRevision.current += 1;
      setStatus({state: 'running', command: payload.preset});
    } finally {
      setSubmitting(false);
    }
  }

  return <>
    <header><div className="wrap">
      <h1>SET50 Replay Monitor</h1>
      <p>Development candle screens and strategy reports</p>
      <a className="report-jump" href="#reports-title">Jump to replay reports</a>
    </div></header>
    <main className="wrap">
      <JobStatus status={status} />
      <div className="grid">
        <ReplayForm defaults={defaults} onReplay={runReplay}
          disabled={!defaults || !status || submitting ||
            ['running', 'unavailable'].includes(status.state)} />
        <ReplayReports reports={reports} error={reportsError} selected={selected} setSelected={setSelected} />
      </div>
    </main>
  </>;
}

createRoot(document.getElementById('root')).render(<App />);
