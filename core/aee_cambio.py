# -*- coding: utf-8 -*-
"""
Cobertura y pérdida de bosque en el AEE, para mapas con el formato de Unergy:

- Cobertura natural del IDEAM 1:100.000.
- Hansen: bosque en 2000 (dosel > umbral) y lo que se perdió de ese bosque por periodo, la misma
  fuente de la tasa BAU de la adicionalidad.

    calcular(zona)  → imágenes (Earth Engine) y tablas
"""
import math

import pandas as pd

from core import aee
from core.contexto import HANSEN_DATASET, TREECOVER_UMBRAL

# Tipos IDEAM que cuentan como cobertura natural (bosque, arbustal, herbazal, vegetación secundaria)
NATURALES = {"Bosque", "Vegetación secundaria y arbustales", "Herbazales y sabanas naturales"}
COLOR_NATURAL, COLOR_NO_NATURAL = "#1b5e20", "#e8e0c8"
PRIMER_ANIO_HANSEN = 2001
COLOR_BOSQUE = "#1a9641"
COLORES_PERIODO = ["#ffffb2", "#fecc5c", "#fd8d3c", "#f03b20", "#bd0026"]


def ultimo_anio_hansen():
    p = HANSEN_DATASET.split("_")
    return int(p[-3]) if len(p) >= 3 and p[-3].isdigit() else 2024


def periodos(ultimo=None):
    """[(desde, hasta)] de cinco años; el último llega hasta el último año de Hansen."""
    ultimo = ultimo or ultimo_anio_hansen()
    out = [(a, a + 4) for a in range(PRIMER_ANIO_HANSEN, ultimo + 1, 5)]
    return [(d, min(h, ultimo)) for d, h in out]


def _thumb(ee, img, geom, ancho):
    x0, y0, x1, y1 = geom.bounds
    return aee.png_ee(ee, img.clip(aee.geom_ee(ee, geom, (x1 - x0) / ancho)), geom.bounds, ancho)


def calcular(zona, ancho=1600):
    ee = aee._ee()
    geom = zona["geom"]
    escala = aee.ESCALA_10M.get(zona["rango"], 20)
    region = aee.geom_ee(ee, geom, escala / 111_000)
    area = ee.Image.pixelArea().divide(10000)
    x0, y0, x1, y1 = geom.bounds
    ancho_m = (x1 - x0) * 111_320 * math.cos(math.radians((y0 + y1) / 2))
    salida = {"bounds": geom.bounds}

    # Hansen: bosque en 2000 y pérdida de ese bosque por periodo. Un píxel de pérdida mide 30 m; a la escala
    # de un AEE de miles de hectáreas se pierde en la imagen, así que en el mapa se engrosa (solo visual).
    ultimo = ultimo_anio_hansen()
    salida["ultimo_hansen"] = ultimo
    h = ee.Image(HANSEN_DATASET)
    bosque = h.select("treecover2000").gt(TREECOVER_UMBRAL)
    loss = h.select("lossyear").updateMask(bosque).updateMask(h.select("lossyear").gt(0))
    periodo = loss.subtract(1).divide(5).floor().add(1).min(len(periodos(ultimo))).toInt()
    radio = max(45, ancho_m / 1250 * 2)
    periodo_vis = periodo.unmask(0).focalMax(radio, "circle", "meters").selfMask()
    pal = COLORES_PERIODO[-len(periodos(ultimo)):]
    img_h = (bosque.selfMask().visualize(palette=[COLOR_BOSQUE])
             .blend(periodo_vis.visualize(min=1, max=len(pal), palette=pal)))
    salida["hansen"] = _thumb(ee, img_h, geom, ancho)
    g = (area.updateMask(bosque).addBands(h.select("lossyear").updateMask(bosque))
         .reduceRegion(ee.Reducer.sum().group(1, "anio"), region, 30, maxPixels=1e11, tileScale=4).getInfo())
    por_anio = {int(x["anio"]): x["sum"] for x in g.get("groups", [])}
    # El bosque 2000 se suma aparte: los píxeles sin pérdida no traen año (lossyear enmascarado) y no
    # aparecen en los grupos.
    b = area.updateMask(bosque).rename("ha").reduceRegion(ee.Reducer.sum(), region, 30, maxPixels=1e11,
                                                          tileScale=4).getInfo()
    salida["bosque_2000_ha"] = round(float(b.get("ha") or 0), 1)
    perd = [{"Año": 2000 + a, "Pérdida de bosque (ha)": round(v, 2)} for a, v in sorted(por_anio.items()) if a > 0]
    salida["tabla_perdida"] = pd.DataFrame(perd, columns=["Año", "Pérdida de bosque (ha)"])
    return salida


def tabla_periodos(c):
    """Pérdida de bosque sumada por periodo de cinco años (la leyenda del mapa)."""
    tp = c.get("tabla_perdida", pd.DataFrame())
    filas = []
    for d, h in periodos(c.get("ultimo_hansen")):
        v = float(tp[(tp["Año"] >= d) & (tp["Año"] <= h)]["Pérdida de bosque (ha)"].sum()) if not tp.empty else 0.0
        filas.append({"Periodo": f"{d}–{h}", "Pérdida de bosque (ha)": round(v, 1)})
    return pd.DataFrame(filas)


def natural_ideam(zona):
    """(% del AEE con cobertura natural según el IDEAM, polígonos naturales)."""
    cob = zona["coberturas"]
    if cob.empty:
        return 0.0, cob
    nat = cob[cob["Tipo"].isin(NATURALES)]
    total = float(cob["ha"].sum()) or 1
    return round(float(nat["ha"].sum()) / total * 100, 1), nat


def resumen_texto(zona, c):
    """Frases para el informe a partir de `calcular`."""
    pct_nat, _ = natural_ideam(zona)
    tp = c.get("tabla_perdida", pd.DataFrame())
    total_perd = float(tp["Pérdida de bosque (ha)"].sum()) if not tp.empty else 0.0
    frases = [f"Según el Mapa de Ecosistemas del IDEAM (1:100.000), el {aee_fmt(pct_nat)} % del AEE tiene "
              "cobertura natural (bosque, arbustal, herbazal o vegetación secundaria)."]
    if c.get("bosque_2000_ha"):
        anios = f"{PRIMER_ANIO_HANSEN}-{c.get('ultimo_hansen', '')}"
        frases.append(f"Según Hansen et al. (2013), en el año 2000 el AEE tenía {aee_fmt(c['bosque_2000_ha'], 0)} ha "
                      f"de bosque (píxeles de 30 m con más del {TREECOVER_UMBRAL} % de dosel arbóreo) y de ese bosque "
                      f"se perdieron {aee_fmt(total_perd, 1)} ha en {anios}.")
        if not tp.empty:
            peor = tp.sort_values("Pérdida de bosque (ha)", ascending=False).iloc[0]
            frases.append(f"El año con más pérdida fue {int(peor['Año'])} ({aee_fmt(peor['Pérdida de bosque (ha)'], 1)} ha).")
    return frases


def aee_fmt(x, dec=1):
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
