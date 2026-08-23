import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api';
import type { AnomalyRow, Incident } from '../types';

/** Incident list with light auto-refresh (the detector adds rows as faults fire). */
export default function IncidentsPage() {
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [anomalies, setAnomalies] = useState<AnomalyRow[]>([]);
  const [error, setError] = useState('');

  useEffect(() => {
    const load = () => {
      api.incidents().then(setIncidents).catch((e) => setError(String(e)));
      api.anomalies().then(setAnomalies).catch(() => undefined);
    };
    load();
    const timer = setInterval(load, 10_000);
    return () => clearInterval(timer);
  }, []);

  return (
    <div className="page">
      <h1>Incidents</h1>
      <p className="subtitle">
        Detected by deterministic statistics, explained by the LLM. Pick a scenario in the top bar
        and watch one appear here.
      </p>

      {error && <div className="banner error">{error} — is the stack running?</div>}

      <table className="table">
        <thead>
          <tr>
            <th>detected</th>
            <th>service</th>
            <th>root</th>
            <th>category</th>
            <th>confidence</th>
            <th>trigger</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {incidents.map((incident) => (
            <tr key={incident.id}>
              <td className="mono">{incident.detected_at.slice(0, 19).replace('T', ' ')}</td>
              <td className="mono strong">{incident.service}</td>
              <td className="mono">{incident.root_service || '—'}</td>
              <td>
                <span className="pill cat">{incident.cause_category}</span>
              </td>
              <td>{(incident.confidence * 100).toFixed(0)}%</td>
              <td className="muted">{incident.trigger}</td>
              <td>
                <Link to={`/incidents/${incident.id}`}>investigate →</Link>
              </td>
            </tr>
          ))}
          {incidents.length === 0 && (
            <tr>
              <td colSpan={7} className="muted center">
                No incidents yet. Inject a fault from the top bar — the detector usually fires
                within 1–2 minutes.
              </td>
            </tr>
          )}
        </tbody>
      </table>

      <h2 style={{ marginTop: 32 }}>Recent anomalies</h2>
      <table className="table compact">
        <thead>
          <tr>
            <th>time</th>
            <th>service</th>
            <th>metric</th>
            <th>observed</th>
            <th>baseline</th>
            <th>z</th>
          </tr>
        </thead>
        <tbody>
          {anomalies.slice(0, 15).map((row, i) => (
            <tr key={i}>
              <td className="mono">{row.timestamp.slice(0, 19).replace('T', ' ')}</td>
              <td className="mono">{row.service}</td>
              <td>{row.metric_name}</td>
              <td className="mono">{row.observed.toFixed(2)}</td>
              <td className="mono">{row.baseline.toFixed(2)}</td>
              <td className="mono">{row.z_score ? row.z_score.toFixed(1) : 'rule'}</td>
            </tr>
          ))}
          {anomalies.length === 0 && (
            <tr>
              <td colSpan={6} className="muted center">
                nothing flagged by the detector yet
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
