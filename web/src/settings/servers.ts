/** The published agent image (signed, with an SBOM: `.github/workflows/images.yml`), the
 * 1.x line: a major release (2.x) is never pulled by itself. */
export const AGENT_IMAGE = "ghcr.io/rallehoii/nexus3d-agent:1";

/**
 * The commands that start the agent with a join token (ADR 0025). With `lan`, in the
 * host's network, so it can see the devices around it (ADR 0027); it still opens no
 * port. A console on plain `http://` (a home lab without TLS) gets
 * `NEXUS3D_AGENT_INSECURE=1`, which the agent allows only to private addresses.
 */
export function joinCommands(
  origin: string,
  token: string,
  { lan = true }: { lan?: boolean } = {},
): { run: string; compose: string } {
  const insecure = origin.startsWith("http://");
  const run = [
    "docker run -d --name nexus3d-agent --restart unless-stopped \\",
    ...(lan ? ["  --network host \\"] : []),
    "  --read-only --cap-drop ALL --security-opt no-new-privileges \\",
    '  --group-add "$(stat -c %g /var/run/docker.sock)" \\',
    "  -v /var/run/docker.sock:/var/run/docker.sock:ro \\",
    "  -v nexus3d-agent:/data \\",
    `  -e NEXUS3D_URL=${origin} \\`,
    `  -e NEXUS3D_JOIN_TOKEN=${token} \\`,
    ...(insecure ? ["  -e NEXUS3D_AGENT_INSECURE=1 \\"] : []),
    `  ${AGENT_IMAGE}`,
  ].join("\n");
  const compose = [
    "services:",
    "  nexus3d-agent:",
    `    image: ${AGENT_IMAGE}`,
    "    restart: unless-stopped",
    ...(lan ? ["    network_mode: host"] : []),
    "    read_only: true",
    "    cap_drop: [ALL]",
    "    security_opt: [no-new-privileges:true]",
    "    group_add: [\"<group id of /var/run/docker.sock>\"]",
    "    environment:",
    `      NEXUS3D_URL: ${origin}`,
    `      NEXUS3D_JOIN_TOKEN: ${token}`,
    ...(insecure ? ['      NEXUS3D_AGENT_INSECURE: "1"'] : []),
    "    volumes:",
    "      - /var/run/docker.sock:/var/run/docker.sock:ro",
    "      - nexus3d-agent:/data",
    "volumes:",
    "  nexus3d-agent: {}",
  ].join("\n");
  return { run, compose };
}

/** An address that means "this machine" wherever it is used. */
export function isLoopback(hostname: string): boolean {
  const h = hostname.toLowerCase().replace(/^\[|\]$/g, "");
  return h === "localhost" || h.endsWith(".localhost") || h === "::1" || /^127\./.test(h);
}
