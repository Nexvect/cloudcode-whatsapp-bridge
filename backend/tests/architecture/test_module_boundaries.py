"""Architecture rules that import-linter cannot express on its own.

1. A business module may use another module only through its public interface
   (``from app.modules.organizations import X``), never its internals
   (``app.modules.organizations.repository``).
2. Every ``models.py`` is registered in ``migrations/env.py``; otherwise Alembic would not see
   the tables and ``alembic check`` could silently miss schema drift.

(The layer rules, e.g. "core imports nothing above it", are enforced by ``lint-imports``.)
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
APP = BACKEND / "src" / "app"
MODULES = APP / "modules"


def _imported_names(path: Path) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
        elif isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
    return names


def test_modules_only_use_each_others_public_interface() -> None:
    violations: list[str] = []
    for module_dir in (p for p in MODULES.iterdir() if (p / "__init__.py").exists()):
        for source in module_dir.rglob("*.py"):
            for imported in _imported_names(source):
                parts = imported.split(".")
                if parts[:2] != ["app", "modules"] or len(parts) < 3:
                    continue
                other_module = parts[2]
                if other_module != module_dir.name and len(parts) > 3:
                    violations.append(f"{source.relative_to(BACKEND)} imports {imported}")
    assert not violations, "Import other modules via their package only:\n" + "\n".join(violations)


def test_every_models_file_is_registered_for_migrations() -> None:
    env_imports = set(_imported_names(BACKEND / "migrations" / "env.py"))
    model_modules = {
        ".".join(path.relative_to(APP.parent).with_suffix("").parts)
        for path in APP.rglob("models.py")
    }
    missing = sorted(model_modules - env_imports)
    assert not missing, f"Add these imports to migrations/env.py: {missing}"
