---
title: Stream files and uploads
sidebar_label: Streams
---

Choose a byte limit before opening a reader. For iterators also bound the number of items, because a valid item can be empty.

## Laravel upload response

The example assumes a bundle with the two binary identity methods shown. In a controller, authorize the caller and validate the upload before returning the streamed response.

```php
use Illuminate\Http\Request;
use Rust\Services\AppService as RustApp;
use Go\Services\AppService as GoApp;
use LaraBind\Laravel\Transfer;

function download(Request $request, Transfer $transfer)
{
    $file = $request->validate(['file' => ['required', 'file', 'max:1024']])['file'];
    return $transfer->stream(
        $file,
        1024 * 1024,
        static fn (string $block): string => GoApp::block(RustApp::block($block)),
        hrtime(true) + 10_000_000_000,
    );
}
```

The validation limit is in KiB. Transfer uses bytes and an absolute monotonic deadline in nanoseconds. A transform must handle arbitrary block boundaries. A UTF-8 character or application record can span blocks.

## Pull from an included reader

If your provider supplies a generated Streams class, load it through its trusted bootstrap. For a reader named rustBlocks with one length argument, the following fragment reads at most 1 MiB in 16 items.

```php
$runtime->scope(function (int $scope) use ($runtime, $consume) {
    $reader = new \LaraBind\Generated\Streams($runtime, $scope);
    $items = $reader->rustBlocks(1048576, 1048576, 16);
    try {
        foreach ($items as $bytes) {
            $consume($bytes);
        }
    } finally {
        unset($items);
    }
});
```

The consumer controls demand by advancing the iterator. Native frames carry at most 64 KiB of payload. EOF and an empty item are distinct. Do not hold extra generator references across scope exit. For a partial writer use ChunkPump so the next block waits for the current write to finish.

Deadlines and cancellation are cooperative. They cannot interrupt arbitrary running native code. Once response bytes leave the worker, a later error can produce an incomplete download.

## Native consumers

A release can include typed readers for declared iterator operations.
For example, the items fixture exposes `stream_items` in Rust and
`StreamItems` in Go. Each visitor finishes before the next read.
Set both byte and item limits, even for an iterator of empty strings.

```rust
let budget = larabind_rust_adapter::stream::Budget {
    bytes: 1_048_576, items: 256, deadline: None,
};
imports::stream_items(call, budget, |block| {
    digest.update(block);
    Ok(())
})?;
```

```go
err := client.StreamItems(ctx, 1<<20, 256, func(block []byte) error {
    _, err := digest.Write(block)
    return err
})
```

Return a visitor error to stop. Go also checks its context between reads.
For Rust use a monotonic deadline when work has a time limit. The reader
releases its token on completion or failure. An ordinary byte function
does not become a stream unless the provider declares the stream operations.

## Diagnosing a failed reader

A provider signature mismatch can fail before the first item is read.
Check the installed release and the callback's declared parameter and
return types. If reading and closing both fail, the reader reports the
read failure. A close failure after normal end of input still reaches the
caller. Avoid retrying a partially sent response.
