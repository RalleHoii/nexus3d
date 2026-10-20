export interface Health {
  status: "ok";
  version: string;
}

export async function fetchHealth(signal?: AbortSignal): Promise<Health> {
  const response = await fetch("/api/v1/health", { signal });
  if (!response.ok) throw new Error(`Health check failed: HTTP ${String(response.status)}`);
  return (await response.json()) as Health;
}
