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
    "Rango 1": {"unidad": "Municipio", "incremento": 0.0},
    "Rango 2": {"unidad": "Subzona hidrográfica", "incremento": 0.3},
    "Rango 3": {"unidad": "Zona hidrográfica", "incremento": 0.6},
}
# Tolerancia de simplificación (m) al traer polígonos de Earth Engine. Crece
# con el tamaño de la unidad para que la consulta no se vuelva enorme.
TOLERANCIA_M = {"Rango 1": 25, "Rango 2": 60, "Rango 3": 120}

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
    return fila["municipio"], fila["departamento"], _valida(fila.geometry)


def ubicar(geom_proyecto):
    """
    Municipio, departamento, SZH, ZH y Bioma-Unidad Biótica del proyecto, con
    las geometrías de las tres unidades (shapely, EPSG:4326).
    """
    ee = _ee()
    municipio, depto, geom_mun = _municipio_local(geom_proyecto)
    area = ee.Geometry(mapping(geom_proyecto))
    zh_fc = ee.FeatureCollection(settings.GEE_ASSETS["zh"])
    eco_fc = ee.FeatureCollection(settings.GEE_ASSETS["ecosistemas"])

    zh_aqui = _gdf_ee(ee, zh_fc.filterBounds(area).select(["nom_zh", "nom_szh"]))
    szh = _mayor_interseccion(zh_aqui, geom_proyecto, "nom_szh")
    if not szh:
        raise RuntimeError("No se encontró la subzona hidrográfica del proyecto.")
    zh = zh_aqui.loc[zh_aqui["nom_szh"] == szh, "nom_zh"].iloc[0]

    eco_aqui = _gdf_ee(ee, eco_fc.filterBounds(area).select(["BIOMA_IAvH", "COBERTURA", "GRADO_TRAN"]))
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
    geom_szh = _valida(unary_union(zh_todo.loc[zh_todo["nom_szh"] == szh].geometry))
    geom_zh = _valida(unary_union(zh_todo.geometry))
    return {
        "municipio": municipio, "departamento": depto, "szh": szh, "zh": zh, "bioma": bioma,
        "coberturas_proyecto": cob_proyecto,
        "unidades": {"Rango 1": (f"Municipio de {municipio}", geom_mun),
                     "Rango 2": (f"Subzona hidrográfica {szh}", geom_szh),
                     "Rango 3": (f"Zona hidrográfica {zh}", geom_zh)},
    }


def zona_aee(ubic, rango):
    """
    AEE de un rango: polígonos del Mapa de Ecosistemas del mismo BIOMA_IAvH,
    recortados a la unidad del rango. Devuelve dict con la geometría unida, el
    GeoDataFrame de coberturas y la tabla de áreas.
    """
    ee = _ee()
    nombre_unidad, geom_unidad = ubic["unidades"][rango]
    tol = TOLERANCIA_M[rango]
    unidad_ee = ee.Geometry(mapping(geom_unidad.simplify(tol / 111_000)))
    fc = (ee.FeatureCollection(settings.GEE_ASSETS["ecosistemas"])
          .filterBounds(unidad_ee)
          .filter(ee.Filter.eq("BIOMA_IAvH", ubic["bioma"]))
          .select(["COBERTURA", "GRADO_TRAN"]))
    eco = _gdf_ee(ee, fc, tol)
    return armar_zona(eco, geom_unidad, nombre_unidad, rango)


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
