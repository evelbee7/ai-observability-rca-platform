import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import Markdown from 'react-markdown';
import { api } from '../api';
import EvidenceCard from '../components/EvidenceCard';
import type { Incident, ServiceStats } from '../types';

function StatsTable({ label, stats }: { label: string; stats: ServiceStats }) {
  const mem = stats.memory_mb == null ? 'n/a' : `${stats.memory_mb.toFixed(0)} MB`;
  return (
    <tr>
      <td>{label}</td>
      <td className="mono">{stats.service}</td>
      <td className="mono">{stats.requests}</td>
      <td className="mono">{(stats.error_rate * 100).toFixed(1)}%</td>
      <td className="mono">{stats.p95_ms.toFixed(0)} ms</td>
      <td className="mono">{mem}</td>
    </tr>
  );
}

/** The heart of the UI: root cause, deterministic numbers, evidence, postmortem. */
export default function IncidentDetailPage() {
  const { id = '' } = useParams();
  const [incident, setIncident] = useState<Incident | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api.incident(id).then(setIncident).catch((e) => setError(String(e)));
  }, [id]);

  if (error) return <div className="page"><div className="banner error">{error}</div></div>;
  if (!incident) return <div className="page muted">loading incident…</div>;

  const metrics = incident.metrics;

  return (
    <div className="page">
      <Link to="/" className="back">← all incidents</Link>

      <div className="detail-header">
        <div>
          <h1>
            Incident · <span className="mono">{incident.service}</span>
          </h1>
          <p className="subtitle">
            detected {incident.detected_at.slice(0, 19).replace('T', ' ')} UTC · window{' '}
            {incident.window_start.slice(11, 19)}–{incident.window_end.slice(11, 19)} · trigger{' '}
            {incident.trigger}
          </p>
        </div>
        <div className="detail-badges">
          <span className="pill cat">{incident.cause_category}</span>
          {incident.root_service && incident.root_service !== incident.service && (
            <span className="pill warn">root: {incident.root_service}</span>
          )}
          <span className="pill ok">confidence {(incident.confidence * 100).toFixed(0)}%</span>
        </div>
      </div>

      <div className="card">
        <h3>Root cause</h3>
        <p>{incident.root_cause}</p>
        {incident.narrative && incident.narrative !== incident.root_cause && (
          <p className="muted">{incident.narrative}</p>
        )}
      </div>

      {incident.propagation.length > 0 && (
        <div className="card">
          <h3>Propagation chain</h3>
          <ol className="propagation">
            {incident.propagation.map((step, i) => (
              <li key={i}>
                <span className="mono strong">{step.service}</span>
                <span className="muted"> — {step.effect}</span>
              </li>
            ))}
          </ol>
        </div>
      )}

      {metrics && (
        <div className="card">
          <h3>Impact (measured — never model-generated)</h3>
          <table className="table compact">
            <thead>
              <tr>
                <th>window</th>
                <th>service</th>
                <th>requests</th>
                <th>error rate</th>
                <th>p95</th>
                <th>memory</th>
              </tr>
            </thead>
            <tbody>
              <StatsTable label="incident" stats={metrics.target} />
              <StatsTable label="baseline" stats={metrics.target_baseline} />
              {metrics.neighbors.map((n) => (
                <StatsTable key={n.service} label="neighbour" stats={n} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="card">
        <h3>Evidence ({incident.evidence.length})</h3>
        {incident.evidence.length === 0 && (
          <p className="muted">The model attached no valid evidence for this incident.</p>
        )}
        <div className="evidence-grid">
          {incident.evidence.map((ev) => (
            <EvidenceCard key={ev.ref} evidence={ev} />
          ))}
        </div>
      </div>

      {incident.suggested_action && (
        <div className="card action">
          <h3>Suggested action</h3>
          <pre>{incident.suggested_action}</pre>
          <p className="muted small">
            Proposal only — a human applies it. The platform never touches infrastructure by
            itself.
          </p>
        </div>
      )}

      {incident.postmortem && (
        <div className="card postmortem">
          <h3>Postmortem</h3>
          <Markdown>{incident.postmortem}</Markdown>
        </div>
      )}

      <p className="muted small">
        analysis: model <span className="mono">{incident.model}</span> · prompt{' '}
        <span className="mono">{incident.prompt_version}</span> · latency{' '}
        <span className="mono">{incident.latency_ms} ms</span>
      </p>
    </div>
  );
}
