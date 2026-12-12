import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _stub_fastapi():
    try:
        import fastapi  # noqa: F401
        return
    except ImportError:
        pass

    class APIRouter:
        def get(self, *args, **kwargs):
            return lambda fn: fn

    module = types.ModuleType("fastapi")
    setattr(module, "APIRouter", APIRouter)
    sys.modules["fastapi"] = module


def load_plugin_api(plugin: str):
    _stub_fastapi()
    path = ROOT / plugin / "dashboard" / "plugin_api.py"
    spec = importlib.util.spec_from_file_location(f"{plugin}_plugin_api", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
