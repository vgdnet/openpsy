"""Provision random credentials in a private Compose volume, once."""

import os
import secrets
from pathlib import Path


def provision(root, admin):
    for name in ("session", "db", "admin"):
        path = (admin if name == "admin" else root) / name
        if path.exists():
            if path.stat().st_size != 64:
                raise RuntimeError("Incomplete credentials volume")
            continue
        temp = path.parent / ("." + name)
        temp.write_text(secrets.token_hex(32))
        os.chmod(temp, 0o400 if name == "session" else 0o444)
        temp.replace(path)
    os.chown(root / "session", 10001, 10001)


if __name__ == "__main__":
    provision(Path("/run/cms"), Path("/run/pgadmin"))
