package agent

import (
	"context"
	"errors"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// Why a connection failed, in words an operator can act on (homelab test 2026-11-04:
// the agent ran, the console saw nothing, and the log said only "connection lost").
func TestAFailedConnectionSaysWhy(t *testing.T) {
	_, socket := startDocker(t)
	reason := func(url string) string {
		t.Helper()
		a, _ := newAgent(t, url, "token", socket)
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		return reasonOf(a.session(ctx))
	}

	// Nothing listens there (e.g. a console bound to 127.0.0.1 on another host).
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	closed := l.Addr().String()
	_ = l.Close()
	if got := reason("ws://" + closed + "/api/v1/agents/connect"); !strings.Contains(got, "connection refused") {
		t.Fatalf("refused: %q", got)
	}

	// Something answers, but not the console, or a proxy that drops the upgrade.
	for status, want := range map[int]string{
		http.StatusNotFound:   "HTTP 404: NEXUS3D_URL is not the console",
		http.StatusBadRequest: "does not pass the WebSocket upgrade",
		http.StatusBadGateway: "cannot reach the console",
		http.StatusTeapot:     "HTTP 418 instead of a WebSocket",
	} {
		s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			w.WriteHeader(status)
		}))
		got := reason("ws" + strings.TrimPrefix(s.URL, "http") + "/api/v1/agents/connect")
		s.Close()
		if !strings.Contains(got, want) {
			t.Fatalf("%d: %q", status, got)
		}
	}

	if got := reasonOf(&net.DNSError{Err: "no such host", Name: "nexus3d.example.org"}); !strings.Contains(got, "does not resolve") {
		t.Fatalf("dns: %q", got)
	}
	if got := reasonOf(context.DeadlineExceeded); !strings.Contains(got, "no answer in time") {
		t.Fatalf("timeout: %q", got)
	}
	if got := reasonOf(errors.New("something else")); got != "connection lost" {
		t.Fatalf("other: %q", got)
	}
}
