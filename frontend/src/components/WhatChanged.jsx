import { monthLabel } from "./Filters.jsx";

// The chosen feature: which complaints grew or shrank in the latest month vs the one before.
// Compares the share of reviews that complain about a theme, so a busier month alone
// doesn't look like a new problem.
export default function WhatChanged({ trends, onSelect }) {
  const { previous, latest, items } = trends.changes;
  if (!previous) return null;
  const movers = items.filter((c) => Math.abs(c.delta) >= 0.01).slice(0, 4);
  const pct = (x) => `${Math.round(x * 100)}%`;
  return (
    <section className="card changed">
      <h2>What changed in {monthLabel(latest)}</h2>
      <p className="muted">Share of reviews complaining about each theme, compared with {monthLabel(previous)}. Click to read them.</p>
      {movers.length === 0 && <p className="muted">No theme moved by more than 1 point.</p>}
      <ul>
        {movers.map((c) => (
          <li key={c.theme_id}>
            <button className="mover" onClick={() => onSelect(c)}>
              <span className={`delta ${c.delta > 0 ? "up" : "down"}`}>
                {c.delta > 0 ? "▲ worse" : "▼ better"} {Math.abs(Math.round(c.delta * 100))} pt{Math.abs(Math.round(c.delta * 100)) === 1 ? "" : "s"}
              </span>
              <span className="mover-name">{c.theme}</span>
              <span className="muted">{pct(c.share_prev)} → {pct(c.share_last)} ({c.negative_prev} → {c.negative_last} complaints)</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
