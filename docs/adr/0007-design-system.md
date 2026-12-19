# 0007: Visual design system

Status: accepted (2026-10-20)

## Context

The console should look like a precise technical instrument, consistent with
the maintainer's existing visual language, while staying readable during an
incident and accessible.

## Decision

- **Palette:** deep neutral black surfaces (`bg`, `raised`, `elev`), warm white
  text (`fg`, `muted`, `faint`), hairline borders (`line`, `line-strong`).
- **One brand accent, ember (`#ff6a3d`),** for interaction only: focus rings,
  selection, primary actions, the wordmark caret. It never encodes status.
- **Status palette, separate from the accent:** `healthy #5ccf9a`,
  `degraded #e8b24a`, `down #ff5468`, `unknown #84817b`. All have a contrast
  ratio of at least 4.5:1 on every surface colour. Status is always shown with a
  second cue (shape, icon or label), never colour alone.
- **Typography:** Mona Sans (variable) for text, IBM Plex Mono for labels,
  identifiers, metrics and log output (`mono-label` utility). Both are
  self-hosted via Fontsource (SIL OFL 1.1, bundling permitted) so the console
  works offline and does not contact third-party font CDNs.
- **Styling:** Tailwind CSS v4 with the tokens above defined in `web/src/index.css`.
- **Motion:** short, purposeful transitions only; everything respects
  `prefers-reduced-motion`. No custom cursors, smooth-scroll hijacking or intro
  animations: this is a working tool.
- **Recurring patterns:** terminal-style panels for evidence and logs,
  uptime-strip style bars for status history, cards with hairline borders.

## Consequences

Status colours that are close in hue to ember (`down`) must always carry their
icon or label. Personal branding (names, photos, personal logos) is not part of
this repository.

## Addendum (2026-12-19): form field borders

The edge of a form field (input, select, text area) uses its own token,
`line-control`, at 3:1 or more against every surface in every theme (WCAG 1.4.11);
the hairline `line` stays for cards and dividers. A focused field turns its border to
the accent and adds a one-pixel accent ring outside it. Checkboxes and radio buttons
are drawn by the browser in the theme's colour scheme, with the accent when checked.
`themes.test.ts` checks both ratios for every theme.
