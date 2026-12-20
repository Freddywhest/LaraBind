<?php
declare(strict_types=1);

namespace LaraBind;

/** A single-use pull sequence scoped to the current synchronous runtime call. */
final readonly class NativeStream
{
    public function __construct(private Runtime $runtime, private int $open, private int $pull, private int $close) {}

    /** @param list<Value> $arguments
     *  @return \Generator<int,string>
     */
    public function items(int $context, array $arguments, int $limit, int $maxItems,
        ?int $deadlineNs = null, ?\Closure $cancelled = null): \Generator
    {
        if ($limit < 0 || $maxItems < 0) {
            throw new \InvalidArgumentException('Negative stream limit.');
        }
        $checkpoint = static function () use ($cancelled, $deadlineNs): void {
            if ($deadlineNs !== null && hrtime(true) >= $deadlineNs) {
                throw new \RuntimeException('Stream deadline exceeded.');
            }
            if ($cancelled && $cancelled()) {
                throw new \RuntimeException('Stream cancelled.');
            }
        };
        $checkpoint();
        $tags = array_map(static fn (Value $arg) => $arg->tag, array_values($arguments));
        $this->runtime->checkSignature($this->open, $tags, Value::HANDLE);
        $this->runtime->checkSignature($this->pull, [Value::HANDLE], Value::BYTES);
        $this->runtime->checkSignature($this->close, [Value::HANDLE], null);
        $token = $this->runtime->invoke($context, $this->open, $arguments);
        if ($token->tag !== Value::HANDLE) {
            throw new \UnexpectedValueException('Expected native stream handle.');
        }
        $failed = false;
        try {
            while (true) {
                $checkpoint();
                $block = $this->runtime->invoke($context, $this->pull, [$token]);
                $checkpoint();
                if ($block->tag !== Value::BYTES) {
                    throw new \UnexpectedValueException('Expected binary stream frame.');
                }
                if ($block->data === "\0") {
                    return;
                }
                if (!str_starts_with($block->data, "\1") || strlen($block->data) > 65537) {
                    throw new \UnexpectedValueException('Invalid stream frame.');
                }
                $length = strlen($block->data) - 1;
                if ($length > $limit || $maxItems === 0) {
                    throw new \LengthException('Stream limit exceeded.');
                }
                --$maxItems;
                $limit -= $length;
                yield substr($block->data, 1);
            }
        } catch (\Throwable $failure) {
            $failed = true;
            throw $failure;
        } finally {
            if ($this->runtime->isActive($context)) {
                try {
                    $this->runtime->invoke($context, $this->close, [$token]);
                } catch (\Throwable $cleanup) {
                    if (!$failed) {
                        throw $cleanup;
                    }
                }
            }
        }
    }
}
