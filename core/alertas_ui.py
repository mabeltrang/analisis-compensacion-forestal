# -*- coding: utf-8 -*-
"""Pestaña 'Alertas recientes' (MapBiomas Alerta Colombia)."""
import io
import os
import tempfile
from datetime import date

import ee
import geopandas as gpd
import pandas as pd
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
    elementos = []
    for inicio in range(0, total, 500):
        elementos += tabla.toList(500, inicio).getInfo()
    if not elementos:
        return []
    filas = [{**{k.lower(): v for k, v in e["properties"].items()},
              "geometry": shape(e["geometry"])} for e in elementos]
    gdf = gpd.GeoDataFrame(filas, geometry="geometry", crs="EPSG:4326")
    faltan = [c for c in ("codealerta", "anodetec") if c not in gdf.columns]
    if faltan:
        raise ValueError(f"El asset no tiene la columna {', '.join(faltan)}.")
    return _a_alertas(gdf, caja)


def _credenciales():
    try:
        s = st.secrets["mapbiomas"]
        return s["email"], s["password"]
    except Exception:
        return None, None


def _leer_archivo(archivo):
    """Alertas desde el shapefile (.zip) descargado de la plataforma."""
    sufijo = os.path.splitext(archivo.name)[1].lower()
    with tempfile.TemporaryDirectory() as carpeta:
        ruta = os.path.join(carpeta, "alertas" + sufijo)
        with open(ruta, "wb") as f:
            f.write(archivo.getvalue())
        gdf = gpd.read_file(f"zip://{ruta}" if sufijo == ".zip" else ruta)
    gdf = gdf.set_crs("EPSG:4326") if gdf.crs is None else gdf.to_crs("EPSG:4326")
    gdf.columns = [c if c == "geometry" else c.lower() for c in gdf.columns]
    faltan = [c for c in ("codealerta", "anodetec") if c not in gdf.columns]
    if faltan:
        raise ValueError(f"No parece el shapefile de alertas: falta la columna {', '.join(faltan)}.")
    return gdf[gdf.geometry.notna()]


def _a_alertas(gdf, caja):
    oeste, sur, este, norte = caja
    alertas = []
    for r in gdf.cx[oeste:este, sur:norte].to_dict("records"):
        fecha = r.get("datadetec")
        if fecha is None or pd.isna(fecha) or not str(fecha)[:4].isdigit() or len(str(fecha)) > 25:
            fecha = int(r["anodetec"]) if pd.notna(r["anodetec"]) else ""
        alertas.append({
            "alertCode": r["codealerta"], "detectedAt": str(fecha),
            "areaHa": r.get("areaha"), "sources": [str(r.get("fonte") or "")],
            "geometryWkt": r["geometry"].wkt,
            "vector": r.get("vpressao") if isinstance(r.get("vpressao"), str) else "",
        })
    return alertas


def render(gdf_impacto, ctx):
    st.markdown("### 🛰️ Pérdida reciente de vegetación natural")
    st.caption(
        "Alertas validadas de MapBiomas Alerta Colombia desde 2020. Complementan la "
        "TPACB (Hansen), **no la reemplazan** ni se promedian con ella."
    )

    modo = st.radio("¿Cómo traes las alertas?",
                    ["Ya cargadas en la app", "Subir un archivo", "Conectar con mi cuenta (API)"],
                    horizontal=True, key="mb_modo")
    usar_api = modo.startswith("Conectar")
    email = password = archivo = None
    if usar_api:
        email, password = _credenciales()
        if not email:
            st.info("Escribe tu cuenta de MapBiomas Alerta (o guárdala en los Secrets de la app).")
            email = st.text_input("Correo de MapBiomas Alerta", key="mb_email")
            password = st.text_input("Contraseña", type="password", key="mb_password")
        listo = bool(email and password)
    elif modo.startswith("Ya"):
        st.caption("Usa las alertas guardadas en Earth Engine. Reflejan el día en que se "
                   "subió el archivo; para actualizarlas hay que reemplazarlo.")
        listo = True
    else:
        st.caption("En la plataforma de MapBiomas Alerta entra a **Downloads** y descarga el "
                   "«Shapefile de las Alertas». Súbelo aquí en .zip.")
        archivo = st.file_uploader("Shapefile de alertas", type=["zip", "geojson", "gpkg"],
                                   key="mb_archivo")
        listo = archivo is not None

    poligono = unary_union(list(gdf_impacto.to_crs("EPSG:4326").geometry))
    origen = getattr(archivo, "file_id", modo)
    clave = f"{origen}|{poligono.wkt}|{ctx.get('municipio')}|{ctx.get('szh')}|{ctx.get('zh')}"

    if st.button("Consultar alertas", type="primary", key="mb_consultar",
                 disabled=not listo):
        try:
            with st.spinner("Preparando los límites..."):
                unidades = {"Polígono del KMZ": ("Área de impacto", poligono)}
                for escala, nombre, llave in (
                        ("Municipio", ctx.get("municipio"), "municipio_geom"),
                        ("Subzona hidrográfica", ctx.get("szh"), "szh_geom"),
                        ("Zona hidrográfica", ctx.get("zh"), "zh_geom")):
                    if ctx.get(llave) is not None:
                        unidades[escala] = (nombre, _geometria_gee(f"{llave}|{nombre}", ctx[llave]))
            caja = mapbiomas.caja_envolvente(unidades)
            if usar_api:
                barra = st.progress(0.0, text="Consultando MapBiomas...")
                token = mapbiomas.iniciar_sesion(email, password)
                alertas = mapbiomas.descargar_alertas(
                    token, caja, avance=lambda p, anio: barra.progress(p, text=f"Descargado {anio}"))
                barra.empty()
            elif modo.startswith("Ya"):
                with st.spinner("Leyendo las alertas de Earth Engine..."):
                    alertas = _alertas_gee(settings.ASSET_ALERTAS, tuple(caja))
            else:
                with st.spinner("Leyendo el archivo..."):
                    alertas = _a_alertas(_leer_archivo(archivo), caja)
            with st.spinner("Cruzando alertas con tus polígonos..."):
                st.session_state["mb_resultado"] = (
                    clave, date.today(), mapbiomas.cruzar(alertas, unidades))
        except Exception as e:
            st.error(f"❌ {e}")

    guardado = st.session_state.get("mb_resultado")
    if not guardado or guardado[0] != clave:
        return
    _, fecha, (resumen, por_anio, detalle) = guardado

    st.dataframe(resumen, hide_index=True, use_container_width=True)
    por_vector = pd.DataFrame()
    if not detalle.empty:
        por_vector = (detalle.groupby(["Escala", "Vector de presión"], sort=False)
                      .agg(**{"Alertas": ("Código alerta", "size"),
                              "Hectáreas": ("Área en la unidad (ha)", "sum")})
                      .round(2).reset_index())
        por_vector["% del área"] = (
            100 * por_vector["Hectáreas"]
            / por_vector.groupby("Escala")["Hectáreas"].transform("sum")).round(1)
        st.markdown("**Causa más probable (vector de presión)**")
        st.dataframe(por_vector, hide_index=True, use_container_width=True)
    if not por_anio.empty:
        st.markdown("**Hectáreas por año de detección**")
        st.dataframe(por_anio, hide_index=True, use_container_width=True)
    else:
        st.info("No hay alertas publicadas dentro de estas unidades. Eso no demuestra "
                "que no haya habido pérdida.")
    st.caption(
        f"Consulta: {fecha:%d/%m/%Y}. Solo alertas de 0,1 ha o más; la "
        f"validación puede estar incompleta en algunos años y {fecha.year} es parcial. "
        "El año es el de detección, no necesariamente el de la pérdida."
    )

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as libro:
        resumen.to_excel(libro, sheet_name="Resumen", index=False)
        por_anio.to_excel(libro, sheet_name="Por año", index=False)
        por_vector.to_excel(libro, sheet_name="Por vector", index=False)
        detalle.to_excel(libro, sheet_name="Alertas", index=False)
        pd.DataFrame({"Fuente": [
            "Proyecto MapBiomas Alerta Colombia - Sistema de validación y refinamiento de "
            "alertas de pérdida de vegetación natural. "
            f"https://plataforma.colombia.alerta.mapbiomas.org (consulta: {fecha:%d/%m/%Y})."
        ]}).to_excel(libro, sheet_name="Fuente", index=False)
        for hoja in libro.sheets.values():
            for columna in hoja.columns:
                hoja.column_dimensions[columna[0].column_letter].width = 24
    st.download_button("⬇️ Descargar alertas (Excel)", data=buffer.getvalue(),
                       file_name=f"alertas_{ctx.get('municipio', 'proyecto')}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       key="mb_descarga")
