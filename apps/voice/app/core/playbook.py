"""Load a playbook and everything it points at (ARCHITECTURE.md section 4, `playbooks/README.md`).

The engine never hardcodes use-case content: lines, catalog, demo shops and demo scenarios all come
from `playbooks/<id>/playbook.yaml` and the files it lists.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class Playbook:
    """Parsed playbook with its catalog, demo shops and scenarios."""

    id: str
    title: dict[str, str]
    languages: list[str]
    config: dict[str, Any]
    lines: dict[str, Any]
    medicines: dict[str, dict[str, Any]]
    shops: dict[str, dict[str, Any]]
    scenarios: dict[str, dict[str, Any]]
    needed_by_rules: dict[str, Any] = field(default_factory=dict)
    lexicon: dict[str, Any] = field(default_factory=dict)
    intake_assist_prompt: str = ""

    def scenario_summaries(self) -> list[dict[str, Any]]:
        """Light listing for `/api/config`."""
        return [
            {
                "id": scenario_id,
                "playbook": self.id,
                "title": data.get("title", scenario_id),
                "sample_utterance": data.get("sample_utterance"),
            }
            for scenario_id, data in self.scenarios.items()
        ]

    def public_shop(self, shop_id: str) -> dict[str, Any]:
        """Shop view that never includes a phone number or server-only fields."""
        shop = self.shops[shop_id]
        return {
            "id": shop["id"],
            "name": shop["name"],
            "area": shop["area"],
            "address": shop["address"],
            "languages": list(shop["languages"]),
            "is_demo": bool(shop.get("is_demo", False)),
            "lat": shop.get("lat"),
            "lng": shop.get("lng"),
        }


def _read_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        loaded = json.load(handle)
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return loaded


def load_playbook(playbooks_dir: Path, playbook_id: str = "medicine_hunt") -> Playbook:
    """Read `playbooks/<id>/playbook.yaml` and resolve every file it lists."""
    base = playbooks_dir / playbook_id
    config = yaml.safe_load((base / "playbook.yaml").read_text(encoding="utf-8"))
    files: dict[str, Any] = config["files"]

    lines = yaml.safe_load((base / files["lines"]).read_text(encoding="utf-8"))
    catalog = _read_json((base / files["catalog"]).resolve())
    shops_raw = _read_json((base / files["shops_demo"]).resolve())
    scenarios: dict[str, dict[str, Any]] = {}
    for scenario_id, relative in files.get("demo_scenarios", {}).items():
        scenarios[scenario_id] = _read_json((base / relative).resolve())

    lexicon: dict[str, Any] = {}
    if "intake_lexicon" in files:
        loaded = yaml.safe_load((base / files["intake_lexicon"]).read_text(encoding="utf-8"))
        lexicon = loaded if isinstance(loaded, dict) else {}

    assist_prompt = ""
    if "intake_assist_prompt" in files:
        assist_prompt = (base / files["intake_assist_prompt"]).read_text(encoding="utf-8")

    medicines = {item["id"]: item for item in catalog["medicines"]}
    shops = {item["id"]: item for item in shops_raw["shops"]}
    return Playbook(
        id=config["id"],
        title=dict(config.get("title", {})),
        languages=list(config.get("languages", [])),
        config=config,
        lines=lines,
        medicines=medicines,
        shops=shops,
        scenarios=scenarios,
        needed_by_rules=dict(config.get("request", {}).get("needed_by_rules", {})),
        lexicon=lexicon,
        intake_assist_prompt=assist_prompt,
    )
