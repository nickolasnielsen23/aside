import io
import subprocess

import pytest
from PIL import Image

from aside import screen


def fake_run_factory(size):
    def fake_run(cmd, **kw):
        Image.new("RGB", size, (200, 30, 30)).save(cmd[-1], "JPEG")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    return fake_run


def test_downscale_4k(monkeypatch):
    monkeypatch.setattr(screen.subprocess, "run", fake_run_factory((3840, 2160)))
    data = screen.capture(1)
    img = Image.open(io.BytesIO(data))
    assert img.format == "JPEG"
    assert max(img.size) <= 2576
    assert max(img.size) == 2576
    assert abs(img.size[0] / img.size[1] - 3840 / 2160) < 0.01


def test_small_image_not_upscaled(monkeypatch):
    monkeypatch.setattr(screen.subprocess, "run", fake_run_factory((1440, 900)))
    img = Image.open(io.BytesIO(screen.capture(2)))
    assert img.size == (1440, 900)


def test_passes_display_and_cleans_tempfile(monkeypatch):
    seen = {}
    def run(cmd, **kw):
        seen["cmd"] = cmd
        return fake_run_factory((100, 100))(cmd, **kw)
    monkeypatch.setattr(screen.subprocess, "run", run)
    screen.capture(2)
    assert seen["cmd"][seen["cmd"].index("-D") + 1] == "2"
    import os
    assert not os.path.exists(seen["cmd"][-1])


def test_failure_raises(monkeypatch):
    monkeypatch.setattr(screen.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "denied"))
    with pytest.raises(screen.ScreenError, match="denied"):
        screen.capture(1)


def test_timeout_raises(monkeypatch):
    def run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 15)
    monkeypatch.setattr(screen.subprocess, "run", run)
    with pytest.raises(screen.ScreenError, match="timed out"):
        screen.capture(1)
