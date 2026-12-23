import hashlib
import io

import pytest

from cms.archive import export, restore


def test_backup(tmp_path):
    source = tmp_path / "source"
    dest = tmp_path / "target"
    source.mkdir()
    dest.mkdir()
    data = b"synthetic"
    name = hashlib.sha256(data).hexdigest() + ".webp"
    (source / name).write_bytes(data)
    (source / ".env").write_text("ignored")
    stream = io.BytesIO()
    export(source, stream)
    stream.seek(0)
    restore(dest, stream, 100)
    assert [p.name for p in dest.iterdir()] == [name]
    assert (dest / name).read_bytes() == data
    with pytest.raises(ValueError):
        restore(dest, stream, 100)


def test_unsafe_media_rejected(tmp_path):
    src = tmp_path / "source"
    dest = tmp_path / "dest"
    src.mkdir()
    dest.mkdir()
    (src / ("0" * 64 + ".webp")).write_bytes(b"wrong content")
    stream = io.BytesIO()
    export(src, stream)
    stream.seek(0)
    with pytest.raises(ValueError, match="digest"):
        restore(dest, stream, 100)
    assert not list(dest.iterdir())
