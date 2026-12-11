# -*- coding: utf-8 -*-
"""
AEE, coberturas y fauna para planes de compensación sin predio definido.

Paso 1: con el KMZ del proyecto calcula el AEE de cada rango (Bioma-Unidad
Biótica × municipio, subzona y zona hidrográfica) y sus coberturas.
Paso 2: consulta la fauna de GBIF y estima su probabilidad de presencia en la
cobertura objetivo (p. ej. pastos limpios).
"""
import re

import pandas as pd
import streamlit as st

from core import aee, aee_fauna as af, aee_salidas as sal
from core import fauna_secundaria as fs

st.set_page_config(page_title="AEE, coberturas y fauna", page_icon="🗺️", layout="wide")
st.title("🗺️ AEE: coberturas y fauna potencial")
st.caption("Para el plan de compensación cuando aún no hay predio: zonificación potencial por rango "
           "(Bioma-Unidad Biótica × municipio, subzona y zona hidrográfica), coberturas del AEE y fauna "
           "de GBIF con su probabilidad de presencia en la cobertura que se va a compensar.")


def _slug(texto):
    return re.sub(r"[^A-Za-z0-9]+", "_", str(texto)).strip("_")[:40] or "proyecto"


@st.cache_data(show_spinner=False, ttl=12 * 3600, max_entries=6)
def _calcular_aee(datos, nombre, rangos):
    geom = fs.leer_poligonos(datos, nombre)
    ubic = aee.ubicar(geom)
    zonas = {r: aee.zona_aee(ubic, r) for r in rangos}
    return geom, ubic, zonas


def _coberturas_kmz(datos, nombre):
    """Nombres de la carpeta 'Coberturas vegetales' del KMZ del proyecto, si la trae."""
    import io
    from core import inputs
    try:
        return list(inputs.extraer_coberturas_de_kmz(io.BytesIO(datos), nombre).keys())
    except Exception:
        return []


# ── Paso 1 ───────────────────────────────────────────────────────────────────
st.subheader("1. Zonificación potencial del AEE y coberturas")
c1, c2 = st.columns([2, 1])
f = c1.file_uploader("KMZ o KML del proyecto (polígono de intervención)", type=["kmz", "kml"])
rangos = c2.multiselect(
    "Rangos", list(aee.RANGOS), default=["Rango 1", "Rango 2"],
    format_func=lambda r: f"{r} · {aee.RANGOS[r]['unidad']} (+{aee.RANGOS[r]['incremento']})",
    help="El Rango 3 (zona hidrográfica) es grande: tarda más y la consulta de fauna se simplifica.")

if st.button("Calcular AEE", type="primary", disabled=not (f and rangos)):
    for k in ("aee_fauna", "aee_png", "aee_docx"):
        st.session_state.pop(k, None)
    with st.spinner("Cruzando bioma, municipio, subzona y zona hidrográfica en Earth Engine..."):
        try:
            geom, ubic, zonas = _calcular_aee(f.getvalue(), f.name, tuple(sorted(rangos)))
            st.session_state["aee"] = dict(geom=geom, ubic=ubic, zonas=zonas, archivo=f.name,
                                           cob_kmz=_coberturas_kmz(f.getvalue(), f.name))
        except Exception as e:
            st.error(f"❌ No se pudo calcular el AEE: {e}")

R = st.session_state.get("aee")
if not R:
    st.info("Sube el KMZ del proyecto y pulsa **Calcular AEE**. Se usa la misma cuenta de Earth Engine de la app.")
    st.stop()

geom, ubic, zonas = R["geom"], R["ubic"], R["zonas"]
m = st.columns(4)
m[0].metric("Municipio", ubic["municipio"], ubic["departamento"], delta_color="off")
m[1].metric("Subzona hidrográfica", ubic["szh"])
m[2].metric("Zona hidrográfica", ubic["zh"])
m[3].metric("Bioma-Unidad Biótica", ubic["bioma"])
if ubic.get("coberturas_proyecto"):
    st.caption("Cobertura del Mapa de Ecosistemas en el polígono del proyecto: " + ", ".join(
        f"{c['COBERTURA']} ({c['ha']:.2f} ha)" for c in ubic["coberturas_proyecto"]))

todas = sorted({c for z in zonas.values() for c in z["coberturas"]["COBERTURA"]})
sugeridas = aee.sugerir_objetivo(todas, R.get("cob_kmz") or [c["COBERTURA"] for c in ubic.get("coberturas_proyecto", [])])
objetivos = st.multiselect(
    "Cobertura objetivo de la compensación (la que pide la resolución, p. ej. pastos limpios)",
    todas, default=sugeridas, key=f"obj_{R['archivo']}")
with st.expander("Opcional: área aprovechada y factor para calcular el área a compensar por rango"):
    ca, cb = st.columns(2)
    at = ca.number_input("Área aprovechada AT (ha)", 0.0, 1e6, 0.0, 0.01)
    fc = cb.number_input("Factor de compensación FC aprobado", 0.0, 20.0, 1.0, 0.05)
atc = {"at": at, "fc": fc} if at else None

st.dataframe(sal.tabla_rangos(ubic, zonas, objetivos, atc), hide_index=True, width="stretch")
for rango, tab in zip(zonas, st.tabs([f"{r} · {zonas[r]['unidad']}" for r in zonas])):
    with tab:
        z = zonas[rango]
        c1, c2 = st.columns([3, 2])
        c1.dataframe(z["tabla"], hide_index=True, width="stretch")
        c2.markdown("**Hectáreas del AEE por medida que admite**")
        c2.dataframe(aee.resumen_medidas(z), hide_index=True, width="stretch")

F = st.session_state.get("aee_fauna")
html = sal.mapa_interactivo(geom, zonas, objetivos, F["pts_obj"] if F else None).get_root().render()
if hasattr(st, "iframe"):
    st.iframe(html, height=560)
else:
    import streamlit.components.v1 as components
    components.html(html, height=560)

base = f"AEE_{_slug(ubic['municipio'])}"


@st.cache_data(show_spinner=False, max_entries=12)
def _png_zona(clave, rango, objs, _geom, _ubic, _z):
    return sal.mapa_zona(_geom, _ubic, _z, list(objs))


d1, d2, d3 = st.columns(3)
d1.download_button("🗺️ KMZ del AEE (rangos y coberturas)",
                   sal.kmz(geom, ubic, zonas, objetivos, F["pts_obj"] if F else None),
                   f"{base}.kmz", "application/vnd.google-earth.kmz")
if d2.button("🖼️ Preparar mapas (PNG)"):
    with st.spinner("Dibujando mapas..."):
        st.session_state["aee_png"] = {
            r: _png_zona(f"{R['archivo']}|{zonas[r]['ha']:.3f}", r, tuple(objetivos), geom, ubic, zonas[r]) for r in zonas}
for r, png in (st.session_state.get("aee_png") or {}).items():
    d2.download_button(f"⬇️ Mapa {r}", png, f"{base}_{r.replace(' ', '')}.png", "image/png", key=f"png_{r}")
d3.download_button("📊 Excel del AEE", sal.excel(ubic, zonas, objetivos, F, atc), f"{base}.xlsx")

# ── Paso 2 ───────────────────────────────────────────────────────────────────
st.divider()
st.subheader("2. Fauna potencial del AEE y probabilidad en la cobertura objetivo")
if not objetivos:
    st.warning("Elige arriba la cobertura objetivo para estimar la probabilidad de presencia.")
c1, c2, c3 = st.columns(3)
zona_an = c1.selectbox("Zona de análisis (cruce de registros con coberturas)", list(zonas),
                       index=min(1, len(zonas) - 1),
                       format_func=lambda r: f"{r} · {zonas[r]['unidad']}",
                       help="Se recomienda el Rango 2 (bioma en la subzona): suele tener registros suficientes.")
grupos = c2.multiselect("Grupos", list(fs.GRUPOS), default=list(fs.GRUPOS))
anio = c3.number_input("Registros desde el año (0 = todos)", 0, 2100, 0)

if st.button("Consultar fauna en GBIF", type="primary", disabled=not (grupos and objetivos)):
    st.session_state.pop("aee_docx", None)
    barra = st.progress(0.0, "Consultando GBIF...")
    try:
        areas = {f"AEE {r}": zonas[r]["geom"] for r in zonas if zonas[r]["geom"] is not None}
        esp, _, fuentes, notas = fs.consultar(
            areas, grupos, anio or None, max_puntos=0, puntos_amenazadas=False,
            avance=lambda t, p: barra.progress(min(p * 0.6, 0.6), t))
        if esp.empty:
            raise ValueError("GBIF no tiene registros de esos grupos en el AEE. Prueba un rango mayor.")
        z = zonas[zona_an]
        pts, total, nota = af.registros_zona(
            z["geom"], grupos, anio or None,
            avance=lambda t, p: barra.progress(0.6 + p * 0.35, t))
        if nota:
            notas.append(nota)
        pts_cob = af.cruzar_coberturas(pts, z["coberturas"])
        nombre_obj = " y ".join(objetivos)
        tipos = sorted({aee.tipo_cobertura(o) for o in objetivos})
        obj = aee.coberturas_objetivo(z, objetivos)
        frac = float(obj["ha"].sum()) / z["ha"] if z["ha"] and not obj.empty else 0.0
        esp = af.probabilidad(esp, pts_cob, objetivos, tipos, nombre_obj, f"Registros AEE {zona_an}", frac)
        col_prob = f"Probabilidad en {nombre_obj}"
        sin_cob = int(pts_cob["COBERTURA"].isna().sum())
        if sin_cob:
            notas.append(f"{sin_cob:,} de {len(pts_cob):,} registros descargados no se asignaron a una cobertura "
                         "(fuera de los polígonos del bioma o con incertidumbre mayor a 2 km).")
        st.session_state["aee_fauna"] = dict(
            esp=esp, fuentes=fuentes, notas=notas, areas=areas, col_prob=col_prob, nombre_obj=nombre_obj,
            pts_obj=af.registros_en_objetivo(pts_cob, objetivos), zona_analisis=zona_an,
            grupos=grupos, anio=anio or None, objetivos=list(objetivos), n_pts=len(pts_cob))
        barra.empty()
        st.rerun()
    except Exception as e:
        barra.empty()
        st.error(f"❌ {e}")

F = st.session_state.get("aee_fauna")
if not F:
    st.stop()
if F["objetivos"] != list(objetivos):
    st.warning("Cambiaste la cobertura objetivo: vuelve a consultar la fauna para actualizar la probabilidad.")
esp, col_prob, nom = F["esp"], F["col_prob"], F["nombre_obj"]
F["metodo"] = sal.texto_metodo_fauna(ubic, F)
for n in F["notas"]:
    st.info(n)
c1, c2 = st.columns(2)
c1.markdown("**Especies por grupo y rango**")
c1.dataframe(fs.resumen(esp, F["areas"]), hide_index=True, width="stretch")
c2.markdown(f"**Probabilidad de presencia en {nom.lower()}**")
c2.dataframe(af.resumen_probabilidad(esp, col_prob), hide_index=True, width="stretch")


def _color(v):
    return {"Alta": "background-color:#c7e9c0", "Media": "background-color:#fee8c8",
            "Baja": "background-color:#f0f0f0"}.get(v, "")


cols = sal._columnas_especies(esp, col_prob, nom)
t1, t2, t3 = st.tabs(["Especies de interés", f"Fauna esperada en {nom.lower()} (Alta)", "Listado completo"])
with t1:
    st.caption("Amenazadas (MADS o UICN, incluida NT), endémicas o exóticas.")
    d = af.ordenar_por_probabilidad(af.de_interes(esp), col_prob)[cols]
    st.dataframe(d.style.map(_color, subset=[col_prob]), hide_index=True, width="stretch")
with t2:
    d = esp[esp[col_prob] == "Alta"].sort_values(f"Registros en {nom}", ascending=False)[cols]
    st.dataframe(d.style.map(_color, subset=[col_prob]), hide_index=True, width="stretch")
with t3:
    d = af.ordenar_por_probabilidad(esp, col_prob)[cols]
    st.dataframe(d.style.map(_color, subset=[col_prob]), hide_index=True, width="stretch")

st.markdown("**Descargas para el plan de compensación**")
if st.button("📄 Preparar informe Word (con mapas)", type="primary"):
    with st.spinner("Dibujando mapas y armando el Word..."):
        mapas = {f"zona {r}": _png_zona(f"{R['archivo']}|{zonas[r]['ha']:.3f}", r, tuple(objetivos), geom, ubic, zonas[r]) for r in zonas}
        mapas["fauna"] = sal.mapa_fauna(geom, zonas[F["zona_analisis"]], objetivos, F["pts_obj"], nom)
        st.session_state["aee_docx"] = sal.word(geom, ubic, zonas, objetivos, mapas, F, atc)
if st.session_state.get("aee_docx"):
    st.download_button("⬇️ Informe Word", st.session_state["aee_docx"], f"{base}_fauna_coberturas.docx")
