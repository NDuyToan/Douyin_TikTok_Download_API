"""Exercise the release functions only in a disposable GitHub-hosted project."""

import importlib.util
import os
import sys
from pathlib import Path

if os.getenv("CI_RUNNER_KIND") != "github-hosted" or os.getenv("GITHUB_ACTIONS") != "true":
    sys.exit("GitHub-hosted fixture required")
os.umask(0o077)
spec = importlib.util.spec_from_file_location("release", Path(__file__).with_name("vps-release.py"))
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
release.ROOT = Path(os.environ["RUNNER_TEMP"])
release.MEDIA = release.ROOT / "downloads"
release.BACKUPS = release.ROOT / "release-backups"
release.BACKUPS.mkdir(exist_ok=True)
release.BASE[3] = f"dtk-ci-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
if sys.argv[1] == "upgrade":
    previous = release.check()
    release.install_image("dtk-research:ci", os.environ["GITHUB_SHA"], previous, release.GIB)
elif sys.argv[1] == "offline":
    (folder,) = release.BACKUPS.iterdir()
    test_spec = importlib.util.spec_from_file_location(
        "offline", Path(__file__).with_name("test-restore.py")
    )
    offline = importlib.util.module_from_spec(test_spec)
    test_spec.loader.exec_module(offline)
    with (folder / "dtk.dump").open("rb") as dump:
        offline.exercise(dump, release.BASE[3], "0017", fixture=True)
elif sys.argv[1] == "update":
    overlay = release.ROOT / "before-update.yml"
    release.overlay(overlay, "dtk-research:before-update")
    release.start(overlay)
    previous = release.check()
    release.install_image(
        "dtk-research:ci", os.environ["GITHUB_SHA"], previous, release.GIB, app_only=True
    )
    if release.check() == previous:
        sys.exit("Application update did not replace the old image")
elif sys.argv[1] == "rollback":
    folder = min(release.BACKUPS.iterdir())
    release.rollback(folder)
else:
    sys.exit("Unknown drill phase")
