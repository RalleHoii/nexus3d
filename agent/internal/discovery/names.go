package discovery

import (
	"context"
	"net/netip"
	"regexp"
	"strings"
	"sync"
	"time"
)

// Reverse-DNS limits (ADR 0027).
const (
	NameTTL      = time.Hour
	NameTimeout  = 2 * time.Second
	NameParallel = 8
	maxNames     = 4096
	maxQueue     = 2048
	maxName      = 253
)

var hostname = regexp.MustCompile(`^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$`)

// CleanName is a PTR answer as a host name, or "" when it is not one.
func CleanName(raw string) string {
	name := strings.ToLower(strings.TrimSuffix(raw, "."))
	if len(name) == 0 || len(name) > maxName || !hostname.MatchString(name) {
		return ""
	}
	return name
}

type cached struct {
	name    string
	expires time.Time
}

// Names looks names up in the background and answers from its cache only, so a report
// never waits for DNS. Missing names wait in a bounded queue for a few workers.
type Names struct {
	lookup  func(ctx context.Context, addr string) ([]string, error)
	now     func() time.Time
	mu      sync.Mutex
	cache   map[netip.Addr]cached
	queued  map[netip.Addr]bool // waiting or being looked up
	queue   []netip.Addr
	workers int
	wg      sync.WaitGroup
}

// NewNames looks up with lookup (net.DefaultResolver.LookupAddr on a host).
func NewNames(lookup func(ctx context.Context, addr string) ([]string, error)) *Names {
	return &Names{lookup: lookup, now: time.Now, cache: map[netip.Addr]cached{}, queued: map[netip.Addr]bool{}}
}

// Get is the cached name of addr, or ""; a missing or old one is looked up for next time.
func (n *Names) Get(addr netip.Addr) string {
	n.mu.Lock()
	defer n.mu.Unlock()
	c, ok := n.cache[addr]
	if (!ok || n.now().After(c.expires)) && !n.queued[addr] && len(n.queue) < maxQueue {
		n.queued[addr] = true
		n.queue = append(n.queue, addr)
		if n.workers < NameParallel {
			n.workers++
			n.wg.Add(1)
			go n.work()
		}
	}
	return c.name
}

func (n *Names) work() {
	defer n.wg.Done()
	for {
		n.mu.Lock()
		if len(n.queue) == 0 {
			n.workers--
			n.mu.Unlock()
			return
		}
		addr := n.queue[0]
		n.queue = n.queue[1:]
		n.mu.Unlock()
		n.resolve(addr)
	}
}

func (n *Names) resolve(addr netip.Addr) {
	ctx, cancel := context.WithTimeout(context.Background(), NameTimeout)
	defer cancel()
	found, err := n.lookup(ctx, addr.String())
	name := ""
	if err == nil {
		for _, raw := range found {
			if name = CleanName(raw); name != "" {
				break
			}
		}
	}
	n.mu.Lock()
	defer n.mu.Unlock()
	delete(n.queued, addr)
	if len(n.cache) >= maxNames {
		now := n.now()
		for a, c := range n.cache {
			if now.After(c.expires) {
				delete(n.cache, a)
			}
		}
		if len(n.cache) >= maxNames {
			clear(n.cache) // rare: start over rather than grow
		}
	}
	n.cache[addr] = cached{name: name, expires: n.now().Add(NameTTL)}
}

// Wait returns when no lookup is running or waiting (tests).
func (n *Names) Wait() { n.wg.Wait() }
