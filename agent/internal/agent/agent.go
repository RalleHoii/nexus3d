// Package agent keeps the connection to the hub (ADR 0025): it proves its identity on
// every connection, answers the hub's requests from the operation list only, sends a
// heartbeat and forwards container state changes. It reconnects with back-off.
package agent

import (
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"crypto/tls"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"math/rand/v2"
	"net"
	"net/http"
	"net/netip"
	"slices"
	"syscall"
	"time"

	"github.com/coder/websocket"

	"github.com/rallehoii/nexus3d/agent/internal/docker"
	"github.com/rallehoii/nexus3d/agent/internal/identity"
	"github.com/rallehoii/nexus3d/agent/internal/ops"
	"github.com/rallehoii/nexus3d/agent/internal/protocol"
)

// Limits (ADR 0025).
const (
	Heartbeat   = 15 * time.Second
	OpTimeout   = 10 * time.Second
	InFlight    = 4
	EventGap    = 50 * time.Millisecond // at most 20 change messages a second
	handshake   = 10 * time.Second
	minBackoff  = time.Second
	maxBackoff  = 60 * time.Second
	steadyAfter = time.Minute
)

// ErrNotEnrolled stops the agent: without a server id it needs a join token.
var ErrNotEnrolled = errors.New("not enrolled: start once with NEXUS3D_JOIN_TOKEN")

// ErrRejected is a closed handshake: wrong token, revoked or unknown key.
var ErrRejected = errors.New("rejected by the hub")

// Config of one agent.
type Config struct {
	URL     string // wss://…/api/v1/agents/connect
	Token   string // one-time join token, used only while not enrolled
	Pin     []byte // SHA-256 of the server certificate's public key, optional
	Version string
	// Discovery answers the neighbours operation; nil when it is off (ADR 0027).
	Discovery Collector
	// PrivateOnly: plain ws:// was allowed for a private network; every connection
	// must then reach a loopback or private address, checked when it is dialed (a
	// name could resolve elsewhere later).
	PrivateOnly bool
}

// Collector reads the devices around the host (discovery.Collector).
type Collector interface {
	Collect(ctx context.Context) ([]byte, error)
}

// Agent connects one Docker host to one hub.
type Agent struct {
	cfg    Config
	id     *identity.Identity
	docker *docker.Client
	log    *slog.Logger
	events string // the event subscription path (tests use a shorter stream)
}

// New returns an agent.
func New(cfg Config, id *identity.Identity, d *docker.Client, log *slog.Logger) *Agent {
	return &Agent{cfg: cfg, id: id, docker: d, log: log, events: ops.EventsPath}
}

// privateAddress refuses a connection to anything but loopback or private addresses.
func privateAddress(_, address string, _ syscall.RawConn) error {
	ap, err := netip.ParseAddrPort(address)
	if err != nil {
		return err
	}
	if a := ap.Addr().Unmap(); !a.IsLoopback() && !a.IsPrivate() {
		return fmt.Errorf("not a private address: %s", a)
	}
	return nil
}

// HTTPClient dials the hub; with a pin, the certificate's public key must match it
// instead of a certificate authority (home labs with their own certificate).
func HTTPClient(pin []byte, privateOnly bool) *http.Client {
	config := &tls.Config{MinVersion: tls.VersionTLS12}
	if len(pin) > 0 {
		config.InsecureSkipVerify = true // replaced by the pin check below
		config.VerifyConnection = func(state tls.ConnectionState) error {
			if len(state.PeerCertificates) == 0 {
				return errors.New("no certificate")
			}
			sum := sha256.Sum256(state.PeerCertificates[0].RawSubjectPublicKeyInfo)
			if subtle.ConstantTimeCompare(sum[:], pin) != 1 {
				return errors.New("certificate does not match the pin")
			}
			return nil
		}
	}
	transport := &http.Transport{TLSClientConfig: config, Proxy: http.ProxyFromEnvironment}
	if privateOnly {
		dialer := &net.Dialer{Timeout: handshake, Control: privateAddress}
		transport.DialContext = dialer.DialContext
		transport.Proxy = nil // straight to the private address, never through a proxy
	}
	return &http.Client{Transport: transport, Timeout: 0}
}

// Run connects until ctx ends. It returns early only when it cannot go on without
// the operator (not enrolled).
func (a *Agent) Run(ctx context.Context) error {
	backoff := minBackoff
	for {
		started := time.Now()
		err := a.session(ctx)
		if ctx.Err() != nil {
			return nil
		}
		if errors.Is(err, ErrNotEnrolled) {
			return err
		}
		if time.Since(started) > steadyAfter {
			backoff = minBackoff
		}
		wait := backoff/2 + rand.N(backoff) // jitter: 0.5 to 1.5 times the back-off
		a.log.Warn("disconnected", "reason", reasonOf(err), "retry_in", wait.Round(time.Second))
		select {
		case <-ctx.Done():
			return nil
		case <-time.After(wait):
		}
		backoff = min(backoff*2, maxBackoff)
	}
}

func reasonOf(err error) string {
	switch {
	case err == nil:
		return "closed"
	case errors.Is(err, ErrRejected):
		return "rejected (token spent or expired, key unknown or revoked)"
	case websocket.CloseStatus(err) != -1:
		return fmt.Sprintf("closed by the hub (%d)", websocket.CloseStatus(err))
	}
	return "connection lost"
}

type link struct {
	conn *websocket.Conn
}

func (l *link) send(ctx context.Context, message any) error {
	data, err := json.Marshal(message)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(ctx, OpTimeout)
	defer cancel()
	return l.conn.Write(ctx, websocket.MessageText, data)
}

func (l *link) read(ctx context.Context, into any, want string) error {
	_, data, err := l.conn.Read(ctx)
	if err != nil {
		return err
	}
	var envelope protocol.Envelope
	if json.Unmarshal(data, &envelope) != nil || envelope.V != protocol.Version || envelope.Type != want {
		return fmt.Errorf("expected %s", want)
	}
	return json.Unmarshal(data, into)
}

func (a *Agent) session(ctx context.Context) error {
	if a.id.Server == "" && a.cfg.Token == "" {
		return ErrNotEnrolled
	}
	dialCtx, cancel := context.WithTimeout(ctx, handshake)
	defer cancel()
	conn, _, err := websocket.Dial(dialCtx, a.cfg.URL, &websocket.DialOptions{HTTPClient: HTTPClient(a.cfg.Pin, a.cfg.PrivateOnly)})
	if err != nil {
		return err
	}
	defer conn.CloseNow()
	conn.SetReadLimit(protocol.MaxMessage)
	l := &link{conn: conn}

	if err := a.handshake(dialCtx, l); err != nil {
		if websocket.CloseStatus(err) == 4401 {
			return ErrRejected
		}
		return err
	}
	a.log.Info("connected", "server", a.id.Server)
	return a.serve(ctx, l)
}

func (a *Agent) handshake(ctx context.Context, l *link) error {
	var challenge protocol.Challenge
	if err := l.read(ctx, &challenge, "challenge"); err != nil {
		return err
	}
	if nonce, err := base64.StdEncoding.DecodeString(challenge.Nonce); err != nil || len(nonce) != 32 {
		return errors.New("bad challenge")
	}
	enrolling := a.id.Server == ""
	offered := ops.Names
	if a.cfg.Discovery != nil {
		offered = append(slices.Clone(ops.Names), ops.Neighbours)
	}
	signature := a.id.Sign(protocol.Signed(a.id.Server, challenge.Nonce))
	var hello any = protocol.Hello{
		V: protocol.Version, Type: "hello", Server: a.id.Server, Signature: signature,
		Agent: a.cfg.Version, Ops: offered,
	}
	if enrolling {
		hello = protocol.Enroll{
			V: protocol.Version, Type: "enroll", Token: a.cfg.Token, PublicKey: a.id.PublicKey(),
			Signature: signature, Agent: a.cfg.Version, Ops: offered,
		}
	}
	if err := l.send(ctx, hello); err != nil {
		return err
	}
	var welcome protocol.Welcome
	if err := l.read(ctx, &welcome, "welcome"); err != nil {
		return err
	}
	if enrolling {
		return a.id.Enrolled(welcome.Server)
	}
	if welcome.Server != a.id.Server {
		return errors.New("welcomed as another server")
	}
	return nil
}

func (a *Agent) serve(ctx context.Context, l *link) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	go a.heartbeat(ctx, l)
	go a.watch(ctx, l)
	slots := make(chan struct{}, InFlight)
	for {
		_, data, err := l.conn.Read(ctx)
		if err != nil {
			return err
		}
		var request protocol.Request
		if json.Unmarshal(data, &request) != nil || request.V != protocol.Version || request.Type != "request" {
			continue // dropped; the hub only sends requests now
		}
		select {
		case slots <- struct{}{}:
			go func() {
				defer func() { <-slots }()
				_ = l.send(ctx, a.answer(ctx, request))
			}()
		default:
			_ = l.send(ctx, protocol.Response{V: protocol.Version, Type: "response", ID: request.ID, Error: protocol.ErrBusy})
		}
	}
}

// answer runs one request: only what ops.Resolve allows reaches Docker.
func (a *Agent) answer(ctx context.Context, request protocol.Request) protocol.Response {
	response := protocol.Response{V: protocol.Version, Type: "response", ID: request.ID}
	if local, err := ops.Local(request.Op, request.Params); local {
		if err != nil || a.cfg.Discovery == nil {
			response.Error = protocol.ErrRefused
			return response
		}
		ctx, cancel := context.WithTimeout(ctx, OpTimeout)
		defer cancel()
		body, err := a.cfg.Discovery.Collect(ctx)
		switch {
		case err != nil:
			response.Error = protocol.ErrUnavailable
		case len(body) > protocol.MaxBody:
			response.Error = protocol.ErrTooLarge
		default:
			response.Status, response.Body = 200, body
		}
		return response
	}
	path, err := ops.Resolve(request.Op, request.Params)
	if err != nil {
		response.Error = protocol.ErrRefused
		return response
	}
	ctx, cancel := context.WithTimeout(ctx, OpTimeout)
	defer cancel()
	status, body, err := a.docker.Get(ctx, path)
	switch {
	case errors.Is(err, docker.ErrTooLarge):
		response.Error = protocol.ErrTooLarge
	case errors.Is(err, context.DeadlineExceeded):
		response.Error = protocol.ErrTimeout
	case err != nil:
		response.Error = protocol.ErrUnreachable
	default:
		response.Status, response.Body = status, body
	}
	return response
}

func (a *Agent) heartbeat(ctx context.Context, l *link) {
	ticker := time.NewTicker(Heartbeat)
	defer ticker.Stop()
	for {
		if l.send(ctx, protocol.Heartbeat{V: protocol.Version, Type: "heartbeat"}) != nil {
			return
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

// watch forwards container state changes, merged to at most one message per EventGap.
func (a *Agent) watch(ctx context.Context, l *link) {
	pending := make(chan struct{}, 1)
	go func() {
		for ctx.Err() == nil {
			_ = a.docker.Watch(ctx, a.events, func() {
				select {
				case pending <- struct{}{}:
				default:
				}
			})
			select {
			case <-ctx.Done():
			case <-time.After(5 * time.Second): // the daemon restarted: subscribe again
			}
		}
	}()
	for {
		select {
		case <-ctx.Done():
			return
		case <-pending:
			if l.send(ctx, protocol.Changed{V: protocol.Version, Type: "changed"}) != nil {
				return
			}
			time.Sleep(EventGap)
		}
	}
}
