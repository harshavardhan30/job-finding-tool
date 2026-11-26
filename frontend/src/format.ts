const SOURCE_LABELS: Record<string, string> = {
  linkedin: "LinkedIn",
  indeed: "Indeed",
  naukri: "Naukri",
  wellfound: "Wellfound",
  yc: "Y Combinator",
  career_site: "Career Sites",
};

export function sourceLabel(source: string): string {
  return SOURCE_LABELS[source] ?? source;
}

const UNIT_LABELS: Record<string, string> = {
  YEAR: "year",
  MONTH: "month",
  WEEK: "week",
  DAY: "day",
  HOUR: "hour",
};

function num(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "" && !Number.isNaN(Number(value))) {
    return Number(value);
  }
  return null;
}

/**
 * Salary text from what the source stored. Prefers the source's own display string
 * (`raw`), which avoids showing mis-parsed numbers; returns null when nothing is stored.
 */
export function formatSalary(salary: Record<string, unknown> | null): string | null {
  if (!salary) return null;
  if (typeof salary.raw === "string" && salary.raw.trim()) return salary.raw.trim();

  const min = num(salary.min);
  const max = num(salary.max);
  const value = num(salary.value);
  const currency = typeof salary.currency === "string" ? salary.currency : "";
  const fmt = (n: number) => n.toLocaleString("en-US", { maximumFractionDigits: 0 });

  let amount: string | null = null;
  if (min !== null && max !== null) amount = min === max ? fmt(min) : `${fmt(min)} – ${fmt(max)}`;
  else if (min !== null) amount = `from ${fmt(min)}`;
  else if (max !== null) amount = `up to ${fmt(max)}`;
  else if (value !== null) amount = fmt(value);
  if (amount === null) return null;

  const unit =
    typeof salary.unit === "string" ? UNIT_LABELS[salary.unit.toUpperCase()] : undefined;
  return [currency, amount].filter(Boolean).join(" ") + (unit ? ` / ${unit}` : "");
}

export function formatPosted(iso: string | null, now: Date = new Date()): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  const days = Math.floor((now.getTime() - date.getTime()) / 86_400_000);
  if (days < 0) return date.toLocaleDateString("en-US", { dateStyle: "medium" });
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 30) return `${days} days ago`;
  return date.toLocaleDateString("en-US", { dateStyle: "medium" });
}

export function skillList(skills: unknown): string[] {
  if (!Array.isArray(skills)) return [];
  return skills.filter((s): s is string => typeof s === "string" && s.trim() !== "");
}

/** Only http(s) links are ever rendered as a link target. */
export function safeUrl(url: string | null): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}
