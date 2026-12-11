import { useState } from "react";
import { monthLabel } from "./Filters.jsx";

// Negative | positive | neutral as one bar, widths relative to the biggest theme so rows compare.
function SentimentBar({ item, max }) {
  const seg = (n, cls, label) =>
    n > 0 && <div className={`seg ${cls}`} style={{ width: `${(100 * n) / max}%` }} title={`${n} ${label}`} />;
  return (
    <div className="bar" aria-label={`${item.negative} negative, ${item.positive} positive, ${item.neutral} neutral`}>
      {seg(item.negative, "neg", "negative")}
      {seg(item.positive, "pos", "positive")}
      {seg(item.neutral, "neu", "neutral")}
    </div>
  );
}

// Complaints per month for one theme: a tiny line, with a tooltip per month.
function Sparkline({ months, values }) {
  if (!values || values.length < 2) return <span className="spark" />;
  const w = 72, h = 22, max = Math.max(1, ...values);
  const pts = values.map((v, i) => [(i * w) / (values.length - 1), h - 2 - (v / max) * (h - 4)]);
  return (
    <svg className="spark" width={w} height={h} role="img" aria-label="Complaints per month">
      <polyline points={pts.map((p) => p.join(",")).join(" ")} fill="none" />
      {pts.map(([x, y], i) => (
        <g key={i}>
          <circle cx={x} cy={y} r={i === pts.length - 1 ? 2.5 : 0} />
          <rect x={x - w / values.length / 2} y={0} width={w / values.length} height={h} fill="transparent">
            <title>{`${monthLabel(months[i])}: ${values[i]} complaints`}</title>
          </rect>
        </g>
      ))}
    </svg>
  );
}

export default function ThemeList({ themes, trends, processing, selection, onSelectTheme, onSelectSub }) {
  const [open, setOpen] = useState({});
  if (!themes.length) {
    return (
      <section className="card">
        <h2>Themes</h2>
        <p className="muted">{processing ? "Themes will appear here as reviews are labelled…" : "No themes match these filters."}</p>
      </section>
    );
  }
  const max = Math.max(...themes.map((t) => t.reviews));
  const series = Object.fromEntries(trends.themes.map((t) => [t.id, t.months.map((m) => m.negative)]));

  return (
    <section className="card">
      <div className="card-head">
        <h2>Themes</h2>
        <div className="legend">
          <span><i className="sw neg" /> Negative</span>
          <span><i className="sw pos" /> Positive</span>
          <span><i className="sw neu" /> Neutral</span>
        </div>
      </div>
      <p className="muted">Sorted by number of complaints. Click a theme to read its reviews, ▸ for its sub-themes.</p>
      <table className="themes">
        <thead>
          <tr><th /><th>Theme</th><th className="num">Reviews</th><th className="num">Neg</th><th className="num">Pos</th><th>Split</th><th>Complaints / month</th></tr>
        </thead>
        <tbody>
          {themes.map((t) => {
            const isOpen = open[t.id];
            const selected = selection?.kind === "theme" && selection.id === t.id;
            return [
              <tr key={t.id} className={`theme-row ${selected ? "selected" : ""}`} onClick={() => onSelectTheme(t)}>
                <td>
                  <button className="toggle" aria-label={isOpen ? "Hide sub-themes" : "Show sub-themes"}
                    onClick={(e) => { e.stopPropagation(); setOpen({ ...open, [t.id]: !isOpen }); }}>
                    {isOpen ? "▾" : "▸"}
                  </button>
                </td>
                <td className="name">{t.name}{t.emerging && <span className="badge" title="Not in the first list of themes: found while labelling">new topic</span>}</td>
                <td className="num">{t.reviews}</td>
                <td className="num neg-text">{t.negative}</td>
                <td className="num pos-text">{t.positive}</td>
                <td className="bar-cell"><SentimentBar item={t} max={max} /></td>
                <td><Sparkline months={trends.months} values={series[t.id]} /></td>
              </tr>,
              ...(isOpen ? t.sub_themes.map((s) => (
                <tr key={`s${s.id}`} className={`sub-row ${selection?.kind === "sub" && selection.id === s.id ? "selected" : ""}`}
                  onClick={() => onSelectSub(t, s)}>
                  <td /><td className="name">{s.name}</td>
                  <td className="num">{s.reviews}</td>
                  <td className="num neg-text">{s.negative}</td>
                  <td className="num pos-text">{s.positive}</td>
                  <td className="bar-cell"><SentimentBar item={s} max={max} /></td>
                  <td />
                </tr>
              )) : []),
            ];
          })}
        </tbody>
      </table>
    </section>
  );
}
