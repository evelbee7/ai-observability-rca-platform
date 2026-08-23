import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { api } from '../api';
import MetricChart from '../components/MetricChart';
import type { TimeSeries } from '../types';

/** Per-service telemetry: latency, errors, memory. */
export default function ServicePage() {
  const { service = '' } = useParams();
  const [latency, setLatency] = useState<TimeSeries | null>(null);
  const [errors, setErrors] = useState<TimeSeries | null>(null);
  const [memory, setMemory] = useState<TimeSeries | null>(null);

  useEffect(() => {
    const load = () => {
      api.timeseries(service, 'latency').then(setLatency).catch(() => undefined);
      api.timeseries(service, 'errors').then(setErrors).catch(() => undefined);
      api.timeseries(service, 'memory').then(setMemory).catch(() => undefined);
    };
    load();
    const timer = setInterval(load, 30_000);
    return () => clearInterval(timer);
  }, [service]);

  return (
    <div className="page">
      <h1>
        Service · <span className="mono">{service}</span>
      </h1>
      <p className="subtitle">last 60 minutes, per-minute aggregates from ClickHouse</p>
      <div className="chart-grid">
        <MetricChart series={latency} />
        <MetricChart series={errors} />
        <MetricChart series={memory} />
      </div>
    </div>
  );
}
