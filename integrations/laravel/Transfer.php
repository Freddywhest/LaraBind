<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

use LaraBind\ChunkPump;
use Illuminate\Http\UploadedFile;
use Symfony\Component\HttpFoundation\StreamedResponse;

final class Transfer
{
    public function __construct(private readonly Native $native) {}

    /** Transform one bounded block at a time using ordinary service methods. */
    public function stream(UploadedFile $upload, int $limit, \Closure $transform, ?int $deadlineNs = null): StreamedResponse
    {
        // Generated service methods open their own live scopes when bytes are sent.
        return $this->makeStream($upload, $limit, $transform, $deadlineNs, null);
    }

    public function response(UploadedFile $upload, int $limit, \Closure $transform, ?int $deadlineNs = null): StreamedResponse
    {
        return $this->makeStream($upload, $limit, $transform, $deadlineNs, $this->native);
    }

    private function makeStream(UploadedFile $upload, int $limit, \Closure $transform, ?int $deadlineNs, ?Native $native): StreamedResponse
    {
        if (!$upload->isValid() || $limit < 0 || $upload->getSize() > $limit) {
            throw new \InvalidArgumentException('Invalid or oversized upload.');
        }
        return new StreamedResponse(static function () use ($upload, $limit, $transform, $deadlineNs, $native): void {
            $input = fopen($upload->getPathname(), 'rb');
            if (!$input) {
                throw new \RuntimeException('Cannot open upload.');
            }
            try {
                $consume = static function ($bindings) use ($input, $limit, $transform, $deadlineNs, $native): void {
                    $source = static function () use ($input): \Generator {
                        while (!feof($input)) {
                            $block = fread($input, 65536);
                            if ($block === false || ($block === '' && !feof($input))) {
                                throw new \RuntimeException('Upload read failed.');
                            }
                            if ($block !== '') {
                                yield $block;
                            }
                        }
                    };
                    ChunkPump::run($source, $limit, $native ? fn ($block) => $transform($bindings, $block) : $transform,
                        static function (string $bytes): int {
                            echo $bytes;
                            flush();
                            return strlen($bytes);
                        }, static fn () => (bool) connection_aborted(), $deadlineNs);
                };
                if ($native) {
                    $native->scope($consume);
                } else {
                    $consume(null);
                }
            } finally {
                fclose($input);
            }
        }, 200, ['Content-Type' => 'application/octet-stream']);
    }
}
