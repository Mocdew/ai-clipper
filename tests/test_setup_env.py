#!/usr/bin/env python3
"""Unit tests for setup_env.py's installer choice (uv or pip), the lock file and the
fallbacks. Nothing is installed: commands are recorded instead of run.

    python3 tests/test_setup_env.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import setup_env  # noqa: E402

UV = "/opt/uv/uv"


class Recorder:
    """Stands in for setup_env.run: records commands, fails the ones `fail` matches."""

    def __init__(self, fail=lambda cmd: False):
        self.cmds, self.fail = [], fail

    def __call__(self, cmd):
        self.cmds.append([str(c) for c in cmd])
        return 1 if self.fail(cmd) else 0

    def joined(self):
        return [" ".join(c) for c in self.cmds]


class Patched(unittest.TestCase):
    def patch(self, obj, name, value):
        old = getattr(obj, name)
        setattr(obj, name, value)
        self.addCleanup(setattr, obj, name, old)


class LockTest(Patched):
    def test_committed_lock_matches_requirements(self):
        self.assertTrue(setup_env.lock_current(),
                        "scripts/requirements.lock is out of date: run  python3 scripts/setup_env.py --lock")

    def test_lock_pins_every_requirement(self):
        lock = setup_env.LOCK.read_text(encoding="utf-8")
        pinned = {line.split("==")[0].strip().lower() for line in lock.splitlines()
                  if "==" in line and not line.startswith("#")}
        for line in setup_env.REQUIREMENTS.read_text(encoding="utf-8").splitlines():
            name = line.split("#")[0].strip()
            for sep in "<>=!~[; ":
                name = name.split(sep)[0]
            if name:
                self.assertIn(name.lower(), pinned)
        self.assertNotIn(str(Path.home()), lock)  # no machine-specific paths

    def test_windows_line_endings_keep_the_lock_current(self):
        with tempfile.TemporaryDirectory() as d:
            req = Path(d) / "requirements.txt"
            text = setup_env.REQUIREMENTS.read_bytes().replace(b"\r\n", b"\n")
            req.write_bytes(text.replace(b"\n", b"\r\n"))  # as git checks it out on Windows
            self.patch(setup_env, "REQUIREMENTS", req)
            self.assertTrue(setup_env.lock_current())

    def test_changed_requirements_make_the_lock_stale(self):
        with tempfile.TemporaryDirectory() as d:
            req = Path(d) / "requirements.txt"
            req.write_text(setup_env.REQUIREMENTS.read_text(encoding="utf-8") + "rich>=13\n", encoding="utf-8")
            self.patch(setup_env, "REQUIREMENTS", req)
            self.assertFalse(setup_env.lock_current())
            self.patch(setup_env, "LOCK", Path(d) / "missing.lock")
            self.assertFalse(setup_env.lock_current())


class InstallerTest(Patched):
    def test_installer_prefix(self):
        self.assertEqual(setup_env.installer("/v/py", UV)[:5], [UV, "pip", "install", "--python", "/v/py"])
        self.assertEqual(setup_env.installer("/v/py", None)[:3], ["/v/py", "-m", "pip"])

    def test_lock_then_newest_yt_dlp(self):
        rec = Recorder()
        self.patch(setup_env, "run", rec)
        self.assertTrue(setup_env.install_requirements("/v/py", UV))
        self.assertEqual(len(rec.cmds), 2)
        self.assertEqual(rec.cmds[0][-2:], ["-r", str(setup_env.LOCK)])
        self.assertEqual(rec.cmds[1][-2:], ["--upgrade", "yt-dlp"])
        self.assertTrue(all(c[0] == UV for c in rec.cmds))

    def test_lock_failure_falls_back_to_requirements(self):
        rec = Recorder(fail=lambda cmd: str(setup_env.LOCK) in cmd)
        self.patch(setup_env, "run", rec)
        self.assertTrue(setup_env.install_requirements("/v/py", None))
        self.assertEqual(rec.cmds[1][-3:], ["--upgrade", "-r", str(setup_env.REQUIREMENTS)])
        self.assertEqual(rec.cmds[2][-1], "yt-dlp")

    def test_stale_lock_is_skipped(self):
        rec = Recorder()
        self.patch(setup_env, "run", rec)
        self.patch(setup_env, "lock_current", lambda: False)
        self.assertTrue(setup_env.install_requirements("/v/py", UV))
        self.assertNotIn(str(setup_env.LOCK), " ".join(rec.joined()))
        self.assertIn(str(setup_env.REQUIREMENTS), rec.cmds[0])

    def test_total_failure(self):
        self.patch(setup_env, "run", Recorder(fail=lambda cmd: True))
        self.assertFalse(setup_env.install_requirements("/v/py", UV))


class UvDiscoveryTest(Patched):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.env = {k: os.environ.get(k) for k in ("AI_CLIPPER_HOME", "AI_CLIPPER_NO_UV", "PATH")}
        self.addCleanup(self.restore_env)
        os.environ["AI_CLIPPER_HOME"] = str(Path(self._tmp.name) / "data folder")
        os.environ.pop("AI_CLIPPER_NO_UV", None)
        os.environ["PATH"] = str(Path(self._tmp.name) / "empty")

    def restore_env(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_data_folder_copy_and_opt_out(self):
        self.assertIsNone(setup_env.uv_bin())
        exe = setup_env.uv_home() / ("uv.exe" if os.name == "nt" else "uv")
        exe.parent.mkdir(parents=True)
        exe.write_text("", encoding="utf-8")
        self.assertEqual(setup_env.uv_bin(), str(exe))
        os.environ["AI_CLIPPER_NO_UV"] = "1"
        self.assertIsNone(setup_env.uv_bin())

    def test_create_venv_uses_uv_then_falls_back(self):
        self.patch(setup_env, "python_exe", lambda py: "/usr/bin/python3.12")
        rec = Recorder()
        self.patch(setup_env, "run", rec)
        self.assertTrue(setup_env.create_venv(["python3.12"], UV))
        self.assertEqual(rec.cmds[0][:3], [UV, "venv", "--seed"])
        rec = Recorder(fail=lambda cmd: cmd[0] == UV)
        self.patch(setup_env, "run", rec)
        self.assertTrue(setup_env.create_venv(["python3.12"], UV))
        self.assertEqual(rec.cmds[1], ["python3.12", "-m", "venv", str(setup_env.venv_dir())])

    def test_setup_falls_back_to_pip_when_uv_fails(self):
        vpy = setup_env.venv_python()
        vpy.parent.mkdir(parents=True)
        vpy.write_text("", encoding="utf-8")  # an existing venv: upgraded in place, never recreated
        rec = Recorder(fail=lambda cmd: cmd[0] == UV)
        self.patch(setup_env, "run", rec)
        self.patch(setup_env, "find_python", lambda: ["python3.12"])
        self.patch(setup_env, "uv_bin", lambda: UV)
        self.patch(setup_env, "apple_silicon", lambda: False)
        self.patch(setup_env, "has_nvidia_gpu", lambda: False)
        self.patch(setup_env, "report", lambda: {"ready": True, "ffmpeg_ok": True, "ffmpeg_libass": True})
        self.patch(setup_env, "print_report", lambda st: None)
        self.assertEqual(setup_env.setup(None), 0)
        cmds = rec.joined()
        self.assertTrue(cmds[0].startswith(UV))
        self.assertFalse(any(c[1:2] == ["venv"] or c[1:3] == ["-m", "venv"] for c in rec.cmds),
                         "existing venv must not be recreated")
        self.assertTrue(any(c.startswith(f"{vpy} -m pip install -q -r {setup_env.LOCK}") for c in cmds), cmds)
        env = json.loads(setup_env.env_file().read_text(encoding="utf-8"))
        self.assertEqual(env["installer"], "pip")

    def test_setup_no_uv_never_touches_uv(self):
        vpy = setup_env.venv_python()
        vpy.parent.mkdir(parents=True)
        vpy.write_text("", encoding="utf-8")
        rec = Recorder()
        self.patch(setup_env, "run", rec)
        self.patch(setup_env, "find_python", lambda: ["python3.12"])
        self.patch(setup_env, "uv_bin", lambda: UV)
        self.patch(setup_env, "install_uv", lambda: self.fail("must not install uv"))
        self.patch(setup_env, "apple_silicon", lambda: True)
        self.patch(setup_env, "has_nvidia_gpu", lambda: False)
        self.patch(setup_env, "report", lambda: {"ready": True, "ffmpeg_ok": True, "ffmpeg_libass": True})
        self.patch(setup_env, "print_report", lambda st: None)
        self.assertEqual(setup_env.setup(None, use_uv=False, get_uv=True), 0)
        self.assertFalse(any(UV in c for c in rec.joined()))
        self.assertTrue(any(setup_env.MLX_WHISPER in c for c in rec.joined()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
