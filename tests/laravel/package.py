"""Install the tracked Composer source archive in a disposable, empty application."""
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import zipfile

root = Path(__file__).resolve().parents[2]
fixture = root / "tests/laravel"
with tempfile.TemporaryDirectory() as directory:
    staging = Path(directory)
    archive = staging / "larabind.zip"
    subprocess.run(["git", "archive", "--format=zip", "-o", archive, "HEAD", "composer.json", "LICENSE",
                    "integrations", "adapters", "php-ffi", "php-extension", "tools", "include",
                    "core", "Cargo.toml", "Cargo.lock", "tests/interop/rust"], cwd=root, check=True)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(staging)
    project = staging / "tests/laravel"
    project.mkdir(parents=True)
    for name in ("composer.json", "composer.lock"):
        shutil.copyfile(fixture / name, project / name)
    subprocess.run(["composer", "install", "--no-scripts", "--no-plugins", "--no-interaction",
                    "--no-progress", "--quiet"], cwd=project, check=True)
    script = r"""
    require 'vendor/autoload.php';
    foreach ([LaraBind\Laravel\LaraBindServiceProvider::class, LaraBind\Laravel\SetupCommand::class,
              LaraBind\Laravel\NativeTask::class, LaraBind\Laravel\Transfer::class,
              LaraBind\Laravel\EloquentGateway::class, LaraBind\Runtime::class, LaraBind\Bundle::class] as $name) {
        if (!class_exists($name)) throw new RuntimeException($name);
    }
    $runtime = LaraBind\Bundle::open(new LaraBind\ExtensionBackend(), $argv[1], basename($argv[1]));
    try {
        $value = $runtime->scope(fn ($id) => (new LaraBind\Generated\Bindings($runtime, $id))->rust_app_normalize(" hello "));
        if ($value !== 'HELLO') throw new RuntimeException('unexpected result');
    } finally {
        $runtime->close();
    }
    """
    builds = root / "target/laravel/application"
    current = json.loads((builds / "current.json").read_text())["build"]
    subprocess.run(["php", "-d", f"extension={root}/target/interop/larabind.so", "-r", script,
                    builds / current], cwd=project, check=True)
    print("Local Composer archive and generated call passed")
