import type {
  CandidateProfile,
  DiscoveryConfigResponse,
  DiscoveryRun,
  JobSearchResponse,
  RecommendationOptions,
  RecommendationsResponse,
  SearchFilters,
  SourceCount,
} from "./types";

export const PAGE_SIZE = 20;

export class ApiError extends Error {}

async function getJson<T>(
  url: string,
  signal?: AbortSignal,
  init?: { method: string; body?: unknown },
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      signal,
      method: init?.method,
      headers: init?.body === undefined ? undefined : { "Content-Type": "application/json" },
      body: init?.body === undefined ? undefined : JSON.stringify(init.body),
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError("Could not reach the backend. Is it running on port 8000?");
  }
  if (!response.ok) {
    let detail = "";
    try {
      const body = await response.json();
      detail = typeof body?.detail === "string" ? `: ${body.detail}` : "";
      if (Array.isArray(body?.detail)) {
        detail = `: ${body.detail.map((d: { msg?: string }) => d.msg).join("; ")}`;
      }
    } catch {
      /* body was not JSON */
    }
    throw new ApiError(`Backend returned ${response.status}${detail}`);
  }
  return (await response.json()) as T;
}

export function buildSearchUrl(
  filters: SearchFilters,
  offset = 0,
  limit = PAGE_SIZE,
): string {
  const params = new URLSearchParams();
  if (filters.q.trim()) params.set("q", filters.q.trim());
  if (filters.location.trim()) params.set("location", filters.location.trim());
  if (filters.experience) params.set("experience", filters.experience);
  for (const source of filters.sources) params.append("source", source);
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  return `/api/v1/jobs?${params.toString()}`;
}

export function searchJobs(
  filters: SearchFilters,
  offset: number,
  signal?: AbortSignal,
): Promise<JobSearchResponse> {
  return getJson<JobSearchResponse>(buildSearchUrl(filters, offset), signal);
}

export function fetchSources(signal?: AbortSignal): Promise<SourceCount[]> {
  return getJson<SourceCount[]>("/api/v1/jobs/sources", signal);
}

export function fetchProfile(signal?: AbortSignal): Promise<CandidateProfile> {
  return getJson<CandidateProfile>("/api/v1/profile", signal);
}

export function saveProfile(profile: CandidateProfile): Promise<CandidateProfile> {
  return getJson<CandidateProfile>("/api/v1/profile", undefined, { method: "PUT", body: profile });
}

export function fetchDiscoveryConfig(signal?: AbortSignal): Promise<DiscoveryConfigResponse> {
  return getJson<DiscoveryConfigResponse>("/api/v1/discovery/config", signal);
}

export function saveDiscoveryConfig(settings: {
  sources: string[];
  limit_per_query: number;
}): Promise<DiscoveryConfigResponse> {
  return getJson<DiscoveryConfigResponse>("/api/v1/discovery/config", undefined, {
    method: "PUT",
    body: settings,
  });
}

export function fetchLatestRun(signal?: AbortSignal): Promise<DiscoveryRun | null> {
  return getJson<DiscoveryRun | null>("/api/v1/discovery/runs/latest", signal);
}

export function runDiscovery(): Promise<DiscoveryRun> {
  return getJson<DiscoveryRun>("/api/v1/discovery/run", undefined, { method: "POST" });
}

export function buildRecommendationsUrl(
  options: RecommendationOptions,
  offset = 0,
  limit = PAGE_SIZE,
): string {
  const params = new URLSearchParams();
  if (options.minScore > 0) params.set("min_score", String(options.minScore));
  params.set("sort", options.sort);
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  return `/api/v1/recommendations?${params.toString()}`;
}

export function fetchRecommendations(
  options: RecommendationOptions,
  offset: number,
  signal?: AbortSignal,
): Promise<RecommendationsResponse> {
  return getJson<RecommendationsResponse>(buildRecommendationsUrl(options, offset), signal);
}
