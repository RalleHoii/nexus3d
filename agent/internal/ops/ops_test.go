package ops

import (
	"encoding/json"
	"errors"
	"net/url"
	"strings"
	"testing"
)

const id = "0123456789abcdef0123"

func TestTheListResolvesToFixedGets(t *testing.T) {
	cases := map[string]struct {
		op, params, want string
	}{
		"ping":     {"ping", ``, "/v1.41/_ping"},
		"info":     {"host_info", `{}`, "/v1.41/info"},
		"list":     {"list_containers", `null`, "/v1.41/containers/json?all=1"},
		"networks": {"list_networks", `{}`, "/v1.41/networks"},
		"logs":     {"container_logs", `{"id":"` + id + `","since":1700000000,"tail":500}`, "/v1.41/containers/" + id + "/logs?stdout=1&stderr=1&timestamps=1&since=1700000000&tail=500"},
		"stats":    {"container_stats", `{"id":"` + id + `"}`, "/v1.41/containers/" + id + "/stats?stream=false&one-shot=true"},
	}
	for name, c := range cases {
		got, err := Resolve(c.op, json.RawMessage(c.params))
		if err != nil || got != c.want {
			t.Errorf("%s: got %q, %v; want %q", name, got, err, c.want)
		}
	}
}

func TestEverythingElseIsRefused(t *testing.T) {
	refused := []struct{ op, params string }{
		// Operations a taken-over hub might try.
		{"exec", `{}`},
		{"container_inspect", `{"id":"` + id + `"}`},
		{"container_export", `{"id":"` + id + `"}`},
		{"get", `{"path":"/containers/` + id + `/json"}`},
		{"PING", ``},
		{"", ``},
		// Parameters where none belong, unknown or extra fields, trailing data.
		{"host_info", `{"path":"/containers/json"}`},
		{"list_containers", `{"all":"1","filters":"x"}`},
		{"container_logs", `{"id":"` + id + `","since":0,"tail":10,"follow":true}`},
		{"container_logs", `{"id":"` + id + `","since":0,"tail":10} {}`},
		{"list_networks", `[]`},
		// Ids that are not container ids: names, traversal, encodings, wrong length.
		{"container_logs", `{"id":"nextcloud","since":0,"tail":10}`},
		{"container_logs", `{"id":"../../info","since":0,"tail":10}`},
		{"container_logs", `{"id":"` + id + `%2F..","since":0,"tail":10}`},
		{"container_logs", `{"id":"` + strings.ToUpper(id) + `","since":0,"tail":10}`},
		{"container_logs", `{"id":"abc","since":0,"tail":10}`},
		{"container_stats", `{"id":"` + strings.Repeat("a", 65) + `"}`},
		{"container_stats", `{"id":"` + id + `\n"}`},
		// Bounds.
		{"container_logs", `{"id":"` + id + `","since":0,"tail":501}`},
		{"container_logs", `{"id":"` + id + `","since":0,"tail":0}`},
		{"container_logs", `{"id":"` + id + `","since":-1,"tail":1}`},
		{"container_logs", `{"id":"` + id + `","since":"0","tail":1}`},
		{"container_logs", `{"id":"` + id + `","since":0,"tail":1.5}`},
	}
	for _, c := range refused {
		if got, err := Resolve(c.op, json.RawMessage(c.params)); !errors.Is(err, ErrRefused) {
			t.Errorf("%s %s: got %q, %v; want refused", c.op, c.params, got, err)
		}
	}
}

func TestEveryResolvedPathStaysInTheAllowlist(t *testing.T) {
	// The same shape as the socket proxy's allowlist (ADR 0014) plus one-shot stats.
	allowed := []string{"/v1.41/_ping", "/v1.41/info", "/v1.41/networks", "/v1.41/containers/json"}
	for _, op := range Names {
		params := `{}`
		if strings.HasPrefix(op, "container_") {
			params = `{"id":"` + id + `","since":1,"tail":1}`
			if op == "container_stats" {
				params = `{"id":"` + id + `"}`
			}
		}
		got, err := Resolve(op, json.RawMessage(params))
		if err != nil {
			t.Fatalf("%s: %v", op, err)
		}
		u, err := url.Parse(got)
		if err != nil {
			t.Fatal(err)
		}
		ok := false
		for _, a := range allowed {
			ok = ok || u.Path == a
		}
		ok = ok || u.Path == "/v1.41/containers/"+id+"/logs" || u.Path == "/v1.41/containers/"+id+"/stats"
		if !ok {
			t.Errorf("%s resolves outside the allowlist: %s", op, got)
		}
	}
}

func TestTheEventSubscriptionIsContainerStateOnly(t *testing.T) {
	u, err := url.Parse(EventsPath)
	if err != nil {
		t.Fatal(err)
	}
	var filters map[string][]string
	if err := json.Unmarshal([]byte(u.Query().Get("filters")), &filters); err != nil {
		t.Fatal(err)
	}
	if strings.Join(filters["type"], ",") != "container" || len(filters) != 2 {
		t.Errorf("filters: %v", filters)
	}
}

func TestNeighboursIsLocalAndTakesNoParameters(t *testing.T) {
	for _, params := range []string{``, `null`, `{}`} {
		if local, err := Local("neighbours", json.RawMessage(params)); !local || err != nil {
			t.Errorf("%q: %v %v", params, local, err)
		}
	}
	for _, params := range []string{`{"subnet":"0.0.0.0/0"}`, `[]`, `{} {}`} {
		if local, err := Local("neighbours", json.RawMessage(params)); !local || !errors.Is(err, ErrRefused) {
			t.Errorf("%q: %v %v", params, local, err)
		}
	}
	if local, _ := Local("host_info", nil); local {
		t.Error("host_info is not local")
	}
	// Never a Docker path.
	if _, err := Resolve("neighbours", nil); !errors.Is(err, ErrRefused) {
		t.Errorf("resolved: %v", err)
	}
}
