import pytest

from app import ramguard
from app.config import MODEL_REVISION, Settings

MOUNTS = """overlay / overlay rw,relatime 0 0
proc /proc proc rw 0 0
tmpfs /tmp tmpfs rw,nosuid,nodev,size=1048576k 0 0
tmpfs /dev/shm tmpfs rw 0 0
/dev/sda1 /data ext4 rw 0 0
"""


# The service only runs on Linux: these tests use plain paths so they also pass on Windows.
SAME = lambda p: p  # noqa: E731


def test_finds_the_mount_that_holds_a_path():
    assert ramguard.mount_type("/tmp", MOUNTS, SAME) == "tmpfs"
    assert ramguard.mount_type("/tmp/spool/x", MOUNTS, SAME) == "tmpfs"
    assert ramguard.mount_type("/dev/shm/a", MOUNTS, SAME) == "tmpfs"
    assert ramguard.mount_type("/srv/app", MOUNTS, SAME) == "overlay"
    assert ramguard.mount_type("/data/x", MOUNTS, SAME) == "ext4"
    assert ramguard.mount_type("/tmpfoo", MOUNTS, SAME) == "overlay"  # not inside /tmp


def test_guard_accepts_ram_and_refuses_disk(tmp_path):
    mounts = tmp_path / "mounts"
    mounts.write_text(MOUNTS)
    ramguard.assert_ram_only("/tmp", str(mounts), SAME)
    for disk in ("/data/uploads", "/srv"):
        with pytest.raises(RuntimeError):
            ramguard.assert_ram_only(disk, str(mounts), SAME)


def test_guard_refuses_when_it_cannot_check(tmp_path):
    with pytest.raises(RuntimeError):
        ramguard.assert_ram_only("/tmp", str(tmp_path / "missing"))


def test_the_service_refuses_to_start_on_a_disk_temp_folder(make_app):
    from fastapi.testclient import TestClient

    with pytest.raises(RuntimeError):
        with TestClient(make_app(require_ram_temp=True)):
            pass


def test_model_revision_matches_the_download_script():
    from pathlib import Path

    script = (Path(__file__).resolve().parent.parent / "scripts" / "download_model.py").read_text()
    assert f'REVISION = "{MODEL_REVISION}"' in script


def test_settings_from_env():
    s = Settings.from_env({"ADMIN_TOKEN_SHA256": "nothex", "VAULT_ADDR": " http://v:8200 ", "ALLOW_DISK_TEMP": ""})
    assert s.admin_token_sha256 == "" and s.vault_addr == "http://v:8200" and s.require_ram_temp is True
    assert Settings.from_env({"ALLOW_DISK_TEMP": "true"}).require_ram_temp is False
