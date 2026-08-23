import type { Evidence } from '../types';

const TYPE_ICONS: Record<string, string> = {
  log_template: '▤',
  span: '⇢',
  metric: '∿',
  deploy_event: '⎇',
  anomaly: '⚠',
};

/**
 * One evidence card. Excerpts are rendered verbatim in <pre> — evidence is
 * data the engine collected, never text the model generated.
 */
export default function EvidenceCard({ evidence }: { evidence: Evidence }) {
  return (
    <div className={`evidence ${evidence.type}`}>
      <div className="evidence-head">
        <span className="evidence-ref">{evidence.ref}</span>
        <span className="evidence-type">
          {TYPE_ICONS[evidence.type] ?? '•'} {evidence.type}
        </span>
        {evidence.timestamp && <span className="evidence-ts">{evidence.timestamp.slice(11, 19)}</span>}
      </div>
      <pre className="evidence-excerpt">{evidence.excerpt}</pre>
    </div>
  );
}
