import type { Match, MatchLabel, RecommendationSort } from "./types";

export const MIN_SCORE_OPTIONS = [
  { value: 0, label: "Any match" },
  { value: 45, label: "45%+ (partial or better)" },
  { value: 60, label: "60%+ (good or better)" },
  { value: 75, label: "75%+ (strong only)" },
];

export const SORT_OPTIONS: { value: RecommendationSort; label: string }[] = [
  { value: "score", label: "Best match" },
  { value: "newest", label: "Newest" },
];

const LABEL_TEXT: Record<MatchLabel, string> = {
  strong: "Strong match",
  good: "Good match",
  partial: "Partial match",
  weak: "Weak match",
};

export function labelText(label: MatchLabel): string {
  return LABEL_TEXT[label];
}

const COMPONENT_ORDER: [string, string][] = [
  ["role", "Role"],
  ["skills", "Skills"],
  ["experience", "Experience"],
  ["location", "Location"],
  ["work_arrangement", "Work style"],
  ["salary", "Salary"],
];

export interface ComponentRow {
  key: string;
  label: string;
  /** Whole percent, or null when there is not enough data to judge (shown as "unknown"). */
  percent: number | null;
  note: string | null;
}

export function componentRows(match: Match): ComponentRow[] {
  return COMPONENT_ORDER.filter(([key]) => key in match.components).map(([key, label]) => {
    const c = match.components[key];
    return {
      key,
      label,
      percent: c.score === null ? null : Math.round(c.score * 100),
      note: c.note,
    };
  });
}

/** Show at most `limit` chips and report how many were left out. */
export function limitChips(values: string[], limit: number): { shown: string[]; hidden: number } {
  return { shown: values.slice(0, limit), hidden: Math.max(0, values.length - limit) };
}
