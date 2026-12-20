package objectstore

import (
	"sync/atomic"
	"testing"
)

func TestBorrowPinsResource(t *testing.T) {
	var s Store[int]
	var closed atomic.Int32
	closeValue := func(v *int) {
		if *v != 42 || s.Len() != 0 {
			t.Error("released before borrower finished or token invalidated")
		}
		closed.Add(1)
	}
	if !s.InsertOwned(7, 41, closeValue) || s.InsertOwned(7, 0, closeValue) || s.InsertOwned(0, 0, closeValue) {
		t.Fatal("ownership transfer")
	}
	started, resume, done := make(chan struct{}), make(chan struct{}), make(chan struct{})
	go func() {
		defer close(done)
		s.With(7, func(v *int) {
			close(started)
			<-resume
			*v++
		})
	}()
	<-started
	if s.With(7, nil) || !s.Delete(7) || s.Delete(7) || s.With(7, nil) || closed.Load() != 0 {
		t.Error("borrow or invalidation")
	}
	close(resume)
	<-done
	if closed.Load() != 1 {
		t.Fatal("cleanup count")
	}
}

func TestReentrantReleaseAndPanics(t *testing.T) {
	var s Store[int]
	calls := 0
	release := func(*int) { calls++; panic("cleanup") }
	s.InsertOwned(1, 0, release)
	s.Delete(1)
	s.InsertOwned(2, 0, release)
	func() {
		defer func() {
			if recover() != "operation" {
				t.Fatal("lost original panic")
			}
		}()
		s.With(2, func(*int) {
			s.Delete(2)
			panic("operation")
		})
	}()
	if calls != 2 || s.Len() != 0 {
		t.Fatal("resource leak")
	}
}
