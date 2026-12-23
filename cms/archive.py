"""Stream only immutable content-addressed image files to or from a tar."""

import hashlib
import os
import re
import sys
import tarfile
from pathlib import Path


def check(name):
    if not re.fullmatch("[a-f0-9]{64}\\.webp", name):
        raise ValueError("Invalid media name")


def export(root, stream):
    with tarfile.open(fileobj=stream, mode="w|") as tar:
        for path in root.glob("*.webp"):
            check(path.name)
            if not path.is_file() or path.is_symlink():
                raise ValueError("Invalid file")
            tar.add(path, arcname=path.name, recursive=False)


def restore(root, stream, quota):
    if any(root.iterdir()):
        raise ValueError("Expected an empty media volume")
    with tarfile.open(fileobj=stream, mode="r|") as tar:
        for item in tar:
            check(item.name)
            quota -= item.size
            if not item.isfile() or quota < 0 or item.size > 64000000:
                raise ValueError("Invalid archive")
            data = tar.extractfile(item).read()
            if hashlib.sha256(data).hexdigest() != item.name[:-5]:
                raise ValueError("Media digest mismatch")
            with (root / item.name).open("xb") as output:
                output.write(data)


if __name__ == "__main__":
    root = Path(os.environ["MEDIA_DIR"])
    if sys.argv[1] == "backup":
        export(root, sys.stdout.buffer)
    elif sys.argv[1] == "restore":
        restore(root, sys.stdin.buffer, int(os.environ["MEDIA_QUOTA_MB"]) * 1000000)
    else:
        raise SystemExit(2)
