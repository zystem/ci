// Package fixture is a tiny Go module that the CI of zystem/ci runs its own
// reusable workflows on (go-checks, fuzz-pr-go). It is not published.
package fixture

import (
	"errors"
	"strings"
)

// Parse reads "key=value" pairs separated by commas.
func Parse(s string) (map[string]string, error) {
	out := map[string]string{}
	if s == "" {
		return out, nil
	}
	for _, pair := range strings.Split(s, ",") {
		k, v, ok := strings.Cut(pair, "=")
		if !ok || k == "" {
			return nil, errors.New("bad pair: " + pair)
		}
		if _, dup := out[k]; dup {
			return nil, errors.New("duplicate key: " + k)
		}
		out[k] = v
	}
	return out, nil
}

// Format writes the pairs back in the order of keys.
func Format(m map[string]string, keys []string) string {
	parts := make([]string, 0, len(keys))
	for _, k := range keys {
		parts = append(parts, k+"="+m[k])
	}
	return strings.Join(parts, ",")
}
