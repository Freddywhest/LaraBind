import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest

from generation import CARGO, PHP, ROOT, TARGET, TOOL, command


class Watch(unittest.TestCase):
    def test_watcher_keeps_live_worker_on_failed_build_and_restores_on_failed_start(self):
        self.exercise_pool(1)

    def test_invalid_worker_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "setup.json"
            for count in (True, 0, -1, 33, "2", None):
                config.write_text(json.dumps({"project": "project.json", "output": "out",
                                              "modes": {}, "worker_count": count}))
                result = subprocess.run(["python3", TOOL, "watch", config], text=True,
                                        capture_output=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("worker_count", result.stderr)

    def test_partial_pool_failure_restores_all_workers(self):
        self.exercise_pool(2)

    def exercise_pool(self, count):
        TARGET.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TARGET) as directory:
            root = Path(directory)
            rust = root / "native"
            rust.mkdir()
            manifest = rust / "Cargo.toml"
            manifest.write_text(
                '[package]\nname = "watch-fixture"\nversion = "0.1.0"\nedition = "2024"\n'
                '[lib]\npath = "lib.rs"\ncrate-type = ["cdylib"]\n[workspace]\n[dependencies]\n'
                f'larabind-rust-adapter = {{ path = {json.dumps(str(ROOT / "adapters/rust"))} }}\n'
            )
            source = rust / "lib.rs"
            def write_version(value):
                source.write_text(f'pub fn version() -> i64 {{ {value} }}\n'
                                  'mod generated { include!(env!("LARABIND_RUST_EXPORTS")); }\n')

            write_version(1)
            command([CARGO, "generate-lockfile", "--offline"], cwd=rust)
            project = root / "project.json"
            project.write_text(json.dumps({"rust": [{"crate": "demo", "path": "native/lib.rs"}]}))
            output = root / "out"
            log = output / "watch.log"
            events = output / "events.jsonl"
            pointer = output / "current.json"
            output.mkdir()
            bootstrap = root / "bootstrap.php"
            bootstrap.write_text(
                "<?php\n"
                "$gate = __DIR__ . '/out/hold';\n"
                "if (is_file($gate)) {\n"
                "    touch(__DIR__ . '/out/verifying');\n"
                "    for ($i = 0; $i < 100; ++$i) {\n"
                "        clearstatcache();\n"
                "        if (!is_file($gate)) break;\n"
                "        usleep(50000);\n"
                "    }\n"
                "}\n"
            )
            extension = ROOT / "target/interop/larabind.so"
            setup = root / "setup.json"
            setup.write_text(json.dumps({
                "project": project.name, "output": output.name, "modes": {"rust": "plain"},
                "rust_manifest": "native/Cargo.toml", "extension": str(extension), "php_bootstrap": bootstrap.name,
                "worker_count": count,
                "worker": [PHP, "-d", f"extension={extension}",
                           str(Path(__file__).with_name("watch_worker.php")), str(events)],
            }))

            def wait_for(condition):
                deadline = time.monotonic() + 25
                while time.monotonic() < deadline:
                    if condition():
                        return
                    if process.poll() is not None:
                        break
                    time.sleep(.08)
                self.fail(f"watcher did not reach expected state:\n{log.read_text()}")

            def worker_events():
                return [json.loads(line) for line in events.read_text().splitlines()] if events.exists() else []

            def active_updates():
                return log.read_text().count("larabind watch: active ")

            cli = ["python3", TOOL, "watch", setup]
            with log.open("w") as stream:
                process = subprocess.Popen(cli, stdout=stream, stderr=subprocess.STDOUT)
                try:
                    wait_for(lambda: active_updates() == 1)
                    original = pointer.read_bytes()
                    self.assertEqual([event[:2] for event in worker_events()], [["start", 1]] * count)

                    rival = subprocess.run(["python3", TOOL, "setup", setup], capture_output=True, text=True)
                    self.assertNotEqual(rival.returncode, 0)
                    self.assertIn("another LaraBind build or watcher", rival.stderr)

                    write_version("missing_function()")
                    wait_for(lambda: "rebuild failed" in log.read_text())
                    self.assertEqual(pointer.read_bytes(), original)
                    self.assertEqual([event[:2] for event in worker_events()], [["start", 1]] * count)
                    os.kill(worker_events()[0][2], 0)

                    write_version(2)
                    wait_for(lambda: active_updates() == 2)
                    good = pointer.read_bytes()
                    self.assertNotEqual(good, original)

                    write_version(3)
                    wait_for(lambda: "restart failed" in log.read_text() and len(worker_events()) == 5 * count + 2 * (count - 1))
                    self.assertEqual(pointer.read_bytes(), good)

                    write_version(4)
                    project.write_text(json.dumps({"rust": [{"crate": "demo", "path": "native/lib.rs"}],
                                                   "exclude": ["rust:demo:unlisted"]}))
                    wait_for(lambda: active_updates() == 3)
                    self.assertNotEqual(pointer.read_bytes(), good)

                    gate = output / "hold"
                    gate.touch()
                    write_version(5)
                    wait_for(lambda: (output / "verifying").is_file())
                    stable = pointer.read_bytes()
                    write_version(6)
                    self.assertEqual(pointer.read_bytes(), stable)
                    gate.unlink()
                    wait_for(lambda: active_updates() == 4)
                    self.assertNotEqual(pointer.read_bytes(), stable)
                    if count > 1:
                        latest = pointer.read_bytes()
                        os.kill(worker_events()[-1][2], signal.SIGTERM)
                        wait_for(lambda: "waiting for a source edit" in log.read_text()
                                 and len([e for e in worker_events() if e[:2] == ["stop", 6]]) == count)
                        self.assertEqual(pointer.read_bytes(), latest)
                finally:
                    if process.poll() is None:
                        process.send_signal(signal.SIGTERM)
                    process.wait(timeout=20)
            self.assertEqual(process.returncode, 0, log.read_text())
            trace = worker_events()
            expected = [
                ["start", 1], ["stop", 1], ["start", 2], ["stop", 2], ["start", 2],
                ["stop", 2], ["start", 4], ["stop", 4], ["start", 6], ["stop", 6],
            ]
            for index in range(count):
                events_for_worker = [e[:2] for e in trace if e[3:] == [index, count]]
                partial = [["start", 3], ["stop", 3]] if index < count - 1 else []
                self.assertEqual(events_for_worker, expected[:4] + partial + expected[4:])
            self.assertEqual(len({event[2] for event in trace if event[0] == "start"}), 6 * count - 1)


if __name__ == "__main__":
    unittest.main()
