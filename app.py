# -*- coding: utf-8 -*-
"""
App de Planes de Compensación Biótica — Unergy Energía Digital S.A.S. E.S.P.
Manual 2026 (Resolución 0305/2026 MADS) — Versión 7

Cambios v7:
- Criterio B corregido: VU=0.4 / EN=0.6 / CR=1.0 (Tabla 4 Manual 2026). NT=0.
- Criterio B usa un único valor por individuo: máximo entre MADS/CITES/IUCN
  (ya no se presentan escenarios separados oficial/CITES/UICN).
- Rediseño UI: colores corporativos Unergy, tabs, cards de métricas.
"""

import streamlit as st
import pandas as pd
import datetime, html, os, re, tempfile, io
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter

from core import inputs, contexto, inventario, atc, utils, iniciativas
from core.atc import (
    adicionalidad_conservar,
    adicionalidad_conservar_anual,
    adicionalidad_restaurar,
)
from config import settings
from config.ecosistemas_k import ECOSISTEMAS_K, k_por_ecosistema, DEFAULT_ECOSISTEMA
from config.generos_alta_amenaza import es_genero_alta_amenaza
from config.zonas_vida import detectar_zona_vida, ZONAS_VIDA
from core import alertas_ui
from core.siembra import leer_especies_inventario, armar_lista_siembra
from core import aee_ui, corridas, estilo_unergy

# ══════════════════════════════════════════════════════════════════════════════
# CONFIG Y ESTILOS
# ══════════════════════════════════════════════════════════════════════════════
st.set_page_config(
    page_title="Compensación Biótica · Unergy",
    page_icon="🌿",
    layout="wide",
)


# Dos herramientas en la misma app (menú arriba): la página elegida decide qué se muestra.
def _herramienta_compensacion():
    pass


def _herramienta_vedas():
    pass


_PAGINA = st.navigation([
    st.Page(_herramienta_compensacion, title="Compensación", icon=":material/forest:", url_path="compensacion",
            default=True),
    st.Page(_herramienta_vedas, title="Especies en veda", icon=":material/rule:", url_path="especies-en-veda"),
], position="top")
_ES_VEDAS = _PAGINA.title == "Especies en veda"
# Pestaña de resultados (se abre desde el formulario): conserva el diseño morado con pestañas
_ES_RESULTADOS = not _ES_VEDAS and bool(st.query_params.get("corrida"))

PURPLE      = "#7B4CC9"
PURPLE_DARK = "#2D1B4E"
PURPLE_LIGHT= "#D9CEEF"
PURPLE_MID  = "#9B6FE8"
WHITE       = "#FFFFFF"
GRAY_TEXT   = "#3A3A52"

st.markdown(f"""
<style>
  /* ── Fondo general: blanco puro para máximo contraste ── */
  .stApp {{ background-color: #FFFFFF; }}

  /* ── Texto base oscuro — SIN tocar code/pre para no romper bloques de código ── */
  .stApp p, .stApp li {{ color: #1A1A2E; }}

  /* ── Fix contraste: cualquier encabezado (###, ####...) sin clase propia ──
     hereda color oscuro por defecto. Las reglas más específicas de abajo
     (.unergy-header h1, .section-header h3, sidebar h3, etc.) tienen la
     MISMA especificidad pero se declaran después, así que siguen ganando
     y mantienen su color (blanco / morado) sin que esta regla las pise. ── */
  .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp h6 {{
    color: #1A1A2E !important;
  }}

  /* ── Header corporativo ── */
  .unergy-header {{
    background: {PURPLE_DARK};
    padding: 18px 32px 14px 32px;
    border-radius: 12px;
    margin-bottom: 20px;
    display: flex;
    align-items: center;
    gap: 18px;
  }}
  .unergy-header h1 {{
    color: #FFFFFF !important;
    font-size: 1.55rem;
    font-weight: 700;
    margin: 0;
  }}
  .unergy-header p {{
    color: #C5B3F0 !important;
    font-size: 0.82rem;
    margin: 2px 0 0 0;
  }}
  .unergy-logo {{ font-size: 2.4rem; line-height: 1; }}

  /* ── Tabs ── */
  .stTabs [data-baseweb="tab-list"] {{
    gap: 4px;
    background: {PURPLE_LIGHT};
    border-radius: 10px;
    padding: 4px;
    border: 1px solid #B8A9E0;
  }}
  /* Quitar línea indicadora default (la roja) */
  .stTabs [data-baseweb="tab-highlight"] {{
    display: none !important;
    background: transparent !important;
  }}
  .stTabs [data-baseweb="tab-border"] {{
    display: none !important;
  }}
  .stTabs [data-baseweb="tab"] {{
    border-radius: 8px !important;
    color: {PURPLE_DARK} !important;
    font-weight: 700 !important;
    font-size: 0.85rem !important;
    padding: 7px 18px !important;
    border: none !important;
    background: transparent !important;
  }}
  .stTabs [data-baseweb="tab"]:hover {{
    background: rgba(123,76,201,0.12) !important;
  }}
  .stTabs [aria-selected="true"] {{
    background: {PURPLE} !important;
    color: #FFFFFF !important;
    border-radius: 8px !important;
  }}
  /* Texto dentro del tab activo */
  .stTabs [aria-selected="true"] p,
  .stTabs [aria-selected="true"] span,
  .stTabs [aria-selected="true"] div {{
    color: #FFFFFF !important;
  }}

  /* ── Cards métricas ── */
  .metric-card {{
    background: #FFFFFF;
    border: 2px solid {PURPLE_LIGHT};
    border-left: 5px solid {PURPLE};
    border-radius: 10px;
    padding: 14px 18px;
    margin-bottom: 10px;
    box-shadow: 0 1px 4px rgba(123,76,201,0.08);
  }}
  .metric-card .label {{
    font-size: 0.72rem;
    color: #5A5A72 !important;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.6px;
    margin-bottom: 4px;
  }}
  .metric-card .value {{
    font-size: 1.35rem;
    font-weight: 800;
    color: {PURPLE_DARK} !important;
  }}
  .metric-grid {{
    display: grid;
    gap: 14px;
    align-items: stretch;        /* todas las tarjetas de la fila con el mismo alto */
    margin-bottom: 14px;
  }}
  .metric-grid .metric-card {{ margin-bottom: 0; height: 100%; box-sizing: border-box; }}
  @media (max-width: 760px) {{
    .metric-grid {{ grid-template-columns: 1fr !important; }}
  }}
  .metric-card .value.texto {{
    font-size: 1.02rem;
    line-height: 1.35;
  }}
  .metric-card .sub {{
    font-size: 0.76rem;
    color: #5A5A72 !important;
    margin-top: 3px;
  }}

  /* ── Sección header ── */
  .section-header {{
    background: {PURPLE_LIGHT};
    border-left: 5px solid {PURPLE};
    border-radius: 0 8px 8px 0;
    padding: 9px 16px;
    margin: 20px 0 12px 0;
  }}
  .section-header h3 {{
    color: {PURPLE_DARK} !important;
    font-size: 1.05rem;
    font-weight: 800;
    margin: 0;
  }}

  /* ── Expanders: borde visible + texto oscuro ── */
  [data-testid="stExpander"] {{
    border: 1.5px solid #B8A9E0 !important;
    border-radius: 8px !important;
    background: #FAFAFA !important;
  }}
  [data-testid="stExpander"] summary {{
    color: {PURPLE_DARK} !important;
    font-weight: 700 !important;
    background: #F0EBF9 !important;
    border-radius: 6px !important;
    padding: 10px 14px !important;
  }}
  [data-testid="stExpander"] summary:hover {{
    background: {PURPLE_LIGHT} !important;
  }}
  /* Solo párrafos y listas — NO code/pre para no romper bloques de código */
  [data-testid="stExpander"] p,
  [data-testid="stExpander"] li {{
    color: #1A1A2E !important;
  }}

  /* ── Dataframes / tablas ── */
  [data-testid="stDataFrame"] {{
    border: 1.5px solid #B8A9E0;
    border-radius: 8px;
    overflow: hidden;
  }}

  /* ── Alerts / warnings / info con texto legible ── */
  [data-testid="stAlert"] {{
    border-left: 4px solid {PURPLE} !important;
  }}
  [data-testid="stAlert"] p {{
    color: #1A1A2E !important;
  }}
  div[data-baseweb="notification"] p {{ color: #1A1A2E !important; }}

  /* ── Captions ── */
  [data-testid="stCaptionContainer"] p {{ color: #4A4A62 !important; font-size: 0.8rem; }}

  /* ── Sidebar oscuro con texto blanco garantizado ── */
  [data-testid="stSidebar"] {{
    background: {PURPLE_DARK} !important;
    border-right: 3px solid {PURPLE};
  }}
  [data-testid="stSidebar"] *,
  [data-testid="stSidebar"] p,
  [data-testid="stSidebar"] span,
  [data-testid="stSidebar"] label,
  [data-testid="stSidebar"] div {{
    color: #FFFFFF !important;
  }}
  [data-testid="stSidebar"] h3 {{ color: #C5B3F0 !important; }}
  [data-testid="stSidebar"] .stSelectbox > div > div {{
    background: rgba(255,255,255,0.12) !important;
    border: 1px solid rgba(255,255,255,0.3) !important;
    color: #FFFFFF !important;
  }}
  [data-testid="stSidebar"] .stFileUploader {{
    background: rgba(255,255,255,0.08) !important;
    border: 1.5px dashed rgba(255,255,255,0.4) !important;
    border-radius: 8px !important;
    padding: 8px !important;
  }}
  [data-testid="stSidebar"] hr {{ border-color: rgba(255,255,255,0.2) !important; }}

  /* ── Botón descarga ── */
  .stDownloadButton > button {{
    background: {PURPLE} !important;
    color: #FFFFFF !important;
    border-radius: 8px !important;
    font-weight: 700 !important;
    border: none !important;
    padding: 10px 24px !important;
    font-size: 0.95rem !important;
  }}
  .stDownloadButton > button:hover {{
    background: {PURPLE_DARK} !important;
    color: #FFFFFF !important;
  }}

  /* ── Métricas nativas de Streamlit ── */
  [data-testid="stMetric"] label {{ color: #5A5A72 !important; font-weight:600; }}
  [data-testid="stMetric"] [data-testid="stMetricValue"] {{ color: {PURPLE_DARK} !important; font-weight:800; }}

  /* ── Tarjetas consulta especies ── */
  .sp-card {{
    border: 1.5px solid #B8A9E0;
    border-radius: 10px;
    padding: 12px 18px;
    margin-bottom: 10px;
    background: #FAFAFE;
  }}
  .sp-card-name {{
    font-size: 1.05rem;
    font-weight: 800;
    color: {PURPLE_DARK};
    font-style: italic;
    margin-bottom: 2px;
  }}
  .sp-card-common {{
    font-size: 0.82rem;
    color: #5A5A72;
    font-style: normal;
    margin-bottom: 4px;
  }}
  .sp-badges {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }}
  .sp-source-label {{
    font-size: 0.72rem;
    font-weight: 700;
    color: #5A5A72;
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }}
  .badge-CR  {{ background:#B71C1C; color:#fff; padding:3px 10px; border-radius:20px; font-weight:700; font-size:0.78rem; }}
  .badge-EN  {{ background:#E65100; color:#fff; padding:3px 10px; border-radius:20px; font-weight:700; font-size:0.78rem; }}
  .badge-VU  {{ background:#F9A825; color:#1A1A2E; padding:3px 10px; border-radius:20px; font-weight:700; font-size:0.78rem; }}
  .badge-NT  {{ background:#1565C0; color:#fff; padding:3px 10px; border-radius:20px; font-weight:700; font-size:0.78rem; }}
  .badge-LC  {{ background:#2E7D32; color:#fff; padding:3px 10px; border-radius:20px; font-weight:700; font-size:0.78rem; }}
  .badge-CITES {{ background:{PURPLE}; color:#fff; padding:3px 10px; border-radius:20px; font-weight:700; font-size:0.78rem; }}
  .badge-NL  {{ background:#9E9E9E; color:#fff; padding:3px 10px; border-radius:20px; font-weight:700; font-size:0.78rem; }}
  .badge-gs-P  {{ background:#AED581; color:#1A1A2E; padding:3px 10px; border-radius:20px; font-weight:700; font-size:0.78rem; }}
  .badge-gs-S  {{ background:#66BB6A; color:#fff;    padding:3px 10px; border-radius:20px; font-weight:700; font-size:0.78rem; }}
  .badge-gs-ST {{ background:#2E7D32; color:#fff;    padding:3px 10px; border-radius:20px; font-weight:700; font-size:0.78rem; }}
  .badge-gs-T  {{ background:#1B4332; color:#fff;    padding:3px 10px; border-radius:20px; font-weight:700; font-size:0.78rem; }}
  .sp-divider {{ border: none; border-top: 1px solid #E0D9F5; margin: 2px 0 6px 0; }}
  .sp-veda-line {{
    margin-top: 8px;
    padding: 6px 10px;
    border-radius: 6px;
    font-size: 0.82rem;
  }}
  .sp-veda-hit {{
    background: #FDECEA;
    color: #B71C1C;
    border: 1px solid #F5C6C2;
  }}
  .sp-veda-none {{
    background: #EAF6EC;
    color: #2E7D32;
    border: 1px solid #C8E6C9;
  }}

  /* ── Tabla de consulta de especies (reemplaza las tarjetas apiladas) ── */
  .sp-table-wrap {{
    background: #FFFFFF;
    border: 1.5px solid #B8A9E0;
    border-radius: 12px;
    overflow: hidden;
    margin-bottom: 14px;
  }}
  .sp-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 0.85rem;
  }}
  .sp-table thead th {{
    background: {PURPLE_LIGHT};
    color: {PURPLE_DARK} !important;
    font-weight: 800;
    text-align: center;
    padding: 10px 14px;
    white-space: nowrap;
  }}
  .sp-table tbody td {{
    padding: 9px 14px;
    color: #1A1A2E;
    border-top: 1px solid #E0D9F5;
    vertical-align: middle;
    text-align: center;
  }}
  .sp-table tbody tr:nth-child(even) {{
    background: #FAFAFE;
  }}
  .sp-table-sci {{
    font-style: italic;
    font-weight: 700;
    color: {PURPLE_DARK};
  }}
  .sp-table-common {{
    color: #5A5A72;
    font-size: 0.8rem;
  }}
  .badge-veda-hit {{
    display: inline-block;
    background: #FDECEA;
    color: #B71C1C;
    border: 1px solid #F5C6C2;
    padding: 3px 10px;
    border-radius: 6px;
    font-weight: 700;
    font-size: 0.76rem;
  }}
  .veda-ok-text {{
    color: #2E7D32;
    font-weight: 700;
    font-size: 0.8rem;
  }}
  .veda-detalle {{
    display: block;
    font-size: 0.68rem;
    font-weight: 600;
    color: #B71C1C;
    margin-top: 2px;
  }}

  /* ── Markdown general: párrafos oscuros, code blocks intactos ── */
  div[data-testid="stMarkdownContainer"] > p {{ color: #1A1A2E; }}
  div[data-testid="stMarkdownContainer"] > ul li {{ color: #1A1A2E; }}
  /* Bloques code/pre: fondo oscuro con texto claro (st.code) */
  /* code INLINE (backticks en markdown): fondo suave, texto morado oscuro */
  code {{
    background: #EDE7F9 !important;
    color: {PURPLE_DARK} !important;
    border-radius: 4px !important;
    padding: 1px 5px !important;
    font-size: 0.88em !important;
  }}
  /* Bloques de código completos (st.code / triple backtick): mantener tema oscuro */
  pre code {{
    background: transparent !important;
    color: inherit !important;
    padding: 0 !important;
  }}
  pre {{
    background: #1E1E2E !important;
    color: #CDD6F4 !important;
    border-radius: 8px !important;
    padding: 14px !important;
  }}
</style>
""", unsafe_allow_html=True)

# ── Aspecto: formulario y vedas como herramienta de la plataforma; resultados con el diseño morado ──
if _ES_RESULTADOS:
    st.markdown(estilo_unergy.CSS_RESULTADOS, unsafe_allow_html=True)
else:
    st.markdown(estilo_unergy.CSS, unsafe_allow_html=True)
if _ES_RESULTADOS:
    pass   # el encabezado lleva el nombre del proyecto: se pinta al leer la corrida
elif _ES_VEDAS:
    st.markdown(estilo_unergy.encabezado(
        seccion="Forestal", herramienta="Especies en veda", volver="Forestal tools",
        titulo="Especies en veda y amenazadas",
        descripcion="Categoría de amenaza (MADS, CITES, UICN) y veda nacional o de las 31 CAR para un listado de "
                    "especies",
        nota="Res. 0126/2024 MADS · vedas nacionales y regionales"), unsafe_allow_html=True)
else:
    st.markdown(estilo_unergy.encabezado(
        seccion="Forestal", herramienta="Compensación", volver="Forestal tools",
        titulo="Compensación biótica",
        descripcion="Plan de compensación por pérdida de biodiversidad con la autoridad ambiental del proyecto",
        nota="Manual 2026 · Res. 0305/2026 MADS"), unsafe_allow_html=True)


def _metric_card(label, value, sub=""):
    sub_html = f'<div class="sub">{sub}</div>' if sub else ""
    st.markdown(f"""
    <div class="metric-card">
      <div class="label">{label}</div>
      <div class="value">{value}</div>
      {sub_html}
    </div>""", unsafe_allow_html=True)


def _metric_row(items, columnas=None):
    """Fila de tarjetas con el mismo alto. items: [(label, value, sub), ...].
    Los valores de texto largo (nombres de bioma, SZH...) usan una letra más
    pequeña para no estirar la fila."""
    n = columnas or len(items)
    tarjetas = []
    for it in items:
        label, value = it[0], str(it[1])
        sub = it[2] if len(it) > 2 else ""
        cls = "value texto" if len(value) > 22 else "value"
        sub_html = f'<div class="sub">{sub}</div>' if sub else ""
        tarjetas.append(
            f'<div class="metric-card"><div class="label">{label}</div>'
            f'<div class="{cls}">{value}</div>{sub_html}</div>'
        )
    st.markdown(
        f'<div class="metric-grid" style="grid-template-columns: repeat({n}, minmax(0, 1fr));">'
        + "".join(tarjetas) + "</div>",
        unsafe_allow_html=True,
    )


def _section(title, icon=""):
    st.markdown(
        f'<div class="section-header"><h3>{icon} {title}</h3></div>',
        unsafe_allow_html=True
    )


def _badge(cat):
    cls = f"badge-{cat}" if cat in ("CR","EN","VU","LC") else "badge-CITES"
    return f'<span class="{cls}">{cat}</span>'


# ══════════════════════════════════════════════════════════════════════════════

# ════════════════════════════════════════════════════════════════════════
# FUNCIÓN REUTILIZABLE — CONSULTA ESTADO DE AMENAZA
# ════════════════════════════════════════════════════════════════════════

# Orden de restricción MADS, usado únicamente para calcular la peor
# categoría por género (ver mads_genero_idx en _cargar_indices_amenaza).
_CAT_ORDER_APP = {'CR': 6, 'EN': 5, 'VU': 4, 'NT': 3, 'LC': 2, 'DD': 1, 'EW': 7, 'EX': 8}

# Normalización de nombres: MISMA función que usa core/inventario.py
# (config/nombres.py). Antes esta pestaña normalizaba solo con
# nombre.strip().lower(), sin quitar tildes ni colapsar espacios
# internos dobles/"invisibles" (\xa0 de Excel/Word), lo que producía
# falsos "No aplica (NA)" para especies que SÍ estaban en los CSV
# (ej. Bowdichia virgilioides → Least Concern en Listado_UICN.csv).
from config.nombres import norm_especie as _norm_app, es_indeterminado as _es_indeterminado_app
from config.generos_cites_excluidos import genero_cites_aplica_colombia

# Orden de restricción CITES (para elegir el apéndice más restrictivo
# ante listados dobles tipo "I/II"). Idéntico a core/inventario.py::_CITES_ORD.
_CITES_ORD_APP = {'I': 0, 'II': 1, 'III': 2}


@st.cache_data(show_spinner=False)
def _cargar_indices_amenaza():
    """Carga y preprocesa los tres CSV de amenaza para búsqueda rápida."""
    BASE = os.path.join(os.path.dirname(__file__), "config")

    df_mads = pd.read_csv(os.path.join(BASE, "especies_amenazadas_co.csv"))
    df_mads["_key"] = df_mads["nombre cientifico"].apply(_norm_app)
    mads_idx = df_mads.set_index("_key")

    # Peor categoría MADS por género — solo se usa como fallback para
    # nombres indeterminados ("Genero sp") cuyo género esté en la lista
    # curada config.generos_alta_amenaza.GENEROS_ALTA_AMENAZA. Para
    # cualquier otro género se mantiene "No aplica (NA)" (comportamiento
    # histórico), sin importar lo que diga este índice.
    mads_genero_idx = {}
    for _, r in df_mads.iterrows():
        nombre = _norm_app(r["nombre cientifico"])
        cat    = str(r.get("Categoría de amenaza", "")).strip()
        if not nombre or not cat:
            continue
        gen = nombre.split()[0] if nombre.split() else ""
        if not gen:
            continue
        if _CAT_ORDER_APP.get(cat, 0) > _CAT_ORDER_APP.get(mads_genero_idx.get(gen, "LC"), 0):
            mads_genero_idx[gen] = cat

    df_cites = pd.read_csv(os.path.join(BASE, "Listado_CITES.csv"), on_bad_lines="skip")
    df_cites["_sci"] = (
        df_cites["Genus"].fillna("").apply(_norm_app) + " " +
        df_cites["Species"].fillna("").apply(_norm_app)
    ).apply(_norm_app)
    cites_idx = df_cites[df_cites["Species"].notna()].set_index("_sci")

    # Fallback de género CITES — idéntico al de core/inventario.py:
    # un listado CITES a rango GENUS es una decisión regulatoria real
    # de la Convención (no una inferencia estadística), así que se
    # hereda siempre... EXCEPTO cuando la anotación del género
    # restringe el apéndice a una región que no cubre Colombia (ver
    # config/generos_cites_excluidos.py, ej. Diospyros → solo
    # "Populations of Madagascar").
    cites_genero_idx = {}
    for _, r in df_cites[df_cites["RankName"].astype(str).str.upper() == "GENUS"].iterrows():
        genero = _norm_app(r.get("Genus", ""))
        if not genero or not genero_cites_aplica_colombia(genero):
            continue
        listing = str(r.get("CurrentListing", "")).strip()
        partes = [p.strip() for p in listing.replace("NC", "").split("/")
                  if p.strip() in _CITES_ORD_APP]
        if not partes:
            continue
        ap = sorted(partes, key=lambda x: _CITES_ORD_APP[x])[0]
        if genero not in cites_genero_idx or _CITES_ORD_APP[ap] < _CITES_ORD_APP[cites_genero_idx[genero]]:
            cites_genero_idx[genero] = ap

    df_iucn = pd.read_csv(os.path.join(BASE, "Listado_UICN.csv"))
    df_iucn["_key"] = df_iucn["scientificName"].apply(_norm_app)
    iucn_idx = df_iucn.set_index("_key")

    return mads_idx, cites_idx, iucn_idx, mads_genero_idx, cites_genero_idx


_SEVERIDAD_AMENAZA = {"CR": 5, "EN": 4, "VU": 3, "NT": 2, "LC": 1, "DD": 0.5, "No aplica (NA)": 0}


def _amenaza_max(nombre_cientifico):
    """Categoría más severa entre MADS e IUCN."""
    mads_idx, _cites_idx, iucn_idx, _mg, _cg = _cargar_indices_amenaza()
    key = _norm_app(nombre_cientifico)
    mads_cat = "No aplica (NA)"
    if key in mads_idx.index:
        row = mads_idx.loc[key]
        if isinstance(row, pd.DataFrame): row = row.iloc[0]
        mads_cat = str(row.get("Categoría de amenaza", "")).strip() or "No aplica (NA)"
    iucn_cat = "No aplica (NA)"
    if key in iucn_idx.index:
        row = iucn_idx.loc[key]
        if isinstance(row, pd.DataFrame): row = row.iloc[0]
        full = str(row.get("redlistCategory", "")).strip()
        iucn_cat = _IUCN_ABBR.get(full, full) or "No aplica (NA)"
    return max([mads_cat, iucn_cat], key=lambda c: _SEVERIDAD_AMENAZA.get(c, 0))


@st.cache_data(show_spinner=False)
def _cargar_especies_por_zona_vida():
    """Catálogo de especies nativas recomendadas por zona de vida (Holdridge),
    usado en la pestaña 'Especies Zona de Vida' y como anexo del Excel de
    resultados (Tab 5). Zona de vida / nombre común / familia / grupo
    sucesional vienen de config/especies_por_zona_vida.csv (curado a partir
    de listados regionales de Caribe, Boyacá y Cundinamarca).

    La columna 'Amenaza (IUCN/Nacional)' NO se toma de ese csv — se calcula
    en vivo cruzando cada especie contra las mismas dos fuentes que usa la
    pestaña 'Consulta y Vedas' (config/especies_amenazadas_co.csv = MADS
    Res. nacional, y config/Listado_UICN.csv), tomando la categoría más
    severa entre las dos. Así evita que quede pegado un valor de amenaza
    que no coincide con lo que el resto de la app reporta para esa misma
    especie."""
    BASE = os.path.join(os.path.dirname(__file__), "config")
    path = os.path.join(BASE, "especies_por_zona_vida.csv")
    if not os.path.exists(path):
        return pd.DataFrame()
    df = pd.read_csv(path).fillna("")

    # Solo especies nativas de Colombia: se descarta cualquier exótica o
    # especie que no se distribuya en el país (config/especies_no_nativas.py).
    # Doble control: (1) la fila debe estar marcada explícitamente como
    # "Nativa" en la columna 'Origen en Colombia' — una fila nueva sin esa
    # marca no se muestra; (2) aunque esté marcada, se descarta si figura en
    # la lista de exóticas / no presentes en Colombia.
    from config.especies_no_nativas import es_no_apta_colombia
    if "Origen en Colombia" in df.columns:
        df = df[df["Origen en Colombia"].str.strip().str.lower() == "nativa"]
    else:
        df = df.iloc[0:0]
    df = df[~df["Nombre científico"].apply(es_no_apta_colombia)].reset_index(drop=True)

    df["Amenaza (IUCN/Nacional)"] = df["Nombre científico"].apply(_amenaza_max)
    return df  # celdas vacías ya vinieron limpiadas por el fillna("") de arriba


_IUCN_ABBR = {
    "Critically Endangered": "CR",
    "Endangered": "EN",
    "Vulnerable": "VU",
    "Near Threatened": "NT",
    "Least Concern": "LC",
    "Data Deficient": "DD",
    "Extinct": "EX",
    "Extinct in the Wild": "EW",
}


def _altura_tabla(n_filas, alto_fila=35):
    """Alto en px para que st.dataframe muestre todas las filas sin scroll."""
    return int((max(n_filas, 1) + 1) * alto_fila + 3)


@st.cache_data(show_spinner=False)
def _amenaza_de_fragmentos(fragmentos):
    """Estado de amenaza (MADS / UICN / CITES) para una entrada de veda.

    Recorre los fragmentos de nombre científico de la entrada (nombre
    aceptado primero, luego sinónimos) y devuelve la primera coincidencia a
    nivel de especie en cada fuente. Si la entrada es un género o familia
    completa (ej. 'cedrela', 'lecythidaceae') la amenaza no se asigna, porque
    varía por especie.
    """
    mads_idx, cites_idx, iucn_idx, _mg, cites_genero_idx = _cargar_indices_amenaza()
    mads, iucn, cites = "—", "—", "—"
    especies = [f for f in fragmentos if len(_norm_app(f).split()) >= 2]
    if not especies:
        return {"MADS": "Varía por especie", "UICN": "Varía por especie",
                "CITES": "Varía por especie"}
    for frag in especies:
        key = _norm_app(frag)
        if mads == "—" and key in mads_idx.index:
            row = mads_idx.loc[key]
            if isinstance(row, pd.DataFrame): row = row.iloc[0]
            mads = str(row.get("Categoría de amenaza", "")).strip() or "—"
        if iucn == "—" and key in iucn_idx.index:
            row = iucn_idx.loc[key]
            if isinstance(row, pd.DataFrame): row = row.iloc[0]
            cat = str(row.get("redlistCategory", "")).strip()
            iucn = _IUCN_ABBR.get(cat, cat) or "—"
        if cites == "—":
            if key in cites_idx.index:
                row = cites_idx.loc[key]
                if isinstance(row, pd.DataFrame): row = row.iloc[0]
                ap = str(row.get("CurrentListing", "")).strip()
                cites = f"Apéndice {ap}" if ap else "—"
            else:
                gen = key.split()[0]
                if gen in cites_genero_idx:
                    cites = f"Apéndice {cites_genero_idx[gen]}"
    return {"MADS": mads if mads != "—" else "No listada",
            "UICN": iucn if iucn != "—" else "No listada",
            "CITES": cites if cites != "—" else "No listada"}


def _amenaza_de_nombre(nombre_cientifico):
    return _amenaza_de_fragmentos((nombre_cientifico,))


def _consultar_veda_todas_cars(nombre_cientifico, nombre_comun=""):
    """Cruza una especie contra la veda nacional y contra las 31 CAR de Colombia.

    Se usa cuando el usuario NO filtra por una CAR específica en la consulta
    (comportamiento histórico de la pestaña).

    Devuelve dict con:
      _modo: "todas"
      en_veda_nacional (bool), nacional_info (dict|None)
      regionales (list[dict]): una entrada por cada CAR en la que la especie
        está vedada (incluye las que solo heredan la veda nacional, marcadas
        con "solo_nacional": True)
    """
    from config.vedas import VEDAS_REGIONALES, consultar_veda

    r_nac = consultar_veda(nombre_cientifico, nombre_comun)
    regionales = []
    for car_key, datos in sorted(VEDAS_REGIONALES.items()):
        r = consultar_veda(nombre_cientifico, nombre_comun, car=car_key)
        if r["en_veda_regional"] and r.get("veda_regional_info"):
            regionales.append({
                "car": car_key,
                "solo_nacional": bool(datos.get("solo_nacional")),
                "norma": r["veda_regional_info"]["norma"],
            })
    return {
        "_modo": "todas",
        "en_veda_nacional": r_nac["en_veda_nacional"],
        "nacional_info": r_nac["veda_nacional_info"],
        "regionales": regionales,
    }


def _consultar_veda_car_unica(nombre_cientifico, nombre_comun, car):
    """Cruza una especie SOLO contra la veda nacional + la CAR seleccionada.

    Se usa cuando el usuario filtra la consulta por una CAR específica.
    """
    from config.vedas import consultar_veda

    r = consultar_veda(nombre_cientifico, nombre_comun, car=car)
    r["_modo"] = "car_unica"
    r["_car"] = car
    return r


def _veda_hit(veda):
    """True si la especie está en veda, sin importar el modo de consulta."""
    if veda.get("_modo") == "car_unica":
        return veda["nivel"] != "sin_veda"
    return bool(veda["en_veda_nacional"]) or bool(veda["regionales"])


def _consultar_amenaza_sp(nombre, mads_idx, cites_idx, iucn_idx, car_filtro="",
                           mads_genero_idx=None, cites_genero_idx=None):
    key = _norm_app(nombre)
    mads_cat, mads_nombre_comun, mads_familia = "No aplica (NA)", "", ""
    mads_por_genero = False
    if key in mads_idx.index:
        row = mads_idx.loc[key]
        if isinstance(row, pd.DataFrame): row = row.iloc[0]
        mads_cat = str(row.get("Categoría de amenaza", "")).strip() or "No aplica (NA)"
        mads_nombre_comun = str(row.get("Nombre común", "")).strip()
        mads_familia = str(row.get("Familia", "")).strip()
    elif mads_genero_idx and _es_indeterminado_app(key):
        # Nombre indeterminado ("Genero sp") sin match exacto: solo se
        # infiere la categoría del género si este está en la lista
        # curada de géneros de alta amenaza generalizada (ej. Quercus,
        # Magnolia). Para el resto de géneros se mantiene "No aplica
        # (NA)", igual que en la práctica histórica.
        gen = key.split()[0] if key.split() else ""
        if es_genero_alta_amenaza(gen) and gen in mads_genero_idx:
            mads_cat        = mads_genero_idx[gen]
            mads_por_genero = True

    cites_apendice = "No aplica (NA)"
    if key in cites_idx.index:
        row = cites_idx.loc[key]
        if isinstance(row, pd.DataFrame): row = row.iloc[0]
        ap = str(row.get("CurrentListing", "")).strip()
        cites_apendice = f"Apéndice {ap}" if ap else "No aplica (NA)"
    elif cites_genero_idx:
        # Fallback de género CITES: a diferencia de MADS, un listado a
        # rango GENUS es una decisión regulatoria real de la Convención
        # y aplica a toda especie de ese género — salvo que la
        # anotación del género restrinja el apéndice a una región que
        # no cubre Colombia (ya filtrado al construir cites_genero_idx,
        # ver config/generos_cites_excluidos.py).
        gen = key.split()[0] if key.split() else ""
        if gen in cites_genero_idx:
            cites_apendice = f"Apéndice {cites_genero_idx[gen]}"


    iucn_cat = "No aplica (NA)"
    if key in iucn_idx.index:
        row = iucn_idx.loc[key]
        if isinstance(row, pd.DataFrame): row = row.iloc[0]
        cat_full = str(row.get("redlistCategory", "")).strip()
        iucn_cat = _IUCN_ABBR.get(cat_full, cat_full) or "No aplica (NA)"

    if car_filtro:
        veda = _consultar_veda_car_unica(nombre.strip(), mads_nombre_comun, car_filtro)
    else:
        veda = _consultar_veda_todas_cars(nombre.strip(), mads_nombre_comun)

    return {
        "nombre": nombre.strip(),
        "mads": mads_cat,
        "cites": cites_apendice,
        "iucn": iucn_cat,
        "nombre_comun": mads_nombre_comun,
        "familia": mads_familia,
        "veda": veda,
        # True si "mads" fue inferido por fallback de género curado
        # (config.generos_alta_amenaza), no por match exacto de especie.
        "mads_por_genero": mads_por_genero,
    }


def _badge_html(texto, fuente=None, nota=None):
    t = str(texto).strip()
    _cls_map = {"CR":"badge-CR","EN":"badge-EN","VU":"badge-VU","NT":"badge-NT","LC":"badge-LC"}
    if t in _cls_map: cls = _cls_map[t]
    elif "Apéndice" in t: cls = "badge-CITES"
    else: cls = "badge-NL"
    label = f"<span class='sp-source-label'>{fuente}: </span>" if fuente else ""
    nota_html = f"<span class='sp-source-label'> {nota}</span>" if nota else ""
    return f"{label}<span class='{cls}'>{t}</span>{nota_html}"


_GRUPO_SUCESIONAL_ABREV = {
    "Pionera":            ("Pionera",    "badge-gs-P"),
    "Secundaria":         ("Secundaria", "badge-gs-S"),
    "Secundaria tardía":  ("ST",         "badge-gs-ST"),
    "Tardía":             ("Tardía",     "badge-gs-T"),
}


def _badge_grupo_html(texto):
    t = str(texto).strip()
    abrev, cls = _GRUPO_SUCESIONAL_ABREV.get(t, (t, "badge-NL"))
    return f"<span class='{cls}' title='{t}'>{abrev}</span>"


def _veda_linea_html(veda):
    """Línea HTML resumen de vedas para una especie.

    Soporta dos modos:
      - "todas": cruce contra nacional + las 31 CAR (comportamiento histórico,
        sin filtro de CAR).
      - "car_unica": cruce contra nacional + UNA CAR específica elegida por
        el usuario en la consulta.
    """
    if veda.get("_modo") == "car_unica":
        car = veda["_car"]
        if veda["nivel"] == "sin_veda":
            return (
                f"<div class='sp-veda-line sp-veda-none'>✅ Sin veda nacional "
                f"ni regional identificada para {car}</div>"
            )
        if veda["nivel"] == "nacional+regional":
            texto = (
                f"NACIONAL (todo el país) + regional propia: {car} "
                f"({veda['veda_regional_info']['norma']})"
            )
        elif veda["nivel"] == "nacional":
            texto = "NACIONAL (todo el país)"
        else:  # regional
            texto = f"regional propia: {car}"
        return f"<div class='sp-veda-line sp-veda-hit'>🚫 <b>En veda</b> — {texto}</div>"

    # modo "todas" (sin filtro de CAR) — comportamiento histórico
    if not veda["en_veda_nacional"] and not veda["regionales"]:
        return "<div class='sp-veda-line sp-veda-none'>✅ Sin veda nacional ni regional identificada</div>"
    partes = []
    if veda["en_veda_nacional"]:
        partes.append("NACIONAL (todo el país)")
    propias = [r["car"] for r in veda["regionales"] if not r["solo_nacional"]]
    if propias:
        partes.append("regional propia: " + ", ".join(propias))
    return (
        "<div class='sp-veda-line sp-veda-hit'>🚫 <b>En veda</b> — " + " · ".join(partes) + "</div>"
    )


def _veda_celda_html(veda):
    """Versión compacta de _veda_linea_html pensada para una celda de tabla
    (badge corto + detalle en una segunda línea pequeña), en vez del bloque
    de línea completa usado antes en las tarjetas."""
    if veda.get("_modo") == "car_unica":
        car = veda["_car"]
        if veda["nivel"] == "sin_veda":
            return "<span class='veda-ok-text'>✅ Sin veda</span>"
        if veda["nivel"] == "nacional+regional":
            detalle = f"NACIONAL + regional: {car}"
        elif veda["nivel"] == "nacional":
            detalle = "NACIONAL (todo el país)"
        else:  # regional
            detalle = f"regional: {car}"
        return (
            "<span class='badge-veda-hit'>🚫 En veda</span>"
            f"<span class='veda-detalle'>{detalle}</span>"
        )

    # modo "todas" (sin filtro de CAR)
    if not veda["en_veda_nacional"] and not veda["regionales"]:
        return "<span class='veda-ok-text'>✅ Sin veda</span>"
    partes = []
    if veda["en_veda_nacional"]:
        partes.append("NACIONAL")
    propias = [r["car"] for r in veda["regionales"] if not r["solo_nacional"]]
    if propias:
        partes.append("regional: " + ", ".join(propias))
    detalle = " · ".join(partes)
    return (
        "<span class='badge-veda-hit'>🚫 En veda</span>"
        f"<span class='veda-detalle'>{detalle}</span>"
    )


_CAT_NOMBRE_COMPLETO = {
    "CR": "En Peligro Crítico",
    "EN": "En Peligro",
    "VU": "Vulnerable",
    "NT": "Casi Amenazada",
    "LC": "Preocupación Menor",
    "DD": "Datos Insuficientes",
    "EX": "Extinta",
    "EW": "Extinta en Estado Silvestre",
}


def _estado_con_abrev_excel(codigo):
    """SOLO para el Excel exportable: agrega el nombre completo del estado
    con su abreviatura entre paréntesis, ej. 'En Peligro (EN)'.
    Los 'No aplica (NA)' se dejan igual."""
    t = str(codigo).strip()
    if t in ("No aplica (NA)", "No listado", "No evaluado", "", "nan"):
        return "No aplica (NA)"
    if t in _CAT_NOMBRE_COMPLETO:
        return f"{_CAT_NOMBRE_COMPLETO[t]} ({t})"
    return t  # ej. "Apéndice II" queda igual, ya es texto completo


def _tabla_consulta_html(resultados, mostrar_mads, mostrar_cites, mostrar_iucn,
                          mostrar_veda, car_filtro=""):
    """Construye la tabla HTML de resultados de consulta de especies
    (reemplaza el listado de tarjetas apiladas por una tabla visible de una
    sola vez, con colores consistentes con el resto de la app)."""
    headers = ["Nombre científico"]
    if mostrar_mads:  headers.append("MADS")
    if mostrar_cites: headers.append("CITES")
    if mostrar_iucn:  headers.append("IUCN")
    if mostrar_veda:
        headers.append(f"Veda ({car_filtro})" if car_filtro else "Veda (nacional + CAR)")

    thead = "<tr>" + "".join(f"<th>{h}</th>" for h in headers) + "</tr>"

    rows_html = []
    for r in resultados:
        cells = [
            f"<td class='sp-table-sci'>{r['nombre']}</td>",
        ]
        if mostrar_mads:
            nota_mads = "🧬 género" if r.get("mads_por_genero") else None
            cells.append(f"<td>{_badge_html(r['mads'], nota=nota_mads)}</td>")
        if mostrar_cites: cells.append(f"<td>{_badge_html(r['cites'])}</td>")
        if mostrar_iucn:  cells.append(f"<td>{_badge_html(r['iucn'])}</td>")
        if mostrar_veda:  cells.append(f"<td>{_veda_celda_html(r['veda'])}</td>")

        rows_html.append("<tr>" + "".join(cells) + "</tr>")

    return (
        "<div class='sp-table-wrap'><table class='sp-table'>"
        f"<thead>{thead}</thead><tbody>{''.join(rows_html)}</tbody>"
        "</table></div>"
    )


def _tabla_especies_zona_vida_html(df):
    """Tabla HTML para el catálogo de especies por zona de vida (Tab 7),
    con el mismo estilo de pills que _tabla_consulta_html (MADS/CITES/IUCN)."""
    incluir_zona = df["Zona de vida"].nunique() > 1

    headers = (["Zona de vida"] if incluir_zona else []) + [
        "Nombre científico", "Nombre común", "Tipo de crecimiento", "Amenaza"
    ] + (["Origen"] if "Origen" in df.columns else [])

    thead = "<tr>" + "".join(f"<th>{h}</th>" for h in headers) + "</tr>"

    rows_html = []
    for _, r in df.iterrows():
        cells = []
        if incluir_zona:
            cells.append(f"<td>{r['Zona de vida']}</td>")
        cells.append(f"<td class='sp-table-sci'>{r['Nombre científico']}</td>")
        cells.append(f"<td>{r['Nombre común']}</td>")
        cells.append(f"<td>{_badge_grupo_html(r['Grupo sucesional'])}</td>")
        cells.append(f"<td>{_badge_html(r['Amenaza (IUCN/Nacional)'])}</td>")
        if "Origen" in df.columns:
            cells.append(f"<td>{r['Origen']}</td>")
        rows_html.append("<tr>" + "".join(cells) + "</tr>")

    return (
        "<div class='sp-table-wrap'><table class='sp-table'>"
        f"<thead>{thead}</thead><tbody>{''.join(rows_html)}</tbody>"
        "</table></div>"
    )


def _tabla_vedas_html(filas, columnas):
    """Tabla HTML de vedas con el mismo estilo de la consulta de amenaza.

    filas: lista de dicts. columnas: lista de (titulo, clave, tipo) donde
    tipo es 'sci' (nombre científico en cursiva, sinónimos en gris),
    'badge' (pill de amenaza), 'texto' (centrado) o 'largo' (a la izquierda).
    """
    from html import escape as _esc
    thead = "<tr>" + "".join(f"<th>{_esc(t)}</th>" for t, _, _ in columnas) + "</tr>"
    body = []
    for f in filas:
        celdas = []
        for _, clave, tipo in columnas:
            v = f.get(clave, "")
            if tipo == "sci":
                nombres = [n for n in (v if isinstance(v, (list, tuple)) else [v]) if n]
                principal = _esc(str(nombres[0]).capitalize()) if nombres else ""
                sin = ", ".join(_esc(str(n).capitalize()) for n in nombres[1:])
                sin_html = (f"<div class='sp-table-common' style='font-style:italic'>"
                            f"Sin.: {sin}</div>") if sin else ""
                celdas.append(f"<td style='text-align:left'><span class='sp-table-sci'>"
                              f"{principal}</span>{sin_html}</td>")
            elif tipo == "badge":
                celdas.append(f"<td>{_badge_html(v)}</td>")
            elif tipo == "largo":
                celdas.append(f"<td style='text-align:left;font-size:0.8rem'>{_esc(str(v))}</td>")
            else:
                celdas.append(f"<td>{_esc(str(v))}</td>")
        body.append("<tr>" + "".join(celdas) + "</tr>")
    return (
        "<div class='sp-table-wrap' style='overflow-x:auto'><table class='sp-table'>"
        f"<thead>{thead}</thead><tbody>{''.join(body)}</tbody></table></div>"
    )


def _excel_vedas_por_cars(cars, incluir_nacional=True):
    """Excel (bytes) con la veda nacional y/o la de las CAR seleccionadas.

    Hojas: 'Vedas' (una fila por entrada de veda, con filtros) y 'Resumen por
    CAR' (norma, tipo y nº de entradas de cada CAR).
    """
    from config.vedas import filas_vedas_para_excel, VEDAS_REGIONALES
    filas = filas_vedas_para_excel(cars, incluir_nacional=incluir_nacional)
    registros = []
    for f in filas:
        am = (_amenaza_de_fragmentos(tuple(f["frags"])) if f["frags"]
              else {"MADS": "", "UICN": "", "CITES": ""})
        sci = [str(n).capitalize() for n in f["frags"]]
        registros.append({
            "Ámbito": f["Ámbito"],
            "CAR": f["CAR"],
            "Tipo de veda": f["Tipo de veda"],
            "Nombre común": f["Nombre común"],
            "Nombre científico": sci[0] if sci else "",
            "Sinónimos / otros nombres incluidos": ", ".join(sci[1:]),
            "Alcance": f["Alcance"],
            "MADS": am["MADS"],
            "UICN": am["UICN"],
            "CITES": am["CITES"],
            "Norma": f["Norma"],
            "Nota": f["Nota"],
        })
    df = pd.DataFrame(registros)

    resumen = []
    for car in cars:
        d = VEDAS_REGIONALES.get(car)
        if not d:
            continue
        resumen.append({
            "CAR": car,
            "Tipo de veda": d.get("tipo", ""),
            "Norma": d["norma"],
            "N.º de entradas propias": len(d.get("spp", [])),
            "Nota": d["nota"],
        })
    df_res = pd.DataFrame(resumen)

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        df.to_excel(xw, index=False, sheet_name="Vedas")
        df_res.to_excel(xw, index=False, sheet_name="Resumen por CAR")
        anchos = {
            "Vedas": {"A": 12, "B": 18, "C": 14, "D": 28, "E": 30, "F": 36,
                      "G": 40, "H": 16, "I": 16, "J": 16, "K": 34, "L": 70},
            "Resumen por CAR": {"A": 16, "B": 14, "C": 40, "D": 14, "E": 90},
        }
        for nombre, ws in xw.sheets.items():
            for cell in ws[1]:
                cell.font = Font(bold=True)
                cell.fill = PatternFill("solid", fgColor="D9CCF0")
                cell.alignment = Alignment(horizontal="center", vertical="center",
                                           wrap_text=True)
            for col, ancho in anchos[nombre].items():
                ws.column_dimensions[col].width = ancho
            for row in ws.iter_rows(min_row=2):
                for cell in row:
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
    return buf.getvalue()


def _nombres_de_archivo(archivo):
    """
    Nombres científicos de un listado subido (Excel, CSV o texto): la columna cuyo
    encabezado tenga «cient», «especie» o «nombre»; si no, la primera columna con texto.
    Devuelve (nombres sin repetir, columna usada).
    """
    import unicodedata
    nombre = archivo.name.lower()
    datos = archivo.getvalue()
    if nombre.endswith(".txt"):
        filas = datos.decode("utf-8", errors="ignore").splitlines()
        return list(dict.fromkeys(f.strip() for f in filas if f.strip())), "texto"
    if nombre.endswith(".csv"):
        df = pd.read_csv(io.BytesIO(datos), sep=None, engine="python", encoding_errors="ignore")
    else:
        df = pd.read_excel(io.BytesIO(datos))
    norm = lambda t: unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().lower()
    col = next((c for clave in ("cientif", "especie", "nombre") for c in df.columns if clave in norm(c)), None)
    if col is None:
        col = next((c for c in df.columns if df[c].astype(str).str.contains(r"[A-Za-z]{3,}\s+[a-z]{3,}").any()),
                   df.columns[0])
    nombres = [str(v).strip() for v in df[col].dropna() if str(v).strip() and str(v).strip().lower() != "nan"]
    return list(dict.fromkeys(nombres)), str(col)


def _render_tab_consulta_vedas(key_suffix="", todas_vedas=None, car_proyecto="",
                                partes=("consulta", "inventario", "navegador")):
    """Tab único: Consulta de amenaza + cruce de vedas (nacional y las 31 CAR),
    más el cruce con el inventario (si hay uno cargado) y el navegador de
    vedas por CAR. key_suffix evita colisión de keys entre instancias."""
    from config.vedas import VEDAS_NACIONALES, VEDAS_REGIONALES, alcance_entrada

    if "consulta" in partes:
        _section("Consulta de Estado de Amenaza y Vedas por Especie", "🔍")
        st.markdown(
            "Ingresa una lista de especies (una por línea) para consultar, en un solo resultado, "
            "su categoría de amenaza según **MADS** (Res. 0126/2024), **CITES** (Apéndices) e "
            "**IUCN** (Lista Roja global), y si está **en veda** — nacional o en alguna de las "
            "**31 CAR de Colombia**. No se requiere inventario cargado."
        )
        st.info(
            "Las vedas **no modifican el FCAFU** ni el área de compensación, pero generan "
            "**obligaciones procedimentales** adicionales ante la CAR (concepto técnico, rescate, "
            "reubicación, censo 100%). Verifica siempre la norma vigente al momento de radicación."
        )

        archivo_lista = st.file_uploader(
            "Listado de especies (Excel, CSV o TXT)", type=["xlsx", "xls", "csv", "txt"],
            key=f"lista_especies{key_suffix}",
            help="Se usa la columna de nombre científico (o la primera con nombres). También sirve el inventario "
                 "forestal.")
        nombres_archivo = []
        if archivo_lista is not None:
            try:
                nombres_archivo, _col_lista = _nombres_de_archivo(archivo_lista)
                st.caption(f"{len(nombres_archivo)} especies leídas de la columna «{_col_lista}».")
            except Exception as e:
                st.error(f"No pude leer el listado: {e}")

        col_input, col_opts = st.columns([3, 1])
        with col_input:
            lista_raw = st.text_area(
                "O escribe los nombres científicos (uno por línea)",
                placeholder="Cedrela odorata\nSwietenia macrophylla\nCattleya trianae\nQuercus humboldtii",
                height=180,
                key=f"consulta_especies_input{key_suffix}",
            )
            car_default_idx = 0
            _car_opciones = [""] + sorted(VEDAS_REGIONALES.keys())
            if car_proyecto and car_proyecto in _car_opciones:
                car_default_idx = _car_opciones.index(car_proyecto)
            car_filtro_sel = st.selectbox(
                "Filtrar por CAR (opcional)",
                options=_car_opciones,
                index=car_default_idx,
                key=f"car_filtro_consulta{key_suffix}",
                help="Si eliges una CAR, la veda regional se evalúa solo contra esa CAR. "
                     "Si la dejas vacía, se consulta contra la veda nacional y las 31 CAR "
                     "de Colombia (comportamiento por defecto).",
            )
        with col_opts:
            st.markdown("#### Fuentes")
            mostrar_mads  = st.checkbox("MADS (Col)", value=True, key=f"ch_mads{key_suffix}")
            mostrar_cites = st.checkbox("CITES",      value=True, key=f"ch_cites{key_suffix}")
            mostrar_iucn  = st.checkbox("IUCN",       value=True, key=f"ch_iucn{key_suffix}")
            mostrar_veda  = st.checkbox("Vedas (nacional + CAR)", value=True, key=f"ch_veda{key_suffix}")
            solo_amenazadas = st.checkbox(
                "Solo amenazadas o en veda", value=False, key=f"ch_solo_am{key_suffix}",
                help="Oculta especies sin categoría en ninguna fuente y sin veda"
            )

        if st.button("🔍 Consultar", key=f"btn_consulta_sp{key_suffix}", type="primary"):
            nombres = list(dict.fromkeys(nombres_archivo + [n.strip() for n in lista_raw.splitlines() if n.strip()]))
            if not nombres:
                st.warning("Ingresa al menos un nombre de especie.")
            else:
                spinner_txt = (
                    f"Consultando {len(nombres)} especies en fuentes de amenaza y en {car_filtro_sel}..."
                    if car_filtro_sel else
                    f"Consultando {len(nombres)} especies en fuentes de amenaza y en las 31 CAR..."
                )
                with st.spinner(spinner_txt):
                    mads_idx, cites_idx, iucn_idx, mads_genero_idx, cites_genero_idx = _cargar_indices_amenaza()
                    resultados = [
                        _consultar_amenaza_sp(
                            n, mads_idx, cites_idx, iucn_idx,
                            car_filtro=car_filtro_sel, mads_genero_idx=mads_genero_idx,
                            cites_genero_idx=cites_genero_idx,
                        )
                        for n in nombres
                    ]
                    resultados.sort(key=lambda r: r["nombre"].lower())

                if solo_amenazadas:
                    resultados = [
                        r for r in resultados
                        if r["mads"] in {"CR","EN","VU","NT"}
                        or "Apéndice" in r["cites"]
                        or r["iucn"] in {"CR","EN","VU","NT"}
                        or _veda_hit(r["veda"])
                    ]

                if not resultados:
                    st.info("Ninguna especie figura con categoría de amenaza ni en veda en las fuentes consultadas.")
                else:
                    n_cr   = sum(1 for r in resultados if r["mads"]=="CR"  or r["iucn"]=="CR")
                    n_en   = sum(1 for r in resultados if r["mads"]=="EN"  or r["iucn"]=="EN")
                    n_vu   = sum(1 for r in resultados if r["mads"]=="VU"  or r["iucn"]=="VU")
                    n_cit  = sum(1 for r in resultados if "Apéndice" in r["cites"])
                    n_veda = sum(1 for r in resultados if _veda_hit(r["veda"]))

                    mc1, mc2, mc3, mc4, mc5, mc6 = st.columns(6)
                    mc1.metric("Consultadas", len(resultados))
                    mc2.metric("🔴 CR", n_cr)
                    mc3.metric("🟠 EN", n_en)
                    mc4.metric("🟡 VU", n_vu)
                    mc5.metric("🟣 CITES", n_cit)
                    mc6.metric(
                        "🚫 En veda" + (f" ({car_filtro_sel})" if car_filtro_sel else ""),
                        n_veda,
                    )

                    st.markdown("---")

                    tabla_html = _tabla_consulta_html(
                        resultados,
                        mostrar_mads=mostrar_mads,
                        mostrar_cites=mostrar_cites,
                        mostrar_iucn=mostrar_iucn,
                        mostrar_veda=mostrar_veda,
                        car_filtro=car_filtro_sel,
                    )
                    st.markdown(tabla_html, unsafe_allow_html=True)
                    if any(r.get("mads_por_genero") for r in resultados):
                        st.caption(
                            "🧬 género: la categoría MADS se infirió a partir de la peor "
                            "categoría conocida del género (nombre indeterminado, ej. "
                            "'Quercus sp'), porque ese género está en la lista curada de "
                            "géneros de alta amenaza generalizada "
                            "(config/generos_alta_amenaza.py). Para el resto de géneros "
                            "indeterminados se mantiene 'No aplica (NA)'."
                        )

                    st.markdown("---")
                    with st.expander("📋 Ver tabla completa / exportar"):
                        filas_export = []
                        for r in resultados:
                            v = r["veda"]
                            if v.get("_modo") == "car_unica":
                                veda_nac_str = "Sí" if v["en_veda_nacional"] else "No"
                                veda_reg_str = v["_car"] if v["nivel"] in ("regional", "nacional+regional") else "—"
                                col_car_reg = f"CAR consultada ({v['_car']})"
                            else:
                                veda_nac_str = "Sí" if v["en_veda_nacional"] else "No"
                                veda_reg_str = ", ".join(
                                    [x["car"] for x in v["regionales"] if not x["solo_nacional"]]
                                ) or "—"
                                col_car_reg = "CAR con veda regional propia"
                            filas_export.append({
                                "Nombre científico": r["nombre"],
                                "Nombre común":      r["nombre_comun"],
                                "Familia":           r["familia"],
                                "MADS (Res. 0126/2024)": _estado_con_abrev_excel(r["mads"]),
                                "MADS inferido por género": "Sí" if r.get("mads_por_genero") else "No",
                                "CITES":             _estado_con_abrev_excel(r["cites"]),
                                "IUCN":              _estado_con_abrev_excel(r["iucn"]),
                                "Veda nacional":     veda_nac_str,
                                col_car_reg:         veda_reg_str,
                            })
                        df_res = pd.DataFrame(filas_export)
                        st.dataframe(df_res, use_container_width=True, hide_index=True)

                        # ── Excel: SOLO estas 4 columnas, en este orden ──────────
                        df_excel = pd.DataFrame([
                            {
                                "Especie": r["nombre"],
                                "CITES":   _estado_con_abrev_excel(r["cites"]),
                                "IUCN":    _estado_con_abrev_excel(r["iucn"]),
                                "MADS":    _estado_con_abrev_excel(r["mads"]),
                            }
                            for r in resultados
                        ])
                        buf = io.BytesIO()
                        with pd.ExcelWriter(buf, engine="openpyxl") as xw:
                            df_excel.to_excel(xw, index=False, sheet_name="Consulta amenaza y vedas")
                            df_res.to_excel(xw, index=False, sheet_name="Detalle con vedas")
                        st.download_button(
                            "⬇️ Descargar Excel",
                            data=buf.getvalue(),
                            file_name="consulta_amenaza_vedas.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            key=f"dl_consulta_sp{key_suffix}",
                        )

    if "inventario" in partes:
        # ── Cruce con inventario cargado (si aplica) ──────────────────────────────
        if "consulta" in partes:
            st.markdown("---")
        _section("Especies en Veda Detectadas en el Inventario Cargado", "📋")
        if todas_vedas is not None:
            if todas_vedas:
                n_nac = sum(v['n_individuos'] for v in todas_vedas if 'nacional' in v.get('nivel', ''))
                n_reg = sum(v['n_individuos'] for v in todas_vedas if v.get('nivel') == 'regional')
                n_spp = len({v['nombre_cientifico'] for v in todas_vedas})
                col_a, col_b, col_c = st.columns(3)
                col_a.metric("Especies en veda", n_spp)
                col_b.metric("Ind. veda nacional", n_nac)
                col_c.metric("Ind. veda regional", n_reg)
                st.markdown("---")
                df_v = pd.DataFrame(todas_vedas)[
                    ['cobertura', 'nombre_cientifico', 'n_individuos', 'nivel', 'norma', 'alerta']
                ]
                df_v.columns = ['Cobertura', 'Nombre científico', 'N ind.', 'Nivel', 'Norma', 'Alerta']
                _am = df_v['Nombre científico'].apply(_amenaza_de_nombre).apply(pd.Series)
                _am.columns = [f"Amenaza {c}" for c in _am.columns]
                df_v = pd.concat([df_v, _am], axis=1)
                _nivel_txt = {"nacional": "Nacional", "regional": "Regional",
                              "nacional+regional": "Nacional + regional"}
                filas_inv = [
                    {**r, "Nivel": _nivel_txt.get(r["Nivel"], r["Nivel"])}
                    for r in df_v.to_dict("records")
                ]
                st.markdown(_tabla_vedas_html(filas_inv, [
                    ("Cobertura", "Cobertura", "texto"),
                    ("Nombre científico", "Nombre científico", "sci"),
                    ("N ind.", "N ind.", "texto"),
                    ("Nivel de veda", "Nivel", "texto"),
                    ("MADS", "Amenaza MADS", "badge"), ("UICN", "Amenaza UICN", "badge"),
                    ("CITES", "Amenaza CITES", "badge"),
                    ("Norma", "Norma", "texto"),
                    ("Alerta", "Alerta", "largo"),
                ]), unsafe_allow_html=True)
                if any('nacional' in v.get('nivel', '') for v in todas_vedas):
                    st.error(
                        "**Obligaciones — veda nacional (Circular MADS 8201-2-808/2019):**\n"
                        "1. Censo al 100% de individuos fustales de la especie vedada.\n"
                        "2. Medidas in situ: rescate y reubicación de individuos.\n"
                        "3. Medidas ex situ: propagación en vivero y siembra en área de compensación.\n"
                        "4. Shapefile georreferenciado con localización de cada individuo vedado."
                    )
                if any(v.get('nivel') == 'regional' for v in todas_vedas):
                    car_txt = car_proyecto or "la CAR competente"
                    st.warning(
                        f"**Obligaciones — veda regional ({car_txt}):**\n"
                        "1. Solicitud formal ante GIT Forestal de la CAR.\n"
                        "2. Concepto técnico favorable previo a cualquier intervención.\n"
                        "3. Justificación de interés público o condición de riesgo.\n"
                        "4. Medidas de compensación o reposición que determine la CAR."
                    )
            else:
                st.success(
                    "✅ Ninguna especie del inventario figura en la base de datos de vedas "
                    f"(nacional ni {car_proyecto or 'regional'}). "
                    "Verifica igualmente con la CAR competente antes de la radicación."
                )
        else:
            st.caption(
                "💡 Carga el KMZ y el inventario forestal para ver el cruce automático "
                "con las especies inventariadas."
            )

    if "navegador" in partes:
        # ── Navegador de vedas por CAR (las 31 CAR de Colombia) ──────────────────
        st.markdown("---")
        _section("Vedas Nacionales y por CAR — Mapa Completo (31 CAR)", "🏛️")
        # La veda NACIONAL se muestra siempre, sin importar la CAR elegida.
        st.markdown("### 🇨🇴 NACIONAL — 🔴 Veda indefinida (todo el territorio)")
        st.caption(
            "Aplica siempre, en cualquier jurisdicción, además de la veda regional de la CAR. "
            "Fuentes: Res. 0316/1974, 0213/1977 y 0801/1977 INDERENA · "
            "Ley 61/1985 · Res. 1602/1995 + Res. 020/1996 MADS"
        )
        rows_nac = [
            {
                "Nombre común": sp["nombre_comun"],
                "sci": sp["sci_fragmentos"],
                "Alcance": alcance_entrada(sp["sci_fragmentos"]),
                **{f"Amenaza {k}": v for k, v in
                   _amenaza_de_fragmentos(tuple(sp["sci_fragmentos"])).items()},
                "Norma": sp["norma"],
                "Nota": sp["nota"],
            }
            for sp in VEDAS_NACIONALES
        ]
        st.markdown(_tabla_vedas_html(rows_nac, [
            ("Nombre común", "Nombre común", "texto"),
            ("Nombre científico", "sci", "sci"),
            ("Alcance", "Alcance", "largo"),
            ("MADS", "Amenaza MADS", "badge"), ("UICN", "Amenaza UICN", "badge"),
            ("CITES", "Amenaza CITES", "badge"),
            ("Norma", "Norma", "texto"),
            ("Nota", "Nota", "largo"),
        ]), unsafe_allow_html=True)
        st.markdown("---")

        cars_disponibles = sorted(VEDAS_REGIONALES.keys())
        default_cars = [car_proyecto] if car_proyecto and car_proyecto in VEDAS_REGIONALES else []
        cars_sel = st.multiselect(
            "Selecciona una o varias CAR para ver su veda regional (la nacional ya se muestra arriba)",
            options=cars_disponibles,
            default=default_cars,
            help="Si seleccionaste una CAR en el sidebar, aparece preseleccionada.",
            key=f"vedas_cars_sel{key_suffix}"
        )
        if not cars_sel:
            st.caption("Selecciona una CAR para ver su veda regional.")
        else:
            _c1, _c2 = st.columns([1, 2])
            _incl_nac = _c1.checkbox(
                "Incluir veda nacional en el Excel", value=True,
                key=f"vedas_excel_nac{key_suffix}",
            )
            _c2.download_button(
                f"⬇️ Descargar Excel de vedas ({len(cars_sel)} CAR)",
                data=_excel_vedas_por_cars(tuple(cars_sel), incluir_nacional=_incl_nac),
                file_name="vedas_" + "_".join(cars_sel[:4]).replace(" ", "")
                          + ("_y_otras" if len(cars_sel) > 4 else "") + ".xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"dl_vedas_cars{key_suffix}",
            )
            st.caption(
                "ℹ️ Columna **Alcance**: si dice «Todo el género», la veda cubre todas las "
                "especies de ese género (por eso en la tabla solo aparece el nombre del género)."
            )
            for car_key in cars_sel:
                datos = VEDAS_REGIONALES[car_key]
                tipo_badge = (
                    "🔴 Veda indefinida" if datos.get("tipo") == "indefinida"
                    else "🟡 Veda temporal" if datos.get("tipo") == "temporal"
                    else "⚪ Sin veda regional propia"
                )
                st.markdown(f"### {car_key} — {tipo_badge}")
                st.markdown(
                    f"📋 **Norma:** {datos['norma']}  \n"
                    f"ℹ️ {datos['nota']}"
                )
                rows = [
                    {
                        "Nombre común": sp["nombre_comun"],
                        "sci": sp["sci_fragmentos"],
                        "Alcance": alcance_entrada(sp["sci_fragmentos"]),
                        "Norma": sp.get("norma", datos["norma"]),
                        **{f"Amenaza {k}": v for k, v in
                           _amenaza_de_fragmentos(tuple(sp["sci_fragmentos"])).items()},
                    }
                    for sp in datos.get("spp", [])
                ]
                if rows:
                    st.markdown(_tabla_vedas_html(rows, [
                        ("Nombre común", "Nombre común", "texto"),
                        ("Nombre científico", "sci", "sci"),
                        ("Alcance", "Alcance", "largo"),
                        ("MADS", "Amenaza MADS", "badge"), ("UICN", "Amenaza UICN", "badge"),
                        ("CITES", "Amenaza CITES", "badge"),
                    ] + ([("Norma", "Norma", "texto")]
                         if any("norma" in sp for sp in datos.get("spp", [])) else [])),
                        unsafe_allow_html=True)
                elif datos.get("solo_nacional"):
                    st.caption("👉 Sin especies propias — aplica la veda NACIONAL de arriba.")
                st.markdown("---")


def _build_excel_especies_zv(df):
    buf_zv = io.BytesIO()
    with pd.ExcelWriter(buf_zv, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Especies", index=False)
        ws = writer.sheets["Especies"]
        headers = list(df.columns)
        header_fill = PatternFill("solid", fgColor="2E7D32")
        for c, h in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=c)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", wrap_text=True)
        amenaza_fill = {
            "CR": PatternFill("solid", fgColor="C0392B"),
            "EN": PatternFill("solid", fgColor="E67E22"),
            "VU": PatternFill("solid", fgColor="F1C40F"),
        }
        col_amenaza = headers.index("Amenaza (IUCN/Nacional)") + 1
        for r in range(2, ws.max_row + 1):
            amz = ws.cell(row=r, column=col_amenaza).value
            if amz in amenaza_fill:
                ws.cell(row=r, column=col_amenaza).fill = amenaza_fill[amz]
        widths = {
            "Código zona de vida": 14, "Zona de vida": 28,
            "Nombre científico": 24, "Nombre común": 22,
            "Familia": 18, "Grupo sucesional": 16,
            "Amenaza (IUCN/Nacional)": 14, "Origen en Colombia": 14,
            "Observaciones": 55, "Origen": 34, "Fuente del grupo": 70,
        }
        for i, h in enumerate(headers, start=1):
            ws.column_dimensions[get_column_letter(i)].width = widths.get(h, 18)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
    buf_zv.seek(0)
    return buf_zv.getvalue()


def _lista_siembra(archivo_barra=None, key_suffix=""):
    """Lista de siembra según lo elegido en la pestaña de zona de vida.
    Se lee de session_state para que Exportar use exactamente lo mismo."""
    ss = st.session_state
    catalogo = _cargar_especies_por_zona_vida()
    zona = ss.get(f"zona_vida_sel_key{key_suffix}")
    archivo = ss.get(f"zv_inventario{key_suffix}")
    if archivo is None and ss.get(f"zv_usar_barra{key_suffix}"):
        archivo = archivo_barra

    inv, error = None, None
    if archivo is not None:
        try:
            inv = leer_especies_inventario(io.BytesIO(archivo.getvalue()))
        except Exception as e:
            error = str(e)

    lista, excluidas = armar_lista_siembra(
        catalogo, ZONAS_VIDA[zona] if zona else None, inv, _amenaza_max,
        excluir_exoticas=ss.get(f"zv_sin_exoticas{key_suffix}", True),
        excluir_genero=ss.get(f"zv_sin_genero{key_suffix}", True),
        excluir_por_confirmar=ss.get(f"zv_sin_confirmar{key_suffix}", False),
        excluir_incompletas=ss.get(f"zv_sin_incompletas{key_suffix}", True),
    )
    quitar = ss.get(f"zv_quitar{key_suffix}", [])
    lista = lista[~lista["Nombre científico"].isin(quitar)].reset_index(drop=True)
    return lista, excluidas, error


def _render_tab_especies_zv(key_suffix="", zv_auto=None, zv_motivo="", inventario_barra=None):
    _section("Especies para siembra por Zona de Vida", "🌳")

    if _cargar_especies_por_zona_vida().empty:
        st.warning("No se encontró config/especies_por_zona_vida.csv.")
        return

    zona = st.selectbox(
        "1. Zona de vida",
        options=[None] + list(ZONAS_VIDA.keys()),
        format_func=lambda c: "— todas —" if c is None else f"{c} — {ZONAS_VIDA[c]}",
        key=f"zona_vida_sel_key{key_suffix}",
    )
    if zv_auto and zv_auto != zona:
        st.caption(f"💡 Sugerencia automática (según bioma y elevación): **{zv_auto}** — {ZONAS_VIDA[zv_auto]}")
    elif zv_motivo and not zv_auto:
        st.caption(f"ℹ️ {zv_motivo}")

    st.file_uploader(
        "2. Inventario para complementar la lista (opcional, Excel)",
        type=["xlsx", "xls"], key=f"zv_inventario{key_suffix}",
    )
    if inventario_barra is not None:
        st.checkbox("Usar el inventario que ya cargué",
                    key=f"zv_usar_barra{key_suffix}")

    c1, c2, c3, c4 = st.columns(4)
    c1.checkbox("Excluir exóticas", value=True, key=f"zv_sin_exoticas{key_suffix}")
    c2.checkbox("Quitar las que solo llegan a género", value=True, key=f"zv_sin_genero{key_suffix}")
    c3.checkbox("Quitar las del inventario por confirmar", value=False, key=f"zv_sin_confirmar{key_suffix}")
    c4.checkbox("Quitar las que no tienen info completa", value=True,
                key=f"zv_sin_incompletas{key_suffix}",
                help="Sin nombre común o sin tipo de crecimiento.")

    lista, excluidas, error = _lista_siembra(inventario_barra, key_suffix)
    if error:
        st.error(f"No pude leer el inventario: {error}")

    quitar = st.session_state.get(f"zv_quitar{key_suffix}", [])
    opciones = sorted(set(lista["Nombre científico"]) | set(quitar))
    st.multiselect("Quitar además estas especies", options=opciones,
                   key=f"zv_quitar{key_suffix}")

    _metric_row([
        ("Especies listadas", len(lista)),
        ("Del inventario", int(lista["Origen"].str.startswith("Inventario").sum())),
        ("Por confirmar", int((lista["Origen"] == "Inventario (por confirmar)").sum())),
        ("Excluidas", len(excluidas)),
    ])
    if (lista["Origen"] == "Inventario (por confirmar)").any():
        st.warning(
            "Las especies **por confirmar** no aparecen registradas en Colombia ni en el "
            "catálogo ni en la base de Kew. Revisa primero que el nombre esté bien escrito."
        )

    st.markdown(_tabla_especies_zona_vida_html(lista), unsafe_allow_html=True)
    st.caption("**Tipo de crecimiento:** ST = Secundaria tardía.")

    if not excluidas.empty:
        with st.expander(f"Ver especies excluidas ({len(excluidas)})"):
            st.dataframe(excluidas, hide_index=True)

    st.caption(
        "Catálogo curado a partir de listados regionales (Caribe, Boyacá, "
        "Cundinamarca) y verificado contra IUCN, Catálogo de Plantas de "
        "Colombia y el Libro Rojo de Especies Maderables (Cárdenas & "
        "Salinas, 2007). El origen (nativa o introducida) de las especies del "
        "inventario se verifica con la World Checklist of Vascular Plants, RBG Kew."
    )
    st.download_button(
        "⬇️ Descargar esta lista (Excel)",
        data=_build_excel_especies_zv(lista),
        file_name=f"especies_siembra_{zona or 'todas_zonas'}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key=f"btn_descarga_especies_zv{key_suffix}",
    )


# ══════════════════════════════════════════════════════════════════════════════
# PANTALLA DE BIENVENIDA
# ══════════════════════════════════════════════════════════════════════════════
# ══════════════════════════════════════════════════════════════════════════════
# HERRAMIENTA 2: ESPECIES EN VEDA
# ══════════════════════════════════════════════════════════════════════════════
if _ES_VEDAS:
    _render_tab_consulta_vedas(key_suffix="_herr", todas_vedas=None, car_proyecto="",
                               partes=("consulta", "navegador"))
    st.stop()

# ══════════════════════════════════════════════════════════════════════════════
# HERRAMIENTA 1: FORMULARIO (los resultados se abren en otra pestaña)
# ══════════════════════════════════════════════════════════════════════════════
_corrida_id = st.query_params.get("corrida")
if not _corrida_id:
    with st.form("herramienta", border=True):
        _nombre = st.text_input("Proyecto :red[*]", key="f_proyecto")
        _c1, _c2 = st.columns(2)
        _tecnico = _c1.text_input("Técnico forestal :red[*]", key="f_tecnico",
                                  help="Aparece en las planchas: «Elaborado por».")
        _tarjeta = _c2.text_input("Tarjeta profesional :red[*]", key="f_tarjeta", placeholder="Ej.: 00000-000000 ANT")
        _logo = st.file_uploader("Logo", type=["png", "jpg", "jpeg"], key="f_logo",
                                 help="Opcional. Si no subes uno, las planchas llevan el de Unergy.")
        _kmz = st.file_uploader("KMZ del proyecto :red[*]", type=["kmz", "kml"], key="f_kmz")
        st.caption("Carpetas «Proyecto» (polígono de impacto) y «Coberturas vegetales» (una por tipo de cobertura).")
        _inv = st.file_uploader("Inventario forestal :red[*]", type=["xlsx", "xls"], key="f_inventario")
        st.caption("Columnas: Nombre científico, DAP a (m), Cobertura y AB t (m2) (opcional).")
        with st.expander("Opciones avanzadas"):
            _c1, _c2 = st.columns(2)
            _dap = _c1.number_input(
                "DAP mínimo (cm)", min_value=1.0, max_value=30.0,
                value=float(settings.DAP_MIN_DEFAULT), step=0.5, help="CAP ≥ 31 cm → DAP ≈ 9.87 cm")
            from config.vedas import VEDAS_REGIONALES as _VEDAS_REGIONALES_FORM
            _car = _c2.selectbox(
                "Autoridad ambiental (CAR)", options=[""] + sorted(_VEDAS_REGIONALES_FORM.keys()),
                format_func=lambda c: c or "Automática (por municipio)",
                help="Vacía = se detecta sola por el municipio del polígono de impacto.")
            aee_ui.campos_opciones("aee")
        _ejecutar = st.form_submit_button("Ejecutar", icon=":material/send:", type="primary")

    if _ejecutar:
        _faltan = [n for n, v in (("Proyecto", _nombre.strip()), ("Técnico forestal", _tecnico.strip()),
                                  ("Tarjeta profesional", _tarjeta.strip()), ("KMZ del proyecto", _kmz),
                                  ("Inventario forestal", _inv)) if not v]
        if _faltan:
            st.error("Falta: " + ", ".join(_faltan) + ".")
        else:
            _id = corridas.guardar({
                "proyecto": _nombre.strip(), "tecnico": _tecnico.strip(), "tarjeta": _tarjeta.strip(),
                "logo": _logo.getvalue() if _logo else None,
                "kmz": (_kmz.name, _kmz.getvalue()), "inventario": (_inv.name, _inv.getvalue()),
                "dap_min": _dap, "car": _car, "fecha": datetime.date.today(),
                "aee_rangos": list(st.session_state["aee_rangos"]),
                "aee_grupos": list(st.session_state["aee_grupos"]),
                "aee_anio": int(st.session_state["aee_anio"]),
            })
            st.html(f"<script>window.open(window.location.pathname + '?corrida={_id}', '_blank');</script>",
                    unsafe_allow_javascript=True)
            st.success("Listo: los resultados se abren en una pestaña nueva del navegador. Si el navegador "
                       "bloqueó la ventana emergente, usa el botón.")
            st.link_button("Ver resultados", f"?corrida={_id}", icon=":material/open_in_new:", type="primary")
    st.markdown(estilo_unergy.que_calcula(), unsafe_allow_html=True)
    st.stop()

# ── Pestaña de resultados: insumos de la corrida guardada ──
_datos_corrida = corridas.cargar(_corrida_id)
if not _datos_corrida:
    st.error("Esta corrida ya no está disponible (pasaron más de 3 días o el servidor se reinició). "
             "Vuelve a ejecutar la herramienta.")
    st.link_button("Nueva corrida", "./", icon=":material/arrow_back:")
    st.stop()
nombre_proyecto = _datos_corrida["proyecto"]
impacto_file = corridas.Archivo(*_datos_corrida["kmz"])
excel_file = corridas.Archivo(*_datos_corrida["inventario"])
dap_min = _datos_corrida["dap_min"]
car_proyecto = _datos_corrida["car"]
for _k in ("aee_rangos", "aee_grupos", "aee_anio"):
    st.session_state[_k] = _datos_corrida[_k]
st.session_state["plancha_info"] = {k: _datos_corrida.get(k) for k in ("proyecto", "tecnico", "tarjeta", "logo",
                                                                       "fecha")}
_slug_proyecto = re.sub(r"[^\w-]+", "_", nombre_proyecto.strip()).strip("_")
st.markdown(f"""
<div class="unergy-header">
  <div class="unergy-logo">🌿</div>
  <div>
    <h1>{html.escape(nombre_proyecto)}</h1>
    <p>Plan de Compensación Biótica &nbsp;·&nbsp; Unergy &nbsp;·&nbsp; Manual 2026 (Res. 0305/2026 MADS)</p>
  </div>
</div>
""", unsafe_allow_html=True)

# ══════════════════════════════════════════════════════════════════════════════
# PROCESAMIENTO
# ══════════════════════════════════════════════════════════════════════════════
@st.cache_resource(show_spinner=False)
def _init_gee():
    """Inicializa GEE una sola vez por proceso (antes: en cada interacción)."""
    ok, msg = utils.init_gee_session()
    if not ok:
        raise RuntimeError(msg)   # si falla no se guarda en caché y se reintenta
    return msg


with st.spinner("Conectando a Google Earth Engine..."):
    try:
        _init_gee()
    except RuntimeError as e:
        st.error(f"❌ {e}")
        st.stop()

# Las etapas pesadas (KMZ + GEE + inventario) se guardan en caché según el
# contenido de los archivos. Así, mover un selector o cambiar de pestaña ya no
# vuelve a consultar GEE ni a reprocesar el inventario.
@st.cache_resource(show_spinner=False, ttl=6 * 3600, max_entries=8)
def _procesar_geo(kmz_bytes, nombre):
    gdf = inputs.cargar_poligono_impacto(io.BytesIO(kmz_bytes), nombre)
    ok, msg = inputs.validar_geometria(gdf)
    if not ok:
        raise ValueError(msg)
    try:
        cob = inputs.extraer_coberturas_de_kmz(io.BytesIO(kmz_bytes), nombre)
        cob_err = None
    except Exception as e:
        cob, cob_err = {}, str(e)
    ctx = contexto.obtener_contexto_impacto(gdf)
    return gdf, cob, cob_err, ctx


@st.cache_data(show_spinner=False, max_entries=8)
def _procesar_inventario(excel_bytes, dap_min, car):
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        tmp.write(excel_bytes)
        ruta = tmp.name
    try:
        return inventario.procesar_inventario(ruta, dap_min=dap_min, car=car)
    finally:
        os.unlink(ruta)


with st.spinner("Leyendo el KMZ y obteniendo contexto geográfico + tasas BAU (GEE)..."):
    try:
        _gdf, _cob, _cob_err, _ctx = _procesar_geo(impacto_file.getvalue(), impacto_file.name)
    except ValueError as e:
        st.error(f"❌ {e}"); st.stop()
    except Exception as e:
        st.error(f"❌ Error leyendo el KMZ o consultando GEE: {e}"); st.stop()

# Copias: lo que sigue modifica ctx y coberturas, y no debe tocar el caché
gdf_impacto = _gdf.copy()
gdf_proj = gdf_impacto.to_crs(epsg=3116)
area_impacto_ha = gdf_proj.geometry.area.sum() / 10000
coberturas_kmz = dict(_cob)
ctx = dict(_ctx)
if _cob_err:
    st.warning(f"⚠️ No se pudieron leer coberturas del KMZ: {_cob_err}")

# ─── AEE + coberturas + fauna: arranca ya, en segundo plano ───
# (no bloquea: mientras corre se puede trabajar en las demás pestañas)
_aee_error = None
try:
    try:
        _geom_cob = inputs.geometrias_coberturas_kmz(impacto_file.getvalue(), impacto_file.name)
    except Exception:
        _geom_cob = {}
    aee_ui.arrancar("aee", impacto_file.getvalue(), gdf_impacto.to_crs(4326).union_all(), ctx,
                    list(coberturas_kmz), coberturas_geom=_geom_cob)
except Exception as e:
    _aee_error = str(e)

# ─── CAR competente: automática por municipio/departamento, con override manual ───
_car_detectada = ctx.get('car')
if not car_proyecto and _car_detectada:
    car_proyecto = _car_detectada
    st.info(
        f"📍 CAR detectada automáticamente para **{ctx['municipio']} "
        f"({ctx['departamento']})** → **{car_proyecto}**. "
        f"{ctx.get('car_mensaje', '')}"
    )
elif not car_proyecto and not _car_detectada:
    st.warning(
        f"⚠️ No se pudo determinar la CAR automáticamente para "
        f"{ctx['municipio']} ({ctx['departamento']}). {ctx.get('car_mensaje', '')}"
    )
elif car_proyecto and _car_detectada and car_proyecto != _car_detectada:
    st.warning(
        f"⚠️ Elegiste **{car_proyecto}** en Opciones avanzadas, "
        f"pero la detección automática por municipio/departamento sugiere "
        f"**{_car_detectada}** ({ctx.get('car_mensaje', '')}). Verifica cuál "
        f"es la CAR competente antes de continuar — se usará la que "
        f"seleccionaste manualmente ({car_proyecto})."
    )

if coberturas_kmz:
    ctx['areas_cobertura'] = coberturas_kmz
    fuente_coberturas = "KMZ del proyecto (áreas reales)"
else:
    fuente_coberturas = "IDEAM 1:100K (genérico)"
    st.warning("⚠️ No se encontró folder 'Coberturas vegetales' en el KMZ. Usando IDEAM 1:100K.")

with st.spinner("Procesando inventario forestal (criterios A, B, C)..."):
    try:
        fcafu_por_cobertura = _procesar_inventario(excel_file.getvalue(), dap_min, car_proyecto)
    except Exception as e:
        st.error(f"❌ Error procesando inventario: {e}"); st.stop()

# ── Factor aprobado por la autoridad (reemplaza el FCAFU calculado) ──────
with st.expander("📌 ¿Ya tienes el factor aprobado en la resolución? Escríbelo aquí (opcional)"):
    st.caption("Deja vacío para usar el calculado. El factor que escribas reemplaza al FCAFU "
               "de esa cobertura en el área a compensar, la adicionalidad y el Excel.")
    for _cob, _d in fcafu_por_cobertura.items():
        _d["FCAFU_calculado"] = _d["FCAFU"]
        _aprobado = st.number_input(
            f"{_cob} — calculado: {_d['FCAFU']:.3f}",
            min_value=0.0, value=None, step=0.05, format="%.3f",
            key=f"fcafu_res_{impacto_file.name}_{excel_file.name}_{_cob}",
        )
        _d["FCAFU_aprobado"] = _aprobado
        if _aprobado is not None:
            _d["FCAFU"] = _aprobado
_con_resolucion = [c for c, d in fcafu_por_cobertura.items() if d["FCAFU_aprobado"] is not None]
if _con_resolucion:
    st.info("📌 Usando el factor aprobado en la resolución para: " + ", ".join(_con_resolucion))

with st.spinner("Calculando ATC por rango..."):
    try:
        atc_resultados = atc.calcular_atc_por_rangos(fcafu_por_cobertura, ctx)
    except Exception as e:
        st.error(f"❌ Error calculando ATC: {e}"); st.stop()

alertas_plan, alertas_error = None, None
with st.spinner("Consultando alertas recientes de pérdida de vegetación..."):
    try:
        alertas_plan = alertas_ui.consultar(gdf_impacto, ctx)
    except Exception as e:
        alertas_error = str(e)
        st.warning(f"⚠️ No se pudieron consultar las alertas recientes: {e}")

st.success("✅ Procesamiento completo")

# Tasas BAU
tasa_bau     = ctx.get('tasa_bau', 0.005)
tasa_bau_szh = ctx.get('tasa_bau_szh', tasa_bau)
tasa_bau_zh  = ctx.get('tasa_bau_zh',  tasa_bau)
fuente_bau     = ctx.get('tasa_bau_fuente',     'Hansen GFC')
fuente_bau_szh = ctx.get('tasa_bau_szh_fuente', 'Hansen GFC')
fuente_bau_zh  = ctx.get('tasa_bau_zh_fuente',  'Hansen GFC')

TASA_POR_NIVEL = {
    "Rango 1": tasa_bau,
    "Rango 2": tasa_bau_szh,
    "Rango 3": tasa_bau_zh,
    "Rango 4": tasa_bau,
    "Rango 5": tasa_bau_szh,
    "Rango 6": tasa_bau_zh,
}
# ── Selector de ecosistema para la curva de RESTAURAR ─────────────────────
from config.ecosistemas_k import detectar_ecosistema_por_bioma

# ══════════════════════════════════════════════════════════════════════════════
# RESULTADOS: todo en una sola página, en el orden del plan
# ══════════════════════════════════════════════════════════════════════════════
# Cada sección es un contenedor creado aquí en orden visual; el código de cada
# una se escribe más abajo (en otro orden) y aparece en su lugar.
tab1, tab2, tab3, tab9, tab4, tab8, tab6, tab7, tab5 = st.tabs([
    "📍 Contexto",
    "🌳 FCAFU",
    "📐 ATC",
    "🦜 AEE y fauna",
    "🌱 Adicionalidad",
    "🛰️ Alertas recientes",
    "🔍 Vedas del inventario",
    "🌿 Especies por zona de vida",
    "📥 Exportar",
])
with tab4:
    _section("Adicionalidad", "🌱")

_bioma_ctx = ctx.get('bioma_principal', 'Desconocido')
_eco_auto = detectar_ecosistema_por_bioma(_bioma_ctx)

with tab4:
    st.caption("Ecosistema para la curva de restauración")

    if _eco_auto:
        st.success(
            f"✅ Auto-detectado desde el Bioma-Unidad Biótica del área de "
            f"impacto: **\"{_bioma_ctx}\"** → **{_eco_auto}**"
        )
        _default_eco = _eco_auto
    else:
        st.info(
            f"ℹ️ No se pudo auto-detectar el tipo de ecosistema a partir de "
            f"**\"{_bioma_ctx}\"** (bioma no cubierto por el clasificador — "
            f"ej. páramo, Helobioma, Peinobioma, Orobioma sin calificativo "
            f"de humedad). **Selecciona manualmente.**"
        )
        _default_eco = DEFAULT_ECOSISTEMA

    ecosistema_sel = st.selectbox(
        "Tipo de ecosistema (Holdridge)"
        + ("" if _eco_auto else " — selección manual requerida"),
        options=list(ECOSISTEMAS_K.keys()),
        format_func=lambda c: f"{c} — {ECOSISTEMAS_K[c]['nombre']} ({ECOSISTEMAS_K[c]['confianza']})",
        index=list(ECOSISTEMAS_K.keys()).index(_default_eco),
    )
    if ecosistema_sel != _eco_auto:
        st.caption("↳ Ecosistema ajustado manualmente (distinto al auto-detectado).")

    _eco_info = ECOSISTEMAS_K[ecosistema_sel]
    if _eco_info["confianza"] == "baja":
        st.warning(
            f"⚠️ k={_eco_info['k']} para {_eco_info['nombre']} es una "
            f"**extrapolación sin cronosecuencia local publicada** — "
            f"documentar como estimación propia si se reporta a una CAR."
        )
    st.caption(f"k = {_eco_info['k']}  ·  t90 ≈ {_eco_info['t90_anios']} años")

K_RESTAURAR = k_por_ecosistema(ecosistema_sel)
F_CONSERVAR = 0.85
F_RESTAURAR = 0.75
HORIZONTES  = [3, 5, 10, 15]
TASA_BAU    = tasa_bau

# ── Selector de Zona de Vida (Holdridge) para especies de compensación ────
# Reutiliza el mismo bioma_principal ya calculado arriba, más la elevación
# media (SRTM) del polígono de impacto, para sugerir de qué fila de
# config/especies_por_zona_vida.csv sacar las especies recomendadas.
_elev_ctx = ctx.get('elevacion_media_m')
_zv_auto, _zv_motivo = detectar_zona_vida(_bioma_ctx, _elev_ctx)
# El menú para elegir zona de vida vive en la pestaña "Especies Zona de
# Vida" (Tab 7), no en la barra lateral — ver más abajo. Se lee de
# st.session_state porque el código de Tab 5 (Exportar) corre antes que
# el de Tab 7 en este archivo; Streamlit ya deja el valor actualizado
# en session_state antes de rehacer el script, así que esto no se
# desfasa un run de retraso.


# ════════════════════════════════════════════════════════════════════════
# TAB 1 — CONTEXTO
# ════════════════════════════════════════════════════════════════════════
with tab1:
    _section("Contexto Geográfico del Proyecto", "📍")

    _metric_row([
        ("Área de impacto", f"{area_impacto_ha:.4f} ha"),
        ("Municipio", ctx.get('municipio', 'n/d')),
        ("Departamento", ctx.get('departamento', 'n/d')),
    ])
    _metric_row([
        ("Bioma IAvH", ctx.get('bioma_principal', 'n/d')),
        ("Zona hidrográfica (ZH)", ctx.get('zh', 'n/d')),
        ("Subzona hidrográfica (SZH)", ctx.get('szh', 'n/d')),
    ])

    _section("Tasa de Pérdida de Bosque BAU (Hansen GFC)", "🌲")
    st.caption("Calculada con Hansen GFC 2001–2025 sobre cada unidad espacial. "
               "Cada nivel jerárquico usa la tasa de su unidad.")

    _metric_row([
        (f"Municipio · {ctx.get('municipio','n/d')}", f"{tasa_bau*100:.3f} %",
         f"Usada en R1 y R4 · {fuente_bau}"),
        (f"SZH · {ctx.get('szh','n/d')}", f"{tasa_bau_szh*100:.3f} %",
         f"Usada en R2 y R5 · {fuente_bau_szh}"),
        (f"ZH · {ctx.get('zh','n/d')}", f"{tasa_bau_zh*100:.3f} %",
         f"Usada en R3 y R6 · {fuente_bau_zh}"),
    ])

    _section(f"Coberturas Impactadas · {fuente_coberturas}", "🗺️")
    if ctx.get('areas_cobertura'):
        df_cob = pd.DataFrame([
            {"Cobertura": k, "Área (ha)": round(v, 4)}
            for k, v in ctx['areas_cobertura'].items()
        ])
        total_cob = sum(ctx['areas_cobertura'].values())
        df_cob.loc[len(df_cob)] = ["**TOTAL**", round(total_cob, 4)]
        st.dataframe(df_cob, use_container_width=True, hide_index=True)
    else:
        st.warning("⚠️ No se detectaron coberturas.")

    _section("Iniciativas de Conservación en la Zona", "🌿")
    st.caption(
        "RUNAP, REAA, OMEC, Bosque Seco Tropical (IAvH), Reservas Forestales Ley 2a "
        "y Portafolio CAR (si aplica) — a nivel de Municipio y SZH."
    )

    _cache_key = f"iniciativas_{ctx.get('municipio','')}_{ctx.get('szh','')}"

    # Se consultan solas al procesar el proyecto (antes había que pulsar un
    # botón). Quedan en caché por municipio + SZH, así que cambiar de pestaña
    # o mover un selector no vuelve a consultar GEE, y la pestaña Exportar
    # siempre las encuentra para el Excel.
    @st.cache_data(show_spinner=False, ttl=6 * 3600, max_entries=16)
    def _iniciativas_cache(clave, _ctx):
        return iniciativas.obtener_iniciativas(_ctx)

    if _cache_key not in st.session_state:
        with st.spinner("Consultando iniciativas de conservación en GEE (RUNAP, REAA, OMEC, BST, reservas)..."):
            try:
                st.session_state[_cache_key] = _iniciativas_cache(_cache_key, ctx)
            except Exception as e:
                st.error(f"❌ No se pudieron consultar las iniciativas en GEE: {e}")
                st.button("🔄 Reintentar consulta", key="btn_iniciativas_reintentar")

    if _cache_key in st.session_state:
        df_ini = iniciativas.deduplicar_iniciativas(st.session_state[_cache_key])
        if df_ini.empty:
            st.info("No se encontraron iniciativas de conservación en el municipio ni la SZH.")
        else:
            st.dataframe(df_ini, use_container_width=True, hide_index=True)
            st.download_button(
                "⬇️ Descargar iniciativas (CSV)",
                # sep=';' — Excel en español usa ',' como separador decimal, así
                # que interpreta ';' como separador de columnas. Como nuestros
                # valores (ej. columna 'niveles', tags de OMEC/REAA) ya tienen
                # comas adentro, usar ',' como separador partía esas celdas.
                # encode('utf-8-sig') agrega el BOM que Excel necesita para
                # detectar UTF-8 y no romper tildes/ñ (CaÃ±o -> Caño).
                data=df_ini.to_csv(index=False, sep=';').encode("utf-8-sig"),
                file_name=f"{ctx.get('municipio','proyecto')}_iniciativas_conservacion.csv",
                mime="text/csv",
            )


# ── Cálculo global de vedas detectadas (disponible para tab2 y tab6) ──
todas_vedas = []
for cob, d in fcafu_por_cobertura.items():
    for v in d.get('vedas_detectadas', []):
        todas_vedas.append({**v, 'cobertura': cob})


# ════════════════════════════════════════════════════════════════════════
# TAB 2 — FCAFU
# ════════════════════════════════════════════════════════════════════════
with tab2:
    _section("FCAFU por cobertura", "🌳")
    st.caption("FCAFU = 1 + A + B + C  ·  Manual 2026 (Res. 0305/2026 MADS). "
               "Si escribiste un factor aprobado en resolución, la columna FCAFU muestra ese valor.")

    if fcafu_por_cobertura:
        # ── Alerta de vedas: una línea; el detalle va plegado ─────────────
        if todas_vedas:
            n_nac = sum(v['n_individuos'] for v in todas_vedas if 'nacional' in v['nivel'])
            n_reg = sum(v['n_individuos'] for v in todas_vedas if v['nivel'] == 'regional')
            st.error(
                f"🚫 Hay especies en veda: {n_nac} ind. en veda nacional y "
                f"{n_reg} ind. en veda regional. No cambian el FCAFU, pero generan "
                f"obligaciones ante la CAR."
            )
            with st.expander(f"Ver especies en veda y obligaciones ({len(todas_vedas)} registros)"):
                df_v = pd.DataFrame(todas_vedas)[
                    ['cobertura', 'nombre_cientifico', 'n_individuos', 'nivel', 'norma', 'alerta']
                ]
                df_v.columns = ['Cobertura', 'Nombre científico', 'N ind.', 'Nivel', 'Norma', 'Alerta']
                _am = df_v['Nombre científico'].apply(_amenaza_de_nombre).apply(pd.Series)
                _am.columns = [f"Amenaza {c}" for c in _am.columns]
                df_v = pd.concat([df_v, _am], axis=1)
                _nivel_txt = {"nacional": "Nacional", "regional": "Regional",
                              "nacional+regional": "Nacional + regional"}
                st.markdown(_tabla_vedas_html(
                    [{**r, "Nivel": _nivel_txt.get(r["Nivel"], r["Nivel"])}
                     for r in df_v.to_dict("records")],
                    [("Cobertura", "Cobertura", "texto"),
                     ("Nombre científico", "Nombre científico", "sci"),
                     ("N ind.", "N ind.", "texto"),
                     ("Nivel de veda", "Nivel", "texto"),
                     ("MADS", "Amenaza MADS", "badge"), ("UICN", "Amenaza UICN", "badge"),
                     ("CITES", "Amenaza CITES", "badge"),
                     ("Norma", "Norma", "texto"),
                     ("Alerta", "Alerta", "largo")]), unsafe_allow_html=True)
                if any('nacional' in v['nivel'] for v in todas_vedas):
                    st.warning(
                        "**Obligaciones — veda nacional (Circular MADS 8201-2-808/2019):**\n"
                        "1. Censo al 100% de individuos fustales de especies vedadas.\n"
                        "2. Medidas de manejo in situ: rescate y reubicación.\n"
                        "3. Medidas ex situ: propagación en vivero y siembra en área de compensación.\n"
                        "4. Shapefile con localización de cada individuo vedado."
                    )
                if any(v['nivel'] == 'regional' for v in todas_vedas):
                    car_txt = car_proyecto or "la CAR competente"
                    st.warning(
                        f"**Obligaciones — veda regional {car_txt}:**\n"
                        "1. Solicitud formal ante GIT Forestal de la CAR.\n"
                        "2. Concepto técnico favorable.\n"
                        "3. Justificación de interés público o riesgo.\n"
                        "4. Medidas de compensación/reposición que determine la CAR."
                    )

        # ── Resultado: una tarjeta por cobertura + tabla con los criterios en orden ──
        if len(fcafu_por_cobertura) <= 4:
            _metric_row([
                (cob, f"{d.get('FCAFU', 0):.2f}",
                 f"A {d.get('A', 0):.2f} · B {d.get('B', 0):.2f} · C {d.get('C', 0):.2f}")
                for cob, d in fcafu_por_cobertura.items()
            ])

        df_fcafu = pd.DataFrame([{
            "Cobertura":           cob,
            "N ind.":              d.get('N', 0),
            "S spp.":              d.get('S', 0),
            "A · transformación":  round(d.get('A', 0), 3),
            "B · amenaza":         round(d.get('B', 0), 4),
            "C · diversidad":      round(d.get('C', 0), 3),
            "FCAFU":               round(d.get('FCAFU', 0), 3),
        } for cob, d in fcafu_por_cobertura.items()])
        st.dataframe(df_fcafu, use_container_width=True, hide_index=True)

        # ── Detalle por criterio, en el orden de la fórmula ───────────────
        st.markdown("#### Cómo se calculó cada criterio")
        t_a, t_b, t_c = st.tabs(["A · Transformación", "B · Amenaza", "C · Diversidad"])

        with t_a:
            st.caption(
                "Valor fijo por tipo de cobertura (Tabla 3, Res. 0305/2026). "
                "Coberturas transformadas → A = 0; naturales → A > 0 (hasta 1,0 en bosque denso)."
            )
            st.dataframe(pd.DataFrame([{
                "Cobertura":      cob,
                "N ind.":         d.get('N', 0),
                "Grado":          "Natural" if d.get('A', 0) > 0 else "Transformado",
                "A":              round(d.get('A', 0), 3),
            } for cob, d in fcafu_por_cobertura.items()]),
                use_container_width=True, hide_index=True)

        with t_b:
            st.markdown(
                r"$B = \dfrac{\sum_{i=1}^{N} v_i}{N}$, donde $v_i$ es el valor de amenaza "
                r"del individuo $i$: CR = 1,0 · EN = 0,6 · VU = 0,4 · NT y LC = 0 "
                "(Tabla 4, Res. 0305/2026)."
            )
            st.caption(
                "Para cada individuo se toma la categoría más alta entre MADS (Res. 0126/2024), "
                "CITES e IUCN."
            )

            amenazadas_total = [
                {**sp, 'cobertura': cob}
                for cob, d in fcafu_por_cobertura.items() for sp in d.get('amenazadas', [])
            ]
            if amenazadas_total:
                for cob, d in fcafu_por_cobertura.items():
                    spp_cob = d.get('amenazadas', [])
                    if not spp_cob:
                        continue
                    N = d.get('N', 0)
                    st.markdown(f"**{cob}** — N = {N} ind., B = `{round(d.get('B', 0), 4)}`")
                    rows_b = []
                    for sp in spp_cob:
                        n_sp = sp.get('n_individuos', 1)
                        v = sp.get('valor_b', 0.0)
                        origen = []
                        if sp.get('categoria_por_genero'):
                            origen.append('🧬 género')
                        if sp.get('valor_b_por_veda'):
                            origen.append('🚫 veda')
                        rows_b.append({
                            'Nombre científico': sp.get('nombre_cientifico', ''),
                            'MADS':              sp.get('categoria_amenaza', '—'),
                            'CITES':             sp.get('cites_apendice', '—'),
                            'IUCN':              sp.get('cat_uicn', '—'),
                            'v (máximo)':        v,
                            'N ind.':            n_sp,
                            'Aporte a B':        sp.get('aporte_b', round(v * n_sp / N, 4) if N else 0),
                            'Origen':            ' + '.join(origen) if origen else '—',
                        })
                    st.dataframe(pd.DataFrame(rows_b), use_container_width=True, hide_index=True)
                if any(sp.get('categoria_por_genero') for sp in amenazadas_total):
                    st.caption(
                        "🧬 género: categoría MADS inferida por el género (nombre indeterminado "
                        "en un género de config/generos_alta_amenaza.py)."
                    )
            else:
                st.success("Ninguna especie del inventario tiene categoría de amenaza: B = 0 en todas las coberturas.")

            todas_especies_proyecto = sorted({
                sp for d in fcafu_por_cobertura.values() for sp in d.get('todas_especies', [])
            })
            if todas_especies_proyecto:
                with st.expander(f"Estado de amenaza de todas las especies ({len(todas_especies_proyecto)} spp.)"):
                    mads_idx, cites_idx, iucn_idx, mads_genero_idx, cites_genero_idx = _cargar_indices_amenaza()
                    resultados_resumen = [
                        _consultar_amenaza_sp(
                            sp, mads_idx, cites_idx, iucn_idx,
                            car_filtro=car_proyecto, mads_genero_idx=mads_genero_idx,
                            cites_genero_idx=cites_genero_idx,
                        )
                        for sp in todas_especies_proyecto
                    ]
                    st.markdown(
                        _tabla_consulta_html(
                            resultados_resumen,
                            mostrar_mads=True, mostrar_cites=True, mostrar_iucn=True,
                            mostrar_veda=True, car_filtro=car_proyecto,
                        ),
                        unsafe_allow_html=True
                    )

        with t_c:
            st.markdown(
                r"$C = f\!\left(\dfrac{S}{N}\right)$, donde $S$ es la riqueza de especies y "
                r"$N$ el total de individuos. Mayor diversidad relativa → mayor C; S/N = 1 fuerza C = 1,0."
            )
            filas_c = []
            for cob, d in fcafu_por_cobertura.items():
                n = d.get('N', 0)
                s = d.get('S', 0)
                sn = round(d.get('SN', s / n if n else 0), 4)
                filas_c.append({
                    "Cobertura": cob,
                    "N ind.":    n,
                    "S spp.":    s,
                    "S/N":       sn,
                    "Rango S/N": f"[{round((sn // 0.1) * 0.1, 1):.1f} – {round((sn // 0.1) * 0.1 + 0.1, 1):.1f})",
                    "C":         round(d.get('C', 0), 3),
                })
            st.dataframe(pd.DataFrame(filas_c), use_container_width=True, hide_index=True)
            st.caption("Fuente: tabla de rangos S/N, Res. 0305/2026 MADS.")

    else:
        st.warning(
            "⚠️ El inventario no generó cálculos FCAFU. "
            "Verifica columnas **Nombre científico**, **DAP a (m)** y **Cobertura**."
        )


# ════════════════════════════════════════════════════════════════════════
# TAB 3 — ATC
# ════════════════════════════════════════════════════════════════════════
with tab3:
    _section("Área total a compensar (ATC)", "📐")
    st.caption("ATC = Σ área de la cobertura × (FCAFU + factor del rango)")

    if atc_resultados:
        _rangos = list(atc_resultados.keys())
        _min_r = min(_rangos, key=lambda r: atc_resultados[r]['atc_total'])
        _max_r = max(_rangos, key=lambda r: atc_resultados[r]['atc_total'])
        _metric_row([
            ("ATC mínimo", f"{atc_resultados[_min_r]['atc_total']:.2f} ha",
             f"{_min_r} (factor +{atc_resultados[_min_r]['factor_adicional']})"),
            ("ATC máximo", f"{atc_resultados[_max_r]['atc_total']:.2f} ha",
             f"{_max_r} (factor +{atc_resultados[_max_r]['factor_adicional']})"),
        ])

        # Una sola tabla: filas = coberturas, columnas = rangos (antes: 6 tablas plegadas)
        _primero = atc_resultados[_rangos[0]].get('detalles', [])
        _filas = []
        for det in _primero:
            cob = det.get('cobertura', '')
            fila = {
                "Cobertura":         cob,
                "Área impacto (ha)": round(det.get('area_impacto_ha', 0), 4),
                "FCAFU":             det.get('fcafu_base', 0),
            }
            for r in _rangos:
                parcial = next((x.get('atc_parcial', 0) for x in atc_resultados[r].get('detalles', [])
                                if x.get('cobertura') == cob), 0)
                fila[f"{r} (+{atc_resultados[r]['factor_adicional']})"] = round(parcial, 3)
            _filas.append(fila)
        _total = {"Cobertura": "Total",
                  "Área impacto (ha)": round(sum(f["Área impacto (ha)"] for f in _filas), 4),
                  "FCAFU": None}
        for r in _rangos:
            _total[f"{r} (+{atc_resultados[r]['factor_adicional']})"] = round(atc_resultados[r]['atc_total'], 3)
        _filas.append(_total)
        st.dataframe(pd.DataFrame(_filas), use_container_width=True, hide_index=True)
        st.caption(
            "Cada columna de rango muestra el ATC en hectáreas; el número entre paréntesis es el "
            "factor que se suma al FCAFU. La última fila es el ATC total del rango."
        )


# ════════════════════════════════════════════════════════════════════════
# TAB 9 — AEE, COBERTURAS Y FAUNA (segundo plano)
# ════════════════════════════════════════════════════════════════════════
_atc_por_rango = {r: v["atc_total"] for r, v in (atc_resultados or {}).items()}
with tab9:
    _section("AEE por rango, coberturas y fauna potencial", "🦜")
    st.caption(
        "Zonificación potencial del AEE (bioma del proyecto en el municipio, la subzona y la zona "
        "hidrográfica), coberturas del AEE (IDEAM 1:100.000 y ESA WorldCover a 10 m) y fauna de GBIF con su "
        "probabilidad de presencia en la cobertura que se va a compensar. Arranca solo al cargar el KMZ."
    )
    if _aee_error:
        st.error(f"No se pudo iniciar el cálculo del AEE: {_aee_error}")
    else:
        aee_ui.render("aee", atc_por_rango=_atc_por_rango, prefijo_archivo=f"AEE_fauna_{_slug_proyecto}")


# ════════════════════════════════════════════════════════════════════════
# TAB 4 — ADICIONALIDAD
# ════════════════════════════════════════════════════════════════════════
with tab4:
    import math
    import io as _io
    import altair as alt
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image

    def _fig_a_jpg_bytes(fig, dpi=150, calidad=92):
        buf_png = _io.BytesIO()
        fig.savefig(buf_png, format="png", dpi=dpi, bbox_inches="tight")
        buf_png.seek(0)
        img = Image.open(buf_png).convert("RGB")
        buf_jpg = _io.BytesIO()
        img.save(buf_jpg, format="JPEG", quality=calidad)
        plt.close(fig)
        return buf_jpg.getvalue()

    _section("Adicionalidad esperada", "🌱")
    _metric_row([
        ("Tasa BAU municipio", f"{tasa_bau*100:.3f} %"),
        ("Tasa BAU subzona hidrográfica", f"{tasa_bau_szh*100:.3f} %"),
        ("Tasa BAU zona hidrográfica", f"{tasa_bau_zh*100:.3f} %"),
    ])

    if atc_resultados:
        # ── 1. Hectáreas adicionales por rango: un escenario a la vez ─────
        st.markdown("#### Hectáreas adicionales por rango")
        _desc = {
            "Conservar": "Hectáreas que no se pierden frente a la deforestación esperada (tasa BAU del nivel de cada rango).",
            "Restaurar": f"Hectáreas de cobertura que se recuperan (Chapman-Richards, k = {K_RESTAURAR}, ecosistema: {ecosistema_sel}).",
            "Mix 50/50": "Mitad del ATC en conservación y mitad en restauración.",
        }
        for _esc, _tab in zip(_desc, st.tabs(list(_desc))):
            with _tab:
                _filas_e = []
                for rango_id, data in atc_resultados.items():
                    atc_total = data['atc_total']
                    tasa_rango = TASA_POR_NIVEL.get(rango_id, tasa_bau)
                    fila = {"Rango": rango_id, "ATC (ha)": round(atc_total, 2)}
                    if _esc != "Restaurar":
                        fila["Tasa BAU"] = f"{tasa_rango*100:.3f} %"
                    for n in HORIZONTES:
                        if _esc == "Conservar":
                            v = adicionalidad_conservar(atc_total, n, tasa_rango, F_CONSERVAR)
                        elif _esc == "Restaurar":
                            v = adicionalidad_restaurar(atc_total, n, K_RESTAURAR, F_RESTAURAR)
                        else:
                            v = (adicionalidad_conservar(atc_total * 0.5, n, tasa_rango, F_CONSERVAR)
                                 + adicionalidad_restaurar(atc_total * 0.5, n, K_RESTAURAR, F_RESTAURAR))
                        fila[f"{n} años (ha)"] = round(v, 4)
                    _filas_e.append(fila)
                st.dataframe(pd.DataFrame(_filas_e), use_container_width=True, hide_index=True)
                st.caption(_desc[_esc])

        # ── 2. Curva por hectárea: una sola gráfica ───────────────────────
        st.markdown("#### Ganancia por hectárea compensada")
        _max_full = min(100, max(40, int(round(-math.log(0.05) / K_RESTAURAR / 5) * 5)))
        _marcas = [3, 5, 10, 15]

        def _render_curva(hasta, sufijo, etiqueta):
            anios = list(range(0, hasta + 1))
            df_wide = pd.DataFrame({
                "Año": anios,
                "Conservar (ha/ha)": [adicionalidad_conservar(1.0, n, tasa_bau, F_CONSERVAR) for n in anios],
                "Restaurar (ha/ha)": [adicionalidad_restaurar(1.0, n, K_RESTAURAR, F_RESTAURAR) for n in anios],
            }).set_index("Año")
            df_long = df_wide.reset_index().melt("Año", var_name="Escenario", value_name="Valor")
            df_m = df_long[df_long["Año"].isin(_marcas)]
            color = alt.Color("Escenario:N", legend=alt.Legend(title=None, orient="top"),
                              scale=alt.Scale(range=["#2D1B4E", "#9B6FE8"]))
            chart = (
                alt.Chart(pd.DataFrame({"Año": _marcas})).mark_rule(strokeDash=[4, 4], color="gray", opacity=0.35).encode(x="Año:Q")
                + alt.Chart(df_long).mark_line(strokeWidth=2.5).encode(
                    x=alt.X("Año:Q", title="Años"),
                    y=alt.Y("Valor:Q", title="ha adicionales / ha compensada"), color=color)
                + alt.Chart(df_m).mark_point(size=60, filled=True).encode(x="Año:Q", y="Valor:Q", color=color)
                + alt.Chart(df_m).mark_text(dy=-10, fontSize=11).encode(
                    x="Año:Q", y="Valor:Q", text=alt.Text("Valor:Q", format=".2f"), color=color)
            ).properties(height=360)
            st.altair_chart(chart, use_container_width=True)

            fig, ax = plt.subplots(figsize=(10, 5.5))
            for serie, c in [("Conservar (ha/ha)", "#2D1B4E"), ("Restaurar (ha/ha)", "#9B6FE8")]:
                ax.plot(df_wide.index, df_wide[serie], label=serie, color=c, linewidth=2)
                for n in _marcas:
                    if n in df_wide.index:
                        val = df_wide.loc[n, serie]
                        ax.plot(n, val, "o", color=c, markersize=5)
                        ax.annotate(f"{val:.2f}", (n, val), textcoords="offset points",
                                    xytext=(0, 8), fontsize=8, ha="center")
            for n in _marcas:
                ax.axvline(n, color="gray", linestyle="--", alpha=0.35)
            ax.set_xlabel("Años")
            ax.set_ylabel("ha adicionales / ha compensada")
            ax.set_title(f"Ganancia de cobertura — {ecosistema_sel} ({etiqueta})")
            ax.legend()
            ax.grid(alpha=0.3)

            d1, d2 = st.columns(2)
            with d1:
                st.download_button(
                    "🖼️ Descargar gráfica (JPG)", data=_fig_a_jpg_bytes(fig),
                    file_name=f"curva_adicionalidad_{sufijo}_{ecosistema_sel}.jpg",
                    mime="image/jpeg", key=f"descarga_curva_jpg_{sufijo}", use_container_width=True,
                )
            with d2:
                st.download_button(
                    "⬇️ Descargar datos (CSV)", data=df_wide.to_csv(index=True).encode("utf-8"),
                    file_name=f"curva_adicionalidad_{sufijo}_{ecosistema_sel}.csv",
                    mime="text/csv", key=f"descarga_curva_csv_{sufijo}", use_container_width=True,
                )

        _t15, _tfull = st.tabs(["15 años", f"Hasta estabilización ({_max_full} años)"])
        with _t15:
            _render_curva(15, "15anios", "15 años")
        with _tfull:
            _render_curva(_max_full, "completa", "hasta estabilización")
        st.caption(
            f"Conservar usa la tasa BAU del municipio ({tasa_bau*100:.3f} %); Restaurar, el ecosistema "
            f"{ecosistema_sel} (k = {K_RESTAURAR}). Líneas punteadas: horizontes de 3, 5, 10 y 15 años."
        )

        with st.expander("Comparación por hectárea y datos a mayor resolución"):
            st.dataframe(pd.DataFrame([{
                "Horizonte":         f"{n} años",
                "Conservar (ha/ha)": round(adicionalidad_conservar(1.0, n, tasa_bau, F_CONSERVAR), 4),
                "Restaurar (ha/ha)": round(adicionalidad_restaurar(1.0, n, K_RESTAURAR, F_RESTAURAR), 4),
                "Restaurar / Conservar": (
                    round(adicionalidad_restaurar(1.0, n, K_RESTAURAR, F_RESTAURAR)
                          / adicionalidad_conservar(1.0, n, tasa_bau, F_CONSERVAR), 1)
                    if adicionalidad_conservar(1.0, n, tasa_bau, F_CONSERVAR) > 0 else None),
            } for n in HORIZONTES]), use_container_width=True, hide_index=True)

            st.caption("Curva de 15 años a mayor resolución (CSV):")
            _r1, _r2 = st.columns(2)
            for _col_r, (_nombre_r, _paso) in zip((_r1, _r2), (("bimestral", 2 / 12), ("mensual", 1 / 12))):
                _t = [round((i + 1) * _paso, 4) for i in range(int(round(15 / _paso)))]
                _df_fino = pd.DataFrame({
                    "Año": _t,
                    "Conservar (ha/ha)": [round(adicionalidad_conservar(1.0, n, tasa_bau, F_CONSERVAR), 4) for n in _t],
                    "Restaurar (ha/ha)": [round(adicionalidad_restaurar(1.0, n, K_RESTAURAR, F_RESTAURAR), 4) for n in _t],
                })
                with _col_r:
                    st.download_button(
                        f"⬇️ CSV {_nombre_r}", data=_df_fino.to_csv(index=False).encode("utf-8"),
                        file_name=f"curva_adicionalidad_{_nombre_r}_{ecosistema_sel}.csv",
                        mime="text/csv", key=f"descarga_curva_{_nombre_r}", use_container_width=True,
                    )

        st.info(
            "**¿Qué horizonte usar?** Compra, usufructo predial (≥ 30 años) o acuerdo de "
            "conservación a 15 años → columna de 15 años. Acuerdos de 3 a 5 años → la columna "
            "correspondiente. Restaurar da más hectáreas adicionales; conservar protege "
            "bosque existente con menor riesgo de falla."
        )

    with st.expander("📖 Metodología y fuentes"):
        st.markdown(f"""
**Conservar — fórmula exponencial acumulada**
```
ha_adicional(n) = ha × [1 - (1 - tasa_BAU)ⁿ] × 0.85
```
- Tasa BAU: **Hansen et al. (2013)** [DOI:10.1126/science.1244693](https://doi.org/10.1126/science.1244693)
- Factor 0.85: **Andam et al. (2008)** [DOI:10.1073/pnas.0800437105](https://doi.org/10.1073/pnas.0800437105) · **Pfaff et al. (2014)** [DOI:10.1016/j.worlddev.2013.01.011](https://doi.org/10.1016/j.worlddev.2013.01.011)

**Restaurar — curva Chapman-Richards, recuperación de cobertura (no biomasa)**
```
ha_adicional(n) = ha × [1 - e^(-k×n)] × 0.75
```
- La variable modelada es **extensión de cobertura vegetal recuperada** — el criterio que exige el Manual 2026 (Cap. I, num. 5.3 Adicionalidad), no biomasa ni carbono.
- k depende del ecosistema (seleccionable en el sidebar) y corresponde a la categoría "estructura" de **Poorter et al. (2021)** *Science* 374:1370-1376 [DOI:10.1126/science.abh3629](https://doi.org/10.1126/science.abh3629).
- k actual: **{K_RESTAURAR}** ({ECOSISTEMAS_K[ecosistema_sel]['nombre']}, confianza {ECOSISTEMAS_K[ecosistema_sel]['confianza']}). Ver `config/ecosistemas_k.py`.
- Factor 0.75: **Crouzeilles et al. (2017)** [DOI:10.1126/sciadv.1701345](https://doi.org/10.1126/sciadv.1701345) · **González-M. et al. (2018)** IAvH BST Colombia
        """)


# ════════════════════════════════════════════════════════════════════════
# TAB 5 — EXPORTAR
# ════════════════════════════════════════════════════════════════════════
with tab5:
    _section("Descarga de Resultados", "📥")

    from core.exportar_excel import build_excel as _build_excel_informe, RANGOS_DESCRIPCION

    def _veda_texto(veda):
        """Texto corto de veda para el Excel (mismo criterio que la tabla en pantalla)."""
        if veda.get("_modo") == "car_unica":
            return {
                "sin_veda": "Sin veda",
                "nacional": "Veda nacional",
                "regional": f"Veda regional ({veda.get('_car', '')})",
                "nacional+regional": f"Veda nacional + regional ({veda.get('_car', '')})",
            }.get(veda.get("nivel"), str(veda.get("nivel", "")))
        partes = []
        if veda.get("en_veda_nacional"):
            partes.append("Veda nacional")
        if veda.get("regionales"):
            partes.append(f"Veda regional en {len(veda['regionales'])} CAR")
        return " + ".join(partes) if partes else "Sin veda"

    def _datos_excel():
        # Coberturas: área de impacto (de ATC) + criterios (de FCAFU)
        detalles = next(iter(atc_resultados.values())).get("detalles", [])
        areas = {d["cobertura"]: d.get("area_impacto_ha", 0) for d in detalles}
        coberturas = []
        for cob, d in fcafu_por_cobertura.items():
            coberturas.append({
                "cobertura": cob, "area_ha": round(areas.get(cob, 0), 4),
                "N": d.get("N", 0), "S": d.get("S", 0),
                "A": d.get("A", 0), "B": d.get("B", 0), "C": d.get("C", 0),
                "fcafu_aprobado": d.get("FCAFU_aprobado"),
                "n_amenazadas": len({sp.get("nombre_cientifico") for sp in d.get("amenazadas", [])}),
                "n_veda": len({v["nombre_cientifico"] for v in todas_vedas if v["cobertura"] == cob}),
            })

        rangos = [{
            "rango": rid, "factor": data["factor_adicional"],
            "descripcion": RANGOS_DESCRIPCION.get(i, rid),
            "tasa_bau": TASA_POR_NIVEL.get(rid, tasa_bau),
        } for i, (rid, data) in enumerate(atc_resultados.items(), start=1)]

        especies_proy = sorted({sp for d in fcafu_por_cobertura.values() for sp in d.get("todas_especies", [])})
        mads_idx, cites_idx, iucn_idx, mads_gen, cites_gen = _cargar_indices_amenaza()
        especies = []
        for sp in especies_proy:
            r = _consultar_amenaza_sp(sp, mads_idx, cites_idx, iucn_idx, car_filtro=car_proyecto,
                                      mads_genero_idx=mads_gen, cites_genero_idx=cites_gen)
            especies.append({"nombre": r["nombre"], "nombre_comun": r["nombre_comun"],
                             "familia": r["familia"], "mads": r["mads"], "cites": r["cites"],
                             "iucn": r["iucn"], "veda": _veda_texto(r["veda"])})

        amenazadas = [{
            "cobertura": cob, "nombre": sp.get("nombre_cientifico", ""),
            "mads": sp.get("categoria_amenaza", "—"), "cites": sp.get("cites_apendice", "—"),
            "iucn": sp.get("cat_uicn", "—"), "v": sp.get("valor_b", 0),
            "n": sp.get("n_individuos", 0), "aporte": sp.get("aporte_b", 0),
        } for cob, d in fcafu_por_cobertura.items() for sp in d.get("amenazadas", [])]

        _nivel = {"nacional": "Veda nacional", "regional": "Veda regional",
                  "nacional+regional": "Veda nacional + regional"}
        vedas = [{"cobertura": v["cobertura"], "nombre": v["nombre_cientifico"], "n": v["n_individuos"],
                  "nivel": _nivel.get(v["nivel"], v["nivel"]), "norma": v.get("norma", ""),
                  "alerta": str(v.get("alerta", "")).replace("⚠️", "").strip()} for v in todas_vedas]
        obligaciones = []
        if any("nacional" in v["nivel"] for v in todas_vedas):
            obligaciones.append(("Obligaciones — veda nacional (Circular MADS 8201-2-808/2019)", [
                "Censo al 100% de individuos fustales de especies vedadas.",
                "Medidas de manejo in situ: rescate y reubicación.",
                "Medidas ex situ: propagación en vivero y siembra en área de compensación.",
                "Shapefile con localización de cada individuo vedado."]))
        if any(v["nivel"] == "regional" for v in todas_vedas):
            obligaciones.append((f"Obligaciones — veda regional {car_proyecto or 'de la CAR competente'}", [
                "Solicitud formal ante GIT Forestal de la CAR.",
                "Concepto técnico favorable.",
                "Justificación de interés público o riesgo.",
                "Medidas de compensación/reposición que determine la CAR."]))

        key_ini = f"iniciativas_{ctx.get('municipio','')}_{ctx.get('szh','')}"
        filas_ini = None
        if key_ini in st.session_state:
            df_ini = iniciativas.deduplicar_iniciativas(st.session_state[key_ini])
            filas_ini = df_ini.fillna("").to_dict("records") if df_ini is not None and len(df_ini) else []

        df_zv = _lista_siembra(excel_file)[0]
        zv_sel = st.session_state.get("zona_vida_sel_key")
        titulo_zv = ZONAS_VIDA[zv_sel] if zv_sel else "todas las zonas de vida"
        filas_zv = [{"zona": r["Zona de vida"], "nombre": r["Nombre científico"], "comun": r["Nombre común"],
                     "familia": r["Familia"], "grupo": r["Grupo sucesional"],
                     "amenaza": r["Amenaza (IUCN/Nacional)"],
                     "origen": r["Origen"]} for _, r in df_zv.iterrows()]

        import math as _m
        return {
            "proyecto": {
                "nombre": nombre_proyecto.strip(),
                "municipio": ctx.get("municipio", "n/d"), "departamento": ctx.get("departamento", "n/d"),
                "car": car_proyecto, "bioma": ctx.get("bioma_principal", "n/d"),
                "zh": ctx.get("zh", "n/d"), "szh": ctx.get("szh", "n/d"),
                "ecosistema": ECOSISTEMAS_K[ecosistema_sel]["nombre"],
                "area_impacto_ha": round(area_impacto_ha, 4),
            },
            "coberturas": coberturas, "rangos": rangos,
            "tasas": {"municipio": tasa_bau, "szh": tasa_bau_szh, "zh": tasa_bau_zh},
            "params": {
                "f_conservar": F_CONSERVAR, "f_restaurar": F_RESTAURAR, "k": K_RESTAURAR,
                "horizontes": HORIZONTES, "horizonte_tabla": 5,
                "max_anios": min(100, max(40, int(round(-_m.log(0.05) / K_RESTAURAR / 5) * 5))),
            },
            "especies": especies, "amenazadas": amenazadas,
            "vedas": vedas, "obligaciones": obligaciones,
            "iniciativas": filas_ini,
            "especies_zona_vida": (titulo_zv, filas_zv),
            "alertas": alertas_plan,
            "fuentes": [
                "Origen de las especies: World Checklist of Vascular Plants (WCVP), Royal Botanic Gardens, Kew. https://powo.science.kew.org",
                "Manual de compensaciones del componente biótico 2026 — Resolución 0305 de 2026, MADS.",
                "Categorías de amenaza nacionales: Resolución 0126 de 2024, MADS. CITES: Apéndices vigentes. IUCN: Lista Roja global.",
                "Tasa de pérdida de cobertura (TPACB): Hansen et al. (2013) Science 342:850-853, Global Forest Change v1.13 (2001–2025), dosel > 30 %. https://doi.org/10.1126/science.1244693",
                "Efectividad de conservación (0,85): Andam et al. (2008) PNAS https://doi.org/10.1073/pnas.0800437105; Pfaff et al. (2014) World Development https://doi.org/10.1016/j.worlddev.2013.01.011",
                "Recuperación de cobertura (k por ecosistema): Poorter et al. (2021) Science 374:1370-1376. https://doi.org/10.1126/science.abh3629",
                "Efectividad de restauración (0,75): Crouzeilles et al. (2017) Science Advances https://doi.org/10.1126/sciadv.1701345; González-M. et al. (2018) IAvH.",
                "Vedas: Res. 0316/1974, 0213/1977 y 0801/1977 INDERENA; Ley 61/1985; Circular MADS 8201-2-808/2019; normas regionales de cada CAR (config/vedas.py).",
            ],
        }

    if atc_resultados and fcafu_por_cobertura:
        nombre_mun = _slug_proyecto or ctx.get("municipio", "proyecto").replace(" ", "_")
        _key_ini = f"iniciativas_{ctx.get('municipio','')}_{ctx.get('szh','')}"
        if _key_ini not in st.session_state:
            st.warning("No se pudieron obtener las iniciativas de conservación desde GEE, así que el Excel "
                       "saldrá sin ellas. Usa «Reintentar consulta» en la sección Contexto y vuelve a descargar.")
        _excel_plan = _build_excel_informe(_datos_excel())
        _salidas_aee, _trabajo_aee = aee_ui.zip_listo("aee", _atc_por_rango)
        if _salidas_aee:
            from core.aee_salidas import agregar_al_zip
            st.download_button(
                label="📦 Descargar todo (ZIP): plan, AEE, fauna, KMZ y mapas",
                data=agregar_al_zip(_salidas_aee["zip"], {f"plan_compensacion_{nombre_mun}.xlsx": _excel_plan}),
                file_name=f"compensacion_{nombre_mun}.zip", mime="application/zip", type="primary",
            )
            st.caption("Un solo ZIP con el Excel del plan, el Excel y el Word del AEE y la fauna, el KMZ con todo "
                       "(municipio, subzona, AEE por rango, coberturas y registros GBIF), los mapas y los CSV.")
        elif _trabajo_aee and _trabajo_aee["estado"] == "corriendo":
            st.info(f"⏳ El AEE y la fauna se están calculando ({_trabajo_aee['avance']:.0%}). Cuando terminen, "
                    "aquí aparecerá el ZIP con todo; mientras tanto puedes bajar el Excel del plan.")
        st.download_button(
            label="⬇️ Descargar Excel del plan de compensación",
            data=_excel_plan,
            file_name=f"plan_compensacion_{nombre_mun}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        st.caption(
            "Un solo libro con las tablas del formato de informe: información del proyecto (T3), "
            "coberturas (T4), FCAFU (T10), rangos y ATC (T9, T11), TPACB (T17), alertas (T18), iniciativas (T19), "
            "adicionalidad (T20 y horizontes), curvas con gráficos, especies y amenaza, vedas, "
            "especies para compensación (T14) y fuentes. Los cálculos van como fórmulas de Excel."
        )
    else:
        st.warning("⚠️ No hay resultados aún. Carga el KMZ y el inventario.")

    _section("Mapas y Análisis Espacial", "🗺️")
    st.info(
        "Los mapas y el KMZ del AEE por rango (municipio, subzona y zona hidrográfica cortados con el bioma), "
        "con coberturas y registros de fauna, están en la sección **AEE y fauna** (más arriba) y dentro del ZIP."
    )

    _section("Referencias", "📚")
    c_ref1, c_ref2 = st.columns(2)
    with c_ref1:
        st.markdown("**🌳 CONSERVAR — Factor efectividad: 0.85**")
        st.markdown("- Andam et al. (2008) PNAS — [10.1073/pnas.0800437105](https://doi.org/10.1073/pnas.0800437105)")
        st.markdown("- Pfaff et al. (2014) World Dev — [10.1016/j.worlddev.2013.01.011](https://doi.org/10.1016/j.worlddev.2013.01.011)")
    with c_ref2:
        st.markdown(f"**🌱 RESTAURAR — Factor efectividad: 0.75 · k = {K_RESTAURAR} ({ecosistema_sel})**")
        st.markdown("- Poorter et al. (2021) Science — [10.1126/science.abh3629](https://doi.org/10.1126/science.abh3629)")
        st.markdown("- Crouzeilles et al. (2017) Sci Adv — [10.1126/sciadv.1701345](https://doi.org/10.1126/sciadv.1701345)")
        st.markdown("- González-M. et al. (2018) IAvH BST Colombia")
    st.caption(
        "**Tasa BAU:** Hansen et al. (2013) Science 342:850-853, Global Forest Change v1.13 (2001–2025) — "
        "[10.1126/science.1244693](https://doi.org/10.1126/science.1244693)"
    )


# ════════════════════════════════════════════════════════════════════════
# TAB 6 — CONSULTA DE ESTADO DE AMENAZA Y VEDAS (nacional + 31 CAR)
# ════════════════════════════════════════════════════════════════════════
with tab6:
    _render_tab_consulta_vedas(key_suffix="_tab6", todas_vedas=todas_vedas, car_proyecto=car_proyecto,
                               partes=("inventario",))


# ════════════════════════════════════════════════════════════════════════
# TAB 7 — ESPECIES RECOMENDADAS POR ZONA DE VIDA
# ════════════════════════════════════════════════════════════════════════
with tab8:
    alertas_ui.render(alertas_plan, alertas_error)

with tab7:
    _render_tab_especies_zv(zv_auto=_zv_auto, zv_motivo=_zv_motivo, inventario_barra=excel_file)
