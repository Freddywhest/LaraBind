// Package stream frames bounded, synchronous reader and iterator pulls.
package stream

import (
	"errors"
	"io"
)

var ErrSize = errors.New("invalid LaraBind block size")

func Frame(data []byte, done bool) ([]byte, error) {
	if len(data) > 65536 || (done && len(data) > 0) {
		return nil, ErrSize
	}
	if done {
		return []byte{0}, nil
	}
	return append([]byte{1}, data...), nil
}

// Reader defers a simultaneous read error until after the last data block.
type Reader struct {
	source  io.ReadCloser
	pending error
}

func New(source io.ReadCloser) *Reader { return &Reader{source: source} }

func (r *Reader) Pull() ([]byte, error) {
	if r.source == nil {
		return nil, io.ErrClosedPipe
	}
	if r.pending == nil {
		block := make([]byte, 65537)
		n, err := r.source.Read(block[1:])
		if n < 0 || n > 65536 {
			return nil, ErrSize
		}
		r.pending = err
		if n > 0 {
			block[0] = 1
			return block[:n+1], nil
		}
		if err == nil {
			return nil, io.ErrNoProgress
		}
	}
	if r.pending == io.EOF {
		return []byte{0}, nil
	}
	return nil, r.pending
}

func (r *Reader) Close() error {
	if r.source == nil {
		return nil
	}
	source := r.source
	r.source = nil
	return source.Close()
}
