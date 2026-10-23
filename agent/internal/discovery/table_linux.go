//go:build linux

package discovery

import "syscall"

// table is one netlink dump of the neighbour table, IPv4 and IPv6. It needs no
// privileges and sends nothing to the network.
func table() ([]byte, error) {
	return syscall.NetlinkRIB(syscall.RTM_GETNEIGH, syscall.AF_UNSPEC)
}
