// Package protocol holds the messages between agent and hub (ADR 0025), version 1.
// Every message is one JSON object with "v" and "type".
package protocol

import "encoding/json"

// Version of the protocol this agent speaks.
const Version = 1

// MaxMessage is the largest message either side accepts, in bytes.
const MaxMessage = 4 << 20

// MaxBody is the largest Docker answer the agent forwards (base64 grows it by a third).
const MaxBody = 3 << 20

// SignaturePrefix starts every signed challenge, so a signature made for this purpose
// cannot be reused for another.
const SignaturePrefix = "nexus3d-agent-v1\n"

// Envelope is read first to learn a message's type.
type Envelope struct {
	V    int    `json:"v"`
	Type string `json:"type"`
}

// Challenge is the hub's first message on every connection.
type Challenge struct {
	V     int    `json:"v"`
	Type  string `json:"type"` // "challenge"
	Nonce string `json:"nonce"`
}

// Enroll registers the agent's public key with a one-time join token.
type Enroll struct {
	V         int      `json:"v"`
	Type      string   `json:"type"` // "enroll"
	Token     string   `json:"token"`
	PublicKey string   `json:"public_key"`
	Signature string   `json:"signature"`
	Agent     string   `json:"agent"`
	Ops       []string `json:"ops"`
}

// Hello signs the challenge with the registered key.
type Hello struct {
	V         int      `json:"v"`
	Type      string   `json:"type"` // "hello"
	Server    string   `json:"server"`
	Signature string   `json:"signature"`
	Agent     string   `json:"agent"`
	Ops       []string `json:"ops"`
}

// Welcome tells the agent which server it is (after enrolment) and that it may start.
type Welcome struct {
	V      int    `json:"v"`
	Type   string `json:"type"` // "welcome"
	Server string `json:"server"`
}

// Request is one operation from the hub.
type Request struct {
	V      int             `json:"v"`
	Type   string          `json:"type"` // "request"
	ID     int64           `json:"id"`
	Op     string          `json:"op"`
	Params json.RawMessage `json:"params,omitempty"`
}

// Response answers a request: the Docker status and body, or an error code.
type Response struct {
	V      int    `json:"v"`
	Type   string `json:"type"` // "response"
	ID     int64  `json:"id"`
	Status int    `json:"status,omitempty"`
	Body   []byte `json:"body,omitempty"` // base64 in JSON
	Error  string `json:"error,omitempty"`
}

// Error codes in responses.
const (
	ErrRefused     = "refused"
	ErrUnreachable = "docker_unreachable"
	ErrTooLarge    = "too_large"
	ErrTimeout     = "timeout"
	ErrBusy        = "busy"
	ErrUnavailable = "unavailable" // a local operation could not read the host
)

// Changed says a container changed state; the hub reads the list again.
type Changed struct {
	V    int    `json:"v"`
	Type string `json:"type"` // "changed"
}

// Heartbeat keeps the host's observations fresh.
type Heartbeat struct {
	V    int    `json:"v"`
	Type string `json:"type"` // "heartbeat"
}

// Signed is what the agent signs: the prefix, the server id ("" when enrolling) and
// the challenge.
func Signed(server, nonce string) []byte {
	return []byte(SignaturePrefix + server + "\n" + nonce)
}
