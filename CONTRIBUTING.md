# Contributing

Start with the [architecture](docs/ARCHITECTURE.md) and [test guide](docs/TESTING.md).
Keep native calls in the host process and keep the Rust core independent of Laravel.

Describe the behavior your change affects, the configurations you tested and
how to reproduce the results. For ABI or adapter changes, cover ownership,
error paths and compatibility. For benchmarks, record build flags, hardware,
runtime versions and raw measurements. Update the relevant documentation
when changing a public contract.

Keep generated build outputs and local credentials out of Git. Commit relevant dependency manifests and lock files under the package's documented policy. Contributions are made under the repository's [MIT license](LICENSE). Report vulnerabilities privately using [Security](SECURITY.md).
