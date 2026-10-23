# 0027: Device discovery through the agent

Status: accepted (2026-10-23). Requested by the maintainer ("found devices
appear by themselves, but can be excluded"; the method is Claude's choice: "something
safe and efficient that does not use too many resources"). The details below are open
to change.

## Context

The agent (ADR 0025) reads one Docker host. Everything else on the network (the router,
a NAS, printers, access points, servers without Docker) has to be declared by hand
(ADR 0016). The host the agent runs on already knows most of these devices: its kernel
keeps a table of the neighbours it has exchanged packets with (ARP for IPv4, neighbour
discovery for IPv6), with their hardware address and whether they answered recently.

Ways to find devices, and why only the first was chosen:

| Method | Packets to the devices | Privileges | Attack surface | Chosen |
|---|---|---|---|---|
| Read the kernel's neighbour table (netlink dump) | none | none | the kernel's own table | **yes** |
| Ping or ARP sweep of each subnet | one per address, regularly | `CAP_NET_RAW` (or traffic that looks like a scan) | raw sockets | no |
| Listen to mDNS / SSDP | none | multicast on the host network | parsing untrusted packets from anyone on the LAN | no |
| Run `nmap` or `arp-scan` | many | subprocess, often root | a second program | no |

Passive reading finds what the host talks to (in a home lab: the router, NAS, other
servers, the clients that use its services), not every phone on the Wi-Fi. That is the
useful part for a map of dependencies, and it costs one netlink request per sync.

## Decision

### In the agent

- A new operation **`neighbours`** (no parameters) in the fixed list. It reads the
  interface list and one netlink dump of the neighbour table (`RTM_GETNEIGH`, IPv4 and
  IPv6). It sends no packet to the devices, starts no process and needs no capability.
  The only packets are reverse-DNS questions to the host's own resolver (below).
- What it reports is filtered in the agent:
  - interfaces: up, with broadcast, not loopback or point-to-point, and not a virtual
    interface by name (`docker*`, `br-*`, `veth*`, `virbr*`, `cni*`, `flannel*`, `cali*`,
    `vxlan*`, `kube*`, `lxcbr*`, `lxdbr*`, `podman*`, `cilium*`, `weave*`, `vnet*`, `tap*`,
    `fwbr*`, `fwpr*`, `fwln*`, `tun*`, `wg*`); at most 32;
  - neighbours: on such an interface, with a unicast hardware address, in state
    reachable, delay, probe, stale or permanent (not incomplete or failed), and not one
    of the host's own addresses. IPv4 addresses must lie in a subnet of their
    interface. A device known only by an IPv6 link-local address is not shown (there
    is no address worth showing); with another address, link-local entries count as
    "reachable" too. Grouped by hardware address, each subnet once, at most 1024
    devices with 8 addresses each.
- **Names** come from reverse DNS (PTR) through the host's resolver, looked up in the
  background (a queue of at most 2048, 8 at a time, 2 s each), cached for an hour, and
  only accepted when they are valid host names of at most 253 characters. The answer
  never waits for DNS. These questions can reach the resolver's upstream (for example
  for global IPv6 addresses); `NEXUS3D_DISCOVERY_NAMES=off` asks none.
- `NEXUS3D_DISCOVERY=off` turns it off on the host: the agent then does not offer the
  operation, whatever the console wants.
- It needs the host's network namespace (`--network host` / `network_mode: host`);
  inside a container's own network it sees only Docker's bridge. The agent still opens
  no port. The join snippet includes it by default; the operator can untick it.
  Host networking adds little to an agent that already holds the Docker socket, but it
  is written down here.

### In the console

- Each server (an `agent` source) gains **`discovery`** (on by default) and
  **`excluded`**: a list of hardware addresses, kept in the settings and exported with
  the server like its name and zone.
- Every sync asks a connected agent that offers `neighbours` once. A failure of this
  step never fails the server's sync: the containers are still read, and the devices
  already known stay.
- **Resources:** each device is a `device` resource (`device:<mac>`), named after its
  PTR name or else its first address, with its hardware address, addresses, the time
  it was last in the table and `discovered: neighbour table` as attributes. Each subnet
  the host is on is a `network` resource (`lan:<subnet>`); the host and its devices are
  `member_of` it.
- **Status:** none. A discovered device is not monitored, so its status is unknown. The
  kernel's "reachable" only means the host talked to it in the last half minute; as a
  status it would flip with every quiet minute and fill the timeline, and "down" would
  be raised for every phone that leaves. Whoever wants a device watched declares it
  with a check by hand (ADR 0016).
- **Retention:** a device stays 24 hours after it was last in the table, so it does
  not flicker as the kernel forgets entries. This is kept in memory; after a restart
  devices return as they are seen again. A device no longer shown (excluded, gone for
  a day, discovery off) is **deleted** with its relations, not kept as removed: anyone
  on the LAN can invent hardware addresses, so they are no history. At most 256 new
  devices are taken from one report, 2048 per server in all.
- **One device, one resource:** when several agents see the same hardware address,
  the device is shown under the first of them by name that has discovery on and an
  agent offering it; the hardware addresses of the agent hosts themselves are never
  devices (they are hosts already). Each agent shows its own subnets.
- Addresses inside a Docker network of the same host are ignored (not those of
  macvlan or ipvlan networks, which are the LAN itself), so an agent without host
  networking finds nothing rather than Docker's gateway. The Servers list then says
  that the agent sees only its container network; it also says when the last read
  failed.
- **Excluding:** "Exclude from discovery" in a discovered device's menu
  (administrators), and the excluded list per server in **Settings → Servers** with
  "Include again" and the switch to turn discovery off for that server. An excluded
  device disappears at once and stays away until it is included again. Changes are
  sent as changes (exclude this, include that, on or off) and applied to the stored
  settings, so two administrators do not undo each other. Each is audited.

### Limits and trust

- Hardware addresses, addresses and names are **untrusted data**: anyone on the LAN can
  answer ARP or set a PTR name. They are validated (whole-string formats, lengths, no
  scoped IPv6 addresses, no subnet shorter than /8 or /32), shown as plain text, never
  used as tool arguments, and bounded. Faked devices can be excluded.
- An agent is trusted with what it reports: a taken-over agent with an earlier name
  can claim devices, or hide them by reporting their hardware addresses as its own.
  Revoking it ends that.
- No new tool: tools still take resource ids only (ADR 0004).

## Consequences

- Devices around each agent host appear without declaring them; their dependencies
  are still declared by hand.
- A device the host never talks to does not appear. A sweep could be added later as a
  separate, opt-in step if that turns out to be needed.
- Two agents in one subnet each show that subnet; a device appears once.
- The threat model gains: fake devices from the LAN, hostile reverse-DNS names.
