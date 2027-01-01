"""Check gates fail closed on a fatal expansion error under Bash 3.2.

Bash 3.2 (the macOS /bin/bash, and /bin/sh, which is the same bash in sh mode)
runs an EXIT trap with $? = 0 after a fatal expansion error such as an unbound
variable under `set -u` or a bad substitution, so a gate whose EXIT trap only
cleans up would exit 0 and pass. Each gate's EXIT trap therefore exits 1 itself
unless the gate set gate_done=1 on an intended success.

This test copies every gate that installs an EXIT trap, injects one fatal line
right after that trap, runs the copy under /bin/bash 3.2 (and /bin/sh 3.2 for
the #!/bin/sh gates) and requires a non-zero exit that names the injected
variable, with every temp path the gate created removed and nothing left
behind in TMPDIR. The shipped gates are never edited. Where /bin/bash is not
3.2 the test skips: Bash 4+ already exits 1.
"""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

CHECKS = pathlib.Path(__file__).resolve().parents[1] / "assets" / "scripts" / "checks"

EXIT_TRAP = re.compile(r"^\s*trap .*\bEXIT\b")

EXIT_TRAP_GATES = {
    "build-artifact-valid.sh",
    "design-review-approved.sh",
    "gap-analysis-approved.sh",
    "implementation-review-approved.sh",
}

INJECTIONS = {
    "unbound": ("GC_FORCED_UNBOUND_FOR_TEST", ': "${GC_FORCED_UNBOUND_FOR_TEST}"'),
    "bad-substitution": ("GC_FORCED_LOWER_FOR_TEST", ': "${GC_FORCED_LOWER_FOR_TEST,,}"'),
}

STUBS = {
    "gc": "#!/bin/sh\necho 'stub gc: no call is expected before the injected line' >&2\nexit 1\n",
    "git": "#!/bin/sh\necho 'stub git: no call is expected before the injected line' >&2\nexit 1\n",
    "jq": "#!/bin/sh\ncat >/dev/null\necho '[]'\n",
}

# Darwin's /usr/bin/mktemp ignores TMPDIR when called without a template, so a
# bare `mktemp` would create state outside the directory the test inspects.
# This stub sends template-less calls into TMPDIR and logs each created path.
MKTEMP_STUB = """#!/bin/sh
real=/usr/bin/mktemp
[ -x "$real" ] || real=/bin/mktemp
dir_flag=
template=
for arg in "$@"; do
    case "$arg" in
        -d) dir_flag=-d ;;
        *) template="$arg" ;;
    esac
done
[ -n "$template" ] || template="$TMPDIR/tmp.XXXXXX"
created="$("$real" $dir_flag "$template")" || exit 1
printf '%s\\n' "$created" >> "$MKTEMP_LOG"
printf '%s\\n' "$created"
"""


def exit_trap_gates() -> set[str]:
    return {
        script.name
        for script in CHECKS.glob("*.sh")
        if any(EXIT_TRAP.match(line) for line in script.read_text(encoding="utf-8").splitlines())
    }


def shell_version(shell: str) -> str:
    try:
        result = subprocess.run([shell, "--version"], capture_output=True, text=True, check=False)
    except OSError as error:
        return f"{shell} cannot run: {error}"
    lines = (result.stdout or result.stderr).splitlines()
    return lines[0] if lines else f"{shell} --version printed nothing"


def is_bash32(version: str) -> bool:
    return version.startswith("GNU bash") and " version 3.2" in version


def inject(source: str, line: str) -> str:
    lines = source.splitlines(keepends=True)
    for index, text in enumerate(lines):
        if EXIT_TRAP.match(text):
            end = index + 1
            while end < len(lines) and lines[end].lstrip().startswith("trap "):
                end += 1
            lines.insert(end, line + "\n")
            return "".join(lines)
    raise AssertionError("no EXIT trap line to inject after")


class GateBash32FailClosedTest(unittest.TestCase):
    def test_exit_trap_gate_list_is_current(self) -> None:
        self.assertEqual(exit_trap_gates(), EXIT_TRAP_GATES)

    def test_gates_fail_closed_on_fatal_expansion_under_bash32(self) -> None:
        bash_version = shell_version("/bin/bash")
        if not is_bash32(bash_version):
            self.skipTest(f"/bin/bash is not Bash 3.2 ({bash_version}); the fail-open needs Bash 3.2, e.g. the macOS system bash")
        sh_is_bash32 = is_bash32(shell_version("/bin/sh"))

        for gate in sorted(EXIT_TRAP_GATES):
            source = (CHECKS / gate).read_text(encoding="utf-8")
            shells = ["/bin/bash"]
            if source.startswith("#!/bin/sh") and sh_is_bash32:
                shells.append("/bin/sh")
            for variant, (name, line) in INJECTIONS.items():
                for shell in shells:
                    with self.subTest(gate=gate, variant=variant, shell=shell):
                        rc, stderr, leftovers, created = self.run_injected(gate, inject(source, line), shell)
                        self.assertNotEqual(rc, 0, f"{gate} exited 0 under {shell}; stderr: {stderr}")
                        self.assertIn(name, stderr, f"{gate} failed before the injected line under {shell}")
                        self.assertTrue(created, f"{gate} created no temp path under {shell}; the cleanup assertion would be vacuous")
                        self.assertEqual(leftovers, [], f"{gate} left temp state behind under {shell}")

    def test_an_unintended_zero_exit_fails_closed_under_any_bash(self) -> None:
        # What Bash 3.2 does after a fatal expansion error, reproduced on any
        # bash: the EXIT trap runs with status 0 before the gate decided.
        shell = shutil.which("bash")
        if shell is None:
            self.skipTest("no bash on PATH")
        for gate in sorted(EXIT_TRAP_GATES):
            source = (CHECKS / gate).read_text(encoding="utf-8")
            with self.subTest(gate=gate):
                rc, stderr, leftovers, created = self.run_injected(gate, inject(source, "exit 0"), shell)
                self.assertEqual(rc, 1, f"{gate} passed on an exit 0 it never meant; stderr: {stderr}")
                self.assertTrue(created, f"{gate} created no temp path; the cleanup assertion would be vacuous")
                self.assertEqual(leftovers, [], f"{gate} left temp state behind")

    def test_a_terminated_gate_still_dies_of_the_signal(self) -> None:
        # The EXIT trap must not absorb TERM or HUP: the gate dies of the
        # signal (the trap runs first and removes its capture file) and never
        # reports a verdict of its own.
        shell = shutil.which("bash")
        if shell is None:
            self.skipTest("no bash on PATH")
        spin = ': > "$GATE_READY"; while :; do :; done'
        for gate in sorted(EXIT_TRAP_GATES):
            source = (CHECKS / gate).read_text(encoding="utf-8")
            for sig in (signal.SIGTERM, signal.SIGHUP):
                with self.subTest(gate=gate, signal=sig.name):
                    rc, _, leftovers, created = self.run_injected(gate, inject(source, spin), shell, send=sig)
                    self.assertEqual(rc, -sig, f"{gate} did not die of {sig.name}")
                    self.assertTrue(created, f"{gate} created no temp path; the cleanup assertion would be vacuous")
                    self.assertEqual(leftovers, [], f"{gate} left temp state behind")

    def run_injected(
        self, gate: str, body: str, shell: str, send: signal.Signals | None = None
    ) -> tuple[int, str, list[str], list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            work = pathlib.Path(tmp)
            checks = work / "pack" / "assets" / "scripts" / "checks"
            checks.mkdir(parents=True)
            script = checks / gate
            script.write_text(body, encoding="utf-8")
            script.chmod(0o755)
            stubs = work / "bin"
            stubs.mkdir()
            for tool, text in STUBS.items():
                (stubs / tool).write_text(text, encoding="utf-8")
                (stubs / tool).chmod(0o755)
            (stubs / "mktemp").write_text(MKTEMP_STUB, encoding="utf-8")
            (stubs / "mktemp").chmod(0o755)
            os.symlink(sys.executable, stubs / "python3")
            mktemp_log = work / "mktemp.log"
            mktemp_log.write_text("", encoding="utf-8")
            gate_tmp = work / "tmpdir"
            gate_tmp.mkdir()
            env = {
                "PATH": os.pathsep.join([str(stubs), "/usr/bin", "/bin"]),
                "HOME": str(work),
                "TMPDIR": str(gate_tmp),
                "GC_BEAD_ID": "gate-bash32-step",
                "MKTEMP_LOG": str(mktemp_log),
            }
            if send is None:
                result = subprocess.run(
                    [shell, str(script)], env=env, cwd=str(work),
                    capture_output=True, text=True, check=False, timeout=60,
                )
                returncode, stderr = result.returncode, result.stderr
            else:
                ready = work / "ready"
                env["GATE_READY"] = str(ready)
                proc = subprocess.Popen(
                    [shell, str(script)], env=env, cwd=str(work),
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                deadline = time.monotonic() + 30
                while not ready.exists() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.01)
                proc.send_signal(send)
                try:
                    returncode = proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    self.fail(f"{gate} absorbed {send.name} and ran on")
                stderr = ""
            created = mktemp_log.read_text(encoding="utf-8").splitlines()
            leftovers = sorted(p.name for p in gate_tmp.iterdir()) + [c for c in created if os.path.lexists(c)]
            return returncode, stderr, leftovers, created


if __name__ == "__main__":
    unittest.main()
