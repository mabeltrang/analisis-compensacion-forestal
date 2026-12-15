# -*- coding: utf-8 -*-
"""Página «Coberturas por dosel»: prueba del método de densidad de dosel sobre un polígono que sube el usuario."""
import io
import os
import tempfile
import zipfile

import geopandas as gpd
import pandas as pd
import streamlit as st
from shapely.ops import unary_union

from core import dosel

MAX_HA = 30_000


def leer_poligonos(datos, nombre):
    """KMZ, KML, shapefile en ZIP o GeoJSON → GeoDataFrame en EPSG:4326 con todas las capas del archivo."""
    import pyogrio
    with tempfile.TemporaryDirectory() as tmp:
        ruta = os.path.join(tmp, os.path.basename(nombre))
        with open(ruta, "wb") as f:
            f.write(datos)
        ext = nombre.lower().rsplit(".", 1)[-1]
        if ext == "kmz":
            with zipfile.ZipFile(ruta) as z:
                kml = next((n for n in z.namelist() if n.lower().endswith(".kml")), None)
                if kml is None:
                    raise ValueError("El KMZ no trae un archivo KML.")
                ruta = os.path.join(tmp, "doc.kml")
                with open(ruta, "wb") as f:
                    f.write(z.read(kml))
        elif ext == "zip":
            ruta = f"zip://{ruta}"
        capas = [c[0] for c in pyogrio.list_layers(ruta)]
        partes = [gpd.read_file(ruta, layer=c) for c in capas]
    gdf = pd.concat([p for p in partes if not p.empty], ignore_index=True) if partes else gpd.GeoDataFrame()
    gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs=partes[0].crs if partes else 4326)
    gdf = gdf[gdf.geometry.notna() & gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"])]
    if gdf.empty:
        raise ValueError("El archivo no trae polígonos.")
    if gdf.crs is None:
        gdf = gdf.set_crs(4326)
    gdf = gdf.to_crs(4326)
    gdf["geometry"] = gdf.geometry.force_2d().buffer(0)
    return gdf.reset_index(drop=True)


@st.cache_data(show_spinner=False, max_entries=4)
def _capas(wkb):
    from shapely import wkb as _wkb
    return dosel.capas_gee(_wkb.loads(wkb))


def render():
    st.markdown("#### Área a analizar")
    st.caption("Sube el polígono del área (KMZ, KML, shapefile en ZIP o GeoJSON). Para la prueba, usa el predio "
               "que ya tienes clasificado con la imagen de 0,5 m y súbelo abajo como referencia.")
    area = st.file_uploader("Polígono del área", type=["kmz", "kml", "zip", "geojson", "json"], key="dosel_area")
    ref = st.file_uploader("Clasificación de referencia (opcional): polígonos con la clase de densidad de dosel",
                           type=["kmz", "kml", "zip", "geojson", "json"], key="dosel_ref")
    c1, c2 = st.columns(2)
    ventana = c1.select_slider("Ventana para calcular la densidad de dosel", options=[30, 50, 70, 90], value=50,
                               format_func=lambda v: f"{v} m")
    altura = c2.slider("Altura mínima para contar como árbol", 3, 10, dosel.ALTURA_ARBOL_M, format="%d m")
    if not st.button("Analizar coberturas", type="primary", disabled=area is None):
        if "dosel_res" not in st.session_state:
            return
    else:
        try:
            gdf = leer_poligonos(area.getvalue(), area.name)
            geom = unary_union(gdf.geometry)
            ha = gdf.to_crs(gdf.estimate_utm_crs()).area.sum() / 10_000
            if ha > MAX_HA:
                st.error(f"El área tiene {ha:,.0f} ha; la prueba admite hasta {MAX_HA:,} ha.".replace(",", "."))
                return
            with st.spinner("Descargando altura de dosel y clasificando…"):
                res = dosel.analizar(geom, ventana, altura, capas=_capas(geom.wkb))
            comp = None
            if ref is not None:
                referencia, columna = dosel.preparar_referencia(leer_poligonos(ref.getvalue(), ref.name))
                comp = dict(dosel.comparar(res, referencia), columna=columna)
            st.session_state["dosel_res"] = (res, comp, area.name.rsplit(".", 1)[0])
        except Exception as e:
            st.error(f"No se pudo hacer el análisis: {e}")
            return
    res, comp, nombre = st.session_state["dosel_res"]

    st.markdown("#### Resultado")
    st.image(dosel.mapa(res, f"Coberturas por densidad de dosel · {nombre}"), width="stretch")
    st.dataframe(res["tabla"], hide_index=True, width="stretch")
    if comp is not None:
        st.markdown("#### Comparación con la referencia")
        if comp["total"] == 0:
            st.warning("La referencia no se cruza con el área analizada.")
        else:
            a, b, c = st.columns(3)
            a.metric("Área comparada", f"{comp['total']:,.1f} ha".replace(".", ","))
            b.metric("Misma clase", f"{comp['exacta']:.0f} %")
            c.metric("Misma clase o la vecina", f"{comp['vecina']:.0f} %")
            st.caption(f"Clase de la referencia leída de la columna «{comp['columna']}». Filas: referencia; "
                       "columnas: este método (ha).")
            st.dataframe(comp["matriz"], width="stretch")
    d1, d2 = st.columns(2)
    d1.download_button("🌍 Polígonos (KMZ)", dosel.kmz(res, f"Coberturas por densidad de dosel · {nombre}"),
                       f"Coberturas_dosel_{nombre}.kmz", "application/vnd.google-earth.kmz")
    xl = io.BytesIO()
    with pd.ExcelWriter(xl) as w:
        res["tabla"].to_excel(w, sheet_name="Coberturas", index=False)
        if comp is not None and comp["total"]:
            comp["matriz"].to_excel(w, sheet_name="Comparación")
    d2.download_button("📊 Tabla (Excel)", xl.getvalue(), f"Coberturas_dosel_{nombre}.xlsx")
    with st.expander("Método y fuentes"):
        st.markdown(f"""
1. **Árboles:** celdas de 10 m con altura de dosel ≥ {res['altura_min']} m en el mapa global de altura de dosel
   2020 de ETH Zürich (Lang et al., 2023), estimado con Sentinel-2 y lidar GEDI. Las celdas con pérdida de bosque
   de Hansen en 2021 o después no cuentan como árbol.
2. **Densidad de dosel:** % de celdas con árboles en una ventana de {res['ventana_m']} m.
3. **Clases:** cortes de densidad de la leyenda CORINE Land Cover para Colombia (< 10, 10–30, 30–50, 50–70 y
   ≥ 70 %). Agua, zonas urbanas y cultivos vienen de ESA WorldCover 2021.
4. **Unidad mínima:** {dosel.UMC_HA:g} ha (mapa 1:10.000), con bordes suavizados.

Es una clasificación preliminar: delimita bien manchas de densidad de árboles, pero no reemplaza la
verificación en campo.
""".replace("0.25", "0,25"))
