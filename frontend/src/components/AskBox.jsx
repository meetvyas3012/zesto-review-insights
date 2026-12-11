import { useState } from "react";
import { api } from "../api.js";

const EXAMPLES = ["Which city complains most about delivery time?", "How many iOS reviews mention payments?", "What do 5-star reviews praise most?"];

export default function AskBox({ enabled, onEvidence }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  const submit = async (q) => {
    const text = (q ?? question).trim();
    if (!text) return;
    setQuestion(text);
    setBusy(true); setError(null); setAnswer(null);
    try {
      const r = await api.ask(text);
      setAnswer(r);
      if (r.evidence_review_ids?.length) onEvidence(r.evidence_review_ids, text);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card ask">
      <form onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <input value={question} onChange={(e) => setQuestion(e.target.value)} disabled={!enabled || busy}
          placeholder={enabled ? "Ask a question about the reviews…" : "Asking questions needs an AI key"} />
        <button className="primary" disabled={!enabled || busy || !question.trim()}>{busy ? "Thinking…" : "Ask"}</button>
      </form>
      {enabled && !answer && !error && !busy && (
        <div className="examples">Try: {EXAMPLES.map((q) => <button key={q} className="link" onClick={() => submit(q)}>{q}</button>)}</div>
      )}
      {error && <div className="banner error">{error}</div>}
      {answer && (
        <div className="answer">
          <p>{answer.answer}</p>
          {answer.evidence_review_ids?.length > 0 && <p className="muted">Counts come from the database. The supporting reviews are on the right.</p>}
        </div>
      )}
    </section>
  );
}
