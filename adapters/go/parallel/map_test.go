package parallel

import (
	"context"
	"slices"
	"sync/atomic"
	"testing"
	"time"
)

func TestMap(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	var active atomic.Int32
	result, err := Map(ctx, []int{3, 2, 1, 0}, 2, func(n int) int {
		if active.Add(1) > 2 {
			t.Error("exceeded limit")
		}
		defer active.Add(-1)
		time.Sleep(time.Millisecond)
		return n * 2
	})
	if err != nil || active.Load() != 0 || !slices.Equal(result, []int{6, 4, 2, 0}) {
		t.Fatal(result, err)
	}
	fail := func(int) int { panic("fixture") }
	for _, limit := range []int{0, 1, 33} {
		if _, err := Map(ctx, []int{1}, limit, fail); err == nil {
			t.Fatal("accepted failure")
		}
	}
	cancel()
	if _, err := Map(ctx, []int{1}, 1, fail); err != context.Canceled {
		t.Fatal(err)
	}
}

func TestNestedBudget(t *testing.T) {
	if SetWorkerLimit(0) == nil || SetWorkerLimit(2) != nil {
		t.Fatal("limit validation")
	}
	defer SetWorkerLimit(32)
	ctx := context.Background()
	_, err := Map(ctx, []int{1, 2}, 2, func(n int) int {
		if SetWorkerLimit(3) != ErrCapacity {
			t.Error("busy budget changed")
		}
		if _, e := Map(ctx, []int{n}, 1, func(i int) int { return i }); e != ErrCapacity {
			t.Error("nested work exceeded budget")
		}
		return n
	})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := Map(ctx, []int{1, 2, 3}, 3, func(i int) int { return i }); err != ErrCapacity {
		t.Fatal("overcommit")
	}
	if _, err := Map(ctx, []int{1}, 1, func(i int) int { panic("fixture") }); err == nil {
		t.Fatal("panic swallowed")
	}
	if SetWorkerLimit(2) != nil {
		t.Fatal("capacity leaked")
	}
}
