# Go shared library and PHP FFI probe

Run from this directory on the Apple Silicon candidate with Go 1.25+, cgo, a C compiler and PHP CLI with FFI. The fixture uses only standard library packages.

```sh
probe_dir=$(mktemp -d)
GOTOOLCHAIN=local GOCACHE="$probe_dir/cache" go build -buildmode=c-shared -o "$probe_dir/probe.dylib" .
php probe.php "$probe_dir/probe.dylib"
```

The fixture checks exactly 100 synchronous PHP → Go → PHP calls, expected results and identical process IDs. This fixture exercises plain Go and PHP FFI before integration with the LaraBind core. It has no scope, thread-hop, FPM or error-translation coverage.
