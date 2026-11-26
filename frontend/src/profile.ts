import type { CandidateProfile, DiscoveryConfig, DiscoveryRun, SourceResult } from "./types";

export const EMPTY_PROFILE: CandidateProfile = {
  target_roles: [],
  locations: [],
  skills: [],
  experience_min_years: null,
  experience_max_years: null,
  min_salary: null,
  salary_currency: null,
  work_arrangement: "any",
  education: null,
};

/** Split text on commas or newlines; trims and drops empties and case-insensitive repeats. */
export function parseTags(text: string, existing: string[] = []): string[] {
  const seen = new Set(existing.map((t) => t.toLowerCase()));
  const out: string[] = [];
  for (const part of text.split(/[,\n]/)) {
    const tag = part.trim().replace(/\s+/g, " ");
    if (tag && !seen.has(tag.toLowerCase())) {
      seen.add(tag.toLowerCase());
      out.push(tag);
    }
  }
  return out;
}

/** Empty input -> null; otherwise a whole number (negatives and fractions -> null). */
export function parseWhole(text: string): number | null {
  if (!text.trim()) return null;
  const n = Number(text);
  return Number.isInteger(n) && n >= 0 ? n : null;
}

/** Returns an error message, or null when the profile can be saved. */
export function validateProfile(p: CandidateProfile): string | null {
  const { experience_min_years: lo, experience_max_years: hi } = p;
  if (lo !== null && hi !== null && lo > hi) {
    return "Minimum experience cannot exceed maximum experience.";
  }
  return null;
}

export function describeExperience(
  c: Pick<DiscoveryConfig, "experience_min_years" | "experience_max_years">,
): string {
  const { experience_min_years: lo, experience_max_years: hi } = c;
  if (lo === null && hi === null) return "Any";
  if (lo !== null && hi !== null) return `${lo}–${hi} years`;
  return lo !== null ? `${lo}+ years` : `Up to ${hi} years`;
}

/** Number of role x location queries each source will receive (before the server-side cap). */
export function queryCount(config: Pick<DiscoveryConfig, "roles" | "locations">): number {
  return config.roles.length * Math.max(config.locations.length, 1);
}

export interface RunSummary {
  fetched: number;
  created: number;
  /** Jobs that were already stored (unchanged, or refreshed with new data). */
  alreadyKnown: number;
  failedSources: number;
}

export function hasErrors(result: SourceResult): boolean {
  return result.errors.length > 0;
}

export function summarizeRun(run: DiscoveryRun): RunSummary {
  return {
    fetched: run.total_fetched,
    created: run.total_created,
    alreadyKnown: run.total_unchanged + run.total_updated,
    failedSources: run.results.filter(hasErrors).length,
  };
}

export function runStatusLabel(status: DiscoveryRun["status"]): string {
  return { succeeded: "Succeeded", partial: "Partially succeeded", failed: "Failed" }[status];
}
