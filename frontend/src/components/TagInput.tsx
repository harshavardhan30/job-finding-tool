import { useState } from "react";
import type { KeyboardEvent } from "react";
import { parseTags } from "../profile";

interface Props {
  label: string;
  values: string[];
  placeholder?: string;
  onChange: (next: string[]) => void;
}

/** Multi-value text field: Enter or comma adds, Backspace on empty input removes the last. */
export default function TagInput({ label, values, placeholder, onChange }: Props) {
  const [draft, setDraft] = useState("");

  function commit(text = draft) {
    const added = parseTags(text, values);
    if (added.length) onChange([...values, ...added]);
    setDraft("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter" || event.key === ",") {
      event.preventDefault();
      commit();
    } else if (event.key === "Backspace" && !draft && values.length) {
      onChange(values.slice(0, -1));
    }
  }

  return (
    <div className="field">
      <span>{label}</span>
      <div className="tags">
        {values.map((value) => (
          <span key={value} className="tag">
            {value}
            <button
              type="button"
              aria-label={`Remove ${value}`}
              onClick={() => onChange(values.filter((v) => v !== value))}
            >
              ×
            </button>
          </span>
        ))}
        <input
          aria-label={label}
          value={draft}
          placeholder={values.length ? "" : placeholder}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          onBlur={() => commit()}
        />
      </div>
    </div>
  );
}
