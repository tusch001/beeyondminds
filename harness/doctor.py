"""Installation / configuration self-check – run before starting the harness.

Usage:
  python harness/doctor.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))


def ok(label: str, detail: str = "") -> None:
    print(f"[OK]   {label}" + (f" – {detail}" if detail else ""))


def warn(label: str, detail: str = "") -> None:
    print(f"[WARN] {label}" + (f" – {detail}" if detail else ""))


def fail(label: str, detail: str = "") -> None:
    print(f"[FAIL] {label}" + (f" – {detail}" if detail else ""))


def main() -> int:
    errors = 0
    print("beeyondminds doctor")
    print("-" * 60)

    major, minor = sys.version_info[:2]
    if (major, minor) >= (3, 11):
        ok("Python", f"{major}.{minor} ({sys.executable})")
    else:
        fail("Python", f"{major}.{minor} – need Python 3.11+")
        errors += 1

    missing = []
    for module, label in (
        ("openai", "openai"),
        ("dotenv", "python-dotenv"),
        ("yaml", "pyyaml"),
        ("pandas", "pandas"),
    ):
        if importlib.util.find_spec(module) is None:
            missing.append(label)
    if missing:
        fail("Dependencies", "missing: " + ", ".join(missing))
        print("       Install with: python -m pip install -r requirements.txt")
        errors += 1
    else:
        ok("Dependencies", "openai, python-dotenv, pyyaml, pandas")

    for relative in ("harness/server.py", "harness/run.py", "frontend/index.html"):
        path = ROOT / relative
        if path.is_file():
            ok("File", relative)
        else:
            fail("File", f"missing: {relative}")
            errors += 1

    env_path = ROOT / ".env"
    if env_path.is_file():
        ok(".env", "present (values are not printed)")
    else:
        warn(".env", "missing – UI still starts; for CLI copy .env.example to .env")

    try:
        import llm

        cfg = llm.resolve_config("solve")
        if cfg["api_key"]:
            ok("Model config", f"{cfg['base_url']} · {cfg['model']} · key set")
        else:
            warn(
                "Model config",
                "no key yet – start the UI and create a preset, or set LLM_API_KEY in .env",
            )
    except RuntimeError as exc:
        warn("Model config", str(exc))
    except Exception as exc:  # noqa: BLE001
        fail("Model config", f"{type(exc).__name__}: {exc}")
        errors += 1

    # Optional: is a local harness server already running?
    for port in (8765, 8766, 8767):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as resp:
                data = json.loads(resp.read())
            ok("Local server", f"running on http://127.0.0.1:{port}/ (missions: {len(data.get('missions', []))})")
            break
        except Exception:
            continue
    else:
        warn("Local server", "not running – start with: python harness/server.py")

    print("-" * 60)
    if errors:
        print(f"Result: {errors} blocking problem(s). Fix the [FAIL] lines and re-run.")
        return 1
    print("Result: ready. Start with: python harness/server.py")
    print("Then open: http://127.0.0.1:8765/  (create a preset/key in the UI)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
