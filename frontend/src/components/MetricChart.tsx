import { useEffect, useRef } from 'react';
import Plotly from 'plotly.js-dist-min';
import type { TimeSeries } from '../types';

const TITLES: Record<string, string> = {
  latency: 'p95 latency (ms)',
  errors: 'error rate',
  requests: 'requests / min',
  memory: 'memory RSS (MB)',
};

/** Plotly line chart bound to one metric time-series. */
export default function MetricChart({ series }: { series: TimeSeries | null }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!ref.current || !series) return;
    const x = series.points.map((p) => p.minute);
    const y = series.points.map((p) => p.value);
    Plotly.react(
      ref.current,
      [
        {
          x,
          y,
          type: 'scatter',
          mode: 'lines',
          line: { color: '#4da3ff', width: 2 },
          fill: 'tozeroy',
          fillcolor: 'rgba(77,163,255,0.08)',
        },
      ],
      {
        title: { text: TITLES[series.metric] ?? series.metric, font: { color: '#c7d0dd', size: 13 } },
        margin: { t: 34, r: 12, b: 28, l: 48 },
        paper_bgcolor: 'transparent',
        plot_bgcolor: 'transparent',
        font: { color: '#8b95a5', size: 10 },
        xaxis: { gridcolor: '#222a35' },
        yaxis: { gridcolor: '#222a35' },
        height: 220,
      },
      { displayModeBar: false, responsive: true },
    );
  }, [series]);

  if (!series || series.points.length === 0) {
    return <div className="card muted">no data yet for this metric</div>;
  }
  return <div className="card chart" ref={ref} />;
}
