"""Correções manuais de picos, gravadas no config.toml.

A detecção automática às vezes erra: perde um ombro, pega ruído, ou o pico
mais perto do tempo de retenção não é o analito. As correções ficam no
config, por arquivo, e valem igual na GUI e nas ferramentas chroma-*:

    [peak_edits."Glic_3gl_20.csv"]
    added    = [12.6]                  # tempos (min) de picos marcados à mão
    removed  = [21.9]                  # picos detectados que não entram
    analytes = { Glicose = 11.4,       # use o pico neste tempo para o analito
                 Xilose = "ausente" }  # o analito não está neste arquivo

Os tempos são os do ponto do cromatograma (a GUI grava com 3 casas); um
pico detectado é retirado se estiver a até meio intervalo de amostragem
(ou 0,01 min, o que for maior) do tempo gravado.
"""

import os

import numpy as np

ABSENT = "ausente"
# tolerância para reencontrar um tempo gravado (o CSV de áreas guarda 2 casas)
TIME_MATCH = 0.01


def file_edits(cfg, filename):
    """Correções do arquivo `filename` (só o nome; maiúsculas não importam)."""
    edits = (cfg or {}).get("peak_edits", {})
    key = os.path.normcase(os.path.basename(filename))
    for name, e in edits.items():
        if os.path.normcase(name) == key:
            return e
    return {}


def snap_index(time, signal, t, snap=8):
    """Índice do pico para um clique em `t`: o máximo local do sinal a até
    `snap` pontos; sem máximo local por perto (ombro, cauda), o ponto mais
    próximo de `t`."""
    time = np.asarray(time, float)
    signal = np.asarray(signal, float)
    i = int(np.argmin(np.abs(time - t)))
    lo, hi = max(0, i - snap), min(len(signal), i + snap + 1)
    k = lo + int(np.argmax(signal[lo:hi]))
    if lo < k < hi - 1 or k in (0, len(signal) - 1):
        return k
    return i


def _match_tol(time):
    dt = float(time[1] - time[0]) if len(time) > 1 else 0.0
    return max(dt / 2, TIME_MATCH)


def apply_peak_edits(time, signal, indices, edits):
    """Aplica `added`/`removed` à lista de picos detectados (índices)."""
    if not edits:
        return sorted(int(i) for i in indices)
    time = np.asarray(time, float)
    tol = _match_tol(time)
    out = set(int(i) for i in indices)
    for t in edits.get("removed", []):
        near = [i for i in out if abs(time[i] - float(t)) <= tol]
        if near:
            out.discard(min(near, key=lambda i: abs(time[i] - float(t))))
    for t in edits.get("added", []):
        out.add(int(np.argmin(np.abs(time - float(t)))))
    return sorted(out)


def analyte_overrides(edits):
    """{analito: tempo (float) ou None (ausente)} das correções do arquivo."""
    out = {}
    for name, v in (edits or {}).get("analytes", {}).items():
        if isinstance(v, str):
            if v.strip().lower() == ABSENT:
                out[name] = None
            continue
        out[name] = float(v)
    return out
