<?php
declare(strict_types=1);

use Illuminate\Support\Facades\Artisan;

$app = require __DIR__.'/app.php';
check(Artisan::call('larabind:setup', ['settings' => $argv[1].'.absent']) === 1, 'invalid configuration');
check(Artisan::call('larabind:setup', ['settings' => $argv[1]]) === 0, 'verified setup');
check(is_file(trim(Artisan::output()).'/bundle.json'), 'published bundle');
echo "Artisan setup passed\n";
