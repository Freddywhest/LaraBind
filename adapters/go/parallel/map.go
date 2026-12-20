// Package parallel runs bounded native work without PHP runtime objects.
package parallel

import (
	"context"
	"errors"
	"sync"
)

var ErrCapacity = errors.New("native Go worker budget exhausted")
var budget = struct {
	sync.Mutex
	limit, active int
}{limit: 32}

// SetWorkerLimit changes the aggregate Go provider budget only while idle.
func SetWorkerLimit(limit int) error {
	budget.Lock()
	defer budget.Unlock()
	if limit < 1 || limit > 32 {
		return errors.New("invalid Go worker budget")
	}
	if budget.active != 0 {
		return ErrCapacity
	}
	budget.limit = limit
	return nil
}

func reserve(count int) bool {
	budget.Lock()
	defer budget.Unlock()
	if count > budget.limit-budget.active {
		return false
	}
	budget.active += count
	return true
}

func release(count int) {
	budget.Lock()
	budget.active -= count
	budget.Unlock()
}

func Map[T, U any](ctx context.Context, input []T, limit int, operation func(T) U) ([]U, error) {
	if limit < 1 || limit > 32 || len(input) > 65536 {
		return nil, errors.New("invalid parallel work limit")
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	count := min(limit, len(input))
	if !reserve(count) {
		return nil, ErrCapacity
	}
	defer release(count)
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	output := make([]U, len(input))
	var workers sync.WaitGroup
	var failed sync.Once
	var failure error
	for start := range count {
		workers.Add(1)
		go func() {
			defer workers.Done()
			defer func() {
				if recover() != nil {
					failed.Do(func() {
						failure = errors.New("native worker failed")
						cancel()
					})
				}
			}()
			for i := start; i < len(input) && ctx.Err() == nil; i += limit {
				output[i] = operation(input[i])
			}
		}()
	}
	workers.Wait()
	if failure != nil {
		return nil, failure
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return output, nil
}
