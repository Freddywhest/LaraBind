"""Exercise the PHP extension through isolated FastCGI request ingress."""

import argparse
import collections
import os
from pathlib import Path
import re
import platform
import socket
import struct
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parents[2]
PHP_FPM = os.environ.get("PHP_FPM", "php-fpm")
HEADER = struct.Struct("!BBHHBB")


def record(kind, data=b""):
    return HEADER.pack(1, kind, 1, len(data), 0, 0) + data


def length(size):
    return bytes([size]) if size < 128 else struct.pack("!I", size | 0x80000000)


def parameter(key, value):
    key, value = key.encode(), value.encode()
    return length(len(key)) + length(len(value)) + key + value


def read_exact(peer, count):
    data = bytearray()
    while len(data) < count:
        chunk = peer.recv(count - len(data))
        if not chunk:
            raise RuntimeError("FastCGI worker closed the request early")
        data.extend(chunk)
    return data


def request(path, script, backend, prior=None, exit_probe=False, disconnect=None, params=None):
    parameters = {
        "GATEWAY_INTERFACE": "CGI/1.1",
        "REQUEST_METHOD": "GET",
        "SCRIPT_FILENAME": str(ROOT / "tests/interop" / script),
        "SERVER_PROTOCOL": "HTTP/1.1",
        "REDIRECT_STATUS": "200",
        "LARABIND_BACKEND": backend,
    }
    parameters.update(params or {})
    if disconnect:
        parameters["LARABIND_READER"] = disconnect
    if layout := os.environ.get("LARABIND_LAYOUT"):
        parameters["LARABIND_LAYOUT"] = layout
    if os.environ.get("LARABIND_SPLIT") == "1":
        parameters["LARABIND_SPLIT"] = "1"
    if prior is not None:
        parameters["LARABIND_PRIOR_PID"], parameters["LARABIND_PRIOR_CONTEXT"] = map(str, prior)
    if exit_probe:
        parameters["LARABIND_EXIT_PROBE"] = "1"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(10)
        peer.connect(str(path))
        peer.sendall(
            record(1, b"\x00\x01" + b"\0" * 6)
            + record(4, b"".join(parameter(*item) for item in parameters.items()))
            + record(4)
            + record(5)
        )
        stdout, stderr = bytearray(), bytearray()
        while True:
            version, kind, identity, size, padding, _ = HEADER.unpack(
                read_exact(peer, HEADER.size)
            )
            if (version, identity) != (1, 1):
                raise RuntimeError("Unexpected FastCGI response header")
            data = read_exact(peer, size + padding)[:size]
            if kind == 6:
                stdout.extend(data)
                if disconnect and len(stdout) >= 4096:
                    if bytes([0xab]) * 1024 not in stdout:
                        raise RuntimeError("expected binary native stream")
                    return
            elif kind == 7:
                stderr.extend(data)
            elif kind == 3:
                if size != 8 or any(data[:5]):
                    raise RuntimeError(f"FastCGI request failed: {data!r}")
                return stdout.decode(errors="replace"), stderr.decode(errors="replace")


def parse_success(stdout, stderr, backend):
    match = re.search(
        rf"{backend}: six directions, same PID (\d+), context (\d+), "
        r"scalar and binary, nested errors and stale scope passed",
        stdout,
    )
    if "Status: 500" in stdout or not match or stderr or "<b>Warning</b>" in stdout:
        raise RuntimeError(f"Extension fixture failed:\n{stdout}\n{stderr}")
    return tuple(map(int, match.groups()))


def run(backend, policy="true", disconnect=False, exercise=None):
    # The Unix socket is exclusively PHP request ingress for the harness.
    # Every LaraBind call being tested stays in its PHP worker.
    with tempfile.TemporaryDirectory(prefix="pb-fpm-", dir="/tmp") as directory:
        sandbox = Path(directory)
        path = sandbox / "worker.sock"
        log = sandbox / "error.log"
        config = sandbox / "fpm.conf"
        config.write_text(
            f"[global]\nerror_log = {log}\ndaemonize = no\n"
            f"[probe]\nlisten = {path}\nlisten.mode = 0600\n"
            "pm = static\npm.max_children = 1\npm.max_requests = 50\n"
            "catch_workers_output = yes\nclear_env = yes\n"
        )
        if disconnect:
            with config.open("a") as stream:
                stream.write(f"php_admin_value[error_log] = {log}\nphp_admin_flag[log_errors] = on\n")
        command = [
            PHP_FPM,
            "-n",
            "-F",
            "-d",
            (f"extension={ROOT / 'target/interop/larabind.so'}"
             if backend == "extension" else f"ffi.enable={policy}"),
            "-d",
            "display_errors=1",
            "-y",
            str(config),
        ]
        if backend == "preloaded":
            lib = ROOT / "target/interop" / ("host.dylib" if platform.system() == "Darwin" else "host.so")
            header = sandbox / "preloaded.h"
            header.write_text('#define FFI_SCOPE "LARABIND_HOST_V1"\n'
                              f'#define FFI_LIB "{lib}"\n' + (lib.parent / "host.ffi.h").read_text())
            command[3:3] = ["-d", f"ffi.preload={header}", "-d", "opcache.enable=1",
                            "-d", f"opcache.preload={ROOT / 'php-ffi/PreloadedHost.php'}"]
        if backend in ("ffi", "preloaded") and (ffi_extension := os.environ.get("LARABIND_FPM_FFI_EXTENSION")):
            command[3:3] = ["-d", f"extension={ffi_extension}"]
        worker = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 10
            while not path.exists():
                if worker.poll() is not None:
                    raise RuntimeError(worker.stderr.read().decode())
                if time.monotonic() >= deadline:
                    raise RuntimeError("Timed out waiting for the isolated FPM listener")
                time.sleep(0.025)
            if policy != "true":
                output, err = request(path, "ffi_disabled.php", backend)
                if "FFI policy denied loading as requested" not in output or err or "<b>Warning</b>" in output:
                    raise RuntimeError(f"policy {policy}: {output} {err}")
                print(f"FPM ffi.enable={policy} denied dynamic loading")
                if backend != "preloaded":
                    return
            if exercise is not None:
                return exercise(path, backend)
            prior = parse_success(*request(path, "check.php", backend), backend)
            first_pid = prior[0]
            pids = collections.Counter([first_pid])
            if disconnect:
                for role, export in (("rust", 200), ("go", 210)):
                    request(path, "disconnect.php", backend, disconnect=role)
                    prior = parse_success(*request(path, "check.php", backend, prior), backend)
                    if prior[0] != first_pid:
                        raise RuntimeError("FPM worker changed after disconnect")
                    marker = f"LaraBind disconnected and released {first_pid} {export}"
                    deadline = time.monotonic() + 2
                    while marker not in log.read_text():
                        if time.monotonic() >= deadline:
                            raise RuntimeError(f"missing cleanup marker {marker}: {log.read_text()[-700:]}")
                        time.sleep(0.025)
                    print(f"{backend} {role} disconnect released reader in surviving worker")
                    pids[prior[0]] += 1
            if backend == "extension":
                # Exit and bailout cross back through PHP, Rust, and Go.
                exited, diagnostic = request(path, "bailout.php", backend, exit_probe=True)
                if "PHP exit preserved" not in exited or "unexpected success" in exited or diagnostic:
                    raise RuntimeError(f"Expected PHP exit:\n{exited}\n{diagnostic}")
                failed, diagnostic = request(path, "bailout.php", backend)
                if "Allowed memory size" not in failed + diagnostic or "unexpected success" in failed:
                    raise RuntimeError(f"Expected a Zend bailout:\n{failed}\n{diagnostic}")
                prior = parse_success(*request(path, "check.php", backend, prior), backend)
                if first_pid != prior[0]:
                    raise RuntimeError("Worker did not survive the guarded PHP bailout")
                pids[prior[0]] += 1
            for _ in range(120 - sum(pids.values())):
                prior = parse_success(*request(path, "check.php", backend, prior), backend)
                pids[prior[0]] += 1
            if len(pids) < 3:
                raise RuntimeError(f"Expected at least three worker generations, saw {pids}")
            shutdown_log = log.read_text()
            if re.search(r"exited on signal|segmentation fault", shutdown_log, re.I):
                raise RuntimeError(shutdown_log)
            print(f"FPM {backend}: {sum(pids.values())} successful requests across {len(pids)} worker generations")
            if backend == "extension":
                print("PHP exit and guarded bailout verified. The originating worker handled the next request.")
        finally:
            if worker.poll() is None:
                worker.terminate()
                try:
                    worker.wait(5)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    worker.wait()
            worker.stderr.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=["extension", "ffi"], default="extension")
    parser.add_argument("--extended", action="store_true")
    args = parser.parse_args()
    if args.extended and args.backend == "ffi":
        for policy in ("false", "preload"):
            run("ffi", policy)
        run("preloaded", "preload", disconnect=True)
    run(args.backend, disconnect=args.extended)
