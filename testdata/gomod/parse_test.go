package fixture

import (
	"strings"
	"testing"
)

func TestParse(t *testing.T) {
	m, err := Parse("a=1,b=2")
	if err != nil || m["a"] != "1" || m["b"] != "2" {
		t.Fatalf("Parse: %v %v", m, err)
	}
	if _, err := Parse("a=1,a=2"); err == nil {
		t.Fatal("a duplicate key must fail")
	}
}

// FuzzParse checks the invariant parse, format, parse gives the same pairs.
func FuzzParse(f *testing.F) {
	f.Add("a=1")
	f.Add("")
	f.Fuzz(func(t *testing.T, s string) {
		m, err := Parse(s)
		if err != nil {
			return
		}
		keys := []string{}
		if s != "" {
			for _, p := range strings.Split(s, ",") {
				k, _, _ := strings.Cut(p, "=")
				keys = append(keys, k)
			}
		}
		again, err := Parse(Format(m, keys))
		if err != nil || len(again) != len(m) {
			t.Fatalf("round trip of %q: %v %v", s, again, err)
		}
		for k, v := range m {
			if again[k] != v {
				t.Fatalf("round trip of %q changed %s", s, k)
			}
		}
	})
}
