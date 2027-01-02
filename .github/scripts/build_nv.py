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
command = commands[sys.argv[1]]
errors = []
tail = deque(maxlen=8)
diagnostic = re.compile(r"\berror\b|error [A-Z]+\d+|failed:|exception:|assertion|fatal:|: failure|"
                        r"unexpected|missing|not found|✘|failed test|test failed|failed \[", re.I)
env = dict(os.environ, PYTHONUTF8="1")
with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                      text=True, encoding="utf-8", errors="replace", env=env) as child:
    for line in child.stdout:
        print(line, end="", flush=True)
        line = line.strip()[:420]
        if line:
            tail.append(line)
            if len(errors) < 10 and diagnostic.search(line) and line not in errors:
                errors.append(line)
    code = child.wait()
if code:
    detail = "\n".join(dict.fromkeys(errors + list(tail)))
    detail = detail.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::error title=NV-Hardened build failed::{detail}")
    sys.exit(code)
