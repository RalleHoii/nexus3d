// Package identity keeps the agent's Ed25519 key and the server id it enrolled as.
// The private key never leaves the agent's data directory.
package identity

import (
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

const (
	keyFile    = "agent.key"
	serverFile = "server"
)

var serverID = regexp.MustCompile(`^[0-9a-f-]{36}$`)

// Identity is the key pair and, once enrolled, the server id.
type Identity struct {
	dir    string
	key    ed25519.PrivateKey
	Server string
}

// Load reads the key from dir, or creates one (0600) on the first start.
func Load(dir string) (*Identity, error) {
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return nil, err
	}
	path := filepath.Join(dir, keyFile)
	seed, err := os.ReadFile(path)
	switch {
	case errors.Is(err, os.ErrNotExist):
		_, key, genErr := ed25519.GenerateKey(rand.Reader)
		if genErr != nil {
			return nil, genErr
		}
		if err := writeFile(path, key.Seed()); err != nil {
			return nil, err
		}
		seed = key.Seed()
	case err != nil:
		return nil, err
	}
	if len(seed) != ed25519.SeedSize {
		return nil, fmt.Errorf("%s is not an Ed25519 key", path)
	}
	id := &Identity{dir: dir, key: ed25519.NewKeyFromSeed(seed)}
	if raw, err := os.ReadFile(filepath.Join(dir, serverFile)); err == nil {
		server := strings.TrimSpace(string(raw))
		if !serverID.MatchString(server) {
			return nil, fmt.Errorf("%s holds no server id", serverFile)
		}
		id.Server = server
	}
	return id, nil
}

// PublicKey in standard base64.
func (i *Identity) PublicKey() string {
	return base64.StdEncoding.EncodeToString(i.key.Public().(ed25519.PublicKey))
}

// Sign returns a base64 signature of message.
func (i *Identity) Sign(message []byte) string {
	return base64.StdEncoding.EncodeToString(ed25519.Sign(i.key, message))
}

// Enrolled stores the server id the hub assigned.
func (i *Identity) Enrolled(server string) error {
	if !serverID.MatchString(server) {
		return fmt.Errorf("not a server id: %q", server)
	}
	if err := writeFile(filepath.Join(i.dir, serverFile), []byte(server+"\n")); err != nil {
		return err
	}
	i.Server = server
	return nil
}

func writeFile(path string, data []byte) error {
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, data, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}
