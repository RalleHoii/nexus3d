import { useRef, useState } from "react";

import { api, type ImportMode, type ImportPreview } from "../api/client";
import { download } from "../ui/download";
import { DatabaseCopies } from "./DatabaseCopies";
import { Choice, Panel, type PanelProps, Submit } from "./kit";
import { errorText, inputClass, useSave } from "./save";

const CONFIGURATION =
  "One YAML file with sources, devices, checks and settings, in the same format as nexus.yaml. It never contains secrets: the AI provider's key is entered again after an import.";

function Names({ label, names, tone }: { label: string; names: string[]; tone: string }) {
  if (!names.length) return null;
  return (
    <li className="text-sm">
      <span className={`mono-label ${tone}`}>{label}</span> <span className="text-fg">{names.join(", ")}</span>
    </li>
  );
}

/** Export and import of the configuration (ADR 0016). `importOnly` for the setup assistant
 * and the Add dialog. */
export function BackupPanel({ submitLabel, onSaved, importOnly = false, defaultMode }: PanelProps & {
  importOnly?: boolean;
  defaultMode?: ImportMode;
}) {
  const [exportError, setExportError] = useState<string | null>(null);
  const [content, setContent] = useState("");
  const [mode, setMode] = useState<ImportMode>(defaultMode ?? (importOnly ? "replace" : "merge"));
  // The preview and what it was made for: Import applies exactly that, and only while
  // the text and mode are still the same.
  const [shown, setShown] = useState<{ text: string; how: ImportMode; result: ImportPreview } | null>(null);
  const [checking, setChecking] = useState(false);
  const latest = useRef(0);
  const save = useSave(({ text, how }: { text: string; how: ImportMode }) => api.importSettings(text, how));
  const preview = shown && shown.text === content && shown.how === mode ? shown.result : null;

  const forget = () => {
    latest.current += 1; // answers to earlier previews are ignored
    setShown(null);
    setChecking(false);
  };

  const check = (text: string, how: ImportMode) => {
    const request = (latest.current += 1);
    setChecking(true);
    setShown(null);
    const show = (result: ImportPreview) => {
      if (request !== latest.current) return;
      setShown({ text, how, result });
      setChecking(false);
    };
    api
      .previewImport(text, how)
      .then(show)
      .catch((e: unknown) => {
        show({ valid: false, errors: [errorText(e)], added: [], changed: [], removed: [], unchanged: [], settings: [], notes: [] });
      });
  };

  return (
    <Panel
      title={importOnly ? "Import a configuration" : "Backup"}
      intro={
        importOnly
          ? CONFIGURATION
          : "Two kinds: copies of the whole database, to recover after a loss, and the configuration as a file, to move or version your setup."
      }
    >
      {!importOnly ? <DatabaseCopies /> : null}
      {!importOnly ? (
        <p role="note" className="mb-6 rounded-md border border-line bg-bg p-3 text-sm text-muted">
          A copy of the data folder or volume also holds <code className="font-mono">secret.key</code>, which opens
          the stored passwords and tokens. Keep such copies as safe as the server, or keep the key apart:{" "}
          <code className="font-mono">NEXUS3D_SECRET_KEY_FILE</code> pointing at a Docker secret or a mount of its own
          (see the comment in <code className="font-mono">docker-compose.yml</code>).
        </p>
      ) : null}
      {!importOnly ? (
        <>
          <h3 className="text-base font-medium text-fg">Configuration file</h3>
          <p className="mb-4 mt-1 text-sm text-muted">{CONFIGURATION}</p>
        </>
      ) : null}
      {!importOnly ? (
        <section aria-label="Export" className="mb-6">
          <button
            type="button"
            onClick={() => {
              setExportError(null);
              api
                .exportSettings()
                .then((text) => {
                  download(text, "nexus3d-config.yaml");
                })
                .catch((e: unknown) => {
                  setExportError(errorText(e));
                });
            }}
            className="rounded-md border border-line-strong px-3 py-2 text-sm text-fg hover:border-ember"
          >
            Download configuration
          </button>
          {exportError ? <p role="alert" className="mt-2 text-sm text-down">{exportError}</p> : null}
        </section>
      ) : null}
      <form
        aria-label="Import"
        onSubmit={(event) => {
          event.preventDefault();
          if (!shown || !preview?.valid) return;
          save.mutate({ text: shown.text, how: shown.how }, { onSuccess: () => onSaved?.() });
        }}
      >
        <label className="block">
          <span className="mono-label text-faint">File</span>
          <input
            aria-label="Configuration file"
            type="file"
            accept=".yaml,.yml,.json,application/yaml,application/json,text/yaml"
            className="mt-1 block text-sm text-muted file:mr-3 file:rounded-md file:border file:border-line file:bg-bg file:px-3 file:py-1.5 file:text-fg"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (!file) return;
              void file.text().then((text) => {
                setContent(text);
                check(text, mode);
              });
            }}
          />
        </label>
        <label className="mt-3 block">
          <span className="mono-label text-faint">or paste it</span>
          <textarea
            aria-label="Configuration"
            rows={6}
            value={content}
            onChange={(e) => {
              setContent(e.target.value);
              forget();
            }}
            className={`mt-1 font-mono ${inputClass}`}
          />
        </label>
        <div className="mt-3 space-y-2">
          <Choice name="import-mode" checked={mode === "merge"} onChange={() => { setMode("merge"); forget(); }} label="Merge" hint="Add and update; keep sources the file does not mention." />
          <Choice name="import-mode" checked={mode === "replace"} onChange={() => { setMode("replace"); forget(); }} label="Replace" hint="Make the configuration exactly what the file says." />
        </div>
        <button
          type="button"
          disabled={!content.trim() || checking}
          onClick={() => { check(content, mode); }}
          className="mono-label mt-3 rounded-md border border-line px-3 py-1.5 text-muted hover:text-fg disabled:opacity-40"
        >
          {checking ? "Checking…" : "Preview"}
        </button>
        {preview ? (
          <div aria-label="Import preview" className="mt-4 rounded-md border border-line bg-bg p-3">
            {preview.valid ? (
              <ul className="space-y-1">
                <Names label="add" names={preview.added} tone="text-healthy" />
                <Names label="change" names={preview.changed} tone="text-degraded" />
                <Names label="remove" names={preview.removed} tone="text-down" />
                <Names label="keep" names={preview.unchanged} tone="text-faint" />
                {preview.settings.map((s) => (
                  <li key={s} className="text-sm"><span className="mono-label text-degraded">set</span> {s}</li>
                ))}
                {preview.notes.map((n) => (
                  <li key={n} className="text-sm text-muted"><span className="mono-label text-faint">note</span> {n}</li>
                ))}
                {!preview.added.length && !preview.changed.length && !preview.removed.length && !preview.settings.length ? (
                  <li className="text-sm text-faint">Nothing would change.</li>
                ) : null}
              </ul>
            ) : (
              <ul role="alert" className="space-y-1 text-sm text-down">
                {preview.errors.map((e) => (
                  <li key={e}>{e}</li>
                ))}
              </ul>
            )}
          </div>
        ) : null}
        {preview?.valid ? (
          <Submit label={submitLabel} busy={save.isPending} error={save.error} saved={save.isSuccess} />
        ) : null}
      </form>
    </Panel>
  );
}
