// Headline tiles: the answers Priya wants before any chart.
export default function Overview({ overview, themes, onNone }) {
  const top = themes[0];
  const neg = themes.reduce((n, t) => n + t.negative, 0);
  const all = themes.reduce((n, t) => n + t.reviews, 0);
  return (
    <div className="tiles">
      <div className="tile">
        <div className="tile-label">Reviews</div>
        <div className="tile-value">{overview.reviews}</div>
        <div className="tile-note">
          {overview.no_content > 0 && <button className="link" onClick={onNone}>{overview.no_content} with no real content</button>}
        </div>
      </div>
      <div className="tile">
        <div className="tile-label">Average rating</div>
        <div className="tile-value">{overview.avg_rating ?? "–"}<span className="tile-unit"> / 5</span></div>
      </div>
      <div className="tile">
        <div className="tile-label">Mentions that are complaints</div>
        <div className="tile-value">{all ? Math.round((100 * neg) / all) : 0}%</div>
        <div className="tile-note">{neg} of {all} theme mentions</div>
      </div>
      <div className="tile">
        <div className="tile-label">Biggest pain point</div>
        <div className="tile-value small">{top && top.negative ? top.name : "–"}</div>
        {top && top.negative > 0 && <div className="tile-note">{top.negative} negative reviews</div>}
      </div>
    </div>
  );
}
