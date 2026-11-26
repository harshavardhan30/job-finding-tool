import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, fetchSources, PAGE_SIZE, searchJobs } from "../api";
import JobCard from "../components/JobCard";
import SearchForm from "../components/SearchForm";
import type { Job, SearchFilters, SourceCount } from "../types";

type Status = "loading" | "error" | "done";

const EMPTY_FILTERS: SearchFilters = { q: "", location: "", experience: "", sources: [] };

function isAbort(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

function errorMessage(err: unknown): string {
  return err instanceof ApiError || err instanceof Error ? err.message : "Something went wrong.";
}

export default function JobsPage() {
  const [filters, setFilters] = useState<SearchFilters>(EMPTY_FILTERS);
  const [applied, setApplied] = useState<SearchFilters>(EMPTY_FILTERS);
  const [sources, setSources] = useState<SourceCount[] | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [total, setTotal] = useState(0);
  const [status, setStatus] = useState<Status>("loading");
  const [error, setError] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const controller = useRef<AbortController | null>(null);

  const run = useCallback(async (next: SearchFilters, offset: number) => {
    controller.current?.abort();
    const ctrl = new AbortController();
    controller.current = ctrl;
    const append = offset > 0;
    if (append) setLoadingMore(true);
    else setStatus("loading");
    try {
      const result = await searchJobs(next, offset, ctrl.signal);
      setJobs((prev) => (append ? [...prev, ...result.items] : result.items));
      setTotal(result.total);
      setApplied(next);
      setError(null);
      setStatus("done");
    } catch (err) {
      if (isAbort(err)) return;
      setError(errorMessage(err));
      setStatus("error");
    } finally {
      if (controller.current === ctrl) setLoadingMore(false);
    }
  }, []);

  // Initial load: discover sources, pre-select those with data, show the latest jobs.
  useEffect(() => {
    const ctrl = new AbortController();
    fetchSources(ctrl.signal)
      .then((list) => {
        setSources(list);
        const initial: SearchFilters = {
          ...EMPTY_FILTERS,
          sources: list.filter((s) => s.count > 0).map((s) => s.source),
        };
        setFilters(initial);
        void run(initial, 0);
      })
      .catch((err) => {
        if (isAbort(err)) return;
        setSources([]);
        setError(errorMessage(err));
        setStatus("error");
      });
    return () => ctrl.abort();
  }, [run]);

  const totalStored = sources?.reduce((sum, s) => sum + s.count, 0) ?? 0;
  const loading = status === "loading";
  const filtered = Boolean(applied.q.trim() || applied.location.trim() || applied.experience);

  return (
    <>
      <p className="muted lede">
        Search jobs stored from LinkedIn, Indeed, Naukri, Wellfound, Y Combinator and career sites.
      </p>

      <SearchForm
        filters={filters}
        sources={sources}
        loading={loading}
        onChange={setFilters}
        onSubmit={() => void run(filters, 0)}
      />

      <main aria-live="polite">
        {status === "error" && (
          <div className="state error" role="alert">
            <strong>Couldn’t load jobs.</strong>
            <span>{error}</span>
            <button type="button" onClick={() => window.location.reload()}>
              Try again
            </button>
          </div>
        )}

        {status === "loading" && (
          <div className="state" role="status">
            <span>
              <span className="spinner" aria-hidden="true" />
              Loading jobs…
            </span>
          </div>
        )}

        {status === "done" && (
          <>
            <p className="count" data-testid="result-count">
              {total === 0 ? "0 jobs" : `${total.toLocaleString()} ${total === 1 ? "job" : "jobs"}`}
              {total > 0 && jobs.length < total && ` · showing ${jobs.length}`}
            </p>

            {jobs.length === 0 ? (
              <div className="state empty">
                {totalStored === 0 ? (
                  <>
                    <strong>No jobs stored yet.</strong>
                    <span>Run an ingestion (see the README), then search again.</span>
                  </>
                ) : (
                  <>
                    <strong>No jobs match your search.</strong>
                    <span>
                      {filtered
                        ? "Try fewer keywords, a different location, or more sources."
                        : "Try selecting more sources."}
                      {applied.experience &&
                        " Experience filters only include jobs that state years of experience."}
                    </span>
                  </>
                )}
              </div>
            ) : (
              <>
                <div className="grid">
                  {jobs.map((job) => (
                    <JobCard key={job.id} job={job} />
                  ))}
                </div>
                {jobs.length < total && (
                  <div className="more-row">
                    <button
                      type="button"
                      onClick={() => void run(applied, jobs.length)}
                      disabled={loadingMore}
                    >
                      {loadingMore
                        ? "Loading…"
                        : `Show ${Math.min(PAGE_SIZE, total - jobs.length)} more`}
                    </button>
                  </div>
                )}
              </>
            )}
          </>
        )}
      </main>
    </>
  );
}
