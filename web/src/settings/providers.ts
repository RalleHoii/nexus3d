import type { AssistantUpdate } from "../api/client";

type Provider = AssistantUpdate["provider"];

/** A provider as offered in the console (ADR 0019): fills in the address, says where data goes. */
export interface ProviderPreset {
  id: string;
  label: string;
  provider: Provider;
  /** Prefilled server address (OpenAI-compatible only). */
  baseUrl?: string;
  /** What to write as the model, as a placeholder. */
  model?: string;
  key: "required" | "optional" | "none";
  /** Where the redacted evidence of an investigation is sent. */
  destination: string;
  /** Runs on your own hardware: nothing reaches a third party. */
  local?: boolean;
  /** OpenRouter can route only to endpoints without data retention. */
  zdr?: boolean;
}

export const PRESETS: ProviderPreset[] = [
  {
    id: "none",
    label: "No AI",
    provider: "none",
    key: "none",
    destination: "Nothing leaves this server: investigations end with the rule-based report.",
  },
  {
    id: "anthropic",
    label: "Anthropic (Claude)",
    provider: "anthropic",
    model: "claude-opus-5-5; or e.g. claude-sonnet-5-5, claude-fable-5-2",
    key: "required",
    destination: "api.anthropic.com, run by Anthropic. Their data and retention policy applies.",
  },
  {
    id: "openai",
    label: "OpenAI",
    provider: "openai-compatible",
    baseUrl: "https://api.openai.com/v1",
    model: "a model name, e.g. from platform.openai.com",
    key: "required",
    destination: "api.openai.com, run by OpenAI. Their data and retention policy applies.",
  },
  {
    id: "openrouter",
    label: "OpenRouter",
    provider: "openai-compatible",
    baseUrl: "https://openrouter.ai/api/v1",
    model: "provider/model, e.g. from openrouter.ai/models",
    key: "required",
    destination:
      "openrouter.ai, which passes the request on to the provider of the chosen model. Each provider has its own retention policy.",
    zdr: true,
  },
  {
    id: "gemini",
    label: "Google Gemini",
    provider: "openai-compatible",
    baseUrl: "https://generativelanguage.googleapis.com/v1beta/openai",
    model: "a Gemini model name",
    key: "required",
    destination: "generativelanguage.googleapis.com, run by Google. Their terms for the Gemini API apply.",
  },
  {
    id: "mistral",
    label: "Mistral",
    provider: "openai-compatible",
    baseUrl: "https://api.mistral.ai/v1",
    model: "a Mistral model name",
    key: "required",
    destination: "api.mistral.ai, run by Mistral AI. Their data and retention policy applies.",
  },
  {
    id: "ollama",
    label: "Ollama",
    provider: "openai-compatible",
    baseUrl: "http://127.0.0.1:11434/v1",
    model: "a pulled model, e.g. from ollama list",
    key: "optional",
    destination: "The Ollama server at this address, on your own hardware.",
    local: true,
  },
  {
    id: "lmstudio",
    label: "LM Studio",
    provider: "openai-compatible",
    baseUrl: "http://127.0.0.1:1234/v1",
    model: "the loaded model",
    key: "optional",
    destination: "The LM Studio server at this address, on your own hardware.",
    local: true,
  },
  {
    id: "vllm",
    label: "vLLM",
    provider: "openai-compatible",
    baseUrl: "http://127.0.0.1:8000/v1",
    model: "the served model",
    key: "optional",
    destination: "The vLLM server at this address, on your own hardware.",
    local: true,
  },
  {
    id: "custom",
    label: "Other OpenAI-compatible server",
    provider: "openai-compatible",
    model: "model name",
    key: "optional",
    destination: "The server at the address you enter.",
  },
];

function host(url: string | null | undefined): string | null {
  try {
    return url ? new URL(url).host : null;
  } catch {
    return null;
  }
}

export function hostname(url: string | null | undefined): string | null {
  try {
    return url ? new URL(url).hostname.replace(/^\[|\]$/g, "") : null;
  } catch {
    return null;
  }
}

/** Loopback, private ranges and names without a public domain: a server nearby. */
export function isLocalHost(name: string | null): boolean {
  if (!name) return false;
  return (
    /^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|169\.254\.)/.test(name) ||
    /^(::1|f[cd][0-9a-f]{2}:.*|fe80:.*)$/i.test(name) ||
    !name.includes(".") ||
    /\.(local|lan|internal|home\.arpa)$/i.test(name)
  );
}

/** Whether `preset` describes where `url` really is. */
function fits(preset: ProviderPreset, url: string | null): boolean {
  if (preset.id === "custom") return true;
  if (preset.local) return isLocalHost(hostname(url));
  return Boolean(preset.baseUrl) && hostname(preset.baseUrl) === hostname(url);
}

/** The preset stored settings belong to: the stored choice, else guessed from the address. */
const CUSTOM: ProviderPreset = PRESETS[PRESETS.length - 1] as ProviderPreset;
const NONE: ProviderPreset = PRESETS[0] as ProviderPreset;

export function presetOf(provider: Provider, baseUrl: string | null, stored: string | null): ProviderPreset {
  if (provider !== "openai-compatible") return PRESETS.find((p) => p.provider === provider) ?? NONE;
  // A stored label counts only where it is true to the address: it says where data goes.
  const byId = PRESETS.find((p) => p.id === stored && p.provider === provider);
  if (byId && fits(byId, baseUrl)) return byId;
  const h = host(baseUrl);
  const guess = PRESETS.find((p) => p.baseUrl && host(p.baseUrl) === h);
  return guess && fits(guess, baseUrl) ? guess : CUSTOM;
}
