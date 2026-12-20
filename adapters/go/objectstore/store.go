// Package objectstore owns Go values behind tokens validated by LaraBind.
package objectstore

import "sync"

type entry[T any] struct {
	value    T
	borrowed bool
	removed  bool
	release  func(*T)
}

// Store is a module-lifetime owner table. Validate each token's context,
// owner and type through the host ABI before looking it up.
type Store[T any] struct {
	mu      sync.Mutex
	entries map[uint64]*entry[T]
}

func (s *Store[T]) Insert(token uint64, value T) bool {
	return s.InsertOwned(token, value, nil)
}

// InsertOwned transfers cleanup responsibility only on success. Release runs
// once after invalidation and the last borrow, outside the registry lock.
func (s *Store[T]) InsertOwned(token uint64, value T, release func(*T)) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	if token == 0 || s.entries[token] != nil {
		return false
	}
	if s.entries == nil {
		s.entries = make(map[uint64]*entry[T])
	}
	s.entries[token] = &entry[T]{value: value, release: release}
	return true
}

// A destructor panic must never unwind through an ABI release callback.
func (item *entry[T]) dispose() {
	if item.release != nil {
		defer func() { recover() }()
		item.release(&item.value)
	}
}

// With borrows a Go object within the owner runtime. The callback must not
// retain its pointer. A recursive borrow fails instead of blocking.
func (s *Store[T]) With(token uint64, operation func(*T)) bool {
	s.mu.Lock()
	item := s.entries[token]
	if item == nil || item.borrowed {
		s.mu.Unlock()
		return false
	}
	item.borrowed = true
	s.mu.Unlock()
	defer func() {
		s.mu.Lock()
		item.borrowed = false
		removed := item.removed
		s.mu.Unlock()
		if removed {
			item.dispose()
		}
	}()
	operation(&item.value)
	return true
}

// Delete is called after the engine invalidates the token.
func (s *Store[T]) Delete(token uint64) bool {
	s.mu.Lock()
	item := s.entries[token]
	if item == nil {
		s.mu.Unlock()
		return false
	}
	delete(s.entries, token)
	item.removed = true
	borrowed := item.borrowed
	s.mu.Unlock()
	if !borrowed {
		item.dispose()
	}
	return true
}

func (s *Store[T]) Len() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return len(s.entries)
}
