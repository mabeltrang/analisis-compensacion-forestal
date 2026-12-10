# -*- coding: utf-8 -*-
"""
core/mapbiomas.py

Alertas de pérdida de vegetación natural de MapBiomas Alerta Colombia (API
GraphQL v2) cruzadas con polígonos. Las consultas siguen las del plugin oficial
de QGIS: https://github.com/Lanamara/MapBiomas-Alerta

Es información COMPLEMENTARIA: no reemplaza la TPACB calculada con Hansen.
"""
from datetime import date

import geopandas as gpd
import pandas as pd
import requests
from shapely import make_valid, wkt
from shapely.ops import unary_union

URL_API = "https://plataforma.colombia.alerta.mapbiomas.org/api/v2/graphql"
CRS_AREA = "EPSG:9377"      # MAGNA-SIRGAS origen nacional (áreas en metros)
ANIO_INICIAL = 2020
_POR_PAGINA = 500

_LOGIN = """
mutation SignIn($email: String!, $password: String!) {
  signIn(email: $email, password: $password) { token }
}
"""

_ALERTAS = """
query Alerts($page: Int, $limit: Int, $startDate: BaseDate, $endDate: BaseDate,
             $dateType: DateTypes, $boundingBox: [Float!], $statusName: String,
             $sortField: AlertSortField, $sortDirection: SortDirection) {
  alerts(page: $page, limit: $limit, startDate: $startDate, endDate: $endDate,
         dateType: $dateType, boundingBox: $boundingBox, statusName: $statusName,
         sortField: $sortField, sortDirection: $sortDirection) {
    collection { alertCode areaHa detectedAt publishedAt sources geometryWkt }
    metadata { totalCount }
  }
}
"""


def _graphql(consulta, variables, token=None):
    cabeceras = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.post(URL_API, json={"query": consulta, "variables": variables},
                      headers=cabeceras, timeout=120)
    if r.status_code == 429:
        raise RuntimeError("MapBiomas limitó las consultas. Espera unos minutos.")
    try:
        cuerpo = r.json()
    except ValueError:
        raise RuntimeError(f"MapBiomas respondió algo inesperado (HTTP {r.status_code}).")
    if cuerpo.get("errors"):
        raise RuntimeError("MapBiomas: " + "; ".join(
            e.get("message", "error sin detalle") for e in cuerpo["errors"]))
    r.raise_for_status()
    return cuerpo.get("data") or {}


def iniciar_sesion(email, password) -> str:
    token = (_graphql(_LOGIN, {"email": email, "password": password})
             .get("signIn") or {}).get("token")
    if not token:
        raise RuntimeError("No se pudo iniciar sesión: revisa correo y contraseña.")
    return token


def _alertas_periodo(token, caja, desde, hasta):
    """Todas las alertas publicadas en el rectángulo; falla si llega incompleto."""
    alertas, total, pagina = {}, None, 1
    while total is None or len(alertas) < total:
        data = _graphql(_ALERTAS, {
            "page": pagina, "limit": _POR_PAGINA,
            "startDate": desde, "endDate": hasta, "dateType": "DetectedAt",
            "boundingBox": caja, "statusName": "published",
            "sortField": "ALERT_CODE", "sortDirection": "ASC",
        }, token).get("alerts") or {}
        total = int((data.get("metadata") or {}).get("totalCount") or 0)
        antes = len(alertas)
        for a in data.get("collection") or []:
            alertas[a["alertCode"]] = a
        if len(alertas) == antes:
            break
        pagina += 1
    if len(alertas) < total:
        raise RuntimeError(f"Descarga incompleta ({len(alertas)} de {total} alertas). "
                           "Vuelve a consultar.")
    return list(alertas.values())


def descargar_alertas(token, caja, hasta=None, avance=None):
    """caja = [oeste, sur, este, norte] en grados. Consulta año por año desde 2020."""
    hasta = hasta or date.today()
    anios = range(ANIO_INICIAL, hasta.year + 1)
    alertas = {}
    for i, anio in enumerate(anios):
        fin = min(date(anio, 12, 31), hasta)
        for a in _alertas_periodo(token, caja, f"{anio}-01-01", fin.isoformat()):
            alertas[a["alertCode"]] = a
        if avance:
            avance((i + 1) / len(anios), anio)
    return list(alertas.values())


VECTORES = {"livestock_farming": "Pecuario", "agriculture": "Agrícola",
            "farming": "Agropecuario", "mining": "Minería"}


def cruzar(alertas, unidades):
    """
    unidades: {escala: (nombre, geometría shapely en EPSG:4326)}
    Devuelve (resumen, por_anio, detalle). Las hectáreas son solo la parte de
    cada alerta que cae DENTRO de la unidad.
    """
    def _proyectar(geoms):
        return gpd.GeoSeries(geoms, crs="EPSG:4326").to_crs(CRS_AREA)

    validas = [a for a in alertas if a.get("geometryWkt")]
    geoms = _proyectar([make_valid(wkt.loads(a["geometryWkt"])) for a in validas])

    resumen, filas = [], []
    for escala, (nombre, geom) in unidades.items():
        unidad = make_valid(_proyectar([geom]).iloc[0])
        n, ha = 0, 0.0
        if len(geoms):
            for i in geoms.sindex.query(unidad, predicate="intersects"):
                dentro = geoms.iloc[i].intersection(unidad).area / 10_000
                if dentro < 0.001:      # solo se tocan en el borde
                    continue
                a = validas[i]
                n, ha = n + 1, ha + dentro
                filas.append({
                    "Escala": escala, "Unidad": nombre, "Código alerta": a["alertCode"],
                    "Fecha de detección": str(a.get("detectedAt") or "")[:10],
                    "Año": str(a.get("detectedAt") or "")[:4],
                    "Área en la unidad (ha)": round(dentro, 4),
                    "Área total alerta (ha)": a.get("areaHa"),
                    "Fuentes": ", ".join(a.get("sources") or []),
                    "Vector de presión": VECTORES.get(a.get("vector"), a.get("vector") or "Sin dato"),
                })
        resumen.append({"Escala": escala, "Unidad": nombre,
                        "Área de la unidad (ha)": round(unidad.area / 10_000, 2),
                        "Alertas": n, "Pérdida en alertas (ha)": round(ha, 2)})

    detalle = pd.DataFrame(filas)
    por_anio = pd.DataFrame()
    if not detalle.empty:
        por_anio = (detalle.pivot_table(index="Año", columns="Escala",
                                        values="Área en la unidad (ha)", aggfunc="sum")
                    .fillna(0).round(2).reset_index())
    return pd.DataFrame(resumen), por_anio, detalle


def caja_envolvente(unidades):
    """[oeste, sur, este, norte] que cubre todas las unidades."""
    return list(unary_union([g.envelope for _, g in unidades.values()]).bounds)
