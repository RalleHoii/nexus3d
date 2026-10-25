/** What a failure code of the AI assistant means, in words (chat, investigations,
 * the connection test). */
const FAILURES: Record<string, string> = {
  auth: "the provider refused the API key",
  payment_required: "the provider wants credits or payment (OpenRouter: also too few credits for the answer length)",
  not_found: "the provider does not know this model at this address, or no endpoint fits it",
  rate_limited: "the provider limits requests just now; try again later",
  unavailable: "the provider cannot be reached",
  timeout: "it took too long",
  bad_request: "the provider refused the request",
  refused: "the model declined to answer",
  truncated: "the answer was cut off",
  invalid_output: "the model's answer was not usable",
  turn_limit: "it needed too many steps; ask something narrower",
  interrupted: "the server restarted meanwhile",
  stopped: "you stopped it",
  busy: "the assistant was busy; ask again",
  empty_answer: "the model gave an empty answer",
  internal_error: "something went wrong on the server",
  switched_off: "AI was switched off meanwhile",
};

/** Codes where the provider's own reason helps: test the connection to see it. */
const PROVIDER = new Set(["auth", "payment_required", "not_found", "bad_request", "unavailable"]);

export function failureText(code: string | null | undefined): string {
  return (code && FAILURES[code]) ?? "it failed";
}

export function providerProblem(code: string | null | undefined): boolean {
  return Boolean(code && PROVIDER.has(code));
}
