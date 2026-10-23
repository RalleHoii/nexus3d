import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { api, type BackupStatus } from "../api/client";
import { localTime, timeAgo } from "../ui/time";
import { Pinned, Submit } from "./kit";
import { every, size } from "./copies";
import { errorText, inputClass } from "./save";

const small = "mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg disabled:opacity-40";

function Form({ status }: { status: BackupStatus }) {
  const client = useQueryClient();
  const ids = { interval: useId(), keep: useId(), folder: useId() };
  const fallback = status.database ? `${status.database.replace(/\/[^/]*$/, "")}/backups` : "";
  const [interval, setEvery] = useState(status.interval_hours);
  const [keep, setKeep] = useState(String(status.keep));
  const [folder, setFolder] = useState(status.directory === fallback ? "" : (status.directory ?? ""));
  const save = useMutation({
    mutationFn: () => api.setBackups({ interval_hours: interval, keep: Number(keep), directory: folder.trim() || null }),
    onSuccess: (next) => {
      client.setQueryData(["backups"], next);
    },
  });
  const intervals = status.intervals.includes(interval) ? status.intervals : [...status.intervals, interval].sort((a, b) => a - b);
  const keepValid = /^\d+$/.test(keep) && Number(keep) >= 1 && Number(keep) <= 365;
  return (
    <form
      aria-label="Database copies"
      onSubmit={(event) => {
        event.preventDefault();
        if (keepValid) save.mutate();
      }}
      className="mt-4 grid gap-4 sm:grid-cols-2"
    >
      <div>
        <label htmlFor={ids.interval} className="mono-label text-faint">
          Copy automatically
        </label>
        <select
          id={ids.interval}
          value={interval}
          onChange={(e) => {
            setEvery(Number(e.target.value));
          }}
          className={`mt-1 ${inputClass}`}
        >
          {intervals.map((h) => (
            <option key={h} value={h}>
              {every(h)}
            </option>
          ))}
        </select>
      </div>
      <div>
        <label htmlFor={ids.keep} className="mono-label text-faint">
          Keep the newest
        </label>
        <input
          id={ids.keep}
          type="number"
          min={1}
          max={365}
          value={keep}
          onChange={(e) => {
            setKeep(e.target.value);
          }}
          className={`mt-1 ${inputClass}`}
        />
      </div>
      <div className="sm:col-span-2">
        <label htmlFor={ids.folder} className="mono-label text-faint">
          Folder
        </label>
        <input
          id={ids.folder}
          value={folder}
          placeholder={`${fallback} (default)`}
          onChange={(e) => {
            setFolder(e.target.value);
          }}
          className={`mt-1 font-mono ${inputClass}`}
        />
        <p className="mt-1 text-xs text-faint">
          An absolute path on the server. In the container only <span className="font-mono">/data</span> and folders
          you mount are kept, e.g. a NAS share with <span className="font-mono">-v /mnt/nas/nexus3d:/backups</span>{" "}
          and <span className="font-mono">/backups</span> here.
        </p>
      </div>
      <div className="sm:col-span-2 -mt-4">
        <Submit
          label="Save"
          busy={save.isPending}
          error={save.error}
          saved={save.isSuccess}
          disabled={!keepValid}
          hint="Keep 1 to 365 copies"
        />
      </div>
    </form>
  );
}

/** Settings → Backup: copies of the whole database, how often, how many, where. */
export function DatabaseCopies() {
  const client = useQueryClient();
  const status = useQuery({ queryKey: ["backups"], queryFn: ({ signal }) => api.backups(signal) });
  const [error, setError] = useState<unknown>(null);
  const copy = useMutation({
    mutationFn: () => api.copyDatabase(),
    onMutate: () => {
      setError(null);
    },
    onSuccess: (next) => {
      client.setQueryData(["backups"], next);
    },
    onError: setError,
  });
  const data = status.data;
  return (
    <section aria-label="Copies of the database" className="mb-10">
      <h3 className="text-base font-medium text-fg">Copies of the database</h3>
      <p className="mt-1 text-sm text-muted">
        Everything (accounts, history, settings, inventory) is in one database. Its copies bring it all back after a
        loss; the secrets in them are encrypted, and the key is not in them: keep it apart.
      </p>
      {!data ? (
        <p className="mt-3 text-sm text-muted">{status.isError ? errorText(status.error) : "Loading…"}</p>
      ) : !data.available ? (
        <p className="mt-3 text-sm text-muted">This server does not keep its data in a SQLite file: copy it with your database's own tools.</p>
      ) : (
        <>
          <p className="mt-3 text-sm">
            <span className="mono-label text-faint">Database</span>{" "}
            <span className="font-mono text-fg">{data.database}</span>{" "}
            <span className="text-faint">({size(data.database_bytes)})</span>
          </p>
          {data.pinned ? (
            <div className="mt-3 space-y-2">
              <Pinned what="NEXUS3D_BACKUP_*" />
              <p className="text-sm text-muted">
                {every(data.interval_hours)}, the newest {data.keep} kept, in <span className="font-mono">{data.directory}</span>.
              </p>
            </div>
          ) : (
            <Form status={data} />
          )}
          <div className="mt-6 flex flex-wrap items-center gap-3">
            <button type="button" className={small} disabled={copy.isPending} onClick={() => { copy.mutate(); }}>
              {copy.isPending ? "Copying…" : "Copy now"}
            </button>
            <span role="status" className="text-sm text-muted">
              {data.last_error ? (
                <span className="text-down">Last copy failed: {data.last_error}</span>
              ) : data.last_at ? (
                <>
                  Last copy <time dateTime={data.last_at} title={localTime(data.last_at)}>{timeAgo(data.last_at)}</time>
                </>
              ) : null}
            </span>
          </div>
          {error ? (
            <p role="alert" className="mt-2 text-sm text-down">
              {errorText(error)}
            </p>
          ) : null}
          {data.copies.length ? (
            <ul aria-label="Copies" className="mt-4 divide-y divide-line rounded-md border border-line">
              {data.copies.map((c) => (
                <li key={c.name} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                  <span>
                    <time dateTime={c.at} className="text-fg">{localTime(c.at)}</time>
                    <span className="ml-2 text-faint">{size(c.bytes)}</span>
                  </span>
                  <span className="font-mono text-xs text-faint">{c.name}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-4 text-sm text-faint">No copies yet.</p>
          )}
          <p className="mt-4 text-xs text-faint">
            To put a copy back, stop the console first, then:{" "}
            <span className="font-mono text-muted">
              docker compose run --rm nexus3d nexus3d restore {data.directory}/&lt;copy&gt;
            </span>
          </p>
        </>
      )}
    </section>
  );
}
