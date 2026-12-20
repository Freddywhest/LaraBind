# Security model

Native modules execute with process authority. Use only trusted modules and dependencies. The ABI and request checks protect against integration mistakes and unauthorized application exports. In-process code can violate memory safety or read process memory, so the ABI does not provide a sandbox.

| Threat | Proposed control |
| --- | --- |
| Untrusted library loading or binary substitution | Resolve from configured immutable artifact roots. Verify provenance, digest, target and identity. Avoid request-controlled library paths and symbols. |
| Accidental publication of internal capabilities | Constrain discovery to configured sources, enforce opt-outs, require explicit external exports and provide reviewable manifests. Exports are internal call targets. |
| Invalid values and handle misuse | Validate schemas and resource limits. Check owner, type, generation and scope for every reference. |
| Request crossover and wrong-thread VM use | Bind to an execution owner, expire all request capabilities on teardown and verify negative concurrency paths. |
| Leakage through traces or diagnostics | Redact sensitive fields, use bounded structured metadata and require explicit debug settings for source details. |
| Vulnerable or compromised build dependencies | Use maintained toolchains, lock dependencies, audit changes and review build scripts and native transitive dependencies. |
| Worker crash or resource exhaustion | Bound supported work, reject excess input and use worker replacement. Cooperatively stop eligible work where possible. |

Test loader failures, malformed structured values, stale or wrong-context handles, unsupported runtime configurations and cleanup during failures. Document vulnerability reporting and release support before publication.
