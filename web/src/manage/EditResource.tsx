import { useState } from "react";

import type { Resource } from "../api/client";
import type { Handle } from "./managed";
import { type DependencyOption, ResourceForm } from "./ResourceForm";
import type { ResourceActions } from "./useResourceActions";
import { WebsiteForm } from "./WebsiteForm";

/** Editing in the detail panel: the same forms as in the Add dialog. */
export function EditResource({ resource, handle, actions, options, zones, focus, onDone }: {
  resource: Resource;
  handle: Handle;
  actions: ResourceActions;
  options: DependencyOption[];
  zones: string[];
  focus: "name" | "dependency";
  onDone: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const run = (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    action().then(
      () => {
        setBusy(false);
        onDone();
      },
      (e: unknown) => {
        setBusy(false);
        setError(e);
      },
    );
  };

  if (handle.kind === "website") {
    const website = actions.websiteOf(handle);
    if (!website) return <p className="text-sm text-muted">Loading…</p>;
    return (
      <WebsiteForm
        label={`Edit ${resource.name}`}
        value={website}
        submitLabel="Save"
        busy={busy}
        error={error}
        onCancel={onDone}
        onSubmit={({ url, name, zone, expect_status }) => {
          run(() =>
            actions.saveWebsite(resource, handle, { ...website, url, name: name || website.name, zone, expect_status }),
          );
        }}
      />
    );
  }
  const value = actions.manualOf(handle);
  if (!value) return <p className="text-sm text-muted">Loading…</p>;
  return (
    <ResourceForm
      label={`Edit ${resource.name}`}
      value={value}
      options={options.filter((o) => o.ref !== value.name && o.ref !== `${handle.source}/${value.name}`)}
      zones={zones}
      submitLabel="Save"
      busy={busy}
      error={error}
      focus={focus}
      narrow
      onCancel={onDone}
      onSubmit={(next) => {
        run(() => actions.saveManual(resource, handle, next));
      }}
    />
  );
}
