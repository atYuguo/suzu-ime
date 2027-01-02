"""Expose useful compiler/test diagnostics in the Actions checks for unsigned jobs."""
from collections import deque
import os
import re
import subprocess
import sys

commands = {
    "windows": ["pwsh", "-NoLogo", "-NoProfile", "-File", "windows/Installer/build_nv_release.ps1"],
    "macos": ["bash", "macos/scripts/build_nv_release.sh"],
}
# Never wrap a signing or publishing step. No signing identity or repository
# write token is passed into either of these jobs.
# Redirected Windows stdout can default to the system code page. NSIS, MSBuild
# and the resource staging scripts include localized output.
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="backslashreplace")
command = commands[sys.argv[1]]
stage = "initialization"
errors = deque(maxlen=10)
tail = deque(maxlen=8)
diagnostic = re.compile(r"\berror\b|error [A-Z]+\d+|failed:|exception:|assertion|fatal:|: failure|"
                        r"unexpected|missing|not found|✘|failed test|test failed|failed \[|"
                        r"LLVM ERROR|<unknown>:0: note:|While emitting IR|unable to allocate|"
                        r"out of memory|no space left|failed \*\*\*|tests failed out of", re.I)
env = dict(os.environ, PYTHONUTF8="1", NO_COLOR="1")
with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                      text=True, encoding="utf-8", errors="replace", env=env) as child:
    for line in child.stdout:
        print(line, end="", flush=True)
        line = re.sub(r"\x1b\[[0-9;]*m", "", line.strip())[:420]
        if line.startswith("NV build step: "):
            stage = line[15:]
            errors.clear()
            tail.clear()
        if line:
            tail.append(line)
            if diagnostic.search(line) and line not in errors:
                errors.append(line)
    code = child.wait()
if code:
    detail = "\n".join(dict.fromkeys(list(errors)[-7:] + list(tail)[-5:]))[:3800]
    detail = detail.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"\n::error title=NV-Hardened build failed::{stage}%0A{detail}", flush=True)
    sys.exit(code)
