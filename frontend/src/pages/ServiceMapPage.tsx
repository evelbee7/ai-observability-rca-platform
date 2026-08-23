import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import cytoscape, { type ElementsDefinition } from 'cytoscape';
import { api } from '../api';
import type { ServiceMapData } from '../types';

/** Error-rate heat colouring for a node (green → amber → red). */
function nodeColor(errorRate: number): string {
  if (errorRate >= 0.2) return '#e5484d';
  if (errorRate >= 0.05) return '#f5a524';
  return '#2f9e6e';
}

/** Live service map: edges inferred from real spans, colours from error rates. */
export default function ServiceMapPage() {
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);
  const navigate = useNavigate();
  const [error, setError] = useState('');
  const [legend, setLegend] = useState<ServiceMapData | null>(null);

  useEffect(() => {
    let disposed = false;

    const render = (data: ServiceMapData) => {
      if (disposed || !containerRef.current) return;
      setLegend(data);
      const elements: ElementsDefinition = {
        nodes: data.nodes.map((n) => ({
          data: {
            id: n.service,
            label: `${n.service}\n${(n.error_rate * 100).toFixed(0)}% err · ${n.p95_ms.toFixed(0)}ms`,
            color: nodeColor(n.error_rate),
          },
        })),
        edges: data.edges.map((e, i) => ({
          data: {
            id: `e${i}`,
            source: e.caller,
            target: e.callee,
            label: e.calls ? `${e.calls}/${e.errors}` : '',
          },
        })),
      };

      if (!cyRef.current) {
        cyRef.current = cytoscape({
          container: containerRef.current,
          elements,
          style: [
            {
              selector: 'node',
              style: {
                label: 'data(label)',
                'background-color': 'data(color)',
                color: '#e6ecf3',
                'font-size': 10,
                'text-valign': 'center',
                'text-halign': 'center',
                width: 46,
                height: 46,
                'border-width': 2,
                'border-color': '#0d1117',
              },
            },
            {
              selector: 'edge',
              style: {
                width: '2px',
                'line-color': '#3a465a',
                'target-arrow-color': '#3a465a',
                'target-arrow-shape': 'triangle',
                'curve-style': 'bezier',
                label: 'data(label)',
                'font-size': 8,
                color: '#8b95a5',
                'text-background-color': '#0d1117',
                'text-background-opacity': 1,
                'text-background-padding': '2px',
              },
            },
            {
              selector: 'node:selected',
              style: { 'border-width': '4px', 'border-color': '#4da3ff' },
            },
          ],
          layout: { name: 'cose', animate: true, padding: 30 },
        });
        cyRef.current.on('tap', 'node', (event) => {
          navigate(`/services/${event.target.id()}`);
        });
      } else {
        cyRef.current.json({ elements });
        cyRef.current.layout({ name: 'cose', animate: true }).run();
      }
    };

    const load = () =>
      api.serviceMap().then(render).catch((e) => setError(String(e)));
    load();
    const timer = setInterval(load, 15_000);

    return () => {
      disposed = true;
      clearInterval(timer);
      cyRef.current?.destroy();
      cyRef.current = null;
    };
  }, [navigate]);

  return (
    <div className="page">
      <h1>Service map</h1>
      <p className="subtitle">
        Edges are inferred from real trace spans (caller → callee, calls/errors in the last 30
        min). Node colour is error rate. Click a node for charts.
      </p>
      {error && <div className="banner error">{error}</div>}
      <div className="card map" ref={containerRef} />
      {legend && (
        <table className="table compact">
          <thead>
            <tr>
              <th>service</th>
              <th>status</th>
              <th>requests (5m)</th>
              <th>error rate</th>
              <th>p95</th>
              <th>memory</th>
            </tr>
          </thead>
          <tbody>
            {legend.nodes.map((n) => (
              <tr key={n.service}>
                <td className="mono strong">{n.service}</td>
                <td>
                  <span className={`pill ${n.status === 'healthy' ? 'ok' : 'bad'}`}>{n.status}</span>
                </td>
                <td className="mono">{n.requests_5m}</td>
                <td className="mono">{(n.error_rate * 100).toFixed(1)}%</td>
                <td className="mono">{n.p95_ms.toFixed(0)} ms</td>
                <td className="mono">{n.memory_mb == null ? 'n/a' : `${n.memory_mb.toFixed(0)} MB`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
