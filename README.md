# LaraBind

LaraBind is an MIT-licensed native interoperability engine written in Rust. It lets PHP, Rust, and Go components call each other inside one application process. Laravel is the first framework integration and PHP owns its application lifecycle.

**Pre-release development.** The native runtime and developer tools have local acceptance fixtures. Public packages and production support are pending.

## Package documentation

Install **roddy/larabind** from a trusted pre-release distribution and run
`php artisan larabind:setup`. Select plain or official Rust and Go profiles
individually or together. An application descriptor remains optional for
separately provisioned releases.
Artisan verifies the precompiled SDK and application binaries, configures
PHP and pins Laravel to the verified release. Application hosts need no
native compilers. Restart the affected workers after installation.

- [Installation](website/docs/installation.md) · [Laravel](website/docs/laravel.md) · [Plain PHP](website/docs/first-call.md)
- [PHP API](website/docs/reference.md) · [Troubleshooting](website/docs/troubleshooting.md) · [Compatibility](website/docs/compatibility.md)
- [Docusaurus site](website/README.md)

## Technical reference

- [Architecture](docs/ARCHITECTURE.md) and [native ABI](docs/ABI.md)
- [Runtime](docs/RUNTIME.md), [ownership](docs/MEMORY_MANAGEMENT.md) and [types](docs/TYPE_SYSTEM.md)
- [Laravel integration](docs/LARAVEL_INTEGRATION.md), [database](docs/DATABASE.md) and [concurrency](docs/CONCURRENCY.md)
- [Streaming](docs/STREAMING.md), [error handling](docs/ERROR_HANDLING.md) and [performance](docs/PERFORMANCE.md)
- [Compatibility matrix](docs/COMPATIBILITY.md), [testing](docs/TESTING.md) and [deployment](docs/DEPLOYMENT.md)

See [Contributing](CONTRIBUTING.md), [Security](SECURITY.md) and the [MIT License](LICENSE).
