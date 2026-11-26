import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, fetchRecommendations, PAGE_SIZE } from "../api";
import { safeUrl, sourceLabel } from "../format";
import {
  componentRows,
  labelText,
  limitChips,
  MIN_SCORE_OPTIONS,
  SORT_OPTIONS,
} from "../recommend";
import type { RecommendationOptions, RecommendationSort, RecommendedJob } from "../types";

type Status = "loading" | "error" | "done";

function isAbort(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

function Chips({ values, kind }: { values: string[]; kind: "matched" | "missing" }) {
  const { shown, hidden } = limitChips(values, 8);
  return (
    <>
      {shown.map((v) => (
        <li key={v} className={`chip ${kind}`}>
          {v}
        </li>
      ))}
      {hidden > 0 && <li className="chip more">+{hidden} more</li>}
    </>
  );
}

function RecommendationCard({ job }: { job: RecommendedJob }) {
  const { match } = job;
  const url = safeUrl(job.job_url);
  const meta = [job.company, job.location, sourceLabel(job.source)].filter(Boolean).join(" · ");
  const tags = [job.work_arrangement, job.seniority, job.salary_text].filter(Boolean) as string[];

  return (
    <article className="card rec" aria-label={job.title}>
      <div className="rec-head">
        <div className={`score ${match.label}`} title={labelText(match.label)}>
          <strong>{match.score}%</strong>
          <span>{labelText(match.label)}</span>
        </div>
        <div className="rec-title">
          <h3>{job.title}</h3>
          <p className="muted">{meta}</p>
          {tags.length > 0 && (
            <p className="rec-tags">
              {tags.map((t) => (
                <span key={t} className="badge">
                  {t}
                </span>
              ))}
            </p>
          )}
        </div>
        {url ? (
          <a className="button primary" href={url} target="_blank" rel="noopener noreferrer">
            View Job
          </a>
        ) : (
          <span className="muted">No link available</span>
        )}
      </div>

      <p className="explain">{match.explanation}</p>

      {(match.matched_skills.length > 0 || match.missing_skills.length > 0) && (
        <div className="skill-groups">
          {match.matched_skills.length > 0 && (
            <div>
              <h4>Matched skills</h4>
              <ul className="chips">
                <Chips values={match.matched_skills} kind="matched" />
              </ul>
            </div>
          )}
          {match.missing_skills.length > 0 && (
            <div>
              <h4>Missing skills</h4>
              <ul className="chips">
                <Chips values={match.missing_skills} kind="missing" />
              </ul>
            </div>
          )}
        </div>
      )}

      {job.important_requirements.length > 0 && (
        <div>
          <h4>Important requirements</h4>
          <ul className="reqs">
            {job.important_requirements.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
      )}

      {match.blockers.length > 0 && (
        <ul className="blockers" aria-label="Potential blockers">
          {match.blockers.map((b) => (
            <li key={b}>⚠ {b}</li>
          ))}
        </ul>
      )}

      <details className="breakdown">
        <summary>Score breakdown</summary>
        <dl>
          {componentRows(match).map((row) => (
            <div key={row.key}>
              <dt>{row.label}</dt>
              <dd title={row.note ?? undefined}>
                {row.percent === null ? <span className="muted">unknown</span> : `${row.percent}%`}
              </dd>
            </div>
          ))}
        </dl>
        <p className="hint">Unknown means the job or your profile has no data; it counts as neutral.</p>
      </details>
    </article>
  );
}

export default function RecommendedPage() {
  const [options, setOptions] = useState<RecommendationOptions>({ minScore: 0, sort: "score" });
  const [items, setItems] = useState<RecommendedJob[]>([]);
  const [total, setTotal] = useState(0);
  const [profileEmpty, setProfileEmpty] = useState(false);
  const [status, setStatus] = useState<Status>("loading");
  const [error, setError] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const controller = useRef<AbortController | null>(null);

  const load = useCallback(async (next: RecommendationOptions, offset: number) => {
    controller.current?.abort();
    const ctrl = new AbortController();
    controller.current = ctrl;
    const append = offset > 0;
    if (append) setLoadingMore(true);
    else setStatus("loading");
    try {
      const result = await fetchRecommendations(next, offset, ctrl.signal);
      setItems((prev) => (append ? [...prev, ...result.items] : result.items));
      setTotal(result.total);
      setProfileEmpty(result.profile_empty);
      setError(null);
      setStatus("done");
    } catch (err) {
      if (isAbort(err)) return;
      setError(err instanceof ApiError || err instanceof Error ? err.message : "Something went wrong.");
      setStatus("error");
    } finally {
      if (controller.current === ctrl) setLoadingMore(false);
    }
  }, []);

  useEffect(() => {
    void load(options, 0);
    return () => controller.current?.abort();
  }, [options, load]);

  return (
    <>
      <p className="muted lede">
        Jobs ranked against your saved profile. Missing information is treated as neutral, never as
        a mismatch.
      </p>

      <div className="search rec-controls">
        <label className="field">
          <span>Minimum match</span>
          <select
            value={options.minScore}
            onChange={(e) => setOptions({ ...options, minScore: Number(e.target.value) })}
          >
            {MIN_SCORE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Sort by</span>
          <select
            value={options.sort}
            onChange={(e) => setOptions({ ...options, sort: e.target.value as RecommendationSort })}
          >
            {SORT_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <main aria-live="polite">
        {status === "error" && (
          <div className="state error" role="alert">
            <strong>Couldn’t load recommendations.</strong>
            <span>{error}</span>
            <button type="button" onClick={() => void load(options, 0)}>
              Try again
            </button>
          </div>
        )}
        {status === "loading" && (
          <div className="state" role="status">
            Ranking jobs…
          </div>
        )}
        {status === "done" && profileEmpty && (
          <div className="state empty">
            <strong>Set up your profile first.</strong>
            <span>
              Add target roles or skills on the <a href="#/profile">Profile</a> page to get
              recommendations.
            </span>
          </div>
        )}
        {status === "done" && !profileEmpty && (
          <>
            <p className="count" data-testid="result-count">
              {total.toLocaleString()} {total === 1 ? "job" : "jobs"}
              {total > 0 && items.length < total && ` · showing ${items.length}`}
            </p>
            {items.length === 0 ? (
              <div className="state empty">
                <strong>No jobs match yet.</strong>
                <span>Lower the minimum match, or run discovery to fetch more jobs.</span>
              </div>
            ) : (
              <div className="rec-list">
                {items.map((job) => (
                  <RecommendationCard key={job.id} job={job} />
                ))}
              </div>
            )}
            {items.length < total && (
              <div className="more-row">
                <button
                  type="button"
                  onClick={() => void load(options, items.length)}
                  disabled={loadingMore}
                >
                  {loadingMore ? "Loading…" : `Show ${Math.min(PAGE_SIZE, total - items.length)} more`}
                </button>
              </div>
            )}
          </>
        )}
      </main>
    </>
  );
}
