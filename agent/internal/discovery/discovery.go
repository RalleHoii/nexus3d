// Package discovery finds the devices around the host (ADR 0027) without sending a
// packet: it reads the kernel's neighbour table (ARP and IPv6 neighbour discovery) and
// the interface list, and reports the neighbours on the host's real networks.
package discovery

import (
	"encoding/binary"
	"net"
	"net/netip"
	"slices"
	"strings"
)

// Limits of one report (ADR 0027).
const (
	MaxInterfaces = 32
	MaxDevices    = 1024
	MaxAddresses  = 8
)

// Kernel neighbour states (linux/neighbour.h).
const (
	nudIncomplete = 0x01
	nudReachable  = 0x02
	nudStale      = 0x04
	nudDelay      = 0x08
	nudProbe      = 0x10
	nudFailed     = 0x20
	nudNoARP      = 0x40
	nudPermanent  = 0x80
)

// Netlink message types and neighbour attributes (linux/rtnetlink.h, linux/neighbour.h).
const (
	nlmsgDone   = 3
	rtmNewNeigh = 28
	ndaDst      = 1
	ndaLLAddr   = 2
	nlHeader    = 16
	ndMsg       = 12
)

// Virtual interfaces: containers, VMs, overlays and tunnels, not the host's networks.
var virtual = []string{
	"docker", "br-", "veth", "virbr", "cni", "flannel", "cali", "vxlan", "kube", "lxcbr",
	"lxdbr", "podman", "cilium", "weave", "vnet", "tap", "fwbr", "fwpr", "fwln", "tun", "wg",
}

// Neighbour is one entry of the kernel's table.
type Neighbour struct {
	Index int
	State uint16
	IP    netip.Addr
	MAC   net.HardwareAddr
}

// Interface is one of the host's interfaces with its addresses.
type Interface struct {
	Index    int
	Name     string
	MAC      net.HardwareAddr
	Flags    net.Flags
	Prefixes []netip.Prefix
}

// Report is the answer to the "neighbours" operation.
type Report struct {
	Interfaces []Network `json:"interfaces"`
	Devices    []Device  `json:"devices"`
}

// Network is one of the host's real interfaces.
type Network struct {
	Name    string   `json:"name"`
	MAC     string   `json:"mac"`
	Subnets []string `json:"subnets"`
}

// Device is one neighbour, by hardware address.
type Device struct {
	MAC       string   `json:"mac"`
	Addresses []string `json:"addresses"`
	Subnets   []string `json:"subnets"`
	Reachable bool     `json:"reachable"`
	Name      string   `json:"name,omitempty"`
}

func align(n int) int { return (n + 3) &^ 3 }

// ParseNeighbours reads a netlink dump of RTM_GETNEIGH. Malformed parts end the parse;
// what was read before them is kept.
func ParseNeighbours(dump []byte) []Neighbour {
	var out []Neighbour
	for len(dump) >= nlHeader {
		size := int(binary.NativeEndian.Uint32(dump[0:4]))
		kind := binary.NativeEndian.Uint16(dump[4:6])
		if size < nlHeader || size > len(dump) || kind == nlmsgDone {
			break
		}
		if kind == rtmNewNeigh {
			if n, ok := parseNeighbour(dump[nlHeader:size]); ok {
				out = append(out, n)
			}
		}
		dump = dump[min(align(size), len(dump)):]
	}
	return out
}

func parseNeighbour(data []byte) (Neighbour, bool) {
	if len(data) < ndMsg {
		return Neighbour{}, false
	}
	n := Neighbour{
		Index: int(int32(binary.NativeEndian.Uint32(data[4:8]))),
		State: binary.NativeEndian.Uint16(data[8:10]),
	}
	for attrs := data[ndMsg:]; len(attrs) >= 4; {
		size := int(binary.NativeEndian.Uint16(attrs[0:2]))
		kind := binary.NativeEndian.Uint16(attrs[2:4])
		if size < 4 || size > len(attrs) {
			break
		}
		value := attrs[4:size]
		switch kind {
		case ndaDst:
			if ip, ok := netip.AddrFromSlice(value); ok {
				n.IP = ip.Unmap()
			}
		case ndaLLAddr:
			n.MAC = net.HardwareAddr(slices.Clone(value))
		}
		attrs = attrs[min(align(size), len(attrs)):]
	}
	return n, n.IP.IsValid()
}

// real is an interface of the host's own networks.
func real(i Interface) bool {
	if i.Flags&net.FlagUp == 0 || i.Flags&net.FlagBroadcast == 0 ||
		i.Flags&(net.FlagLoopback|net.FlagPointToPoint) != 0 || len(i.MAC) != 6 {
		return false
	}
	for _, prefix := range virtual {
		if strings.HasPrefix(i.Name, prefix) {
			return false
		}
	}
	return true
}

// unicast is a hardware address of one device (not zero, multicast or broadcast).
func unicast(mac net.HardwareAddr) bool {
	return len(mac) == 6 && mac[0]&1 == 0 && !slices.Equal(mac, net.HardwareAddr{0, 0, 0, 0, 0, 0})
}

func usable(state uint16) bool {
	if state&(nudIncomplete|nudFailed|nudNoARP) != 0 {
		return false
	}
	return state&(nudReachable|nudStale|nudDelay|nudProbe|nudPermanent) != 0
}

// Build filters the table down to the devices on the host's real networks. names gives
// a cached reverse-DNS name, or "".
func Build(interfaces []Interface, table []Neighbour, names func(netip.Addr) string) Report {
	own := map[netip.Addr]bool{}
	ownMAC := map[string]bool{}
	kept := map[int]Interface{}
	report := Report{Interfaces: []Network{}, Devices: []Device{}}
	for _, i := range interfaces {
		for _, p := range i.Prefixes {
			own[p.Addr()] = true
		}
		ownMAC[i.MAC.String()] = true
		if !real(i) || len(kept) >= MaxInterfaces {
			continue
		}
		kept[i.Index] = i
		subnets := []string{}
		for _, p := range i.Prefixes {
			// IPv6 privacy addresses share their /64: each subnet once.
			if s := p.Masked().String(); !p.Addr().IsLinkLocalUnicast() && !slices.Contains(subnets, s) {
				subnets = append(subnets, s)
			}
		}
		report.Interfaces = append(report.Interfaces, Network{Name: i.Name, MAC: i.MAC.String(), Subnets: subnets})
	}

	type entry struct {
		device  Device
		seen    map[string]bool
		subnets map[string]bool
	}
	devices := map[string]*entry{}
	for _, n := range table {
		i, ok := kept[n.Index]
		if !ok || !unicast(n.MAC) || !usable(n.State) || own[n.IP] || ownMAC[n.MAC.String()] {
			continue
		}
		mac := n.MAC.String()
		e := devices[mac]
		if e == nil {
			e = &entry{device: Device{MAC: mac, Addresses: []string{}, Subnets: []string{}}, seen: map[string]bool{}, subnets: map[string]bool{}}
			devices[mac] = e
		}
		if n.State&(nudReachable|nudDelay|nudProbe) != 0 {
			e.device.Reachable = true
		}
		if n.IP.Is6() && n.IP.IsLinkLocalUnicast() {
			continue // counts for presence, not shown
		}
		var subnet string
		for _, p := range i.Prefixes {
			if !p.Addr().IsLinkLocalUnicast() && p.Contains(n.IP) {
				subnet = p.Masked().String()
				break
			}
		}
		if subnet == "" || e.seen[n.IP.String()] || len(e.device.Addresses) >= MaxAddresses {
			continue
		}
		e.seen[n.IP.String()] = true
		e.device.Addresses = append(e.device.Addresses, n.IP.String())
		if !e.subnets[subnet] {
			e.subnets[subnet] = true
			e.device.Subnets = append(e.device.Subnets, subnet)
		}
	}

	for _, e := range devices {
		if len(e.device.Addresses) == 0 {
			continue // only link-local: nothing to show
		}
		slices.SortFunc(e.device.Addresses, func(a, b string) int {
			return netip.MustParseAddr(a).Compare(netip.MustParseAddr(b))
		})
		slices.Sort(e.device.Subnets)
		for _, a := range e.device.Addresses {
			if name := names(netip.MustParseAddr(a)); name != "" {
				e.device.Name = name
				break
			}
		}
		report.Devices = append(report.Devices, e.device)
	}
	// Reachable ones first, so the limit drops the quiet ones.
	slices.SortFunc(report.Devices, func(a, b Device) int {
		if a.Reachable != b.Reachable {
			if a.Reachable {
				return -1
			}
			return 1
		}
		return strings.Compare(a.MAC, b.MAC)
	})
	if len(report.Devices) > MaxDevices {
		report.Devices = report.Devices[:MaxDevices]
	}
	return report
}
