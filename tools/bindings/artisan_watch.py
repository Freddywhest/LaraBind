"""Run the existing development supervisor with a Laravel queue worker."""
import os
from pathlib import Path
import sys

from larabind import canonical, scan_project, TAGS, validate_backend
from setup import load
from watch import supervise

if __name__ == "__main__":
    settings = Path(sys.argv[1]).resolve(strict=True)
    php = os.environ["PHP"] = sys.argv[2]
    artisan = Path(sys.argv[3]).resolve(strict=True)
    args, roots, worker = load(settings)
    args.command = "watch"
    validate_backend(args)
    if args.release:
        sys.exit("Use a development workspace for watch.")
    if not worker:
        if not args.extension:
            sys.exit("The Laravel development worker requires the PHP extension.")
        flags = [] if sys.argv[4] == "loaded" else ["-d", f"extension={args.extension}"]
        worker = [php, *flags, str(artisan), "larabind:work", "--no-interaction"]
    supervise(settings, args, roots, worker, scan_project, TAGS, canonical)
