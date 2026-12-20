from __future__ import annotations

import sys
from pathlib import Path

import pytest

import nexus_v2_clean
from nexus.tools import python_runner


def test_prepare_bundle_with_open_source_cleans_cache_without_creating_digest_directory(
    tmp_path: Path, monkeypatch,
) -> None:
    package_dir = tmp_path / "source" / "nexus"
    package_dir.mkdir(parents=True)
    (package_dir / "module.py").write_text("VALUE = 1\n", encoding="utf-8")
    launcher = package_dir.parent / "nexus_v2_clean.py"
    launcher.write_text("", encoding="utf-8")
    cache_root = tmp_path / "cache" / "nexus-desktop"
    stale = cache_root / "old-digest"
    stale.mkdir(parents=True)
    (stale / "old.txt").write_text("old", encoding="utf-8")
    unrelated = tmp_path / "cache" / "unrelated"
    unrelated.mkdir(parents=True)

    monkeypatch.setattr(nexus_v2_clean, "__file__", str(launcher))
    monkeypatch.setattr(nexus_v2_clean.tempfile, "gettempdir", lambda: str(cache_root.parent))

    current = nexus_v2_clean._prepare_bundle()

    assert current.parent == cache_root
    assert cache_root.is_dir()
    assert not current.exists()
    assert not stale.exists()
    assert unrelated.is_dir()


def test_prepare_bundle_creates_digest_cache_when_source_tree_is_missing(
    tmp_path: Path, monkeypatch,
) -> None:
    launcher = tmp_path / "source" / "nexus_v2_clean.py"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("", encoding="utf-8")
    cache_root = tmp_path / "cache" / "nexus-desktop"
    stale = cache_root / "stale-cache"
    stale.mkdir(parents=True)
    monkeypatch.setattr(nexus_v2_clean, "__file__", str(launcher))
    monkeypatch.setattr(nexus_v2_clean.tempfile, "gettempdir", lambda: str(cache_root.parent))

    current = nexus_v2_clean._prepare_bundle()

    assert current.is_dir()
    assert not stale.exists()


def test_bundle_digest_changes_when_source_changes(tmp_path: Path) -> None:
    package_dir = tmp_path / "nexus"
    package_dir.mkdir()
    source = package_dir / "agent.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    first = nexus_v2_clean._bundle_digest(package_dir)
    source.write_text("VALUE = 2\n", encoding="utf-8")

    assert nexus_v2_clean._bundle_digest(package_dir) != first


def test_launcher_dispatches_python_worker_without_preparing_application_bundle(
    monkeypatch, tmp_path: Path,
) -> None:
    script = tmp_path / "snippet.py"
    script.write_text("print('child')", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["NexusDesktop.exe", "--nexus-python-worker", str(script)])
    monkeypatch.setattr(nexus_v2_clean, "_prepare_bundle", lambda: pytest.fail("UI paketi hazırlanmamalı"))
    monkeypatch.setattr(python_runner, "run_python_script", lambda path: 17)

    assert nexus_v2_clean.main() == 17
