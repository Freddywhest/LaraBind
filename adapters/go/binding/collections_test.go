package binding

import (
	"strings"
	"testing"
)

func TestOptionalTextValidation(t *testing.T) {
	for _, raw := range [][]byte{{1}, {1, 0, 0, 0, 255}, make([]byte, 8), make([]byte, 524289)} {
		if _, err := DecodeOptionalText(Scalar{Tag: 5, Data: raw}); err == nil {
			t.Fatal("invalid optional text accepted")
		}
	}
	if _, err := DecodeOptionalText(Scalar{Tag: 4, Data: []byte{}}); err == nil {
		t.Fatal("invalid tag accepted")
	}
	for _, text := range []string{strings.Repeat("x", 524285), "\xff"} {
		if _, err := EncodeOptionalText(&text); err == nil {
			t.Fatal("invalid text accepted")
		}
	}
}

func TestMapValidation(t *testing.T) {
	for _, frames := range [][]string{{"x"}, {"x", "", "x", ""}, {"z", "", "a", ""}, {"-1", ""}} {
		payload, err := EncodeTextList(frames)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := DecodeTextMap(payload); err == nil {
			t.Fatal("invalid map")
		}
	}
	if _, err := EncodeTextMap(map[string]string{"0": "x"}); err == nil {
		t.Fatal("integer key")
	}
}
