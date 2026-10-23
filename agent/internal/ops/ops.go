// Package ops is the agent's whole policy towards Docker (ADR 0025): a fixed list of
// read operations, each with bounded, typed parameters, resolved to exactly one GET of
// the Docker API. Anything else is refused, whatever the hub sends. One more operation
// is answered by the agent itself and never reaches Docker (Neighbours, ADR 0027).
package ops

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strconv"
)

// APIVersion pins the Docker API like the socket proxy's allowlist (ADR 0014).
const APIVersion = "v1.41"

// MaxTail is the most log lines one request may ask for.
const MaxTail = 500

// ErrRefused is returned for every operation or parameter outside the list.
var ErrRefused = errors.New("refused")

var containerID = regexp.MustCompile(`^[0-9a-f]{12,64}$`)

type none struct{}

type logsParams struct {
	ID    string `json:"id"`
	Since int64  `json:"since"`
	Tail  int    `json:"tail"`
}

type statsParams struct {
	ID string `json:"id"`
}

// Names lists the operations, for the hello message and the docs.
var Names = []string{
	"ping", "host_info", "list_containers", "list_networks", "container_logs", "container_stats",
}

// Neighbours reads the host's neighbour table (ADR 0027); the agent offers it unless
// discovery is off on the host.
const Neighbours = "neighbours"

// Local tells whether op is answered by the agent itself; its params must be empty.
func Local(op string, params json.RawMessage) (bool, error) {
	if op != Neighbours {
		return false, nil
	}
	return true, decode(params, &none{})
}

// decode reads params strictly: no unknown fields, no trailing data. Absent params
// count as an empty object.
func decode(raw json.RawMessage, into any) error {
	if len(bytes.TrimSpace(raw)) == 0 || bytes.Equal(bytes.TrimSpace(raw), []byte("null")) {
		raw = json.RawMessage("{}")
	}
	d := json.NewDecoder(bytes.NewReader(raw))
	d.DisallowUnknownFields()
	if err := d.Decode(into); err != nil {
		return ErrRefused
	}
	if d.More() {
		return ErrRefused
	}
	return nil
}

func base(path string) string { return "/" + APIVersion + path }

// Resolve maps an operation and its parameters to the one Docker API path (with its
// query) the agent will GET, or ErrRefused.
func Resolve(op string, params json.RawMessage) (string, error) {
	switch op {
	case "ping", "host_info", "list_containers", "list_networks":
		if err := decode(params, &none{}); err != nil {
			return "", err
		}
		return base(map[string]string{
			"ping":            "/_ping",
			"host_info":       "/info",
			"list_containers": "/containers/json?all=1",
			"list_networks":   "/networks",
		}[op]), nil
	case "container_logs":
		var p logsParams
		if err := decode(params, &p); err != nil {
			return "", err
		}
		if !containerID.MatchString(p.ID) || p.Since < 0 || p.Tail < 1 || p.Tail > MaxTail {
			return "", ErrRefused
		}
		return base(fmt.Sprintf(
			"/containers/%s/logs?stdout=1&stderr=1&timestamps=1&since=%s&tail=%s",
			p.ID, strconv.FormatInt(p.Since, 10), strconv.Itoa(p.Tail),
		)), nil
	case "container_stats":
		var p statsParams
		if err := decode(params, &p); err != nil {
			return "", err
		}
		if !containerID.MatchString(p.ID) {
			return "", ErrRefused
		}
		return base("/containers/" + p.ID + "/stats?stream=false&one-shot=true"), nil
	}
	return "", ErrRefused
}

// EventsPath is the local subscription to container state changes; the hub cannot
// request it.
const EventsPath = "/" + APIVersion +
	`/events?filters=%7B%22type%22%3A%5B%22container%22%5D%2C%22event%22%3A%5B%22create%22%2C%22start%22%2C%22stop%22%2C%22die%22%2C%22pause%22%2C%22unpause%22%2C%22destroy%22%5D%7D`
