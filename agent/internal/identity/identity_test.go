package identity

import (
	"crypto/ed25519"
	"encoding/base64"
	"os"
	"path/filepath"
	"testing"
)

func TestTheKeyIsCreatedOnceAndKeptPrivate(t *testing.T) {
	dir := t.TempDir()
	first, err := Load(dir)
	if err != nil {
		t.Fatal(err)
	}
	info, err := os.Stat(filepath.Join(dir, "agent.key"))
	if err != nil || info.Mode().Perm() != 0o600 {
		t.Fatalf("key file: %v %v", info, err)
	}
	again, err := Load(dir)
	if err != nil || again.PublicKey() != first.PublicKey() {
		t.Fatalf("key changed between starts: %v", err)
	}
	if first.Server != "" {
		t.Fatal("not enrolled yet")
	}
}

func TestSignaturesVerifyWithThePublicKey(t *testing.T) {
	id, err := Load(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	public, _ := base64.StdEncoding.DecodeString(id.PublicKey())
	signature, _ := base64.StdEncoding.DecodeString(id.Sign([]byte("challenge")))
	if !ed25519.Verify(public, []byte("challenge"), signature) {
		t.Fatal("signature does not verify")
	}
	if ed25519.Verify(public, []byte("other"), signature) {
		t.Fatal("signature verifies another message")
	}
}

func TestTheServerIdIsKept(t *testing.T) {
	dir := t.TempDir()
	id, _ := Load(dir)
	if err := id.Enrolled("../etc/passwd"); err == nil {
		t.Fatal("accepted a bad server id")
	}
	server := "0192f1e2-3c4d-7e5f-8a9b-0c1d2e3f4a5b"
	if err := id.Enrolled(server); err != nil {
		t.Fatal(err)
	}
	again, err := Load(dir)
	if err != nil || again.Server != server {
		t.Fatalf("server id lost: %q %v", again.Server, err)
	}
}

func TestABrokenKeyFileStopsTheStart(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "agent.key"), []byte("short"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := Load(dir); err == nil {
		t.Fatal("loaded a broken key")
	}
}
