# -*- coding: utf-8 -*-
"""
Fauna potencial a partir de información secundaria (GBIF), para el plan de
compensación. No usa los ZIP de la UICN: la categoría global se consulta en GBIF.
La amenaza nacional, CITES, migratorias y endémicas salen de
config/fauna_referencia.csv.
"""
import io
import os
import re
import time
import zipfile
import datetime as dt
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests
from lxml import etree
from pyproj import Transformer
from shapely.geometry import Polygon, mapping
from shapely.geometry.polygon import orient
from shapely.ops import transform, unary_union

from config import settings
from config.nombres import norm_especie

GBIF = "https://api.gbif.org/v1"

# Reptilia ya no existe como clase en GBIF: son tres clases.
GRUPOS = {
    "Aves": ["Aves"],
    "Mamíferos": ["Mammalia"],
    "Reptiles": ["Squamata", "Testudines", "Crocodylia"],
    "Anfibios": ["Amphibia"],
}
COLORES = {"Aves": "#1f77b4", "Mamíferos": "#8c564b", "Reptiles": "#2ca02c", "Anfibios": "#ff7f0e"}
BASES_REGISTRO = ["HUMAN_OBSERVATION", "MACHINE_OBSERVATION", "OBSERVATION",
                  "PRESERVED_SPECIMEN", "MATERIAL_SAMPLE", "MATERIAL_CITATION", "OCCURRENCE"]
AMENAZA = ("CR", "EN", "VU")
IUCN_CODIGOS = {
    "EXTINCT": "EX", "EXTINCT_IN_THE_WILD": "EW", "CRITICALLY_ENDANGERED": "CR",
    "ENDANGERED": "EN", "VULNERABLE": "VU", "NEAR_THREATENED": "NT",
    "LEAST_CONCERN": "LC", "DATA_DEFICIENT": "DD", "NOT_EVALUATED": "NE",
}


# ── Geometrías ───────────────────────────────────────────────────────────────
def leer_poligonos(datos: bytes, nombre: str):
    """Une TODOS los polígonos de un KML/KMZ (respeta huecos)."""
    if nombre.lower().endswith(".kmz"):
        with zipfile.ZipFile(io.BytesIO(datos)) as z:
            kmls = [n for n in z.namelist() if n.lower().endswith(".kml")]
            if not kmls:
                raise ValueError("El KMZ no trae ningún KML.")
            datos = z.read(kmls[0])
    raiz = etree.fromstring(datos, etree.XMLParser(resolve_entities=False, recover=True))

    def anillo(nodo):
        txt = nodo.findtext(".//{*}coordinates") or ""
        return [tuple(map(float, c.split(",")[:2])) for c in txt.split()]

    polys = []
    for p in raiz.iter("{*}Polygon"):
        ext = p.find("{*}outerBoundaryIs")
        if ext is None or len(anillo(ext)) < 3:
            continue
        huecos = [anillo(h) for h in p.findall("{*}innerBoundaryIs") if len(anillo(h)) >= 3]
        polys.append(Polygon(anillo(ext), huecos).buffer(0))
    if not polys:
        raise ValueError("No encontré polígonos en el archivo.")
    return unary_union(polys)


def _proyectar(geom, origen, destino):
    t = Transformer.from_crs(origen, destino, always_xy=True)
    return transform(t.transform, geom)


def area_ha(geom):
    return _proyectar(geom, "EPSG:4326", "EPSG:9377").area / 10000


def con_buffer(geom, metros):
    if not metros:
        return geom
    g = _proyectar(geom, "EPSG:4326", "EPSG:9377").buffer(metros)
    return _proyectar(g, "EPSG:9377", "EPSG:4326")


def _partes(geom):
    if geom.geom_type == "Polygon":
        return [geom]
    return [g for g in getattr(geom, "geoms", []) for g in _partes(g)]


def _wkt(geom):
    anillos = []
    for p in _partes(geom):
        p = orient(p, sign=1.0)   # GBIF exige exterior antihorario
        rs = [p.exterior, *p.interiors]
        anillos.append("(" + ",".join(
            "(" + ",".join(f"{x:.5f} {y:.5f}" for x, y, *_ in r.coords) + ")" for r in rs) + ")")
    if len(anillos) == 1:
        return "POLYGON" + anillos[0]
    return "MULTIPOLYGON(" + ",".join(anillos) + ")"


def lotes_wkt(geom, max_chars=1800, max_lotes=15):
    """
    Divide el área en consultas que GBIF acepta (URL corta). Los polígonos no se
    solapan, así que los registros de cada lote se suman.
    Devuelve (lista de WKT, nota sobre lo que se simplificó u omitió).
    """
    ordenadas = sorted(_partes(geom), key=lambda p: -p.area)
    listas = []
    for p in ordenadas:
        if p.area < ordenadas[0].area * 0.002:
            continue                       # astillas
        g, tol = p, 0.0
        while len(_wkt(g)) > max_chars:
            tol = tol * 1.5 if tol else 0.0002
            g = p.simplify(tol, preserve_topology=True)
            if tol > 0.02:                 # huecos muy complejos: se quitan
                g = Polygon(g.exterior).simplify(tol, preserve_topology=True)
        listas.append(g)
    lotes, actual = [], []
    for g in listas:
        if actual and len(_wkt(unary_union(actual + [g]))) > max_chars:
            lotes.append(actual)
            actual = []
        actual.append(g)
    if actual:
        lotes.append(actual)
    omitidos = max(0, len(lotes) - max_lotes)
    lotes = lotes[:max_lotes]
    consultada = unary_union([g for lote in lotes for g in lote])
    original, real = area_ha(geom), area_ha(consultada)
    nota = ""
    if omitidos or abs(real - original) > original * 0.005:
        nota = (f"Para la consulta se simplificó el polígono: área original {original:,.0f} ha, "
                f"consultada {real:,.0f} ha ({real / original:.0%}).")
    return [_wkt(unary_union(lote)) for lote in lotes], nota


def area_bioma_szh(geom_proyecto):
    """Bioma-Unidad Biótica del área dentro de su subzona hidrográfica (rango 2), vía GEE."""
    import ee
    from core import utils
    ok, msg = utils.init_gee_session()
    if not ok:
        raise RuntimeError(msg)
    area = ee.Geometry(mapping(geom_proyecto))
    zh = ee.FeatureCollection(settings.GEE_ASSETS["zh"])
    eco = ee.FeatureCollection(settings.GEE_ASSETS["ecosistemas"])

    def mayor(fc):
        return fc.filterBounds(area).map(
            lambda f: f.set("_a", f.geometry().intersection(area, 1).area(1))
        ).sort("_a", False).first()

    szh = mayor(zh).get("nom_szh").getInfo()
    bioma = mayor(eco).get("BIOMA_IAvH").getInfo()
    geom_szh = zh.filter(ee.Filter.eq("nom_szh", szh)).geometry()
    g = (eco.filterBounds(geom_szh).filter(ee.Filter.eq("BIOMA_IAvH", bioma))
         .geometry().intersection(geom_szh, 100).dissolve(100).simplify(250).getInfo())
    from shapely.geometry import shape
    s = shape(g)
    polys = _partes(s)
    if not polys:
        raise RuntimeError("El cruce Bioma × subzona salió vacío.")
    return unary_union(polys).buffer(0), bioma, szh


# ── GBIF ─────────────────────────────────────────────────────────────────────
def _get(ruta, params=None, intentos=4, vacio_ok=False):
    for i in range(intentos):
        try:
            r = requests.get(f"{GBIF}{ruta}", params=params, timeout=60)
            if vacio_ok and r.status_code in (204, 404):
                return {}
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError):
            if i == intentos - 1:
                raise
            time.sleep(2 * (i + 1))


def _clave_clase(clase):
    j = _get("/species/match", {"name": clase, "rank": "CLASS", "kingdom": "Animalia", "strict": "true"})
    if not j.get("usageKey") or j.get("matchType") == "NONE":
        raise RuntimeError(f"GBIF no reconoció la clase {clase}.")
    return j["usageKey"]


def _params(wkt, anio_desde):
    p = {"geometry": wkt, "hasCoordinate": "true", "hasGeospatialIssue": "false",
         "occurrenceStatus": "PRESENT", "basisOfRecord": BASES_REGISTRO}
    if anio_desde:
        p["year"] = f"{int(anio_desde)},{dt.date.today().year}"
    return p


def _facet(base, campo):
    """Lista COMPLETA de valores de un campo con su número de registros."""
    salida, off = [], 0
    while True:
        j = _get("/occurrence/search", {**base, "limit": 0, "facet": campo,
                                         "facetLimit": 1000, "facetOffset": off})
        cuentas = j["facets"][0]["counts"] if j.get("facets") else []
        salida += cuentas
        if len(cuentas) < 1000:
            return salida
        off += 1000


def _puntos(base, maximo, grupo):
    filas, off = [], 0
    while off < maximo:
        j = _get("/occurrence/search", {**base, "limit": min(300, maximo - off), "offset": off})
        for o in j.get("results", []):
            if o.get("species") and o.get("decimalLatitude") is not None:
                filas.append({"grupo": grupo, "especie": o["species"],
                              "lat": o["decimalLatitude"], "lon": o["decimalLongitude"],
                              "anio": o.get("year"), "gbifID": o.get("key")})
        off += 300
        if j.get("endOfRecords", True):
            break
    return filas


def referencia():
    path = os.path.join(settings.CONFIG_DIR, "fauna_referencia.csv")
    df = pd.read_csv(path, dtype=str).fillna("")
    return {r["especie"]: r for r in df.to_dict("records")}


# Códigos DANE de departamento (los usan las listas colombianas de GBIF: «CO:88» = San Andrés)
DEPTOS_DANE = {
    "05": "Antioquia", "08": "Atlántico", "11": "Bogotá", "13": "Bolívar", "15": "Boyacá", "17": "Caldas",
    "18": "Caquetá", "19": "Cauca", "20": "Cesar", "23": "Córdoba", "25": "Cundinamarca", "27": "Chocó",
    "41": "Huila", "44": "La Guajira", "47": "Magdalena", "50": "Meta", "52": "Nariño", "54": "Norte de Santander",
    "63": "Quindío", "66": "Risaralda", "68": "Santander", "70": "Sucre", "73": "Tolima", "76": "Valle del Cauca",
    "81": "Arauca", "85": "Casanare", "86": "Putumayo", "88": "San Andrés", "91": "Amazonas", "94": "Guainía",
    "95": "Guaviare", "97": "Vaupés", "99": "Vichada",
}
_INTRODUCIDA = {"INTRODUCED", "INVASIVE", "NATURALISED", "MANAGED"}


def codigo_depto(nombre):
    """Código DANE de un departamento por su nombre (sin tildes ni mayúsculas)."""
    import unicodedata
    def n(t):
        return unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().lower().strip()
    return next((c for c, d in DEPTOS_DANE.items() if n(d) in n(nombre) or n(nombre) in n(d)), None)


_FUENTE_INTRODUCIDAS = re.compile(r"introduc|ex[oó]tic|invas|GRIIS|alien|trasplant", re.I)


def origen_colombia(distribuciones):
    """
    Resume el origen en Colombia según las listas de distribución de GBIF:
      nativa       alguna lista colombiana la da como nativa (NATIVE)
      silvestres   listas colombianas de fauna silvestre que la incluyen sin
                   marcarla como introducida (inventarios regionales, áreas protegidas...)
      introducida  listas que la dan como introducida o que son listas de exóticas
      nacional     introducida en Colombia sin departamento
      deptos       departamentos (código DANE) donde está como introducida o trasplantada
    """
    o = {"nativa": False, "silvestres": 0, "introducida": 0, "nacional": False, "deptos": set(),
         "endemica": False}
    for d in distribuciones:
        pais = str(d.get("country") or "").upper()
        loc = str(d.get("locationId") or "").upper()
        lugar = str(d.get("locality") or "").upper()
        if not (pais == "CO" or re.match(r"\s*(?:ISO[_ ]?3166(?:-2)?:)?CO\b(?!-)", loc) or "COLOMBIA" in lugar):
            continue
        if str(d.get("endemic", "")).lower() == "true":
            o["endemica"] = True
        medio = str(d.get("establishmentMeans") or "").upper()
        lista_exoticas = bool(_FUENTE_INTRODUCIDAS.search(str(d.get("source") or "")))
        if medio == "NATIVE":
            o["nativa"] = True
        elif medio in _INTRODUCIDA:
            o["introducida"] += 1
            deptos = set(re.findall(r"CO\s*[:\-]\s*(\d{2})", loc))
            if deptos:
                o["deptos"] |= deptos
            else:
                o["nacional"] = True
        elif lista_exoticas:
            o["introducida"] += 1
        else:
            o["silvestres"] += 1
    return o


def _nativa(o):
    """Nativa explícita, o presente en muchas listas silvestres y casi nunca como introducida."""
    return o["nativa"] or (o["silvestres"] >= 10 and o["silvestres"] >= 5 * o["introducida"])


def etiqueta_exotica(ref_exotica, origen):
    """
    «Exótica o invasora» de una especie. La lista de referencia (tipo GRIIS)
    incluye especies nativas del continente que solo son introducidas en otras
    regiones (p. ej. San Andrés). Si GBIF la muestra como nativa en Colombia, se
    marca como nativa trasplantada; las invasoras de la referencia solo cambian
    con una lista que la dé explícitamente como nativa.
    """
    nativa = _nativa(origen)
    if ref_exotica in ("Invasora", "Potencial invasora") and not origen["nativa"]:
        return ref_exotica
    if not nativa:
        if ref_exotica:
            return ref_exotica
        return "Introducida (GBIF)" if (origen["nacional"] or origen["deptos"]) else "No listada"
    if origen["deptos"]:
        return "Nativa; trasplantada en " + ", ".join(DEPTOS_DANE.get(c, c) for c in sorted(origen["deptos"]))
    if ref_exotica or origen["nacional"]:
        return "Nativa; introducida en otras regiones"
    return "No listada"


def es_exotica(valor):
    """¿Cuenta como exótica? Las nativas trasplantadas en otros departamentos no."""
    v = str(valor or "")
    return v not in ("", "No listada", "nan") and not v.startswith("Nativa")


def ajustar_a_departamento(esp, departamento):
    """«Nativa; trasplantada en X» pasa a «Trasplantada en X» si X es el departamento del proyecto."""
    if esp.empty or "Exótica o invasora" not in esp:
        return esp
    nombre = DEPTOS_DANE.get(codigo_depto(departamento) or "", "")
    if not nombre:
        return esp
    esp = esp.copy()
    m = esp["Exótica o invasora"].astype(str).str.startswith("Nativa; trasplantada") & \
        esp["Exótica o invasora"].astype(str).str.contains(nombre, regex=False)
    esp.loc[m, "Exótica o invasora"] = f"Trasplantada en {nombre} (nativa de otras regiones)"
    return esp


# Endemismo por distribución de registros: la lista de referencia trae las aves endémicas; para los demás
# grupos se marca como probable endémica la especie con casi todos sus registros de GBIF en Colombia.
UMBRAL_ENDEMICA = 0.97
MIN_REGISTROS_ENDEMICA = 20


def fraccion_colombia(conteos_pais):
    """(fracción de registros en Colombia, total) a partir de la faceta «country» de GBIF."""
    total = sum(int(c.get("count", 0)) for c in conteos_pais)
    co = sum(int(c.get("count", 0)) for c in conteos_pais if c.get("name") == "CO")
    return (co / total if total else 0.0), total


def endemismo_por_registros(conteos_pais):
    f, n = fraccion_colombia(conteos_pais)
    if n >= MIN_REGISTROS_ENDEMICA and f >= UMBRAL_ENDEMICA:
        return f"Probable endémica ({f:.0%} de {n} registros GBIF en Colombia; verificar)".replace("%", " %")
    return ""


def _ficha(clave, ref):
    """Taxonomía, nombre común y categorías de una especie. Marca lo que no se pudo consultar."""
    fallas = []

    def intento(ruta, params=None, vacio_ok=False):
        try:
            return _get(ruta, params, vacio_ok=vacio_ok)
        except Exception:
            fallas.append(ruta)
            return {}

    s = intento(f"/species/{clave}")
    nombre = s.get("canonicalName") or s.get("species") or f"speciesKey {clave}"
    sinonimos = [x.get("canonicalName") for x in
                 intento(f"/species/{clave}/synonyms", {"limit": 100}).get("results", [])]
    comunes = intento(f"/species/{clave}/vernacularNames", {"limit": 100}).get("results", [])
    comun = next((v["vernacularName"] for v in comunes if v.get("language") == "spa"), "")
    ruta_iucn = f"/species/{clave}/iucnRedListCategory"
    j = intento(ruta_iucn, vacio_ok=True)
    iucn = j.get("code") or IUCN_CODIGOS.get(j.get("category", ""), "")
    if ruta_iucn in fallas:
        iucn = "Consulta fallida"

    candidatos = [norm_especie(n) for n in [nombre, *sinonimos] if n]

    def buscar(campo):
        return next((ref[n][campo] for n in candidatos if n in ref and ref[n][campo]), "")

    origen = origen_colombia(intento(f"/species/{clave}/distributions", {"limit": 300}).get("results", []))
    endemica = buscar("endemica") or ("Endémica (GBIF)" if origen["endemica"] else "")
    if not endemica and s.get("class") != "Aves":   # las aves endémicas ya están todas en la referencia
        j = intento("/occurrence/search", {"taxonKey": clave, "facet": "country", "facetLimit": 60, "limit": 0})
        endemica = endemismo_por_registros(next(iter(j.get("facets") or []), {}).get("counts", []))

    return {
        "speciesKey": clave, "Orden": s.get("order", ""), "Familia": s.get("family", ""),
        "Especie": nombre, "Nombre común": comun,
        "MADS 0126/2024": buscar("mads") or "No listada",
        "IUCN": iucn or "Sin dato",
        "CITES": buscar("cites") or "No listada",
        "Migratoria": buscar("migratoria") or "No listada",
        "Endémica": endemica or "No listada",
        "Exótica o invasora": etiqueta_exotica(buscar("exotica"), origen),
        "Otros nombres": ";".join(n for n in sinonimos if n),
        "_fallas": len(fallas),
    }


def consultar(areas: dict, grupos, anio_desde=None, max_puntos=1500, avance=lambda t, p: None,
              puntos_amenazadas=True):
    """
    areas = {nombre: geometría shapely}. Retorna (especies, puntos, fuentes, notas).
    La lista de especies es completa (facetas); los puntos del mapa son una muestra.
    Si falla la consulta de registros se lanza el error: nunca se devuelve una
    lista vacía por culpa de la red.
    """
    conteos, puntos, datasets, notas = {}, [], {}, []
    claves = {c: _clave_clase(c) for g in grupos for c in GRUPOS[g]}
    lotes = {}
    for nombre_area, geom in areas.items():
        lotes[nombre_area], nota = lotes_wkt(geom)
        if nota:
            notas.append(f"{nombre_area}: {nota}")
    pasos = sum(len(v) for v in lotes.values()) * len(claves)
    i = 0
    for nombre_area, wkts in lotes.items():
        tope = max(300, max_puntos // len(wkts)) if max_puntos else 0
        for wkt in wkts:
            for grupo in grupos:
                for clase in GRUPOS[grupo]:
                    avance(f"{nombre_area}: consultando {grupo} ({clase})", i / pasos * 0.5)
                    i += 1
                    base = {**_params(wkt, anio_desde), "classKey": claves[clase]}
                    for f in _facet(base, "speciesKey"):
                        clave = int(f["name"])
                        conteos.setdefault(clave, {"Grupo": grupo})
                        conteos[clave][nombre_area] = conteos[clave].get(nombre_area, 0) + f["count"]
                    for f in _facet(base, "datasetKey"):
                        datasets[f["name"]] = datasets.get(f["name"], 0) + f["count"]
                    if max_puntos:
                        for p in _puntos(base, tope, grupo):
                            puntos.append({**p, "area": nombre_area})
    if not conteos:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), notas

    ref, filas = referencia(), []
    with ThreadPoolExecutor(max_workers=10) as pool:
        for n, ficha in enumerate(pool.map(lambda k: _ficha(k, ref), list(conteos)), 1):
            c = conteos[ficha["speciesKey"]]
            ficha["Grupo"] = c["Grupo"]
            for a in areas:
                ficha[f"Registros {a}"] = c.get(a, 0)
            filas.append(ficha)
            avance(f"Clasificando especie {n} de {len(conteos)}", 0.5 + n / len(conteos) * 0.45)
    esp = pd.DataFrame(filas)
    fallidas = int((esp.pop("_fallas") > 0).sum())
    if fallidas:
        notas.append(f"{fallidas} especies tuvieron alguna consulta fallida en GBIF: "
                     "sus categorías pueden estar incompletas. Vuelve a consultar.")
    cols = ["Grupo", "Orden", "Familia", "Especie", "Nombre común",
            *[f"Registros {a}" for a in areas],
            "MADS 0126/2024", "IUCN", "CITES", "Migratoria", "Endémica",
            "Exótica o invasora", "Otros nombres", "speciesKey"]
    esp = esp[cols].sort_values(["Grupo", "Orden", "Familia", "Especie"]).reset_index(drop=True)

    # Todos los puntos de las especies amenazadas (hasta 300 por especie y área)
    grupo_de = dict(zip(esp["speciesKey"], esp["Grupo"]))
    for clave in (amenazadas(esp)["speciesKey"] if puntos_amenazadas else []):
        for nombre_area, wkt in ((a, w) for a, ws in lotes.items() for w in ws):
            base = {**_params(wkt, anio_desde), "taxonKey": int(clave)}
            for p in _puntos(base, 300, grupo_de[clave]):
                puntos.append({**p, "area": nombre_area})
    pts = pd.DataFrame(puntos)
    if not pts.empty:
        pts = pts.drop_duplicates("gbifID").reset_index(drop=True)

    avance("Consultando las fuentes de los datos", 0.97)
    fuentes = []
    for key, n in sorted(datasets.items(), key=lambda x: -x[1]):
        try:
            d = _get(f"/dataset/{key}")
        except Exception:
            d = {}
        fuentes.append({"Conjunto de datos": d.get("title", key), "DOI": d.get("doi", ""), "Registros (suma de áreas)": n})
    return esp, pts, pd.DataFrame(fuentes), notas


def amenazadas(esp):
    return esp[esp["MADS 0126/2024"].isin(AMENAZA) | esp["IUCN"].isin(AMENAZA)]


def resumen(esp, areas):
    filas = []
    for g, d in esp.groupby("Grupo"):
        fila = {"Grupo": g}
        for a in areas:
            fila[f"Especies {a}"] = int((d[f"Registros {a}"] > 0).sum())
        fila["Amenazadas (MADS o IUCN)"] = len(amenazadas(d))
        fila["CITES"] = int((d["CITES"] != "No listada").sum())
        fila["Migratorias"] = int((d["Migratoria"] != "No listada").sum())
        fila["Endémicas"] = int((d["Endémica"] != "No listada").sum())
        filas.append(fila)
    return pd.DataFrame(filas)
