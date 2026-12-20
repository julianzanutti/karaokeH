"""Pruebas de la versión instalada: qué PyTorch toca, qué versión es más nueva y que no se ejecute nada que no coincida."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from karaoke import actualizar, preparar  # noqa: E402


def test_pytorch_for_each_gpu():
    card = lambda cap, driver="560.94": {"name": "x", "driver": driver, "cap": cap}  # noqa: E731
    assert preparar.choose(None) == "cpu"
    assert preparar.choose(card(8.6)) == preparar.choose(card(12.0)) == preparar.choose(card(7.5)) == "cu128"
    assert preparar.choose(card(6.1)) == preparar.choose(card(5.2)) == "cu126"
    assert preparar.choose(card(3.5)) == preparar.choose(card(3.5, "391.35")) == "cpu"
    with pytest.raises(preparar.Trouble):
        preparar.choose(card(0.0, "472.12"))  # driver viejo: se explica qué hacer


def fake(monkeypatch, tmp_path, tag="v99.0.0", digest=None, body=b"instalador"):
    monkeypatch.setattr(actualizar, "REPO", "a/b")
    monkeypatch.setattr(actualizar, "installed", lambda: True)
    monkeypatch.setattr(actualizar, "home", lambda: tmp_path)
    digest = digest if digest is not None else "sha256:" + hashlib.sha256(body).hexdigest()
    rel = {"tag_name": tag, "body": "cambios", "assets": [
        {"name": "KaraokeH-Instalador" + actualizar.KIND, "browser_download_url": "https://x/i" + actualizar.KIND, "size": len(body), "digest": digest}]}

    def answer(req):
        return httpx.Response(200, content=body) if req.url.path.endswith(actualizar.KIND) else httpx.Response(200, json=rel)

    client = httpx.Client(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(httpx, "get", lambda u, **k: client.get(u))
    monkeypatch.setattr(httpx, "stream", lambda m, u, **k: client.stream(m, u))


def test_finds_and_downloads_a_newer_version(monkeypatch, tmp_path):
    fake(monkeypatch, tmp_path)
    new = actualizar.latest()
    assert new["version"] == "99.0.0"
    assert actualizar.download(new, lambda p: None).read_bytes() == b"instalador"


def test_same_or_older_version_is_ignored(monkeypatch, tmp_path):
    for tag in ("v" + actualizar.__version__, "v1.9.9"):
        fake(monkeypatch, tmp_path, tag)
        assert actualizar.latest() is None
    assert actualizar.number("3.10.0") > actualizar.number("3.9.9")


@pytest.mark.parametrize("digest", ["sha256:" + "0" * 64, ""])
def test_wrong_fingerprint_is_never_run(monkeypatch, tmp_path, digest):
    fake(monkeypatch, tmp_path, digest=digest)
    with pytest.raises(RuntimeError):
        actualizar.download(actualizar.latest(), lambda p: None)
    assert not list(tmp_path.rglob("*" + actualizar.KIND))
