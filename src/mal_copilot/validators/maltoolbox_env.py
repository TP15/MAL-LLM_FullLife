"""Import helper for ``maltoolbox``.

On import, mal-toolbox 2.x creates a ``logs/`` directory in the *current working directory* and
opens a log file there. To keep working directories (and read-only container layers) clean, this
module points mal-toolbox to a configuration in the system temp directory before the first import.
Always import mal-toolbox through :func:`maltoolbox_modules`.

mal-simulator (used only for its MAL traversal rules, D-059) opens ``logs/malsim_log.txt`` relative to
the *current working directory* when its package is imported and fails if ``logs/`` does not exist.
:func:`malsim_rules` therefore imports it once with the temp directory as working directory.
"""

from __future__ import annotations

import os
import tempfile
import threading
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

_IMPORT_LOCK = threading.Lock()


def _root() -> Path:
    root = Path(tempfile.gettempdir()) / "mal-copilot-maltoolbox"
    (root / "logs").mkdir(parents=True, exist_ok=True)
    return root


def _configure() -> None:
    if "MALTOOLBOX_CONFIG" in os.environ:
        return
    root = _root()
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


@lru_cache(maxsize=1)
def malsim_rules() -> SimpleNamespace:
    """MAL traversal rules of mal-simulator (D-059): which nodes block and which parents are necessary.

    ``calculate_necessity(graph, enabled_defenses)`` and ``node_is_blocked(state, node)`` are used as they
    are; the stage-3 engine only adds the Monte Carlo loop around them.
    """
    maltoolbox_modules()
    with _IMPORT_LOCK:
        cwd = os.getcwd()
        os.chdir(_root())  # malsim opens logs/malsim_log.txt relative to the working directory
        try:
            import malsim
            from malsim.mal_simulator.graph_processing import calculate_necessity
            from malsim.mal_simulator.graph_utils import is_attack_step, node_is_blocked
        finally:
            os.chdir(cwd)
    return SimpleNamespace(
        version=malsim.__version__,
        calculate_necessity=calculate_necessity,
        node_is_blocked=node_is_blocked,
        is_attack_step=is_attack_step,
    )
