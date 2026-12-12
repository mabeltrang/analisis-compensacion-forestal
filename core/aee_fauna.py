# -*- coding: utf-8 -*-
"""
Fauna potencial del AEE y su probabilidad de presencia en la cobertura objetivo.

1. La lista de especies de cada rango sale de las facetas de GBIF (completa),
   con las categorías de core.fauna_secundaria (MADS, UICN, CITES, migratoria,
   endémica, exótica).
2. Para la zona de análisis se descargan los registros (hasta un tope) y se
   cruzan con las coberturas del Mapa de Ecosistemas: así se sabe cuántos
   registros de cada especie caen en la cobertura objetivo (p. ej. pastos
   limpios) y en qué coberturas aparece la especie.
3. La probabilidad de presencia en la cobertura objetivo (Alta, Media, Baja)
   combina esa evidencia con el hábitat típico de la familia o el género
   (config/fauna_habitat.csv). Cada especie lleva una justificación escrita.
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor

import geopandas as gpd
import pandas as pd

from config import settings
from core import aee
from core import fauna_secundaria as fs
from core import uicn

HABITATS = ["Áreas abiertas", "Generalista", "Borde y árboles dispersos", "Bosque", "Acuático",
            "Áreas artificializadas"]

# Afinidad de cada hábitat de especie con cada tipo de cobertura (aee.TIPOS).
_A, _M, _B = "Alta", "Media", "Baja"
AFINIDAD = {
    "Pastos limpios":                     {"Áreas abiertas": _A, "Generalista": _A, "Borde y árboles dispersos": _M, "Bosque": _B, "Acuático": _B, "Áreas artificializadas": _M},
    "Pastos":                             {"Áreas abiertas": _A, "Generalista": _A, "Borde y árboles dispersos": _M, "Bosque": _B, "Acuático": _B, "Áreas artificializadas": _M},
    "Pastos arbolados o enmalezados":     {"Áreas abiertas": _A, "Generalista": _A, "Borde y árboles dispersos": _A, "Bosque": _B, "Acuático": _B, "Áreas artificializadas": _M},
    "Mosaicos con espacios naturales":    {"Áreas abiertas": _A, "Generalista": _A, "Borde y árboles dispersos": _A, "Bosque": _M, "Acuático": _B, "Áreas artificializadas": _M},
    "Cultivos y mosaicos agrícolas":      {"Áreas abiertas": _A, "Generalista": _A, "Borde y árboles dispersos": _M, "Bosque": _B, "Acuático": _B, "Áreas artificializadas": _M},
    "Áreas abiertas sin vegetación":      {"Áreas abiertas": _M, "Generalista": _M, "Borde y árboles dispersos": _B, "Bosque": _B, "Acuático": _B, "Áreas artificializadas": _M},
    "Vegetación secundaria y arbustales": {"Áreas abiertas": _M, "Generalista": _A, "Borde y árboles dispersos": _A, "Bosque": _M, "Acuático": _B, "Áreas artificializadas": _B},
    "Herbazales y sabanas naturales":     {"Áreas abiertas": _A, "Generalista": _A, "Borde y árboles dispersos": _M, "Bosque": _B, "Acuático": _M, "Áreas artificializadas": _B},
    "Bosque":                             {"Áreas abiertas": _B, "Generalista": _M, "Borde y árboles dispersos": _M, "Bosque": _A, "Acuático": _B, "Áreas artificializadas": _B},
    "Agua y humedales":                   {"Áreas abiertas": _B, "Generalista": _M, "Borde y árboles dispersos": _B, "Bosque": _B, "Acuático": _A, "Áreas artificializadas": _B},
    "Áreas artificializadas":             {"Áreas abiertas": _M, "Generalista": _A, "Borde y árboles dispersos": _B, "Bosque": _B, "Acuático": _B, "Áreas artificializadas": _A},
    "Otras":                              {h: _M for h in HABITATS},
}
_ORDEN = {"Alta": 0, "Media": 1, "Baja": 2}

# Tipos de cobertura que cuentan como "abiertos/transformados" o "naturales cerrados"
# para inferir el hábitat cuando la familia no está en la tabla.
_TIPOS_ABIERTOS = {"Pastos limpios", "Pastos", "Pastos arbolados o enmalezados", "Cultivos y mosaicos agrícolas",
                   "Áreas abiertas sin vegetación", "Herbazales y sabanas naturales", "Mosaicos con espacios naturales"}
_TIPOS_BOSQUE = {"Bosque", "Vegetación secundaria y arbustales"}

INCERTIDUMBRE_MAX_M = 2000   # registros menos precisos no se asignan a una cobertura
TOPE_REGISTROS = 30000       # registros descargados por zona de análisis


# ── Hábitat por taxón ────────────────────────────────────────────────────────
def tabla_habitat():
    """{('familia'|'genero'|'especie', nombre_minúsculas): (hábitat, descripción)}"""
    ruta = os.path.join(settings.CONFIG_DIR, "fauna_habitat.csv")
    salida = {}
    with open(ruta, encoding="utf-8") as f:
        next(f)
        for linea in f:
            partes = linea.rstrip("\n").split(",", 3)
            if len(partes) == 4 and partes[2] in HABITATS:
                salida[(partes[0], partes[1].strip().lower())] = (partes[2], partes[3].strip())
    return salida


def habitat_de(especie, familia, tabla):
    """(hábitat, descripción, nivel) del taxón más específico que esté en la tabla."""
    especie = str(especie or "").strip()
    genero = especie.split(" ")[0] if especie else ""
    for nivel, nombre in (("especie", especie), ("genero", genero), ("familia", str(familia or ""))):
        hit = tabla.get((nivel, nombre.lower()))
        if hit:
            return hit[0], hit[1], nivel
    return None, "", None


# ── Registros de GBIF de la zona de análisis ────────────────────────────────
def registros_zona(geom, grupos, anio_desde=None, tope=TOPE_REGISTROS, avance=lambda t, p: None):
    """
    Descarga registros (speciesKey, lat, lon, incertidumbre) de la zona, hasta
    `tope`. Devuelve (DataFrame, total disponible en GBIF, nota).
    """
    wkts, _ = fs.lotes_wkt(geom)     # la nota de simplificación ya la da fs.consultar
    nota = ""
    claves = {c: fs._clave_clase(c) for g in grupos for c in fs.GRUPOS[g]}
    trabajos = []   # (base, total, grupo)
    for wkt in wkts:
        for grupo in grupos:
            for clase in fs.GRUPOS[grupo]:
                base = {**fs._params(wkt, anio_desde), "classKey": claves[clase]}
                n = fs._get("/occurrence/search", {**base, "limit": 0}).get("count", 0)
                if n:
                    trabajos.append((base, n, grupo))
    total = sum(t[1] for t in trabajos)
    factor = min(1.0, tope / total) if total else 1.0
    paginas = []
    for base, n, grupo in trabajos:
        quiero = min(n, max(300, int(n * factor)), 100_000)
        paginas += [(base, off, min(300, quiero - off), grupo) for off in range(0, quiero, 300)]

    fallidas = []

    def bajar(p):
        base, off, lim, grupo = p
        try:
            j = fs._get("/occurrence/search", {**base, "limit": lim, "offset": off})
        except Exception:      # una página caída no debe tumbar todo el cálculo
            fallidas.append(p)
            return []
        return [{"speciesKey": o.get("speciesKey"), "Especie": o.get("species"), "Grupo": grupo,
                 "lat": o.get("decimalLatitude"), "lon": o.get("decimalLongitude"),
                 "incertidumbre_m": o.get("coordinateUncertaintyInMeters"), "anio": o.get("year"),
                 "gbifID": o.get("key")}
                for o in j.get("results", []) if o.get("speciesKey") and o.get("decimalLatitude") is not None]

    filas = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for i, lote in enumerate(pool.map(bajar, paginas), 1):
            filas += lote
            avance(f"Descargando registros para cruzar con coberturas ({i}/{len(paginas)})",
                   i / max(len(paginas), 1))
    # Las páginas que fallan suelen ser por saturación de GBIF con 8 hilos: se reintentan de a una, con pausa.
    for ronda in range(2):
        if not fallidas:
            break
        pendientes, fallidas[:] = list(fallidas), []
        for i, p in enumerate(pendientes, 1):
            avance(f"Reintentando páginas de GBIF que no respondieron ({i}/{len(pendientes)})", i / len(pendientes))
            time.sleep(3 * (ronda + 1))
            filas += bajar(p)
    df = pd.DataFrame(filas).drop_duplicates("gbifID") if filas else pd.DataFrame(
        columns=["speciesKey", "Especie", "Grupo", "lat", "lon", "incertidumbre_m", "anio", "gbifID"])
    if fallidas:
        if len(fallidas) > 0.3 * len(paginas):
            raise RuntimeError(f"GBIF no respondió en {len(fallidas)} de {len(paginas)} consultas; intenta de nuevo.")
        nota = (f"{len(fallidas)} de {len(paginas)} páginas de registros de GBIF no respondieron y se omitieron. ")
    if total > len(df):
        nota += (f"Para el cruce con coberturas se usaron {len(df):,} de {total:,} registros de GBIF de la zona "
                "(muestra repartida entre grupos y lotes); los conteos por zona sí son completos.").replace(",", ".")
    return df.reset_index(drop=True), total, nota


def cruzar_coberturas(pts, coberturas):
    """Agrega a cada registro su cobertura y tipo (o vacío si cae fuera o es impreciso)."""
    if pts.empty:
        return pts.assign(COBERTURA=None, Tipo=None)
    g = gpd.GeoDataFrame(pts, geometry=gpd.points_from_xy(pts["lon"], pts["lat"]), crs=4326)
    unido = gpd.sjoin(g, coberturas[["COBERTURA", "Tipo", "geometry"]], how="left", predicate="within")
    unido = unido[~unido.index.duplicated(keep="first")]
    imprecisos = pd.to_numeric(unido["incertidumbre_m"], errors="coerce") > INCERTIDUMBRE_MAX_M
    unido.loc[imprecisos, ["COBERTURA", "Tipo"]] = None
    return pd.DataFrame(unido.drop(columns=["geometry", "index_right"], errors="ignore"))


# ── Probabilidad de presencia ────────────────────────────────────────────────
def _afinidad(habitat, tipos_objetivo):
    if not habitat:
        return None
    vals = [AFINIDAD.get(t, AFINIDAD["Otras"]).get(habitat, _M) for t in tipos_objetivo]
    return min(vals, key=_ORDEN.get) if vals else None


def _habitat_por_registros(n_por_tipo):
    """Si la familia no está en la tabla: hábitat inferido de dónde caen los registros."""
    n = sum(n_por_tipo.values())
    if n < 5:
        return None
    abiertos = sum(v for k, v in n_por_tipo.items() if k in _TIPOS_ABIERTOS)
    bosque = sum(v for k, v in n_por_tipo.items() if k in _TIPOS_BOSQUE)
    agua = n_por_tipo.get("Agua y humedales", 0)
    if agua / n >= 0.5:
        return "Acuático"
    if abiertos / n >= 0.6:
        return "Áreas abiertas"
    if bosque / n >= 0.6:
        return "Bosque"
    return "Generalista"


def _frase_coberturas(n_por_cob, n_asignados):
    if not n_asignados:
        return ""
    top = sorted(n_por_cob.items(), key=lambda x: -x[1])[:3]
    return "; ".join(f"{c.lower()} {v / n_asignados:.0%}" for c, v in top)


def probabilidad(esp, pts_cob, objetivos, tipos_objetivo, nombre_objetivo, col_zona, fraccion_objetivo=0.0):
    """
    Agrega a `esp` las columnas de probabilidad en la cobertura objetivo.
      - Alta: hábitat afín a la cobertura asignado por especie o género (o por
        familia con al menos un registro en la cobertura); o ≥3 registros en
        ella con una proporción ≥ max(20 %, mitad de la fracción del AEE que
        ocupa la cobertura). Para especies de bosque o agua se exigen ≥5
        registros y ≥50 %.
      - Media: hábitat de afinidad media; hábitat de familia afín sin registros
        en la cobertura; o hábitat de baja afinidad / sin dato pero con al
        menos un registro en la cobertura.
      - Baja: hábitat de baja afinidad (bosque, agua) y sin registros en la
        cobertura; o sin información de hábitat ni registros.
    """
    tabla = tabla_habitat()
    esp = esp.copy()
    asign = pts_cob.dropna(subset=["COBERTURA"]).copy() if not pts_cob.empty else pts_cob
    if not asign.empty:
        # En la cobertura objetivo según el mapa 1:100.000 y, si hay dato, confirmado a 10 m
        compat = set().union(*(aee.COMPATIBLE_10M.get(t, set()) for t in tipos_objetivo)) or None
        en_cob = asign["COBERTURA"].isin(objetivos)
        if compat and "clase_10m" in asign:
            c10 = pd.to_numeric(asign["clase_10m"], errors="coerce")
            en_cob &= c10.isna() | c10.isin(compat)
        asign["_en_obj"] = en_cob
    por_sp = {k: d for k, d in asign.groupby("speciesKey")} if not asign.empty else {}
    senales = list(esp["Hábitat según UICN"]) if "Hábitat según UICN" in esp else [""] * len(esp)
    filas = []
    for r, senal in zip(esp.itertuples(index=False), senales):
        d = por_sp.get(r.speciesKey)
        n_asig = 0 if d is None else len(d)
        en_obj = 0 if d is None else int(d["_en_obj"].sum())
        n_tipo = {} if d is None else d["Tipo"].value_counts().to_dict()
        n_cob = {} if d is None else d["COBERTURA"].value_counts().to_dict()
        habitat, desc, nivel = habitat_de(r.Especie, r.Familia, tabla)
        fuente = {"especie": "especie", "genero": "género", "familia": "familia"}.get(nivel, "")
        if not habitat:
            habitat = _habitat_por_registros(n_tipo)
            if habitat:
                desc = f"Hábitat inferido de sus registros en el AEE ({_frase_coberturas(n_tipo, n_asig)})"
                fuente = "registros"
        afin = _afinidad(habitat, tipos_objetivo)
        especifico = fuente in ("especie", "género")
        # Evaluación UICN de la especie (opcional): sube o baja la afinidad de la familia
        uso_uicn = ""
        if senal == uicn.ABIERTO and _ORDEN.get(afin, 3) > _ORDEN["Alta"] and any(
                t in _TIPOS_ABIERTOS for t in tipos_objetivo):
            afin = "Media" if afin in ("Baja", None) else "Alta"
            especifico, uso_uicn = True, "Según la evaluación de la UICN usa áreas abiertas o intervenidas"
        elif senal == uicn.BOSQUE and not especifico and afin in ("Alta", "Media"):
            afin, uso_uicn = "Baja", "Según la evaluación de la UICN depende de bosque poco intervenido"
        if uso_uicn:
            fuente = f"{fuente} + UICN" if fuente else "UICN"
        cuota = en_obj / n_asig if n_asig else 0
        umbral = max(0.2, fraccion_objetivo / 2)
        if afin == "Baja" and en_obj >= 5 and cuota >= 0.5:
            prob = "Alta"
        elif afin != "Baja" and en_obj >= 3 and cuota >= umbral:
            prob = "Alta"
        elif afin == "Alta" and (especifico or en_obj >= 1):
            prob = "Alta"
        elif afin in ("Alta", "Media"):
            prob = "Media"      # hábitat de familia afín pero sin registros en la cobertura
        elif en_obj >= 1:
            prob = "Media"
        else:
            prob = "Baja"

        partes = [desc.rstrip(".")] if desc else ["Sin hábitat de referencia para su familia; verificar"]
        if uso_uicn:
            partes.append(uso_uicn)
        obj_txt = nombre_objetivo.lower()
        if en_obj:
            partes.append(f"{en_obj} de {n_asig} {'registro' if n_asig == 1 else 'registros'} de la especie en el "
                          f"AEE {'cae' if en_obj == 1 else 'caen'} en {obj_txt}")
        elif n_asig:
            partes.append(f"{'Su único registro' if n_asig == 1 else f'Ninguno de sus {n_asig} registros'} en el "
                          f"AEE {'no cae' if n_asig == 1 else 'cae'} en {obj_txt} "
                          f"(coberturas: {_frase_coberturas(n_cob, n_asig)})")
        else:
            partes.append("Sin registros con cobertura asignada en la zona de análisis")
        if prob == "Media" and afin in ("Baja", None) and en_obj:
            partes.append("Puede usar la cobertura de paso o en árboles dispersos")
        elif prob == "Media" and afin == "Alta" and not uso_uicn:
            partes.append("Hábitat de la familia afín, sin registros que lo confirmen para la especie")
        filas.append({
            "Hábitat típico": habitat or "Sin dato", "Fuente del hábitat": fuente or "—",
            f"Registros en {nombre_objetivo}": en_obj, "Registros con cobertura": n_asig,
            f"Probabilidad en {nombre_objetivo}": prob,
            "Justificación": ". ".join(partes) + ".",
        })
    extra = pd.DataFrame(filas, index=esp.index)
    return pd.concat([esp, extra], axis=1)


def de_interes(esp):
    """Especies de interés: amenazadas (MADS o UICN CR/EN/VU/NT), endémicas o exóticas."""
    return esp[esp["MADS 0126/2024"].isin(("CR", "EN", "VU"))
               | esp["IUCN"].isin(("CR", "EN", "VU", "NT"))
               | (esp["Endémica"] != "No listada")
               | esp["Exótica o invasora"].map(fs.es_exotica)]


def ordenar_por_probabilidad(esp, col_prob):
    return (esp.assign(_o=esp[col_prob].map(_ORDEN))
            .sort_values(["_o", "Grupo", "Especie"]).drop(columns="_o").reset_index(drop=True))


def resumen_probabilidad(esp, col_prob):
    t = pd.crosstab(esp["Grupo"], esp[col_prob]).reindex(columns=["Alta", "Media", "Baja"], fill_value=0)
    t["Total"] = t.sum(axis=1)
    t.loc["Total"] = t.sum()
    return t.reset_index()


def registros_en_objetivo(pts_cob, objetivos, tipos_objetivo=()):
    if pts_cob.empty:
        return pts_cob
    m = pts_cob["COBERTURA"].isin(objetivos)
    compat = set().union(*(aee.COMPATIBLE_10M.get(t, set()) for t in tipos_objetivo)) if tipos_objetivo else set()
    if compat and "clase_10m" in pts_cob:
        c10 = pd.to_numeric(pts_cob["clase_10m"], errors="coerce")
        m &= c10.isna() | c10.isin(compat)
    return pts_cob[m]
