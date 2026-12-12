# -*- coding: utf-8 -*-
"""
Alertas recientes (MapBiomas Alerta Colombia).

Las alertas están guardadas como tabla en Earth Engine (settings.ASSET_ALERTAS).
Para actualizarlas: descargar de nuevo el shapefile y reemplazar ese asset.
"""
from datetime import date

import ee
import streamlit as st
from shapely.geometry import shape
from shapely.ops import unary_union

from config import settings
from core import mapbiomas


@st.cache_data(show_spinner=False, max_entries=8, ttl=6 * 3600)
def _geometria_gee(clave, _geom):
    """Trae una geometría de Earth Engine (simplificada a 100 m) como shapely."""
    return shape(ee.Geometry(_geom).simplify(maxError=100).getInfo())


@st.cache_data(show_spinner=False, max_entries=8, ttl=6 * 3600)
def _alertas_gee(asset, caja):
    """Alertas del asset de Earth Engine que tocan la caja de consulta."""
    tabla = ee.FeatureCollection(asset).filterBounds(ee.Geometry.Rectangle(list(caja)))
    total = tabla.size().getInfo()
    alertas = []
    for inicio in range(0, total, 500):
        for e in tabla.toList(500, inicio).getInfo():
            p = {k.lower(): v for k, v in e["properties"].items()}
            if "codealerta" not in p or "anodetec" not in p:
                raise ValueError("El asset de alertas no tiene las columnas codealerta y anodetec.")
            fecha = str(p.get("datadetec") or "")
            if not (fecha[:4].isdigit() and len(fecha) <= 25):
                fecha = str(int(p["anodetec"]))
            alertas.append({
                "alertCode": p["codealerta"], "detectedAt": fecha, "areaHa": p.get("areaha"),
                "sources": [str(p.get("fonte") or "")], "vector": p.get("vpressao") or "",
                "geometryWkt": shape(e["geometry"]).wkt,
            })
    return alertas


def consultar(gdf_impacto, ctx):
    """Cruza las alertas con el polígono, municipio, subzona y zona hidrográfica."""
    poligono = unary_union(list(gdf_impacto.to_crs("EPSG:4326").geometry))
    unidades = {"Polígono del KMZ": ("Área de impacto", poligono)}
    for escala, nombre, llave in (
            ("Municipio", ctx.get("municipio"), "municipio_geom"),
            ("Subzona hidrográfica", ctx.get("szh"), "szh_geom"),
            ("Zona hidrográfica", ctx.get("zh"), "zh_geom")):
        if ctx.get(llave) is not None:
            unidades[escala] = (nombre, _geometria_gee(f"{llave}|{nombre}", ctx[llave]))
    alertas = _alertas_gee(settings.ASSET_ALERTAS, tuple(mapbiomas.caja_envolvente(unidades)))
    resumen, por_anio, detalle = mapbiomas.cruzar(alertas, unidades)
    vectores = mapbiomas.por_vector(detalle)
    return {
        "fecha": date.today(),
        "principal": mapbiomas.tabla_principal(resumen, detalle, vectores),
        "texto": mapbiomas.redactar(resumen, detalle, vectores),
        "vectores": vectores, "por_anio": por_anio, "detalle": detalle,
    }


def render(resultado, error=None):
    st.markdown("### 🛰️ Pérdida reciente de vegetación natural")
    if resultado is None:
        st.error(f"❌ No se pudieron consultar las alertas: {error}")
        return
    st.caption(f"MapBiomas Alerta Colombia. Consulta: {resultado['fecha']:%d/%m/%Y}. "
               "El texto, las tablas y el detalle salen en el Excel del plan (sección Descargas).")
    st.markdown("**¿Qué está causando la pérdida de vegetación natural?**")
    st.dataframe(resultado["principal"], hide_index=True, use_container_width=True)
    st.markdown("**Texto para el plan**")
    for parrafo in resultado["texto"]:
        st.markdown(parrafo)
    with st.expander("Ver todas las causas y los años"):
        st.dataframe(resultado["vectores"], hide_index=True, use_container_width=True)
        st.dataframe(resultado["por_anio"], hide_index=True, use_container_width=True)
