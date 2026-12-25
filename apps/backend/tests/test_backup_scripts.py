"""PB-2104: the backup scripts, with a stand-in for Docker. qualify-compose.sh runs them against a real database."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
FAKE_DOCKER = """#!/bin/sh
case "$*" in
    *" pg_dump "*) printf 'PGDMP private task title'; exit "${FAKE_DUMP_STATUS:-0}" ;;
    *" pg_restore --list"*) test "$(head -c 5)" = PGDMP ;;
    *) exit 9 ;;
esac
"""
pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("gpg"), reason="Needs a POSIX shell and gpg")


@pytest.fixture
def run(tmp_path):
    tools = tmp_path / "bin"
    tools.mkdir()
    docker = tools / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    key = tmp_path / "key"
    key.write_text("a passphrase for this test only\n")
    environment = {name: value for name, value in os.environ.items() if not name.startswith("BACKUP_")}
    environment |= {"PATH": f"{tools}{os.pathsep}{environment['PATH']}", "BACKUP_DIR": str(tmp_path / "backups")}

    def call(script, **extra):
        return subprocess.run(["sh", str(SCRIPTS / script)], capture_output=True, text=True, timeout=60,
                              env=environment | {name: str(value) for name, value in extra.items()})

    call.key, call.folder = key, tmp_path / "backups"
    return call


def files(run):
    return sorted(path.name for path in run.folder.iterdir()) if run.folder.exists() else []


def test_backup_is_encrypted_verified_and_readable_with_the_key(run, tmp_path):
    result = run("backup.sh", BACKUP_PASSPHRASE_FILE=run.key)
    assert result.returncode == 0, result.stderr
    dump = Path(result.stdout.strip())
    assert dump.name.endswith(".dump.gpg") and files(run) == [dump.name, dump.name + ".sha256"]
    assert b"PGDMP" not in dump.read_bytes() and b"private" not in dump.read_bytes()
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    plain = subprocess.run(["gpg", "--homedir", str(home), "--batch", "--quiet", "--pinentry-mode", "loopback",
                            "--passphrase-file", str(run.key), "--decrypt", str(dump)], capture_output=True, check=True)
    assert plain.stdout == b"PGDMP private task title"


def test_backup_refuses_plaintext_unless_it_is_asked_for(run):
    assert run("backup.sh").returncode == 2
    assert run("backup.sh", BACKUP_PASSPHRASE_FILE=run.key.with_name("missing")).returncode == 2
    assert files(run) == []
    result = run("backup.sh", BACKUP_ALLOW_PLAINTEXT=1)
    assert result.returncode == 0 and result.stdout.strip().endswith(".dump")


@pytest.mark.parametrize("mode", ["encrypted", "plain"])
def test_failed_dump_leaves_no_backup(run, mode):
    extra = {"BACKUP_PASSPHRASE_FILE": run.key} if mode == "encrypted" else {"BACKUP_ALLOW_PLAINTEXT": 1}
    assert run("backup.sh", FAKE_DUMP_STATUS=1, **extra).returncode == 1
    assert files(run) == []


def test_retention_covers_both_kinds_and_leaves_other_files(run):
    run.folder.mkdir()
    for name in ("projectboard-old.dump", "projectboard-old.dump.sha256", "projectboard-old.dump.gpg",
                 "projectboard-old.dump.gpg.sha256", "keep.txt"):
        (run.folder / name).write_text("x")
        os.utime(run.folder / name, (946684800, 946684800))
    assert run("backup-age.sh").returncode == 1
    assert run("backup.sh", BACKUP_PASSPHRASE_FILE=run.key).returncode == 0
    left = files(run)
    assert "keep.txt" in left and not [name for name in left if name.startswith("projectboard-old")]
    assert run("backup-age.sh").returncode == 0
    for name in left:
        if name.endswith(".sha256"):
            (run.folder / name).unlink()
    assert "no checksum" in run("backup-age.sh").stderr
