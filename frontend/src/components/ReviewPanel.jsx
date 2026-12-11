import { useEffect, useState } from "react";
import { api } from "../api.js";

const SENTIMENT_TABS = [["", "All"], ["negative", "Negative"], ["positive", "Positive"]];

// "The reviews behind each number": whatever is selected, with the dashboard filters applied.
export default function ReviewPanel({ selection, filters, onClose }) {
  const [sentiment, setSentiment] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => { setSentiment(""); setPage(1); setSearch(""); }, [selection]);
  useEffect(() => setPage(1), [filters, sentiment, search]);

  useEffect(() => {
    if (!selection) return;
    const params = { ...filters, page, q: search };
    if (selection.kind === "theme") Object.assign(params, { theme: selection.id, sentiment });
    if (selection.kind === "sub") Object.assign(params, { sub_theme: selection.id, sentiment });
    if (selection.kind === "none") params.none = "1";
    if (selection.kind === "ids") Object.assign(params, { ids: selection.ids.join(","), ...{ city: "", platform: "", month: "", rating: "" } });
    setLoading(true);
    const t = setTimeout(() => {
      api.reviews(params)
        .then((r) => { setResult(r); setError(null); })
        .catch((e) => setError(e.message))
        .finally(() => setLoading(false));
    }, search ? 250 : 0);
    return () => clearTimeout(t);
  }, [selection, filters, sentiment, search, page]);

  if (!selection) {
    return (
      <section className="card reviews placeholder">
        <h2>Reviews</h2>
        <p className="muted">Click a theme, a sub-theme or a change on the left to read the reviews behind the number.</p>
      </section>
    );
  }

  const hasTopic = selection.kind === "theme" || selection.kind === "sub";
  return (
    <section className="card reviews">
      <div className="card-head">
        <h2>{selection.title}</h2>
        <button className="link" onClick={onClose} aria-label="Close">✕</button>
      </div>
      <div className="review-tools">
        {hasTopic && (
          <div className="tabs" role="tablist">
            {SENTIMENT_TABS.map(([v, label]) => (
              <button key={v} role="tab" aria-selected={sentiment === v} className={sentiment === v ? "tab active" : "tab"} onClick={() => setSentiment(v)}>{label}</button>
            ))}
          </div>
        )}
        <input type="search" placeholder="Search in these reviews…" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      {error && <div className="banner error">{error}</div>}
      {result && (
        <p className="muted">{result.count} review{result.count === 1 ? "" : "s"}{loading ? " · loading…" : ""}</p>
      )}
      {result && result.count === 0 && <p className="empty-note">No reviews match. Try clearing a filter.</p>}
      <ul className={`review-list ${loading ? "is-loading" : ""}`}>
        {result?.results.map((r) => (
          <li key={r.review_id} className="review">
            <div className="review-meta">
              <span className="stars" aria-label={`${r.rating} stars`}>{"★".repeat(r.rating || 0)}<span className="dim">{"★".repeat(5 - (r.rating || 0))}</span></span>
              <span>{r.city}</span><span>{r.platform === "ios" ? "iOS" : r.platform}</span><span>{r.date}</span>
              <span className="dim">{r.review_id}</span>
            </div>
            <p className="review-text">{r.text}</p>
            <div className="chips">
              {r.labels.map((l, i) => (
                <span key={i} className={`chip ${l.sentiment}`}>{l.sentiment === "negative" ? "−" : l.sentiment === "positive" ? "+" : "•"} {l.theme} › {l.sub_theme}</span>
              ))}
              {r.analysed && r.labels.length === 0 && <span className="chip neutral">No real content</span>}
              {!r.analysed && <span className="chip pending">Not analysed yet</span>}
            </div>
          </li>
        ))}
      </ul>
      {result && result.pages > 1 && (
        <div className="pager">
          <button className="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹ Prev</button>
          <span>Page {result.page} of {result.pages}</span>
          <button className="secondary" disabled={page >= result.pages} onClick={() => setPage(page + 1)}>Next ›</button>
        </div>
      )}
    </section>
  );
}
