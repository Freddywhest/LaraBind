<?php
declare(strict_types=1);

namespace LaraBind;

/** One pull per fully consumed block. The factory gives the pump sole ownership of its iterator. */
final class ChunkPump
{
    public static function run(\Closure $source, int $limit, \Closure $transform, \Closure $write,
        ?\Closure $cancelled = null, ?int $deadlineNs = null): int
    {
        if ($limit < 0) {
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
        $accepted = 0;
        foreach ($source() as $chunk) {
            $checkpoint();
            if (!is_string($chunk) || strlen($chunk) > 65536 || strlen($chunk) > $limit) {
                throw new \LengthException('Invalid or oversized input block.');
            }
            $limit -= strlen($chunk);
            $result = $transform($chunk);
            if (!is_string($result) || strlen($result) > 65536) {
                throw new \UnexpectedValueException('Invalid output block.');
            }
            for ($offset = 0; $offset < strlen($result); $offset += $count) {
                $checkpoint();
                $count = $write(substr($result, $offset));
                if (!is_int($count) || $count <= 0 || $count > strlen($result) - $offset
                    || $accepted > PHP_INT_MAX - $count) {
                    throw new \UnexpectedValueException('Invalid stream write count.');
                }
                $accepted += $count;
            }
            $checkpoint();
        }
        $checkpoint();
        return $accepted;
    }
}

class_alias(ChunkPump::class, 'PolyBind\\ChunkPump');
