// Package docker reads the Docker API over its Unix socket. It has one method that
// talks to Docker, and it only sends GET.
package docker

import (
	"bufio"
	"context"
	"errors"
	"io"
	"net"
	"net/http"
	"strings"
	"time"
)

// ErrTooLarge is returned when an answer exceeds the limit.
var ErrTooLarge = errors.New("answer too large")

// Client reads one Docker daemon.
type Client struct {
	http  *http.Client
	limit int64
}

// New returns a client for the socket at path; answers above limit bytes are refused.
func New(socket string, limit int64) *Client {
	transport := &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			var d net.Dialer
			return d.DialContext(ctx, "unix", socket)
		},
		MaxIdleConns:          4,
		IdleConnTimeout:       30 * time.Second,
		ResponseHeaderTimeout: 10 * time.Second,
		DisableCompression:    true,
	}
	return &Client{
		http: &http.Client{
			Transport: transport,
			// Docker never redirects; a redirect would be someone else answering.
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
		limit: limit,
	}
}

func (c *Client) get(ctx context.Context, path string) (*http.Response, error) {
	if !strings.HasPrefix(path, "/") {
		return nil, errors.New("not a path")
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://docker"+path, nil)
	if err != nil {
		return nil, err
	}
	return c.http.Do(req)
}

// Get reads one answer: its status and body.
func (c *Client) Get(ctx context.Context, path string) (int, []byte, error) {
	resp, err := c.get(ctx, path)
	if err != nil {
		return 0, nil, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, c.limit+1))
	if err != nil {
		return 0, nil, err
	}
	if int64(len(body)) > c.limit {
		return 0, nil, ErrTooLarge
	}
	return resp.StatusCode, body, nil
}

// Watch reads the event stream at path and calls changed for every event line until
// ctx ends or the stream breaks.
func (c *Client) Watch(ctx context.Context, path string, changed func()) error {
	resp, err := c.get(ctx, path)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return errors.New(resp.Status)
	}
	scanner := bufio.NewScanner(resp.Body)
	scanner.Buffer(make([]byte, 64<<10), 64<<10)
	for scanner.Scan() {
		changed()
	}
	if err := scanner.Err(); err != nil {
		return err
	}
	return io.EOF
}
