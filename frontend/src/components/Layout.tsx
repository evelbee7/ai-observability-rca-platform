import { useEffect, useState } from 'react';
import { Link, NavLink } from 'react-router-dom';
import { api } from '../api';
import type { Scenario } from '../types';

/**
 * Application shell: navigation plus the "Inject failure" chaos control.
 * The chaos dropdown is a first-class citizen — driving the demo from the UI
 * is the fastest way to show what the platform does.
 */
export default function Layout({ children }: { children: React.ReactNode }) {
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [selected, setSelected] = useState('');
  const [active, setActive] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    api.scenarios().then(setScenarios).catch(() => setError('chaos orchestrator unreachable'));
    const timer = setInterval(() => {
      api
        .activeScenarios()
        .then((a) => setActive(Object.keys(a)))
        .catch(() => undefined);
    }, 5000);
    return () => clearInterval(timer);
  }, []);

  const inject = async () => {
    if (!selected) return;
    setBusy(true);
    setError('');
    try {
      await api.startScenario(selected);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const stopAll = async () => {
    setBusy(true);
    try {
      await api.stopAllChaos();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="shell">
      <header className="topbar">
        <Link to="/" className="brand">
          <span className="brand-mark">◉</span> RCA Platform
        </Link>
        <nav className="nav">
          <NavLink to="/" end>
            Incidents
          </NavLink>
          <NavLink to="/map">Service map</NavLink>
          <NavLink to="/chat">Chat</NavLink>
        </nav>
        <div className="chaos">
          <select
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
            aria-label="Chaos scenario"
          >
            <option value="">— pick a fault scenario —</option>
            {scenarios.map((s) => (
              <option key={s.name} value={s.name}>
                {s.injection.type} · {s.injection.target} ({s.name})
              </option>
            ))}
          </select>
          <button className="btn danger" onClick={inject} disabled={!selected || busy}>
            Inject failure
          </button>
          <button className="btn" onClick={stopAll} disabled={busy || active.length === 0}>
            Stop all
          </button>
          {active.length > 0 && (
            <span className="pill warn" title={active.join(', ')}>
              {active.length} active
            </span>
          )}
        </div>
      </header>
      {error && <div className="banner error">{error}</div>}
      <main className="content">{children}</main>
      <footer className="footer">
        self-hosted observability · OpenTelemetry → Redpanda → ClickHouse → LLM RCA
      </footer>
    </div>
  );
}
