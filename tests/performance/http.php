<?php
declare(strict_types=1);

// External service comparison only. No LaraBind backend is opened.
$app = require dirname(__DIR__).'/laravel/app.php';
$block = str_repeat("a\0b\xff", 16384);
$expected = ($argv[2] ?? '') === 'invert' ? ~$block : $block;
$client = curl_init('http://'.$argv[1].'/');
curl_setopt_array($client, [
    CURLOPT_RETURNTRANSFER => true, CURLOPT_POSTFIELDS => $block,
    CURLOPT_HTTPHEADER => ['Content-Type: application/octet-stream', 'Connection: close', 'Expect:'],
    CURLOPT_PROXY => '', CURLOPT_TIMEOUT => 5, CURLOPT_FRESH_CONNECT => true,
]);
$samples = [];
for ($i = -50; $i < 1000; ++$i) {
    $start = hrtime(true);
    $result = curl_exec($client);
    $elapsed = hrtime(true) - $start;
    check($result === $expected && curl_getinfo($client, CURLINFO_HTTP_CODE) === 200, 'response mismatch');
    if ($i >= 0) {
        $samples[] = $elapsed;
    }
}
sort($samples);
echo json_encode([$samples[499], $samples[949], $samples[989]]);
