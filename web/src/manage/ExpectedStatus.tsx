import { useId, useState } from "react";

import { inputClass } from "../settings/save";
import { type Expect, formatExpect, modeOf, type Mode, parseExpect } from "./statusCodes";

export type { Expect };

/** Which HTTP answers count as healthy (live test 2026-12-19: 3xx counted, unasked). */
export function ExpectedStatus({ value, onChange, onError }: {
  value: Expect;
  onChange: (value: Expect) => void;
  /** The custom list does not parse (or does again): the form should not save. */
  onError: (error: string | null) => void;
}) {
  const id = useId();
  const [mode, setMode] = useState<Mode>(modeOf(value));
  const [text, setText] = useState(modeOf(value) === "custom" ? formatExpect(value) : "200");
  const custom = mode === "custom" ? parseExpect(text) : null;
  const choose = (next: Mode) => {
    setMode(next);
    if (next === "default") {
      onChange([]);
      onError(null);
    } else if (next === "2xx") {
      onChange(["2xx"]);
      onError(null);
    } else {
      const parsed = parseExpect(text);
      if ("value" in parsed) onChange(parsed.value);
      onError("error" in parsed ? parsed.error : null);
    }
  };
  return (
    <div className="block">
      <label htmlFor={`${id}-mode`} className="mono-label text-faint">
        Healthy when the answer is
      </label>
      <select
        id={`${id}-mode`}
        value={mode}
        onChange={(e) => {
          choose(e.target.value as Mode);
        }}
        className={`mt-1 ${inputClass}`}
      >
        <option value="default">2xx or 3xx (a redirect counts)</option>
        <option value="2xx">2xx only</option>
        <option value="custom">These codes…</option>
      </select>
      {mode === "custom" ? (
        <>
          <input
            aria-label="Expected status codes"
            aria-invalid={custom && "error" in custom ? true : undefined}
            aria-describedby={`${id}-codes`}
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              const parsed = parseExpect(e.target.value);
              if ("value" in parsed) onChange(parsed.value);
              onError("error" in parsed ? parsed.error : null);
            }}
            placeholder="200, 204, 401"
            className={`mt-2 font-mono ${inputClass}`}
          />
          <span id={`${id}-codes`} className={`mt-1 block text-xs ${custom && "error" in custom ? "text-down" : "text-faint"}`}>
            {custom && "error" in custom ? custom.error : "Codes and classes, separated by commas: 200, 204, 3xx"}
          </span>
        </>
      ) : null}
    </div>
  );
}
