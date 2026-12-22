"""Test of stm32common.py with a throw-away STM32-common repo and project.  py -3 tests/test_stm32common.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "stm32common.py")
HEADER = "/* STM32-common %s - change it in STM32-common, not here */\n"


def rmtree(path):
    def writable(func, p, _):  # git's objects are read-only on Windows
        os.chmod(p, 0o700)
        func(p)

    shutil.rmtree(path, onerror=writable)


class Stm32common(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "hw", "done", "STM32-common")
        os.makedirs(os.path.join(self.repo, "log"))
        os.makedirs(os.path.join(self.repo, "tools"))
        shutil.copy(TOOL, self.repo)
        self.put(self.repo, "log/log.c", HEADER % "log.c" + "int a;\n")
        self.put(self.repo, "log/log.h", HEADER % "log.h" + "extern int a;\n")
        self.put(self.repo, "tools/git_version.py",
                 '"""STM32-common git_version.py - change it in STM32-common, not here\n"""\nprint(1)\n')
        self.git("init", "-q")
        self.commit("first")
        self.git("tag", "-a", "20261128-1630", "-m", "r1")
        self.project = os.path.join(self.tmp, "hw", "todo", "proj", "firmware", "Proj")
        os.makedirs(os.path.join(self.project, "Core", "Inc"))
        self.put(self.project, "Core/Inc/stm32common_config.h", "\n")

    def tearDown(self):
        rmtree(self.tmp)

    def put(self, base, path, text):
        os.makedirs(os.path.dirname(os.path.join(base, path)), exist_ok=True)
        with open(os.path.join(base, path), "w", newline="\n") as f:
            f.write(text)

    def get(self, path):
        with open(os.path.join(self.project, path)) as f:
            return f.read()

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", self.repo, *args],
                              capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-qm", msg)

    def tool(self, *args, ok=True):
        r = subprocess.run([sys.executable, os.path.join(self.repo, "stm32common.py"), *args], capture_output=True,
                           text=True)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        else:
            self.assertNotEqual(r.returncode, 0, r.stdout)
        return r.stdout + r.stderr

    def rev(self):
        return self.git("rev-parse", "--short=7", "HEAD")

    def add_all(self):
        self.tool("add", self.project, "log/log.c", "log/log.h", "tools/git_version.py", "--apply")

    def test_add_plan_only(self):
        out = self.tool("add", self.project, "log/log.c")
        self.assertIn("would copy log/log.c", out)
        self.assertFalse(os.path.exists(os.path.join(self.project, "Core/Src/common/log.c")))

    def test_add_stamps_and_places(self):
        self.add_all()
        r = self.rev()
        self.assertEqual(self.get("Core/Src/common/log.c"),
                         "/* STM32-common 20261128-1630 (%s) log.c - https://github.com/kiu/STM32-common - "
                         "change it there, not here */\n"
                         "int a;\n" % r)
        self.assertTrue(os.path.exists(os.path.join(self.project, "Core/Inc/common/log.h")))
        with open(os.path.join(self.project, "..", "tools", "git_version.py")) as f:
            self.assertEqual(f.readline(), '"""STM32-common 20261128-1630 (%s) git_version.py - '
                                           'https://github.com/kiu/STM32-common - change it there, not here\n' % r)
        self.assertIn("ok", self.tool("check", self.project))

    def test_old_header_without_url_restamped(self):
        # copies stamped before the URL existed: still recognized, and update adds the URL
        r = self.rev()
        self.put(self.project, "Core/Src/common/log.c",
                 "/* STM32-common 20261128-1630 (%s) log.c - change it in STM32-common, not here */\nint a;\n" % r)
        self.assertRegex(self.tool("check", self.project), r"log\.c.*ok")
        self.assertIn("would update", self.tool("update", self.project))
        self.tool("update", self.project, "--apply")
        self.assertIn("https://github.com/kiu/STM32-common", self.get("Core/Src/common/log.c"))
        self.assertIn("nothing to do", self.tool("update", self.project))

    def test_modified_locally_with_url(self):
        self.add_all()
        first, rest = self.get("Core/Src/common/log.c").split("\n", 1)
        self.put(self.project, "Core/Src/common/log.c",
                 first.replace("not here", "not here - modified locally") + "\n" + rest + "int x;\n")
        self.assertRegex(self.tool("check", self.project), r"log\.c.*modified locally")

    def test_add_existing_refused(self):
        self.add_all()
        self.tool("add", self.project, "log/log.c", "--apply", ok=False)

    def test_untagged_refused(self):
        self.put(self.repo, "log/log.c", HEADER % "log.c" + "int b;\n")
        self.commit("second")
        out = self.tool("add", self.project, "log/log.c", ok=False)
        self.assertIn("no release tag", out)
        self.assertIn("untagged", self.tool("add", self.project, "log/log.c", "--untagged"))

    def test_check_finds_projects_and_states(self):
        self.add_all()
        self.put(self.repo, "log/log.c", HEADER % "log.c" + "int b;\n")
        self.commit("second")
        self.git("tag", "-a", "20261201-0900", "-m", "r2")
        # local change without note, and one with note
        path = os.path.join(self.project, "Core/Inc/common/log.h")
        self.put(self.project, "Core/Inc/common/log.h", self.get("Core/Inc/common/log.h") + "int c;\n")
        out = self.tool("--root", os.path.join(self.tmp, "hw"), "check")
        self.assertIn("Proj", out)
        self.assertRegex(out, r"log\.c\s+20261128-1630 \(\w+\)\s+outdated")
        self.assertRegex(out, r"log\.h.*changed without note")
        with open(path) as f:
            lines = f.read().split("\n", 1)
        self.put(self.project, "Core/Inc/common/log.h",
                 lines[0].replace("not here", "not here - modified locally") + "\n" + lines[1])
        self.assertRegex(self.tool("check", self.project), r"log\.h.*modified locally")

    def test_update(self):
        self.add_all()
        self.put(self.repo, "log/log.c", HEADER % "log.c" + "int b;\n")
        self.commit("second")
        self.git("tag", "-a", "20261201-0900", "-m", "r2")
        out = self.tool("update", self.project)
        self.assertIn("would update", out)
        self.assertIn("int a;", self.get("Core/Src/common/log.c"))
        self.tool("update", self.project, "--apply")
        self.assertIn("int b;", self.get("Core/Src/common/log.c"))
        self.assertIn("20261201-0900", self.get("Core/Inc/common/log.h"))  # unchanged file re-stamped
        self.assertNotIn("outdated", self.tool("check", self.project))
        self.assertIn("nothing to do", self.tool("update", self.project))

    def test_update_refuses_local_change(self):
        self.add_all()
        self.put(self.project, "Core/Src/common/log.c", self.get("Core/Src/common/log.c") + "int x;\n")
        self.put(self.repo, "log/log.c", HEADER % "log.c" + "int b;\n")
        self.commit("second")
        self.git("tag", "-a", "20261201-0900", "-m", "r2")
        out = self.tool("update", self.project, "--apply", ok=False)
        self.assertIn("report the change", out)
        self.assertIn("int x;", self.get("Core/Src/common/log.c"))

    def test_unknown_commit(self):
        # a copy naming a commit the repo doesn't have
        self.put(self.project, "Core/Src/common/log.c",
                 "/* STM32-common v0.2 (6e9baf4) log.c - change it in STM32-common, not here */\nint a;\n")
        self.assertIn("unknown commit", self.tool("check", self.project))
        self.tool("update", self.project, "--apply")
        self.assertIn("20261128-1630", self.get("Core/Src/common/log.c"))
        self.put(self.project, "Core/Src/common/log.c",
                 "/* STM32-common v0.2 (6e9baf4) log.c - change it in STM32-common, not here */\nint zz;\n")
        self.assertIn("compare by hand", self.tool("update", self.project, ok=False))

    def test_check_finds_any_layout(self):
        other = os.path.join(self.tmp, "elsewhere", "a", "b", "Board")
        os.makedirs(os.path.join(other, "Core", "Inc"))
        self.put(other, "Core/Inc/stm32common_config.h", "\n")
        hidden = os.path.join(self.tmp, "elsewhere", "Drivers", "X")  # skipped folder
        os.makedirs(os.path.join(hidden, "Core", "Inc"))
        self.put(hidden, "Core/Inc/stm32common_config.h", "\n")
        out = self.tool("--root", os.path.join(self.tmp, "elsewhere"), "check")
        self.assertIn(os.path.join("a", "b", "Board"), out)
        self.assertNotIn(os.path.join("Drivers", "X"), out)
        self.assertIn("no STM32-common files", out)

    def test_crlf_copy_counts_as_same(self):
        self.add_all()
        text = self.get("Core/Src/common/log.c")
        with open(os.path.join(self.project, "Core/Src/common/log.c"), "w", newline="\r\n") as f:
            f.write(text)
        self.assertRegex(self.tool("check", self.project), r"log\.c.*ok")


if __name__ == "__main__":
    unittest.main(verbosity=1)
