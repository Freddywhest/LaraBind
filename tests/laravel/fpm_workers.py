"""Run the Laravel kernel through real FPM ingress and recycled workers."""
from collections import Counter
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
# The sibling http.py is a test runner, not the standard library package.
if sys.path and Path(sys.path[0]).resolve() == HERE:
    sys.path.pop(0)
from http.cookies import SimpleCookie

sys.path.insert(0, str(HERE.parent / "interop"))
from fpm import request, run


def exercise(path, backend):
    pids = Counter()
    cookies = SimpleCookie()
    visits = 0
    for i in range(120):
        denied = i % 4 == 1
        fresh = i % 4 == 2
        params = {
            "REQUEST_URI": "/greet", "SCRIPT_NAME": "/index.php", "HTTP_HOST": "localhost",
            "HTTP_X_INERTIA": "true", "HTTP_X_FIXTURE_USER": "8" if denied else "7",
            "HTTP_COOKIE": "" if fresh or denied else "; ".join(m.OutputString(attrs=[]) for m in cookies.values()),
        }
        output, errors = request(path, HERE / "feature.php", backend, params=params)
        headers, _, body = output.partition("\r\n\r\n")
        if errors or "Status: 500" in headers or (not denied and not body.startswith("{")):
            raise RuntimeError(f"{backend} kernel failed on request {i}: {errors[:300]} {body[:300]}")
        for line in headers.splitlines():
            key, _, value = line.partition(": ")
            if key.lower() == "x-fixture-pid":
                pids[int(value)] += 1
            if key.lower() == "set-cookie" and not fresh and not denied:
                cookies.load(value)
        if denied:
            if "Status: 403" not in headers or "X-Authorized: yes" in headers:
                raise RuntimeError("denied request inherited access")
            continue
        if not fresh:
            visits += 1
        props = json.loads(body)["props"]
        if (props["visits"] != (1 if fresh else visits) or props["message"] != "Hello LARABIND"
                or "X-Authorized: yes" not in headers):
            raise RuntimeError(f"session or native result mismatch on request {i}")
    # The policy denial check consumes the first request in the preloaded pool.
    expected = [49, 50, 21] if backend == "preloaded" else [50, 50, 20]
    if list(pids.values()) != expected:
        raise RuntimeError(f"unexpected worker distribution {pids}")
    print(f"{backend}: Laravel kernel, guards and session continuity across three FPM generations passed")


if __name__ == "__main__":
    for backend in ("extension", "ffi", "preloaded"):
        run(backend, "preload" if backend == "preloaded" else "true", exercise=exercise)
