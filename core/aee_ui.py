# -*- coding: utf-8 -*-
"""
Interfaz del AEE + fauna, compartida por la app principal (pestaña «Fauna y AEE»)
y la página suelta. El cálculo arranca solo al cargar el KMZ y corre en segundo
plano (core.aee_proceso); esta parte muestra el avance y los resultados.
"""
import re
import threading

import pandas as pd
import streamlit as st

from core import aee, aee_fauna as af, aee_proceso as proc, aee_salidas as sal
from core import fauna_secundaria as fs

# Salidas ya armadas (mapas, Excel, Word, KMZ, ZIP) por trabajo y cobertura objetivo
_SALIDAS = {}
_CANDADO = threading.Lock()


def _slug(texto):
    return re.sub(r"[^A-Za-z0-9]+", "_", str(texto)).strip("_")[:40] or "proyecto"


def mostrar_html(html, alto):
    """HTML propio (mapas folium) en un iframe; st.iframe reemplaza a components.html."""
    if hasattr(st, "iframe"):
        st.iframe(html, height=alto)
    else:
        import streamlit.components.v1 as components
        components.html(html, height=alto)


def opciones(key):
    """Opciones del cálculo (rangos, grupos, año). Cambiarlas lanza un cálculo nuevo."""
    st.session_state.setdefault(f"{key}_rangos", list(proc.RANGOS_DEFECTO))
    st.session_state.setdefault(f"{key}_grupos", list(fs.GRUPOS))
    st.session_state.setdefault(f"{key}_anio", 0)
    return (tuple(st.session_state[f"{key}_rangos"]), tuple(st.session_state[f"{key}_grupos"]),
            int(st.session_state[f"{key}_anio"]) or None)


def campos_opciones(key):
    """Rangos, grupos y año del AEE y la fauna (van en las opciones avanzadas del formulario)."""
    opciones(key)
    c1, c2, c3 = st.columns([2, 2, 1])
    c1.multiselect(
        "Rangos del AEE", list(aee.RANGOS), key=f"{key}_rangos",
        format_func=lambda r: f"{r} (+{aee.RANGOS[r]['incremento']})",
        help="Por defecto Rangos 1 y 2. " + " · ".join(f"{r}: {v['nombre']}" for r, v in aee.RANGOS.items())
             + ". El Rango 3 (zona hidrográfica) es grande y tarda más.")
    c2.multiselect("Grupos de fauna", list(fs.GRUPOS), key=f"{key}_grupos")
    c3.number_input("Desde el año (0 = todos)", 0, 2100, key=f"{key}_anio")


# ── UICN opcional: solo en memoria de la sesión ─────────────────────────────
@st.cache_data(show_spinner=False, max_entries=2)
def _leer_uicn(archivos):
    from core import uicn
    return uicn.leer(archivos)


def _iniciar_uicn_drive():
    from core import uicn
    carpeta, cred = uicn.config_drive()
    if carpeta:
        uicn.drive_iniciar(carpeta, cred)
    return carpeta


def _cargar_uicn(key):
    from core import uicn
    carpeta = _iniciar_uicn_drive()
    d = uicn.drive_estado()
    with st.expander("🔴 Lista Roja UICN", expanded=False):
        if carpeta:
            if d["estado"] == "listo":
                st.success(f"UICN leída de la carpeta de Drive: {len(d['tabla']):,} especies de fauna."
                           .replace(",", "."))
                for a in d["avisos"]:
                    st.warning(a)
                return
            if d["estado"] == "cargando":
                st.info("⏳ Leyendo los ZIP de la UICN desde Drive...")
                return
            st.error(f"No se pudo leer la UICN desde Drive: {d['error']}. Revisa que la carpeta esté compartida "
                     "(lector) con el correo de la cuenta de servicio. Mientras tanto puedes subir los ZIP aquí.")
        else:
            st.caption("Para leerla sola, configura el secreto `iucn_drive_folder` con el ID de la carpeta de "
                       "Drive y compártela (lector) con la cuenta de servicio de Earth Engine.")
        st.caption(
            "Sube los ZIP que descargaste de la Lista Roja («redlist_species_data_...»). Se leen solo en memoria "
            "durante esta sesión: no se guardan ni se suben al repositorio, y del texto de la evaluación solo se "
            "toma la categoría, la tendencia y si la especie usa áreas abiertas o depende de bosque. El uso "
            "comercial de los datos de la UICN requiere su permiso.")
        fs_ = st.file_uploader("ZIP de la UICN", type=["zip"], accept_multiple_files=True, key=f"{key}_uicn_zips")
        if not fs_:
            st.session_state.pop("uicn_tabla", None)
            return
        archivos = tuple((f.name, f.getvalue()) for f in fs_)
        with st.spinner("Leyendo la UICN..."):
            tabla, avisos = _leer_uicn(archivos)
        for a in avisos:
            st.warning(a)
        if tabla.empty:
            st.warning("Los ZIP no traen evaluaciones de fauna.")
            st.session_state.pop("uicn_tabla", None)
            return
        st.session_state["uicn_tabla"] = (tabla, "|".join(sorted(f"{n}:{len(d)}" for n, d in archivos)))
        st.success(f"{len(tabla):,} especies de fauna con evaluación de la UICN.".replace(",", "."))


def _uicn():
    """Tabla UICN en uso: la de Drive si está lista; si no, la subida a mano en esta sesión."""
    from core import uicn
    d = uicn.drive_estado()
    if d["estado"] == "listo":
        return d["tabla"], d["id"]
    return st.session_state.get("uicn_tabla", (None, ""))


def _uicn_cargando():
    from core import uicn
    return uicn.drive_estado()["estado"] == "cargando"


def arrancar(key, datos_kmz, geom, ctx=None, coberturas_proyecto=(), coberturas_geom=None):
    """Lanza (o reutiliza) el cálculo para este KMZ y estas opciones. No bloquea."""
    rangos, grupos, anio = opciones(key)
    if not rangos or not grupos:
        return None
    _iniciar_uicn_drive()
    cl = proc.clave(datos_kmz, rangos, grupos, anio)
    proc.iniciar(cl, geom=geom, ctx=ctx, rangos=rangos, grupos=grupos, anio=anio,
                 coberturas_proyecto=tuple(coberturas_proyecto), coberturas_geom=coberturas_geom)
    st.session_state[f"{key}_clave"] = cl
    return cl


def trabajo(key):
    cl = st.session_state.get(f"{key}_clave")
    return cl, (proc.estado(cl) if cl else None)


def objetivos_elegidos(key, res):
    k = f"{key}_obj_{st.session_state.get(f'{key}_clave')}"
    nombres = sorted({c for z in res["zonas"].values() for c in z["coberturas"]["COBERTURA"]})
    if k not in st.session_state:
        st.session_state[k] = [o for o in res["objetivos"] if o in nombres]
    return k, nombres


def _info_plancha():
    """Datos del formulario para las planchas (proyecto, técnico, tarjeta, logo); None si no hay."""
    return st.session_state.get("plancha_info")


def _id_info(info):
    if not info:
        return ""
    import hashlib
    logo = hashlib.sha1(info.get("logo") or b"").hexdigest()[:8]
    return f"{info.get('proyecto')}|{info.get('tecnico')}|{info.get('tarjeta')}|{logo}"


def salidas(cl, res, objetivos, atc_por_rango=None, datos_uicn=None, id_uicn="", info=None):
    """Mapas, Excel, Word, KMZ y ZIP de un trabajo; se arman una vez por cobertura objetivo, ATC y UICN."""
    llave = (cl, tuple(objetivos), tuple(sorted((atc_por_rango or {}).items())), id_uicn, _id_info(info))
    with _CANDADO:
        if llave in _SALIDAS:
            return _SALIDAS[llave]
    F = proc.fauna_para(res, objetivos, datos_uicn) if objetivos else None
    mapas = sal.todos_los_mapas(res, F, objetivos, info=info)
    s = {"F": F, "mapas": mapas,
         "excel": sal.excel(res, objetivos, F, atc_por_rango),
         "word": sal.word(res, objetivos, mapas, F, atc_por_rango),
         "kmz": sal.kmz(res, objetivos, F)}
    base = f"AEE_fauna_{_slug(info['proyecto'])}" if info and info.get("proyecto") else None
    s["zip"] = sal.zip_todo(res, objetivos, F, mapas, atc_por_rango, base=base)
    with _CANDADO:
        for k in [k for k in _SALIDAS if k[0] == cl]:   # una versión por trabajo
            _SALIDAS.pop(k)
        _SALIDAS[llave] = s
    return s


# ── Pantalla ─────────────────────────────────────────────────────────────────
def _avance(key):
    """Barra de avance que se refresca sola mientras el cálculo corre."""
    @st.fragment(run_every=2)
    def _barra():
        cl, t = trabajo(key)
        if not t:
            return
        if t["estado"] == "listo" and _uicn_cargando():
            st.progress(0.99, text="⏳ Terminando de leer la UICN desde Drive...")
        elif t["estado"] == "corriendo":
            st.progress(t["avance"], text=f"⏳ {t['texto']}")
            st.caption("Corre en segundo plano: puedes seguir en las otras pestañas. Tarda entre 3 y 8 minutos "
                       "según el tamaño del AEE y los registros de GBIF.")
        else:
            st.rerun()
    _barra()


def _color_prob(v):
    return f"background-color: {sal.COLOR_PROB.get(v, '')}" if v in sal.COLOR_PROB else ""


def render(key, atc_por_rango=None, prefijo_archivo=None):
    """Muestra el estado del cálculo y, al terminar, todos los resultados y descargas."""
    opciones(key)
    _cargar_uicn(key)
    cl, t = trabajo(key)
    if not t:
        st.info("Carga el KMZ del proyecto para calcular el AEE y la fauna.")
        return None
    if t["estado"] == "corriendo" or (t["estado"] == "listo" and _uicn_cargando()):
        _avance(key)
        return None
    if t["estado"] == "error":
        st.error(f"No se pudo calcular el AEE y la fauna: {t['error']}")
        with st.expander("Detalle técnico"):
            st.code(t.get("detalle", ""))
        if st.button("Reintentar", key=f"{key}_reintentar"):
            proc.olvidar(cl)
            st.session_state.pop(f"{key}_clave", None)
            st.rerun()
        return None

    res = t["resultado"]
    u = res["ubic"]
    for a in res.get("avisos", []):
        st.warning(a)
    c = st.columns(4)
    c[0].metric("Área de influencia (municipio)", u["municipio"], u["departamento"])
    c[1].metric("Subzona hidrográfica", u["szh"])
    c[2].metric("Zona hidrográfica", u["zh"])
    c[3].metric("Bioma-Unidad Biótica", u["bioma"].replace("Zonobioma ", "Zonob. ")[:40])

    k_obj, nombres = objetivos_elegidos(key, res)
    objetivos = st.multiselect(
        "Cobertura que se va a compensar (cobertura objetivo)", nombres, key=k_obj,
        help="Se sugiere la del KMZ del proyecto (carpeta «Coberturas vegetales»). Cambiarla recalcula la "
             "probabilidad al instante, sin volver a consultar GBIF.")
    if not objetivos:
        st.info("Elige la cobertura objetivo para ver la probabilidad de presencia de la fauna.")
    with st.spinner("Preparando mapas, Excel, Word y KMZ..."):
        s = salidas(cl, res, objetivos, atc_por_rango, *_uicn(), info=_info_plancha())
    F = s["F"]
    base = prefijo_archivo or f"AEE_fauna_{_slug(u['municipio'])}"

    st.download_button("📦 Descargar todo (ZIP: Excel, Word, KMZ, mapas y CSV)", s["zip"], f"{base}.zip",
                       "application/zip", type="primary", key=f"{key}_zip", width="stretch")
    d = st.columns(3)
    d[0].download_button("📊 Excel", s["excel"], f"{base}.xlsx",
                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=f"{key}_xlsx",
                         width="stretch")
    d[1].download_button("📝 Word (texto para el PCCB)", s["word"], f"{base}.docx",
                         "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                         key=f"{key}_docx", width="stretch")
    d[2].download_button("🌍 KMZ con todo (AEE, coberturas, registros)", s["kmz"], f"{base}.kmz",
                         "application/vnd.google-earth.kmz", key=f"{key}_kmz", width="stretch")

    if "proyecto" in s["mapas"]:
        st.markdown("#### Ecosistemas del proyecto")
        st.image(s["mapas"]["proyecto"])
    st.markdown("#### Zonificación del AEE por rango")
    st.dataframe(sal.tabla_rangos(res, objetivos, atc_por_rango), hide_index=True, width="stretch")
    st.image(s["mapas"]["general"], caption="Rangos anidados: el contorno morado es el municipio (área de "
                                            "influencia) y el azul discontinuo, la subzona hidrográfica.")
    with st.expander("🗺️ Mapa interactivo (capas por rango, 10 m y registros)"):
        mostrar_html(sal.mapa_interactivo(res, objetivos, F).get_root().render(), 600)

    for r, pest in zip(res["zonas"], st.tabs([f"AEE {r}" for r in res["zonas"]])):
        with pest:
            z = res["zonas"][r]
            st.caption(f"**{sal.nombre_area(res, r)}** · {sal._fmt(z['ha'])} ha")
            st.dataframe(z["tabla"], hide_index=True, width="stretch")
            d10 = res.get("detalle_10m", {}).get(r, {})
            if d10:
                cc = st.columns(len(d10))
                for col, (nombre, tabla) in zip(cc, d10.items()):
                    col.markdown(f"**A 10 m · {'todo el AEE' if nombre == 'AEE' else 'dentro de la cobertura objetivo'}**")
                    col.dataframe(tabla, hide_index=True, width="stretch")
            i1, i2 = st.columns(2)
            i1.image(s["mapas"][f"coberturas {r}"])
            if f"10m {r}" in s["mapas"]:
                i2.image(s["mapas"][f"10m {r}"])
            matriz, resumen = res.get("cruce", {}).get(r, (None, None))
            if resumen is not None and not resumen.empty:
                st.markdown("**IDEAM 1:100.000 frente a ESA 10 m: cuánto de cada cobertura concuerda y qué se ve "
                            "a 10 m**")
                for frase in sal._frases_cruce(res, r, objetivos):
                    st.caption(frase)
                st.dataframe(resumen, hide_index=True, width="stretch")
                c1, c2 = st.columns([3, 2])
                if f"concordancia {r}" in s["mapas"]:
                    c1.image(s["mapas"][f"concordancia {r}"])
                with c2.expander("Homologación IDEAM (CLC) → ESA"):
                    st.dataframe(aee.tabla_homologacion(), hide_index=True, width="stretch")
                with c2.expander("Detalle por cobertura IDEAM"):
                    st.dataframe(matriz, hide_index=True, width="stretch")
            c = res.get("cambio", {}).get(r)
            if c:
                from core import aee_cambio
                st.markdown("**Cobertura natural y pérdida de bosque (Hansen, Esri 10 m)**")
                for frase in aee_cambio.resumen_texto(z, c):
                    st.caption(frase)
                for clave, tabla in (("hansen", aee_cambio.tabla_periodos(c)), ("esri", c["tabla_esri"]),
                                     ("natural", None)):
                    if f"{clave} {r}" not in s["mapas"]:
                        continue
                    c1, c2 = st.columns([3, 2])
                    c1.image(s["mapas"][f"{clave} {r}"])
                    if tabla is not None and not tabla.empty:
                        c2.dataframe(tabla, hide_index=True, width="stretch")
                    if clave == "hansen":
                        with c2.expander("Pérdida por año"):
                            st.dataframe(c["tabla_perdida"], hide_index=True, width="stretch")

    if F is None:
        return res
    esp, col = F["esp"], F["col_prob"]
    st.markdown(f"#### Fauna potencial y probabilidad en {F['nombre_obj'].lower()}")
    m = st.columns(4)
    vc = esp[col].value_counts()
    m[0].metric("Especies en el AEE", len(esp))
    m[1].metric("Probabilidad alta", int(vc.get("Alta", 0)))
    m[2].metric("Media", int(vc.get("Media", 0)))
    m[3].metric("Registros en la cobertura", len(F["pts_obj"]))
    a, b = st.columns([1, 2])
    a.dataframe(af.resumen_probabilidad(esp, col), hide_index=True, width="stretch")
    b.image(s["mapas"]["fauna"])
    st.markdown("**Especies de interés (amenazadas, endémicas o exóticas): por qué su presencia es alta, media o "
                "baja**")
    ti = sal.tabla_interes_agrupada(F)
    st.dataframe(ti.style.map(_color_prob, subset=["Presencia esperada"]), hide_index=True, width="stretch")
    with st.expander("Fauna con probabilidad alta en la cobertura objetivo"):
        st.dataframe(sal.tabla_esperada(F, 1000), hide_index=True, width="stretch")
    with st.expander("Listado completo de fauna potencial"):
        cols = sal.columnas_especies(F)
        st.dataframe(af.ordenar_por_probabilidad(esp, col)[cols].style.map(_color_prob, subset=[col]),
                     hide_index=True, width="stretch")
    with st.expander("Método y notas"):
        for p in sal.texto_metodo_fauna(res, F):
            st.markdown(p)
    return res


def zip_listo(key, atc_por_rango=None):
    """El ZIP del AEE y la fauna si ya está armado (para la pestaña Exportar), o None."""
    cl, t = trabajo(key)
    if not t or t["estado"] != "listo" or _uicn_cargando():
        return None, t
    res = t["resultado"]
    objetivos = st.session_state.get(f"{key}_obj_{cl}", res["objetivos"])
    return salidas(cl, res, objetivos, atc_por_rango, *_uicn(), info=_info_plancha()), t
