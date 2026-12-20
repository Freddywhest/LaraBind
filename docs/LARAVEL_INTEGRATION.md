# Laravel integration

PHP owns application bootstrap, service container and providers, routing, middleware, auth, sessions, cookies, config, response generation and termination. The Laravel package registers generated proxies through normal PHP mechanisms. Rust and Go code may handle compatible components while Laravel retains the entry point. Plain native modules and components built with compatible official Laravel Rust and Go libraries remain in scope.

| Component | Target behavior |
| --- | --- |
| Controllers and routes | Register with Laravel routes by class and method. Adapt request, validated input and return values to normal responses, redirects, uploads where supported, and Inertia rendering. |
| Services and container | Resolve bindings in PHP, respect container scopes and injection, and substitute test doubles through compatible proxies. |
| Middleware | Generated wrapper participates in Laravel order, supports short-circuiting and invokes the owner-scoped continuation according to a validated contract. |
| Auth, policies, session and cookies | Delegate identity, authorization, session reads and writes, and response cookies to the active PHP context. |
| Config, cache and logs | Consume resolved cached PHP configuration, share supported cache semantics and encoding, and route structured logs through host context. |
| Models and migrations | Apply the [database contract](DATABASE.md). Native migrations remain an optional integration target with explicit ownership. |
| Events and listeners | Route compatible events through Laravel's dispatcher with declared mapping and sync or queued listener semantics. |
| Queues and notifications | Generate PHP job or notification wrappers. Preserve supported timeout, retry, failed job, batching, chaining and middleware behavior. Verify Horizon compatibility. |
| Console, validators and scheduling | Register Artisan commands, Laravel validation rules and scheduled callables through host APIs. |
| Service providers | Register and boot compatible native contributions in the corresponding Laravel lifecycle stage. Resolve ordering and teardown under container rules. |

Live references are confined to the request owner. Keep PHP the source of truth when Rust or Go accesses context. Public web traffic enters Laravel through normal routes. No Rust or Go web server is required to call a component.

Preserve official APIs where they can fulfill the host contract. Evaluate each compiled framework package for callable APIs, boot requirements, middleware, container ownership and threading before setup offers that integration. Record partial compatibility by feature and pinned version. [Laravel Rust announcement](https://laravel.com/blog/introducing-laravel-for-rust), [Laravel supported frameworks](https://laravel.com/cloud/frameworks).

## Preserve upstream APIs

Use Laravel PHP APIs and extension points for lifecycle, routing, auth, sessions, storage, queue work, responses and other host services. Call public APIs of the supported official Go and Rust frameworks wherever technically possible. Adapters provide lifetime checks, type conversion and host context mediation. They should reuse framework functionality instead of duplicating it. If an upstream feature requires incompatible lifecycle ownership, record the limitation and explore a compatible official entry point before proposing a substitute. The [setup modes](../website/docs/installation.md) and [compatibility matrix](COMPATIBILITY.md) define selection and verification. Files, uploads and streamed responses follow the [streaming contract](STREAMING.md).

## Pinned application provider

Register LaraBindServiceProvider after binding VerifiedBackend to a factory returning a fresh backend. Configure larabind.bundle with the immutable directory and larabind.sha256 with the trusted index digest. Inject Native and call scope with a closure receiving the generated Bindings. Consume values within that scope. Laravel owns authentication, session management, Gate policy and termination. Transfer accepts a validated UploadedFile, an input byte limit and a synchronous transform. Authorize access before creating the response. See the [feature fixture](../tests/laravel/feature.php).

## Precompiled release installation

Run `php artisan larabind:setup` with a trusted deployment descriptor to
activate signed SDK and application artifacts, configure PHP and pin the
Laravel runtime. See [the release guide](../website/docs/installation.md). Explicit setup.json
is the legacy maintainer path.
