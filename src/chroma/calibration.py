"""Curvas de calibração lineares por analito.

Convenção: y = concentração, x = área  ->  concentração = a * área + b.
Por padrão b = 0 (reta pela origem); há opção de estimar b.

As áreas vêm de um CSV já gerado por outra ferramenta (ajuste_individual ou
analisar), que tenha as colunas `arquivo`, `tempo_pico` e `area`. Casa-se cada
analito ao pico pelo tempo de retenção e cada padrão à sua concentração.
"""

import os
import numpy as np

TAB = "\t"


def fit_linear(x, y, fit_intercept=False):
    """Ajusta y = a*x + b por mínimos quadrados.

    Se `fit_intercept` for False, força b = 0 (reta pela origem).
    Devolve (a, b, r2, n).
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    n = len(x)

    if fit_intercept:
        A = np.vstack([x, np.ones_like(x)]).T
        (a, b), *_ = np.linalg.lstsq(A, y, rcond=None)
    else:
        # y = a*x  ->  a = sum(x*y) / sum(x^2)
        a = float(np.sum(x * y) / np.sum(x * x))
        b = 0.0

    y_pred = a * x + b
    ss_res = np.sum((y - y_pred) ** 2)
    ss_tot = np.sum((y - np.mean(y)) ** 2)
    r2 = 1 - ss_res / ss_tot if ss_tot != 0 else np.nan
    return float(a), float(b), float(r2), int(n)


def save_txt(path, registros):
    """Grava as curvas num .txt tab-delimitado, para outro script consumir.

    Colunas: analito, tempo_pico, a, b, R2, n_pontos, detector,
    area_min, area_max, conc_min, conc_max.
    Modelo de cada curva: concentracao = a * area + b.

    area_min/area_max delimitam a faixa COBERTA pelos padroes. Uma amostra com
    area fora dela e extrapolacao, nao interpolacao (ver classify_range).
    """
    header = [
        "# Curvas de calibracao (Chroma)",
        "# modelo: concentracao = a * area + b",
        "# faixa dos padroes: area_min <= area <= area_max",
        "# colunas (TAB): analito tempo_pico a b R2 n_pontos detector"
        " area_min area_max conc_min conc_max",
    ]
    lines = list(header)
    for r in registros:
        lines.append(TAB.join([
            str(r["analito"]),
            f"{r['tempo_pico']}",
            f"{r['a_slope']:.10g}",
            f"{r['b_intercept']:.10g}",
            f"{r['R2']:.10g}",
            str(r["n_pontos"]),
            str(r.get("detector", "")),
            f"{float(r.get('area_min', float('nan'))):.10g}",
            f"{float(r.get('area_max', float('nan'))):.10g}",
            f"{float(r.get('conc_min', float('nan'))):.10g}",
            f"{float(r.get('conc_max', float('nan'))):.10g}",
        ]))
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


def load_curves(path):
    """Le um calibracao.txt (gerado por save_txt) de volta.

    Devolve uma lista de dicts: {analito, tempo_pico, a, b, R2, n_pontos,
    detector, area_min, area_max, conc_min, conc_max}. Arquivos no formato
    antigo (6 colunas, sem detector nem faixa) ainda sao lidos: os campos
    ausentes vem como "" / NaN.
    Ignora linhas de comentario (comecando com '#') e linhas vazias.
    """
    nan = float("nan")
    curves = []
    with open(path) as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            parts = line.split(TAB)
            if len(parts) < 6:
                continue
            c = {
                "analito": parts[0],
                "tempo_pico": float(parts[1]),
                "a": float(parts[2]),
                "b": float(parts[3]),
                "R2": float(parts[4]),
                "n_pontos": int(parts[5]),
                "detector": parts[6] if len(parts) > 6 else "",
            }
            for k, idx in (("area_min", 7), ("area_max", 8),
                           ("conc_min", 9), ("conc_max", 10)):
                c[k] = float(parts[idx]) if len(parts) > idx and parts[idx] != "" else nan
            curves.append(c)
    return curves


def apply_curve(area, a, b):
    """Concentração a partir da área: conc = a * área + b."""
    return a * area + b


def classify_range(area, area_min, area_max, borderline_factor=1.0):
    """Diz se `area` cai na faixa coberta pelos padrões da curva.

    Devolve "abaixo"/"acima" (extrapolação), "limite" (dentro, mas encostado
    numa das pontas), "ok" (interpolação folgada) ou "?" quando a faixa não é
    conhecida.

    `borderline_factor` > 1 marca como "limite" a área que está a menos de um
    fator dessa magnitude de uma das pontas. Encostada no menor padrão, a reta
    é justamente onde erra mais (o menor padrão tem o pior sinal/ruído), então
    o resultado merece ressalva mesmo sem ser extrapolação.
    """
    if area is None:
        return "?"
    if area_min is None or area_max is None:
        return "?"
    if np.isnan(area_min) or np.isnan(area_max):
        return "?"
    if area < area_min:
        return "abaixo"
    if area > area_max:
        return "acima"
    f = float(borderline_factor or 1.0)
    if f > 1.0 and (area < area_min * f or area > area_max / f):
        return "limite"
    return "ok"


def find_peak(peak_results, target_time, tolerance):
    """Índice do pico ajustado mais próximo de `target_time`, dentro de
    `tolerance`. Devolve None se não houver pico próximo o bastante ou se a
    área do escolhido for NaN.

    Serve para saber QUAL pico foi atribuído a um analito — útil para rotular
    o gráfico, não só para pegar a área.
    """
    if not peak_results:
        return None
    times = np.array([pr["peak_time"] for pr in peak_results], dtype=float)
    areas = np.array([pr["area"] for pr in peak_results], dtype=float)
    j = int(np.argmin(np.abs(times - target_time)))
    if abs(times[j] - target_time) > tolerance or np.isnan(areas[j]):
        return None
    return j


def area_at(peak_results, target_time, tolerance):
    """Área do pico ajustado mais próximo de `target_time`, dentro de `tolerance`.

    `peak_results` é a saída de fitting.fit_peaks_individual.
    Devolve None se não houver pico próximo o bastante ou se a área for NaN.
    """
    j = find_peak(peak_results, target_time, tolerance)
    if j is None:
        return None
    return float(peak_results[j]["area"])


def _same_file(a, b):
    """Compara nomes de arquivo pelo basename sem extensão (ignora caixa)."""
    na = os.path.splitext(os.path.basename(str(a)))[0].lower()
    nb = os.path.splitext(os.path.basename(str(b)))[0].lower()
    return na == nb


def match_area(areas_df, arquivo, peak_time, tolerance, detector=None):
    """Área do pico de `arquivo` mais próximo de `peak_time` (dentro de
    `tolerance`). Devolve (area, erro): area=None e mensagem se não achar.

    `detector` restringe a busca a um detector (coluna `detector` do CSV de
    áreas). Necessário quando o mesmo `sample_name` foi lido em mais de um
    detector — p.ex. a mesma injeção no RID e no UV.
    """
    sub = areas_df[areas_df["arquivo"].apply(lambda s: _same_file(s, arquivo))]
    if detector and "detector" in areas_df.columns:
        sub = sub[sub["detector"].astype(str) == str(detector)]
    if sub.empty:
        return None, "arquivo não encontrado no CSV de áreas"

    sub = sub.copy()
    sub["_dt"] = (sub["tempo_pico"].astype(float) - peak_time).abs()
    sub = sub[sub["_dt"] <= tolerance]
    if sub.empty:
        return None, f"nenhum pico a menos de {tolerance} de t={peak_time}"

    row = sub.loc[sub["_dt"].idxmin()]
    area = float(row["area"])
    if np.isnan(area):
        return None, "pico casado tem área NaN (ajuste falhou)"
    return area, None
