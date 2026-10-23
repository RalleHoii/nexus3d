/**
 * The commands that start the agent with a join token (ADR 0025). With `lan`, in the
 * host's network, so it can see the devices around it (ADR 0027); it still opens no
 * port.
 */
export function joinCommands(
  origin: string,
  token: string,
  { lan = true }: { lan?: boolean } = {},
): { run: string; compose: string } {
  const run = [
    "docker run -d --name nexus3d-agent --restart unless-stopped \\",
    ...(lan ? ["  --network host \\"] : []),
    "  --read-only --cap-drop ALL --security-opt no-new-privileges \\",
    '  --group-add "$(stat -c %g /var/run/docker.sock)" \\',
    "  -v /var/run/docker.sock:/var/run/docker.sock:ro \\",
    "  -v nexus3d-agent:/data \\",
    `  -e NEXUS3D_URL=${origin} \\`,
    `  -e NEXUS3D_JOIN_TOKEN=${token} \\`,
    "  nexus3d-agent",
  ].join("\n");
  const compose = [
    "services:",
    "  nexus3d-agent:",
    "    image: nexus3d-agent",
    "    restart: unless-stopped",
    ...(lan ? ["    network_mode: host"] : []),
    "    read_only: true",
    "    cap_drop: [ALL]",
    "    security_opt: [no-new-privileges:true]",
    "    group_add: [\"<group id of /var/run/docker.sock>\"]",
    "    environment:",
    `      NEXUS3D_URL: ${origin}`,
    `      NEXUS3D_JOIN_TOKEN: ${token}`,
    "    volumes:",
    "      - /var/run/docker.sock:/var/run/docker.sock:ro",
    "      - nexus3d-agent:/data",
    "volumes:",
    "  nexus3d-agent: {}",
  ].join("\n");
  return { run, compose };
}
