import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { ApiError, fetchProfile, saveProfile } from "../api";
import TagInput from "../components/TagInput";
import { EMPTY_PROFILE, parseWhole, validateProfile } from "../profile";
import type { CandidateProfile, WorkArrangement } from "../types";

const ARRANGEMENTS: { value: WorkArrangement; label: string }[] = [
  { value: "any", label: "No preference" },
  { value: "remote", label: "Remote" },
  { value: "hybrid", label: "Hybrid" },
  { value: "onsite", label: "On-site" },
];

type Status = "loading" | "ready" | "saving" | "saved";

export default function ProfilePage() {
  const [profile, setProfile] = useState<CandidateProfile>(EMPTY_PROFILE);
  const [status, setStatus] = useState<Status>("loading");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    fetchProfile(ctrl.signal)
      .then((p) => {
        setProfile(p);
        setStatus("ready");
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Could not load profile.");
        setStatus("ready");
      });
    return () => ctrl.abort();
  }, []);

  function update(patch: Partial<CandidateProfile>) {
    setProfile((p) => ({ ...p, ...patch }));
    if (status === "saved") setStatus("ready");
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const invalid = validateProfile(profile);
    if (invalid) {
      setError(invalid);
      return;
    }
    setStatus("saving");
    setError(null);
    try {
      setProfile(await saveProfile(profile));
      setStatus("saved");
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "Save failed.");
      setStatus("ready");
    }
  }

  if (status === "loading") {
    return (
      <div className="state" role="status">
        Loading profile…
      </div>
    );
  }

  return (
    <form className="search profile" onSubmit={onSubmit} aria-label="Candidate profile">
      <TagInput
        label="Target roles"
        values={profile.target_roles}
        placeholder="e.g. Backend Engineer (press Enter to add)"
        onChange={(target_roles) => update({ target_roles })}
      />
      <TagInput
        label="Preferred locations"
        values={profile.locations}
        placeholder="e.g. Bengaluru, Remote"
        onChange={(locations) => update({ locations })}
      />
      <TagInput
        label="Skills"
        values={profile.skills}
        placeholder="e.g. Python, SQL"
        onChange={(skills) => update({ skills })}
      />

      <div className="fields">
        <label className="field">
          <span>Min. experience (years)</span>
          <input
            type="number"
            min={0}
            max={60}
            value={profile.experience_min_years ?? ""}
            onChange={(e) => update({ experience_min_years: parseWhole(e.target.value) })}
          />
        </label>
        <label className="field">
          <span>Max. experience (years)</span>
          <input
            type="number"
            min={0}
            max={60}
            value={profile.experience_max_years ?? ""}
            onChange={(e) => update({ experience_max_years: parseWhole(e.target.value) })}
          />
        </label>
        <label className="field">
          <span>Minimum salary (per year)</span>
          <input
            type="number"
            min={0}
            step={1000}
            value={profile.min_salary ?? ""}
            onChange={(e) => update({ min_salary: parseWhole(e.target.value) })}
          />
        </label>
        <label className="field">
          <span>Salary currency (e.g. INR, USD)</span>
          <input
            maxLength={3}
            value={profile.salary_currency ?? ""}
            placeholder="INR"
            onChange={(e) => update({ salary_currency: e.target.value.toUpperCase() || null })}
          />
        </label>
        <label className="field">
          <span>Work arrangement</span>
          <select
            value={profile.work_arrangement}
            onChange={(e) => update({ work_arrangement: e.target.value as WorkArrangement })}
          >
            {ARRANGEMENTS.map((a) => (
              <option key={a.value} value={a.value}>
                {a.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Education</span>
          <input
            value={profile.education ?? ""}
            placeholder="e.g. B.Tech Computer Science"
            onChange={(e) => update({ education: e.target.value || null })}
          />
        </label>
      </div>

      {error && (
        <div className="state error" role="alert">
          {error}
        </div>
      )}
      <div className="actions">
        <button type="submit" className="primary" disabled={status === "saving"}>
          {status === "saving" ? "Saving…" : "Save profile"}
        </button>
        {status === "saved" && (
          <span className="hint" role="status">
            Profile saved.
          </span>
        )}
      </div>
    </form>
  );
}
