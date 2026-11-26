import { describe, expect, it } from "vitest";
import { buildSearchUrl } from "./api";
import { formatPosted, formatSalary, safeUrl, skillList, sourceLabel } from "./format";

describe("formatSalary", () => {
  it("returns null when nothing is stored", () => {
    expect(formatSalary(null)).toBeNull();
    expect(formatSalary({})).toBeNull();
    expect(formatSalary({ currency: "USD" })).toBeNull();
  });
  it("prefers the source display string", () => {
    expect(formatSalary({ raw: "₹3M - ₹8M INR", min: 3, max: 3, currency: "INR" })).toBe(
      "₹3M - ₹8M INR",
    );
  });
  it("ignores a structured (non-string) raw value", () => {
    expect(
      formatSalary({
        raw: { "@type": "MonetaryAmount" },
        min: 50000,
        max: 70000,
        currency: "EUR",
        unit: "YEAR",
      }),
    ).toBe("EUR 50,000 – 70,000 / year");
  });
  it("formats open-ended and single values", () => {
    expect(formatSalary({ min: 1000, currency: "USD" })).toBe("USD from 1,000");
    expect(formatSalary({ max: 2000 })).toBe("up to 2,000");
    expect(formatSalary({ value: 90000, currency: "USD", unit: "HOUR" })).toBe(
      "USD 90,000 / hour",
    );
  });
});

describe("formatPosted", () => {
  const now = new Date("2026-10-08T12:00:00Z");
  it("handles missing and invalid dates", () => {
    expect(formatPosted(null, now)).toBeNull();
    expect(formatPosted("nope", now)).toBeNull();
  });
  it("is relative for recent dates", () => {
    expect(formatPosted("2026-10-08T01:00:00Z", now)).toBe("Today");
    expect(formatPosted("2026-10-07T01:00:00Z", now)).toBe("Yesterday");
    expect(formatPosted("2026-10-03T12:00:00Z", now)).toBe("5 days ago");
  });
  it("is absolute for older dates", () => {
    expect(formatPosted("2026-01-15T12:00:00Z", now)).toMatch(/2026/);
  });
});

describe("helpers", () => {
  it("skillList keeps only strings", () => {
    expect(skillList(["Python", "", 3, "SQL"])).toEqual(["Python", "SQL"]);
    expect(skillList(null)).toEqual([]);
    expect(skillList({ a: 1 })).toEqual([]);
  });
  it("safeUrl allows only http(s)", () => {
    expect(safeUrl("https://x.com/a?b=1")).toBe("https://x.com/a?b=1");
    expect(safeUrl("javascript:alert(1)")).toBeNull();
    expect(safeUrl("not a url")).toBeNull();
    expect(safeUrl(null)).toBeNull();
  });
  it("sourceLabel falls back to the key", () => {
    expect(sourceLabel("yc")).toBe("Y Combinator");
    expect(sourceLabel("other")).toBe("other");
  });
});

describe("buildSearchUrl", () => {
  it("omits empty filters and repeats sources", () => {
    const url = buildSearchUrl(
      { q: " python ", location: "", experience: "2-5", sources: ["yc", "linkedin"] },
      20,
    );
    expect(url).toBe(
      "/api/v1/jobs?q=python&experience=2-5&source=yc&source=linkedin&limit=20&offset=20",
    );
  });
});
