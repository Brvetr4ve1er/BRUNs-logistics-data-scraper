"""Run the reader in its own process with a time limit and a bare environment."""
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

from . import DocumentReading

HUB_DIR = Path(__file__).resolve().parent.parent.parent
# Secrets such as HUB_* settings are deliberately not passed on.
PASS_ENV = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "LOCALAPPDATA")


class ReadError(RuntimeError):
    pass


def read_isolated(pages: list[bytes], doc_type: str, llama_url: str = "", timeout: float = 900) -> DocumentReading:
    request = json.dumps({"pages": [base64.b64encode(p).decode() for p in pages],
                          "doc_type": doc_type, "llama_url": llama_url}).encode()
    env = {k: os.environ[k] for k in PASS_ENV if k in os.environ}
    env |= {"PYTHONPATH": os.pathsep.join([str(HUB_DIR), str(HUB_DIR.parent)]),
            "PYTHONUTF8": "1", "OMP_NUM_THREADS": str(max(1, (os.cpu_count() or 2) - 1))}
    try:
        done = subprocess.run([sys.executable, "-m", "field.extract.child"], input=request,
                              capture_output=True, timeout=timeout, env=env, cwd=HUB_DIR)
    except subprocess.TimeoutExpired as error:
        raise ReadError(f"Reading took longer than {timeout:.0f} seconds.") from error
    if done.returncode:
        # What it printed is not repeated: it could quote the document.
        raise ReadError(f"The reader stopped unexpectedly (exit code {done.returncode}).")
    try:
        answer = json.loads(done.stdout)
        if "error" in answer:
            raise ReadError(answer["error"])
        return DocumentReading.from_json(answer)
    except (ValueError, KeyError, TypeError) as error:
        raise ReadError("Reader returned an unusable answer.") from error
