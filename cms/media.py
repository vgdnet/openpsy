import fcntl
import hashlib
import os
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import HTTPException, Request
from PIL import Image, ImageOps
from starlette.concurrency import run_in_threadpool


async def upload(request: Request):
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > 6000000:
            raise HTTPException(413)
        buf.extend(chunk)
    return await run_in_threadpool(
        store_image, buf, request.app.state.media, request.app.state.quota
    )


def store_image(buf, root, quota):
    try:
        with Image.open(BytesIO(buf), formats=("JPEG", "PNG", "WEBP")) as im:
            if im.width * im.height > 16000000:
                raise HTTPException(413, "Максимум 16 Мп")
            im = ImageOps.exif_transpose(im)
            im.thumbnail((2000, 2000))
            output = BytesIO()
            im.convert("RGBA").save(output, "WEBP", quality=86)
    except (Image.DecompressionBombError, OSError, ValueError) as exc:
        raise HTTPException(422, "Нужен файл JPEG, PNG или WebP") from exc
    payload = output.getvalue()
    name = hashlib.sha256(payload).hexdigest() + ".webp"
    dest = root / name
    # Serialize quota checks across workers without occupying any DB connection.
    lock = os.open(dest.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not dest.exists():
            if sum(f.stat().st_size for f in dest.parent.glob("*.webp")) + len(payload) > quota:
                raise HTTPException(413, "Лимит медиатеки")
            staging = None
            try:
                with NamedTemporaryFile(dir=dest.parent, prefix=".upload-", delete=False) as out:
                    staging = Path(out.name)
                    out.write(payload)
                    out.flush()
                    os.fchmod(out.fileno(), 0o640)
                    os.fsync(out.fileno())
                os.replace(staging, dest)
                os.fsync(lock)
            finally:
                if staging:
                    staging.unlink(missing_ok=True)
    finally:
        os.close(lock)
    return {"src": "/media/" + name}
