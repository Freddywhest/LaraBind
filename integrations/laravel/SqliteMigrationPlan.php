<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

/**
 * CLI deployment only. Supply every PHP-owned file and a dedicated file
 * for each opted-in native owner. Use trusted paths on a local filesystem.
 */
final readonly class SqliteMigrationPlan
{
    /** @param list<string> $php */
    public function __construct(private array $php, private ?string $rust = null, private ?string $go = null) {}

    /** @return array<string,int> Counts reported by the upstream migrators. */
    public function apply(?\Closure $rust = null, ?\Closure $go = null): array
    {
        if (PHP_SAPI !== 'cli' || !array_is_list($this->php)) {
            throw new \LogicException('Use a CLI migration plan with a list of PHP databases.');
        }
        $seen = [];
        $paths = [];
        $locks = [];
        $counts = [];
        $unclaimed = [];
        $claim = static function (string $file) use (&$seen): string {
            clearstatcache(true, $file);
            $path = realpath($file);
            $stat = $path !== false && is_file($path) ? stat($path) : false;
            if (!$stat || $stat['nlink'] !== 1 || str_ends_with($path, '.larabind-migration.lock')) {
                throw new \InvalidArgumentException('Use an existing dedicated SQLite file without hard links.');
            }
            $key = $stat['dev'].'-'.$stat['ino'];
            if (isset($seen[$key])) {
                throw new \InvalidArgumentException('Each SQLite file must have a single migration owner.');
            }
            $seen[$key] = true;
            return $path;
        };
        foreach ($this->php as $file) {
            $path = $claim($file);
            if (file_exists($path.'.larabind-migration.lock')) {
                throw new \LogicException('A native SQLite owner has already claimed this file.');
            }
        }
        $steps = ['rust' => $rust, 'go' => $go];
        foreach ($steps as $owner => $step) {
            if (($this->$owner === null) !== ($step === null)) {
                throw new \InvalidArgumentException('Each native owner needs both a file and a migration callback.');
            }
            if ($step !== null) {
                $paths[$owner] = $claim($this->$owner);
            }
        }
        try {
            // Never open a database file as a lock. Closing an unrelated file
            // descriptor can invalidate SQLite advisory locks in this process.
            foreach ($paths as $owner => $path) {
                $name = $path.'.larabind-migration.lock';
                if (is_link($name) || (file_exists($name) && (!is_file($name) || stat($name)['nlink'] !== 1))) {
                    throw new \LogicException('Unsafe migration lock path.');
                }
                $lock = fopen($name, 'c+');
                if (!$lock) {
                    throw new \RuntimeException('Cannot open the migration lock.');
                }
                $locks[$owner] = $lock;
                if (!flock($lock, LOCK_EX | LOCK_NB)) {
                    throw new \RuntimeException('Another deployment holds the migration lock.');
                }
                if (!rewind($lock)) {
                    throw new \RuntimeException('Cannot inspect the migration lock.');
                }
                $record = fread($lock, 16);
                $unclaimed[$owner] = $record === '';
                if (!$unclaimed[$owner] && $record !== $owner) {
                    throw new \LogicException('The recorded SQLite migration owner differs.');
                }
            }
            foreach ($paths as $owner => $path) {
                $step = $steps[$owner];
                $lock = $locks[$owner];
                if ($unclaimed[$owner] && (!rewind($lock) || fwrite($lock, $owner) !== strlen($owner)
                    || !fflush($lock) || !fsync($lock))) {
                    throw new \RuntimeException('Cannot persist SQLite migration ownership.');
                }
                $count = $step($path);
                if (!is_int($count) || $count < 0) {
                    throw new \UnexpectedValueException('Expected a nonnegative migration count.');
                }
                $counts[$owner] = $count;
            }
            return $counts;
        } finally {
            foreach ($locks as $lock) {
                fclose($lock);
            }
        }
    }
}
