//go:build !linux

package discovery

import "errors"

func table() ([]byte, error) {
	return nil, errors.ErrUnsupported
}
