import { expect, it } from "vitest";

import { NAME_PATTERN, nameInput } from "./save";

// Browsers compile an input's `pattern` with the `v` flag; an invalid one is ignored
// without a word, and the form sends what the server then refuses ("Telegram hat
// nicht ganz funktioniert": a channel named "Test").
const compiles = (pattern: string) => new RegExp(`^(?:${pattern})$`, "v");

it("keeps every pattern in the console valid as browsers read it", () => {
  const files = import.meta.glob("../**/*.tsx", { query: "?raw", import: "default", eager: true });
  const broken = [];
  for (const [file, text] of Object.entries(files)) {
    if (file.includes(".test.")) continue;
    for (const [, pattern] of text.matchAll(/\bpattern="([^"]+)"/g)) {
      try {
        compiles(pattern ?? "");
      } catch {
        broken.push(`${file}: ${pattern ?? ""}`);
      }
    }
  }
  expect(broken).toEqual([]);
  expect(compiles(NAME_PATTERN).test("my-phone")).toBe(true);
  expect(compiles(NAME_PATTERN).test("Test")).toBe(false);
  expect(compiles(NAME_PATTERN).test("-x")).toBe(false);
});

it("makes a typed name fit", () => {
  expect(nameInput("Test")).toBe("test");
  expect(nameInput("Home Lab")).toBe("home-lab");
});
