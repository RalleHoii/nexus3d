package main

import (
	"context"
	"net/netip"
	"testing"
)

func fixed(addrs ...string) resolver {
	return func(context.Context, string) ([]netip.Addr, error) {
		out := make([]netip.Addr, len(addrs))
		for i, a := range addrs {
			out[i] = netip.MustParseAddr(a)
		}
		return out, nil
	}
}

func TestTheHubAddressIsWssUnlessPrivateAndAllowed(t *testing.T) {
	ctx := context.Background()
	good := map[string]Settings{
		"wss://nexus3d.example.org/api/v1/agents/connect":      {URL: "https://nexus3d.example.org"},
		"wss://nexus3d.example.org/ops/api/v1/agents/connect":  {URL: "https://nexus3d.example.org/ops/"},
		"wss://nexus3d.example.org:8443/api/v1/agents/connect": {URL: "wss://nexus3d.example.org:8443/api/v1/agents/connect"},
		"ws://192.168.1.10:8000/api/v1/agents/connect":         {URL: "http://192.168.1.10:8000", Insecure: true},
	}
	for want, s := range good {
		got, err := hubURL(ctx, s, fixed("192.168.1.10"))
		if err != nil || got != want {
			t.Errorf("%s: got %q, %v; want %q", s.URL, got, err, want)
		}
	}
	bad := []struct {
		s       Settings
		resolve resolver
	}{
		{Settings{URL: "http://192.168.1.10:8000"}, fixed("192.168.1.10")},                // no switch
		{Settings{URL: "http://nexus.example.org", Insecure: true}, fixed("203.0.113.5")}, // public
		{Settings{URL: "http://mixed.example.org", Insecure: true}, fixed("10.0.0.2", "198.51.100.1")},
		{Settings{URL: "https://user:pw@nexus3d.example.org"}, fixed()},
		{Settings{URL: "https://nexus3d.example.org/?next=x"}, fixed()},
		{Settings{URL: "ftp://nexus3d.example.org"}, fixed()},
		{Settings{URL: "nexus3d.example.org"}, fixed()},
		{Settings{URL: ""}, fixed()},
	}
	for _, c := range bad {
		if got, err := hubURL(ctx, c.s, c.resolve); err == nil {
			t.Errorf("%s accepted as %q", c.s.URL, got)
		}
	}
}

func TestThePinIsASha256(t *testing.T) {
	hex := "AB:CD:" + "00112233445566778899aabbccddeeff00112233445566778899aabbccdd"
	if pin, err := parsePin(hex); err != nil || len(pin) != 32 || pin[0] != 0xab {
		t.Fatalf("got %x %v", pin, err)
	}
	if pin, err := parsePin(""); err != nil || pin != nil {
		t.Fatal("no pin is fine")
	}
	for _, bad := range []string{"abcd", "zz" + hex[2:], hex + "00"} {
		if _, err := parsePin(bad); err == nil {
			t.Errorf("accepted %q", bad)
		}
	}
}
