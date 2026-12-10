"""Ferramentas de linha de comando do Chroma.

Cada módulo é uma ferramenta independente, instalada como um comando
``chroma-*`` (ver ``[project.scripts]`` no pyproject.toml). Todas aceitam
``--config <arquivo>``; sem ele, usam ``$CHROMA_CONFIG`` ou ``./config.toml``.
"""

import argparse

from .. import config


def load_config_from_args(argv=None, description=None):
    """Lê ``--config`` da linha de comando e carrega o config correspondente."""
    parser = argparse.ArgumentParser(
        description=description,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "-c", "--config", default=None,
        help="caminho do config.toml (padrão: $CHROMA_CONFIG ou ./config.toml). "
             "Caminhos relativos do config são resolvidos a partir da pasta dele.",
    )
    args = parser.parse_args(argv)
    return config.load_config(args.config)
