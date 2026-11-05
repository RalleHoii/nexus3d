// Command nexus3d-agent connects one Docker host to a Nexus3d console (ADR 0025). It
// reads the Docker API, never changes anything, and opens no port.
package main

import (
	"context"
	"errors"
	"fmt"
	"io/fs"
	"log/slog"
	"os"
	"os/signal"
	"strings"
	"syscall"

	"github.com/rallehoii/nexus3d/agent/internal/agent"
	"github.com/rallehoii/nexus3d/agent/internal/discovery"
	"github.com/rallehoii/nexus3d/agent/internal/docker"
	"github.com/rallehoii/nexus3d/agent/internal/identity"
	"github.com/rallehoii/nexus3d/agent/internal/protocol"
)

// version is set at build time (-ldflags "-X main.version=...").
var version = "dev"

func env(name, fallback string) string {
	if v, ok := os.LookupEnv(name); ok && v != "" {
		return v
	}
	return fallback
}

func main() {
	log := slog.New(slog.NewTextHandler(os.Stderr, nil))
	if err := run(log); err != nil {
		log.Error("stopped", "error", err.Error())
		os.Exit(1)
	}
}

func run(log *slog.Logger) error {
	s := Settings{
		URL:       os.Getenv("NEXUS3D_URL"),
		Token:     os.Getenv("NEXUS3D_JOIN_TOKEN"),
		Insecure:  os.Getenv("NEXUS3D_AGENT_INSECURE") == "1",
		Pin:       os.Getenv("NEXUS3D_PIN"),
		Socket:    env("DOCKER_SOCKET", "/var/run/docker.sock"),
		Data:      env("NEXUS3D_AGENT_DATA", "/data"),
		Discovery: !strings.EqualFold(os.Getenv("NEXUS3D_DISCOVERY"), "off"),
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	url, err := hubURL(ctx, s, systemResolver)
	if err != nil {
		return err
	}
	pin, err := parsePin(s.Pin)
	if err != nil {
		return err
	}
	id, err := identity.Load(s.Data)
	if errors.Is(err, fs.ErrPermission) {
		// A volume made by an image before 2026-11-05 belongs to root.
		return fmt.Errorf("%w: %s is not writable for the agent's user (uid %d); remove the volume (docker rm -f nexus3d-agent && docker volume rm nexus3d-agent) and run the command again with a new join token", err, s.Data, os.Getuid())
	}
	if err != nil {
		return err
	}
	log.Info("starting", "version", version, "hub", url, "enrolled", id.Server != "", "discovery", s.Discovery)
	config := agent.Config{
		URL: url, Token: s.Token, Pin: pin, Version: version,
		PrivateOnly: strings.HasPrefix(url, "ws://"),
	}
	if s.Discovery {
		config.Discovery = discovery.NewCollector(!strings.EqualFold(os.Getenv("NEXUS3D_DISCOVERY_NAMES"), "off"))
	}
	a := agent.New(
		config,
		id, docker.New(s.Socket, protocol.MaxBody), log,
	)
	return a.Run(ctx)
}
