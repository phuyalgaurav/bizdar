// Package fetch supplies bounded metadata acquisition using the shared ledger/store.
package fetch

import (
	"context"
	"errors"
	"net"
	"net/netip"
	"net/url"
	"strings"
)

var ErrDestination = errors.New("destination is not permitted public HTTP(S)")

// Deny special-use ranges even where IsGlobalUnicast returns true. Mapped IPv4
// addresses are unmapped before this check. Unknown DNS answers fail closed.
var special = []netip.Prefix{
	netip.MustParsePrefix("0.0.0.0/8"), netip.MustParsePrefix("10.0.0.0/8"),
	netip.MustParsePrefix("100.64.0.0/10"), netip.MustParsePrefix("127.0.0.0/8"),
	netip.MustParsePrefix("169.254.0.0/16"), netip.MustParsePrefix("172.16.0.0/12"),
	netip.MustParsePrefix("192.0.0.0/24"), netip.MustParsePrefix("192.0.2.0/24"),
	netip.MustParsePrefix("192.88.99.0/24"), netip.MustParsePrefix("192.168.0.0/16"),
	netip.MustParsePrefix("198.18.0.0/15"), netip.MustParsePrefix("198.51.100.0/24"),
	netip.MustParsePrefix("203.0.113.0/24"), netip.MustParsePrefix("240.0.0.0/4"),
	// Only current global IPv6 space; exclude transition, documentation and
	// special-purpose allocations which can embed nonpublic IPv4 destinations.
	netip.MustParsePrefix("2001::/23"), netip.MustParsePrefix("2001:db8::/32"),
	netip.MustParsePrefix("2002::/16"), netip.MustParsePrefix("3fff::/20"),
}

func PublicIP(ip netip.Addr) bool {
	ip = ip.Unmap()
	if !ip.IsValid() || ip.Zone() != "" || !ip.IsGlobalUnicast() || ip.IsPrivate() {
		return false
	}
	if ip.Is6() && !netip.MustParsePrefix("2000::/3").Contains(ip) {
		return false
	}
	for _, prefix := range special {
		if prefix.Contains(ip) {
			return false
		}
	}
	return true
}

func ParseURL(raw string) (*url.URL, error) {
	if len(raw) > 4096 {
		return nil, ErrDestination
	}
	u, err := url.Parse(raw)
	if err != nil || u == nil || u.Opaque != "" || u.User != nil || u.Fragment != "" ||
		(u.Scheme != "https" && u.Scheme != "http") || u.Hostname() == "" {
		return nil, ErrDestination
	}
	port := u.Port()
	if port != "" && !((u.Scheme == "https" && port == "443") || (u.Scheme == "http" && port == "80")) {
		return nil, ErrDestination
	}
	host := strings.ToLower(strings.TrimSuffix(u.Hostname(), "."))
	if ip, err := netip.ParseAddr(host); err == nil {
		if !PublicIP(ip) {
			return nil, ErrDestination
		}
		if ip.Is6() {
			host = "[" + ip.String() + "]"
		}
	} else {
		if len(host) > 253 || !strings.Contains(host, ".") {
			return nil, ErrDestination
		}
		for _, label := range strings.Split(host, ".") {
			if len(label) == 0 || len(label) > 63 || label[0] == '-' || label[len(label)-1] == '-' {
				return nil, ErrDestination
			}
			for _, c := range label {
				if !(c >= 'a' && c <= 'z' || c >= '0' && c <= '9' || c == '-') {
					return nil, ErrDestination
				}
			}
		}
	}
	u.Host = host // Remove equivalent default ports to keep policy/cache keys stable.
	return u, nil
}

type resolver interface {
	LookupNetIP(context.Context, string, string) ([]netip.Addr, error)
}

func publicAddresses(ctx context.Context, r resolver, host string) ([]netip.Addr, error) {
	if ip, err := netip.ParseAddr(host); err == nil {
		if !PublicIP(ip) {
			return nil, ErrDestination
		}
		return []netip.Addr{ip.Unmap()}, nil
	}
	ips, err := r.LookupNetIP(ctx, "ip", host)
	if err != nil {
		return nil, err
	}
	if len(ips) == 0 {
		return nil, ErrDestination
	}
	for _, ip := range ips {
		if !PublicIP(ip) {
			return nil, ErrDestination
		}
	}
	return ips, nil
}

func publicDial(ctx context.Context, network, address string) (net.Conn, error) {
	host, port, err := net.SplitHostPort(address)
	if err != nil {
		return nil, ErrDestination
	}
	ips, err := publicAddresses(ctx, net.DefaultResolver, host)
	if err != nil {
		return nil, err
	}
	// Dial the checked address directly; do not resolve the hostname a second time.
	// A failed address is a failed attempt, never an unaccounted automatic retry.
	return (&net.Dialer{}).DialContext(ctx, network, net.JoinHostPort(ips[0].String(), port))
}
