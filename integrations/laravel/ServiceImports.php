<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

use Illuminate\Container\Container;
use LaraBind\Runtime;

/** Resolve only generated imports listed in the current application's pinned index. */
final class ServiceImports
{
    public static function load(string $class): void
    {
        if (!preg_match('/^(Rust|Go)\\\\(?:Services\\\\[A-Za-z][A-Za-z0-9]*Service|Objects\\\\[A-Za-z][A-Za-z0-9]*Object)$/D', $class)) {
            return;
        }
        $app = Container::getInstance();
        if (!$app->bound('config') || !$app->bound(Native::class)) {
            return;
        }
        $root = $app['config']->get('larabind.bundle');
        if (!is_string($root)) {
            return;
        }
        $files = self::files($root);
        $name = 'php/'.str_replace('\\', '/', $class).'.php';
        $pin = $files[$name] ?? null;
        if ($pin === null) {
            return;
        }
        // Bundle::open verifies all files, provider fingerprints and PHP signatures.
        $app->make(Runtime::class);
        $path = $root.'/'.$name;
        if (!is_string($pin) || !hash_equals($pin, hash_file('sha256', $path))) {
            throw new \RuntimeException('Untrusted LaraBind service import.');
        }
        require_once $path;
    }

    /** @return array<string, string> */
    public static function files(string $root): array
    {
        $app = Container::getInstance();
        $digest = $app['config']->get('larabind.sha256');
        $index = file_get_contents($root.'/bundle.json');
        if (!is_string($digest) || $index === false || !hash_equals($digest, hash('sha256', $index))) {
            throw new \RuntimeException('Untrusted LaraBind service index.');
        }
        return json_decode($index, true, flags: JSON_THROW_ON_ERROR)['files'];
    }
}
