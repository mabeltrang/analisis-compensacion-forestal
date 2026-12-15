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


def leer_poligonos(datos, nombre, tipos=("Polygon", "MultiPolygon")):
    """KMZ, KML, shapefile en ZIP o GeoJSON → GeoDataFrame en EPSG:4326 con las geometrías de `tipos`."""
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
    gdf = gdf[gdf.geometry.notna() & gdf.geometry.geom_type.isin(list(tipos))]
    if gdf.empty:
        raise ValueError(f"El archivo {nombre} no trae geometrías del tipo esperado.")
    if gdf.crs is None:
        gdf = gdf.set_crs(4326)
    gdf = gdf.to_crs(4326)
    gdf["geometry"] = gdf.geometry.force_2d()
    if "Polygon" in tipos:
        gdf["geometry"] = gdf.geometry.buffer(0)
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
    dren = st.file_uploader("Drenajes (opcional): capa de drenajes del IGAC (líneas). Sin ella se usa MERIT Hydro",
                            type=["kmz", "kml", "zip", "geojson", "json"], key="dosel_dren")
    ventana = st.select_slider("Ventana para calcular la densidad de dosel", options=[30, 50, 70, 90], value=50,
                               format_func=lambda v: f"{v} m")
    with st.expander("Ajuste fino (calibración)"):
        st.caption("La fracción de copa sale de comparar el NDVI de cada celda con el de un pasto sin árboles y el "
                   "de una copa cerrada. Por defecto se toman de la misma zona. Si da más árboles de los que hay en "
                   "los potreros, sube el NDVI de pasto sin árboles; si el bosque sale menos denso de lo que es, baja "
                   "el de copa cerrada. Deja 0 para automático.")
        c1, c2 = st.columns(2)
        ndvi_pasto = c1.number_input("NDVI de pasto sin árboles", 0.0, 0.6, 0.0, 0.02, format="%.2f")
        ndvi_copa = c2.number_input("NDVI de copa cerrada", 0.0, 0.95, 0.0, 0.02, format="%.2f")
        upa = st.number_input("Cuenca mínima para que MERIT Hydro marque un drenaje (km²)", 0.1, 50.0,
                              dosel.UPA_MIN_KM2, 0.5, format="%.1f",
                              help="Más bajo marca quebradas más pequeñas. No se usa si subes la capa del IGAC.")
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
            with st.spinner("Descargando Sentinel-2 de época seca y clasificando…"):
                lineas = None
                if dren is not None:
                    lineas = dosel.drenajes_de_lineas(leer_poligonos(
                        dren.getvalue(), dren.name, ("LineString", "MultiLineString", "Polygon", "MultiPolygon")))
                res = dosel.analizar(geom, ventana, ndvi_pasto or None, ndvi_copa or None, capas=_capas(geom.wkb),
                                     drenajes=lineas, upa_min_km2=upa)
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
    p, c = res["extremos"]
    st.caption(f"NDVI usado: pasto sin árboles {p:.2f} · copa cerrada {c:.2f}".replace(".", ","))
    with st.expander("Lo que ve el satélite (para revisar)", expanded=True):
        st.image(dosel.imagen_satelite(res), width="stretch")
        st.caption("Si los árboles no se distinguen en la imagen de la izquierda, el método no los puede contar. En "
                   "el histograma, el pasto típico debe quedar sobre la línea amarilla y las copas cerradas sobre la "
                   "verde; si no, fíjalos en «Ajuste fino».")
    with st.expander("Homologación a CORINE Land Cover Colombia", expanded=True):
        st.dataframe(dosel.tabla_homologacion(), hide_index=True, width="stretch")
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
        dosel.tabla_homologacion().to_excel(w, sheet_name="Homologación CLC", index=False)
        if comp is not None and comp["total"]:
            comp["matriz"].to_excel(w, sheet_name="Comparación")
    d2.download_button("📊 Tabla (Excel)", xl.getvalue(), f"Coberturas_dosel_{nombre}.xlsx")
    with st.expander("Método y fuentes"):
        st.markdown(f"""
1. **Imagen:** Sentinel-2 de época seca (enero a marzo de 2024 a 2026), sin nubes (Cloud Score+). Por celda se
   usa el NDVI del percentil 25, el momento más seco: el pasto está café y las copas siguen verdes.
2. **Fracción de copa** de cada celda de 10 m por mezcla lineal del NDVI entre pasto sin árboles
   ({res['extremos'][0]:.2f}) y copa cerrada ({res['extremos'][1]:.2f}). Las celdas se separan en pasto y copa con
   el umbral de Otsu; el pasto es la mediana del grupo bajo (el potrero típico) y la copa el percentil 90 del alto.
3. **Densidad de dosel:** fracción media de copa en una ventana de {res['ventana_m']} m, asignada a las clases de
   la leyenda CORINE Land Cover adaptada para Colombia (IDEAM, 2010): 2.3.1 Pastos limpios (árboles < 30 %),
   2.3.2 Pastos arbolados (30–50 %), 3.1.2 Bosque abierto (50–70 %) y 3.1.1 Bosque denso (> 70 %). Agua, zonas urbanas y
   cultivos vienen de ESA WorldCover 2021.
4. **Unidad mínima:** {dosel.UMC_HA:g} ha (mapa 1:10.000), con bordes suavizados.

5. **Bosque:** una mancha con dosel ≥ 50 % es bosque solo si mide {dosel.BOSQUE_MIN_HA:g} ha o más (definición de
   bosque natural del IDEAM: área mínima 1 ha, dosel ≥ 30 % y altura ≥ 5 m); si es más pequeña, queda en pastos
   arbolados. Si toca un drenaje, es **3.1.4 Bosque de galería y ripario**. Drenajes: {res['fuente_drenajes']}.

Es una clasificación preliminar: delimita bien manchas de densidad de árboles, pero no reemplaza la
verificación en campo.
""".replace("0.25", "0,25"))
