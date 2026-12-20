<?php
declare(strict_types=1);

use LaraBind\Generated\Bindings;
use LaraBind\Runtime;

$app = require dirname(__DIR__).'/laravel/app.php';
$runtime = app(Runtime::class);
$results = [];
$runtime->scope(static function (int $context) use ($runtime, &$results) {
    $client = new Bindings($runtime, $context);
    $block = str_repeat("a\0b\xff", 16384);
    $calls = [
        'php' => static fn (string $bytes): string => $bytes,
        'rust' => $client->rust_app_block(...),
        'go' => $client->go_larabind_local_application_app_Block(...),
        'php_invert' => static fn (string $bytes): string => ~$bytes,
        'rust_invert' => $client->rust_app_invert(...),
        'go_invert' => $client->go_larabind_local_application_app_Invert(...),
    ];
    foreach ($calls as $role => $call) {
        $expected = str_ends_with($role, '_invert') ? ~$block : $block;
        $samples = [];
        for ($i = -50; $i < 1000; ++$i) {
            $start = hrtime(true);
            for ($j = 0; $j < 16; ++$j) {
                $output = $call($block);
            }
            $elapsed = hrtime(true) - $start;
            check($output === $expected && $block === str_repeat("a\0b\xff", 16384), 'binary corruption');
            if ($i >= 0) {
                $samples[] = $elapsed / 16;
            }
        }
        sort($samples);
        $results[$role] = ['p50_ns' => $samples[499], 'p95_ns' => $samples[949], 'p99_ns' => $samples[989],
            'calls_per_second' => (int) (1e12 / array_sum($samples))];
    }
    $profile = $runtime->profile(static function () use ($client, $block) {
        $client->rust_app_block($block);
        $client->go_larabind_local_application_app_Block($block);
    });
    check(count($profile) === 2 && array_sum(array_column($profile, 'calls')) === 2, 'profile totals');
    check(array_sum(array_column($profile, 'failures')) === 0, 'profile failure');
    check($runtime->profile(static function () {}) === [], 'profile reset');
});
$app->terminate();
echo json_encode($results, JSON_THROW_ON_ERROR)."\n";
