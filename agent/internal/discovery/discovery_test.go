package discovery

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"runtime"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func attr(kind uint16, value []byte) []byte {
	b := make([]byte, 4, align(4+len(value)))
	binary.NativeEndian.PutUint16(b[0:2], uint16(4+len(value)))
	binary.NativeEndian.PutUint16(b[2:4], kind)
	b = append(b, value...)
	for len(b)%4 != 0 {
		b = append(b, 0)
	}
	return b
}

// message is one RTM_NEWNEIGH as the kernel sends it.
func message(index int32, state uint16, ip string, mac string) []byte {
	body := make([]byte, ndMsg)
	addr := netip.MustParseAddr(ip)
	if addr.Is4() {
		body[0] = 2
	} else {
		body[0] = 10
	}
	binary.NativeEndian.PutUint32(body[4:8], uint32(index))
	binary.NativeEndian.PutUint16(body[8:10], state)
	body = append(body, attr(ndaDst, addr.AsSlice())...)
	if mac != "" {
		hw, _ := net.ParseMAC(mac)
		body = append(body, attr(ndaLLAddr, hw)...)
	}
	head := make([]byte, nlHeader)
	binary.NativeEndian.PutUint32(head[0:4], uint32(nlHeader+len(body)))
	binary.NativeEndian.PutUint16(head[4:6], rtmNewNeigh)
	return append(head, body...)
}

func done() []byte {
	head := make([]byte, nlHeader+4)
	binary.NativeEndian.PutUint32(head[0:4], uint32(len(head)))
	binary.NativeEndian.PutUint16(head[4:6], nlmsgDone)
	return head
}

func join(parts ...[]byte) []byte {
	var out []byte
	for _, p := range parts {
		out = append(out, p...)
	}
	return out
}

func TestParsesTheKernelsDump(t *testing.T) {
	dump := join(
		message(2, nudReachable, "192.0.2.1", "02:00:00:00:00:01"),
		message(2, nudFailed, "192.0.2.9", ""),
		message(2, nudStale, "2001:db8::5", "02:00:00:00:00:05"),
		done(),
		message(2, nudReachable, "192.0.2.7", "02:00:00:00:00:07"), // after the end
	)
	got := ParseNeighbours(dump)
	if len(got) != 3 {
		t.Fatalf("got %d entries, want 3: %+v", len(got), got)
	}
	if got[0].IP.String() != "192.0.2.1" || got[0].MAC.String() != "02:00:00:00:00:01" || got[0].State != nudReachable || got[0].Index != 2 {
		t.Errorf("first entry: %+v", got[0])
	}
	if got[1].MAC != nil || got[2].IP.String() != "2001:db8::5" {
		t.Errorf("entries: %+v", got)
	}
}

func TestAMalformedDumpEndsTheParseWithoutPanicking(t *testing.T) {
	good := message(2, nudReachable, "192.0.2.1", "02:00:00:00:00:01")
	cases := map[string][]byte{
		"short header":        good[:10],
		"length past the end": append(append([]byte{}, good[:4]...), good[4:20]...),
		"zero length":         make([]byte, 32),
		"short body":          join(good[:nlHeader-4], []byte{0, 0, 0, 0}),
	}
	// An attribute claiming more than there is.
	broken := append([]byte{}, good...)
	binary.NativeEndian.PutUint16(broken[nlHeader+ndMsg:], 200)
	cases["attribute past the end"] = broken
	for name, dump := range cases {
		got := ParseNeighbours(dump)
		if name != "attribute past the end" && len(got) != 0 {
			t.Errorf("%s: got %+v", name, got)
		}
	}
	// Every truncation of a valid dump is safe.
	full := join(good, message(3, nudStale, "2001:db8::1", "02:00:00:00:00:02"), done())
	for n := range full {
		ParseNeighbours(full[:n])
	}
}

func lan() []Interface {
	return []Interface{
		{Index: 1, Name: "lo", Flags: net.FlagUp | net.FlagLoopback, Prefixes: []netip.Prefix{netip.MustParsePrefix("127.0.0.1/8")}},
		{Index: 2, Name: "eth0", MAC: mac("02:00:00:00:00:aa"), Flags: net.FlagUp | net.FlagBroadcast, Prefixes: []netip.Prefix{
			netip.MustParsePrefix("192.0.2.10/24"), netip.MustParsePrefix("2001:db8::10/64"), netip.MustParsePrefix("fe80::10/64"),
		}},
		{Index: 3, Name: "docker0", MAC: mac("02:00:00:00:00:bb"), Flags: net.FlagUp | net.FlagBroadcast, Prefixes: []netip.Prefix{netip.MustParsePrefix("198.51.100.1/24")}},
		{Index: 4, Name: "vmbr0", MAC: mac("02:00:00:00:00:cc"), Flags: net.FlagUp | net.FlagBroadcast, Prefixes: []netip.Prefix{netip.MustParsePrefix("203.0.113.2/24")}},
		{Index: 5, Name: "eth1", MAC: mac("02:00:00:00:00:dd"), Flags: net.FlagBroadcast, Prefixes: []netip.Prefix{netip.MustParsePrefix("192.0.2.200/24")}},
	}
}

func mac(s string) net.HardwareAddr {
	hw, err := net.ParseMAC(s)
	if err != nil {
		panic(err)
	}
	return hw
}

func n(index int, state uint16, ip, hw string) Neighbour {
	return Neighbour{Index: index, State: state, IP: netip.MustParseAddr(ip), MAC: mac(hw)}
}

func noNames(netip.Addr) string { return "" }

func TestOnlyDevicesOnTheHostsRealNetworksAreReported(t *testing.T) {
	table := []Neighbour{
		n(2, nudReachable, "192.0.2.1", "02:00:00:00:00:01"),    // the router
		n(2, nudStale, "2001:db8::1", "02:00:00:00:00:01"),      // the same router, IPv6
		n(2, nudReachable, "fe80::1", "02:00:00:00:00:01"),      // and link-local
		n(2, nudStale, "192.0.2.20", "02:00:00:00:00:20"),       // a NAS, quiet
		n(4, nudPermanent, "203.0.113.1", "02:00:00:00:00:30"),  // a static entry on a Proxmox bridge
		n(3, nudReachable, "198.51.100.2", "02:00:00:00:00:40"), // a container on docker0
		n(5, nudReachable, "192.0.2.201", "02:00:00:00:00:50"),  // an interface that is down
		n(2, nudFailed, "192.0.2.30", "02:00:00:00:00:60"),      // does not answer
		n(2, nudIncomplete, "192.0.2.31", "02:00:00:00:00:61"),
		n(2, nudNoARP, "192.0.2.32", "02:00:00:00:00:62"),
		n(2, nudReachable, "192.0.2.10", "02:00:00:00:00:70"), // the host's own address
		n(2, nudReachable, "192.0.2.33", "02:00:00:00:00:aa"), // the host's own hardware address
		n(2, nudReachable, "198.18.0.1", "02:00:00:00:00:80"), // outside the interface's subnet
		n(2, nudReachable, "192.0.2.34", "01:00:5e:00:00:01"), // multicast
		n(2, nudReachable, "192.0.2.35", "00:00:00:00:00:00"), // zero
		n(2, nudReachable, "fe80::99", "02:00:00:00:00:99"),   // only link-local
	}
	got := Build(lan(), table, noNames)
	var interfaces []string
	for _, i := range got.Interfaces {
		interfaces = append(interfaces, i.Name+"="+strings.Join(i.Subnets, ","))
	}
	if strings.Join(interfaces, " ") != "eth0=192.0.2.0/24,2001:db8::/64 vmbr0=203.0.113.0/24" {
		t.Errorf("interfaces: %v", interfaces)
	}
	want := []Device{
		{MAC: "02:00:00:00:00:01", Addresses: []string{"192.0.2.1", "2001:db8::1"}, Subnets: []string{"192.0.2.0/24", "2001:db8::/64"}, Reachable: true},
		{MAC: "02:00:00:00:00:20", Addresses: []string{"192.0.2.20"}, Subnets: []string{"192.0.2.0/24"}},
		{MAC: "02:00:00:00:00:30", Addresses: []string{"203.0.113.1"}, Subnets: []string{"203.0.113.0/24"}},
	}
	g, _ := json.Marshal(got.Devices)
	w, _ := json.Marshal(want)
	if string(g) != string(w) {
		t.Errorf("devices:\n got %s\nwant %s", g, w)
	}
}

func TestTheReportIsBounded(t *testing.T) {
	var table []Neighbour
	wantReachable := 0
	for i := 0; len(table) < 1500; i++ {
		if byte(i) == 10 || byte(i) == 200 {
			continue // the host's own addresses
		}
		hw := net.HardwareAddr{2, 0, 1, 0, byte(i >> 8), byte(i)}
		ip := netip.AddrFrom4([4]byte{192, 0, 2, byte(i)})
		state := uint16(nudStale)
		if i%3 == 0 {
			state = nudReachable
			wantReachable++
		}
		table = append(table, Neighbour{Index: 2, State: state, IP: ip, MAC: hw})
	}
	// One device with many addresses.
	for i := range 20 {
		table = append(table, Neighbour{Index: 2, State: nudStale, IP: netip.MustParseAddr(fmt.Sprintf("2001:db8::%x", i+1)), MAC: mac("02:00:00:00:ff:ff")})
	}
	var interfaces []Interface
	for i := range 40 {
		interfaces = append(interfaces, Interface{Index: 100 + i, Name: "eth" + string(rune('a'+i)), MAC: net.HardwareAddr{2, 1, 0, 0, 0, byte(i)}, Flags: net.FlagUp | net.FlagBroadcast})
	}
	interfaces = append(lan(), interfaces...)
	got := Build(interfaces, table, noNames)
	if len(got.Devices) != MaxDevices || len(got.Interfaces) != MaxInterfaces {
		t.Fatalf("got %d devices, %d interfaces", len(got.Devices), len(got.Interfaces))
	}
	reachable := 0
	for _, d := range got.Devices {
		if len(d.Addresses) > MaxAddresses {
			t.Errorf("%s has %d addresses", d.MAC, len(d.Addresses))
		}
		if d.Reachable {
			reachable++
		}
	}
	if reachable != wantReachable { // every reachable one is kept before quiet ones
		t.Errorf("kept %d reachable devices, want %d", reachable, wantReachable)
	}
	body, _ := json.Marshal(got)
	if len(body) > 1<<20 {
		t.Errorf("report of %d bytes", len(body))
	}
}

func TestNamesComeFromTheCacheAndAreCleaned(t *testing.T) {
	cases := map[string]string{
		"nas.example.org.":        "nas.example.org",
		"Router.Example.ORG":      "router.example.org",
		"evil<script>.example":    "",
		"a b.example.org":         "",
		"-bad.example.org":        "",
		"":                        "",
		strings.Repeat("a.", 130): "",
		"under_score.example":     "",
	}
	for raw, want := range cases {
		if got := CleanName(raw); got != want {
			t.Errorf("CleanName(%q) = %q, want %q", raw, got, want)
		}
	}

	var calls atomic.Int32
	release := make(chan struct{})
	names := NewNames(func(ctx context.Context, addr string) ([]string, error) {
		calls.Add(1)
		<-release
		if addr == "192.0.2.1" {
			return []string{"<b>x</b>", "router.example.org."}, nil
		}
		return nil, errors.New("no such host")
	})
	router := netip.MustParseAddr("192.0.2.1")
	if names.Get(router) != "" {
		t.Error("the first answer must not wait for DNS")
	}
	names.Get(router) // already being looked up: not twice
	close(release)
	names.Wait()
	if got := names.Get(router); got != "router.example.org" {
		t.Errorf("got %q", got)
	}
	if calls.Load() != 1 {
		t.Errorf("%d lookups, want 1", calls.Load())
	}
	// A failed lookup is remembered too, for an hour.
	other := netip.MustParseAddr("192.0.2.2")
	names.Get(other)
	names.Wait()
	names.Get(other)
	names.Wait()
	if calls.Load() != 2 {
		t.Errorf("%d lookups, want 2", calls.Load())
	}
	names.now = func() time.Time { return time.Now().Add(NameTTL + time.Minute) }
	names.Get(other)
	names.Wait()
	if calls.Load() != 3 {
		t.Errorf("an expired name must be looked up again: %d lookups", calls.Load())
	}
}

func TestAtMostAFewLookupsRunAtOnce(t *testing.T) {
	var running, most atomic.Int32
	release := make(chan struct{})
	names := NewNames(func(ctx context.Context, addr string) ([]string, error) {
		now := running.Add(1)
		for {
			m := most.Load()
			if now <= m || most.CompareAndSwap(m, now) {
				break
			}
		}
		<-release
		running.Add(-1)
		return nil, nil
	})
	for i := range 50 {
		names.Get(netip.AddrFrom4([4]byte{192, 0, 2, byte(i)}))
	}
	close(release)
	names.Wait()
	if most.Load() > NameParallel {
		t.Errorf("%d lookups at once", most.Load())
	}
}

func TestCollectReadsThisHost(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("the neighbour table is read on Linux only")
	}
	body, err := NewCollector(true).Collect(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	var report Report
	if err := json.Unmarshal(body, &report); err != nil || report.Devices == nil || report.Interfaces == nil {
		t.Fatalf("%s: %v", body, err)
	}
}

func TestEveryMissingNameIsLookedUpNotOnlyTheFirstFew(t *testing.T) {
	var calls atomic.Int32
	names := NewNames(func(context.Context, string) ([]string, error) {
		calls.Add(1)
		return nil, nil
	})
	for i := range 600 {
		names.Get(netip.AddrFrom4([4]byte{192, 0, 2, byte(i)}))
		if i%250 == 0 {
			names.Get(netip.MustParseAddr(fmt.Sprintf("2001:db8::%x", i+1)))
		}
	}
	names.Wait()
	// 256 distinct IPv4 addresses (the last byte wraps) and 3 IPv6 ones.
	if calls.Load() != 259 {
		t.Errorf("%d lookups, want 259", calls.Load())
	}
}

func TestEachSubnetIsReportedOnce(t *testing.T) {
	eth := Interface{Index: 2, Name: "eth0", MAC: mac("02:00:00:00:00:aa"), Flags: net.FlagUp | net.FlagBroadcast, Prefixes: []netip.Prefix{
		netip.MustParsePrefix("2001:db8::10/64"), netip.MustParsePrefix("2001:db8::11/64"), netip.MustParsePrefix("2001:db8::12/64"),
		netip.MustParsePrefix("192.0.2.10/24"),
	}}
	got := Build([]Interface{eth}, nil, noNames)
	if strings.Join(got.Interfaces[0].Subnets, " ") != "2001:db8::/64 192.0.2.0/24" {
		t.Errorf("subnets: %v", got.Interfaces[0].Subnets)
	}
}

func TestWithoutNamesNoQuestionIsAsked(t *testing.T) {
	if NewCollector(false).name(netip.MustParseAddr("192.0.2.1")) != "" {
		t.Error("a name without names")
	}
}
