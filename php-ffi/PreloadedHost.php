<?php
declare(strict_types=1);

namespace LaraBind;

// OPcache preload only. Register code in the master, open hosts in workers.
final class PreloadedHost {}

require_once __DIR__ . '/../adapters/php/Runtime.php';
require_once __DIR__ . '/FfiBackend.php';
