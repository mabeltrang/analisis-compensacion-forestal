# -*- coding: utf-8 -*-
"""
Cambio de coberturas en el AEE: Esri Land Cover 10 m por año, cobertura natural
del IDEAM 1:100.000 y Hansen (dosel en 2000 y pérdida por año, la misma fuente
de la tasa BAU de la adicionalidad).

    calcular(zona)  → imágenes y tablas (Earth Engine)
    figura(...)     → panel 2 × 3 como la comparación del informe
"""
import io
import math

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
import pandas as pd

from core import aee
from core.contexto import HANSEN_DATASET, TREECOVER_UMBRAL

ESRI = "projects/sat-io/open-datasets/landcover/ESRI_Global-LULC_10m_TS"
CLASES_ESRI = {
    1: ("Agua", "#1A5BAB"), 2: ("Árboles", "#358221"), 4: ("Vegetación inundada", "#87D19E"),
    5: ("Cultivos", "#FFDB5C"), 7: ("Área construida", "#ED022A"), 8: ("Suelo desnudo", "#A59B8F"),
    9: ("Nieve", "#F2FAFF"), 10: ("Nubes", "#C8C8C8"), 11: ("Pastizal/matorral", "#C0B34B"),
}
ANIOS_ESRI = (2017, 2022, 2024)
# Tipos IDEAM que cuentan como cobertura natural (bosque, arbustal, herbazal, vegetación secundaria)
NATURALES = {"Bosque", "Vegetación secundaria y arbustales", "Herbazales y sabanas naturales"}
PRIMER_ANIO_HANSEN = 2001


def _thumb(ee, img, geom, ancho):
    import requests
    x0, y0, x1, y1 = geom.bounds
    url = img.clip(aee.geom_ee(ee, geom, (x1 - x0) / ancho)).getThumbURL(
        {"region": ee.Geometry.Rectangle([x0, y0, x1, y1], None, False), "dimensions": ancho,
         "format": "png", "crs": "EPSG:4326"})
    r = requests.get(url, timeout=180)
    r.raise_for_status()
    return r.content


def _anios_esri(ee, region, pedidos):
    """Años pedidos que tiene la colección de Esri sobre la zona (si falta uno, el más cercano)."""
    col = ee.ImageCollection(ESRI).filterBounds(region)
    candidatos = list(range(2017, 2027))
    n = ee.Dictionary.fromLists([str(a) for a in candidatos],
                                [col.filterDate(f"{a}-01-01", f"{a}-12-31").size() for a in candidatos]).getInfo()
    disp = [a for a in candidatos if n.get(str(a), 0) > 0]
    if not disp:
        return []
    return sorted({min(disp, key=lambda d: abs(d - a)) for a in pedidos})


def _esri(ee, anio):
    return (ee.ImageCollection(ESRI).filterDate(f"{anio}-01-01", f"{anio}-12-31").mosaic()
            .select(0).rename("clase"))


def calcular(zona, anios=ANIOS_ESRI, ancho=1200):
    ee = aee._ee()
    geom = zona["geom"]
    escala = aee.ESCALA_10M.get(zona["rango"], 20)
    region = aee.geom_ee(ee, geom, escala / 111_000)
    area = ee.Image.pixelArea().divide(10000)
    salida = {"bounds": geom.bounds, "esri": {}, "avisos": []}

    # Esri 10 m por año
    clases = sorted(CLASES_ESRI)
    filas = {}
    for anio in _anios_esri(ee, region, anios):
        img = _esri(ee, anio)
        vis = img.remap(clases, list(range(len(clases)))).visualize(
            min=0, max=len(clases) - 1, palette=[CLASES_ESRI[c][1] for c in clases])
        salida["esri"][anio] = _thumb(ee, vis, geom, ancho)
        g = area.addBands(img).reduceRegion(ee.Reducer.sum().group(1, "clase"), region, escala,
                                            maxPixels=1e11, tileScale=4).getInfo()
        filas[anio] = {CLASES_ESRI.get(int(x["clase"]), (str(x["clase"]),))[0]: x["sum"]
                       for x in g.get("groups", [])}
    t = pd.DataFrame(filas).fillna(0).round(1)
    if not t.empty:
        t.index.name = "Clase Esri 10 m"
        t.columns = [f"{c} (ha)" for c in t.columns]
        if t.shape[1] > 1:
            t["Cambio (ha)"] = (t.iloc[:, -1] - t.iloc[:, 0]).round(1)
        t = t.reset_index()
    salida["tabla_esri"] = t

    # Hansen: dosel en 2000 y pérdida por año (solo donde había bosque, como en la tasa BAU)
    h = ee.Image(HANSEN_DATASET)
    dosel = h.select("treecover2000")
    salida["treecover"] = _thumb(ee, dosel.updateMask(dosel.gt(0)).visualize(
        min=0, max=100, palette=["#f7fcf5", "#c7e9c0", "#74c476", "#238b45", "#00441b"]), geom, ancho)
    perdida = h.select("lossyear").updateMask(h.select("lossyear").gt(0))
    ultimo = int(HANSEN_DATASET.split("_")[-3]) if HANSEN_DATASET.split("_")[-3].isdigit() else 2024
    salida["ultimo_hansen"] = ultimo
    salida["lossyear"] = _thumb(ee, perdida.visualize(min=1, max=ultimo - 2000, palette=[
        "#0d0887", "#6a00a8", "#b12a90", "#e16462", "#fca636", "#f0f921"]), geom, ancho)
    bosque = dosel.gt(TREECOVER_UMBRAL)
    g = (area.updateMask(bosque).addBands(h.select("lossyear").updateMask(bosque))
         .reduceRegion(ee.Reducer.sum().group(1, "anio"), region, 30, maxPixels=1e11, tileScale=4).getInfo())
    por_anio = {int(x["anio"]): x["sum"] for x in g.get("groups", [])}
    salida["bosque_2000_ha"] = round(sum(por_anio.values()), 1)
    perd = [{"Año": 2000 + a, "Pérdida de bosque (ha)": round(v, 2)} for a, v in sorted(por_anio.items()) if a > 0]
    salida["tabla_perdida"] = pd.DataFrame(perd, columns=["Año", "Pérdida de bosque (ha)"])
    return salida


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
        frases.append(f"Hansen et al. (2013) registra {aee_fmt(c['bosque_2000_ha'], 0)} ha con dosel mayor a "
                      f"{TREECOVER_UMBRAL} % en el año 2000 y una pérdida de {aee_fmt(total_perd, 1)} ha en "
                      f"{anios} dentro del AEE.")
        if not tp.empty:
            peor = tp.sort_values("Pérdida de bosque (ha)", ascending=False).iloc[0]
            frases.append(f"El año con más pérdida fue {int(peor['Año'])} ({aee_fmt(peor['Pérdida de bosque (ha)'], 1)} ha).")
    te = c.get("tabla_esri", pd.DataFrame())
    if not te.empty and "Cambio (ha)" in te.columns:
        arb = te[te["Clase Esri 10 m"] == "Árboles"]
        if not arb.empty:
            cols = [x for x in te.columns if x.endswith("(ha)") and x != "Cambio (ha)"]
            a0, a1 = cols[0].split()[0], cols[-1].split()[0]
            cambio = float(arb["Cambio (ha)"].iloc[0])
            frases.append(f"Con Esri Land Cover (10 m), el área de árboles pasó de {aee_fmt(arb[cols[0]].iloc[0], 0)} "
                          f"ha en {a0} a {aee_fmt(arb[cols[-1]].iloc[0], 0)} ha en {a1} "
                          f"({'+' if cambio >= 0 else ''}{aee_fmt(cambio, 0)} ha).")
    return frases


def aee_fmt(x, dec=1):
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def figura(res, rango, c, titulo=""):
    """Panel 2 × 3: Esri por año, IDEAM natural, Hansen dosel 2000 y pérdida por año."""
    z = res["zonas"][rango]
    x0, y0, x1, y1 = c["bounds"]
    ext = (x0, x1, y0, y1)
    cx, cy = res["geom"].centroid.x, res["geom"].centroid.y
    asp = 1 / math.cos(math.radians((y0 + y1) / 2))
    fig, ejes = plt.subplots(2, 3, figsize=(15, 12.5))
    fig.subplots_adjust(left=0.02, right=0.98, top=0.92, bottom=0.12, wspace=0.08, hspace=0.30)
    fig.suptitle(titulo or f"AEE {rango} (~{aee_fmt(z['ha'], 0)} ha) · círculo magenta = proyecto",
                 fontsize=14, y=0.975)

    def marco(ax, sub):
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        ax.set_aspect(asp, adjustable="box")
        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title(sub, fontsize=11)
        ax.plot(cx, cy, "o", ms=13, mfc="none", mec="#ff00ff", mew=2.5, zorder=9)

    anios = sorted(c["esri"])[:3]
    for i in range(3):
        ax = ejes[0][i]
        if i < len(anios):
            ax.imshow(plt.imread(io.BytesIO(c["esri"][anios[i]])), extent=ext, interpolation="nearest")
            marco(ax, f"Esri 10 m · {anios[i]}")
        else:
            ax.axis("off")
    presentes = set(c["tabla_esri"]["Clase Esri 10 m"]) if not c["tabla_esri"].empty else set()
    fig.legend(handles=[Patch(color=col, label=n) for n, col in CLASES_ESRI.values() if n in presentes],
               loc="center", bbox_to_anchor=(0.5, 0.515), ncol=5, fontsize=9, frameon=False)

    ax = ejes[1][0]
    pct, nat = natural_ideam(z)
    gpd.GeoSeries([z["geom"]], crs=4326).plot(ax=ax, color="#e8e0c8", lw=0)
    if not nat.empty:
        nat.plot(ax=ax, color="#1b5e20", lw=0)
    marco(ax, f"IDEAM (1:100.000) · cobertura natural = {aee_fmt(pct)} %")
    ax.legend(handles=[Patch(color="#1b5e20", label="Natural (bosque, arbustal, herbazal, veg. secundaria)"),
                       Patch(color="#e8e0c8", label="No natural")],
              loc="upper left", bbox_to_anchor=(-0.05, -0.01), fontsize=8.5, frameon=False)

    ax = ejes[1][1]
    ax.imshow(plt.imread(io.BytesIO(c["treecover"])), extent=ext, interpolation="nearest")
    marco(ax, "Hansen · cobertura arbórea 2000 (% de dosel)")

    ax = ejes[1][2]
    gpd.GeoSeries([z["geom"]], crs=4326).plot(ax=ax, color="#efefef", lw=0)
    ax.imshow(plt.imread(io.BytesIO(c["lossyear"])), extent=ext, interpolation="nearest")
    ultimo = c.get("ultimo_hansen", 2024)
    marco(ax, f"Hansen · pérdida arbórea {PRIMER_ANIO_HANSEN}–{ultimo} (año)")
    sm = plt.cm.ScalarMappable(cmap="plasma", norm=plt.Normalize(PRIMER_ANIO_HANSEN, ultimo))
    p = ax.get_position()
    cb = fig.colorbar(sm, cax=fig.add_axes([p.x0, 0.075, p.width, 0.015]), orientation="horizontal")
    cb.set_label("Año de pérdida", fontsize=9)
    cb.ax.tick_params(labelsize=8)
    fig.text(0.5, 0.01, "Fuentes: Esri Land Cover 10 m (Impact Observatory, Sentinel-2) · Mapa de Ecosistemas "
             "IDEAM 2017 · Hansen et al. (2013) Global Forest Change", ha="center", fontsize=8, color="#555")
    buf = io.BytesIO()
    fig.savefig(buf, format="jpg", dpi=150, pil_kwargs={"quality": 90})
    plt.close(fig)
    return buf.getvalue()
