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
        partes = [gpd.read_file(ruta, layer=c).assign(_capa=c) for c in capas]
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


@st.cache_data(show_spinner=False, max_entries=6)
def _capas(wkb, epoca=dosel.EPOCA):
    from shapely import wkb as _wkb
    return dosel.capas_gee(_wkb.loads(wkb), epoca=epoca)


@st.cache_data(show_spinner=False, max_entries=2)
def _regional(huella):
    """
    Calibración regional con los puntos guardados en el repo (se recalcula si cambian los archivos): compara las
    épocas de imagen con todos los puntos y ajusta la calibración en la que mejor los explica.
    """
    puntos = dosel.cargar_calibraciones()
    x = dosel.ndvi_puntos_gee(puntos)
    epocas, mejor = dosel.comparar_epocas(puntos, x)
    cal = dosel.calibracion_regional(puntos, x[mejor])
    cal.update(epoca=mejor, epocas=epocas)
    return cal


@st.cache_data(show_spinner=False, max_entries=4)
def _epocas_plantilla(datos, nombre):
    """NDVI de los puntos de una plantilla llena en todas las épocas y la época que mejor los explica."""
    puntos = dosel.leer_puntos(datos, nombre)
    epocas, mejor = dosel.comparar_epocas(puntos, dosel.ndvi_puntos_gee(puntos))
    return epocas, mejor


def _huella_calibraciones():
    import hashlib
    df = dosel.cargar_calibraciones()
    return df, hashlib.sha1(df.to_csv(index=False).encode("utf-8")).hexdigest()


def render():
    st.markdown("#### Área a analizar")
    st.caption("Sube el polígono del área (KMZ, KML, shapefile en ZIP o GeoJSON). Para la prueba, usa el predio "
               "que ya tienes clasificado con la imagen de 0,5 m y súbelo abajo como referencia.")
    area = st.file_uploader("Polígono del área", type=["kmz", "kml", "zip", "geojson", "json"], key="dosel_area")
    ref = st.file_uploader("Clasificación de referencia (opcional): polígonos con la clase de densidad de dosel",
                           type=["kmz", "kml", "zip", "geojson", "json"], key="dosel_ref")
    dren = st.file_uploader("Drenajes (opcional): capa de drenajes del IGAC (líneas). Sin ella se usa MERIT Hydro",
                            type=["kmz", "kml", "zip", "geojson", "json"], key="dosel_dren")
    guardados, huella = _huella_calibraciones()
    opciones = ["Automáticas de la zona"]
    if len(guardados) >= 15:
        opciones.insert(0, f"Calibración regional ({len(guardados)} puntos de control en "
                           f"{guardados['Área'].nunique()} áreas)")
    referencias = st.radio("Referencias de NDVI (pasto sin árboles y copa cerrada)", opciones, horizontal=True,
                           help="La regional usa todos los puntos de control fotointerpretados que están guardados en "
                                "la app. Las automáticas separan pasto y copa en la misma zona. Si subes una "
                                "plantilla llena más abajo, manda la de tu área.")
    umbral = st.select_slider(
        "Pastos arbolados desde (% de árboles en la unidad)", options=[15, 20, 25, 30], value=30,
        format_func=lambda v: f"{v} %" + (" (CLC Colombia)" if v == 30 else " (criterio del estudio)"),
        help="La leyenda CLC Colombia (IDEAM, 2010) define pastos arbolados con árboles entre 30 y 50 % de la unidad. "
             "Si la fotointerpretación del área muestra potreros con árboles dispersos que no llegan a 30 %, puedes "
             "bajar el umbral; queda escrito en el mapa, el KMZ, la tabla y el método como criterio del estudio.")
    auto = "Automática: la que mejor explica los puntos de control"
    epoca_sel = st.selectbox(
        "Época de la imagen", [auto] + [v["nombre"] for v in dosel.EPOCAS.values()],
        help="Los árboles de potrero del bosque seco botan las hojas en lo más fuerte de la seca y se confunden con el "
             "pasto. La automática prueba las épocas con los puntos de control guardados (y con tu plantilla, si la "
             "subes) y usa la que mejor separa los potreros con y sin árboles.")
    ventana = st.select_slider(
        "Tamaño de la unidad en que se mide la copa (ventana)", options=[30, 50, 70, 90, 110, 150], value=50,
        format_func=lambda v: f"{v} m (≈ {v * v / 10_000:.2f} ha)".replace(".", ","),
        help="El % de copa de Corine se mide sobre la unidad delimitada. Ventanas pequeñas separan cada grupo de "
             "árboles de su claro; ventanas grandes promedian el potrero completo y dan unidades más grandes y "
             "homogéneas. 50 m es la unidad mínima de un mapa 1:10.000; 110–150 m se parece a delimitar a ojo "
             "potreros de una a dos hectáreas.")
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
            with st.spinner("Probando épocas, descargando Sentinel-2 y clasificando…"):
                lineas = None
                if dren is not None:
                    lineas = dosel.drenajes_de_lineas(leer_poligonos(
                        dren.getvalue(), dren.name, ("LineString", "MultiLineString", "Polygon", "MultiPolygon")))
                cal = regional = None
                if len(guardados) >= 15 and (epoca_sel == auto or referencias.startswith("Calibración regional")):
                    try:
                        regional = _regional(huella)
                    except Exception as e:
                        st.warning(f"No se pudieron usar los puntos de control guardados ({e}); se usan la época por "
                                   "defecto y las referencias automáticas de la zona.")
                if epoca_sel == auto:
                    epoca = regional["epoca"] if regional else dosel.EPOCA
                else:
                    epoca = next(k for k, v in dosel.EPOCAS.items() if v["nombre"] == epoca_sel)
                if (regional and referencias.startswith("Calibración regional") and not (ndvi_pasto or ndvi_copa)
                        and regional["epoca"] == epoca):
                    cal = regional
                elif regional and referencias.startswith("Calibración regional") and not (ndvi_pasto or ndvi_copa):
                    st.info("La calibración regional está hecha con otra época; para esta se usan las referencias "
                            "automáticas de la zona.")
                res = dosel.analizar(geom, ventana, ndvi_pasto or (cal and cal["pasto"]) or None,
                                     ndvi_copa or (cal and cal["copa"]) or None, capas=_capas(geom.wkb, epoca),
                                     drenajes=lineas, upa_min_km2=upa, umbral=umbral, epoca=epoca)
                if cal:
                    res["calibracion"] = cal
                if regional is not None:
                    res["epocas"] = {"tabla": regional["epocas"], "origen": "los puntos de control guardados",
                                     "automatica": epoca_sel == auto}
            referencia = columna = None
            if ref is not None:
                referencia, columna = dosel.preparar_referencia(leer_poligonos(ref.getvalue(), ref.name))
            st.session_state["dosel_res"] = {"res": res, "ref": referencia, "columna": columna,
                                             "nombre": area.name.rsplit(".", 1)[0]}
        except Exception as e:
            st.error(f"No se pudo hacer el análisis: {e}")
            return
    guardado = st.session_state["dosel_res"]
    res, nombre = guardado["res"], guardado["nombre"]

    # La calibración va abajo en la página, pero se resuelve antes para que el resultado ya salga calibrado
    resultado_ui = st.container()
    st.markdown("#### Calibración con puntos de control")
    st.caption(f"1. Descarga los puntos (KMZ) y la plantilla (Excel). 2. En Google Earth, estima qué % de cada cuadro "
               f"de {dosel.LADO_PARCELA_M} × {dosel.LADO_PARCELA_M} m cubren las copas de los árboles y anótalo. "
               "3. Sube la plantilla llena: la app ajusta las dos referencias de NDVI a lo que viste y recalcula "
               "las coberturas, con el error de la calibración.")
    n_pts = st.number_input("Número de puntos", 15, 80, dosel.N_PUNTOS, 5)
    puntos = dosel.puntos_control(res, int(n_pts))
    k1, k2 = st.columns(2)
    k1.download_button("📍 Puntos de control (KMZ)", dosel.kmz_puntos(puntos, f"Puntos de control · {nombre}"),
                       f"Puntos_control_{nombre}.kmz", "application/vnd.google-earth.kmz")
    k2.download_button("📝 Plantilla para anotar la copa (Excel)", dosel.plantilla_puntos(puntos),
                       f"Puntos_control_{nombre}.xlsx")
    cal_reg = res.get("calibracion")
    if cal_reg and cal_reg.get("tipo") == "regional":
        st.info(f"Este resultado usa la **calibración regional**: {cal_reg['n']} puntos de control en "
                f"{cal_reg['areas']} áreas, error medio {cal_reg['error_medio']:.0f} % de copa. Probada en un área "
                f"que no se usó para ajustarla, el error es de {cal_reg['error_validacion']:.0f} % de copa.")
        with st.expander("Validación por área y épocas probadas"):
            st.dataframe(cal_reg["validacion"], hide_index=True, width="stretch")
            st.caption("Cada fila: se ajusta con los puntos de las demás áreas y se mide el error en esta. Es lo "
                       "que se esperaría en un área nueva sin puntos propios. Para sumar tus puntos a la "
                       "calibración regional, envía la plantilla llena para guardarla en la app.")
            if "epocas" in cal_reg:
                st.dataframe(cal_reg["epocas"], hide_index=True, width="stretch")
                st.caption("Épocas de imagen probadas con los puntos guardados, de mejor a peor por el error en "
                           "potreros (copa anotada < 50 %).")
    llena = st.file_uploader("Plantilla llena (Excel o CSV)", type=["xlsx", "csv"], key="dosel_puntos")
    if llena is not None:
        try:
            capas, t, epoca = res["capas"], res["transform"], res.get("epoca", dosel.EPOCA)
            epocas = None
            if epoca_sel == auto:
                try:
                    with st.spinner("Probando las épocas de imagen con tus puntos…"):
                        epocas, mejor = _epocas_plantilla(llena.getvalue(), llena.name)
                    if mejor != epoca:
                        with st.spinner(f"Descargando Sentinel-2 de {dosel.EPOCAS[mejor]['nombre'].lower()}…"):
                            capas, t = _capas(res["geom"].wkb, mejor)
                        epoca = mejor
                except Exception as e:
                    st.warning(f"No se pudieron probar las épocas con tu plantilla ({e}); se mantiene "
                               f"{dosel.EPOCAS[epoca]['nombre'].lower()}.")
            cal = dosel.calibrar(capas, t, dosel.leer_puntos(llena.getvalue(), llena.name))
            res = dosel.analizar(res["geom"], res["ventana_m"], cal["pasto"], cal["copa"],
                                 capas=(capas, t), drenajes=res["drenajes"],
                                 fuente_drenajes=res["fuente_drenajes"], umbral=res.get("umbral", 30), epoca=epoca)
            res["calibracion"] = cal
            if epocas is not None:
                res["epocas"] = {"tabla": epocas, "origen": "tu plantilla", "automatica": True}
            st.markdown("**Calibración con tu plantilla** (reemplaza a la regional o automática en esta área)")
            if epocas is not None:
                st.caption(f"Época usada: **{dosel.EPOCAS[epoca]['nombre']}**, la que mejor explica tus puntos.")
                st.dataframe(epocas, hide_index=True, width="stretch")
            m1, m2, m3 = st.columns(3)
            m1.metric("Puntos usados", cal["n"])
            m2.metric("Error medio", f"{cal['error_medio']:.0f} % de copa")
            m3.metric("R²", f"{cal['r2']:.2f}".replace(".", ","))
            st.caption(f"NDVI calibrado: pasto sin árboles {cal['pasto']:.2f} · copa cerrada {cal['copa']:.2f}. "
                       "Con un error medio de hasta 10–15 % la calibración es buena para separar clases de 20 puntos "
                       "de ancho; si es mayor, revisa los puntos con más diferencia.".replace(".", ",", 2))
            with st.expander("Detalle por punto"):
                st.dataframe(cal["detalle"], hide_index=True, width="stretch")
        except Exception as e:
            st.error(f"No se pudo calibrar: {e}")
    st.markdown("#### Revisión manual")
    st.caption("1. Descarga el KMZ del resultado y ábrelo en Google Earth. 2. Sobre cada zona que veas distinta, "
               "dibuja un polígono (Agregar → Polígono) y ponle de nombre la clase, por ejemplo «2.3.2» o «pastos "
               "arbolados». También puedes editar los polígonos del KMZ o dibujar dentro de la carpeta de una clase. "
               "3. Guarda la carpeta como KMZ (clic derecho → Guardar lugar como) y súbela aquí. Lo que dibujes manda "
               "sobre la clasificación automática; si dos dibujos se cruzan, manda el último.")
    rev = st.file_uploader("Correcciones (KMZ, KML, shapefile en ZIP o GeoJSON)",
                           type=["kmz", "kml", "zip", "geojson", "json"], key="dosel_revision")
    if rev is not None:
        try:
            corr, sin_clase = dosel.preparar_revision(leer_poligonos(rev.getvalue(), rev.name))
            if sin_clase:
                st.warning(f"{sin_clase} polígono(s) no dicen la clase en el nombre ni en la carpeta y no se usaron. "
                           "Nómbralos con el código CLC (por ejemplo «2.3.2») o con el nombre de la cobertura.")
            res = dosel.aplicar_revision(res, corr)
            r = res.get("revision")
            if not r:
                st.info("Las correcciones no caen dentro del área analizada.")
            else:
                m1, m2, m3 = st.columns(3)
                m1.metric("Polígonos de corrección", r["n"])
                m2.metric("Área que cambió de clase", f"{r['ha']:,.2f} ha".replace(",", "@").replace(".", ",")
                          .replace("@", "."))
                m3.metric("Del área analizada", f"{r['pct']:.1f} %".replace(".", ","))
                if len(r["cambios"]):
                    st.dataframe(r["cambios"], hide_index=True, width="stretch")
                st.caption("El mapa, la tabla, el KMZ y el Excel de arriba ya incluyen las correcciones; en el mapa, "
                           "la línea rosada punteada marca lo revisado.")
        except Exception as e:
            st.error(f"No se pudieron leer las correcciones: {e}")
    comp = None
    if guardado["ref"] is not None:
        comp = dict(dosel.comparar(res, guardado["ref"]), columna=guardado["columna"])

    with resultado_ui:
        _mostrar_resultado(res, comp, nombre)


def _texto_revision(res):
    r = res.get("revision")
    if not r:
        return ""
    return (f"   **Revisión manual:** el intérprete revisó la clasificación sobre imagen de alta resolución (Esri World "
            f"Imagery en Google Earth) y corrigió {r['ha']:.2f} ha ({r['pct']:.1f} % del área), en {r['n']} "
            "polígonos; los cambios de clase están en la hoja «Revisión manual» del Excel.\n".replace(".", ",", 2))


def _texto_epocas(res):
    ep = res.get("epocas")
    if not ep or not ep["automatica"] or ep["tabla"].empty:
        return ""
    t = ep["tabla"]
    peor = t.iloc[-1]
    return (f" La época se eligió comparando {len(t)} épocas del año con {ep['origen']}: fue la de menor error en "
            f"potreros ({t.iloc[0]['Error en potreros (% de copa)']:.0f} % de copa, frente a "
            f"{peor['Error en potreros (% de copa)']:.0f} % con {peor['Época de la imagen'].lower()}).")


def _texto_calibracion(res):
    cal = res.get("calibracion")
    if not cal:
        return ("\n   Referencias de NDVI automáticas: sin calibrar con puntos de control.\n")
    if cal.get("tipo") == "regional":
        return (f"\n   **Calibración regional:** las referencias de NDVI se ajustaron por mínimos cuadrados a la copa "
                f"estimada por fotointerpretación en {cal['n']} parcelas de {dosel.LADO_PARCELA_M} × "
                f"{dosel.LADO_PARCELA_M} m de {cal['areas']} áreas; error medio {cal['error_medio']:.0f} % de copa y, "
                f"validado dejando fuera un área a la vez, {cal['error_validacion']:.0f} % de copa en un área "
                "nueva.\n")
    return (f"\n   **Calibración:** las referencias de NDVI se ajustaron por mínimos cuadrados a la copa estimada por "
            f"fotointerpretación en {cal['n']} parcelas de {dosel.LADO_PARCELA_M} × {dosel.LADO_PARCELA_M} m "
            f"repartidas por tramos de NDVI; error medio {cal['error_medio']:.0f} % de copa, R² "
            f"{cal['r2']:.2f}.\n".replace("0.", "0,"))


def _mostrar_resultado(res, comp, nombre):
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
        if res.get("calibracion"):
            cal = res["calibracion"]
            datos = {"Tipo": "Regional" if cal.get("tipo") == "regional" else "Con la plantilla del área",
                     "Puntos de control": cal["n"], "NDVI de pasto sin árboles": cal["pasto"],
                     "NDVI de copa cerrada": cal["copa"], "Error medio (% de copa)": round(cal["error_medio"], 1),
                     "R²": round(cal["r2"], 2)}
            if cal.get("tipo") == "regional":
                datos.update({"Áreas": cal["areas"],
                              "Error en un área nueva (% de copa)": round(cal["error_validacion"], 1)})
            pd.DataFrame({"Dato": list(datos), "Valor": list(datos.values())}).to_excel(
                w, sheet_name="Calibración", index=False)
            fila = len(datos) + 3
            if cal.get("tipo") == "regional" and len(cal["validacion"]):
                cal["validacion"].to_excel(w, sheet_name="Calibración", index=False, startrow=fila)
                fila += len(cal["validacion"]) + 3
            cal["detalle"].to_excel(w, sheet_name="Calibración", index=False, startrow=fila)
        if res.get("epocas") is not None and not res["epocas"]["tabla"].empty:
            res["epocas"]["tabla"].to_excel(w, sheet_name="Épocas de imagen", index=False)
        if res.get("revision"):
            r = res["revision"]
            pd.DataFrame({"Dato": ["Polígonos de corrección", "Área que cambió de clase (ha)",
                                   "% del área analizada"],
                          "Valor": [r["n"], round(r["ha"], 2), round(r["pct"], 1)]}).to_excel(
                w, sheet_name="Revisión manual", index=False)
            if len(r["cambios"]):
                r["cambios"].to_excel(w, sheet_name="Revisión manual", index=False, startrow=6)
    d2.download_button("📊 Tabla (Excel)", xl.getvalue(), f"Coberturas_dosel_{nombre}.xlsx")
    u = res.get("umbral", dosel.UMBRAL_ARBOLADO)
    nota_umbral = ("" if u == dosel.UMBRAL_ARBOLADO else
                   f" **Criterio del estudio:** el límite entre pastos limpios y pastos arbolados se bajó de 30 % "
                   f"(CLC Colombia) a {u} % de árboles, porque la fotointerpretación del área muestra potreros con "
                   "árboles dispersos de copa pequeña que la imagen de 10 m subestima.")
    with st.expander("Método y fuentes"):
        st.markdown(f"""
1. **Imagen:** Sentinel-2 sin nubes (Cloud Score+), noviembre de 2023 a marzo de 2026. Por celda se usa
   {dosel.EPOCAS[res.get('epoca', dosel.EPOCA)]['texto']}.{_texto_epocas(res)}
2. **Fracción de copa** de cada celda de 10 m por mezcla lineal del NDVI entre pasto sin árboles
   ({res['extremos'][0]:.2f}) y copa cerrada ({res['extremos'][1]:.2f}). Las celdas se separan en pasto y copa con
   el umbral de Otsu; el pasto es la mediana del grupo bajo (el potrero típico) y la copa el percentil 90 del alto.
3. **Densidad de dosel:** fracción media de copa en una ventana de {res['ventana_m']} m, asignada a las clases de
   la leyenda CORINE Land Cover adaptada para Colombia (IDEAM, 2010): 2.3.1 Pastos limpios (árboles < {u} %),
   2.3.2 Pastos arbolados ({u}–50 %), 3.1.2 Bosque abierto (50–70 %) y 3.1.1 Bosque denso (> 70 %). Agua, zonas urbanas y
   cultivos vienen de ESA WorldCover 2021.{nota_umbral}
4. **Unidad mínima:** {dosel.UMC_HA:g} ha (mapa 1:10.000), con bordes suavizados.
{_texto_calibracion(res)}
{_texto_revision(res)}5. **Bosque:** una mancha con dosel ≥ 50 % es bosque solo si mide {dosel.BOSQUE_MIN_HA:g} ha o más (definición de
   bosque natural del IDEAM: área mínima 1 ha, dosel ≥ 30 % y altura ≥ 5 m); si es más pequeña, queda en pastos
   arbolados. Si toca un drenaje, es **3.1.4 Bosque de galería y ripario**. Drenajes: {res['fuente_drenajes']}.

Es una clasificación preliminar: delimita bien manchas de densidad de árboles, pero no reemplaza la
verificación en campo.
""".replace("0.25", "0,25"))
