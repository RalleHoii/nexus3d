declare const __BUILD__: { time: string; commit: string } | undefined;

/** When and from which commit this console was built: shown to tell which version runs. */
export const BUILD: { time: string; commit: string } =
  typeof __BUILD__ === "undefined" ? { time: "", commit: "" } : __BUILD__;
