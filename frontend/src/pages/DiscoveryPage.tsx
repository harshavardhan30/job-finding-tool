import { useEffect, useState } from "react";
import {
  ApiError,
  fetchDiscoveryConfig,
  fetchLatestRun,
  runDiscovery,
  saveDiscoveryConfig,
} from "../api";
import { sourceLabel } from "../format";
import {
  describeExperience,
  hasErrors,
  queryCount,
  runStatusLabel,
  summarizeRun,
} from "../profile";
import type { DiscoveryConfigResponse, DiscoveryRun } from "../types";

function message(err: unknown): string {
  return err instanceof ApiError || err instanceof Error ? err.message : "Something went wrong.";
}

export default function DiscoveryPage({ onOpenProfile }: { onOpenProfile: () => void }) {
  const [cfg, setCfg] = useState<DiscoveryConfigResponse | null>(null);
  const [run, setRun] = useState<DiscoveryRun | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([fetchDiscoveryConfig(ctrl.signal), fetchLatestRun(ctrl.signal)])
      .then(([c, r]) => {
        setCfg(c);
        setRun(r);
        setLoaded(true);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(message(err));
        setLoaded(true);
      });
    return () => ctrl.abort();
  }, []);

  if (!loaded) {
    return (
      <div className="state" role="status">
        Loading discovery…
      </div>
    );
  }
  if (!cfg) {
    return (
      <div className="state error" role="alert">
        {error}
      </div>
    );
  }

  const { config, available_sources } = cfg;
  const noRoles = config.roles.length === 0;

  async function toggleSource(source: string) {
    const sources = config.sources.includes(source)
      ? config.sources.filter((s) => s !== source)
      : [...config.sources, source];
    if (sources.length === 0) return;
    try {
      setCfg(await saveDiscoveryConfig({ sources, limit_per_query: config.limit_per_query }));
      setError(null);
    } catch (err) {
      setError(message(err));
    }
  }

  async function onRun() {
    setRunning(true);
    setError(null);
    try {
      setRun(await runDiscovery());
    } catch (err) {
      setError(message(err));
    } finally {
      setRunning(false);
    }
  }

  const summary = run ? summarizeRun(run) : null;

  return (
    <div className="discovery">
      <section className="search" aria-label="Discovery configuration">
        <h2>Discovery configuration</h2>
        <dl className="config">
          <dt>Roles</dt>
          <dd>{noRoles ? <span className="muted">None yet</span> : config.roles.join(", ")}</dd>
          <dt>Locations</dt>
          <dd>{config.locations.join(", ") || <span className="muted">Any</span>}</dd>
          <dt>Experience</dt>
          <dd>{describeExperience(config)}</dd>
        </dl>
        <p className="hint">
          Roles, locations and experience come from your{" "}
          <button type="button" className="link" onClick={onOpenProfile}>
            profile
          </button>
          . Each source is queried once per role × location ({queryCount(config)} queries, up to{" "}
          {config.limit_per_query} jobs each).
        </p>

        <fieldset className="sources">
          <legend>Sources</legend>
          {available_sources.map((source) => (
            <label key={source} className="check">
              <input
                type="checkbox"
                checked={config.sources.includes(source)}
                disabled={running}
                onChange={() => void toggleSource(source)}
              />
              <span>{sourceLabel(source)}</span>
            </label>
          ))}
        </fieldset>

        <div className="actions">
          <button
            type="button"
            className="primary"
            disabled={running || noRoles}
            onClick={() => void onRun()}
          >
            {running ? "Running discovery…" : "Run discovery"}
          </button>
          {noRoles && <span className="hint">Add a target role in your profile first.</span>}
          {running && <span className="hint">This can take a few minutes.</span>}
        </div>
      </section>

      {error && (
        <div className="state error" role="alert">
          {error}
        </div>
      )}

      <section aria-label="Last discovery run">
        <h2>Last discovery run</h2>
        {!run || !summary ? (
          <div className="state empty">
            <strong>No discovery runs yet.</strong>
            <span>Run discovery to fetch jobs that match your profile.</span>
          </div>
        ) : (
          <>
            <p className="muted" data-testid="run-meta">
              {runStatusLabel(run.status)} · {new Date(run.finished_at).toLocaleString()}
            </p>
            <div className="stats">
              <div className="stat">
                <strong>{summary.fetched}</strong>
                <span>Fetched</span>
              </div>
              <div className="stat">
                <strong>{summary.created}</strong>
                <span>New jobs</span>
              </div>
              <div className="stat">
                <strong>{summary.alreadyKnown}</strong>
                <span>Duplicates / unchanged</span>
              </div>
              <div className="stat">
                <strong>{summary.failedSources}</strong>
                <span>Sources with errors</span>
              </div>
            </div>
            <table className="results">
              <thead>
                <tr>
                  <th>Source</th>
                  <th>Fetched</th>
                  <th>New</th>
                  <th>Updated</th>
                  <th>Unchanged</th>
                  <th>Errors</th>
                </tr>
              </thead>
              <tbody>
                {run.results.map((r) => (
                  <tr key={r.source} className={hasErrors(r) ? "row-error" : undefined}>
                    <td>{sourceLabel(r.source)}</td>
                    <td>{r.fetched}</td>
                    <td>{r.created}</td>
                    <td>{r.updated}</td>
                    <td>{r.unchanged}</td>
                    <td>
                      {hasErrors(r) ? (
                        <ul>
                          {r.errors.map((e) => (
                            <li key={e}>{e}</li>
                          ))}
                        </ul>
                      ) : (
                        "—"
                      )}
                      {r.queries_skipped > 0 && (
                        <small className="muted">{r.queries_skipped} queries skipped (cap)</small>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>
    </div>
  );
}
