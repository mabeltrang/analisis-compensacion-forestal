# -*- coding: utf-8 -*-
"""
Coberturas por densidad de dosel (Google Earth Engine).

Método (el mismo de la fotointerpretación por densidad de copas):
1. Árboles: celdas de 10 m con altura de dosel ≥ 5 m en el mapa global de altura de dosel 2020 de ETH Zürich
   (Lang et al., 2023, Sentinel-2 + GEDI). Las celdas con pérdida de bosque de Hansen en 2021 o después dejan de
   contar como árbol, para no mostrar bosque que ya se taló.
2. Densidad de dosel: % de celdas con árboles en una ventana móvil (por defecto 50 m).
3. Clases por densidad con los cortes de CORINE Land Cover para Colombia: < 10, 10–30, 30–50, 50–70 y ≥ 70 %.
   Agua, zonas urbanas y cultivos se toman de ESA WorldCover.
4. La densidad se interpola a celdas de 3–5 m para que los límites sigan sus curvas; unidad mínima de 0,25 ha
   (mapa 1:10.000).
"""
import io
import math

import geopandas as gpd
import numpy as np
import pandas as pd

ALTURA_DOSEL = "users/nlang/ETH_GlobalCanopyHeight_2020_10m_v1"
HANSEN = "UMD/hansen/global_forest_change_2025_v1_13"
WORLDCOVER = "ESA/WorldCover/v200"
ALTURA_ARBOL_M = 5
ESCALA_M = 10
CORTES = (10, 30, 50, 70)
UMC_HA = 0.25
CLASES = {   # código: (cobertura, criterio, color)
    1: ("Pastos limpios / herbazal", "dosel < 10 %", "#f3e39c"),
    2: ("Pastos con arbolado disperso", "dosel 10–30 %", "#f0a54f"),
    3: ("Pastos arbolados", "dosel 30–50 %", "#c3de7a"),
    4: ("Vegetación secundaria o bosque abierto", "dosel 50–70 %", "#5aae61"),
    5: ("Bosque denso o de galería", "dosel ≥ 70 %", "#1b6b35"),
    6: ("Cultivos", "ESA WorldCover, dosel < 30 %", "#e5a1d0"),
    7: ("Zonas urbanizadas", "ESA WorldCover", "#d7301f"),
    8: ("Agua y áreas húmedas", "ESA WorldCover", "#2c7fb8"),
}
_ESA = {40: 6, 50: 7, 80: 8, 90: 8}
FUENTE = ("Altura de dosel 2020: Lang et al. (2023), ETH Zürich, 10 m · Pérdida de bosque: Hansen et al. (2013) "
          "v1.13 · Agua, urbano y cultivos: ESA WorldCover 2021")


# ── Earth Engine ─────────────────────────────────────────────────────────────
def _pixeles(ee, img, bounds, paso, lado=1500, hilos=4):
    """computePixels de `img` sobre `bounds` (EPSG:4326, píxel de `paso` grados), por bloques."""
    from concurrent.futures import ThreadPoolExecutor
    x0, y0, x1, y1 = bounds
    w, h = math.ceil((x1 - x0) / paso), math.ceil((y1 - y0) / paso)
    bloques = [(c, f, min(lado, w - c), min(lado, h - f)) for f in range(0, h, lado) for c in range(0, w, lado)]

    def pedir(b):
        c, f, bw, bh = b
        return b, ee.data.computePixels({
            "expression": img, "fileFormat": "NUMPY_NDARRAY",
            "grid": {"dimensions": {"width": bw, "height": bh},
                     "affineTransform": {"scaleX": paso, "shearX": 0, "translateX": x0 + c * paso,
                                         "shearY": 0, "scaleY": -paso, "translateY": y1 - f * paso},
                     "crsCode": "EPSG:4326"}})

    salida = None
    with ThreadPoolExecutor(hilos) as ex:
        for (c, f, bw, bh), arr in ex.map(pedir, bloques):
            if salida is None:
                salida = np.zeros((h, w), dtype=arr.dtype)
            salida[f:f + bh, c:c + bw] = arr
    return salida


def capas_gee(geom, escala=ESCALA_M):
    """
    Por celda de `escala` m sobre la caja de `geom` (con margen): altura de dosel 2020 (m), si se taló después de
    2020 (Hansen) y la clase ESA usada (agua, urbano, cultivos). Devuelve (dict de arreglos, transformación afín).
    """
    from rasterio.transform import from_origin
    from core import aee
    ee = aee._ee()
    paso = escala / 111_320
    altura = ee.Image(ALTURA_DOSEL).select(0).unmask(0).min(255).round().toUint8().rename("altura")
    talada = ee.Image(HANSEN).select("lossyear").gte(21).unmask(0).toUint8().rename("talada")
    esa = (ee.ImageCollection(WORLDCOVER).first().select("Map")
           .remap(list(_ESA), list(_ESA.values()), 0).toUint8().rename("esa"))
    x0, y0, x1, y1 = geom.bounds
    m = 6 * paso                                       # margen: la densidad del borde mira también afuera
    arr = _pixeles(ee, altura.addBands(talada).addBands(esa), (x0 - m, y0 - m, x1 + m, y1 + m), paso)
    return {n: np.asarray(arr[n]) for n in ("altura", "talada", "esa")}, from_origin(x0 - m, y1 + m, paso, paso)


# ── Clasificación local ──────────────────────────────────────────────────────
def media_movil(a, r):
    """Media en una ventana cuadrada de (2r+1) celdas por lado (bordes repetidos)."""
    p = np.pad(a.astype("float32"), r, mode="edge")
    s = np.zeros(a.shape, dtype="float32")
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            s += p[dy:dy + a.shape[0], dx:dx + a.shape[1]]
    return s / (2 * r + 1) ** 2


def ampliar(a, f, lineal=True):
    """Remuestrea `a` a celdas `f` veces más pequeñas: interpolación lineal (densidad) o vecino más cercano."""
    if not lineal:
        return np.repeat(np.repeat(a, f, axis=0), f, axis=1)

    def eje(n):
        x = np.clip((np.arange(n * f) + 0.5) / f - 0.5, 0, n - 1)
        i0 = np.floor(x).astype(int)
        return i0, np.minimum(i0 + 1, n - 1), (x - i0).astype("float32")

    a = a.astype("float32")
    y0, y1, wy = eje(a.shape[0])
    filas = a[y0] * (1 - wy)[:, None] + a[y1] * wy[:, None]
    x0, x1, wx = eje(a.shape[1])
    return filas[:, x0] * (1 - wx) + filas[:, x1] * wx


def clasificar(capas, transform, ventana_m=50, altura_min=ALTURA_ARBOL_M, escala=ESCALA_M, umc_ha=UMC_HA):
    """
    Clase de cobertura por celda. La densidad de dosel se interpola a celdas de 3–5 m antes de cortar las clases:
    así los límites siguen las curvas de densidad y no la escalera de los píxeles de 10 m.
    Devuelve (clases, transformación afín de las celdas finas).
    """
    from affine import Affine
    from rasterio import features
    arbol = (capas["altura"] >= altura_min) & (capas["talada"] == 0)
    r = max(1, round((ventana_m / escala - 1) / 2))
    densidad = media_movil(arbol, r) * 100
    f = 5 if densidad.size <= 400_000 else 3 if densidad.size <= 1_500_000 else 2
    densidad = ampliar(densidad, f)
    clase = (np.digitize(densidad, CORTES) + 1).astype("uint8")
    esa = ampliar(capas["esa"], f, lineal=False)
    clase[(esa == 6) & (densidad < 30)] = 6
    clase[esa == 7] = 7
    clase[esa == 8] = 8
    minimo = max(1, math.ceil(umc_ha * 10_000 / (escala / f) ** 2))
    clase = features.sieve(clase, size=minimo, connectivity=4)
    return clase, transform @ Affine.scale(1 / f)


def _chaikin(coords, n=2):
    """Redondea un anillo cerrado cortando sus esquinas (algoritmo de Chaikin)."""
    p = np.asarray(coords)[:-1]
    for _ in range(n):
        q = np.roll(p, -1, axis=0)
        p = np.column_stack([0.75 * p + 0.25 * q, 0.25 * p + 0.75 * q]).reshape(-1, 2)
    return np.vstack([p, p[:1]])


def _redondear(g):
    from shapely.geometry import MultiPolygon, Polygon
    if g.geom_type == "MultiPolygon":
        return MultiPolygon([_redondear(p) for p in g.geoms])
    if g.geom_type != "Polygon" or len(g.exterior.coords) < 4:
        return g
    r = Polygon(_chaikin(g.exterior.coords), [_chaikin(i.coords) for i in g.interiors if len(i.coords) >= 4])
    return r if r.is_valid else r.buffer(0)


def poligonizar(clase, transform, recorte=None):
    """Clases → polígonos recortados al área (columnas «codigo», «Cobertura», «Criterio», «ha»)."""
    from rasterio import features
    from shapely.geometry import shape
    paso = abs(transform.a)
    filas = [(int(v), shape(g)) for g, v in features.shapes(clase, mask=clase > 0, transform=transform,
                                                            connectivity=4)]
    if not filas:
        return gpd.GeoDataFrame({"codigo": [], "Cobertura": [], "Criterio": [], "ha": []}, geometry=[], crs=4326)
    gdf = gpd.GeoDataFrame({"codigo": [c for c, _ in filas]}, geometry=[g for _, g in filas], crs=4326)
    gdf = gdf.dissolve("codigo", as_index=False)
    # tramos cortos antes de redondear: Chaikin corta cada esquina en proporción al tramo, y en un tramo largo
    # abriría huecos entre clases vecinas
    geoms = gdf.geometry.simplify(paso * 1.2, preserve_topology=True).segmentize(paso * 3).map(_redondear)
    if recorte is not None:
        geoms = geoms.intersection(recorte)
    gdf["geometry"] = geoms
    gdf = gdf.explode(index_parts=False)
    gdf = gdf[~gdf.geometry.is_empty & (gdf.geometry.geom_type == "Polygon")].copy()
    gdf["ha"] = gdf.to_crs(gdf.estimate_utm_crs()).area / 10_000
    gdf = gdf[gdf["ha"] >= 0.01]
    gdf["Cobertura"] = gdf["codigo"].map(lambda c: CLASES[c][0])
    gdf["Criterio"] = gdf["codigo"].map(lambda c: CLASES[c][1])
    return gdf.reset_index(drop=True)


def tabla(gdf):
    """Hectáreas y % por clase, en el orden de densidad."""
    if gdf.empty:
        return pd.DataFrame(columns=["Cobertura", "Criterio", "Área (ha)", "%"])
    t = gdf.groupby("codigo")["ha"].sum()
    tot = t.sum()
    filas = [[CLASES[c][0], CLASES[c][1], round(v, 2), round(v / tot * 100, 1)] for c, v in t.sort_index().items()]
    filas.append(["Total", "", round(tot, 2), 100.0])
    return pd.DataFrame(filas, columns=["Cobertura", "Criterio", "Área (ha)", "%"])


def analizar(geom, ventana_m=50, altura_min=ALTURA_ARBOL_M, capas=None):
    """Todo el análisis sobre un polígono: clases, polígonos y tabla (`capas` = capas_gee ya descargadas)."""
    capas, transform = capas or capas_gee(geom)
    clase, fino = clasificar(capas, transform, ventana_m, altura_min)
    gdf = poligonizar(clase, fino, recorte=geom)
    return {"poligonos": gdf, "tabla": tabla(gdf), "geom": geom, "ventana_m": ventana_m, "altura_min": altura_min}


# ── Comparación con una clasificación de referencia (p. ej. fotointerpretación a 0,5 m) ──
_PALABRAS = [(5, ("denso", "galer", "≥70", ">=70", ">70", "70-100", "70–100")),
             (4, ("50-70", "50–70", "secundaria", "abierto")),
             (3, ("30-50", "30–50", "arbolados")),
             (2, ("10-30", "10–30", "disperso")),
             (1, ("<10", "< 10", "0-10", "0–10", "herbazal", "limpio", "sin dosel"))]


def codigo_de_texto(v):
    """Clase de densidad (1–5) a partir de un texto como «10–30 %» o «Pastos arbolados»; None si no se reconoce."""
    t = str(v).lower().replace(" ", "").replace("%", "")
    for c, claves in _PALABRAS:
        if any(k.replace(" ", "") in t for k in claves):
            return c
    return None


def preparar_referencia(gdf):
    """Elige la columna que mejor describe la clase de densidad y devuelve (GeoDataFrame con «codigo», columna)."""
    mejor, n_mejor = None, 0
    for col in gdf.columns:
        if col == "geometry":
            continue
        n = gdf[col].map(codigo_de_texto).notna().sum()
        if n > n_mejor:
            mejor, n_mejor = col, n
    if mejor is None:
        raise ValueError("No encontré una columna con las clases de densidad de dosel (p. ej. «10–30 %»).")
    ref = gdf.assign(codigo=gdf[mejor].map(codigo_de_texto)).dropna(subset=["codigo"])
    ref["codigo"] = ref["codigo"].astype(int)
    return ref[["codigo", "geometry"]].to_crs(4326), mejor


def comparar(resultado, referencia):
    """Concordancia por área entre el resultado y la referencia (solo clases 1–5, donde ambos tienen dato)."""
    pol = resultado["poligonos"]
    pol = pol[pol["codigo"] <= 5]
    utm = referencia.estimate_utm_crs()
    cruce = gpd.overlay(referencia.to_crs(utm), pol[["codigo", "geometry"]].to_crs(utm), how="intersection",
                        keep_geom_type=True)
    cruce["ha"] = cruce.area / 10_000
    total = cruce["ha"].sum()
    if total == 0:
        return {"total": 0, "exacta": 0, "vecina": 0, "matriz": pd.DataFrame()}
    igual = cruce.loc[cruce["codigo_1"] == cruce["codigo_2"], "ha"].sum()
    vecina = cruce.loc[(cruce["codigo_1"] - cruce["codigo_2"]).abs() <= 1, "ha"].sum()
    nombres = {c: CLASES[c][1] for c in range(1, 6)}
    m = cruce.pivot_table(index="codigo_1", columns="codigo_2", values="ha", aggfunc="sum", fill_value=0)
    m = m.reindex(index=range(1, 6), columns=range(1, 6), fill_value=0).round(2)
    m.index = [f"Referencia {nombres[c]}" for c in m.index]
    m.columns = [f"Dosel GEE {nombres[c]}" for c in m.columns]
    return {"total": total, "exacta": igual / total * 100, "vecina": vecina / total * 100, "matriz": m}


# ── Salidas ──────────────────────────────────────────────────────────────────
def mapa(resultado, titulo="Coberturas por densidad de dosel"):
    """PNG sobre imagen satelital (Esri World Imagery, solo de fondo)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    gdf, geom = resultado["poligonos"], resultado["geom"]
    fig, ax = plt.subplots(figsize=(9, 8))
    for c, d in gdf.groupby("codigo"):
        d.plot(ax=ax, color=CLASES[c][2], alpha=0.6, edgecolor=CLASES[c][2], linewidth=0.6, zorder=3)
    gpd.GeoSeries([geom], crs=4326).boundary.plot(ax=ax, color="white", linewidth=1.4, zorder=4)
    x0, y0, x1, y1 = geom.bounds
    m = max(x1 - x0, y1 - y0) * 0.05
    ax.set_xlim(x0 - m, x1 + m)
    ax.set_ylim(y0 - m, y1 + m)
    ax.set_aspect("equal")
    try:
        import contextily as cx
        cx.add_basemap(ax, crs="EPSG:4326", source=cx.providers.Esri.WorldImagery, attribution_size=5, zorder=0)
    except Exception:
        ax.grid(alpha=0.25)
    presentes = sorted(gdf["codigo"].unique()) if not gdf.empty else []
    ax.legend(handles=[Patch(color=CLASES[c][2], label=f"{CLASES[c][0]} ({CLASES[c][1]})") for c in presentes],
              loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=7, frameon=False)
    ax.set_title(f"{titulo}\nÁrboles ≥ {resultado.get('altura_min', ALTURA_ARBOL_M)} m · ventana de "
                 f"{resultado['ventana_m']} m · unidad mínima {UMC_HA:g} ha".replace(".", ","),
                 fontsize=10, fontweight="bold")
    ax.tick_params(labelsize=6)
    ax.ticklabel_format(useOffset=False, style="plain")
    ax.set_xlabel("Longitud (°)", fontsize=7)
    ax.set_ylabel("Latitud (°)", fontsize=7)
    fig.text(0.01, 0.01, FUENTE, fontsize=5.5, color="#555")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=200, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _kml_color(hex_rgb, alfa):
    h = hex_rgb.lstrip("#")
    return f"{alfa:02x}{h[4:6]}{h[2:4]}{h[0:2]}"


def kmz(resultado, nombre="Coberturas por densidad de dosel"):
    """KMZ con los polígonos semitransparentes, una carpeta por clase."""
    import zipfile
    from html import escape
    from core.aee_salidas import _carpeta, _pm
    gdf = resultado["poligonos"]
    estilos = [f'<Style id="d{c}"><LineStyle><color>{_kml_color(col, 255)}</color><width>0.8</width></LineStyle>'
               f'<PolyStyle><color>{_kml_color(col, 150)}</color></PolyStyle></Style>'
               for c, (_, _, col) in CLASES.items()]
    estilos.append('<Style id="area"><LineStyle><color>ffffffff</color><width>2.5</width></LineStyle>'
                   '<PolyStyle><fill>0</fill></PolyStyle></Style>')
    carpetas = [_carpeta("Área analizada", [_pm("Área analizada", resultado["geom"], "area")])]
    for c, d in gdf.groupby("codigo"):
        nom, crit, _ = CLASES[c]
        carpetas.append(_carpeta(f"{nom} · {crit} ({d['ha'].sum():.2f} ha)".replace(".", ","), [
            _pm(nom, g, f"d{c}", f"{escape(nom)}<br>{escape(crit)}<br>Área: {ha:.2f} ha".replace(".", ",")
                + f"<br><small>{escape(FUENTE)}</small>") for g, ha in zip(d.geometry, d["ha"])], abierta=True))
    doc = ('<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
           f"<name>{escape(nombre)}</name>" + "".join(estilos) + "".join(carpetas) + "</Document></kml>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("doc.kml", doc.encode("utf-8"))
    return buf.getvalue()
