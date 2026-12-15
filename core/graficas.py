# -*- coding: utf-8 -*-
"""Gráfica de ganancia de cobertura vegetal por hectárea compensada (curvas de adicionalidad)."""
import io
import math

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image  # noqa: E402

from core.atc import adicionalidad_conservar, adicionalidad_restaurar  # noqa: E402

MARCAS = (3, 5, 10, 15)


def anios_estabilizacion(k):
    """Años hasta que la restauración alcanza el 95 % de su ganancia (múltiplo de 5, entre 40 y 100)."""
    return min(100, max(40, int(round(-math.log(0.05) / k / 5) * 5)))


def curva_ganancia(tasa_bau, k, f_conservar, f_restaurar, hasta, ecosistema, etiqueta):
    """JPG de la ganancia de cobertura (ha adicionales por ha compensada) al conservar y al restaurar."""
    anios = list(range(hasta + 1))
    series = {
        "Conservar (ha/ha)": ([adicionalidad_conservar(1.0, n, tasa_bau, f_conservar) for n in anios], "#2D1B4E"),
        "Restaurar (ha/ha)": ([adicionalidad_restaurar(1.0, n, k, f_restaurar) for n in anios], "#9B6FE8"),
    }
    fig, ax = plt.subplots(figsize=(10, 5.5))
    for nombre, (valores, color) in series.items():
        ax.plot(anios, valores, label=nombre, color=color, linewidth=2)
        for n in MARCAS:
            if n <= hasta:
                ax.plot(n, valores[n], "o", color=color, markersize=5)
                ax.annotate(f"{valores[n]:.2f}".replace(".", ","), (n, valores[n]), textcoords="offset points",
                            xytext=(0, 8), fontsize=8, ha="center")
    for n in MARCAS:
        if n <= hasta:
            ax.axvline(n, color="gray", linestyle="--", alpha=0.35)
    ax.set_xlabel("Años")
    ax.set_ylabel("ha adicionales / ha compensada")
    ax.set_title(f"Ganancia de cobertura vegetal — {ecosistema} ({etiqueta})")
    ax.legend()
    ax.grid(alpha=0.3)
    png = io.BytesIO()
    fig.savefig(png, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    png.seek(0)
    jpg = io.BytesIO()
    Image.open(png).convert("RGB").save(jpg, format="JPEG", quality=92)
    return jpg.getvalue()


def curvas(tasa_bau, k, f_conservar, f_restaurar, ecosistema):
    """{nombre de archivo: JPG} con la curva a 15 años y la curva hasta estabilización."""
    n = anios_estabilizacion(k)
    return {
        "curva_ganancia_cobertura_15_anios.jpg":
            curva_ganancia(tasa_bau, k, f_conservar, f_restaurar, 15, ecosistema, "15 años"),
        f"curva_ganancia_cobertura_{n}_anios.jpg":
            curva_ganancia(tasa_bau, k, f_conservar, f_restaurar, n, ecosistema, f"hasta estabilización, {n} años"),
    }
