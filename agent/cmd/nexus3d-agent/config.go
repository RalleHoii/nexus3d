package main

import (
	"context"
	"encoding/hex"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"net/url"
	"strings"
)

// ConnectPath is where the hub accepts agents.
const ConnectPath = "/api/v1/agents/connect"

// Settings come from the environment (see the README).
type Settings struct {
	URL      string
	Token    string
	Insecure bool
	Pin      string
	Socket   string
	Data     string
	// Discovery reads the host's neighbour table (ADR 0027); NEXUS3D_DISCOVERY=off
	// turns it off.
	Discovery bool
}

type resolver func(ctx context.Context, host string) ([]netip.Addr, error)

func systemResolver(ctx context.Context, host string) ([]netip.Addr, error) {
	return net.DefaultResolver.LookupNetIP(ctx, "ip", host)
}

func private(a netip.Addr) bool {
	a = a.Unmap()
	return a.IsLoopback() || a.IsPrivate()
}

// hubURL turns NEXUS3D_URL (the console's address) into the agent endpoint. Only
// wss:// (or https://); ws:// only with NEXUS3D_AGENT_INSECURE=1 and only to loopback
// or private addresses, so a join token never crosses the internet in clear text.
func hubURL(ctx context.Context, s Settings, resolve resolver) (string, error) {
	u, err := url.Parse(strings.TrimSpace(s.URL))
	if err != nil || u.Host == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return "", errors.New("NEXUS3D_URL must be the console's address, e.g. https://nexus3d.example.org")
	}
	switch u.Scheme {
	case "https", "wss":
		u.Scheme = "wss"
	case "http", "ws":
		if !s.Insecure {
			return "", errors.New("NEXUS3D_URL must use https; plain http only with NEXUS3D_AGENT_INSECURE=1 on a private network")
		}
		addrs, err := resolve(ctx, u.Hostname())
		if err != nil || len(addrs) == 0 {
			return "", fmt.Errorf("cannot resolve %s", u.Hostname())
		}
		for _, a := range addrs {
			if !private(a) {
				return "", fmt.Errorf("plain http only to loopback or private addresses, not %s", a)
			}
		}
		u.Scheme = "ws"
	default:
		return "", errors.New("NEXUS3D_URL must start with https://")
	}
	u.Path = strings.TrimSuffix(strings.TrimSuffix(u.Path, "/"), ConnectPath) + ConnectPath
	return u.String(), nil
}

// parsePin reads NEXUS3D_PIN: the SHA-256 of the certificate's public key in hex
// (colons allowed), as the console shows it.
func parsePin(pin string) ([]byte, error) {
	pin = strings.ToLower(strings.ReplaceAll(strings.TrimPrefix(strings.TrimSpace(pin), "sha256:"), ":", ""))
	if pin == "" {
		return nil, nil
	}
	raw, err := hex.DecodeString(pin)
	if err != nil || len(raw) != 32 {
		return nil, errors.New("NEXUS3D_PIN must be a SHA-256 in hex")
	}
	return raw, nil
}
