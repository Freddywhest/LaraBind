<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

use Illuminate\Console\Command;
use LaraBind\Runtime;
use ReflectionClass;
use ReflectionMethod;
use ReflectionParameter;

final class ServicesCommand extends Command
{
    protected $signature = 'larabind:services {--json : Emit machine-readable service metadata}';
    protected $description = 'List installed native service signatures and generated PHP source locations';

    public function handle(): int
    {
        $root = config('larabind.bundle');
        if (!is_string($root)) {
            $this->error('Run larabind:setup before listing services.');
            return self::FAILURE;
        }
        try {
            return $this->showServices($root);
        } catch (\Throwable) {
            $this->error('Cannot verify the installed LaraBind runtime and service files. Check the release and PHP configuration.');
            return self::FAILURE;
        }
    }

    private function showServices(string $root): int
    {
        $files = ServiceImports::files($root);
        app(Runtime::class);
        ksort($files);
        $rows = [];
        foreach (array_keys($files) as $file) {
            if (!preg_match('~^php/((Rust|Go)/Services/[A-Za-z][A-Za-z0-9]*Service)\.php$~D', $file, $matches)) {
                continue;
            }
            $class = str_replace('/', '\\', $matches[1]);
            $type = new ReflectionClass($class);
            if ($type->getFileName() !== realpath($root.'/'.$file) || $type->getName() !== $class) {
                throw new \RuntimeException('A different class shadows an installed LaraBind service.');
            }
            foreach ($type->getMethods(ReflectionMethod::IS_PUBLIC) as $method) {
                if (!$method->isStatic()) {
                    continue;
                }
                $params = array_map(static fn (ReflectionParameter $p) => $p->getType().' $'.$p->getName(),
                    $method->getParameters());
                $source = $method->getAttributes(\LaraBind\Attributes\Source::class)[0] ?? null;
                $location = $source?->newInstance();
                $rows[] = [
                    'method' => $class.'::'.$method->getName(),
                    'signature' => '('.implode(', ', $params).'): '.$method->getReturnType(),
                    'file' => $file,
                    'line' => $method->getStartLine(),
                    'native' => $location ? $location->file.':'.$location->line : null,
                ];
            }
        }
        if ($this->option('json')) {
            $this->line(json_encode($rows, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES));
        } else {
            $this->table(['Method', 'Signature', 'Bundle file', 'Line', 'Native declaration'], $rows);
        }
        return self::SUCCESS;
    }
}
