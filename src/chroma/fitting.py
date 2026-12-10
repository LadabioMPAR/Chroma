"""Ajuste individual: cada pico é ajustado separadamente numa janela local.

É a mesma lógica dos scripts `analise_gamma.py` e `analise travado.py`:
para cada pico detectado, recorta-se uma janela de ± extra_window * dt em
volta dele e faz-se um `curve_fit` do modelo escolhido.

Dois modos, controlados por `fixed`:
    fixed = None                      -> ajuste LIVRE (todos os parâmetros)   [passo 02]
    fixed = {"k": ..., "theta": ...}  -> ajuste TRAVADO (fixa k e theta,      [passo 04]
                                          ajusta só o restante, p.ex. A e t0)

A área de cada pico é integrada numericamente (np.trapezoid) sobre todo o
vetor de tempo — exatamente como no script original.
"""

import numpy as np
from scipy.optimize import curve_fit
from scipy.signal import peak_widths

from .models import get_model


def fit_peaks_individual(
    time,
    signal,
    peak_indices,
    model_name="gamma",
    extra_window=10,
    fixed=None,
    guess_opts=None,
):
    """Ajusta cada pico individualmente.

    Devolve uma lista de dicts (um por pico), cada um com:
        peak_index, peak_time, params (dict nome->valor), curve (np.array
        do pico sobre todo o tempo), area, R2, success.
    """
    model = get_model(model_name)
    names = model.param_names
    fixed = dict(fixed or {})
    guess_opts = dict(guess_opts or {})

    dt = time[1] - time[0]
    results = []

    for idx in peak_indices:
        peak_time = time[idx]

        # Janela local de ajuste (± extra_window * dt)
        t_start = max(time[0], peak_time - extra_window * dt)
        t_end = min(time[-1], peak_time + extra_window * dt)
        mask = (time >= t_start) & (time <= t_end)
        t_peak = time[mask]
        y_peak = signal[mask]

        guess = model.initial_guess(peak_time, signal[idx], dt, **guess_opts)
        bnds = model.bounds(guess)

        free = [n for n in names if n not in fixed]
        p0 = [guess[n] for n in free]
        lower = [bnds[n][0] for n in free]
        upper = [bnds[n][1] for n in free]

        # Função com os parâmetros fixos injetados; curve_fit só otimiza os livres.
        def f(t, *free_vals):
            allp = dict(zip(free, free_vals))
            allp.update(fixed)
            return model.function(t, *[allp[n] for n in names])

        try:
            popt, _ = curve_fit(f, t_peak, y_peak, p0=p0, bounds=(lower, upper))

            allp = dict(zip(free, popt))
            allp.update(fixed)
            params = {n: float(allp[n]) for n in names}

            curve_full = model.function(time, *[params[n] for n in names])

            fit_local = model.function(t_peak, *[params[n] for n in names])
            ss_res = np.sum((y_peak - fit_local) ** 2)
            ss_tot = np.sum((y_peak - np.mean(y_peak)) ** 2)
            r2 = 1 - ss_res / ss_tot

            area = float(np.trapezoid(curve_full, time))

            results.append({
                "peak_index": int(idx),
                "peak_time": float(peak_time),
                "params": params,
                "curve": curve_full,
                "area": area,
                "R2": float(r2),
                "success": True,
            })

        except Exception as exc:  # ajuste falhou: registra NaN, como no original
            results.append({
                "peak_index": int(idx),
                "peak_time": float(peak_time),
                "params": {n: np.nan for n in names},
                "curve": np.zeros_like(time),
                "area": np.nan,
                "R2": np.nan,
                "success": False,
                "error": str(exc),
            })

    return results


# ============================================================
#  Ajuste simultâneo de picos sobrepostos (deconvolução)
# ============================================================
def group_overlapping(signal, peak_indices, threshold=0.05, widths=None, max_sep=5.0):
    """Agrupa picos vizinhos que não se separam até a linha de base.

    Dois picos consecutivos ficam no mesmo grupo se o vale entre eles for
    maior que `threshold` vezes a altura do menor dos dois e, quando `widths`
    (FWHM em pontos, mesma ordem de `peak_indices`) é dado, se estiverem a
    menos de `max_sep` × a FWHM média um do outro. `signal` deve estar com a
    linha de base em ~0. Devolve uma lista de listas de índices (no tempo).
    """
    idxs = sorted(int(i) for i in peak_indices)
    if not idxs:
        return []
    wmap = dict(zip((int(i) for i in peak_indices), widths)) if widths is not None else None
    groups = [[idxs[0]]]
    for prev, cur in zip(idxs, idxs[1:]):
        valley = np.min(signal[prev:cur + 1])
        close = True
        if wmap is not None:
            close = (cur - prev) <= max_sep * 0.5 * (wmap[prev] + wmap[cur])
        if close and valley > threshold * min(signal[prev], signal[cur]):
            groups[-1].append(cur)
        else:
            groups.append([cur])
    return groups


def _noise_level(signal):
    """Desvio do ruído estimado pela MAD das diferenças sucessivas."""
    d = np.diff(signal)
    return 1.4826 * np.median(np.abs(d - np.median(d))) / np.sqrt(2)


def _rough_baseline(signal, dt, span=6.0, percentile=10):
    """Linha de base grosseira e robusta: percentil baixo numa janela móvel
    larga (`span`, unid. de tempo), suavizada. Fica por baixo de regiões com
    muitos picos e ignora picos negativos curtos (vale do RID). Só orienta
    agrupamento, janelas e a âncora da reta local — não é subtraída do sinal."""
    from scipy.ndimage import percentile_filter, uniform_filter1d
    size = max(5, int(round(span / dt)) | 1)
    base = percentile_filter(signal, percentile, size=size, mode="nearest")
    return uniform_filter1d(base, size=max(3, size // 2), mode="nearest")


def _group_window(c, group, threshold, margin, tol, max_steps, lo_lim=0, hi_lim=None):
    """Índices [a, b] da janela de ajuste de um grupo, sobre o sinal `c` já
    com a linha de base grosseira subtraída (base ≈ 0).

    De cada lado, a partir do pico da borda: anda enquanto o sinal estiver
    acima de `threshold`·altura do pico (e acima de -tol, para não entrar num
    pico negativo do sistema), no máximo `max_steps` pontos; depois estende
    até `margin` pontos enquanto o sinal ficar na linha de base (|c| <= tol).
    Nunca passa de `lo_lim` / `hi_lim` (o vale até o pico vizinho de fora do
    grupo).
    """
    n = len(c)
    hi_lim = n - 1 if hi_lim is None else hi_lim
    first, last = group[0], group[-1]

    a, k = first, 0
    while a > lo_lim and k < max_steps and c[a - 1] > threshold * c[first] and c[a - 1] > -tol:
        a -= 1
        k += 1
    k = 0
    while a > lo_lim and k < margin and abs(c[a - 1]) <= tol:
        a -= 1
        k += 1

    b, k = last, 0
    while b < hi_lim and k < max_steps and c[b + 1] > threshold * c[last] and c[b + 1] > -tol:
        b += 1
        k += 1
    k = 0
    while b < hi_lim and k < margin and abs(c[b + 1]) <= tol:
        b += 1
        k += 1
    return a, b


def fit_peaks_cluster(
    time,
    signal,
    peak_indices,
    model_name="gamma",
    extra_window=10,
    fixed=None,
    guess_opts=None,
    overlap_threshold=0.05,
    local_baseline=True,
    width_factor=1.0,
    baseline_span=6.0,
):
    """Ajuste SIMULTÂNEO: picos sobrepostos são ajustados juntos, como soma.

    Os picos são agrupados por `group_overlapping`; cada grupo é ajustado de
    uma vez (soma de N curvas do modelo) numa janela que cobre o grupo inteiro
    (até o sinal cair a `overlap_threshold`·altura, mais `extra_window`
    pontos). Pico isolado vira um grupo de 1, ajustado numa janela que já
    inclui a cauda.

    Com `local_baseline=True` (padrão), uma reta b0 + b1·(t - t_ini) é ajustada
    junto com os picos em cada janela: um offset residual de linha de base
    (comum no RID bruto) não vira área de pico. A reta fica presa perto dos
    valores do sinal nas bordas da janela (± alguns desvios do ruído), para
    não trocar área com um pico largo. A curva e a área de cada pico NÃO
    incluem essa reta; os coeficientes ficam em `baseline` (b0, b1, t_ini).

    Agrupamento, janelas e a âncora da reta usam uma linha de base grosseira
    (percentil 10 numa janela móvel de `baseline_span`, na unidade do tempo);
    use um valor maior que a região mais longa ocupada por picos.

    Posição e largura de cada pico ficam limitadas pela largura a meia altura
    medida no sinal (`model.constrain`, escalada por `width_factor`).

    `fixed` funciona como em `fit_peaks_individual` (aplica-se a todos os
    picos). A saída tem o mesmo formato, mais `group` (nº do grupo); o R² de
    cada pico é o do ajuste do seu grupo.
    """
    model = get_model(model_name)
    names = model.param_names
    fixed = dict(fixed or {})
    guess_opts = dict(guess_opts or {})
    free = [n for n in names if n not in fixed]
    nf = len(free)

    time = np.asarray(time, dtype=float)
    signal = np.asarray(signal, dtype=float)
    dt = time[1] - time[0]
    results = []

    noise = _noise_level(signal)
    tol = max(5 * noise, 1e-12)
    rough = _rough_baseline(signal, dt, span=baseline_span)
    c = np.convolve(signal, np.ones(5) / 5, mode="same") - rough

    all_w = peak_widths(signal, list(peak_indices), rel_height=0.5)[0] if len(peak_indices) else []
    groups = group_overlapping(c, peak_indices, overlap_threshold, widths=all_w)
    for g_id, group in enumerate(groups):
        fwhm_pts = peak_widths(signal, group, rel_height=0.5)[0]
        fwhm = fwhm_pts * dt
        # limites: o vale até o pico vizinho de fora do grupo
        lo_lim, hi_lim = 0, len(signal) - 1
        if g_id > 0:
            prev = groups[g_id - 1][-1]
            lo_lim = prev + int(np.argmin(c[prev:group[0] + 1]))
        if g_id < len(groups) - 1:
            nxt = groups[g_id + 1][0]
            hi_lim = group[-1] + int(np.argmin(c[group[-1]:nxt + 1]))
        a, b = _group_window(c, group, overlap_threshold, int(extra_window), tol,
                             max_steps=int(max(4 * np.max(fwhm_pts), extra_window)),
                             lo_lim=lo_lim, hi_lim=hi_lim)
        t_win = time[a:b + 1]
        y_win = signal[a:b + 1]

        p0, lower, upper = [], [], []
        for idx, w in zip(group, fwhm):
            guess = model.initial_guess(time[idx], signal[idx], dt, **guess_opts)
            bnds = model.bounds(guess)
            if width_factor:
                bnds = model.constrain(bnds, time[idx], max(width_factor * w, 3 * dt))
            for n in free:
                lo, hi = bnds[n]
                p0.append(float(np.clip(guess[n], lo, hi)))
                lower.append(lo)
                upper.append(hi)

        t_ini = t_win[0]
        if local_baseline:
            # reta ancorada na linha de base grosseira nas bordas da janela:
            # b0 ≈ base(a) e b0 + b1·span ≈ base(b), com folga btol
            y_l, y_r = rough[a], rough[b]
            span = max(t_win[-1] - t_ini, dt)
            btol = max(tol, 0.01 * float(np.max(c[group])))
            p0 += [y_l, (y_r - y_l) / span]
            lower += [y_l - btol, (y_r - y_l - 2 * btol) / span]
            upper += [y_l + btol, (y_r - y_l + 2 * btol) / span]

        n_pk = len(group)

        def peak_params(vals, j):
            allp = dict(zip(free, vals[j * nf:(j + 1) * nf]))
            allp.update(fixed)
            return [allp[n] for n in names]

        def f(t, *vals):
            y = sum(model.function(t, *peak_params(vals, j)) for j in range(n_pk))
            if local_baseline:
                y = y + vals[n_pk * nf] + vals[n_pk * nf + 1] * (t - t_ini)
            return y

        try:
            popt, _ = curve_fit(f, t_win, y_win, p0=p0, bounds=(lower, upper), maxfev=20000)
            base = ((float(popt[n_pk * nf]), float(popt[n_pk * nf + 1]), float(t_ini))
                    if local_baseline else None)
            fit_local = f(t_win, *popt)
            ss_res = np.sum((y_win - fit_local) ** 2)
            ss_tot = np.sum((y_win - np.mean(y_win)) ** 2)
            r2 = float(1 - ss_res / ss_tot)

            for j, idx in enumerate(group):
                pl = peak_params(popt, j)
                curve_full = model.function(time, *pl)
                results.append({
                    "peak_index": int(idx),
                    "peak_time": float(time[idx]),
                    "params": {n: float(v) for n, v in zip(names, pl)},
                    "curve": curve_full,
                    "area": float(np.trapezoid(curve_full, time)),
                    "R2": r2,
                    "success": True,
                    "group": g_id,
                    "baseline": base,
                    "window": (float(t_win[0]), float(t_win[-1])),
                })
        except Exception as exc:
            for idx in group:
                results.append({
                    "peak_index": int(idx),
                    "peak_time": float(time[idx]),
                    "params": {n: np.nan for n in names},
                    "curve": np.zeros_like(time),
                    "area": np.nan,
                    "R2": np.nan,
                    "success": False,
                    "error": str(exc),
                    "group": g_id,
                })

    # mesma ordem de entrada que o ajuste individual
    order = {int(i): k for k, i in enumerate(peak_indices)}
    results.sort(key=lambda r: order[r["peak_index"]])
    return results


def local_baseline_curve(time, peak_results):
    """Reta de linha de base local de cada grupo (ajuste "cluster") sobre o
    vetor de tempo, dentro da janela do grupo, interpolada linearmente nos
    intervalos entre janelas vizinhas; zero antes da primeira, depois da última
    e no ajuste individual. Some-a às curvas dos picos para reconstruir o sinal."""
    time = np.asarray(time, dtype=float)
    base = np.zeros_like(time)
    seen, spans = set(), []
    for pr in peak_results:
        b, w = pr.get("baseline"), pr.get("window")
        if not b or not w or pr.get("group") in seen:
            continue
        seen.add(pr.get("group"))
        b0, b1, t_ini = b
        m = (time >= w[0]) & (time <= w[1])
        base[m] = b0 + b1 * (time[m] - t_ini)
        spans.append((w[0], w[1], b0 + b1 * (w[0] - t_ini), b0 + b1 * (w[1] - t_ini)))
    spans.sort()
    for (_, e1, _, y1), (s2, _, y2, _) in zip(spans, spans[1:]):
        m = (time > e1) & (time < s2)
        if np.any(m):
            base[m] = np.interp(time[m], [e1, s2], [y1, y2])
    return base


def fit_peaks(time, signal, peak_indices, mode="individual", overlap_threshold=0.05, **kwargs):
    """Despacha para o ajuste individual (`mode="individual"`, padrão, idêntico
    ao comportamento original) ou simultâneo (`mode="cluster"`)."""
    if mode == "individual":
        return fit_peaks_individual(time, signal, peak_indices, **kwargs)
    if mode == "cluster":
        return fit_peaks_cluster(time, signal, peak_indices,
                                 overlap_threshold=overlap_threshold, **kwargs)
    raise ValueError(f"fit mode desconhecido: {mode!r} (use 'individual' ou 'cluster')")
