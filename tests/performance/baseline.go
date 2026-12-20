// Standalone comparison program, outside LaraBind runtime and deployment.
package main

import (
	"bytes"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"sort"
	"time"
)

//go:noinline
func echo(input []byte) []byte { return input }

//go:noinline
func invert(input []byte) []byte {
	for i := range input {
		input[i] = ^input[i]
	}
	return input
}

func main() {
	operation, iterations := echo, 4096
	if os.Getenv("BENCH_WORKLOAD") == "invert" {
		operation, iterations = invert, 16
		if !bytes.Equal(operation([]byte{0, 255}), []byte{255, 0}) {
			panic("invalid transform")
		}
	}
	if len(os.Args) == 1 {
		block := bytes.Repeat([]byte{'a', 0, 'b', 255}, 16384)
		output := bytes.Clone(block)
		var samples []int64
		for i := -50; i < 1000; i++ {
			start := time.Now()
			for range iterations {
				output = operation(output)
			}
			elapsed := time.Since(start).Nanoseconds()
			if !bytes.Equal(block, output) {
				panic("invalid block")
			}
			if i >= 0 {
				samples = append(samples, elapsed)
			}
		}
		sort.Slice(samples, func(i, j int) bool { return samples[i] < samples[j] })
		fmt.Println(float64(samples[499])/float64(iterations), float64(samples[949])/float64(iterations), float64(samples[989])/float64(iterations))
		return
	}
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		panic(err)
	}
	fmt.Println(listener.Addr())
	server := http.Server{ReadTimeout: 5 * time.Second, WriteTimeout: 5 * time.Second,
		Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.Method != "POST" || r.ContentLength != 65536 {
				w.WriteHeader(400)
				return
			}
			block, err := io.ReadAll(io.LimitReader(r.Body, 65536))
			if err != nil {
				w.WriteHeader(400)
				return
			}
			w.Write(operation(block))
		})}
	server.SetKeepAlivesEnabled(false)
	panic(server.Serve(listener))
}
