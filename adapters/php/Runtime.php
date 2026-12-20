<?php

declare(strict_types=1);

namespace LaraBind;

require_once __DIR__ . '/Attributes.php';

/** Outer presence for adjacent option layers in generated native imports.
 * @template T
 */
final readonly class Some
{
    /** @param T $value */
    public function __construct(public mixed $value) {}
}

final readonly class UInt64 implements \Stringable
{
    private const MAX_DECIMAL = '18446744073709551615';
    private const MAX_SIGNED_DECIMAL = '9223372036854775807';

    private function __construct(
        private string $decimal,
        private string $littleEndian,
    ) {}

    public static function fromInt(int $value): self
    {
        if ($value < 0) {
            throw new \RangeException('Unsigned 64-bit integer cannot be negative.');
        }
        return new self((string) $value, pack('P', $value));
    }

    public static function fromDecimal(string $decimal): self
    {
        if (preg_match('/^(?:0|[1-9][0-9]{0,19})$/D', $decimal) !== 1) {
            throw new \InvalidArgumentException('Expected canonical unsigned base-10 integer string.');
        }
        if (strlen($decimal) === 20 && strcmp($decimal, self::MAX_DECIMAL) > 0) {
            throw new \RangeException('Unsigned integer exceeds u64 maximum.');
        }
        $limbs = [0, 0, 0, 0];
        $length = strlen($decimal);
        for ($i = 0; $i < $length; ++$i) {
            $carry = ord($decimal[$i]) - 48;
            for ($j = 0; $j < 4; ++$j) {
                $acc = $limbs[$j] * 10 + $carry;
                $limbs[$j] = $acc & 0xffff;
                $carry = $acc >> 16;
            }
        }
        return new self($decimal, pack('vvvv', $limbs[0], $limbs[1], $limbs[2], $limbs[3]));
    }

    public static function fromLittleEndianBytes(string $bytes): self
    {
        if (strlen($bytes) !== 8) {
            throw new \UnexpectedValueException('Expected 8 little-endian bytes for u64.');
        }
        $words = array_values(unpack('v4', $bytes));
        if (($words[0] | $words[1] | $words[2] | $words[3]) === 0) {
            return new self('0', $bytes);
        }
        $chunks = [];
        while (($words[0] | $words[1] | $words[2] | $words[3]) !== 0) {
            $remainder = 0;
            for ($j = 3; $j >= 0; --$j) {
                $current = ($remainder << 16) | $words[$j];
                $words[$j] = intdiv($current, 1000000000);
                $remainder = $current % 1000000000;
            }
            $chunks[] = $remainder;
        }
        $decimal = (string) array_pop($chunks);
        foreach (array_reverse($chunks) as $part) {
            $decimal .= sprintf('%09d', $part);
        }
        return new self($decimal, $bytes);
    }

    public function toDecimal(): string
    {
        return $this->decimal;
    }

    public function toLittleEndianBytes(): string
    {
        return $this->littleEndian;
    }

    public function toInt(): int
    {
        if (strlen($this->decimal) > 19
            || (strlen($this->decimal) === 19 && strcmp($this->decimal, self::MAX_SIGNED_DECIMAL) > 0)) {
            throw new \RangeException('u64 value exceeds signed 64-bit PHP int range.');
        }
        return (int) $this->decimal;
    }

    public function equals(self $other): bool
    {
        return $this->littleEndian === $other->littleEndian;
    }

    public function __toString(): string
    {
        return $this->decimal;
    }
}

final readonly class Value
{
    public const NIL = 0;
    public const BOOL = 1;
    public const I64 = 2;
    public const F64 = 3;
    public const TEXT = 4;
    public const BYTES = 5;
    public const HANDLE = 6;

    public function __construct(public int $tag, public mixed $data)
    {
        $valid = match ($tag) {
            self::NIL => $data === null,
            self::BOOL => is_bool($data),
            self::I64 => is_int($data),
            self::HANDLE => is_int($data) && $data > 0,
            self::F64 => is_float($data),
            self::TEXT, self::BYTES => is_string($data) && strlen($data) <= 16 * 1024 * 1024,
            default => false,
        };
        if (!$valid) {
            throw new \InvalidArgumentException('Value does not match its LaraBind ABI tag.');
        }
    }

    public function pair(): array
    {
        return [$this->tag, $this->data];
    }
}

class NativeFailure extends \RuntimeException
{
    /** Select by the stable ABI status. Only execution failures use origin metadata. */
    public static function fromAbi(int $status, string $language, string $code, string $message,
        ?string $traceId = null, array $frames = [], array $causes = [], array $path = []): self
    {
        $class = match ($status) {
            1 => ArgumentFailure::class,
            2, 3 => CompatibilityFailure::class,
            4 => ContextFailure::class,
            5, 6 => RegistrationFailure::class,
            7 => match (true) {
                $language === 'php' => CallbackFailure::class,
                $code === 'PANIC' && in_array($language, ['rust', 'go'], true) => PanicFailure::class,
                default => ExecutionFailure::class,
            },
            8 => InternalFailure::class,
            9 => HandleFailure::class,
            default => self::class,
        };
        return new $class($status, $language, $code, $message, $traceId, $frames, $causes, $path);
    }

    public function __construct(
        public readonly int $status,
        public readonly string $language,
        public readonly string $nativeCode,
        string $message,
        public readonly ?string $traceId = null,
        public readonly array $frames = [],
        public readonly array $causes = [],
        public readonly array $dispatchPath = [],
    ) {
        parent::__construct($message, $status);
    }
}

final class ArgumentFailure extends NativeFailure {}
final class CompatibilityFailure extends NativeFailure {}
final class ContextFailure extends NativeFailure {}
final class RegistrationFailure extends NativeFailure {}
class ExecutionFailure extends NativeFailure {}
final class CallbackFailure extends ExecutionFailure {}
final class PanicFailure extends ExecutionFailure {}
final class InternalFailure extends NativeFailure {}
final class HandleFailure extends NativeFailure {}

/** The backend owns its engine. ABI tags and callback envelopes stay internal. */
interface Backend
{
    public function load(string $path): void;
    public function register(int $id, string $name, array $tags, int $result, \Closure $callback): void;
    public function enter(): int;
    public function leave(int $context): void;
    public function invoke(int $context, int $id, array $args): array;
    public function handle(int $context, int $operation, int $owner, int $type, int $token): int;
    public function close(): void;
}

interface VerifiedBackend extends Backend
{
    public function loadVerified(string $path, string $digest): void;
}

/** @internal Only synchronous PHP-visible dispatches are observable here. */
final class DispatchTrace
{
    /** @param array<class-string<\Throwable>,string> $causeCodes */
    public function __construct(private readonly array $causeCodes = [])
    {
        foreach ($causeCodes as $type => $code) {
            if (!is_string($type) || !is_a($type, \Throwable::class, true)
                || (new \ReflectionClass($type))->getName() !== $type
                || !is_string($code) || !preg_match('/^[A-Z][A-Z0-9_]{0,47}$/D', $code)) {
                throw new \InvalidArgumentException('Expected canonical throwable classes and public cause codes.');
            }
        }
    }

    private array $pending = [];
    private array $ids = [];

    public function enter(int $context, int $id): void
    {
        $this->pending[$context][] = ['id' => $id];
    }

    public function resetCallback(int $context): void
    {
        if (!empty($this->pending[$context])) {
            $index = array_key_last($this->pending[$context]);
            unset($this->pending[$context][$index]['match'], $this->pending[$context][$index]['path']);
        }
    }

    public function observe(int $context, int $callback, \Throwable $error, array $envelope): void
    {
        if (empty($this->pending[$context])) {
            return;
        }
        $index = array_key_last($this->pending[$context]);
        $slot = &$this->pending[$context][$index];
        $slot['match'] = $envelope;
        $slot['frames'] = [['callback' => $callback]];
        $slot['causes'] = [];
        if ($error instanceof NativeFailure && $error->traceId !== null
            && $error->traceId === ($this->ids[$context] ?? null)) {
            $slot['frames'] = array_slice(array_merge($slot['frames'], $error->frames), 0, 31);
            $slot['causes'] = $error->causes;
            $slot['path'] = $error->dispatchPath;
            return;
        }
        for ($i = 0; $error !== null && $i < 8; ++$i, $error = $error->getPrevious()) {
            $slot['causes'][] = $this->causeCodes[$error::class] ?? match (true) {
                $error instanceof NativeFailure => 'native',
                $error instanceof \InvalidArgumentException => 'argument',
                $error instanceof \LogicException => 'logic',
                $error instanceof \RuntimeException => 'runtime',
                $error instanceof \Error => 'engine',
                default => 'exception',
            };
        }
    }

    public function failure(int $context, int $status, array $payload, array $path = []): NativeFailure
    {
        $slot = $this->pending[$context][array_key_last($this->pending[$context])];
        $matched = ($slot['match'] ?? null) === $payload;
        $frames = [['export' => $slot['id']]];
        if ($matched) {
            array_push($frames, ...$slot['frames']);
        }
        if ($matched && isset($slot['path'])) {
            $path = array_slice(array_merge($path, $slot['path']), 0, 32);
        }
        return NativeFailure::fromAbi($status, $payload[0], $payload[1], $payload[2],
            $this->ids[$context] ??= bin2hex(random_bytes(16)), $frames, $matched ? $slot['causes'] : [], $path);
    }

    public function leave(int $context): void
    {
        array_pop($this->pending[$context]);
        if (!$this->pending[$context]) {
            unset($this->pending[$context], $this->ids[$context]);
        }
    }
}

interface SignatureBackend
{
    /** Null indicates an older host without the optional query. */
    public function acceptsSignature(int $id, string $tags, int $result): ?bool;
}

final class Runtime
{
    private const PHP_OWNER = 1;
    private const HANDLE_NEW = 0;
    private const HANDLE_CHECK = 1;
    private const HANDLE_RETAIN = 2;
    private const HANDLE_RELEASE = 3;

    /** @var array<int, array<int, object>> */
    private array $objects = [];

    private bool $profiling = false;
    private int $depth = 0;
    private array $metrics = [];

    public function profile(\Closure $operation): array
    {
        if ($this->profiling) {
            throw new \LogicException('A profiling session is already active.');
        }
        $this->profiling = true;
        try {
            $operation();
            return $this->metrics;
        } finally {
            $this->metrics = [];
            $this->profiling = false;
        }
    }

    private readonly DispatchTrace $trace;

    public function __construct(private readonly Backend $backend, array $causeCodes = [])
    {
        $this->trace = new DispatchTrace($causeCodes);
    }

    public function load(string $path): void
    {
        $this->backend->load($path);
    }

    public function register(int $id, string $name, array $tags, int $result, \Closure $callback): void
    {
        if ($id <= 0 || count($tags) > 256 || $result < Value::NIL || $result > Value::HANDLE) {
            throw new \InvalidArgumentException('Invalid export descriptor.');
        }
        foreach ($tags as $tag) {
            if (!is_int($tag) || $tag < Value::NIL || $tag > Value::HANDLE) {
                throw new \InvalidArgumentException('Invalid export argument tag.');
            }
        }
        $trace = $this->trace;
        $this->backend->register($id, $name, array_values($tags), $result,
            static function (int $context, array $args) use ($callback, $trace, $id): array {
                $trace->resetCallback($context);
                try {
                    $values = array_map(static fn (array $pair): Value => new Value(...$pair), $args);
                    $result = $callback($context, $values);
                    if (!$result instanceof Value) {
                        throw new \UnexpectedValueException('A PHP export must return a LaraBind Value.');
                    }
                    return [0, $result->pair()];
                } catch (NativeFailure $error) {
                    $payload = [$error->language, $error->nativeCode, $error->getMessage()];
                    $trace->observe($context, $id, $error, $payload);
                    return [$error->status, $payload];
                } catch (\Throwable $error) {
                    $payload = ['php', 'CALLBACK_EXCEPTION', 'PHP export threw an exception'];
                    $trace->observe($context, $id, $error, $payload);
                    return [7, $payload];
                }
            });
        $this->phpSignatures[$id] = [array_values($tags), $result];
    }

    /** @var array<int, array{list<int>, int}> */
    private array $phpSignatures = [];

    /** Fall back to PHP registration metadata on older hosts. */
    public function checkSignature(int $id, array $arguments, ?int $result): void
    {
        if ($this->backend instanceof SignatureBackend) {
            $tags = implode('', array_map(static fn (int $tag) => chr($tag), $arguments));
            $ok = $this->backend->acceptsSignature($id, $tags, $result ?? 0xffffffff);
            if ($ok === false) {
                throw new \UnexpectedValueException("Export $id is missing or has an incompatible signature.");
            }
            if ($ok) return;
        }
        if (!isset($this->phpSignatures[$id])) {
            return;
        }
        [$params, $returns] = $this->phpSignatures[$id];
        if ($params !== $arguments || ($result !== null && $returns !== $result)) {
            throw new \UnexpectedValueException("PHP export $id has an incompatible signature.");
        }
    }

    private array $activeScopes = [];

    public function isActive(int $context): bool
    {
        return isset($this->activeScopes[$context]);
    }

    public function scope(\Closure $operation): mixed
    {
        $context = $this->backend->enter();
        $this->activeScopes[$context] = true;
        try {
            return $operation($context);
        } finally {
            unset($this->activeScopes[$context]);
            try {
                $this->backend->leave($context);
            } finally {
                unset($this->objects[$context]);
            }
        }
    }

    public function hold(int $context, int $type, object $object): Value
    {
        $this->checkType($type);
        $token = $this->backend->handle($context, self::HANDLE_NEW, self::PHP_OWNER, $type, 0);
        $this->objects[$context][$token] = $object;
        return new Value(Value::HANDLE, $token);
    }

    public function resolve(int $context, int $type, Value $handle): object
    {
        $token = $this->handleOperation($context, $type, $handle, self::HANDLE_CHECK);
        return $this->objects[$context][$token]
            ?? throw new \LogicException('No PHP-owned object for the retained handle.');
    }

    public function retain(int $context, int $type, Value $handle): void
    {
        $this->handleOperation($context, $type, $handle, self::HANDLE_RETAIN);
    }

    public function release(int $context, int $type, Value $handle): void
    {
        if ($this->handleOperation($context, $type, $handle, self::HANDLE_RELEASE) === 0) {
            unset($this->objects[$context][$handle->data]);
        }
    }

    private function checkType(int $type): void
    {
        if ($type <= 0 || $type > 0xffffffff) {
            throw new \InvalidArgumentException('Invalid object type ID.');
        }
    }

    private function handleOperation(int $context, int $type, Value $handle, int $operation): int
    {
        $this->checkType($type);
        if ($handle->tag !== Value::HANDLE) {
            throw new \InvalidArgumentException('Expected a retained object handle.');
        }
        return $this->backend->handle($context, $operation, self::PHP_OWNER, $type, $handle->data);
    }

    /** @param list<Value> $args */
    public function invoke(int $context, int $id, array $args = []): Value
    {
        if ($context <= 0 || $id <= 0 || count($args) > 256) {
            throw new \InvalidArgumentException('Invalid invocation.');
        }
        if (!$this->profiling) {
            return $this->dispatch($context, $id, $args);
        }
        $started = hrtime(true);
        ++$this->depth;
        $failed = true;
        try {
            $value = $this->dispatch($context, $id, $args);
            $failed = false;
            return $value;
        } finally {
            $elapsed = hrtime(true) - $started;
            $this->metrics[$id] ??= ['calls' => 0, 'failures' => 0, 'total_ns' => 0, 'max_ns' => 0, 'depth' => 0];
            $row = &$this->metrics[$id];
            ++$row['calls'];
            $row['failures'] += (int) $failed;
            $row['total_ns'] += $elapsed;
            $row['max_ns'] = max($row['max_ns'], $elapsed);
            $row['depth'] = max($row['depth'], $this->depth);
            --$this->depth;
        }
    }

    private function dispatch(int $context, int $id, array $args): Value
    {
        $this->trace->enter($context, $id);
        try {
            $response = $this->backend->invoke(
                $context, $id, array_map(static fn (Value $value): array => $value->pair(), array_values($args)),
            );
            [$status, $payload] = $response;
            if ($status !== 0) {
                throw $this->trace->failure($context, $status, $payload, $response[2] ?? []);
            }
            return new Value(...$payload);
        } finally {
            $this->trace->leave($context);
        }
    }

    public function close(): void
    {
        $this->backend->close();
    }
}

function checkStatus(int $status, string $operation): void
{
    if ($status !== 0) {
        throw NativeFailure::fromAbi($status, 'host', 'ABI_STATUS', "$operation failed with ABI status $status");
    }
}

// Keep PHP type checks valid for bindings compiled with the previous namespace.
foreach ([UInt64::class, Value::class, NativeFailure::class, Backend::class, VerifiedBackend::class, Runtime::class] as $type) {
    $legacy = 'PolyBind\\' . substr($type, strlen(__NAMESPACE__) + 1);
    if (!class_exists($legacy, false) && !interface_exists($legacy, false)) {
        class_alias($type, $legacy);
    }
}
unset($type, $legacy);
