package discovery

import (
	"context"
	"encoding/json"
	"net"
	"net/netip"
)

// Collector answers the "neighbours" operation from this host.
type Collector struct {
	names *Names // nil: no names, so no DNS questions either
}

// NewCollector asks the host's resolver for names unless names is false; those
// questions are the only packets discovery sends (ADR 0027).
func NewCollector(names bool) *Collector {
	if !names {
		return &Collector{}
	}
	return &Collector{names: NewNames(net.DefaultResolver.LookupAddr)}
}

func (c *Collector) name(addr netip.Addr) string {
	if c.names == nil {
		return ""
	}
	return c.names.Get(addr)
}

// Collect is the report as JSON.
func (c *Collector) Collect(_ context.Context) ([]byte, error) {
	interfaces, err := hostInterfaces()
	if err != nil {
		return nil, err
	}
	dump, err := table()
	if err != nil {
		return nil, err
	}
	return json.Marshal(Build(interfaces, ParseNeighbours(dump), c.name))
}

func hostInterfaces() ([]Interface, error) {
	list, err := net.Interfaces()
	if err != nil {
		return nil, err
	}
	out := make([]Interface, 0, len(list))
	for _, i := range list {
		addrs, err := i.Addrs()
		if err != nil {
			continue
		}
		var prefixes []netip.Prefix
		for _, a := range addrs {
			if ipnet, ok := a.(*net.IPNet); ok {
				ip, ok := netip.AddrFromSlice(ipnet.IP)
				ones, _ := ipnet.Mask.Size()
				if ok {
					prefixes = append(prefixes, netip.PrefixFrom(ip.Unmap(), ones))
				}
			}
		}
		out = append(out, Interface{Index: i.Index, Name: i.Name, MAC: i.HardwareAddr, Flags: i.Flags, Prefixes: prefixes})
	}
	return out, nil
}
