import { THEME_IDS, THEMES, type ThemeId } from "./themes";

/** A small picture of the theme: its surfaces, text, accent and status colours. */
function Swatch({ id }: { id: ThemeId }) {
  const t = THEMES[id].tokens;
  return (
    <span
      aria-hidden
      className="flex h-14 w-full flex-col justify-between overflow-hidden rounded-md border p-2"
      style={{ background: t.bg, borderColor: t.lineStrong }}
    >
      <span className="flex items-center gap-1.5">
        <span className="h-1.5 w-10 rounded-full" style={{ background: t.fg }} />
        <span className="h-1.5 w-6 rounded-full" style={{ background: t.muted }} />
      </span>
      <span className="flex items-end justify-between">
        <span className="flex gap-1">
          {(["healthy", "degraded", "down"] as const).map((s) => (
            <span key={s} className="h-2.5 w-2.5 rounded-sm" style={{ background: t.status[s] }} />
          ))}
        </span>
        <span className="h-3 w-8 rounded" style={{ background: t.ember }} />
      </span>
    </span>
  );
}

/** Choose a theme, or (with `automatic`) none of one's own. */
export function ThemePicker({ name, value, onChange, automatic }: {
  name: string;
  value: ThemeId | null;
  onChange: (value: ThemeId | null) => void;
  /** The "no own choice" option, with what it means. */
  automatic: { label: string; hint: string };
}) {
  return (
    <div role="radiogroup" aria-label="Theme" className="grid gap-2 sm:grid-cols-2">
      <label className="flex cursor-pointer flex-col gap-1 rounded-md border border-line p-3 hover:border-line-strong has-[:checked]:border-ember sm:col-span-2">
        <span className="flex items-center gap-2">
          <input
            type="radio"
            name={name}
            checked={value === null}
            onChange={() => {
              onChange(null);
            }}
            className="accent-[var(--ember)]"
          />
          <span className="text-sm text-fg">{automatic.label}</span>
        </span>
        <span className="pl-6 text-xs text-muted">{automatic.hint}</span>
      </label>
      {THEME_IDS.map((id) => (
        <label
          key={id}
          className="flex cursor-pointer flex-col gap-2 rounded-md border border-line p-3 hover:border-line-strong has-[:checked]:border-ember"
        >
          <Swatch id={id} />
          <span className="flex items-center gap-2">
            <input
              type="radio"
              name={name}
              checked={value === id}
              onChange={() => {
                onChange(id);
              }}
              className="accent-[var(--ember)]"
            />
            <span className="text-sm text-fg">{THEMES[id].label}</span>
          </span>
          <span className="pl-6 text-xs text-muted">{THEMES[id].hint}</span>
        </label>
      ))}
    </div>
  );
}
