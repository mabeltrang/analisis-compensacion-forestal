"""
Aspecto de herramienta de la plataforma Unergy (como «GeoGIS tools › Forest maps»):
migas de pan, título, descripción, tarjeta con campos, zonas de carga punteadas
y botón negro. Va después del CSS de la app, así que lo sobrescribe.
"""
import html

# Tokens (zinc de la plataforma)
TEXTO = "#09090B"
TENUE = "#71717A"
BORDE = "#E4E4E7"
FONDO_SUAVE = "#FAFAFA"
NEGRO = "#18181B"
ACENTO = "#7B4CC9"
RADIO = "8px"
RADIO_TARJETA = "16px"

# Texto de cada zona de carga, por la key del file_uploader
ZONAS_CARGA = {
    "f_kmz": "Elige o suelta un archivo (.kmz, .kml)",
    "f_inventario": "Elige o suelta un archivo (.xlsx, .xls)",
    "f_logo": "Elige o suelta el logo (.png, .jpg) · vacío = Unergy",
    "lista_especies_herr": "Elige o suelta el listado (.xlsx, .csv, .txt)",
}

_zonas = "\n".join(
    f'  .st-key-{k} [data-testid="stFileUploaderDropzone"] button::after {{ content: "{t}"; }}'
    for k, t in ZONAS_CARGA.items()
)

CSS = f"""
<style>
  @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
  html, body, .stApp, .stApp p, .stApp li, .stApp label, .stApp input, .stApp button, .stApp textarea,
  .stApp h1, .stApp h2, .stApp h3, .stApp h4 {{
    font-family: 'Inter', system-ui, -apple-system, 'Segoe UI', sans-serif !important;
  }}
  .stApp {{ background: #FFFFFF; color: {TEXTO}; }}
  .block-container {{ max-width: 1180px; padding-top: 1.6rem; }}
  [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"],
  [data-testid="stSidebarNav"], [data-testid="stAppDeployButton"] {{ display: none !important; }}
  header[data-testid="stHeader"] {{ background: transparent; }}

  /* ── Encabezado de herramienta ── */
  .u-migas, .u-volver, .u-titulo, .u-desc, .u-nota, .u-intro, .u-proyecto, .u-indice a {{
    font-family: 'Inter', system-ui, -apple-system, 'Segoe UI', sans-serif;
  }}
  .u-migas {{ display: flex; align-items: center; gap: 14px; font-size: 14px; color: {TENUE}; margin-bottom: 26px; }}
  .u-migas b {{ color: {TEXTO}; font-weight: 600; }}
  .u-migas .flecha {{ color: {TEXTO}; font-size: 16px; }}
  .u-volver {{ font-size: 14px; color: {TENUE}; margin-bottom: 12px; }}
  .u-titulo {{ font-size: 24px; font-weight: 700; color: {TEXTO}; margin: 0 0 10px 0; letter-spacing: -0.01em; }}
  .u-desc {{ font-size: 14px; color: {TENUE}; margin: 0 0 8px 0; }}
  .u-nota {{ font-size: 12px; color: {TENUE}; margin: 0 0 22px 0; }}

  /* ── Tarjeta del formulario ── */
  [data-testid="stForm"] {{
    max-width: 850px; border: 1px solid {BORDE} !important; border-radius: {RADIO_TARJETA} !important;
    padding: 24px !important; background: #FFFFFF;
  }}
  .stApp label p, [data-testid="stWidgetLabel"] p {{ font-size: 14px !important; font-weight: 500 !important; color: {TEXTO} !important; }}
  [data-testid="stTextInputRootElement"], [data-testid="stNumberInputContainer"],
  [data-baseweb="select"] > div {{ background: #FFFFFF !important; border: 1px solid {BORDE} !important; }}
  [data-baseweb="input"], [data-baseweb="select"] > div, [data-baseweb="base-input"] {{
    border-radius: {RADIO} !important; border-color: {BORDE} !important; background: #FFFFFF !important;
  }}
  [data-testid="stForm"] [data-testid="stCaptionContainer"] p {{ font-size: 12px !important; color: {TENUE} !important; margin-top: -6px; }}

  [data-baseweb="tag"] {{ background: #F4F4F5 !important; border-radius: 6px !important; }}
  [data-baseweb="tag"] span, [data-baseweb="tag"] svg {{ color: {TEXTO} !important; fill: {TEXTO} !important; }}

  /* ── Zonas de carga punteadas ── */
  [data-testid="stFileUploaderDropzone"] {{
    border: 1px dashed {BORDE} !important; border-radius: {RADIO} !important; background: {FONDO_SUAVE} !important;
    padding: 14px !important; justify-content: center !important; min-height: 54px;
  }}
  [data-testid="stFileUploaderDropzoneInstructions"] {{ display: none !important; }}
  [data-testid="stFileUploaderDropzone"] button {{
    width: 100%; border: none !important; background: transparent !important; box-shadow: none !important;
    font-size: 0 !important; color: {TEXTO} !important;
  }}
  [data-testid="stFileUploaderDropzone"] button > * {{ display: none !important; }}
  [data-testid="stFileUploaderDropzone"] button::before {{ content: "⤒"; font-size: 17px; margin-right: 10px; }}
  [data-testid="stFileUploaderDropzone"] button::after {{
    content: "Elige o suelta un archivo"; font-size: 14px; font-weight: 600; color: {TEXTO};
  }}
{_zonas}

  /* ── Botones: primario negro, secundarios con borde ── */
  [data-testid="stBaseButton-primaryFormSubmit"], [data-testid="stBaseButton-primary"],
  .stDownloadButton > button[kind="primary"] {{
    background: {NEGRO} !important; color: #FFFFFF !important; border: 1px solid {NEGRO} !important;
    border-radius: {RADIO} !important; font-weight: 500 !important; padding: 6px 16px !important;
  }}
  [data-testid="stBaseButton-primaryFormSubmit"]:hover, [data-testid="stBaseButton-primary"]:hover {{ background: #27272A !important; }}
  [data-testid="stBaseButton-primaryFormSubmit"] p, [data-testid="stBaseButton-primary"] p {{ color: #FFFFFF !important; }}
  .stDownloadButton > button, [data-testid="stBaseButton-secondary"] {{
    background: #FFFFFF !important; color: {TEXTO} !important; border: 1px solid {BORDE} !important;
    border-radius: {RADIO} !important; font-weight: 500 !important; padding: 6px 16px !important;
  }}
  .stDownloadButton > button p, [data-testid="stBaseButton-secondary"] p {{ color: {TEXTO} !important; }}
  .stDownloadButton > button[kind="primary"] p {{ color: #FFFFFF !important; }}

  /* ── Resultados: misma línea sobria ── */
  .u-proyecto {{ font-size: 20px; font-weight: 700; color: {TEXTO}; margin: 30px 0 10px 0; }}
  .u-indice {{
    position: sticky; top: 3rem; z-index: 50; display: flex; flex-wrap: wrap; gap: 6px;
    padding: 8px 0 10px 0; background: #FFFFFF; border-bottom: 1px solid {BORDE}; margin-bottom: 6px;
  }}
  .u-indice a {{
    font-size: 13px; font-weight: 500; color: {TEXTO} !important; text-decoration: none !important;
    border: 1px solid {BORDE}; border-radius: 999px; padding: 4px 12px; background: #FFFFFF;
  }}
  .u-indice a:hover {{ background: {FONDO_SUAVE}; border-color: #D4D4D8; }}
  .ancla {{ scroll-margin-top: 7rem; }}
  .section-header {{
    background: transparent !important; border: none !important; border-bottom: 1px solid {BORDE} !important;
    border-radius: 0 !important; padding: 0 0 8px 0 !important; margin: 34px 0 14px 0 !important;
  }}
  .section-header h3 {{ color: {TEXTO} !important; font-size: 18px !important; font-weight: 700 !important; }}
  .metric-card {{ background: #FFFFFF !important; border: 1px solid {BORDE} !important; border-radius: 12px !important; box-shadow: none !important; }}
  .metric-card .label {{ color: {TENUE} !important; }}
  .metric-card .value {{ color: {TEXTO} !important; }}
  [data-testid="stExpander"] {{ border: 1px solid {BORDE} !important; border-radius: {RADIO} !important; background: #FFFFFF !important; }}
  [data-testid="stExpander"] summary {{ background: #FFFFFF !important; color: {TEXTO} !important; font-weight: 500 !important; }}
  [data-testid="stExpander"] summary:hover {{ background: {FONDO_SUAVE} !important; }}
  [data-testid="stDataFrame"] {{ border: 1px solid {BORDE} !important; border-radius: {RADIO} !important; }}
  [data-testid="stAlert"] {{ border-left: none !important; border-radius: {RADIO} !important; }}
  .stTabs [data-baseweb="tab-list"] {{ background: #F4F4F5 !important; border: none !important; border-radius: {RADIO} !important; }}
  .stTabs [data-baseweb="tab"] {{ color: {TENUE} !important; font-weight: 500 !important; }}
  .stTabs [aria-selected="true"] {{ background: #FFFFFF !important; box-shadow: 0 1px 2px rgba(0,0,0,.08); }}
  .stTabs [aria-selected="true"] p, .stTabs [aria-selected="true"] span,
  .stTabs [aria-selected="true"] div {{ color: {TEXTO} !important; }}
  [data-testid="stMetric"] [data-testid="stMetricValue"] {{ color: {TEXTO} !important; font-weight: 700 !important; }}
  .u-intro {{ max-width: 850px; margin-top: 18px; font-size: 13px; color: {TENUE}; line-height: 1.7; }}
  .u-intro b {{ color: {TEXTO}; font-weight: 600; }}
</style>
"""


# Pestaña de resultados: conserva el diseño morado de la app (CSS en app.py); solo se ocultan la barra
# lateral y el botón de despliegue.
CSS_RESULTADOS = """
<style>
  [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"],
  [data-testid="stSidebarNav"], [data-testid="stAppDeployButton"] { display: none !important; }
</style>
"""


def encabezado(seccion, herramienta, volver, titulo, descripcion, nota=""):
    e = html.escape
    return (
        f'<div class="u-migas"><span class="flecha">←</span><span>{e(seccion)}</span><span>›</span>'
        f'<b>{e(herramienta)}</b></div>'
        f'<div class="u-volver">← {e(volver)}</div>'
        f'<div class="u-titulo">{e(titulo)}</div>'
        f'<div class="u-desc">{e(descripcion)}</div>'
        + (f'<div class="u-nota">{e(nota)}</div>' if nota else "")
    )


def que_calcula():
    return (
        '<div class="u-intro">Con el KMZ y el inventario calcula, en una sola corrida: '
        '<b>contexto</b> (municipio, CAR, bioma, subzona), <b>FCAFU</b> por cobertura, <b>ATC</b> por rango, '
        '<b>AEE</b> por rango con sus coberturas (IDEAM 1:100.000 frente a ESA 10 m), la <b>pérdida de bosque</b> '
        '(Hansen) y el cambio de coberturas (Esri 10 m), la <b>fauna</b> de GBIF con su probabilidad en la '
        'cobertura a compensar, <b>adicionalidad</b>, <b>alertas</b>, <b>amenaza y vedas</b> y <b>especies para '
        'siembra</b>. Los resultados se abren en una pestaña nueva, con un ZIP con el Excel (y texto sugerido), '
        'el Word, el KMZ y las planchas en JPG con el formato oficial.</div>'
    )


def indice(nombre_proyecto, secciones):
    enlaces = "".join(f'<a href="#{i}">{html.escape(t)}</a>' for i, t in secciones)
    return (f'<div class="u-proyecto">{html.escape(nombre_proyecto or "Proyecto")}</div>'
            f'<nav class="u-indice">{enlaces}</nav>')
