"""Run transaction conformance on private, disposable database clusters."""
import os
from pathlib import Path
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
EXT = HERE.parents[1] / "target/interop/larabind.so"


def exercise(driver, socket):
    for flag in (f"extension={EXT}", "ffi.enable=1"):
        for script, expected in (("database.php", "Eloquent transaction passed"),
                                 ("tasks.php", "Laravel tasks passed")):
            result = subprocess.run(
                ["php", "-d", flag, HERE / script],
                env=os.environ | {"LARABIND_FIXTURE_DRIVER": driver, "LARABIND_FIXTURE_SOCKET": str(socket)},
                text=True, capture_output=True, timeout=60)
            if result.returncode or result.stdout.strip() != expected:
                raise RuntimeError(result.stdout + result.stderr)
            print(driver, flag, result.stdout.strip(), flush=True)


def check(driver):
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="lb-db-") as tmp:
        root = Path(tmp).resolve()
        data = root / "db"
        if driver == "pgsql":
            subprocess.run(["initdb", "-D", data, "-U", "fixture", "-A", "trust", "--no-locale"], check=True)
            socket = root
            server = ["postgres", "-D", data, "-h", "", "-k", root, "-p", "5432"]
            ready = ["pg_isready", "-h", root, "-p", "5432", "-U", "fixture", "-d", "postgres"]
        else:
            subprocess.run(["mariadb-install-db", "--no-defaults", f"--datadir={data}",
                            "--auth-root-authentication-method=normal", "--skip-test-db"], check=True)
            socket = root / "mysql.sock"
            server = ["mariadbd", "--no-defaults", "--skip-networking", f"--datadir={data}",
                      f"--socket={socket}", f"--pid-file={root}/server.pid"]
            ready = ["mariadb", "--no-defaults", "--protocol=socket", f"--socket={socket}", "-uroot",
                     "-e", "CREATE DATABASE larabind_fixture"]
        with subprocess.Popen(server, cwd=root) as process:
            try:
                for _ in range(150):
                    if process.poll() is not None:
                        raise RuntimeError(f"{driver} exited during initialization")
                    if subprocess.run(ready, capture_output=True, timeout=5).returncode == 0:
                        break
                    time.sleep(0.2)
                else:
                    raise TimeoutError(driver)
                exercise(driver, socket)
            finally:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()


if __name__ == "__main__":
    for name in ("pgsql", "mariadb"):
        check(name)
