import { Component, type ReactNode } from "react";

import { NewVersionError } from "./chunks";

/** Around a part loaded on demand (the 3D views): instead of a black area, it says what
 * happened and offers to reload. */
export class ChunkBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  override state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  override render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const update = error instanceof NewVersionError;
    return (
      <div role="alert" className="grid h-full place-items-center p-4">
        <div className="max-w-sm rounded-lg border border-line bg-raised px-4 py-3 text-sm">
          <p className="text-fg">
            {update ? "A new version of Nexus3d is available." : "This view could not be shown."}
          </p>
          <p className="mt-1 text-muted">
            {update ? "Reload the page to use it." : "Reloading the page usually helps."}
          </p>
          <button
            type="button"
            onClick={() => {
              window.location.reload();
            }}
            className="mono-label mt-3 rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg"
          >
            Reload
          </button>
        </div>
      </div>
    );
  }
}
