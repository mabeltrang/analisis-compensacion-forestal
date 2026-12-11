# -*- coding: utf-8 -*-
"""
AEE, coberturas y fauna sin inventario: solo con el KMZ del proyecto.

Es el mismo proceso de la pestaña «🦜 AEE y fauna» de la app principal; sirve
cuando todavía no hay inventario forestal o se quiere mirar otro polígono.
"""
import streamlit as st

from core import aee_ui
from core import fauna_secundaria as fs

st.set_page_config(page_title="AEE, coberturas y fauna", page_icon="🦜", layout="wide")
st.title("🦜 AEE: coberturas y fauna potencial")
st.caption("Zonificación potencial del AEE por rango (bioma del proyecto en el municipio, la subzona y la zona "
           "hidrográfica), coberturas a 1:100.000 y a 10 m, y fauna de GBIF con su probabilidad de presencia en "
           "la cobertura que se va a compensar. En la app principal esto corre solo al cargar el KMZ.")

f = st.file_uploader("KMZ o KML del proyecto (polígono de intervención)", type=["kmz", "kml"])
if f:
    datos = f.getvalue()
    try:
        geom = fs.leer_poligonos(datos, f.name)
        cobs = []
        try:
            import io
            from core import inputs
            cobs = list(inputs.extraer_coberturas_de_kmz(io.BytesIO(datos), f.name))
        except Exception:
            pass
        aee_ui.arrancar("aee_pag", datos, geom, None, cobs)
    except Exception as e:
        st.error(f"No se pudo leer el KMZ: {e}")

aee_ui.render("aee_pag")
