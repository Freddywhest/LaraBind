---
title: Install precompiled packages
sidebar_label: Installation
---

**Pre-release.** There is no public Packagist download yet. Use a trusted
Composer repository containing a distribution for your application. A bare
source checkout does not contain precompiled binaries.

## Laravel quickstart

From your application root, install the distribution and run setup.
Use the version provided by your release administrator.

```bash
composer require roddy/larabind:dev-main
php artisan larabind:setup
php --ri larabind
```

Artisan detects the operating system, CPU, PHP version and thread mode.
Choose plain modules, official framework integration or off for each
language. The wizard offers only combinations included for your host.
It automatically selects a single compatible choice. With a packaged
distribution you do not need a release descriptor or a native compiler.

Setup verifies the precompiled SDK and application, installs them under
`.larabind`, configures the active CLI php.ini and writes
`config/larabind.php`. Use a private application directory with only
`public/` served. Restart web and queue workers, then try the
[Laravel example](laravel.md). For separate PHP configurations see
[CLI and web configuration](#separate-cli-and-web-configuration).

For automated deployment, select the desired combination explicitly.

```bash
php artisan larabind:setup --rust=plain --go=official --no-interaction
```

Each option takes `plain`, `official` or `off`. At least one language must
be enabled. An unavailable combination fails before activation. A precompiled
profile contains a fixed set of services. Changes to custom native code
require a new application release.

## Administrator-managed releases

The following steps cover a separate SDK and application bundle. Skip
these when using the packaged wizard.

## 1. Check the host

```bash
php -v
php -i | grep -E 'PHP Extension =>|Thread Safety'
php -m | grep sodium
uname -sm
python3 --version
```

Use the exact PHP version, module API, thread mode, operating system and CPU listed for the SDK. The signed installer examples use Python 3.12+, Composer 2, PHP CLI with sodium and the PHP extension backend. Confirm the [web worker configuration](backends.md) separately.

## 2. Identify your files

The examples use these local names. Substitute your release paths.

| File or directory | Contents |
| --- | --- |
| `/incoming/larabind` | Trusted PHP package directory containing composer.json, tools and adapters |
| `/incoming/sdk.tar.gz` | Precompiled host, Rust core, PHP extension and FFI files |
| `/incoming/app/` | Release bundle with bundle.json, native libraries and bindings |
| `/incoming/sdk.sig` and `/incoming/app.sig` | Detached signatures for the SDK archive and bundle.json respectively |
| `/trusted/release.pub` | Independently trusted raw 32-byte Ed25519 public key |

Obtain `SDK_SHA256` and `BUNDLE_SHA256` through your trusted deployment configuration. The first pins the archive bytes, the second pins bundle.json. Keep the incoming artifacts immutable and separate from writable upload directories.

## 3. Install the PHP package

From your project's directory, use a Composer path repository for the trusted pre-release checkout. The example assumes its branch is main. An extracted archive without branch information needs a version override in the path repository.

```bash
composer config repositories.larabind path /incoming/larabind
composer require roddy/larabind:dev-main
composer show roddy/larabind
```

If Composer links the directory, keep that source directory accessible for the lifetime of this release. Existing projects using the old local package name should replace the dependency and any path repository version overrides, then refresh the lock in a staging environment.

## 4. Let Artisan configure Laravel

For a Laravel application, obtain a trusted deployment descriptor named
`larabind-release.json` in your application root. The release administrator
supplies the pins and key path. Keep the descriptor outside the public web
root and protect it against edits by upload or application processes.

```json
{
  "sdk": "/incoming/sdk.tar.gz",
  "sdk_sha256": "REPLACE_WITH_TRUSTED_ARCHIVE_DIGEST",
  "sdk_signature": "/incoming/sdk.sig",
  "bundle": "/incoming/app",
  "bundle_sha256": "REPLACE_WITH_TRUSTED_INDEX_DIGEST",
  "bundle_signature": "/incoming/app.sig",
  "public_key": "/trusted/release.pub",
  "destination": "/srv/larabind"
}
```

Both placeholders require 64 lowercase hexadecimal characters. Relative
paths use the descriptor directory. For PHP exports add a `php_bootstrap`
entry with a trusted file that loads their declarations. The destination
must be owned by the deployment account and protected against group and
public writes. Run this from the application root.

```bash
php artisan larabind:setup
```

The command verifies the signatures, stages matching binaries, checks PHP
startup, configures the active CLI php.ini and writes config/larabind.php
with the verified directory and digest. Laravel defaults to the extension
backend. Setup clears cached Laravel configuration when present. No manual
environment variables or service provider edits are needed for the default.

### Separate CLI and web configuration

When CLI and FPM use different ini files, pass both absolute paths.
Explicit paths replace the default. Use paths for the same PHP installation.

```bash
php artisan larabind:setup \
  --ini=/etc/php/8.5/cli/php.ini \
  --ini=/etc/php/8.5/fpm/php.ini
```

Use an account authorized to replace the selected files and write to their
directories. Setup requires existing files to be regular files owned by that
account. For system-managed PHP, ask the administrator to run deployment with
the correct configuration ownership and permissions. Never run an untrusted
application as root. Backups are printed during setup. Repeating the command
updates the managed block without duplicating it.

Restart affected FPM and queue workers through your supervisor, then check
`php --ri larabind` and the [Laravel route](laravel.md). Setup tests the
candidate with PHP CLI. Confirm the web SAPI separately. If you already have
custom settings, see [configuration conflicts](troubleshooting.md).

**Laravel users can stop here.** The remaining steps are for standalone PHP
or administrator-managed installation.

## Standalone PHP: install the host SDK

Use a **new** destination under a private, trusted parent. The installer checks the archive signature, inventory, target and extension startup before moving the SDK into place.

```bash
export TOOLS=/incoming/larabind/tools/bindings
export SDK=/srv/larabind/sdk-1
python3 "$TOOLS/install_sdk.py" /incoming/sdk.tar.gz \
  --output "$SDK" --sha256 "$SDK_SHA256" \
  --public-key /trusted/release.pub --signature /incoming/sdk.sig
php -n -d extension="$SDK/lib/larabind.so" --ri larabind
```

Expect the extension name and version. Keep the entire lib directory together. This check makes no permanent PHP configuration changes.

## Standalone PHP: install the application bundle

```bash
export RELEASES=/srv/larabind/apps
python3 "$TOOLS/install.py" /incoming/app \
  --output "$RELEASES" --sha256 "$BUNDLE_SHA256" \
  --public-key /trusted/release.pub --signature /incoming/app.sig \
  --extension "$SDK/lib/larabind.so"
export LARABIND_BUNDLE="$RELEASES/$BUNDLE_SHA256"
export LARABIND_BUNDLE_SHA256="$BUNDLE_SHA256"
```

For a bundle with PHP exports, also pass `--php-bootstrap /absolute/path/to/bootstrap.php` pointing to a trusted file that loads the declarations. The installer validates files and runs a startup check before updating current.json. Success prints the verified directory.

The variables above apply to your current shell. Configure them separately for web and queue workers. Continue to [plain PHP](first-call.md) or [Laravel](laravel.md).
