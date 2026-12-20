<?php

declare(strict_types=1);

namespace LaraBind;

final class ExtensionBackend implements VerifiedBackend, SignatureBackend
{
    private mixed $host;

    public function __construct()
    {
        if (!extension_loaded('larabind')) {
            throw new \RuntimeException('The LaraBind PHP extension is not loaded.');
        }
        $this->host = larabind_host_open();
    }

    private function host(): mixed
    {
        return $this->host ?? throw new \LogicException('LaraBind backend is closed.');
    }

    public function acceptsSignature(int $id, string $tags, int $result): ?bool
    {
        if (!function_exists('larabind_host_check_signature')) return null;
        return larabind_host_check_signature($this->host(), $id, $tags, $result) === 0;
    }

    public function load(string $path): void
    {
        checkStatus(larabind_host_load($this->host(), $path), 'Load module');
    }

    public function loadVerified(string $path, string $digest): void
    {
        checkStatus(larabind_host_load($this->host(), $path, $digest), 'Load verified module');
    }

    public function register(int $id, string $name, array $tags, int $result, \Closure $callback): void
    {
        checkStatus(larabind_host_register($this->host(), $id, $name, $tags, $result, $callback), 'Register PHP export');
    }

    public function enter(): int
    {
        return larabind_host_enter($this->host());
    }

    public function leave(int $context): void
    {
        checkStatus(larabind_host_leave($this->host(), $context), 'Leave context');
    }

    public function invoke(int $context, int $id, array $args): array
    {
        return larabind_host_call($this->host(), $context, $id, $args);
    }

    public function handle(int $context, int $operation, int $owner, int $type, int $token): int
    {
        [$status, $id] = larabind_host_handle($this->host(), $context, $operation, $owner, $type, $token);
        checkStatus($status, 'Object handle');
        return $id;
    }

    public function close(): void
    {
        if ($this->host !== null) {
            checkStatus(larabind_host_close($this->host), 'Close host');
            $this->host = null;
        }
    }
}

class_alias(ExtensionBackend::class, 'PolyBind\\ExtensionBackend');
