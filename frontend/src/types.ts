export interface AlsoOn {
  source: string;
  job_url: string | null;
}

export interface Job {
  id: string;
  title: string;
  company: string | null;
  location: string | null;
  source: string;
  job_url: string | null;
  posted_at: string | null;
  first_seen_at: string;
  salary: Record<string, unknown> | null;
  skills: unknown[] | Record<string, unknown> | null;
  experience: Record<string, unknown> | unknown[] | null;
  employment_type: string | null;
  work_arrangement: string | null;
  description_snippet: string | null;
  also_on: AlsoOn[];
}

export interface JobSearchResponse {
  total: number;
  limit: number;
  offset: number;
  items: Job[];
}

export interface SourceCount {
  source: string;
  count: number;
}

export type ExperienceBucket = "" | "0-2" | "2-5" | "5-10" | "10+";

export interface SearchFilters {
  q: string;
  location: string;
  experience: ExperienceBucket;
  sources: string[];
}

export type WorkArrangement = "any" | "remote" | "hybrid" | "onsite";

export interface CandidateProfile {
  target_roles: string[];
  locations: string[];
  skills: string[];
  experience_min_years: number | null;
  experience_max_years: number | null;
  min_salary: number | null;
  salary_currency: string | null;
  work_arrangement: WorkArrangement;
  education: string | null;
}

export interface DiscoveryConfig {
  roles: string[];
  locations: string[];
  experience_min_years: number | null;
  experience_max_years: number | null;
  sources: string[];
  limit_per_query: number;
}

export interface DiscoveryConfigResponse {
  config: DiscoveryConfig;
  available_sources: string[];
}

export interface SourceResult {
  source: string;
  queries: number;
  queries_skipped: number;
  fetched: number;
  created: number;
  updated: number;
  unchanged: number;
  errors: string[];
}

export interface DiscoveryRun {
  id: string;
  status: "succeeded" | "partial" | "failed";
  started_at: string;
  finished_at: string;
  config: DiscoveryConfig;
  results: SourceResult[];
  total_fetched: number;
  total_created: number;
  total_updated: number;
  total_unchanged: number;
}

export type MatchLabel = "strong" | "good" | "partial" | "weak";
export type RecommendationSort = "score" | "newest";

export interface MatchComponent {
  /** 0..1, or null when the job or profile has no data for this dimension. */
  score: number | null;
  note: string | null;
}

export interface Match {
  score: number;
  label: MatchLabel;
  components: Record<string, MatchComponent>;
  matched_skills: string[];
  missing_skills: string[];
  missing_preferred_skills: string[];
  blockers: string[];
  explanation: string;
}

export interface RecommendedJob {
  id: string;
  title: string;
  company: string | null;
  location: string | null;
  source: string;
  job_url: string | null;
  posted_at: string | null;
  first_seen_at: string;
  work_arrangement: string | null;
  seniority: string | null;
  salary_text: string | null;
  important_requirements: string[];
  match: Match;
}

export interface RecommendationsResponse {
  total: number;
  limit: number;
  offset: number;
  profile_empty: boolean;
  items: RecommendedJob[];
}

export interface RecommendationOptions {
  minScore: number;
  sort: RecommendationSort;
}
