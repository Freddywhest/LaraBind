package app

import (
    "context"
    "larabind.local/go-adapter/parallel"
)

func Increment(values []int64) []int64 {
    output, err := parallel.Map(context.Background(), values, 2, func(n int64) int64 {
        if n == 1<<63-1 { panic("integer overflow") }
        return n+1
    })
    if err != nil { panic(err) }
    return output
}

func CanMap(count int64) bool {
    _, err := parallel.Map(context.Background(), []int64{1,2,3,4}, int(count), func(n int64) int64 { return n })
    return err == nil
}
