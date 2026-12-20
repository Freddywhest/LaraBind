<?php

declare(strict_types=1);

namespace LaraBind;

use FFI;
use FFI\CData;

final class FfiBackend implements VerifiedBackend, SignatureBackend
{
    private ?CData $host;
    private array $slots = [];

    public function __construct(private readonly FFI $ffi)
    {
        $this->host = $ffi->pb_host_open();
        if ($this->host === null) {
            throw new \RuntimeException('Cannot open LaraBind FFI host.');
        }
    }

    public static function open(string $library, string $declarations): self
    {
        // A preloaded method has elevated FFI access. Never let the dynamic
        // entry point accept request-selected declarations in that mode.
        if (class_exists(PreloadedHost::class, false)) {
            throw new \RuntimeException('Dynamic FFI is unavailable in a preloaded LaraBind worker.');
        }
        // Repeated host creation executes the same PHP field accesses. Keep
        // their FFI type definitions alive until the PHP execution ends.
        static $definitions = [];
        $key = hash('sha256', (realpath($library) ?: $library) . "\0" . $declarations);
        if (!isset($definitions[$key]) && count($definitions) >= 16) {
            throw new \RuntimeException('Too many FFI host definitions in one PHP execution.');
        }
        $definitions[$key] ??= FFI::cdef($declarations, $library);
        return new self($definitions[$key]);
    }

    /** Use the fixed, administrator-provisioned scope only. */
    public static function preloaded(): self
    {
        if (!class_exists(PreloadedHost::class, false)) {
            throw new \RuntimeException('LaraBind FFI host factory was not preloaded.');
        }
        try {
            $ffi = FFI::scope('LARABIND_HOST_V1');
        } catch (\FFI\Exception $error) {
            throw new \RuntimeException('LaraBind FFI host scope is unavailable.', 0, $error);
        }
        return new self($ffi);
    }

    private function host(): CData
    {
        return $this->host ?? throw new \LogicException('LaraBind backend is closed.');
    }

    public function acceptsSignature(int $id, string $tags, int $result): ?bool
    {
        try {
            return $this->ffi->pb_host_check_signature($this->host(), $id, $tags, strlen($tags), $result) === 0;
        } catch (\FFI\Exception) {
            return null;
        }
    }

    public function load(string $path): void
    {
        if (str_contains($path, "\0")) {
            throw new \InvalidArgumentException('Module path contains a NUL byte.');
        }
        checkStatus($this->ffi->pb_host_load($this->host(), $path), 'Load module');
    }

    public function loadVerified(string $path, string $digest): void
    {
        if (str_contains($path, "\0")) {
            throw new \InvalidArgumentException('Module path contains a NUL byte.');
        }
        checkStatus($this->ffi->pb_host_load_verified($this->host(), $path, $digest, strlen($digest)),
            'Load verified module');
    }

    public function register(int $id, string $name, array $tags, int $result, \Closure $callback): void
    {
        $ffi = $this->ffi;
        $slot = $ffi->new('pb_host_callback[1]');
        $slot[0] = static function ($state, int $context, $args, int $count, $out) use ($ffi, $callback): int {
            try {
                $values = [];
                for ($i = 0; $i < $count; ++$i) {
                    $values[] = self::decode($args[$i]);
                }
                [$status, $data] = $callback($context, $values);
                if ($status === 0) {
                    [$value, $buffers] = self::encode($ffi, [$data]);
                    return $ffi->pb_output_set($out, FFI::addr($value[0]));
                }
                [$lang, $code, $message] = $data;
                $rc = $ffi->pb_output_fail($out, $lang, strlen($lang), $code, strlen($code), $message, strlen($message));
                return $rc === 0 ? $status : $rc;
            } catch (\Throwable) {
                return 7;
            }
        };
        $signature = $tags === [] ? null : $ffi->new('uint32_t[' . count($tags) . ']');
        foreach ($tags as $i => $tag) {
            $signature[$i] = $tag;
        }
        checkStatus($ffi->pb_host_register($this->host(), $id, $name, strlen($name),
            $signature, count($tags), $result, $slot[0], null), 'Register PHP export');
        $this->slots[] = $slot;
    }

    public function enter(): int
    {
        $context = $this->ffi->new('uint64_t');
        checkStatus($this->ffi->pb_host_enter($this->host(), FFI::addr($context)), 'Enter context');
        return $context->cdata;
    }

    public function leave(int $context): void
    {
        checkStatus($this->ffi->pb_host_leave($this->host(), $context), 'Leave context');
    }

    public function invoke(int $context, int $id, array $args): array
    {
        $ffi = $this->ffi;
        $host = $this->host();
        [$values, $buffers] = self::encode($ffi, $args);
        $out = $ffi->pb_output_new();
        if ($out === null) {
            throw new \RuntimeException('Cannot allocate LaraBind result.');
        }
        try {
            $status = $ffi->pb_host_call($host, $context, $id, $values, count($args), $out);
            if ($status === 0) {
                return [0, self::decode($ffi->pb_output_value($out)[0])];
            }
            $length = $ffi->new('size_t');
            $fields = ['host', 'ABI_STATUS', "Invoke failed with ABI status $status"];
            foreach ($fields as $i => $default) {
                $field = $ffi->pb_output_error($out, $i, FFI::addr($length));
                if ($field !== null) {
                    $fields[$i] = FFI::string($field, $length->cdata);
                }
            }
            $path = [];
            try {
                for ($i = 0; $i < 32; ++$i) {
                    $frame = $ffi->pb_output_frame($out, $i);
                    if ($frame <= 0) break;
                    $path[] = $frame;
                }
            } catch (\FFI\Exception) {
                // Older ABI 1.2 host declarations have no optional trace accessor.
            }
            return [$status, $fields, $path];
        } finally {
            $ffi->pb_output_free($out);
        }
    }

    private static function encode(FFI $ffi, array $args): array
    {
        if ($args === []) {
            return [null, []];
        }
        $values = $ffi->new('pb_value[' . count($args) . ']');
        $buffers = [];
        foreach ($args as $i => [$tag, $data]) {
            $values[$i]->tag = $tag;
            switch ($tag) {
                case Value::BOOL:
                    $values[$i]->payload->boolean = (int)$data;
                    break;
                case Value::I64:
                    $values[$i]->payload->integer = $data;
                    break;
                case Value::HANDLE:
                    $values[$i]->payload->handle = $data;
                    break;
                case Value::F64:
                    $values[$i]->payload->floating = $data;
                    break;
                case Value::TEXT:
                case Value::BYTES:
                    $length = strlen($data);
                    $values[$i]->payload->span->len = $length;
                    if ($length !== 0) {
                        $buffer = $ffi->new("uint8_t[$length]");
                        FFI::memcpy($buffer, $data, $length);
                        $values[$i]->payload->span->data = FFI::addr($buffer[0]);
                        $buffers[] = $buffer;
                    }
                    break;
            }
        }
        // Buffer owners must stay live while the native ABI borrows their addresses.
        return [$values, $buffers];
    }

    private static function decode(CData $value): array
    {
        $tag = $value->tag;
        $data = match ($tag) {
            Value::NIL => null,
            Value::BOOL => (bool)$value->payload->boolean,
            Value::I64 => $value->payload->integer,
            Value::HANDLE => $value->payload->handle,
            Value::F64 => $value->payload->floating,
            Value::TEXT, Value::BYTES => $value->payload->span->len === 0
                ? '' : FFI::string($value->payload->span->data, $value->payload->span->len),
            default => throw new \UnexpectedValueException('Unexpected LaraBind value tag.'),
        };
        return [$tag, $data];
    }

    public function handle(int $context, int $operation, int $owner, int $type, int $token): int
    {
        $value = $this->ffi->new('uint64_t');
        $value->cdata = $token;
        checkStatus($this->ffi->pb_host_handle($this->host(), $context, $operation, $owner, $type,
            FFI::addr($value)), 'Object handle');
        return $value->cdata;
    }

    public function close(): void
    {
        if ($this->host !== null) {
            checkStatus($this->ffi->pb_host_close($this->host), 'Close host');
            $this->host = null;
            $this->slots = [];
        }
    }

    public function __destruct()
    {
        if ($this->host !== null) {
            $this->ffi->pb_host_close($this->host);
        }
    }
}

// OPcache may already have installed this alias before Composer loads its files.
if (!class_exists('PolyBind\\FfiBackend', false)) {
    class_alias(FfiBackend::class, 'PolyBind\\FfiBackend');
}
