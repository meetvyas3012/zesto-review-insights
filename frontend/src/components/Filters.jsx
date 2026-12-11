import { useEffect, useState } from "react";
import { api } from "../api.js";

const monthLabel = (m) => new Date(`${m}-01T00:00:00`).toLocaleString("en", { month: "long", year: "numeric" });

export default function Filters({ value, onChange, onClear }) {
  const [options, setOptions] = useState({ cities: [], platforms: [], months: [], ratings: [] });
  useEffect(() => { api.filters().then(setOptions).catch(() => {}); }, []);
  const set = (key) => (e) => onChange({ ...value, [key]: e.target.value });
  const active = Object.values(value).some(Boolean);

  return (
    <div className="filters">
      <label>City
        <select value={value.city} onChange={set("city")}>
          <option value="">All cities</option>
          {options.cities.map((c) => <option key={c}>{c}</option>)}
        </select>
      </label>
      <label>Platform
        <select value={value.platform} onChange={set("platform")}>
          <option value="">All platforms</option>
          {options.platforms.map((p) => <option key={p} value={p}>{p === "ios" ? "iOS" : p[0].toUpperCase() + p.slice(1)}</option>)}
        </select>
      </label>
      <label>Month
        <select value={value.month} onChange={set("month")}>
          <option value="">All months</option>
          {options.months.map((m) => <option key={m} value={m}>{monthLabel(m)}</option>)}
        </select>
      </label>
      <label>Rating
        <select value={value.rating} onChange={set("rating")}>
          <option value="">All ratings</option>
          {options.ratings.map((r) => <option key={r} value={r}>{"★".repeat(r)}</option>)}
        </select>
      </label>
      {active && <button className="link" onClick={onClear}>Clear filters</button>}
    </div>
  );
}

export { monthLabel };
