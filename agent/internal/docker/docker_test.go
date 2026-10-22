package docker

import (
	"context"
	"errors"
	"net"
	"net/http"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

// fakeDocker serves HTTP on a Unix socket and records every request.
type fakeDocker struct {
	mu   sync.Mutex
	seen []string
}

func (f *fakeDocker) start(t *testing.T, handler http.HandlerFunc) string {
	t.Helper()
	socket := filepath.Join(t.TempDir(), "docker.sock")
	listener, err := net.Listen("unix", socket)
	if err != nil {
		t.Fatal(err)
	}
	server := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		f.mu.Lock()
		f.seen = append(f.seen, r.Method+" "+r.URL.RequestURI())
		f.mu.Unlock()
		handler(w, r)
	})}
	go func() { _ = server.Serve(listener) }()
	t.Cleanup(func() { _ = server.Close() })
	return socket
}

func TestItOnlyGets(t *testing.T) {
	f := &fakeDocker{}
	socket := f.start(t, func(w http.ResponseWriter, _ *http.Request) { _, _ = w.Write([]byte(`[]`)) })
	c := New(socket, 1024)
	status, body, err := c.Get(context.Background(), "/v1.41/containers/json?all=1")
	if err != nil || status != 200 || string(body) != "[]" {
		t.Fatalf("got %d %q %v", status, body, err)
	}
	if strings.Join(f.seen, ",") != "GET /v1.41/containers/json?all=1" {
		t.Fatalf("requests: %v", f.seen)
	}
}

func TestLargeAnswersAreRefused(t *testing.T) {
	f := &fakeDocker{}
	socket := f.start(t, func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte(strings.Repeat("x", 2048)))
	})
	if _, _, err := New(socket, 1024).Get(context.Background(), "/v1.41/info"); !errors.Is(err, ErrTooLarge) {
		t.Fatalf("got %v", err)
	}
}

func TestRedirectsAreNotFollowed(t *testing.T) {
	f := &fakeDocker{}
	socket := f.start(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/v1.41/info" {
			http.Redirect(w, r, "/v1.41/containers/abc/json", http.StatusFound)
			return
		}
		_, _ = w.Write([]byte("secret env"))
	})
	status, _, err := New(socket, 1024).Get(context.Background(), "/v1.41/info")
	if err != nil || status != http.StatusFound || len(f.seen) != 1 {
		t.Fatalf("followed a redirect: %d %v %v", status, err, f.seen)
	}
}

func TestEventsCallBackPerLine(t *testing.T) {
	f := &fakeDocker{}
	socket := f.start(t, func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte("{\"status\":\"start\"}\n{\"status\":\"die\"}\n"))
	})
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	n := 0
	_ = New(socket, 1024).Watch(ctx, "/v1.41/events", func() { n++ })
	if n != 2 {
		t.Fatalf("got %d events", n)
	}
}
