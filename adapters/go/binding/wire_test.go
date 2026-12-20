package binding

import (
	"math"
	"strings"
	"testing"
	"time"
	"unsafe"
)

func TestExtendedPrimitivesAndRecursiveWireCodecs(t *testing.T) {
	u, err := DecodeUint64(EncodeUint64(math.MaxUint64), "$")
	if err != nil || u != math.MaxUint64 {
		t.Fatalf("u64 roundtrip failed: %v %v", u, err)
	}
	if _, err := DecodeUint8(Scalar{Tag: 2, Data: int64(256)}, "$.age"); err == nil || !strings.Contains(err.Error(), "$.age") {
		t.Fatalf("expected path error on u8 overflow, got %v", err)
	}
	if _, err := EncodeFloat64(math.NaN(), "$.score"); err == nil {
		t.Fatal("expected NaN rejection")
	}
	if _, err := DecodeFloat32(Scalar{Tag: 3, Data: 1e300}, "$.ratio"); err == nil {
		t.Fatal("expected f32 overflow rejection")
	}

	for _, raw := range []float64{0.1, math.SmallestNonzeroFloat64} {
		if _, err := DecodeFloat32(Scalar{Tag: 3, Data: raw}, "$.ratio"); err == nil {
			t.Fatal("expected lossy f32 rejection")
		}
	}
	preEpoch := time.Unix(-1, 250_000_000).UTC()
	rt, err := DecodeInstant(EncodeInstant(preEpoch), "$")
	if err != nil || !rt.Equal(preEpoch) || rt.Location() != time.UTC {
		t.Fatalf("instant roundtrip failed: %v %v", rt, err)
	}

	zero := uint16(0)
	top := uint16(math.MaxUint16)
	input := map[int64][]*uint16{
		-5: {nil, &zero, &top},
		42: {},
	}
	encoded, err := EncodeWire(func(w *WireWriter) error {
		return WriteI64Map(w, input, "$", 0, func(w *WireWriter, list []*uint16, p string, d int) error {
			return WriteList(w, list, p, d, func(w *WireWriter, opt *uint16, p string, d int) error {
				return WriteOptional(w, opt, p, d, func(w *WireWriter, val uint16, p string, d int) error {
					return w.WriteUint16(val, p, d)
				})
			})
		})
	})
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeWire(encoded, "$", func(r *WireReader) (map[int64][]*uint16, error) {
		return ReadI64Map(r, "$", 0, func(r *WireReader, p string, d int) ([]*uint16, error) {
			return ReadList(r, p, d, func(r *WireReader, p string, d int) (*uint16, error) {
				return ReadOptional(r, p, d, func(r *WireReader, p string, d int) (uint16, error) {
					return r.ReadUint16(p, d)
				})
			})
		})
	})
	if err != nil || len(decoded[-5]) != 3 || decoded[-5][0] != nil || *decoded[-5][1] != 0 || *decoded[-5][2] != math.MaxUint16 {
		t.Fatalf("recursive map roundtrip mismatch: %v %v", decoded, err)
	}

	type Node struct{ Next *Node }
	cyclic := &Node{}
	cyclic.Next = cyclic
	var writeNode func(*WireWriter, *Node, string, int) error
	writeNode = func(w *WireWriter, n *Node, p string, d int) error {
		ptr := uintptr(unsafe.Pointer(n))
		if err := w.EnterPtr(ptr, p); err != nil {
			return err
		}
		defer w.LeavePtr(ptr)
		return WriteOptional(w, &n.Next, p+".next", d+1, func(w *WireWriter, child *Node, cp string, cd int) error {
			if child == nil {
				return nil
			}
			return writeNode(w, child, cp, cd)
		})
	}
	if _, err := EncodeWire(func(w *WireWriter) error { return writeNode(w, cyclic, "$", 0) }); err == nil || !strings.Contains(err.Error(), "cyclic") {
		t.Fatalf("expected cyclic graph rejection, got %v", err)
	}
}
