import type { FormEvent } from "react";
import { sourceLabel } from "../format";
import type { ExperienceBucket, SearchFilters, SourceCount } from "../types";

const EXPERIENCE_OPTIONS: { value: ExperienceBucket; label: string }[] = [
  { value: "", label: "Any experience" },
  { value: "0-2", label: "Entry (0–2 years)" },
  { value: "2-5", label: "Mid (2–5 years)" },
  { value: "5-10", label: "Senior (5–10 years)" },
  { value: "10+", label: "Expert (10+ years)" },
];

interface Props {
  filters: SearchFilters;
  sources: SourceCount[] | null;
  loading: boolean;
  onChange: (next: SearchFilters) => void;
  onSubmit: () => void;
}

export default function SearchForm({ filters, sources, loading, onChange, onSubmit }: Props) {
  const noSourceSelected = sources !== null && filters.sources.length === 0;

  function toggleSource(source: string) {
    const selected = filters.sources.includes(source)
      ? filters.sources.filter((s) => s !== source)
      : [...filters.sources, source];
    onChange({ ...filters, sources: selected });
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!noSourceSelected) onSubmit();
  }

  return (
    <form className="search" onSubmit={handleSubmit} aria-label="Job search">
      <div className="fields">
        <label className="field">
          <span>Role or keyword</span>
          <input
            type="search"
            name="q"
            value={filters.q}
            placeholder="e.g. backend engineer, python"
            onChange={(e) => onChange({ ...filters, q: e.target.value })}
          />
        </label>
        <label className="field">
          <span>Location</span>
          <input
            type="search"
            name="location"
            value={filters.location}
            placeholder="e.g. San Francisco, Bengaluru, Remote"
            onChange={(e) => onChange({ ...filters, location: e.target.value })}
          />
        </label>
        <label className="field">
          <span>Experience</span>
          <select
            name="experience"
            value={filters.experience}
            onChange={(e) =>
              onChange({ ...filters, experience: e.target.value as ExperienceBucket })
            }
          >
            {EXPERIENCE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <fieldset className="sources">
        <legend>Sources</legend>
        {sources === null ? (
          <span className="muted">Loading sources…</span>
        ) : (
          sources.map(({ source, count }) => (
            <label key={source} className={`check${count === 0 ? " disabled" : ""}`}>
              <input
                type="checkbox"
                name="source"
                value={source}
                checked={filters.sources.includes(source)}
                disabled={count === 0}
                onChange={() => toggleSource(source)}
              />
              <span>
                {sourceLabel(source)} <small>({count})</small>
              </span>
            </label>
          ))
        )}
      </fieldset>

      <div className="actions">
        <button type="submit" className="primary" disabled={loading || noSourceSelected}>
          {loading ? "Searching…" : "Search"}
        </button>
        {noSourceSelected && <span className="hint">Select at least one source.</span>}
      </div>
    </form>
  );
}
