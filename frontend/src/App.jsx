import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import StatusBanner from "./components/StatusBanner.jsx";
import Filters from "./components/Filters.jsx";
import Overview from "./components/Overview.jsx";
import WhatChanged from "./components/WhatChanged.jsx";
import ThemeList from "./components/ThemeList.jsx";
import ReviewPanel from "./components/ReviewPanel.jsx";
import AskBox from "./components/AskBox.jsx";
import ImportButton from "./components/ImportButton.jsx";

const NO_FILTERS = { city: "", platform: "", month: "", rating: "" };

export default function App() {
  const [status, setStatus] = useState(null);
  const [statusError, setStatusError] = useState(null);
  const [filters, setFilters] = useState(NO_FILTERS);
  const [data, setData] = useState(null); // { themes, overview, trends }
  const [dataError, setDataError] = useState(null);
  const [loading, setLoading] = useState(false);
  // What the review panel shows: a theme, a sub-theme, "no content" reviews, or /api/ask evidence.
  const [selection, setSelection] = useState(null);

  const loadStatus = useCallback(() => {
    api.status().then((s) => { setStatus(s); setStatusError(null); }).catch((e) => setStatusError(e.message));
  }, []);

  // Poll while the worker is busy, so numbers fill in without a page reload.
  useEffect(() => {
    loadStatus();
    const id = setInterval(loadStatus, status?.processing ? 3000 : 15000);
    return () => clearInterval(id);
  }, [loadStatus, status?.processing]);

  const analysed = status ? status.reviews - status.unanalysed : 0;
  useEffect(() => {
    if (!status?.reviews) return;
    setLoading(true);
    Promise.all([api.themes(filters), api.trends(filters)])
      .then(([t, trends]) => { setData({ ...t, trends }); setDataError(null); })
      .catch((e) => setDataError(e.message))
      .finally(() => setLoading(false));
  }, [filters, status?.reviews, analysed]);

  const selectTheme = (theme) => setSelection({ kind: "theme", id: theme.id, title: theme.name });

  return (
    <div className="app">
      <header className="topbar">
        <div>
          <h1>Zesto review insights</h1>
          <p className="subtitle">What customers talk about in app-store reviews, and how they feel about it</p>
        </div>
        <div className="topbar-right">
          {status?.llm?.configured && <span className="pill">AI: {status.llm.provider} · {status.llm.model}</span>}
          <ImportButton onDone={loadStatus} />
        </div>
      </header>

      <StatusBanner status={status} error={statusError} onRetry={(id) => api.retry(id).then(loadStatus)} />

      {status && status.reviews === 0 && (
        <section className="empty">
          <h2>No reviews yet</h2>
          <p>Upload a CSV with the columns <code>review_id, date, city, platform, rating, review_text</code>.</p>
          <ImportButton onDone={loadStatus} big />
        </section>
      )}

      {status?.reviews > 0 && (
        <>
          <Filters value={filters} onChange={(f) => { setFilters(f); }} onClear={() => setFilters(NO_FILTERS)} />
          {dataError && <div className="banner error">Couldn't load the dashboard: {dataError}</div>}
          {!data && !dataError && <div className="loading">Loading…</div>}
          {data && (
            <>
              <Overview overview={data.overview} themes={data.themes} onNone={() => setSelection({ kind: "none", title: "Reviews with no real content" })} />
              <AskBox enabled={status.llm.configured} onEvidence={(ids, question) => setSelection({ kind: "ids", ids, title: `Evidence: “${question}”` })} />
              <div className={`main ${loading ? "is-loading" : ""}`}>
                <div className="col-left">
                  <WhatChanged trends={data.trends} onSelect={(c) => setSelection({ kind: "theme", id: c.theme_id, title: c.theme })} />
                  <ThemeList
                    themes={data.themes}
                    trends={data.trends}
                    processing={status.processing}
                    selection={selection}
                    onSelectTheme={selectTheme}
                    onSelectSub={(theme, sub) => setSelection({ kind: "sub", id: sub.id, title: `${theme.name} › ${sub.name}` })}
                  />
                </div>
                <div className="col-right">
                  <ReviewPanel selection={selection} filters={filters} onClose={() => setSelection(null)} />
                </div>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
