"""Leitura do config.toml e resolução de caminhos.

O config é procurado, nesta ordem:

1. no caminho passado explicitamente (``load_config("meu/config.toml")`` ou
   ``--config`` nos comandos ``chroma-*``);
2. na variável de ambiente ``CHROMA_CONFIG``;
3. em ``config.toml`` no diretório atual.

Todos os caminhos relativos do config são resolvidos a partir da **pasta onde
está o config.toml**, de modo que um projeto de análise (config + dados +
saídas) funciona de qualquer diretório de onde o comando for executado.
"""

import os
import json
import tomllib

CONFIG_FILENAME = "config.toml"
ENV_VAR = "CHROMA_CONFIG"

# Pasta base para resolver caminhos relativos; definida por load_config().
_base_dir = None


def base_dir():
    """Pasta base dos caminhos relativos: a do último config carregado.

    Antes de qualquer ``load_config``, é o diretório atual.
    """
    return _base_dir or os.getcwd()


def set_base_dir(path):
    """Define manualmente a pasta base (útil ao usar a biblioteca sem config)."""
    global _base_dir
    _base_dir = os.path.abspath(path) if path is not None else None


# Compatibilidade com versões anteriores, em que a base era a raiz do repo.
repo_root = base_dir


def find_config(path=None):
    """Localiza o config.toml (argumento > $CHROMA_CONFIG > ./config.toml)."""
    if path is None:
        path = os.environ.get(ENV_VAR) or os.path.join(os.getcwd(), CONFIG_FILENAME)
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"Config não encontrado: '{path}'. Passe --config <arquivo>, defina "
            f"${ENV_VAR} ou rode o comando na pasta que contém o {CONFIG_FILENAME}."
        )
    return path


def load_config(path=None):
    """Carrega o config.toml e passa a resolver caminhos a partir da pasta dele."""
    path = find_config(path)
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    set_base_dir(os.path.dirname(path))
    return cfg


def resolve(path):
    """Resolve um caminho relativo em relação à pasta do config.

    Caminhos já absolutos são devolvidos sem alteração.
    """
    if os.path.isabs(path):
        return path
    return os.path.normpath(os.path.join(base_dir(), path))


def ensure_dir(path):
    """Cria o diretório (resolvido) se não existir e devolve o caminho absoluto."""
    abs_path = resolve(path)
    os.makedirs(abs_path, exist_ok=True)
    return abs_path


def save_ktheta(path, k, theta, extra=None):
    """Grava k e theta (e metadados opcionais) em JSON."""
    abs_path = resolve(path)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    data = {"k": float(k), "theta": float(theta)}
    if extra:
        data.update(extra)
    with open(abs_path, "w") as f:
        json.dump(data, f, indent=2)
    return abs_path


def load_ktheta(path):
    """Lê k e theta de um JSON gravado por save_ktheta. Devolve (k, theta)."""
    abs_path = resolve(path)
    with open(abs_path, "r") as f:
        data = json.load(f)
    return float(data["k"]), float(data["theta"])
