# -*- coding: utf-8 -*-
"""
Área Ecológicamente Equivalente (AEE) por rango geográfico y sus coberturas.

Para un plan de compensación en el que todavía no se conoce el predio, la
zonificación potencial del Manual 2026 (Res. 0305/2026, Parte II, numeral 3)
se arma cruzando el Bioma-Unidad Biótica (BIOMA_IAvH) del proyecto con:

    Rango 1 · municipio (área de influencia)      incremento 0,0
    Rango 2 · subzona hidrográfica (SZH)           incremento 0,3
    Rango 3 · zona hidrográfica (ZH)               incremento 0,6

Las coberturas salen del mismo Mapa de Ecosistemas (IDEAM et al. 2017,
1:100.000), campo COBERTURA, para saber cuánto del AEE está, por ejemplo, en
pastos limpios y qué tipo de medida (siembra, enriquecimiento o preservación)
admite cada parte.

Earth Engine solo se usa para traer los polígonos; los cruces y las áreas se
calculan aquí, con shapely, en MAGNA-SIRGAS Origen Nacional (EPSG:9377).
"""
import re
import unicodedata

import geopandas as gpd
import pandas as pd
from shapely import make_valid
from shapely.geometry import mapping
from shapely.ops import unary_union

from config import settings

CRS_AREA = "EPSG:9377"

RANGOS = {
    "Rango 1": {"unidad": "Municipio", "incremento": 0.0, "otro_bioma": False,
                "nombre": "Bioma del proyecto en el municipio (área de influencia)"},
    "Rango 2": {"unidad": "Subzona hidrográfica", "incremento": 0.3, "otro_bioma": False,
                "nombre": "Bioma del proyecto en la subzona hidrográfica"},
    "Rango 3": {"unidad": "Zona hidrográfica", "incremento": 0.6, "otro_bioma": False,
                "nombre": "Bioma del proyecto en la zona hidrográfica"},
    "Rango 4": {"unidad": "Municipio", "incremento": 0.9, "otro_bioma": True,
                "nombre": "Otros biomas en el municipio (área de influencia)"},
    "Rango 5": {"unidad": "Subzona hidrográfica", "incremento": 0.9, "otro_bioma": True,
                "nombre": "Otros biomas en la subzona hidrográfica"},
}
# Unidad geográfica de cada rango (clave en ubic["unidades"])
UNIDAD_DE = {"Rango 1": "Municipio", "Rango 2": "Subzona", "Rango 3": "Zona",
             "Rango 4": "Municipio", "Rango 5": "Subzona"}
# Tolerancia de simplificación (m) al traer polígonos de Earth Engine. Crece
# con el tamaño de la unidad para que la consulta no se vuelva enorme.
TOLERANCIA_M = {"Rango 1": 25, "Rango 2": 60, "Rango 3": 120, "Rango 4": 25, "Rango 5": 60}

# ── Tipos de cobertura ───────────────────────────────────────────────────────
# Orden = prioridad: la primera regla que coincide gana.
TIPOS = [
    ("Bosque", r"bosque|manglar"),
    ("Agua y humedales", r"agua|laguna|cienaga|\brios?\b|embalse|humedal|pantano|inundable|estuario|turbera|acuicola|acuatica"),
    ("Áreas artificializadas", r"urban|tejido|industrial|comercial|red vial|aeropuerto|mineri|extraccion|escombr|zonas verdes"),
    ("Vegetación secundaria y arbustales", r"secundaria|transicion|arbustal|arbustivo"),
    ("Herbazales y sabanas naturales", r"herbazal|sabana|vegetacion de paramo"),
    ("Pastos limpios", r"pastos limpios"),
    ("Pastos arbolados o enmalezados", r"pastos arbolados|pastos enmalezados"),
    ("Mosaicos con espacios naturales", r"mosaico.*espacios naturales"),
    ("Cultivos y mosaicos agrícolas", r"cultivo|mosaico|plantacion|territorios agricolas|palma|cana|arroz|maiz|cafe|platano|frutal"),
    ("Pastos", r"pasto"),
    ("Áreas abiertas sin vegetación", r"tierras desnudas|degradad|afloramiento|arenal|playa|zonas quemadas|sin vegetacion"),
]
COLORES_TIPO = {
    "Bosque": "#1b7837",
    "Vegetación secundaria y arbustales": "#7fbc41",
    "Herbazales y sabanas naturales": "#c2a83e",
    "Pastos limpios": "#f6e8a6",
    "Pastos arbolados o enmalezados": "#d9c36a",
    "Mosaicos con espacios naturales": "#b8e186",
    "Pastos": "#efe1a0",
    "Cultivos y mosaicos agrícolas": "#f4a582",
    "Agua y humedales": "#4393c3",
    "Áreas artificializadas": "#878787",
    "Áreas abiertas sin vegetación": "#e0d6cc",
    "Otras": "#bdbdbd",
}

# Qué medida admite cada tipo de cobertura (orientativo; se confirma en el
# diagnóstico del predio). Coherente con la tabla de densidades por tipo de
# cobertura usada en los PCCB de Unergy (p. ej. Chinú, Tabla 14).
MEDIDA_POR_TIPO = {
    "Pastos limpios": ("Restauración activa",
                       "Siembra a la densidad exigida; predominan pioneras e intermedias."),
    "Pastos": ("Restauración activa",
               "Siembra a la densidad exigida; confirmar en campo si hay regeneración."),
    "Áreas abiertas sin vegetación": ("Restauración activa",
                                      "Siembra con preparación de suelo; revisar la causa de la degradación."),
    "Cultivos y mosaicos agrícolas": ("Restauración activa",
                                      "Solo si el uso agrícola se libera; siembra a la densidad exigida."),
    "Pastos arbolados o enmalezados": ("Rehabilitación con enriquecimiento",
                                       "Siembra de especies sucesionales avanzadas, alrededor de la regeneración existente."),
    "Mosaicos con espacios naturales": ("Rehabilitación con enriquecimiento",
                                        "Siembra en los claros; los parches naturales se conservan."),
    "Vegetación secundaria y arbustales": ("Preservación",
                                           "Núcleo de regeneración; no admite la densidad completa sin afectarlo."),
    "Herbazales y sabanas naturales": ("Preservación",
                                       "Ecosistema abierto natural: no se arboriza."),
    "Bosque": ("Preservación", "Remanente natural; se protege, no se siembra."),
    "Agua y humedales": ("No apta para siembra", "Se protege la ronda; no cuenta como área de siembra."),
    "Áreas artificializadas": ("No apta", "Excluir de la zonificación."),
    "Otras": ("Revisar", "Cobertura sin clasificar; verificar en campo."),
}


def _sin_tildes(texto):
    texto = unicodedata.normalize("NFD", str(texto or ""))
    return "".join(c for c in texto if unicodedata.category(c) != "Mn").lower().strip()


def tipo_cobertura(nombre):
    t = _sin_tildes(nombre)
    for tipo, patron in TIPOS:
        if re.search(patron, t):
            return tipo
    return "Otras"


def coincide(nombre, buscado):
    """¿La cobertura `nombre` corresponde a la buscada (sin tildes ni mayúsculas)?"""
    return _sin_tildes(buscado) in _sin_tildes(nombre)


# ── Geometría ────────────────────────────────────────────────────────────────
def _valida(g):
    g = make_valid(g)
    if g.geom_type == "GeometryCollection":
        g = unary_union([p for p in g.geoms if p.geom_type in ("Polygon", "MultiPolygon")])
    return g


def area_ha(geom_o_gdf):
    if isinstance(geom_o_gdf, gpd.GeoDataFrame):
        return float(geom_o_gdf.to_crs(CRS_AREA).area.sum() / 10000)
    return float(gpd.GeoSeries([geom_o_gdf], crs=4326).to_crs(CRS_AREA).area.sum() / 10000)


def _mayor_interseccion(gdf, geom, campo):
    """Valor de `campo` del registro que más se cruza con `geom` (en área)."""
    if gdf.empty:
        return None
    g = gdf.copy()
    g["_a"] = g.to_crs(CRS_AREA).intersection(
        gpd.GeoSeries([geom], crs=4326).to_crs(CRS_AREA).iloc[0]).area
    por = g.groupby(campo)["_a"].sum().sort_values(ascending=False)
    if por.empty or por.iloc[0] <= 0:
        # punto o línea: el que lo contiene
        dentro = g[g.intersects(geom)]
        return dentro[campo].iloc[0] if not dentro.empty else None
    return por.index[0]


# ── Earth Engine ─────────────────────────────────────────────────────────────
def _ee():
    import ee
    from core import utils
    ok, msg = utils.init_gee_session()
    if not ok:
        raise RuntimeError(msg)
    return ee


def solo_2d(geom):
    """Quita la coordenada Z (los KML y el archivo de municipios la traen) y deja solo polígonos."""
    import shapely
    from shapely.geometry import MultiPolygon
    if geom is None or geom.is_empty:
        return geom
    g = shapely.force_2d(geom)
    if g.geom_type == "GeometryCollection":
        partes = [p for p in getattr(g, "geoms", []) if p.geom_type in ("Polygon", "MultiPolygon") and not p.is_empty]
        g = unary_union(partes) if partes else g
    if not g.is_valid:
        g = g.buffer(0)
    if g.geom_type == "MultiPolygon":
        g = MultiPolygon([p for p in g.geoms if not p.is_empty and p.area > 0])
    return g


def geom_ee(ee, geom, tol_grados=0.0):
    """
    Geometría shapely → ee.Geometry, a prueba de lo que Earth Engine rechaza:
    coordenadas con Z, colecciones mixtas y partes vacías tras simplificar.
    """
    g = solo_2d(geom)
    if tol_grados:
        g = solo_2d(g.simplify(tol_grados, preserve_topology=True))
    if g is None or g.is_empty:
        raise ValueError("La geometría quedó vacía al prepararla para Earth Engine.")
    import json
    return ee.Geometry(json.loads(json.dumps(mapping(g))))


def _gdf_ee(ee, fc, tol_m=None):
    """FeatureCollection de Earth Engine → GeoDataFrame (pagina sola)."""
    if tol_m:
        fc = fc.map(lambda f: f.simplify(ee.ErrorMargin(tol_m)))
    gdf = ee.data.computeFeatures({"expression": fc, "fileFormat": "GEOPANDAS_GEODATAFRAME"})
    if gdf.crs is None:
        gdf = gdf.set_crs(4326)
    if not gdf.empty:
        gdf["geometry"] = gdf.geometry.apply(_valida)
        gdf = gdf[~gdf.geometry.is_empty]
    return gdf


def _municipio_local(geom):
    from core.contexto import _cargar_municipios
    muns = _cargar_municipios().to_crs(4326)
    x0, y0, x1, y1 = geom.bounds
    cand = muns.cx[x0:x1, y0:y1]
    if cand.empty:
        cand = muns[muns.intersects(geom.buffer(0.05))]
    if cand.empty:
        raise ValueError("El polígono no cae en ningún municipio de Colombia.")
    cand = cand.copy()
    cand["_a"] = cand.to_crs(CRS_AREA).intersection(
        gpd.GeoSeries([geom], crs=4326).to_crs(CRS_AREA).iloc[0]).area
    fila = cand.sort_values("_a", ascending=False).iloc[0]
    return fila["municipio"], fila["departamento"], solo_2d(_valida(fila.geometry))


def ubicar(geom_proyecto, ctx=None):
    """
    Municipio, departamento, SZH, ZH y Bioma-Unidad Biótica del proyecto, con
    las geometrías de las tres unidades (shapely, EPSG:4326).
    `ctx`: contexto ya calculado por la app principal (core.contexto); si viene,
    se usan sus nombres de SZH, ZH y bioma para que todo sea coherente.
    """
    ee = _ee()
    ctx = ctx or {}
    municipio, depto, geom_mun = _municipio_local(geom_proyecto)
    geom_proyecto = solo_2d(geom_proyecto)
    area = geom_ee(ee, geom_proyecto)
    zh_fc = ee.FeatureCollection(settings.GEE_ASSETS["zh"])
    eco_fc = ee.FeatureCollection(settings.GEE_ASSETS["ecosistemas"])

    szh, zh = ctx.get("szh"), ctx.get("zh")
    if not szh or not zh or "Desconocido" in (szh, zh):
        zh_aqui = _gdf_ee(ee, zh_fc.filterBounds(area).select(["nom_zh", "nom_szh"]))
        szh = _mayor_interseccion(zh_aqui, geom_proyecto, "nom_szh")
        if not szh:
            raise RuntimeError("No se encontró la subzona hidrográfica del proyecto.")
        zh = zh_aqui.loc[zh_aqui["nom_szh"] == szh, "nom_zh"].iloc[0]

    eco_aqui = _gdf_ee(ee, eco_fc.filterBounds(area).select(["BIOMA_IAvH", "COBERTURA", "GRADO_TRAN"]))
    bioma = ctx.get("bioma_principal")
    if not bioma or bioma == "Desconocido":
        bioma = _mayor_interseccion(eco_aqui, geom_proyecto, "BIOMA_IAvH")
    if not bioma:
        raise RuntimeError("No se encontró el Bioma-Unidad Biótica del proyecto.")
    cob_proyecto = []
    if not eco_aqui.empty:
        cl = gpd.clip(eco_aqui, geom_proyecto)
        if not cl.empty:
            cl["ha"] = cl.to_crs(CRS_AREA).area / 10000
            cob_proyecto = (cl.groupby("COBERTURA")["ha"].sum().sort_values(ascending=False)
                            .round(4).reset_index().to_dict("records"))

    # La ZH completa (todas sus subzonas), ya simplificada
    zh_todo = _gdf_ee(ee, zh_fc.filter(ee.Filter.eq("nom_zh", zh)).select(["nom_zh", "nom_szh"]),
                      TOLERANCIA_M["Rango 3"])
    geom_szh = solo_2d(_valida(unary_union(zh_todo.loc[zh_todo["nom_szh"] == szh].geometry)))
    geom_zh = solo_2d(_valida(unary_union(zh_todo.geometry)))
    if geom_szh is None or geom_szh.is_empty:
        raise RuntimeError(f"No se pudo traer la geometría de la subzona {szh}.")
    return {
        "municipio": municipio, "departamento": depto, "szh": szh, "zh": zh, "bioma": bioma,
        "coberturas_proyecto": cob_proyecto,
        "unidades": {"Municipio": (f"Municipio de {municipio}", geom_mun),
                     "Subzona": (f"Subzona hidrográfica {szh}", geom_szh),
                     "Zona": (f"Zona hidrográfica {zh}", geom_zh)},
    }


def unidad(ubic, rango):
    """(nombre, geometría) de la unidad geográfica de un rango."""
    return ubic["unidades"][UNIDAD_DE[rango]]


def zona_aee(ubic, rango):
    """
    AEE de un rango: polígonos del Mapa de Ecosistemas del mismo BIOMA_IAvH,
    recortados a la unidad del rango. Devuelve dict con la geometría unida, el
    GeoDataFrame de coberturas y la tabla de áreas.
    """
    ee = _ee()
    nombre_unidad, geom_unidad = unidad(ubic, rango)
    unidad_ee, fc = _fc_aee(ee, ubic, rango)
    eco = _gdf_ee(ee, fc, TOLERANCIA_M[rango])
    return armar_zona(eco, geom_unidad, nombre_unidad, rango)


def _fc_aee(ee, ubic, rango):
    """(unidad en Earth Engine, polígonos del Mapa de Ecosistemas que forman el AEE del rango)."""
    _, geom_unidad = unidad(ubic, rango)
    unidad_ee = geom_ee(ee, geom_unidad, TOLERANCIA_M[rango] / 111_000)
    filtro = (ee.Filter.neq if RANGOS[rango]["otro_bioma"] else ee.Filter.eq)("BIOMA_IAvH", ubic["bioma"])
    fc = (ee.FeatureCollection(settings.GEE_ASSETS["ecosistemas"])
          .filterBounds(unidad_ee).filter(filtro)
          .select(["COBERTURA", "GRADO_TRAN", "BIOMA_IAvH"]))
    return unidad_ee, fc


def armar_zona(eco, geom_unidad, nombre_unidad, rango):
    """Recorta y resume (separado de Earth Engine para poder probarlo)."""
    if eco.empty:
        cob = gpd.GeoDataFrame({"COBERTURA": [], "GRADO_TRAN": []}, geometry=[], crs=4326)
    else:
        cob = gpd.clip(eco, geom_unidad)
        cob = cob[cob.geom_type.isin(["Polygon", "MultiPolygon"]) & ~cob.is_empty].copy()
    cob["COBERTURA"] = cob["COBERTURA"].fillna("Sin dato").astype(str).str.strip()
    cob["GRADO_TRAN"] = cob.get("GRADO_TRAN", pd.Series(dtype=str)).fillna("").astype(str)
    cob["Tipo"] = cob["COBERTURA"].map(tipo_cobertura)
    cob = cob.dissolve(by=["COBERTURA", "GRADO_TRAN", "Tipo"], as_index=False) if not cob.empty else cob
    cob["ha"] = cob.to_crs(CRS_AREA).area / 10000 if not cob.empty else []
    geom = _valida(unary_union(cob.geometry)) if not cob.empty else None
    total = float(cob["ha"].sum()) if not cob.empty else 0.0
    tabla = tabla_coberturas(cob, total)
    return {"rango": rango, "unidad": nombre_unidad, "geom_unidad": geom_unidad, "geom": geom,
            "coberturas": cob, "tabla": tabla, "ha": total,
            "ha_unidad": area_ha(geom_unidad)}


def tabla_coberturas(cob, total=None):
    if cob.empty:
        return pd.DataFrame(columns=["Cobertura", "Grado de transformación", "Tipo", "Área (ha)", "% del AEE",
                                     "Medida que admite", "Enfoque"])
    total = total or float(cob["ha"].sum())
    t = (cob.groupby(["COBERTURA", "GRADO_TRAN", "Tipo"], as_index=False)["ha"].sum()
         .sort_values("ha", ascending=False))
    t["% del AEE"] = (t["ha"] / total * 100).round(2) if total else 0
    t["Medida que admite"] = t["Tipo"].map(lambda x: MEDIDA_POR_TIPO.get(x, MEDIDA_POR_TIPO["Otras"])[0])
    t["Enfoque"] = t["Tipo"].map(lambda x: MEDIDA_POR_TIPO.get(x, MEDIDA_POR_TIPO["Otras"])[1])
    t["ha"] = t["ha"].round(2)
    return t.rename(columns={"COBERTURA": "Cobertura", "GRADO_TRAN": "Grado de transformación",
                             "ha": "Área (ha)"}).reset_index(drop=True)


def resumen_medidas(zona):
    """Hectáreas del AEE por medida que admite (restauración activa, enriquecimiento...)."""
    t = zona["tabla"]
    if t.empty:
        return t
    r = t.groupby("Medida que admite", as_index=False)[["Área (ha)", "% del AEE"]].sum()
    orden = ["Restauración activa", "Rehabilitación con enriquecimiento", "Preservación",
             "No apta para siembra", "No apta", "Revisar"]
    r["_o"] = r["Medida que admite"].map(lambda m: orden.index(m) if m in orden else 99)
    return r.sort_values("_o").drop(columns="_o").reset_index(drop=True)


def coberturas_objetivo(zona, objetivos):
    """Polígonos del AEE cuya cobertura coincide con alguna de `objetivos`."""
    cob = zona["coberturas"]
    if cob.empty or not objetivos:
        return cob.iloc[0:0]
    return cob[cob["COBERTURA"].isin(objetivos)]


def sugerir_objetivo(nombres_cobertura, coberturas_proyecto=()):
    """
    Cobertura objetivo por defecto: las que coinciden con las del proyecto (KMZ);
    si no, 'Pastos limpios'.
    """
    nombres = list(dict.fromkeys(nombres_cobertura))
    for c in coberturas_proyecto:
        hits = [n for n in nombres if coincide(n, c) or coincide(c, n)]
        if hits:
            return hits
    return [n for n in nombres if coincide(n, "pastos limpios")] or \
           [n for n in nombres if tipo_cobertura(n).startswith("Pastos")]


# ═════════════════════════════════════════════════════════════════════════════
# Cobertura a 10 m (ESA WorldCover 2021) para afinar el mapa 1:100.000
# ═════════════════════════════════════════════════════════════════════════════
WORLDCOVER = "ESA/WorldCover/v200"
CLASES_10M = {
    10: ("Árboles", "#006400"), 20: ("Arbustal", "#ffbb22"), 30: ("Pastizal / pastos", "#ffff4c"),
    40: ("Cultivos", "#f096ff"), 50: ("Construido", "#fa0000"), 60: ("Suelo desnudo", "#b4b4b4"),
    70: ("Nieve", "#f0f0f0"), 80: ("Agua", "#0064c8"), 90: ("Humedal herbáceo", "#0096a0"),
    95: ("Manglar", "#00cf75"), 100: ("Musgos y líquenes", "#fae6a0"),
}
# Homologación de cada clase ESA WorldCover a la leyenda CLC Colombia (nivel 1-2). ESA no separa los niveles
# 3 y 4 (p. ej. bosque de galería frente a bosque denso, o vegetación secundaria), por eso se llega a nivel 2.
CLC_10M = {
    10: ("3.1 Bosques y árboles", "Píxeles dominados por árboles. En bosque es CLC 3.1; dentro de potreros son "
                                 "árboles dispersos, cercas vivas y relictos (CLC 2.3.2 Pastos arbolados)."),
    20: ("3.2 Arbustales y vegetación en transición", "CLC 3.2.2 Arbustal y 3.2.3 Vegetación secundaria baja; "
                                                      "dentro de potreros, rastrojo (CLC 2.3.3 Pastos enmalezados)."),
    30: ("2.3 Pastos", "CLC 2.3 Pastos (limpios, arbolados o enmalezados según los árboles que tenga alrededor); "
                       "en zonas sin uso ganadero puede ser 3.2.1 Herbazal."),
    40: ("2.1-2.2 Cultivos", "CLC 2.1 Cultivos transitorios y 2.2 Cultivos permanentes."),
    50: ("1.1 Zonas urbanizadas", "CLC 1.1 Zonas urbanizadas e infraestructura."),
    60: ("3.3 Áreas abiertas sin vegetación", "CLC 3.3 Áreas abiertas, sin o con poca vegetación."),
    70: ("3.3.5 Zonas glaciares y nivales", "CLC 3.3.5."),
    80: ("5.1 Aguas continentales", "CLC 5.1 Ríos, lagunas, ciénagas y cuerpos de agua artificiales."),
    90: ("4.1 Áreas húmedas continentales", "CLC 4.1 Zonas pantanosas y vegetación acuática."),
    95: ("3.1 Bosques (manglar)", "CLC 3.1 Bosque de manglar."),
    100: ("3.3 Áreas abiertas (musgos y líquenes)", "CLC 3.3."),
}


def tabla_homologacion_clc():
    """Clase ESA WorldCover → cobertura CLC Colombia (nivel 2), con su nota."""
    return pd.DataFrame([{"Clase ESA WorldCover (10 m)": CLASES_10M[c][0], "Cobertura CLC (nivel 2)": CLC_10M[c][0],
                          "Nota": CLC_10M[c][1]} for c in sorted(CLC_10M) if c not in (70, 100)])


# Polígonos de coberturas a detalle (para el KMZ): las clases ESA se agrupan en las coberturas CLC nivel 2
GRUPO_CLC_10M = {10: 1, 95: 1, 20: 2, 30: 3, 40: 4, 50: 5, 60: 6, 70: 6, 100: 6, 80: 7, 90: 8}
COBERTURAS_CLC_10M = {
    1: ("3.1 Bosques y árboles", "#1b7837"),
    2: ("3.2 Arbustales y vegetación en transición", "#9bd16b"),
    3: ("2.3 Pastos", "#f5b74e"),
    4: ("2.1-2.2 Cultivos", "#e78ac3"),
    5: ("1.1 Zonas urbanizadas", "#d7301f"),
    6: ("3.3 Áreas abiertas sin vegetación", "#bdbdbd"),
    7: ("5.1 Aguas continentales", "#2166ac"),
    8: ("4.1 Áreas húmedas continentales", "#35978f"),
}
UMC_10M_HA = 0.25          # unidad mínima: la de un mapa 1:10.000


def raster_clc_10m(geom, escala=10, max_pix=40e6):
    """
    Coberturas CLC nivel 2 (códigos de COBERTURAS_CLC_10M; 0 fuera de `geom`) de ESA WorldCover sobre la caja de
    `geom`, en EPSG:4326. Devuelve (arreglo uint8, transformación afín, tamaño del píxel en metros).
    """
    import math
    import numpy as np
    from rasterio.transform import from_origin
    ee = _ee()
    x0, y0, x1, y1 = geom.bounds
    while True:
        paso = escala / 111_320
        w, h = math.ceil((x1 - x0) / paso), math.ceil((y1 - y0) / paso)
        if w * h <= max_pix and max(w, h) <= 32_000:
            break
        escala *= 2
    desde = sorted(GRUPO_CLC_10M)
    img = (_wc(ee).remap(desde, [GRUPO_CLC_10M[c] for c in desde], 0)
           .clip(geom_ee(ee, geom, paso)).unmask(0).toUint8().rename("clc"))
    arr = ee.data.computePixels({
        "expression": img, "fileFormat": "NUMPY_NDARRAY",
        "grid": {"dimensions": {"width": w, "height": h},
                 "affineTransform": {"scaleX": paso, "shearX": 0, "translateX": x0,
                                     "shearY": 0, "scaleY": -paso, "translateY": y1},
                 "crsCode": "EPSG:4326"}})
    return np.asarray(arr["clc"], dtype="uint8"), from_origin(x0, y1, paso, paso), escala


def poligonizar_clc(arr, transform, escala_m, umc_ha=UMC_10M_HA):
    """
    Raster de coberturas → GeoDataFrame de polígonos (columnas «codigo», «Cobertura», «ha»): los parches menores
    que la unidad mínima se funden con el vecino más grande y los bordes en escalera se suavizan.
    """
    import math
    import numpy as np
    from rasterio import features
    from shapely.geometry import shape
    minimo = max(1, math.ceil(umc_ha * 10_000 / escala_m ** 2))
    datos = arr > 0
    limpio = features.sieve(arr, size=minimo, connectivity=4, mask=datos) if datos.any() else arr
    paso = abs(transform.a)
    filas = [(int(v), shape(g).simplify(paso * 0.6, preserve_topology=True))
             for g, v in features.shapes(limpio, mask=limpio > 0, transform=transform, connectivity=4)]
    if not filas:
        return gpd.GeoDataFrame({"codigo": [], "Cobertura": [], "ha": []}, geometry=[], crs=4326)
    gdf = gpd.GeoDataFrame({"codigo": [c for c, _ in filas]}, geometry=[g for _, g in filas], crs=4326)
    gdf = gdf[~gdf.geometry.is_empty]
    gdf["Cobertura"] = gdf["codigo"].map(lambda c: COBERTURAS_CLC_10M[c][0])
    gdf["ha"] = gdf.to_crs(gdf.estimate_utm_crs()).area / 10_000
    return gdf.reset_index(drop=True)


def poligonos_clc_10m(geom, escala=10):
    """Polígonos de coberturas a detalle (ESA 10 m homologado a CLC nivel 2, unidad mínima 0,25 ha) del AEE."""
    arr, transform, escala_m = raster_clc_10m(geom, escala)
    return poligonizar_clc(arr, transform, escala_m)


# Clases de 10 m que confirman cada tipo de cobertura 1:100.000
COMPATIBLE_10M = {
    "Pastos limpios": {30, 40, 60}, "Pastos": {30, 40, 60}, "Cultivos y mosaicos agrícolas": {30, 40, 60},
    "Áreas abiertas sin vegetación": {30, 60}, "Pastos arbolados o enmalezados": {10, 20, 30, 40},
    "Mosaicos con espacios naturales": {10, 20, 30, 40}, "Vegetación secundaria y arbustales": {10, 20, 30},
    "Bosque": {10, 20, 95}, "Herbazales y sabanas naturales": {20, 30, 90}, "Agua y humedales": {80, 90, 95},
    "Áreas artificializadas": {50, 60},
}
ESCALA_10M = {"Rango 1": 10, "Rango 2": 20, "Rango 3": 40, "Rango 4": 10, "Rango 5": 20}


def _wc(ee):
    return ee.ImageCollection(WORLDCOVER).first().select("Map")


def _areas_10m(ee, geom, escala):
    img = ee.Image.pixelArea().divide(10000).addBands(_wc(ee))
    r = img.reduceRegion(ee.Reducer.sum().group(1, "clase"), geom_ee(ee, geom), escala,
                         maxPixels=1e11, tileScale=4).getInfo()
    return {int(g["clase"]): g["sum"] for g in r.get("groups", [])}


def tabla_10m(areas):
    total = sum(areas.values()) or 1
    filas = [{"Clase (10 m)": CLASES_10M.get(k, (str(k),))[0], "Área (ha)": round(v, 1),
              "%": round(v / total * 100, 1)} for k, v in sorted(areas.items(), key=lambda x: -x[1])]
    return pd.DataFrame(filas)


def detalle_10m(zona, objetivos=()):
    """
    Composición a 10 m del AEE y de la cobertura objetivo (p. ej. cuánto de los
    'pastos limpios' 1:100.000 es en realidad árboles). Devuelve dict de tablas.
    """
    ee = _ee()
    escala = ESCALA_10M.get(zona["rango"], 20)
    tol = escala / 111_000
    salida = {"AEE": tabla_10m(_areas_10m(ee, zona["geom"].simplify(tol), escala))}
    obj = coberturas_objetivo(zona, objetivos)
    if not obj.empty:
        g = _valida(unary_union(obj.geometry)).simplify(tol)
        salida["Cobertura objetivo"] = tabla_10m(_areas_10m(ee, g, escala))
    return salida


def muestrear_10m(pts, lote=4000):
    """Clase de 10 m en cada registro (columna 'clase_10m'); None si falla."""
    pts = pts.copy()
    pts["clase_10m"] = None
    if pts.empty:
        return pts
    ee = _ee()
    img = _wc(ee).rename("clase")
    valores = {}
    filas = list(zip(pts.index, pts["lon"], pts["lat"]))
    for i in range(0, len(filas), lote):
        fc = ee.FeatureCollection([ee.Feature(ee.Geometry.Point([float(x), float(y)]), {"i": int(k)})
                                   for k, x, y in filas[i:i + lote]])
        res = img.reduceRegions(fc, ee.Reducer.first().setOutputs(["clase"]), 10)
        ids, clases = ee.List([res.aggregate_array("i"), res.aggregate_array("clase")]).getInfo()
        valores.update(dict(zip(ids, clases)))
    pts["clase_10m"] = [valores.get(int(k)) for k in pts.index]
    return pts


def dimensiones(bounds, ancho):
    """(ancho, alto) en píxeles: el lado mayor mide `ancho`, como las miniaturas de Earth Engine."""
    x0, y0, x1, y1 = bounds
    dx, dy = x1 - x0, y1 - y0
    if dx >= dy:
        return ancho, max(1, round(ancho * dy / dx))
    return max(1, round(ancho * dx / dy)), ancho


def rgba_a_png(arr):
    """Arreglo estructurado de computePixels (bandas R, G, B y alfa) → bytes PNG."""
    import io
    import numpy as np
    from PIL import Image
    rgba = np.stack([arr[n] for n in arr.dtype.names[:4]], axis=-1).astype("uint8")
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def png_ee(ee, vis, bounds, ancho):
    """
    PNG transparente de una imagen ya visualizada (RGB) sobre la caja `bounds` en EPSG:4326.

    Se pide con computePixels, que solo necesita el permiso de cómputo (el mismo de los cálculos
    de área). Las miniaturas (getThumbURL) piden además «earthengine.thumbnails.create», que la
    cuenta de servicio puede no tener; quedan como respaldo.
    """
    import requests
    x0, y0, x1, y1 = bounds
    w, h = dimensiones(bounds, ancho)
    try:
        alfa = vis.mask().reduce(ee.Reducer.min()).multiply(255).toUint8().rename("alfa")
        img = vis.unmask(0).toUint8().addBands(alfa.unmask(0))
        arr = ee.data.computePixels({
            "expression": img, "fileFormat": "NUMPY_NDARRAY",
            "grid": {"dimensions": {"width": w, "height": h},
                     "affineTransform": {"scaleX": (x1 - x0) / w, "shearX": 0, "translateX": x0,
                                         "shearY": 0, "scaleY": -(y1 - y0) / h, "translateY": y1},
                     "crsCode": "EPSG:4326"}})
        return rgba_a_png(arr)
    except Exception as e1:
        try:
            url = vis.getThumbURL({"region": ee.Geometry.Rectangle([x0, y0, x1, y1], None, False),
                                   "dimensions": ancho, "format": "png", "crs": "EPSG:4326"})
            r = requests.get(url, timeout=180)
            r.raise_for_status()
            return r.content
        except Exception as e2:
            raise RuntimeError(f"Earth Engine no entregó la imagen. computePixels: {str(e1)[:200]} · "
                               f"miniatura: {str(e2)[:200]}") from e2


def miniatura_10m(geom, ancho=2048):
    """
    PNG transparente de WorldCover recortado a `geom` y su caja (oeste, sur, este,
    norte) en EPSG:4326, para superponer en mapas y en el KMZ.
    """
    ee = _ee()
    x0, y0, x1, y1 = geom.bounds
    clases = sorted(CLASES_10M)
    img = (_wc(ee).remap(clases, list(range(len(clases))))
           .visualize(min=0, max=len(clases) - 1, palette=[CLASES_10M[c][1] for c in clases])
           .clip(geom_ee(ee, geom, (x1 - x0) / ancho)))
    return png_ee(ee, img, geom.bounds, ancho), (x0, y0, x1, y1)


# ═════════════════════════════════════════════════════════════════════════════
# IDEAM 1:100.000 (Corine Land Cover) frente a ESA WorldCover 10 m
# ═════════════════════════════════════════════════════════════════════════════
# Homologación: qué clases de 10 m confirman cada tipo de cobertura CLC. La
# cobertura válida ante la autoridad es la del IDEAM; la de 10 m muestra dónde,
# dentro de cada polígono 1:100.000, el terreno es otra cosa.
NOTA_HOMOLOGACION = {
    "Pastos limpios": "CLC 2.3.1. A 10 m debe verse pastizal; árboles o arbustal indican pastos arbolados, "
                      "enmalezados o relictos que el 1:100.000 no separa.",
    "Pastos": "CLC 2.3. Pastizal o cultivo a 10 m.",
    "Pastos arbolados o enmalezados": "CLC 2.3.2 y 2.3.3. Mezcla de pastizal con árboles o arbustos.",
    "Cultivos y mosaicos agrícolas": "CLC 2.1, 2.2 y 2.4.1-2.4.2. Cultivo o pastizal a 10 m.",
    "Mosaicos con espacios naturales": "CLC 2.4.3-2.4.5. Mezcla de cultivos, pastos y vegetación natural.",
    "Vegetación secundaria y arbustales": "CLC 3.2.2 y 3.2.3. Arbustal o árboles jóvenes; pastizal indica "
                                          "potreros en sucesión temprana.",
    "Bosque": "CLC 3.1. Árboles a 10 m; pastizal o cultivo dentro del polígono indica claros o pérdida.",
    "Herbazales y sabanas naturales": "CLC 3.2.1. Pastizal natural o arbustal; también humedal herbáceo.",
    "Agua y humedales": "CLC 4 y 5. Agua, humedal herbáceo o manglar.",
    "Áreas abiertas sin vegetación": "CLC 3.3. Suelo desnudo o pastizal ralo.",
    "Áreas artificializadas": "CLC 1. Construido o suelo desnudo.",
}
# Categorías del mapa de concordancia
CONCORDANCIA = {
    1: ("Concuerda con el IDEAM", "#d9d9d9"),
    2: ("A 10 m: árboles o arbustal", "#1b7837"),
    3: ("A 10 m: pastizal, cultivo o suelo", "#f4a582"),
    4: ("A 10 m: agua o humedal", "#2166ac"),
    5: ("A 10 m: construido", "#b2182b"),
}
_CAT_10M = {10: 2, 20: 2, 95: 2, 30: 3, 40: 3, 60: 3, 100: 3, 70: 3, 80: 4, 90: 4, 50: 5}


def tabla_homologacion():
    filas = []
    for tipo in [t for t, _ in TIPOS]:
        if tipo not in COMPATIBLE_10M:
            continue
        filas.append({"Tipo de cobertura IDEAM (CLC)": tipo,
                      "Clases ESA WorldCover que la confirman": ", ".join(CLASES_10M[c][0] for c in sorted(COMPATIBLE_10M[tipo])),
                      "Nota": NOTA_HOMOLOGACION.get(tipo, "")})
    return pd.DataFrame(filas)


def _imagen_cruce(ee, ubic, rango, nombres):
    """Imagen con código = id de cobertura IDEAM × 1000 + clase ESA, solo dentro del AEE."""
    unidad_ee, fc = _fc_aee(ee, ubic, rango)
    ids = ee.Dictionary({n: i + 1 for i, n in enumerate(nombres)})
    fc = fc.map(lambda f: f.set("cid", ids.get(ee.String(f.get("COBERTURA")).trim(), 0)))
    cid = fc.reduceToImage(["cid"], ee.Reducer.first()).rename("cid")
    cid = cid.updateMask(cid.gt(0)).clip(unidad_ee)
    return unidad_ee, cid, cid.multiply(1000).add(_wc(ee)).rename("codigo")


def _codigos_compatibles(nombres):
    return [(i + 1) * 1000 + c for i, n in enumerate(nombres)
            for c in COMPATIBLE_10M.get(tipo_cobertura(n), ())]


def cruce_ideam_10m(ubic, zona):
    """
    Área (ha) de cada clase ESA 10 m dentro de cada cobertura IDEAM del AEE.
    Devuelve (matriz por cobertura, resumen por tipo); vacías si no hay coberturas.
    """
    cob = zona["coberturas"]
    if cob.empty:
        return pd.DataFrame(), pd.DataFrame()
    ee = _ee()
    nombres = sorted(cob["COBERTURA"].unique())
    unidad_ee, _, codigo = _imagen_cruce(ee, ubic, zona["rango"], nombres)
    escala = ESCALA_10M.get(zona["rango"], 20)
    r = (ee.Image.pixelArea().divide(10000).addBands(codigo)
         .reduceRegion(ee.Reducer.sum().group(1, "codigo"), unidad_ee, escala, maxPixels=1e11, tileScale=8)
         .getInfo())
    largo = []
    for g in r.get("groups", []):
        cod = int(g["codigo"])
        cid, clase = cod // 1000, cod % 1000
        if 1 <= cid <= len(nombres):
            largo.append((nombres[cid - 1], clase, g["sum"]))
    return armar_cruce(largo)


def armar_cruce(largo):
    """[(cobertura IDEAM, clase ESA, ha)] → (matriz por cobertura, resumen por tipo)."""
    if not largo:
        return pd.DataFrame(), pd.DataFrame()
    df = pd.DataFrame(largo, columns=["Cobertura", "clase", "ha"])
    df["Tipo"] = df["Cobertura"].map(tipo_cobertura)
    df["compatible"] = [c in COMPATIBLE_10M.get(t, ()) for c, t in zip(df["clase"], df["Tipo"])]
    df["Clase ESA"] = df["clase"].map(lambda c: CLASES_10M.get(c, (str(c),))[0])

    def tabla(por):
        m = df.pivot_table(index=por, columns="Clase ESA", values="ha", aggfunc="sum", fill_value=0)
        orden = [CLASES_10M[c][0] for c in sorted(CLASES_10M) if CLASES_10M[c][0] in m.columns]
        m = m[orden]
        m.columns.name = None
        tot = m.sum(axis=1)
        conc = df[df["compatible"]].groupby(por)["ha"].sum().reindex(m.index, fill_value=0)
        m = m.round(1)
        m.insert(0, "Área IDEAM (ha)", tot.round(1))
        m["Concuerda a 10 m (ha)"] = conc.round(1)
        m["% que concuerda"] = (conc / tot.where(tot > 0) * 100).round(1)
        m["Difiere (ha)"] = (tot - conc).round(1)
        return m.sort_values("Área IDEAM (ha)", ascending=False).reset_index()

    matriz = tabla(["Cobertura", "Tipo"]).rename(columns={"Cobertura": "Cobertura IDEAM (CLC)"})
    resumen = tabla("Tipo").rename(columns={"Tipo": "Tipo de cobertura IDEAM"})
    return matriz, resumen


def miniatura_concordancia(ubic, zona, ancho=2048):
    """PNG del mapa de concordancia IDEAM vs 10 m (categorías CONCORDANCIA) y su caja en EPSG:4326."""
    cob = zona["coberturas"]
    if cob.empty:
        return None
    ee = _ee()
    nombres = sorted(cob["COBERTURA"].unique())
    _, cid, codigo = _imagen_cruce(ee, ubic, zona["rango"], nombres)
    compat = _codigos_compatibles(nombres)
    base = _wc(ee).remap(list(_CAT_10M), list(_CAT_10M.values()), 3)
    cat = base.where(codigo.remap(compat, [1] * len(compat), 0).eq(1), 1).updateMask(cid.mask())
    claves = sorted(CONCORDANCIA)
    vis = cat.visualize(min=1, max=len(claves), palette=[CONCORDANCIA[k][1] for k in claves])
    return png_ee(ee, vis, zona["geom"].bounds, ancho), zona["geom"].bounds
