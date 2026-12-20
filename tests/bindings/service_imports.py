"""Service names, typed signatures and safe ambiguity rejection."""
from pathlib import Path
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/bindings"))
from services import service_files

image = dict(language="rust", symbol="image::process_image", package="app", alias="rust_app_image_process_image",
             params=["bytes"], result="bytes")
payment = dict(language="go", symbol="Verify", package="example.com/payment", alias="go_example_payment_Verify",
               params=["i64"], result="bool")
files = dict(service_files({"exports": [image, payment]}))
assert "function processImage(string $p0): string" in files["php/Rust/Services/ImageService.php"]
assert "function verify(int $p0): bool" in files["php/Go/Services/PaymentService.php"]
for code in files.values():
    subprocess.run(["php", "-l"], input=code, text=True, check=True)
try:
    list(service_files({"exports": [payment, payment | {"package": "other/payment"}]}))
except ValueError as error:
    assert "Ambiguous" in str(error)
else:
    raise AssertionError("collision accepted")
