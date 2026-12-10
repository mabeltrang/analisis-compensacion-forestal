# -*- coding: utf-8 -*-
import streamlit as st

from core import fauna_secundaria as fs, fauna_salidas as sal, fauna_fichas as fi

st.set_page_config(page_title="Fauna secundaria", page_icon="🦜", layout="wide")
st.title("🦜 Fauna potencial con información secundaria")
st.caption("Consulta GBIF para el área de influencia y para el Bioma-Unidad Biótica dentro de la subzona.")

f_ai = st.file_uploader("1. Área de influencia (KMZ o KML)", type=["kmz", "kml"])
buffer_m = st.number_input("Ampliar ese polígono (metros). Déjalo en 0 si ya es el área de influencia.",
                           0, 20000, 0, 100)
modo = st.radio("2. Área regional (Bioma-Unidad Biótica × subzona hidrográfica)",
                ["Calcular automáticamente con Earth Engine", "Subir KMZ", "No incluir"])
f_reg = st.file_uploader("KMZ del área regional", type=["kmz", "kml"]) if modo == "Subir KMZ" else None
grupos = st.multiselect("3. Grupos", list(fs.GRUPOS), default=list(fs.GRUPOS))
anio = st.number_input("4. Registros desde el año (0 = todos)", 0, 2100, 0)
coberturas = st.multiselect("5. Coberturas presentes en el área de influencia", list(fi.HABITATS))


def _secreto(nombre):
    try:
        return st.secrets[nombre]
    except Exception:
        return None


carpeta = _secreto("iucn_drive_folder")
usar_drive = bool(carpeta) and st.checkbox("Usar los ZIP de la UICN guardados en Drive", value=True)
zips = [] if usar_drive else st.file_uploader(
    "6. ZIP de la UICN (opcional: hábitat, amenazas y fichas)", type=["zip"], accept_multiple_files=True)

if st.button("Consultar", type="primary", disabled=not (f_ai and grupos)):
    st.session_state.pop("fauna", None)
    barra = st.progress(0.0, "Leyendo polígonos...")
    try:
        ai = fs.con_buffer(fs.leer_poligonos(f_ai.getvalue(), f_ai.name), buffer_m)
        areas, extra = {"Área de influencia": ai}, []
        if modo == "Subir KMZ":
            if not f_reg:
                raise ValueError("Falta el KMZ del área regional.")
            areas["Área regional"] = fs.leer_poligonos(f_reg.getvalue(), f_reg.name)
        elif modo.startswith("Calcular"):
            barra.progress(0.0, "Calculando Bioma × subzona en Earth Engine...")
            reg, bioma, szh = fs.area_bioma_szh(ai)
            areas["Área regional"] = reg
            extra.append(f"Área regional: Bioma-Unidad Biótica «{bioma}» dentro de la subzona "
                         f"hidrográfica «{szh}».")
        esp, pts, fuentes, notas = fs.consultar(
            areas, grupos, anio or None, avance=lambda t, p: barra.progress(min(p, 1.0), t))
        if esp.empty:
            st.warning("GBIF no tiene registros de esos grupos en las áreas. Amplía el área o los años.")
        else:
            barra.progress(0.98, "Dibujando mapas y armando archivos...")
            fichas, con_uicn = None, False
            try:
                contenidos = (fi.leer_drive(carpeta, dict(st.secrets["gee_credentials"])) if usar_drive
                              else [z.getvalue() for z in zips or []])
                buscados = {fi.norm_especie(n) for a, b in zip(esp["Especie"], esp["Otros nombres"])
                            for n in [a, *b.split(";")] if n}
                evaluaciones = fi.leer_zips(contenidos, buscados)
                con_uicn = bool(contenidos)
                if con_uicn:
                    sin = len(esp)
                    esp, fichas = fi.enriquecer(esp, evaluaciones, coberturas, "Registros Área de influencia")
                    faltan = int((esp["Tendencia poblacional"] == "Sin dato").sum())
                    notas.append(f"Con los ZIP cargados, {faltan} de {sin} especies quedaron sin tendencia "
                                 "poblacional (si son muchas, falta el ZIP de algún grupo).")
            except Exception as e:
                notas.append(f"No se pudieron leer los datos de la UICN, el informe sale sin fichas: {e}")
            metodo = extra + sal.texto_metodo(areas, anio or None, notas, coberturas, con_uicn)
            st.session_state["fauna"] = dict(
                areas=areas, esp=esp, pts=pts, notas=extra + notas,
                html=sal.mapa_interactivo(areas, esp, pts).get_root().render(),
                xlsx=sal.excel(esp, pts, fuentes, areas, metodo, fichas),
                docx=sal.word(esp, fuentes, areas, metodo, sal.mapas_informe(areas, esp, pts), fichas))
    except Exception as e:
        st.error(f"❌ {e}")
    barra.empty()

r = st.session_state.get("fauna")
if r:
    st.caption("Resultados de la última consulta. Si cambias algo arriba, vuelve a consultar.")
    for n in r["notas"]:
        st.info(n)
    st.dataframe(fs.resumen(r["esp"], r["areas"]), hide_index=True)
    if hasattr(st, "iframe"):
        st.iframe(r["html"], height=550)
    else:
        import streamlit.components.v1 as components
        components.html(r["html"], height=550)
    st.caption("El mapa muestra una muestra de registros; la tabla de especies es completa.")
    st.dataframe(r["esp"].drop(columns=["speciesKey", "Otros nombres"]), hide_index=True)
    c1, c2, c3 = st.columns(3)
    c1.download_button("📄 Informe Word", r["docx"], "fauna_secundaria.docx")
    c2.download_button("📊 Excel", r["xlsx"], "fauna_secundaria.xlsx")
    c3.download_button("🗺️ Mapa interactivo", r["html"], "mapa_fauna.html", "text/html")
