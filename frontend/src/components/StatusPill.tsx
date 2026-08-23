export default function StatusPill({ ok, children }: { ok: boolean; children?: React.ReactNode }) {
  return <span className={`pill ${ok ? 'ok' : 'bad'}`}>{children ?? (ok ? 'healthy' : 'degraded')}</span>;
}
