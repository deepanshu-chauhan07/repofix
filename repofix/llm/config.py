"""Model ids from config/models.yaml and the factory that builds a client for one."""

from __future__ import annotations

from pathlib import Path

import yaml

from repofix.llm.fake import FakeLLM
from repofix.llm.types import LLMClient

ROOT = Path(__file__).resolve().parents[2]
MODELS_FILE = ROOT / "config" / "models.yaml"


def load_models(path: Path = MODELS_FILE) -> dict[str, str]:
    data = yaml.safe_load(Path(path).read_text())
    return {m["id"]: m["litellm_model"] for m in data["models"]}


def make_client(model_id: str, script: Path | None = None, cache_path: Path = ROOT / ".cache" / "llm.sqlite") -> LLMClient:
    models = load_models()
    if model_id not in models:
        raise KeyError(f"unknown model id {model_id!r}; known: {sorted(models)}")
    if model_id == "fake":
        if script is None:
            raise ValueError("the fake model needs --script <path to a JSON script>")
        return FakeLLM.from_json(script)
    from dotenv import load_dotenv

    from repofix.llm.real import LiteLLMClient

    load_dotenv(ROOT / ".env")
    return LiteLLMClient(model_id, models[model_id], cache_path)
