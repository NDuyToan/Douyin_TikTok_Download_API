from dtk.services.media_export import asset, safe


def test_export_rejects_traversal_missing_corrupt_or_unfinished(tmp_path):
    root = tmp_path / "media"
    root.mkdir()
    (root / "video.mp4").write_bytes(b"ok")
    entry = {"name": "video.mp4", "bytes": 2, "state": "done"}
    assert asset(root, ".", entry).size == 2
    for change in [
        {"bytes": 1},
        {"state": "running"},
        {"name": "../video.mp4"},
        {"name": "missing.mp4"},
    ]:
        assert asset(root, ".", {**entry, **change}) is None
    (tmp_path / "video.mp4").write_bytes(b"ok")
    assert asset(root, "..", entry) is None
    (root / "link.mp4").symlink_to(tmp_path / "video.mp4")
    assert asset(root, ".", {**entry, "name": "link.mp4"}) is None


def test_names_preserve_unicode_and_exclude_path_components():
    assert safe("../..//Test: \u5c0f\u5b8b?") == "Test_ \u5c0f\u5b8b"
    assert len(safe("a\u5c0f" * 100).encode()) <= 100
    assert safe("\n.../\\") == ""
