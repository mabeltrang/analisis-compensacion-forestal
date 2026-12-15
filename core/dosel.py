# -*- coding: utf-8 -*-
"""
Coberturas por densidad de dosel (Google Earth Engine).

Método (el mismo de la fotointerpretación por densidad de copas, con la fracción de copa medida por satélite):
1. Imagen: Sentinel-2 sin nubes (Cloud Score+), noviembre de 2023 a marzo de 2026, en una época del año (EPOCAS):
   por defecto el NDVI del percentil 25 de enero a marzo (el momento más seco). Con puntos de control, la app compara
   las épocas y usa la que mejor explica la copa anotada en los potreros.
2. Fracción de copa de cada celda de 10 m por mezcla lineal del NDVI entre dos extremos: pasto sin árboles y copa
   cerrada. Las celdas se separan en pasto y copa (umbral de Otsu); el pasto es la mediana del grupo bajo y la copa
   el percentil 90 del alto. Se pueden fijar a mano para calibrar.
3. Densidad de dosel: fracción media de copa en una ventana móvil (por defecto 50 m).
4. Clases de la leyenda CORINE Land Cover adaptada para Colombia (IDEAM, 2010), por su % de cobertura arbórea:
   2.3.1 Pastos limpios (pastos > 70 %, es decir, árboles < 30 %), 2.3.2 Pastos arbolados (árboles 30–50 %),
   3.1.2 Bosque abierto (dosel 30–70 %; aquí 50–70 %, porque de 30 a 50 % en potrero es pasto arbolado) y
   3.1.1 Bosque denso (dosel > 70 %).
   Agua, zonas urbanas y cultivos se toman de ESA WorldCover.
5. Reglas de bosque: una mancha de dosel ≥ 50 % solo es bosque si mide 1 ha o más (definición de bosque del
   IDEAM); si es más pequeña, es parte de los pastos arbolados. Si toca un drenaje (IGAC subido por el usuario o
   MERIT Hydro), es bosque de galería y ripario.
6. La densidad se interpola a celdas de 2–5 m para que los límites sigan sus curvas; unidad mínima de 0,25 ha
   (mapa 1:10.000).
"""
import io
import math
import os

import geopandas as gpd
import numpy as np
import pandas as pd

S2 = "COPERNICUS/S2_SR_HARMONIZED"
CLOUD_SCORE = "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"
WORLDCOVER = "ESA/WorldCover/v200"
PERIODO = ("2023-11-01", "2026-04-01")
# Épocas de imagen: meses (con vuelta de año si el inicial es mayor), percentil del NDVI por celda y textos
EPOCAS = {
    "seca_p25": {"meses": (1, 3), "percentil": 25, "nombre": "Pico de la seca (ene–mar, NDVI percentil 25)",
                 "texto": "el momento más seco de enero a marzo (percentil 25 del NDVI)"},
    "seca": {"meses": (1, 3), "percentil": 50, "nombre": "Época seca (ene–mar, mediana)",
             "texto": "la mediana de enero a marzo"},
    "dic_ene": {"meses": (12, 1), "percentil": 50, "nombre": "Inicio de la seca (dic–ene, mediana)",
                "texto": "la mediana de diciembre y enero (inicio de la seca: el pasto se seca y los árboles conservan "
                         "las hojas)"},
    "nov_dic": {"meses": (11, 12), "percentil": 50, "nombre": "Fin de lluvias (nov–dic, mediana)",
                "texto": "la mediana de noviembre y diciembre (fin de las lluvias)"},
    "anual": {"meses": (1, 12), "percentil": 50, "nombre": "Todo el año (mediana)",
              "texto": "la mediana de todo el año"},
}
EPOCA = "seca_p25"
MARGEN_CELDAS = 30                                   # 300 m alrededor: entra a los percentiles del NDVI
NDVI_LIMITES_PASTO = (0.10, 0.50)
NDVI_LIMITES_COPA = (0.65, 0.92)
MERIT = "MERIT/Hydro/v1_0_1"
BOSQUE_MIN_HA = 1.0          # IDEAM: bosque natural con área mínima de 1 ha, dosel ≥ 30 % y altura ≥ 5 m
UPA_MIN_KM2 = 1.0            # cuenca mínima para que MERIT Hydro marque un drenaje
DRENAJE_BUFFER_M = 30        # franja a cada lado de un drenaje del IGAC
ESCALA_M = 10
CORTES = (30, 50, 70)
UMBRAL_ARBOLADO = 30         # CLC Colombia: pastos arbolados desde 30 % de árboles (ajustable como criterio del estudio)
_CLASE_POR_TRAMO = np.array([1, 3, 4, 5], dtype="uint8")     # < 30, 30–50, 50–70, ≥ 70 %
UMC_HA = 0.25
CLASES = {   # código: (cobertura, criterio, color)
    1: ("2.3.1 Pastos limpios", "árboles < 30 %", "#f3e39c"),
    3: ("2.3.2 Pastos arbolados", "árboles 30–50 %", "#c3de7a"),
    4: ("3.1.2 Bosque abierto", "dosel 50–70 %, mancha ≥ 1 ha", "#5aae61"),
    5: ("3.1.1 Bosque denso", "dosel ≥ 70 %, mancha ≥ 1 ha", "#1b6b35"),
    9: ("3.1.4 Bosque de galería y ripario", "dosel ≥ 50 %, mancha ≥ 1 ha junto a un drenaje", "#00695c"),
    6: ("2.1–2.2 Cultivos", "ESA WorldCover, árboles < 30 %", "#e5a1d0"),
    7: ("1.1 Zonas urbanizadas", "ESA WorldCover", "#d7301f"),
    8: ("4.1 Áreas húmedas y 5.1 aguas continentales", "ESA WorldCover", "#2c7fb8"),
}
ORDEN = [1, 3, 4, 5, 9, 6, 7, 8]
_ESA = {40: 6, 50: 7, 80: 8, 90: 8}
FUENTE = ("Fracción de copa: Sentinel-2 (ESA Copernicus), NDVI {epoca}, nov 2023–mar 2026, 10 m, nubes con "
          "Cloud Score+ · Agua, urbano y cultivos: ESA WorldCover 2021 · Drenajes: MERIT Hydro (Yamazaki et al., 2019) "
          "o IGAC")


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


def fuente(epoca=EPOCA):
    return FUENTE.format(epoca=EPOCAS[epoca]["nombre"].lower())


def _coleccion_s2(ee, region, epoca=EPOCA):
    mes0, mes1 = EPOCAS[epoca]["meses"]
    return (ee.ImageCollection(S2).filterBounds(region).filterDate(*PERIODO)
            .filter(ee.Filter.calendarRange(mes0, mes1, "month"))
            .linkCollection(ee.ImageCollection(CLOUD_SCORE), ["cs_cdf"])
            .map(lambda im: im.updateMask(im.select("cs_cdf").gte(0.6))))


def _ndvi_seco(ee, col, epoca=EPOCA):
    """NDVI por celda en la época (percentil de la época: 25 = el momento más seco), entre 0 y 1."""
    return (col.map(lambda im: im.normalizedDifference(["B8", "B4"]).rename("ndvi"))
            .reduce(ee.Reducer.percentile([EPOCAS[epoca]["percentil"]])).max(0).rename("ndvi"))


def capas_gee(geom, escala=ESCALA_M, epoca=EPOCA):
    """
    Por celda de `escala` m sobre la caja de `geom` (con margen): NDVI de época seca ×250, color natural (r, g, b),
    la clase ESA usada (agua, urbano, cultivos) y el área de drenaje de MERIT Hydro (km² ×10). Devuelve (dict de arreglos, transformación afín).
    """
    from rasterio.transform import from_origin
    from core import aee
    ee = aee._ee()
    paso = escala / 111_320
    x0, y0, x1, y1 = geom.bounds
    m = MARGEN_CELDAS * paso
    caja = ee.Geometry.Rectangle([x0 - m, y0 - m, x1 + m, y1 + m])
    col = _coleccion_s2(ee, caja, epoca)
    s2 = col.select(["B2", "B3", "B4", "B8"]).median()
    ndvi = _ndvi_seco(ee, col, epoca).multiply(250).round().unmask(0).toUint8().rename("ndvi")
    upa = ee.Image(MERIT).select("upa").multiply(10).round().min(65535).unmask(0).toUint16().rename("upa")
    rgb = (s2.select(["B4", "B3", "B2"], ["r", "g", "b"]).divide(1800).pow(0.8).multiply(255).min(255).round()
           .unmask(0).toUint8())
    esa = (ee.ImageCollection(WORLDCOVER).first().select("Map")
           .remap(list(_ESA), list(_ESA.values()), 0).toUint8().rename("esa"))
    arr = _pixeles(ee, ndvi.addBands(rgb).addBands(esa).addBands(upa), (x0 - m, y0 - m, x1 + m, y1 + m), paso)
    capas = {n: np.asarray(arr[n]) for n in ("ndvi", "r", "g", "b", "esa", "upa")}
    return capas, from_origin(x0 - m, y1 + m, paso, paso)


# ── Clasificación local ──────────────────────────────────────────────────────
def media_movil(a, r):
    """Media en una ventana cuadrada de (2r+1) celdas por lado (bordes repetidos), con sumas acumuladas."""
    k = 2 * r + 1
    p = np.pad(a.astype("float64"), r, mode="edge")
    c = np.zeros((p.shape[0] + 1, p.shape[1] + 1))
    c[1:, 1:] = p.cumsum(0).cumsum(1)
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return (s / k ** 2).astype("float32")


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


# Definiciones de la leyenda CORINE Land Cover adaptada para Colombia (IDEAM, 2010), resumidas, y cómo las aplica la
# app. Lo que la imagen no puede medir queda dicho, para que se verifique en campo.
HOMOLOGACION = [
    ("2.3.1 Pastos limpios",
     "Pastos con cubrimiento mayor al 70 %; el manejo impide el desarrollo de otras coberturas.",
     "Fracción de copa < 30 % en la ventana (el pasto cubre más del 70 %).",
     "No separa pastos enmalezados o enrastrojados (2.3.3): arbustos y rastrojo bajo se leen como pasto o como copa."),
    ("2.3.2 Pastos arbolados",
     "Potreros con árboles de más de 5 m distribuidos en forma dispersa; los árboles cubren más del 30 % y menos del "
     "50 % del área.",
     "Fracción de copa entre 30 y 50 %.",
     "No mide la altura: asume que la copa leída es de árboles de más de 5 m."),
    ("3.1.2 Bosque abierto",
     "Comunidad dominada por árboles, con dosel discontinuo de más de 5 m que cubre entre el 30 y el 70 % de la "
     "unidad.",
     f"Fracción de copa entre 50 y 70 % en una mancha de al menos {BOSQUE_MIN_HA:g} ha (de 30 a 50 % en un potrero "
     "se toma como pasto arbolado).",
     "No mide la altura ni distingue vegetación secundaria (3.2.3), que exige saber el estado sucesional."),
    ("3.1.1 Bosque denso",
     "Comunidad dominada por árboles con dosel más o menos continuo que cubre más del 70 % de la unidad, de más de "
     "5 m de altura.",
     f"Fracción de copa de 70 % o más en una mancha de al menos {BOSQUE_MIN_HA:g} ha (definición de bosque del "
     "IDEAM: área mínima 1 ha).",
     "No mide la altura ni el grado de intervención (bosque fragmentado, 3.1.3)."),
    ("3.1.4 Bosque de galería y ripario",
     "Vegetación arbórea en las márgenes de cursos de agua permanentes o temporales; limitada en amplitud porque "
     "bordea los drenajes.",
     f"Mancha de bosque (copa de 50 % o más, al menos {BOSQUE_MIN_HA:g} ha) que toca un drenaje del IGAC o de MERIT "
     "Hydro.",
     "Con MERIT Hydro (90 m) el cauce es aproximado y las quebradas pequeñas pueden faltar; la capa del IGAC es "
     "mejor."),
]


def tabla_homologacion():
    return pd.DataFrame(HOMOLOGACION, columns=["Cobertura CLC Colombia", "Definición (IDEAM, 2010)",
                                               "Cómo la aplica la app", "Lo que no puede verificar"])


def umbral_otsu(v, bins=100):
    """Umbral que mejor separa dos grupos de valores (Otsu, 1979): aquí, celdas de pasto y celdas de copa."""
    hist, bordes = np.histogram(v, bins=bins, range=(0, 1))
    centros = (bordes[:-1] + bordes[1:]) / 2
    w0 = np.cumsum(hist)
    w1 = w0[-1] - w0
    m0 = np.cumsum(hist * centros) / np.maximum(w0, 1)
    m1 = (np.sum(hist * centros) - np.cumsum(hist * centros)) / np.maximum(w1, 1)
    return float(centros[np.argmax(w0 * w1 * (m0 - m1) ** 2)])


def extremos_ndvi(capas, ndvi_pasto=None, ndvi_copa=None):
    """
    NDVI de pasto sin árboles y de copa cerrada. Las celdas de la zona se separan en dos grupos (Otsu): el pasto es
    la mediana del grupo bajo (el potrero típico, no el suelo pelado) y la copa cerrada el percentil 90 del grupo
    alto. Dentro de límites razonables; se pueden fijar a mano.
    """
    v = capas["ndvi"][capas["ndvi"] > 0] / 250
    if v.size:
        u = umbral_otsu(v)
        bajo, alto = v[v < u], v[v >= u]
        p_pasto = np.median(bajo) if bajo.size else 0.3
        p_copa = np.percentile(alto, 90) if alto.size else 0.85
    else:
        p_pasto, p_copa = 0.3, 0.85
    pasto = ndvi_pasto or float(np.clip(p_pasto, *NDVI_LIMITES_PASTO))
    copa = ndvi_copa or float(np.clip(p_copa, *NDVI_LIMITES_COPA))
    if copa - pasto < 0.15:
        copa = pasto + 0.15
    return round(pasto, 2), round(copa, 2)


def fraccion_copa(capas, ndvi_pasto, ndvi_copa):
    """Fracción de copa (0–1) por celda, por mezcla lineal del NDVI entre los dos extremos."""
    return np.clip((capas["ndvi"] / 250 - ndvi_pasto) / (ndvi_copa - ndvi_pasto), 0, 1).astype("float32")


def drenajes_merit(capas, transform, upa_min_km2=UPA_MIN_KM2):
    """Celdas de MERIT Hydro (90 m) con cuenca ≥ `upa_min_km2`, como polígonos (franja de ~90 m sobre el cauce)."""
    from rasterio import features
    from shapely.geometry import shape
    from shapely.ops import unary_union
    if "upa" not in capas:
        return None
    m = (capas["upa"] >= upa_min_km2 * 10).astype("uint8")
    if not m.any():
        return None
    return unary_union([shape(g) for g, v in features.shapes(m, mask=m > 0, transform=transform)])


def drenajes_de_lineas(gdf, buffer_m=DRENAJE_BUFFER_M):
    """Drenajes del IGAC (líneas o polígonos) → franja de `buffer_m` a cada lado."""
    from shapely.ops import unary_union
    return unary_union(list(gdf.to_crs(4326).geometry)).buffer(buffer_m / 111_320)


def _reglas_de_bosque(clase, t_fino, celda_m, drenajes=None):
    """
    Manchas de dosel ≥ 50 % (clases 4 y 5): menos de 1 ha pasan a pastos arbolados (3); las que tocan un drenaje
    pasan a bosque de galería y ripario (9).
    """
    from rasterio import features
    from shapely.geometry import shape
    monte = (clase == 4) | (clase == 5)
    if not monte.any():
        return clase
    minimo = max(1, math.ceil(BOSQUE_MIN_HA * 10_000 / celda_m ** 2))
    tamiz = features.sieve(np.where(monte, 1, 2).astype("uint8"), size=minimo, connectivity=8)
    clase[monte & (tamiz == 2)] = 3
    monte = (clase == 4) | (clase == 5)
    if drenajes is None or drenajes.is_empty or not monte.any():
        return clase
    manchas = [shape(g) for g, _ in features.shapes(monte.astype("uint8"), mask=monte, transform=t_fino,
                                                     connectivity=8)]
    junto = [g for g in manchas if g.intersects(drenajes)]
    if junto:
        cerca = features.rasterize(junto, out_shape=clase.shape, transform=t_fino, fill=0, default_value=1,
                                   dtype="uint8").astype(bool)
        clase[cerca & monte] = 9
    return clase


def criterio(c, umbral=UMBRAL_ARBOLADO):
    """Texto del criterio de la clase, con el umbral de pastos arbolados usado."""
    u = f"{umbral:g}"
    return {1: f"árboles < {u} %", 3: f"árboles {u}–50 %", 6: f"ESA WorldCover, árboles < {u} %"}.get(c, CLASES[c][1])


def clasificar(capas, transform, ventana_m=50, extremos=None, escala=ESCALA_M, umc_ha=UMC_HA, drenajes=None,
               umbral=UMBRAL_ARBOLADO):
    """
    Clase de cobertura por celda. La densidad de dosel se interpola a celdas de 3–5 m antes de cortar las clases:
    así los límites siguen las curvas de densidad y no la escalera de los píxeles de 10 m.
    Devuelve (clases, transformación afín de las celdas finas).
    """
    from affine import Affine
    from rasterio import features
    extremos = extremos or extremos_ndvi(capas)
    r = max(1, round((ventana_m / escala - 1) / 2))
    densidad = media_movil(fraccion_copa(capas, *extremos), r) * 100
    f = 5 if densidad.size <= 400_000 else 3 if densidad.size <= 1_500_000 else 2
    densidad = ampliar(densidad, f)
    clase = _CLASE_POR_TRAMO[np.digitize(densidad, (umbral,) + CORTES[1:])]
    esa = ampliar(capas["esa"], f, lineal=False)
    clase[(esa == 6) & (densidad < umbral)] = 6
    clase[esa == 7] = 7
    clase[esa == 8] = 8
    minimo = max(1, math.ceil(umc_ha * 10_000 / (escala / f) ** 2))
    clase = features.sieve(clase, size=minimo, connectivity=4)
    fino = transform @ Affine.scale(1 / f)
    return _reglas_de_bosque(clase, fino, escala / f, drenajes), fino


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


def poligonizar(clase, transform, recorte=None, umbral=UMBRAL_ARBOLADO):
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
    gdf["Criterio"] = gdf["codigo"].map(lambda c: criterio(c, umbral))
    return gdf.reset_index(drop=True)


def tabla(gdf):
    """Hectáreas y % por clase, en el orden de densidad."""
    if gdf.empty:
        return pd.DataFrame(columns=["Cobertura", "Criterio", "Área (ha)", "%"])
    t = gdf.groupby("codigo")["ha"].sum()
    crit = gdf.groupby("codigo")["Criterio"].first()
    tot = t.sum()
    filas = [[CLASES[c][0], crit[c], round(t[c], 2), round(t[c] / tot * 100, 1)] for c in ORDEN if c in t]
    filas.append(["Total", "", round(tot, 2), 100.0])
    return pd.DataFrame(filas, columns=["Cobertura", "Criterio", "Área (ha)", "%"])


def analizar(geom, ventana_m=50, ndvi_pasto=None, ndvi_copa=None, capas=None, drenajes=None,
             upa_min_km2=UPA_MIN_KM2, fuente_drenajes=None, umbral=UMBRAL_ARBOLADO, epoca=EPOCA):
    """
    Todo el análisis sobre un polígono: clases, polígonos y tabla (`capas` = capas_gee ya descargadas). Los
    extremos de NDVI salen de la zona salvo que se fijen a mano. `drenajes`: franja de drenajes del IGAC; si no se
    da, se usa MERIT Hydro.
    """
    capas, transform = capas or capas_gee(geom, epoca=epoca)
    extremos = extremos_ndvi(capas, ndvi_pasto, ndvi_copa)
    fuente = fuente_drenajes or ("IGAC (capa subida)" if drenajes is not None
                                 else f"MERIT Hydro (cuenca ≥ {upa_min_km2:g} km²)")
    if drenajes is None:
        drenajes = drenajes_merit(capas, transform, upa_min_km2)
    clase, fino = clasificar(capas, transform, ventana_m, extremos, drenajes=drenajes, umbral=umbral)
    gdf = poligonizar(clase, fino, recorte=geom, umbral=umbral)
    return {"poligonos": gdf, "tabla": tabla(gdf), "geom": geom, "ventana_m": ventana_m, "extremos": extremos,
            "umbral": umbral, "epoca": epoca,
            "capas": capas, "transform": transform, "drenajes": drenajes, "fuente_drenajes": fuente}


# ── Comparación con una clasificación de referencia (p. ej. fotointerpretación a 0,5 m) ──
_PALABRAS = [(5, ("denso", "galer", "≥70", ">=70", ">70", "70-100", "70–100")),
             (4, ("50-70", "50–70", "secundaria", "abierto")),
             (3, ("30-50", "30–50", "arbolados")),
             (1, ("10-30", "10–30", "disperso", "<30", "<10", "< 10", "0-10", "0–10", "herbazal", "limpio",
                  "sin dosel"))]
_RANGO = {1: 0, 3: 1, 4: 2, 5: 3}        # posición de cada clase de dosel, para «la clase vecina»


def codigo_de_texto(v):
    """
    Clase de dosel (1, 3, 4 o 5) a partir de un texto como «30–50 %» o «Pastos arbolados»; None si no se reconoce.
    Las clases < 10 y 10–30 % de una fotointerpretación son, en CLC Colombia, pastos limpios.
    """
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
        raise ValueError("No encontré una columna con las clases de densidad de dosel (p. ej. «30–50 %»).")
    ref = gdf.assign(codigo=gdf[mejor].map(codigo_de_texto)).dropna(subset=["codigo"])
    ref["codigo"] = ref["codigo"].astype(int)
    return ref[["codigo", "geometry"]].to_crs(4326), mejor


def comparar(resultado, referencia):
    """Concordancia por área entre el resultado y la referencia (clases de dosel, donde ambos tienen dato)."""
    pol = resultado["poligonos"].assign(codigo=lambda d: d["codigo"].replace(9, 5))
    pol = pol[pol["codigo"] <= 5]
    utm = referencia.estimate_utm_crs()
    cruce = gpd.overlay(referencia.to_crs(utm), pol[["codigo", "geometry"]].to_crs(utm), how="intersection",
                        keep_geom_type=True)
    cruce["ha"] = cruce.area / 10_000
    total = cruce["ha"].sum()
    if total == 0:
        return {"total": 0, "exacta": 0, "vecina": 0, "matriz": pd.DataFrame()}
    igual = cruce.loc[cruce["codigo_1"] == cruce["codigo_2"], "ha"].sum()
    vecina = cruce.loc[(cruce["codigo_1"].map(_RANGO) - cruce["codigo_2"].map(_RANGO)).abs() <= 1, "ha"].sum()
    nombres = {c: CLASES[c][0] for c in _RANGO}
    m = cruce.pivot_table(index="codigo_1", columns="codigo_2", values="ha", aggfunc="sum", fill_value=0)
    m = m.reindex(index=list(_RANGO), columns=list(_RANGO), fill_value=0).round(2)
    m.index = [f"Referencia {nombres[c]}" for c in m.index]
    m.columns = [f"Dosel GEE {nombres[c]}" for c in m.columns]
    return {"total": total, "exacta": igual / total * 100, "vecina": vecina / total * 100, "matriz": m}


# ── Calibración con puntos de control ────────────────────────────────────────
# Parcelas cuadradas de 30 m (3 × 3 celdas de 10 m): el usuario estima en Google Earth el % de copa de cada una, y
# las dos referencias de NDVI se ajustan por mínimos cuadrados para que el NDVI cuadre con lo observado.
LADO_PARCELA_M = 30
N_PUNTOS = 30
SEPARACION_M = 60
COL_COPA = "Copa observada (%)"


def _celda(t, lon, lat):
    """Fila y columna de la celda que contiene (lon, lat)."""
    col, fila = ~t @ (lon, lat)
    return int(math.floor(fila)), int(math.floor(col))


def ndvi_parcela(capas, t, lon, lat):
    """NDVI medio de la parcela de 30 m (3 × 3 celdas) centrada en el punto."""
    f, c = _celda(t, lon, lat)
    a = capas["ndvi"]
    if not (1 <= f < a.shape[0] - 1 and 1 <= c < a.shape[1] - 1):
        return np.nan
    v = a[f - 1:f + 2, c - 1:c + 2].astype("float32") / 250
    return float(v.mean())


def puntos_control(resultado, n=N_PUNTOS, semilla=7):
    """
    `n` puntos dentro del área, repartidos por igual entre cinco tramos de NDVI (de pasto pelado a copa cerrada)
    para que la calibración cubra todo el gradiente, separados al menos 60 m. Siempre los mismos para un área.
    """
    import shapely
    capas, t, geom = resultado["capas"], resultado["transform"], resultado["geom"]
    nd = media_movil(capas["ndvi"].astype("float32") / 250, 1)
    filas, cols = np.mgrid[1:nd.shape[0] - 1, 1:nd.shape[1] - 1]
    filas, cols = filas.ravel(), cols.ravel()
    xs, ys = t.c + (cols + 0.5) * t.a, t.f + (filas + 0.5) * t.e
    dentro = shapely.contains_xy(geom, xs, ys) & (capas["ndvi"][filas, cols] > 0)
    filas, cols, xs, ys = filas[dentro], cols[dentro], xs[dentro], ys[dentro]
    if len(xs) == 0:
        return gpd.GeoDataFrame({"Punto": [], "Latitud": [], "Longitud": []}, geometry=[], crs=4326)
    v = nd[filas, cols]
    tramos = np.digitize(v, np.quantile(v, [0.2, 0.4, 0.6, 0.8]))
    rng = np.random.default_rng(semilla)
    sep = SEPARACION_M / 111_320
    elegidos = []
    cupos = [n // 5 + (1 if k < n % 5 else 0) for k in range(5)]
    for k in range(5):
        cand = rng.permutation(np.flatnonzero(tramos == k))
        tomados = 0
        for i in cand:
            if tomados >= cupos[k]:
                break
            if all((xs[i] - xs[j]) ** 2 + (ys[i] - ys[j]) ** 2 >= sep ** 2 for j in elegidos):
                elegidos.append(i)
                tomados += 1
    pts = gpd.GeoDataFrame({"Punto": [f"P{k + 1:02d}" for k in range(len(elegidos))],
                            "Latitud": np.round(ys[elegidos], 6), "Longitud": np.round(xs[elegidos], 6)},
                           geometry=gpd.points_from_xy(xs[elegidos], ys[elegidos]), crs=4326)
    return pts


def _parcela(lon, lat):
    from shapely.geometry import box
    dy = LADO_PARCELA_M / 2 / 111_320
    dx = dy / math.cos(math.radians(lat))
    return box(lon - dx, lat - dy, lon + dx, lat + dy)


def kmz_puntos(puntos, nombre="Puntos de control"):
    """KMZ con cada parcela de 30 m dibujada y numerada, para estimar la copa en Google Earth."""
    import zipfile
    from html import escape
    estilo = ('<Style id="pc"><IconStyle><scale>0.6</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/'
              'placemark_circle.png</href></Icon></IconStyle><LabelStyle><color>ff00ffff</color><scale>0.9</scale>'
              '</LabelStyle><LineStyle><color>ff00ffff</color><width>2</width></LineStyle>'
              '<PolyStyle><fill>0</fill></PolyStyle></Style>')
    marcas = []
    for p in puntos.itertuples(index=False):
        anillo = " ".join(f"{x},{y},0" for x, y in _parcela(p.Longitud, p.Latitud).exterior.coords)
        marcas.append(
            f"<Placemark><name>{p.Punto}</name><styleUrl>#pc</styleUrl><description><![CDATA["
            f"Estima qué % del cuadro de {LADO_PARCELA_M} × {LADO_PARCELA_M} m cubren las copas de los árboles "
            f"(0, 10, 20 … 100) y anótalo en la plantilla, fila {p.Punto}.]]></description><MultiGeometry>"
            f"<Point><coordinates>{p.Longitud},{p.Latitud},0</coordinates></Point>"
            f"<Polygon><outerBoundaryIs><LinearRing><coordinates>{anillo}</coordinates></LinearRing>"
            f"</outerBoundaryIs></Polygon></MultiGeometry></Placemark>")
    doc = ('<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
           f"<name>{escape(nombre)}</name>{estilo}{''.join(marcas)}</Document></kml>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("doc.kml", doc.encode("utf-8"))
    return buf.getvalue()


def plantilla_puntos(puntos):
    """Excel para anotar el % de copa observado en cada parcela."""
    instrucciones = pd.DataFrame({"Cómo llenarla": [
        "1. Abre el KMZ de puntos en Google Earth Pro, con la imagen más reciente (Ver › Imágenes históricas).",
        f"2. Para cada punto, mira el cuadro amarillo de {LADO_PARCELA_M} × {LADO_PARCELA_M} m.",
        "3. Estima qué % del cuadro cubren las copas de los árboles: 0, 10, 20 … 100. Cuenta solo árboles, no "
        "arbustos bajos ni pasto.",
        f"4. Anótalo en la columna «{COL_COPA}». Deja vacío el punto si hay nube o no se ve bien.",
        "5. Sube este archivo en la página «Coberturas por dosel», en «Calibración con puntos de control».",
        "Consejo: llena todos los puntos sin mirar el mapa de coberturas de la app, para no sesgar la estimación."]})
    buf = io.BytesIO()
    with pd.ExcelWriter(buf) as w:
        puntos[["Punto", "Latitud", "Longitud"]].assign(**{COL_COPA: None}).to_excel(
            w, sheet_name="Puntos", index=False)
        instrucciones.to_excel(w, sheet_name="Instrucciones", index=False)
    return buf.getvalue()


def leer_puntos(datos, nombre):
    """Plantilla llenada (Excel o CSV) → DataFrame con Punto, Latitud, Longitud y la copa observada (0–100)."""
    if nombre.lower().endswith(".csv"):
        df = pd.read_csv(io.BytesIO(datos), sep=None, engine="python", decimal=",")
    else:
        df = pd.read_excel(io.BytesIO(datos), sheet_name=0)
    cols = {c.lower(): c for c in df.columns}
    copa = next((c for k, c in cols.items() if "copa" in k), None)
    lat = next((c for k, c in cols.items() if k.startswith("lat")), None)
    lon = next((c for k, c in cols.items() if k.startswith("lon")), None)
    if not (copa and lat and lon):
        raise ValueError("La tabla debe traer las columnas Latitud, Longitud y la copa observada (%).")
    num = lambda s: pd.to_numeric(s.astype(str).str.replace("%", "").str.replace(",", ".").str.strip(),
                                  errors="coerce")
    out = pd.DataFrame({"Punto": df[cols["punto"]] if "punto" in cols else [f"P{i + 1:02d}" for i in range(len(df))],
                        "Latitud": num(df[lat]), "Longitud": num(df[lon]), COL_COPA: num(df[copa])})
    return out.dropna(subset=["Latitud", "Longitud", COL_COPA]).query(f"`{COL_COPA}` >= 0 and `{COL_COPA}` <= 100")


def calibrar(capas, t, puntos):
    """
    Ajusta las dos referencias de NDVI a la copa observada en los puntos (mínimos cuadrados de copa = a + b·NDVI,
    con pasto = −a/b y copa cerrada = (1 − a)/b). Devuelve las referencias, el error medio absoluto, el R² y el
    detalle por punto.
    """
    x = np.array([ndvi_parcela(capas, t, p.Longitud, p.Latitud) for p in puntos.itertuples(index=False)])
    return _ajustar(x, puntos)


def _referencias(x, y):
    """Mínimos cuadrados de copa (0–1) = a + b·NDVI → (NDVI de pasto, NDVI de copa cerrada)."""
    b, a = np.polyfit(x, y, 1)
    if b <= 0:
        raise ValueError("La copa observada no aumenta con el NDVI: revisa la tabla (¿puntos cambiados?).")
    pasto = float(np.clip(-a / b, 0.05, 0.75))
    return pasto, float(np.clip((1 - a) / b, pasto + 0.1, 0.98))


def _ajustar(x, puntos, minimo=8):
    y = puntos[COL_COPA].to_numpy(dtype=float) / 100
    ok = ~np.isnan(x)
    if ok.sum() < minimo:
        raise ValueError(f"Hacen falta al menos {minimo} puntos con copa anotada dentro del área "
                         f"(hay {int(ok.sum())}).")
    pasto, copa = _referencias(x[ok], y[ok])
    est = np.clip((x - pasto) / (copa - pasto), 0, 1)
    err = np.abs(est[ok] - y[ok]) * 100
    ss = np.sum((y[ok] - y[ok].mean()) ** 2)
    r2 = 1 - np.sum((est[ok] - y[ok]) ** 2) / ss if ss > 0 else float("nan")
    detalle = puntos.assign(**{"NDVI de la parcela": np.round(x, 3), "Copa estimada (%)": np.round(est * 100),
                               "Diferencia (%)": np.round((est - y) * 100)})
    return {"pasto": round(pasto, 3), "copa": round(copa, 3), "n": int(ok.sum()), "error_medio": float(err.mean()),
            "r2": float(r2), "detalle": detalle, "tipo": "local"}


# ── Calibración regional: todos los puntos guardados en datos/calibracion ──
CARPETA_CALIBRACION = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "datos", "calibracion")


def cargar_calibraciones(carpeta=CARPETA_CALIBRACION):
    """Todas las plantillas llenas guardadas en el repositorio (CSV con «Área», Latitud, Longitud y la copa)."""
    import glob
    partes = []
    for ruta in sorted(glob.glob(os.path.join(carpeta, "*.csv"))):
        df = pd.read_csv(ruta, encoding="utf-8")
        if "Área" not in df.columns:
            df.insert(0, "Área", os.path.splitext(os.path.basename(ruta))[0])
        partes.append(df)
    if not partes:
        return pd.DataFrame(columns=["Área", "Punto", "Latitud", "Longitud", COL_COPA])
    df = pd.concat(partes, ignore_index=True)
    return df.dropna(subset=["Latitud", "Longitud", COL_COPA]).reset_index(drop=True)


def ndvi_puntos_gee(puntos, epocas=tuple(EPOCAS)):
    """
    NDVI de cada época (el mismo de capas_gee) promediado en la parcela de 30 m de cada punto, en una sola consulta.
    Devuelve {época: arreglo con un valor por punto (nan si no hay imagen)}.
    """
    from core import aee
    ee = aee._ee()
    feats = [ee.Feature(ee.Geometry.Rectangle(list(_parcela(p.Longitud, p.Latitud).bounds)), {"i": i})
             for i, p in enumerate(puntos.itertuples(index=False))]
    fc = ee.FeatureCollection(feats)
    region = fc.geometry().bounds()
    img = ee.Image.cat([_ndvi_seco(ee, _coleccion_s2(ee, region, e), e).rename(e) for e in epocas])
    sal = img.reduceRegions(collection=fc, reducer=ee.Reducer.mean(), scale=ESCALA_M).getInfo()
    x = {e: np.full(len(puntos), np.nan) for e in epocas}
    for f in sal["features"]:
        for e in epocas:
            v = f["properties"].get(e)
            if v is not None:
                x[e][int(f["properties"]["i"])] = v
    return x


# ── Revisión manual: polígonos corregidos por el intérprete en Google Earth ──
_CLAVES_CLASE = [(9, ("3.1.4", "galer", "ripari")), (5, ("3.1.1", "denso")), (4, ("3.1.2", "abierto")),
                 (3, ("2.3.2", "arbolad")), (1, ("2.3.1", "limpio")), (6, ("2.1", "2.2", "cultivo")),
                 (7, ("1.1", "urban")), (8, ("4.1", "5.1", "agua", "húmed", "humed"))]


def clase_de_nombre(*textos):
    """Clase de cobertura a partir del nombre del polígono o de su carpeta («2.3.2», «pastos arbolados»…)."""
    for t in textos:
        t = str(t or "").lower()
        for c, claves in _CLAVES_CLASE:
            if any(k in t for k in claves):
                return c
    return None


def preparar_revision(gdf):
    """
    Correcciones leídas de un KMZ: la clase sale del nombre del polígono y, si no la dice, de la carpeta («_capa»).
    Devuelve (GeoDataFrame con «codigo» en el orden del archivo, número de polígonos sin clase reconocida).
    """
    nombres = gdf["Name"] if "Name" in gdf else pd.Series([None] * len(gdf), index=gdf.index)
    capas = gdf["_capa"] if "_capa" in gdf else pd.Series([None] * len(gdf), index=gdf.index)
    codigo = [clase_de_nombre(n, c) for n, c in zip(nombres, capas)]
    out = gpd.GeoDataFrame({"codigo": codigo}, geometry=gdf.geometry.values, crs=gdf.crs or 4326).to_crs(4326)
    return out[out["codigo"].notna()].astype({"codigo": int}).reset_index(drop=True), int(out["codigo"].isna().sum())


def aplicar_revision(resultado, correcciones):
    """
    Las correcciones mandan sobre la clasificación automática dentro de su huella (si se cruzan, manda la última del
    archivo). Devuelve un resultado nuevo con «Origen» por polígono y «revision»: cambios de clase en ha.
    """
    geom = resultado["geom"]
    piezas, ocupado = [], None
    for g, c in zip(reversed(list(correcciones.geometry)), reversed(list(correcciones["codigo"]))):
        g = g.buffer(0).intersection(geom)
        if ocupado is not None:
            g = g.difference(ocupado)
        if g.is_empty:
            continue
        ocupado = g if ocupado is None else ocupado.union(g)
        piezas.append((g, c))
    res = dict(resultado)
    if not piezas:
        res["revision"] = None
        return res
    auto = resultado["poligonos"][["codigo", "geometry"]]
    nuevas = gpd.GeoDataFrame({"codigo": [c for _, c in piezas]}, geometry=[g for g, _ in piezas], crs=4326)
    utm = auto.estimate_utm_crs() if not auto.empty else nuevas.estimate_utm_crs()
    cruce = gpd.overlay(auto.to_crs(utm), nuevas.to_crs(utm), how="intersection", keep_geom_type=True)
    cruce["ha"] = cruce.area / 10_000
    cambios = cruce[cruce["codigo_1"] != cruce["codigo_2"]].groupby(["codigo_1", "codigo_2"])["ha"].sum()
    cambios = pd.DataFrame([{"Clase automática": CLASES[a][0], "Clase tras la revisión": CLASES[b][0],
                             "Área (ha)": round(ha, 2)} for (a, b), ha in cambios.items() if ha >= 0.01])
    resto = auto.assign(geometry=auto.geometry.difference(ocupado))
    todo = pd.concat([resto.assign(Origen="Automático"), nuevas.assign(Origen="Revisión manual")],
                     ignore_index=True)
    todo = gpd.GeoDataFrame(todo, geometry="geometry", crs=4326).explode(index_parts=False)
    todo = todo[~todo.geometry.is_empty & (todo.geometry.geom_type == "Polygon")].copy()
    todo["ha"] = todo.to_crs(utm).area / 10_000
    todo = todo[todo["ha"] >= 0.01]
    u = resultado.get("umbral", UMBRAL_ARBOLADO)
    todo["Cobertura"] = todo["codigo"].map(lambda c: CLASES[c][0])
    todo["Criterio"] = todo["codigo"].map(lambda c: criterio(c, u))
    todo = todo.reset_index(drop=True)
    total = gpd.GeoSeries([geom], crs=4326).to_crs(utm).area.iloc[0] / 10_000
    ha_cambio = float(cambios["Área (ha)"].sum()) if len(cambios) else 0.0
    res.update(poligonos=todo, tabla=tabla(todo),
               revision={"cambios": cambios, "ha": ha_cambio, "pct": ha_cambio / total * 100 if total else 0.0,
                         "n": len(piezas), "huella": ocupado})
    return res


def comparar_epocas(puntos, x_por_epoca):
    """
    Qué tan bien explica el NDVI de cada época la copa anotada en los puntos. Se ajusta la calibración con cada época
    y se mide el error medio en todos los puntos y en los de potrero (copa anotada < 50 %), que es donde se separan
    pastos limpios y pastos arbolados. La mejor época es la de menor error en potreros.
    Devuelve (tabla ordenada de mejor a peor, clave de la mejor época).
    """
    y = puntos[COL_COPA].to_numpy(dtype=float)
    potrero = y < 50
    filas = []
    for e, x in x_por_epoca.items():
        try:
            cal = _ajustar(np.asarray(x, dtype=float), puntos)
        except ValueError:
            continue
        est = cal["detalle"]["Copa estimada (%)"].to_numpy(dtype=float)
        ok = ~np.isnan(np.asarray(x, dtype=float))
        sel = ok & potrero
        r = (np.corrcoef(np.asarray(x)[sel], y[sel])[0, 1] if sel.sum() >= 5 and np.std(y[sel]) > 0 else np.nan)
        filas.append({"clave": e, "Época de la imagen": EPOCAS[e]["nombre"], "Puntos": cal["n"],
                      "Error medio (% de copa)": round(cal["error_medio"], 1),
                      "Error en potreros (% de copa)": round(float(np.mean(np.abs(est[sel] - y[sel]))), 1)
                      if sel.any() else np.nan,
                      "Correlación NDVI–copa en potreros": round(float(r), 2) if not np.isnan(r) else np.nan,
                      "NDVI pasto": cal["pasto"], "NDVI copa": cal["copa"]})
    if not filas:
        raise ValueError("Ninguna época tiene imagen para los puntos de control.")
    tabla = pd.DataFrame(filas).sort_values(["Error en potreros (% de copa)", "Error medio (% de copa)"])
    return tabla.drop(columns="clave").reset_index(drop=True), tabla["clave"].iloc[0]


def calibracion_regional(puntos, x):
    """
    Referencias de NDVI ajustadas con los puntos de todas las áreas. El error se valida dejando fuera un área a la
    vez: se ajusta con las demás y se mide el error en la que quedó fuera (lo que se esperaría en un área nueva).
    """
    cal = _ajustar(np.asarray(x, dtype=float), puntos, minimo=15)
    y = puntos[COL_COPA].to_numpy(dtype=float) / 100
    ok = ~np.isnan(x)
    por_area = []
    for area in puntos["Área"].unique():
        fuera = (puntos["Área"] == area).to_numpy() & ok
        dentro = ~(puntos["Área"] == area).to_numpy() & ok
        if fuera.sum() == 0 or dentro.sum() < 8:
            continue
        p, c = _referencias(x[dentro], y[dentro])
        est = np.clip((x[fuera] - p) / (c - p), 0, 1)
        por_area.append({"Área": area, "Puntos": int(fuera.sum()),
                         "Error en esta área sin usar sus puntos (% de copa)": round(
                             float(np.mean(np.abs(est - y[fuera])) * 100), 1)})
    validacion = pd.DataFrame(por_area)
    cal.update(tipo="regional", areas=int(puntos.loc[ok, "Área"].nunique()), validacion=validacion,
               error_validacion=(float(validacion.iloc[:, 2].mean()) if len(validacion) else float("nan")))
    return cal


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
    dren = resultado.get("drenajes")
    x0, y0, x1, y1 = geom.bounds
    if dren is not None and not dren.is_empty:
        from shapely.geometry import box as _caja
        d = dren.intersection(_caja(x0, y0, x1, y1).buffer(max(x1 - x0, y1 - y0) * 0.05))
        if not d.is_empty:
            gpd.GeoSeries([d], crs=4326).plot(ax=ax, facecolor="#4fc3f7", alpha=0.25, edgecolor="#0277bd",
                                               linewidth=0.8, linestyle="--", zorder=4)
    m = max(x1 - x0, y1 - y0) * 0.05
    ax.set_xlim(x0 - m, x1 + m)
    ax.set_ylim(y0 - m, y1 + m)
    ax.set_aspect("equal")
    try:
        import contextily as cx
        cx.add_basemap(ax, crs="EPSG:4326", source=cx.providers.Esri.WorldImagery, attribution_size=5, zorder=0)
    except Exception:
        ax.grid(alpha=0.25)
    presentes = [c for c in ORDEN if c in set(gdf["codigo"])] if not gdf.empty else []
    u = resultado.get("umbral", UMBRAL_ARBOLADO)
    h = [Patch(color=CLASES[c][2], label=f"{CLASES[c][0]} ({criterio(c, u)})") for c in presentes]
    rev = resultado.get("revision")
    if rev:
        gpd.GeoSeries([rev["huella"]], crs=4326).boundary.plot(ax=ax, color="#d81b60", linewidth=1.1,
                                                               linestyle="--", zorder=5)
        h.append(Patch(facecolor="none", edgecolor="#d81b60", linestyle="--",
                       label=f"Revisión manual ({_coma(rev['ha'])} ha cambiadas)"))
    if dren is not None and not dren.is_empty:
        h.append(Patch(facecolor="#4fc3f7", alpha=0.5, edgecolor="#0277bd", linestyle="--",
                       label=f"Drenajes: {resultado.get('fuente_drenajes', '')}"))
    ax.legend(handles=h,
              loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=7, frameon=False)
    p, c = resultado["extremos"]
    cal = resultado.get("calibracion")
    if cal and cal.get("tipo") == "regional":
        cal_txt = (f"\nCalibración regional: {cal['n']} puntos de control en {cal['areas']} áreas · error en un área "
                   f"nueva {cal['error_validacion']:.0f} % de copa")
    elif cal:
        cal_txt = f"\nCalibrado con {cal['n']} puntos de control · error medio {cal['error_medio']:.0f} % de copa"
    else:
        cal_txt = ""
    ax.set_title(f"{titulo}\nNDVI pasto {p:.2f} y copa {c:.2f} · ventana de {resultado['ventana_m']} m · ".replace(
                     ".", ",")
                 + (f"unidad mínima {UMC_HA:g} ha"
                  + (f"\nPastos arbolados desde {u:g} % de árboles (criterio del estudio; CLC: 30 %)"
                     if u != UMBRAL_ARBOLADO else "") + cal_txt).replace(".", ","),
                 fontsize=10, fontweight="bold")
    ax.tick_params(labelsize=6)
    ax.ticklabel_format(useOffset=False, style="plain")
    ax.set_xlabel("Longitud (°)", fontsize=7)
    ax.set_ylabel("Latitud (°)", fontsize=7)
    fig.text(0.01, 0.01, fuente(resultado.get("epoca", EPOCA)), fontsize=5.5, color="#555")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=200, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def imagen_satelite(resultado):
    """PNG: color natural de Sentinel-2 (época seca) y fracción de copa, lado a lado, con el área analizada."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    capas, t, geom = resultado["capas"], resultado["transform"], resultado["geom"]
    h, w = capas["ndvi"].shape
    ext = (t.c, t.c + w * t.a, t.f + h * t.e, t.f)
    rgb = np.dstack([capas["r"], capas["g"], capas["b"]])
    frac = fraccion_copa(capas, *resultado["extremos"]) * 100
    fig, (a1, a2, a3) = plt.subplots(1, 3, figsize=(16, 5.2), gridspec_kw={"width_ratios": [1, 1, 0.9]})
    a1.imshow(rgb, extent=ext, interpolation="nearest")
    im = a2.imshow(frac, extent=ext, cmap="YlGn", vmin=0, vmax=100, interpolation="nearest")
    fig.colorbar(im, ax=a2, fraction=0.04, label="Fracción de copa (%)")
    ep = EPOCAS[resultado.get("epoca", EPOCA)]["nombre"]
    for a, tit in ((a1, f"Sentinel-2, {ep.lower()} (color natural, 10 m)"), (a2, "Fracción de copa por celda de 10 m")):
        gpd.GeoSeries([geom], crs=4326).boundary.plot(ax=a, color="red", linewidth=1.2)
        a.set_title(tit, fontsize=9, fontweight="bold")
        a.set_xticks([])
        a.set_yticks([])
    v = capas["ndvi"][capas["ndvi"] > 0] / 250
    p, c = resultado["extremos"]
    a3.hist(v, bins=60, range=(0, 1), color="#9e9e9e")
    for x, col, nom in ((p, "#c49a00", f"Pasto sin árboles ({p:.2f})"), (c, "#1b6b35", f"Copa cerrada ({c:.2f})")):
        a3.axvline(x, color=col, linewidth=2, label=nom.replace(".", ","))
    a3.set_xlabel(f"NDVI · {ep.lower()}", fontsize=8)
    a3.set_ylabel("Celdas de 10 m", fontsize=8)
    a3.set_title("NDVI de la zona y extremos usados", fontsize=9, fontweight="bold")
    a3.legend(fontsize=7)
    a3.tick_params(labelsize=7)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _coma(v, dec=2):
    """Número con coma decimal (sin tocar los códigos CLC como «3.1.1»)."""
    return f"{v:,.{dec}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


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
    estilos.append('<Style id="dren"><LineStyle><color>ffbd7702</color><width>1.5</width></LineStyle>'
                   '<PolyStyle><color>40f7c34f</color></PolyStyle></Style>')
    carpetas = [_carpeta("Área analizada", [_pm("Área analizada", resultado["geom"], "area")])]
    dren = resultado.get("drenajes")
    if dren is not None and not dren.is_empty:
        d = dren.intersection(resultado["geom"].buffer(0.01))
        if not d.is_empty:
            carpetas.append(_carpeta(f"Drenajes: {resultado.get('fuente_drenajes', '')}",
                                     [_pm("Drenajes", d, "dren", escape(resultado.get("fuente_drenajes", "")))]))
    for c in [c for c in ORDEN if c in set(gdf["codigo"])]:
        d = gdf[gdf["codigo"] == c]
        nom = CLASES[c][0]
        crit = criterio(c, resultado.get("umbral", UMBRAL_ARBOLADO))
        carpetas.append(_carpeta(f"{nom} · {crit} ({_coma(d['ha'].sum())} ha)", [
            _pm(nom, g, f"d{c}", f"{escape(nom)}<br>{escape(crit)}<br>Área: {_coma(ha)} ha"
                + ("<br><b>Corregido en la revisión manual</b>" if o == "Revisión manual" else "")
                + f"<br><small>{escape(fuente(resultado.get('epoca', EPOCA)))}</small>")
            for g, ha, o in zip(d.geometry, d["ha"], d["Origen"] if "Origen" in d else [""] * len(d))],
            abierta=True))
    doc = ('<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
           f"<name>{escape(nombre)}</name>" + "".join(estilos) + "".join(carpetas) + "</Document></kml>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("doc.kml", doc.encode("utf-8"))
    return buf.getvalue()
