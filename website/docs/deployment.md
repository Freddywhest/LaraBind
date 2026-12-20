---
title: Upgrade and roll back
sidebar_label: Deployment
---

Keep an inventory of the PHP package version, host SDK, application bundle digest, PHP configuration and database schema version for every release. An application bundle can depend on PHP callbacks in a specific version of your application.

## Stage a release

1. Obtain the signed artifacts and independently trusted public key and digests. Verify the PHP package and application code through your usual release controls.
2. Follow [installation](installation.md) on a staging worker. Artisan creates separate digest-specific SDK and application directories. Use a dedicated PHP configuration per pool for independent activation. Keep the previous SDK and bundle available. Never overwrite a library mapped into a worker.
3. Verify the new bundle in a separate pool pinned to its immutable directory and hash. The application installer writes current.json after its startup check. Existing workers still need an explicit deployment change.
4. Run a representative safe operation under the target SAPI, including a callback if your application uses one. Check logs for loader warnings, test a second request and verify the expected result.
5. Shift requests to healthy workers. Drain the previous pool and restart queue workers on the same release. Keep old files until all old processes exit.

## Recover a previous version

If the candidate fails before activation, retain the old settings. If it fails after activation, restore the matching PHP code, configuration, SDK path and previous bundle pin. Start fresh workers and verify them before shifting traffic back. Check queued payload compatibility and any irreversible database changes separately.

## Trust boundaries

The SDK signature covers the compressed archive. The application signature covers the exact bundle.json bytes. Its file digests protect the indexed application artifacts. Neither signature authenticates an arbitrary PHP bootstrap or deployment environment.

Restrict write access to deployment tooling and release directories. Never load request-selected binary paths. Treat native modules as fully trusted process code. Keep credentials, request bodies and object contents out of diagnostics.
