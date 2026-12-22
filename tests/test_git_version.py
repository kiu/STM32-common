"""Test of tools/git_version.py in throw-away git repos.  py -3 tests/test_git_version.py"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "git_version.py")


def rmtree(path):
    def writable(func, p, _):  # git's objects are read-only on Windows
        os.chmod(p, 0o700)
        func(p)

    shutil.rmtree(path, onerror=writable)


def run(*args, cwd, env=None, check=True):
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, check=check)


class GitVersion(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.fw = os.path.join(self.root, "firmware")
        os.makedirs(os.path.join(self.fw, "tools"))
        os.makedirs(os.path.join(self.fw, "Proj", ".settings"))
        shutil.copy(TOOL, os.path.join(self.fw, "tools"))
        self.write("Proj/main.c", "int main;\n")
        self.write("Proj/.settings/language.settings.xml", "a\n")
        with open(os.path.join(self.root, ".gitignore"), "w") as f:
            f.write("build_info.h\n")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        self.header = os.path.join(self.fw, "Proj", "build_info.h")

    def tearDown(self):
        rmtree(self.root)

    def write(self, path, text):
        with open(os.path.join(self.fw, path), "w") as f:
            f.write(text)

    def git(self, *args):
        return run("git", *args, cwd=self.root).stdout.strip()

    def tool(self, release=False, check=True):
        env = dict(os.environ)
        env.pop("STM32COMMON_RELEASE", None)
        if release:
            env["STM32COMMON_RELEASE"] = "1"
        return run(sys.executable, os.path.join(self.fw, "tools", "git_version.py"), self.header,
                   cwd=os.path.join(self.fw, "Proj"), env=env, check=check)

    def info(self):
        with open(self.header) as f:
            text = f.read()
        name = re.search(r'BUILD_FW_NAME "(fw-\d{8}-\d{4})"', text).group(1)
        rev = re.search(r'BUILD_GIT_REV "([^"]*)"', text).group(1)
        release = re.search(r"BUILD_RELEASE (\d)", text).group(1)
        return name, rev, release

    def test_clean(self):
        self.tool()
        _, rev, release = self.info()
        self.assertEqual(rev, self.git("rev-parse", "--short=7", "HEAD"))
        self.assertEqual(release, "0")

    def test_dirty(self):
        self.write("Proj/main.c", "int main2;\n")
        self.tool()
        self.assertTrue(self.info()[1].endswith("-dirty"))

    def test_untracked_is_dirty(self):
        self.write("Proj/new.c", "\n")
        self.tool()
        self.assertTrue(self.info()[1].endswith("-dirty"))

    def test_language_settings_ignored(self):
        self.write("Proj/.settings/language.settings.xml", "b\n")
        self.tool()
        self.assertFalse(self.info()[1].endswith("-dirty"))

    def test_outside_firmware_ignored(self):
        with open(os.path.join(self.root, "board.kicad_sch"), "w") as f:
            f.write("x\n")
        self.tool()
        self.assertFalse(self.info()[1].endswith("-dirty"))

    def test_release(self):
        self.tool(release=True)
        self.assertEqual(self.info()[2], "1")

    def test_release_dirty_fails(self):
        self.write("Proj/main.c", "int main2;\n")
        r = self.tool(release=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("clean", r.stderr)

    def test_unchanged_not_rewritten(self):
        self.tool()
        before = os.stat(self.header).st_mtime_ns
        r = self.tool()
        if "unchanged" in r.stdout:  # same minute: file must not be touched
            self.assertEqual(os.stat(self.header).st_mtime_ns, before)

    def test_nogit(self):
        rmtree(os.path.join(self.root, ".git"))
        self.tool()
        self.assertEqual(self.info()[1], "nogit")
        r = self.tool(release=True, check=False)
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)
