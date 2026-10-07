"""Import helper for ``maltoolbox``.

On import, mal-toolbox 2.x creates a ``logs/`` directory in the *current working directory* and
opens a log file there. To keep working directories (and read-only container layers) clean, this
module points mal-toolbox to a configuration in the system temp directory before the first import.
Always import mal-toolbox through :func:`maltoolbox_modules`.
"""

from __future__ import annotations

import os
import tempfile
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace


def _configure() -> None:
    if "MALTOOLBOX_CONFIG" in os.environ:
        return
    root = Path(tempfile.gettempdir()) / "mal-copilot-maltoolbox"
    root.mkdir(parents=True, exist_ok=True)
    config = root / "maltoolbox.yml"
    if not config.exists():
        config.write_text(
            "logging:\n"
            "  log_level: 30\n"
            f"  log_file: {root / 'logs' / 'log.txt'}\n"
            f"  attackgraph_file: {root / 'logs' / 'attackgraph.yml'}\n"
            f"  model_file: {root / 'logs' / 'model.yml'}\n"
            f"  langspec_file: {root / 'logs' / 'langspec.json'}\n"
            f"  langgraph_file: {root / 'logs' / 'langgraph.yml'}\n",
            encoding="utf-8",
        )
    os.environ["MALTOOLBOX_CONFIG"] = str(config)


@lru_cache(maxsize=1)
def maltoolbox_modules() -> SimpleNamespace:
    """Return the mal-toolbox classes used by this project (imported once, configured)."""
    _configure()
    import maltoolbox
    from maltoolbox.attackgraph import AttackGraph
    from maltoolbox.language import LanguageGraph
    from maltoolbox.language.compiler import MalCompiler
    from maltoolbox.language.compiler.lang import PARSER
    from maltoolbox.model import Model

    return SimpleNamespace(
        version=maltoolbox.__version__,
        AttackGraph=AttackGraph,
        LanguageGraph=LanguageGraph,
        MalCompiler=MalCompiler,
        PARSER=PARSER,
        Model=Model,
    )
