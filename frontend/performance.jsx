import React, {useEffect, useRef, useState} from 'react';
import {
  Chart, BarController, BarElement, CategoryScale, LinearScale, LineController,
  LineElement, PointElement, Tooltip,
} from 'chart.js';
import {money, reportUrl, strategies} from './reports';

Chart.register(BarController, BarElement, CategoryScale, LinearScale, LineController,
  LineElement, PointElement, Tooltip);

const series = [
  {key: 'momentum', token: '--accent', dash: []},
  {key: 'always_long', token: '--baseline', dash: [6, 4]},
  {key: 'flat', token: '--flat', dash: [2, 4]},
];
const modes = {equity: 'Realized equity', session: 'Session P&L', drawdown: 'Drawdown'};

function parseEquity(csv, capital) {
  const days = new Map();
  // The equity writer emits fixed strategy keys, ISO dates, and decimal amounts.
  for (const line of csv.trim().split(/\r?\n/).slice(1)) {
    const [key, date, amount] = line.split(',');
    if (!Object.hasOwn(strategies, key) || !date || !amount || !Number.isFinite(Number(amount))) continue;
    if (!days.has(date)) days.set(date, {date, equity: {}, session: {}, drawdown: {}});
    days.get(date).equity[key] = Number(amount);
  }
  const previous = Object.fromEntries(series.map(({key}) => [key, Number(capital)]));
  const peaks = {...previous};
  const rows = [...days.values()].sort((left, right) => left.date.localeCompare(right.date));
  for (const row of rows) {
    for (const [key, value] of Object.entries(row.equity)) {
      row.session[key] = Math.round((value - previous[key]) * 100) / 100;
      peaks[key] = Math.max(peaks[key], value);
      row.drawdown[key] = Math.round((value - peaks[key]) * 100) / 100;
      previous[key] = value;
    }
  }
  return rows;
}

function drawActiveSession(chart, index, color, outline) {
  const {ctx, chartArea, scales} = chart;
  const x = scales.x.getPixelForValue(index);
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(x, chartArea.top);
  ctx.lineTo(x, chartArea.bottom);
  ctx.strokeStyle = outline;
  ctx.lineWidth = 4;
  ctx.stroke();
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  ctx.stroke();

  for (const {index: datasetIndex, data} of chart.getSortedVisibleDatasetMetas()) {
    const dataset = chart.data.datasets[datasetIndex];
    const point = data[index];
    if (!point || point.skip || dataset.data[index] == null) continue;
    ctx.beginPath();
    ctx.arc(point.x, point.y, 4, 0, Math.PI * 2);
    ctx.fillStyle = dataset.backgroundColor;
    ctx.fill();
    ctx.strokeStyle = outline;
    ctx.stroke();
  }
  ctx.restore();
}

function PerformancePlot({rows, mode, day, setDay}) {
  const canvas = useRef(null);
  const chart = useRef(null);
  const selectedDay = useRef(day);

  useEffect(() => {
    const palette = getComputedStyle(document.documentElement);
    const color = token => palette.getPropertyValue(token).trim();
    const bars = mode === 'session';
    const axis = {color: color('--muted')};
    const plot = new Chart(canvas.current, {
      type: bars ? 'bar' : 'line',
      plugins: [{
        id: 'activeSession',
        afterDatasetsDraw(plot, _args, {color, outline}) {
          drawActiveSession(plot, selectedDay.current, color, outline);
        },
      }],
      data: {
        labels: rows.map(row => row.date),
        datasets: series.map(({key, token, dash}) => ({
          label: strategies[key],
          data: rows.map(row => row[mode][key] ?? null),
          borderColor: color(token),
          backgroundColor: color(token),
          borderDash: dash,
          borderWidth: bars ? 0 : 2,
          maxBarThickness: 10,
          pointRadius: rows.length === 1 ? 3 : 0,
          spanGaps: true,
        })),
      },
      options: {
        maintainAspectRatio: false,
        animation: false,
        interaction: {mode: 'index', intersect: false},
        onClick: (_event, elements) => {
          if (elements.length) setDay(elements[0].index);
        },
        scales: {
          x: {offset: bars || rows.length === 1, grid: {display: false},
            ticks: {...axis, maxTicksLimit: 6, maxRotation: 0}},
          y: {beginAtZero: mode !== 'equity', grid: {color: color('--border')}, ticks: axis},
        },
        plugins: {
          activeSession: {
            color: color('--highland-green'),
            outline: color('--surface-raised'),
          },
          tooltip: {
            backgroundColor: color('--highland-green'),
            titleColor: color('--ground'),
            bodyColor: color('--ground'),
            callbacks: {label: context => context.dataset.label + ' ' + money.format(context.parsed.y) + ' THB'},
          },
        },
      },
    });
    chart.current = plot;
    return () => {
      plot.destroy();
      chart.current = null;
    };
  }, [rows, mode, setDay]);

  useEffect(() => {
    selectedDay.current = day;
    chart.current.draw();
  }, [day, rows, mode]);

  return <div className="chart-plot">
    <canvas ref={canvas} role="img" aria-label={modes[mode] + ' in Thai baht by screened session'} />
  </div>;
}

export function Performance({report, mode, setMode, previousChart}) {
  const [result, setResult] = useState(null);
  const [day, setDay] = useState(0);
  const [showData, setShowData] = useState(false);
  const name = report.name;
  const capital = report.settings.capital;

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(reportUrl('equity.csv', name), {signal: controller.signal});
        if (!response.ok) throw new Error();
        const rows = parseEquity(await response.text(), capital);
        if (controller.signal.aborted) return;
        const signature = JSON.stringify(rows);
        const previous = previousChart.current;
        const matchesPrevious = rows.length > 0 && previous && previous.name !== name && previous.signature === signature;
        previousChart.current = {name, signature};
        setDay(Math.max(rows.length - 1, 0));
        setResult({rows, matchesPrevious});
      } catch {
        if (!controller.signal.aborted) setResult({error: 'Performance data could not be loaded for this report.'});
      }
    }
    load();
    return () => controller.abort();
  }, [name, capital, previousChart]);

  const rows = result?.rows;
  const row = rows?.[day];
  const message = result?.error ?? (result ? 'No screened sessions to plot for this report.' : 'Loading performance data…');
  return <figure className="performance" aria-labelledby="performance-title">
    <div className="chart-head">
      <h3 id="performance-title">Performance over time</h3>
      <label>View
        <select value={mode} onChange={event => setMode(event.target.value)}>
          {Object.entries(modes).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
    </div>
    {row ? <>
      {result.matchesPrevious && <p className="muted chart-match" role="status">
        This report has the same chart data as the previous report.
      </p>}
      <PerformancePlot rows={rows} mode={mode} day={day} setDay={setDay} />
      <label className="chart-inspector">Inspect session
        <input type="range" min="0" max={rows.length - 1} value={day}
          disabled={rows.length < 2} aria-valuetext={row.date}
          onChange={event => setDay(Number(event.target.value))} />
      </label>
      <div className="chart-values" aria-live="polite">
        <time dateTime={row.date}>{row.date}</time>
        {series.map(({key, token}) => <span key={key}>
          <strong className={key} style={{'--series': 'var(' + token + ')'}}>{strategies[key]}</strong>
          {' '}{row[mode][key] == null ? '—' : money.format(row[mode][key]) + ' THB'}
        </span>)}
      </div>
      <details className="chart-data" onToggle={event => setShowData(event.currentTarget.open)}>
        <summary>View chart data</summary>
        {showData && <div className="table" role="region" aria-label="Chart data" tabIndex={0}>
          <table>
            <caption>{modes[mode]} by session (THB)</caption>
            <thead><tr>
              <th scope="col">Session</th>
              {series.map(({key}) => <th key={key} scope="col">{strategies[key]}</th>)}
            </tr></thead>
            <tbody>{rows.map(item => <tr key={item.date}>
              <th scope="row">{item.date}</th>
              {series.map(({key}) => <td key={key}>
                {item[mode][key] == null ? '—' : money.format(item[mode][key])}
              </td>)}
            </tr>)}</tbody>
          </table>
        </div>}
      </details>
    </> : <p className="muted" role="status">{message}</p>}
  </figure>;
}
