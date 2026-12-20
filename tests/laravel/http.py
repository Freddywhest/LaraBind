import hashlib
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = Path(__file__).with_name("feature.php").resolve()
extension = ["-d", f"extension={ROOT}/target/interop/larabind.so"]
for flags in (extension, ["-d", "ffi.enable=1"]):
    cli = subprocess.run(["php", *flags, SCRIPT], capture_output=True, check=True)
    if cli.stdout.strip() != b"Laravel feature passed":
        raise RuntimeError(cli.stdout + cli.stderr)
    payload = bytes(range(256)) * 1025 + b"end"
    body = (b'--larabind\r\nContent-Disposition: form-data; name="file"; filename="file.bin"\r\n'
            b'Content-Type: application/octet-stream\r\n\r\n' + payload + b'\r\n--larabind--\r\n')
    env = os.environ | {
        "REQUEST_METHOD": "POST", "REDIRECT_STATUS": "200", "SCRIPT_FILENAME": str(SCRIPT),
        "SCRIPT_NAME": "/index.php", "REQUEST_URI": "/upload", "SERVER_PROTOCOL": "HTTP/1.1",
        "HTTP_X_FIXTURE_USER": "7", "HTTP_HOST": "localhost", "CONTENT_LENGTH": str(len(body)),
        "CONTENT_TYPE": "multipart/form-data; boundary=larabind",
    }
    response = subprocess.run(["php-cgi", *flags], env=env, input=body, capture_output=True, check=True)
    headers, _, result = response.stdout.partition(b"\r\n\r\n")
    if b"application/octet-stream" not in headers or hashlib.sha256(payload).digest() != hashlib.sha256(result).digest():
        raise RuntimeError((headers[:300], response.stderr[:300], result[:150]))
    print(flags[-1], len(result), hashlib.sha256(result).hexdigest())
