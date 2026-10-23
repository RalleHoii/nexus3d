package agent

import (
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/coder/websocket"

	"github.com/rallehoii/nexus3d/agent/internal/docker"
	"github.com/rallehoii/nexus3d/agent/internal/identity"
	"github.com/rallehoii/nexus3d/agent/internal/protocol"
)

const server = "0192f1e2-3c4d-7e5f-8a9b-0c1d2e3f4a5b"
const cid = "0123456789abcdef0123"

// fakeDocker records every request the agent makes to Docker.
type fakeDocker struct {
	mu   sync.Mutex
	seen []string
}

func (f *fakeDocker) requests() []string {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]string(nil), f.seen...)
}

func startDocker(t *testing.T) (*fakeDocker, string) {
	return startDockerWith(t, nil)
}

// startDockerWith waits for release (if any) before answering.
func startDockerWith(t *testing.T, release chan struct{}) (*fakeDocker, string) {
	t.Helper()
	f := &fakeDocker{}
	socket := filepath.Join(t.TempDir(), "docker.sock")
	listener, err := net.Listen("unix", socket)
	if err != nil {
		t.Fatal(err)
	}
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.Contains(r.URL.Path, "/events") {
			<-r.Context().Done() // a quiet event stream
			return
		}
		f.mu.Lock()
		f.seen = append(f.seen, r.Method+" "+r.URL.RequestURI())
		f.mu.Unlock()
		if release != nil {
			<-release
		}
		_, _ = w.Write([]byte(`[{"Id":"` + cid + `"}]`))
	})}
	go func() { _ = srv.Serve(listener) }()
	t.Cleanup(func() { _ = srv.Close() })
	return f, socket
}

// hub is a scripted hub: it runs script on each accepted connection.
func hub(t *testing.T, tls bool, script func(ctx context.Context, c *websocket.Conn)) *httptest.Server {
	t.Helper()
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		c, err := websocket.Accept(w, r, nil)
		if err != nil {
			return
		}
		defer c.CloseNow()
		script(r.Context(), c)
	})
	var s *httptest.Server
	if tls {
		s = httptest.NewTLSServer(handler)
	} else {
		s = httptest.NewServer(handler)
	}
	t.Cleanup(s.Close)
	return s
}

func wsURL(s *httptest.Server) string {
	return "ws" + strings.TrimPrefix(s.URL, "http") + "/api/v1/agents/connect"
}

func send(ctx context.Context, t *testing.T, c *websocket.Conn, message any) {
	data, _ := json.Marshal(message)
	if err := c.Write(ctx, websocket.MessageText, data); err != nil {
		t.Errorf("hub write: %v", err)
	}
}

// next reads messages until one of type want (heartbeats and changes come in between).
func next(ctx context.Context, c *websocket.Conn, want string, into any) error {
	for {
		_, data, err := c.Read(ctx)
		if err != nil {
			return err
		}
		var e protocol.Envelope
		_ = json.Unmarshal(data, &e)
		if e.Type == want {
			return json.Unmarshal(data, into)
		}
	}
}

func challenge(ctx context.Context, t *testing.T, c *websocket.Conn) string {
	nonce := base64.StdEncoding.EncodeToString(make([]byte, 32))
	send(ctx, t, c, protocol.Challenge{V: 1, Type: "challenge", Nonce: nonce})
	return nonce
}

func verify(t *testing.T, publicKey, signature string, message []byte) {
	t.Helper()
	key, _ := base64.StdEncoding.DecodeString(publicKey)
	sig, _ := base64.StdEncoding.DecodeString(signature)
	if len(key) != ed25519.PublicKeySize || !ed25519.Verify(key, message, sig) {
		t.Errorf("signature does not verify")
	}
}

func newAgent(t *testing.T, url, token, socket string) (*Agent, *identity.Identity) {
	t.Helper()
	id, err := identity.Load(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	a := New(Config{URL: url, Token: token, Version: "test"}, id, docker.New(socket, protocol.MaxBody), slog.New(slog.NewTextHandler(io.Discard, nil)))
	return a, id
}

func TestEnrolmentThenOnlyListedOperationsReachDocker(t *testing.T) {
	d, socket := startDocker(t)
	answers := make(chan protocol.Response, 8)
	var enrolled protocol.Enroll
	s := hub(t, false, func(ctx context.Context, c *websocket.Conn) {
		nonce := challenge(ctx, t, c)
		if err := next(ctx, c, "enroll", &enrolled); err != nil {
			t.Errorf("no enroll: %v", err)
			return
		}
		verify(t, enrolled.PublicKey, enrolled.Signature, protocol.Signed("", nonce))
		send(ctx, t, c, protocol.Welcome{V: 1, Type: "welcome", Server: server})
		requests := []protocol.Request{
			{V: 1, Type: "request", ID: 1, Op: "list_containers"},
			{V: 1, Type: "request", ID: 2, Op: "exec", Params: json.RawMessage(`{"cmd":"rm -rf /"}`)},
			{V: 1, Type: "request", ID: 3, Op: "container_logs", Params: json.RawMessage(`{"id":"../../info","since":0,"tail":5}`)},
			{V: 1, Type: "request", ID: 4, Op: "container_logs", Params: json.RawMessage(`{"id":"` + cid + `","since":0,"tail":5}`)},
			{V: 1, Type: "request", ID: 5, Op: "host_info", Params: json.RawMessage(`{"path":"/containers/` + cid + `/json"}`)},
		}
		for _, request := range requests {
			send(ctx, t, c, request)
			var r protocol.Response
			if err := next(ctx, c, "response", &r); err != nil {
				return
			}
			answers <- r
		}
		close(answers)
		_ = c.Close(websocket.StatusNormalClosure, "")
	})
	a, id := newAgent(t, wsURL(s), "join-token", socket)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	_ = a.session(ctx)

	if enrolled.Token != "join-token" || id.Server != server {
		t.Fatalf("enrolment: token %q, server %q", enrolled.Token, id.Server)
	}
	got := map[int64]protocol.Response{}
	for r := range answers {
		got[r.ID] = r
	}
	if got[1].Status != 200 || !strings.Contains(string(got[1].Body), cid) {
		t.Errorf("list: %+v", got[1])
	}
	for _, refused := range []int64{2, 3, 5} {
		if got[refused].Error != protocol.ErrRefused || got[refused].Body != nil {
			t.Errorf("request %d: %+v", refused, got[refused])
		}
	}
	want := []string{
		"GET /v1.41/containers/json?all=1",
		"GET /v1.41/containers/" + cid + "/logs?stdout=1&stderr=1&timestamps=1&since=0&tail=5",
	}
	seen := d.requests()
	if len(seen) != 2 || !(seen[0] == want[0] && seen[1] == want[1] || seen[0] == want[1] && seen[1] == want[0]) {
		t.Errorf("Docker saw %v", seen)
	}
}

func TestLaterConnectionsSignTheChallengeWithTheServerId(t *testing.T) {
	_, socket := startDocker(t)
	var hello protocol.Hello
	var nonce string
	s := hub(t, false, func(ctx context.Context, c *websocket.Conn) {
		nonce = challenge(ctx, t, c)
		if err := next(ctx, c, "hello", &hello); err != nil {
			return
		}
		send(ctx, t, c, protocol.Welcome{V: 1, Type: "welcome", Server: server})
		_ = c.Close(websocket.StatusNormalClosure, "")
	})
	a, id := newAgent(t, wsURL(s), "", socket)
	if err := id.Enrolled(server); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	_ = a.session(ctx)
	if hello.Server != server {
		t.Fatalf("hello: %+v", hello)
	}
	verify(t, id.PublicKey(), hello.Signature, protocol.Signed(server, nonce))
	if strings.Contains(string(protocol.Signed(server, nonce)), "join") {
		t.Fatal("no token in a hello")
	}
}

func TestWithoutEnrolmentOrTokenItStops(t *testing.T) {
	_, socket := startDocker(t)
	a, _ := newAgent(t, "ws://127.0.0.1:1/api/v1/agents/connect", "", socket)
	if err := a.Run(context.Background()); !errors.Is(err, ErrNotEnrolled) {
		t.Fatalf("got %v", err)
	}
}

func TestARejectedHandshakeSaysSo(t *testing.T) {
	_, socket := startDocker(t)
	s := hub(t, false, func(ctx context.Context, c *websocket.Conn) {
		challenge(ctx, t, c)
		var e protocol.Enroll
		_ = next(ctx, c, "enroll", &e)
		_ = c.Close(4401, "rejected")
	})
	a, id := newAgent(t, wsURL(s), "spent-token", socket)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := a.session(ctx); !errors.Is(err, ErrRejected) {
		t.Fatalf("got %v", err)
	}
	if id.Server != "" {
		t.Fatal("enrolled although rejected")
	}
}

func TestAWelcomeForAnotherServerIsRefused(t *testing.T) {
	_, socket := startDocker(t)
	s := hub(t, false, func(ctx context.Context, c *websocket.Conn) {
		challenge(ctx, t, c)
		var h protocol.Hello
		_ = next(ctx, c, "hello", &h)
		send(ctx, t, c, protocol.Welcome{V: 1, Type: "welcome", Server: "0192f1e2-0000-7e5f-8a9b-0c1d2e3f4a5b"})
		_, _, _ = c.Read(ctx)
	})
	a, id := newAgent(t, wsURL(s), "", socket)
	_ = id.Enrolled(server)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := a.session(ctx); err == nil || !strings.Contains(err.Error(), "another server") {
		t.Fatalf("got %v", err)
	}
}

func TestThePinReplacesTheCertificateAuthority(t *testing.T) {
	_, socket := startDocker(t)
	welcomed := make(chan bool, 2)
	s := hub(t, true, func(ctx context.Context, c *websocket.Conn) {
		challenge(ctx, t, c)
		var h protocol.Hello
		if next(ctx, c, "hello", &h) == nil {
			welcomed <- true
		}
		send(ctx, t, c, protocol.Welcome{V: 1, Type: "welcome", Server: server})
		_ = c.Close(websocket.StatusNormalClosure, "")
	})
	cert, err := x509.ParseCertificate(s.TLS.Certificates[0].Certificate[0])
	if err != nil {
		t.Fatal(err)
	}
	pin := sha256.Sum256(cert.RawSubjectPublicKeyInfo)
	url := "wss" + strings.TrimPrefix(s.URL, "https") + "/api/v1/agents/connect"
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	// Without the pin the self-signed certificate is refused.
	a, id := newAgent(t, url, "", socket)
	_ = id.Enrolled(server)
	if err := a.session(ctx); err == nil {
		t.Fatal("connected to an unknown certificate without a pin")
	}
	// With a wrong pin too.
	a.cfg.Pin = make([]byte, 32)
	if err := a.session(ctx); err == nil {
		t.Fatal("connected with a wrong pin")
	}
	// With the right one it connects.
	a.cfg.Pin = pin[:]
	_ = a.session(ctx)
	select {
	case <-welcomed:
	default:
		t.Fatal("did not connect with the right pin")
	}
}

func TestAtMostFourRequestsAtOnce(t *testing.T) {
	release := make(chan struct{})
	_, socket := startDockerWith(t, release)
	var busy, done int
	s := hub(t, false, func(ctx context.Context, c *websocket.Conn) {
		challenge(ctx, t, c)
		var h protocol.Hello
		_ = next(ctx, c, "hello", &h)
		send(ctx, t, c, protocol.Welcome{V: 1, Type: "welcome", Server: server})
		for i := range 6 {
			send(ctx, t, c, protocol.Request{V: 1, Type: "request", ID: int64(i), Op: "host_info"})
		}
		for range 2 { // the two beyond the limit are answered at once
			var r protocol.Response
			_ = next(ctx, c, "response", &r)
			if r.Error == protocol.ErrBusy {
				busy++
			}
		}
		close(release)
		for range 4 {
			var r protocol.Response
			_ = next(ctx, c, "response", &r)
			if r.Status == 200 {
				done++
			}
		}
		_ = c.Close(websocket.StatusNormalClosure, "")
	})
	a, id := newAgent(t, wsURL(s), "", socket)
	_ = id.Enrolled(server)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	_ = a.session(ctx)
	if busy != 2 || done != 4 {
		t.Fatalf("busy %d, done %d", busy, done)
	}
}

func TestPlainWebSocketsReachOnlyPrivateAddresses(t *testing.T) {
	for address, ok := range map[string]bool{
		"127.0.0.1:8000":   true,
		"192.168.1.10:443": true,
		"[::1]:80":         true,
		"10.0.0.2:80":      true,
		"203.0.113.5:80":   false, // public: e.g. a name that resolved elsewhere later
		"[2001:db8::1]:80": false,
	} {
		if err := privateAddress("tcp", address, nil); (err == nil) != ok {
			t.Errorf("%s: %v", address, err)
		}
	}
	// The local test hub is on loopback: allowed.
	_, socket := startDocker(t)
	s := hub(t, false, func(ctx context.Context, c *websocket.Conn) {
		challenge(ctx, t, c)
		var h protocol.Hello
		_ = next(ctx, c, "hello", &h)
		send(ctx, t, c, protocol.Welcome{V: 1, Type: "welcome", Server: server})
		_ = c.Close(websocket.StatusNormalClosure, "")
	})
	a, id := newAgent(t, wsURL(s), "", socket)
	a.cfg.PrivateOnly = true
	_ = id.Enrolled(server)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := a.session(ctx); err != nil && strings.Contains(err.Error(), "private") {
		t.Fatalf("loopback refused: %v", err)
	}
}

type fakeCollector struct {
	calls int
	err   error
}

func (f *fakeCollector) Collect(context.Context) ([]byte, error) {
	f.calls++
	return []byte(`{"interfaces":[],"devices":[]}`), f.err
}

// neighbours runs a session that sends the given requests and returns the hello and
// the answers.
func neighbours(t *testing.T, collector Collector, requests ...protocol.Request) (protocol.Hello, []protocol.Response, *fakeDocker) {
	t.Helper()
	d, socket := startDocker(t)
	var hello protocol.Hello
	var answers []protocol.Response
	s := hub(t, false, func(ctx context.Context, c *websocket.Conn) {
		challenge(ctx, t, c)
		_ = next(ctx, c, "hello", &hello)
		send(ctx, t, c, protocol.Welcome{V: 1, Type: "welcome", Server: server})
		for _, request := range requests {
			send(ctx, t, c, request)
			var r protocol.Response
			if next(ctx, c, "response", &r) != nil {
				return
			}
			answers = append(answers, r)
		}
		_ = c.Close(websocket.StatusNormalClosure, "")
	})
	a, id := newAgent(t, wsURL(s), "", socket)
	a.cfg.Discovery = collector
	_ = id.Enrolled(server)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	_ = a.session(ctx)
	return hello, answers, d
}

func TestNeighboursAreAnsweredByTheAgentNeverByDocker(t *testing.T) {
	collector := &fakeCollector{}
	hello, answers, d := neighbours(t, collector,
		protocol.Request{V: 1, Type: "request", ID: 1, Op: "neighbours"},
		protocol.Request{V: 1, Type: "request", ID: 2, Op: "neighbours", Params: json.RawMessage(`{"subnet":"0.0.0.0/0"}`)},
	)
	if !slices.Contains(hello.Ops, "neighbours") {
		t.Errorf("not offered: %v", hello.Ops)
	}
	if len(answers) != 2 || answers[0].Status != 200 || !strings.Contains(string(answers[0].Body), "devices") {
		t.Fatalf("answers: %+v", answers)
	}
	if answers[1].Error != protocol.ErrRefused || collector.calls != 1 {
		t.Errorf("parameters must be refused: %+v, %d calls", answers[1], collector.calls)
	}
	if len(d.requests()) != 0 {
		t.Errorf("reached Docker: %v", d.requests())
	}
}

func TestWithDiscoveryOffNeighboursAreNeitherOfferedNorAnswered(t *testing.T) {
	hello, answers, _ := neighbours(t, nil, protocol.Request{V: 1, Type: "request", ID: 1, Op: "neighbours"})
	if slices.Contains(hello.Ops, "neighbours") {
		t.Errorf("offered although off: %v", hello.Ops)
	}
	if len(answers) != 1 || answers[0].Error != protocol.ErrRefused {
		t.Fatalf("answers: %+v", answers)
	}
}

func TestAFailedReadOfTheHostIsAnError(t *testing.T) {
	_, answers, _ := neighbours(t, &fakeCollector{err: errors.New("netlink")}, protocol.Request{V: 1, Type: "request", ID: 1, Op: "neighbours"})
	if len(answers) != 1 || answers[0].Error != protocol.ErrUnavailable || answers[0].Body != nil {
		t.Fatalf("answers: %+v", answers)
	}
}
