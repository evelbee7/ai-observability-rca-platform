import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api';

interface Message {
  role: 'user' | 'assistant';
  text: string;
  incidentId?: string | null;
}

const SUGGESTIONS = [
  'What happened to payment?',
  'Why is order slow?',
  'Show me the last 30 minutes for auth',
];

/**
 * Chat over incidents. Answers come from stored incidents when one matches,
 * otherwise a fresh analysis runs (same evidence pipeline — no shortcuts).
 */
export default function ChatPage() {
  const [messages, setMessages] = useState<Message[]>([
    {
      role: 'assistant',
      text: 'Ask me about incidents, e.g. "What happened to payment at 14:32?". I answer from recorded incidents and can run a fresh analysis on demand.',
    },
  ]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  const send = async (text: string) => {
    const question = text.trim();
    if (!question || busy) return;
    setMessages((m) => [...m, { role: 'user', text: question }]);
    setInput('');
    setBusy(true);
    try {
      const reply = await api.chat(question);
      setMessages((m) => [
        ...m,
        { role: 'assistant', text: reply.answer, incidentId: reply.incident_id },
      ]);
    } catch (e) {
      setMessages((m) => [
        ...m,
        { role: 'assistant', text: `Backend error: ${String(e)}` },
      ]);
    } finally {
      setBusy(false);
      setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: 'smooth' }), 50);
    }
  };

  return (
    <div className="page chat-page">
      <h1>Chat</h1>
      <div className="chat-box card">
        {messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>
            <div className="msg-text">{m.text}</div>
            {m.incidentId && (
              <Link className="msg-link" to={`/incidents/${m.incidentId}`}>
                open incident →
              </Link>
            )}
          </div>
        ))}
        {busy && <div className="msg assistant muted">analysing telemetry…</div>}
        <div ref={bottomRef} />
      </div>

      <div className="chat-input">
        <input
          value={input}
          placeholder="What happened to payment at 14:32?"
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && send(input)}
          disabled={busy}
        />
        <button className="btn primary" onClick={() => send(input)} disabled={busy || !input.trim()}>
          Ask
        </button>
      </div>
      <div className="suggestions">
        {SUGGESTIONS.map((s) => (
          <button key={s} className="btn ghost" onClick={() => send(s)} disabled={busy}>
            {s}
          </button>
        ))}
      </div>
    </div>
  );
}
