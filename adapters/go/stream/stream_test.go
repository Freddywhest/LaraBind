package stream

import (
	"bytes"
	"io"
	"testing"
)

type last struct{ closed int }

func (l *last) Read(p []byte) (int, error) { p[0] = 7; return 1, io.ErrUnexpectedEOF }
func (l *last) Close() error               { l.closed++; return nil }
func TestDeferredError(t *testing.T) {
	input := &last{}
	r := New(input)
	if b, e := r.Pull(); e != nil || !bytes.Equal(b, []byte{1, 7}) {
		t.Fatal("lost final data")
	}
	if _, e := r.Pull(); e != io.ErrUnexpectedEOF {
		t.Fatal(e)
	}
	r.Close()
	r.Close()
	if input.closed != 1 {
		t.Fatal("double close")
	}
	if _, e := r.Pull(); e != io.ErrClosedPipe {
		t.Fatal(e)
	}
	if _, e := Frame(make([]byte, 65537), false); e != ErrSize {
		t.Fatal(e)
	}
	if b, e := Frame(nil, false); e != nil || !bytes.Equal(b, []byte{1}) {
		t.Fatal("empty item")
	}
}
