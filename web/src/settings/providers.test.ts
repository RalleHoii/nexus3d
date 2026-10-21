import { describe, expect, it } from "vitest";

import { PRESETS, presetOf } from "./providers";

describe("provider presets", () => {
  it("fill in the address of hosted and local servers", () => {
    const urls = Object.fromEntries(PRESETS.map((p) => [p.id, p.baseUrl]));
    expect(urls.openrouter).toBe("https://openrouter.ai/api/v1");
    expect(urls.ollama).toBe("http://127.0.0.1:11434/v1");
    expect(PRESETS.filter((p) => p.zdr).map((p) => p.id)).toEqual(["openrouter"]);
    for (const p of PRESETS) expect(p.destination.length).toBeGreaterThan(10);
  });

  it("are recognised from stored settings", () => {
    expect(presetOf("openai-compatible", "https://openrouter.ai/api/v1", null).id).toBe("openrouter");
    expect(presetOf("openai-compatible", "http://192.168.1.10:11434/v1", "ollama").id).toBe("ollama");
    expect(presetOf("openai-compatible", "http://192.0.2.10:9999/v1", null).id).toBe("custom");
    expect(presetOf("anthropic", null, null).id).toBe("anthropic");
    // A stored preset of another provider is not trusted over the provider itself.
    expect(presetOf("none", null, "openrouter").id).toBe("none");
  });
});
