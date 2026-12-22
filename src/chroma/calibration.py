"""Curvas de calibração lineares por analito.

Convenção: y = concentração, x = área  ->  concentração = a * área + b.
Por padrão b = 0 (reta pela origem); há opção de estimar b.

As áreas vêm de um CSV já gerado por outra ferramenta (ajuste_individual ou
analisar), que tenha as colunas `arquivo`, `tempo_pico` e `area`. Casa-se cada
analito ao pico pelo tempo de retenção e cada padrão à sua concentração.

Fluxo completo, igual nas ferramentas chroma-* e na GUI:

    build_curve / build_curves_from_areas   padrões -> curvas (com a faixa)
    save_txt / load_curves                  curvas <-> calibracao.txt
    quantify                                picos de uma amostra -> concentrações
                                            com o julgamento de faixa
"""

import os
import numpy as np

from chroma import edits

TAB = "\t"

# Texto do julgamento de faixa, por status de `classify_range` / `quantify`
# (é o que vai na coluna *_faixa do concentracoes.csv).
ROTULO_FAIXA = {
    "ok": "dentro da curva",
    "limite": "no limite inferior/superior da curva",
    "abaixo": "ABAIXO do menor padrao",
    "acima": "ACIMA do maior padrao",
    "ausente": "pico nao encontrado",
    "retirado": "marcado como ausente",
    "?": "faixa da curva desconhecida",
}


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


def _num(x):
    """Float em texto sem perder precisão (repr devolve o menor texto que lê de
    volta o mesmo float: 0.75 continua 0.75)."""
    return repr(float(x))


def save_txt(path, registros):
    """Grava as curvas num .txt tab-delimitado, para outro script consumir.

    Colunas: analito, tempo_pico, a, b, R2, n_pontos, detector,
    area_min, area_max, conc_min, conc_max.
    Modelo de cada curva: concentracao = a * area + b.

    area_min/area_max delimitam a faixa COBERTA pelos padroes. Uma amostra com
    area fora dela e extrapolacao, nao interpolacao (ver classify_range).

    Os numeros sao gravados com precisao total (a menor representacao que volta
    ao mesmo float). Arredondar area_min/area_max fazia o proprio padrao da
    ponta cair fora da faixa quando quantificado como amostra.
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
            _num(r["a_slope"]),
            _num(r["b_intercept"]),
            _num(r["R2"]),
            str(r["n_pontos"]),
            str(r.get("detector", "")),
            _num(r.get("area_min", float("nan"))),
            _num(r.get("area_max", float("nan"))),
            _num(r.get("conc_min", float("nan"))),
            _num(r.get("conc_max", float("nan"))),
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


def classify_range(area, area_min, area_max, borderline_factor=1.0, rtol=1e-9):
    """Diz se `area` cai na faixa coberta pelos padrões da curva.

    Devolve "abaixo"/"acima" (extrapolação), "limite" (dentro, mas encostado
    numa das pontas), "ok" (interpolação folgada) ou "?" quando a faixa não é
    conhecida.

    `borderline_factor` > 1 marca como "limite" a área que está a menos de um
    fator dessa magnitude de uma das pontas. Encostada no menor padrão, a reta
    é justamente onde erra mais (o menor padrão tem o pior sinal/ruído), então
    o resultado merece ressalva mesmo sem ser extrapolação.

    `rtol` é a folga relativa nas pontas: uma área igual à do padrão da ponta
    conta como dentro mesmo que a faixa tenha sido lida de um calibracao.txt
    antigo, gravado com 10 algarismos.
    """
    if area is None:
        return "?"
    if area_min is None or area_max is None:
        return "?"
    if np.isnan(area_min) or np.isnan(area_max):
        return "?"
    if area < area_min - rtol * abs(area_min):
        return "abaixo"
    if area > area_max + rtol * abs(area_max):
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


# ============================================================
#  Montar curvas e quantificar amostras
#  (usados pelas ferramentas chroma-calibracao / chroma-quantificar e pela GUI)
# ============================================================
def build_curve(analito, tempo_pico, areas, concentracoes, fit_intercept=False, detector=""):
    """Ajusta a reta de um analito a partir dos padrões.

    `areas` e `concentracoes` são as listas pareadas (área do pico do analito
    em cada padrão, concentração nominal do analito naquele padrão).

    Devolve o registro da curva no formato que `save_txt` grava e que vira o
    calibracao.csv: analito, tempo_pico, a_slope, b_intercept, R2, n_pontos,
    detector e a faixa coberta pelos padrões (area_min, area_max, conc_min,
    conc_max). Levanta ValueError com menos de 2 pontos.
    """
    xs = [float(x) for x in areas]
    ys = [float(y) for y in concentracoes]
    if len(xs) != len(ys):
        raise ValueError(f"{analito}: {len(xs)} área(s) para {len(ys)} concentração(ões).")
    if len(xs) < 2:
        raise ValueError(f"{analito}: a reta precisa de ao menos 2 padrões (há {len(xs)}).")
    a, b, r2, n = fit_linear(xs, ys, fit_intercept=fit_intercept)
    return {
        "analito": analito, "tempo_pico": float(tempo_pico),
        "a_slope": a, "b_intercept": b, "R2": r2, "n_pontos": n,
        "detector": detector or "",
        # faixa coberta pelos padrões: fora dela, quantificar é extrapolar
        "area_min": min(xs), "area_max": max(xs),
        "conc_min": min(ys), "conc_max": max(ys),
    }


def build_curves_from_areas(areas_df, analytes, tolerance, fit_intercept=False, cfg=None):
    """Monta as curvas de todos os analitos a partir de um CSV de áreas.

    `areas_df` é o CSV gerado por chroma-ajuste / chroma-analisar (colunas
    `arquivo`, `tempo_pico`, `area` e, opcionalmente, `detector`).
    `analytes` é a lista de [[calibration.analytes]] do config: cada item com
    `name`, `peak_time`, `points` = [{file, concentration}, ...] e, opcional,
    `detector`. Cada padrão é casado ao pico mais próximo de `peak_time`,
    dentro de `tolerance`. Um ponto com `exclude = true` fica fora da reta.

    Com `cfg`, valem as correções de [peak_edits] (ver `chroma.edits`): um
    padrão em que o analito foi marcado como ausente sai da reta, e um com o
    pico escolhido à mão usa a área daquele pico.

    Devolve (curvas, pontos, avisos):
        curvas  registros de `build_curve`, um por analito com 2+ pontos;
        pontos  {analito: (areas, concentracoes)} das curvas montadas;
        avisos  mensagens dos padrões e analitos que ficaram de fora.
    """
    curvas, pontos, avisos = [], {}, []
    for an in analytes:
        nome = an["name"]
        peak_time = float(an["peak_time"])
        detector = an.get("detector", "")
        xs, ys = [], []
        for pt in an["points"]:
            if pt.get("exclude"):
                avisos.append(f"[{nome}] '{pt['file']}' marcado para ficar fora da reta.")
                continue
            alvo, tol = peak_time, tolerance
            ov = edits.analyte_overrides(edits.file_edits(cfg, pt["file"]))
            if nome in ov:
                if ov[nome] is None:
                    avisos.append(f"[{nome}] '{pt['file']}': analito marcado como ausente.")
                    continue
                alvo, tol = ov[nome], edits.TIME_MATCH
            area, err = match_area(areas_df, pt["file"], alvo, tol,
                                   detector=detector or None)
            if err:
                avisos.append(f"[{nome}] pulando '{pt['file']}': {err}")
                continue
            xs.append(area)
            ys.append(float(pt["concentration"]))
        try:
            curvas.append(build_curve(nome, peak_time, xs, ys,
                                      fit_intercept=fit_intercept, detector=detector))
        except ValueError:
            avisos.append(f"[{nome}] pontos validos insuficientes ({len(xs)}); analito ignorado.")
            continue
        pontos[nome] = (xs, ys)
    return curvas, pontos, avisos


def _coefs(curve):
    """(a, b) de uma curva, no formato de `load_curves` (a, b) ou no de
    `build_curve` (a_slope, b_intercept)."""
    if "a" in curve:
        return float(curve["a"]), float(curve.get("b", 0.0))
    return float(curve["a_slope"]), float(curve.get("b_intercept", 0.0))


def quantify(peak_results, curves, tolerance, dilution_factor=1.0, borderline_factor=1.0,
             overrides=None):
    """Aplica as curvas aos picos ajustados de UMA amostra.

    `peak_results` é a saída de `fitting.fit_peaks`; `curves`, curvas de
    `load_curves` ou de `build_curve`. Cada analito é casado ao pico mais
    próximo do seu `tempo_pico`, dentro de `tolerance`.

    Devolve uma lista, na ordem de `curves`, com um dict por analito:
        analito
        status          "ok", "limite", "abaixo", "acima", "?" (faixa da curva
                        desconhecida) ou "ausente" (nenhum pico perto)
        peak_index      posição, em `peak_results`, do pico usado (None se ausente)
        area            área do pico (NaN se ausente)
        concentracao    a·área + b, vezes `dilution_factor` (NaN se ausente)
        x_menor_padrao  área / área do menor padrão (NaN se ausente)

    O fator de diluição entra só na concentração: a área e o julgamento de
    faixa continuam se referindo ao que foi de fato injetado.

    `overrides` ({analito: tempo ou None}, de `edits.analyte_overrides`)
    escolhe o pico à mão; None dá o status "retirado".
    """
    nan = float("nan")
    overrides = overrides or {}
    saida = []
    for c in curves:
        if c["analito"] in overrides and overrides[c["analito"]] is None:
            j, status = None, "retirado"
        elif c["analito"] in overrides:
            j, status = find_peak(peak_results, overrides[c["analito"]], edits.TIME_MATCH), "ausente"
        else:
            j, status = find_peak(peak_results, c["tempo_pico"], tolerance), "ausente"
        if j is None:
            saida.append({"analito": c["analito"], "status": status, "peak_index": None,
                          "area": nan, "concentracao": nan, "x_menor_padrao": nan})
            continue
        a, b = _coefs(c)
        area = float(peak_results[j]["area"])
        area_min = c.get("area_min", nan)
        saida.append({
            "analito": c["analito"],
            "status": classify_range(area, area_min, c.get("area_max", nan),
                                     borderline_factor=borderline_factor),
            "peak_index": j,
            "area": area,
            "concentracao": apply_curve(area, a, b) * float(dilution_factor),
            "x_menor_padrao": area / area_min if area_min else nan,
        })
    return saida
