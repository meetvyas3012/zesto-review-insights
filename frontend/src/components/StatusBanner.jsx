// One banner that explains what state the data is in: no key, working, failed or unreachable.
export default function StatusBanner({ status, error, onRetry }) {
  if (error) return <div className="banner error">⚠️ {error}</div>;
  if (!status) return <div className="loading">Connecting…</div>;
  const b = status.batch;

  if (!status.llm.configured) {
    return (
      <div className="banner warn">
        <strong>⚠️ No AI key configured.</strong> Reviews can be imported, but themes can't be found until an
        LLM key is set. Add one of <code>OPENAI_API_KEY</code>, <code>ANTHROPIC_API_KEY</code>,{" "}
        <code>GEMINI_API_KEY</code> or <code>GROQ_API_KEY</code> to <code>.env</code> and restart
        (<code>docker compose up</code>).
        {status.unanalysed > 0 && <> {status.unanalysed} reviews are waiting.</>}
      </div>
    );
  }
  if (status.processing && b) {
    const pct = b.total ? Math.round((100 * b.analysed) / b.total) : 0;
    const step = b.status === "discovering" ? "Finding the themes" : b.status === "classifying" ? "Labelling reviews" : "Queued";
    return (
      <div className="banner info">
        <strong>⏳ {step}…</strong> {b.analysed} of {b.total} reviews done. Numbers below update as they come in.
        <div className="progress" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
          <div style={{ width: `${pct}%` }} />
        </div>
      </div>
    );
  }
  if (b?.status === "failed" && status.unanalysed > 0) {
    return (
      <div className="banner error">
        <strong>Theme-finding failed.</strong> {b.error}{" "}
        <button className="secondary" onClick={() => onRetry(b.id)}>Try again</button>
      </div>
    );
  }
  return null;
}
