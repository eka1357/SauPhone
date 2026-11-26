"""INV-1 invariant test: the Vobiz Make Call path (/Call/) exists only in vobiz_provider.py."""

from __future__ import annotations

from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2] / "app"


def test_vobiz_make_call_path_only_in_vobiz_provider() -> None:
    hits: list[str] = []
    for py_file in sorted(APP_DIR.rglob("*.py")):
        content = py_file.read_text(encoding="utf-8")
        if "/Call/" in content:
            hits.append(py_file.relative_to(APP_DIR).as_posix())

    assert hits == ["telephony/vobiz_provider.py"], (
        f"INV-1 violated: '/Call/' found outside telephony/vobiz_provider.py: {hits}"
    )
