import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchLatestRun, runDiscovery, saveProfile } from "./api";
import {
  describeExperience,
  EMPTY_PROFILE,
  parseTags,
  parseWhole,
  queryCount,
  summarizeRun,
  validateProfile,
} from "./profile";
import type { DiscoveryRun } from "./types";

describe("parseTags", () => {
  it("splits on commas/newlines, trims and de-duplicates case-insensitively", () => {
    expect(parseTags(" Python, sql\nPYTHON ,, Go  Lang ")).toEqual(["Python", "sql", "Go Lang"]);
  });
  it("skips values already present", () => {
    expect(parseTags("python, Rust", ["Python"])).toEqual(["Rust"]);
  });
});

describe("parseWhole", () => {
  it("handles empty, valid and invalid input", () => {
    expect(parseWhole("")).toBeNull();
    expect(parseWhole("5")).toBe(5);
    expect(parseWhole("-1")).toBeNull();
    expect(parseWhole("2.5")).toBeNull();
  });
});

describe("validateProfile", () => {
  it("rejects an inverted experience range", () => {
    expect(
      validateProfile({ ...EMPTY_PROFILE, experience_min_years: 6, experience_max_years: 2 }),
    ).toMatch(/cannot exceed/);
    expect(validateProfile({ ...EMPTY_PROFILE, experience_min_years: 2 })).toBeNull();
  });
});

describe("discovery helpers", () => {
  it("describes experience", () => {
    const e = (lo: number | null, hi: number | null) =>
      describeExperience({ experience_min_years: lo, experience_max_years: hi });
    expect(e(null, null)).toBe("Any");
    expect(e(2, 5)).toBe("2–5 years");
    expect(e(3, null)).toBe("3+ years");
    expect(e(null, 4)).toBe("Up to 4 years");
  });
  it("counts role x location queries, treating no locations as one", () => {
    expect(queryCount({ roles: ["a", "b"], locations: ["x", "y", "z"] })).toBe(6);
    expect(queryCount({ roles: ["a", "b"], locations: [] })).toBe(2);
  });
  it("summarizes a run", () => {
    const run = {
      total_fetched: 10,
      total_created: 4,
      total_unchanged: 5,
      total_updated: 1,
      results: [
        { source: "yc", errors: [] },
        { source: "naukri", errors: ["boom"] },
      ],
    } as unknown as DiscoveryRun;
    expect(summarizeRun(run)).toEqual({
      fetched: 10,
      created: 4,
      alreadyKnown: 6,
      failedSources: 1,
    });
  });
});

describe("API client", () => {
  afterEach(() => vi.unstubAllGlobals());

  function stubFetch(response: Record<string, unknown>) {
    const fn = vi.fn().mockResolvedValue({ ok: true, status: 200, ...response });
    vi.stubGlobal("fetch", fn);
    return fn;
  }

  it("PUTs the profile as JSON", async () => {
    const fn = stubFetch({ json: async () => EMPTY_PROFILE });
    await saveProfile(EMPTY_PROFILE);
    const [url, init] = fn.mock.calls[0];
    expect(url).toBe("/api/v1/profile");
    expect(init.method).toBe("PUT");
    expect(init.headers).toEqual({ "Content-Type": "application/json" });
    expect(JSON.parse(init.body)).toEqual(EMPTY_PROFILE);
  });

  it("POSTs discovery without a body", async () => {
    const fn = stubFetch({ json: async () => ({ id: "r1" }) });
    await runDiscovery();
    const [url, init] = fn.mock.calls[0];
    expect(url).toBe("/api/v1/discovery/run");
    expect(init.method).toBe("POST");
    expect(init.body).toBeUndefined();
  });

  it("surfaces backend error details", async () => {
    stubFetch({
      ok: false,
      status: 422,
      json: async () => ({ detail: "Add at least one target role" }),
    });
    await expect(runDiscovery()).rejects.toThrow(
      "Backend returned 422: Add at least one target role",
    );
  });

  it("returns null when there is no previous run", async () => {
    stubFetch({ json: async () => null });
    expect(await fetchLatestRun()).toBeNull();
  });
});
