<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

use Illuminate\Console\Command;
use Symfony\Component\Process\Process;

final class SetupCommand extends Command
{
    protected $signature = 'larabind:setup {settings? : Optional trusted release descriptor or explicit legacy setup.json}
        {--rust= : plain, official or off}
        {--go= : plain, official or off}
        {--ini=* : Target PHP ini file, repeat for additional SAPIs}';
    protected $aliases = ['polybind:setup'];
    protected $description = 'Install verified precompiled modules and configure Laravel and PHP';

    public function handle(): int
    {
        $requested = $this->argument('settings');
        $select = $this->option('rust') !== null || $this->option('go') !== null;
        if ($requested !== null && $select) {
            $this->error('Choose a packaged profile or an explicit settings file.');
            return self::FAILURE;
        }
        $default = base_path('larabind-release.json');
        if ($requested === null && ($select || !is_file($default))) {
            return $this->wizard();
        }
        $settings = realpath($requested ?? $default);
        if (!$settings || !is_file($settings)) {
            $this->error('Provide an existing setup settings file.');
            return self::FAILURE;
        }
        $tools = dirname(__DIR__, 2).'/tools/bindings';
        $data = json_decode(file_get_contents($settings), true);
        if (is_array($data) && isset($data['sdk'], $data['bundle'])) {
            return $this->installRelease($settings, $tools);
        }
        if (basename($settings) === 'larabind-release.json' || $this->option('ini')) {
            $this->error('Expected a signed release descriptor.');
            return self::FAILURE;
        }
        $tool = $tools.'/larabind.py';
        $process = new Process(['python3', $tool, 'setup', $settings], base_path(), ['PHP' => PHP_BINARY]);
        $process->setTimeout(null);
        $process->run();
        if (!$process->isSuccessful()) {
            $this->error('Setup failed. Run the LaraBind setup CLI locally to review compiler diagnostics.');
            return self::FAILURE;
        }
        $this->line(trim($process->getOutput()));
        return self::SUCCESS;
    }

    private function wizard(): int
    {
        $root = config('larabind_distribution.path', dirname(__DIR__, 2).'/releases');
        $profiles = ReleaseCatalog::options($root);
        if (!$profiles) {
            $this->error('No signed LaraBind release for '.ReleaseCatalog::target().'. Install a matching distribution.');
            return self::FAILURE;
        }
        $this->info('Detected '.ReleaseCatalog::target());
        $choices = [];
        foreach (['rust', 'go'] as $index => $language) {
            $value = $this->option($language);
            if ($value !== null) {
                $profiles = array_filter($profiles, static fn ($key) => explode('-', $key)[$index] === $value, ARRAY_FILTER_USE_KEY);
            }
        }
        if (!$profiles) {
            $this->error('Requested language combination is unavailable in this distribution.');
            return self::FAILURE;
        }
        foreach (['rust', 'go'] as $index => $language) {
            $options = array_values(array_unique(array_map(static fn ($key) => explode('-', $key)[$index], array_keys($profiles))));
            if (count($options) > 1 && !$this->input->isInteractive()) {
                $this->error("Specify --$language=plain, official or off for noninteractive setup.");
                return self::FAILURE;
            }
            $value = count($options) === 1 ? $options[0] : $this->choice(ucfirst($language).' integration', $options);
            $choices[] = $value;
            $profiles = array_filter($profiles, static fn ($key) => explode('-', $key)[$index] === $value, ARRAY_FILTER_USE_KEY);
            $this->line(ucfirst($language).' = '.$value);
        }
        $profile = implode('-', $choices);
        return $this->installRelease($profiles[$profile], dirname(__DIR__, 2).'/tools/bindings', $profile);
    }

    private function installRelease(string $settings, string $tools, ?string $profile = null): int
    {
        $files = $this->option('ini') ?: array_filter([php_ini_loaded_file()]);
        if (!$files) {
            $this->error('No active php.ini. Supply --ini=/absolute/path/php.ini.');
            return self::FAILURE;
        }
        $args = ['python3', $tools.'/release_setup.py', $settings, '--config', config_path('larabind.php')];
        if ($profile !== null) {
            array_push($args, '--profile', $profile, '--destination', base_path('.larabind'));
        }
        foreach ($files as $file) {
            if (!str_starts_with($file, '/')) {
                $this->error('Use an absolute path for --ini.');
                return self::FAILURE;
            }
            $args[] = '--ini';
            $args[] = $file;
        }
        $process = new Process($args, base_path(), ['PHP' => PHP_BINARY]);
        $process->setTimeout(300);
        $process->run();
        $this->line(trim($process->getOutput()));
        if (!$process->isSuccessful()) {
            $this->error(trim($process->getErrorOutput()) ?: 'Release installation failed.');
            return self::FAILURE;
        }
        if ($this->laravel->configurationIsCached() && $this->call('config:clear') !== self::SUCCESS) {
            $this->error('Files installed. Configuration cache could not be cleared.');
            return self::FAILURE;
        }
        $this->info('Configured '.implode(', ', $files).'. Restart affected PHP and queue workers.');
        return self::SUCCESS;
    }
}
