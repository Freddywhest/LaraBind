"""Run the package guide using a disposable plain project."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
extension = root / 'target/interop/larabind.so'
cli = ['python3', root / 'tools/bindings/larabind.py']
with tempfile.TemporaryDirectory(dir=root / 'target', prefix='guide ') as tmp:
    app = Path(tmp) / 'demo'
    subprocess.run(cli + ['init', app, '--rust', 'plain', '--go', 'plain',
                          '--extension', extension, '--yes'], check=True)
    subprocess.run(cli + ['discover', app / 'project.json', '--strict'], check=True,
                   stdout=subprocess.DEVNULL)
    for name, option in [('extension', f'extension={extension}'), ('ffi', 'ffi.enable=1')]:
        output = subprocess.check_output(['php', '-d', option, root / 'examples/echo.php', name, app])
        if output != b'Hello LaraBind\n':
            raise RuntimeError(f'{name} example output mismatch')
        print(name, 'guide passed')

    # Exercise the exact first-call page with a supplied bundle and no tools on PATH.
    import json
    import os
    import shutil

    php = shutil.which('php')
    guide = (root / 'website/docs/first-call.md').read_text()
    script = Path(tmp) / 'hello.php'
    script.write_text(guide.split('```php\n', 1)[1].split('```', 1)[0])
    (Path(tmp) / 'vendor').symlink_to(root / 'tests/laravel/vendor', target_is_directory=True)
    pointer = json.loads((app / 'build/current.json').read_text())
    env = os.environ | {'PATH': '', 'LARABIND_BUNDLE': str(app / 'build' / pointer['build']),
                        'LARABIND_BUNDLE_SHA256': pointer['bundle_sha256']}
    cmd = [php, '-d', f'extension={extension}', script]
    if subprocess.check_output(cmd, env=env) != b'Hello LaraBind\n':
        raise RuntimeError('first call mismatch')
    invalid = subprocess.run(cmd, env=env | {'LARABIND_BUNDLE_SHA256': '0' * 64}, capture_output=True)
    if not invalid.returncode or b'Hello LaraBind' in invalid.stdout:
        raise RuntimeError('untrusted pin accepted')
    print('Docusaurus first call and incorrect pin rejection passed')
