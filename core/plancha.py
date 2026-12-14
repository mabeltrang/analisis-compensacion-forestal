# -*- coding: utf-8 -*-
"""
Plancha cartográfica con el formato de los mapas oficiales de Unergy:
mapa principal sobre imagen satelital, título del proyecto, logo, datos del
mapa y del técnico forestal (con tarjeta profesional), convenciones,
localización (Colombia, departamento, municipio), sistema de referencia y
escala gráfica y numérica. Tamaño carta horizontal.

Uso (lo hace core.aee_salidas):
    fig, ax = nueva(info, ubic)     # info = datos del formulario
    ... se dibuja en ax en EPSG:4326 ...
    leyenda(fig, handles)
    decorar(fig, ax, bounds, titulo, subtitulo, fuentes)
    jpg = guardar(fig)
"""
import datetime as dt
import functools
import io
import math
import textwrap

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

ANCHO_IN, ALTO_IN = 11.0, 8.5          # carta horizontal
MAPA = (0.030, 0.318, 0.567, 0.645)     # [x, y, ancho, alto] en fracción de la hoja
COLUMNA_X, COLUMNA_W = 0.612, 0.376
MORADO_LOGO = "#9B51E0"
CRS_TEXTO = (
    "Sistema de referencia: MAGNA-SIRGAS (EPSG:4686), coordenadas geográficas\n"
    "Áreas calculadas en MAGNA-SIRGAS / Origen Nacional (EPSG:9377)\n"
    "Proyección: Transversa de Mercator · Datum: MAGNA\n"
    "Falso Este: 5.000.000 · Falso Norte: 2.000.000\n"
    "Meridiano central: -73,0 · Factor de escala: 0,9992 · Latitud de origen: 4,0"
)


def _miles(x):
    return f"{x:,.0f}".replace(",", ".")


@functools.lru_cache(maxsize=1)
def _division():
    """(departamentos, municipios) simplificados, en EPSG:4326."""
    from core.contexto import _cargar_municipios
    mun = _cargar_municipios().to_crs(4326)[["municipio", "departamento", "geometry"]].copy()
    mun["geometry"] = mun.geometry.simplify(0.002)
    dep = mun.dissolve(by="departamento", as_index=False)
    dep["geometry"] = dep.geometry.simplify(0.01)
    return dep, mun


def _caja(fig, rect, titulo=None):
    a = fig.add_axes(rect)
    a.set_xticks([])
    a.set_yticks([])
    for sp in a.spines.values():
        sp.set_linewidth(0.8)
    if titulo:
        a.text(0.5, 0.94, titulo, ha="center", va="top", fontsize=9.5, fontweight="bold", transform=a.transAxes)
    return a


def nueva(info, ubic):
    """Hoja con todas las cajas; devuelve (fig, eje del mapa)."""
    fig = plt.figure(figsize=(ANCHO_IN, ALTO_IN))
    ax = fig.add_axes(MAPA)
    x, w = COLUMNA_X, COLUMNA_W
    cajas = {
        "titulo": _caja(fig, [x, 0.938, w, 0.050]),
        "logo": _caja(fig, [x, 0.810, w, 0.118]),
        "info": _caja(fig, [x, 0.648, w, 0.152]),
        "convenciones": _caja(fig, [x, 0.250, w, 0.388], "CONVENCIONES"),
        "crs": _caja(fig, [x, 0.098, w, 0.142]),
        "escala": _caja(fig, [x, 0.012, w, 0.076]),
    }
    proyecto = (info.get("proyecto") or "").upper()
    cajas["titulo"].text(0.5, 0.5, textwrap.shorten(f"PROYECTO {proyecto}", 58), ha="center", va="center",
                         fontsize=10.5, fontweight="bold")
    _logo(cajas["logo"], info.get("logo"))
    fig._plancha = {"info": info, "ubic": ubic, "cajas": cajas, "ax": ax}
    _localizacion(fig, ubic)
    return fig, ax


def es_plancha(fig):
    return hasattr(fig, "_plancha")


def _logo(a, logo):
    """Logo subido (PNG/JPG) centrado sin deformar; si no hay, el nombre de Unergy."""
    if logo:
        try:
            from PIL import Image
            img = Image.open(io.BytesIO(logo)).convert("RGBA")
            pos = a.get_position()
            caja = (pos.width * ANCHO_IN) / (pos.height * ALTO_IN)       # ancho/alto de la caja
            r = img.width / img.height
            w, h = (0.86, 0.86 * caja / r) if r / caja > 0.86 / 0.80 else (0.80 * r / caja, 0.80)
            a.imshow(img, extent=(0.5 - w / 2, 0.5 + w / 2, 0.5 - h / 2, 0.5 + h / 2), aspect="auto")
            a.set_xlim(0, 1)
            a.set_ylim(0, 1)
            return
        except Exception:
            pass
    a.text(0.5, 0.48, "unergy", ha="center", va="center", fontsize=40, fontweight="bold", color=MORADO_LOGO)


def _localizacion(fig, ubic):
    x0, w = MAPA[0], MAPA[2]
    _caja(fig, [x0, 0.248, w, 0.036]).text(0.5, 0.45, "LOCALIZACIÓN", ha="center", va="center",
                                         fontsize=10, fontweight="bold")
    try:
        dep, mun = _division()
    except Exception:
        return
    depto, muni = ubic.get("departamento", ""), ubic.get("municipio", "")
    ancho = (w - 0.02) / 3
    paneles = []
    for i in range(3):
        px = x0 + i * (ancho + 0.01)
        a = _caja(fig, [px, 0.058, ancho, 0.180])
        etiqueta = _caja(fig, [px, 0.012, ancho, 0.038])
        paneles.append((a, etiqueta))
    sel_d = dep[dep["departamento"] == depto]
    sel_m = mun[(mun["municipio"] == muni) & (mun["departamento"] == depto)]
    # Colombia
    a, e = paneles[0]
    dep.plot(ax=a, color="#29B6F6", edgecolor="#0277BD", lw=0.15)
    if not sel_d.empty:
        sel_d.plot(ax=a, color="#E53935", lw=0)
    _encuadrar(a, (-79.3, -4.4, -66.6, 12.7), 0.06)
    e.text(0.04, 0.45, "COLOMBIA", va="center", fontsize=8.5, fontweight="bold")
    # Departamento
    a, e = paneles[1]
    if not sel_d.empty:
        mun[mun["departamento"] == depto].plot(ax=a, color="#FF5722", edgecolor="#BF360C", lw=0.2)
        if not sel_m.empty:
            sel_m.plot(ax=a, color="#FFC107", edgecolor="#BF360C", lw=0.2)
        _encuadrar(a, sel_d.total_bounds)
    e.text(0.04, 0.45, depto.upper()[:28], va="center", fontsize=8.5, fontweight="bold")
    # Municipio
    a, e = paneles[2]
    if not sel_m.empty:
        sel_m.plot(ax=a, color="#FFC107", lw=0)
        _encuadrar(a, sel_m.total_bounds)
    fig._plancha["punto_municipio"] = a
    e.text(0.04, 0.45, muni.upper()[:28], va="center", fontsize=8.5, fontweight="bold")
    for a, _ in paneles:
        a.set_xticks([])
        a.set_yticks([])
        a.set_xlabel("")
        a.set_ylabel("")


def _encuadrar(a, b, margen=0.08):
    """Límites que llenan el recuadro con la proporción correcta (sin deformar ni dejar avisos)."""
    x0, y0, x1, y1 = b
    m = max(x1 - x0, y1 - y0) * margen
    x0, y0, x1, y1 = x0 - m, y0 - m, x1 + m, y1 + m
    asp = 1 / math.cos(math.radians((y0 + y1) / 2))
    # Tamaño original del recuadro: geopandas ya pudo encogerlo al fijar el aspecto al dibujar.
    pos = a.get_position(original=True)
    caja = (pos.width * ANCHO_IN) / (pos.height * ALTO_IN)
    dx, dy = x1 - x0, (y1 - y0) * asp
    if dx / dy < caja:
        extra = (dy * caja - dx) / 2
        x0, x1 = x0 - extra, x1 + extra
    else:
        extra = (dx / caja - dy) / 2 / asp
        y0, y1 = y0 - extra, y1 + extra
    a.set_xlim(x0, x1)
    a.set_ylim(y0, y1)
    a.set_aspect(asp, adjustable="box")
    a.set_xlabel("")
    a.set_ylabel("")
    return (x0, x1), (y0, y1)


def leyenda(fig, handles):
    conv = fig._plancha["cajas"]["convenciones"]
    n = len(handles)
    ancho, letra, ncol = (46, 7.2, 1) if n <= 11 else (30, 6.2, 2)
    for h in handles:
        h.set_label(textwrap.fill(h.get_label(), ancho))
    conv.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.03, 0.87), frameon=False,
                fontsize=letra, ncol=ncol, handlelength=2.2, labelspacing=0.75, borderaxespad=0)


def _paso_barra(escala):
    """Largo redondo (m) de la barra gráfica: unos 4,5 cm en la hoja."""
    objetivo = escala * 0.045
    for p in (10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000, 25000, 50000,
              100000):
        if p >= objetivo:
            return p
    return 100000


def decorar(fig, ax, bounds, titulo, subtitulo="", fuentes="", fondo=True):
    p = fig._plancha
    info, ubic, cajas = p["info"], p["ubic"], p["cajas"]
    lims = _encuadrar(ax, bounds, 0.04)
    lat = sum(lims[1]) / 2
    if fondo:
        try:
            import contextily as cx
            cx.add_basemap(ax, crs="EPSG:4326", source=cx.providers.Esri.WorldImagery, attribution_size=5,
                           zorder=0)
        except Exception:
            ax.set_facecolor("#f4f4f4")
    ax.set_xlim(*lims[0])
    ax.set_ylim(*lims[1])
    ax.tick_params(labelsize=6, top=True, right=True, labeltop=True, labelright=True, length=2)
    for t in ax.get_yticklabels():
        t.set_rotation(90)
        t.set_va("center")
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.3f}"))
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.3f}"))
    ax.annotate("N", xy=(0.955, 0.965), xytext=(0.955, 0.885), xycoords="axes fraction", ha="center",
                fontsize=11, fontweight="bold", bbox=dict(fc="white", ec="black", lw=0.5, pad=1.5),
                arrowprops=dict(arrowstyle="-|>", color="black", lw=1.2))

    # Punto del proyecto en el recuadro del municipio
    pm = p.get("punto_municipio")
    if pm is not None and ubic.get("centro"):
        pm.plot(*ubic["centro"], "o", color="#C2185B", ms=5, mec="white", mew=0.6, zorder=5)

    # Datos del mapa y del técnico
    fecha = info.get("fecha") or dt.date.today()
    lineas = [(textwrap.fill(titulo, 60), True)]
    if subtitulo:
        lineas.append((textwrap.fill(subtitulo, 70), False))
    lineas += [
        (f"Proyecto {info.get('proyecto', '')}", False),
        (f"Municipio de {ubic.get('municipio', '')} ({ubic.get('departamento', '')}) · {fecha:%Y-%m-%d}", False),
        ("Elaborado por:", True),
        (f"{info.get('tecnico', '')}" + (f", T.P. {info['tarjeta']}" if info.get("tarjeta") else ""), False),
    ]
    a = cajas["info"]
    y = 0.90
    for texto, negrita in lineas:
        a.text(0.04, y, texto, va="top", fontsize=7.4, fontweight="bold" if negrita else "normal",
               transform=a.transAxes)
        y -= 0.115 * (texto.count("\n") + 1) + 0.02

    # Sistema de referencia y fuentes
    crs = CRS_TEXTO + (f"\nFuentes: {textwrap.fill(fuentes, 80)}" if fuentes else "") + \
        ("\nImagen de fondo: Esri World Imagery" if fondo else "")
    cajas["crs"].text(0.04, 0.92, crs, va="top", fontsize=6.3, linespacing=1.35, transform=cajas["crs"].transAxes)

    # Escala numérica y gráfica (para imprimir en carta horizontal)
    (x0, x1), _ = lims
    ancho_terreno = (x1 - x0) * 111_320 * math.cos(math.radians(lat))
    ancho_papel = ANCHO_IN * MAPA[2] * 0.0254
    escala = ancho_terreno / ancho_papel
    e = cajas["escala"]
    e.text(0.04, 0.80, f"ESCALA 1:{_miles(escala)}", va="top", fontsize=10, transform=e.transAxes)
    e.text(0.96, 0.80, "Carta horizontal", va="top", ha="right", fontsize=6, color="#555",
           transform=e.transAxes)
    paso = _paso_barra(escala)
    largo_papel = paso / escala                                       # m de papel
    frac = largo_papel / (ANCHO_IN * COLUMNA_W * 0.0254)                # fracción de la caja
    unidad, div = ("km", 1000) if paso >= 1000 else ("m", 1)
    for i in range(4):
        e.add_patch(Rectangle((0.04 + frac / 4 * i, 0.14), frac / 4, 0.16, transform=e.transAxes,
                              facecolor="black" if i % 2 == 0 else "white", edgecolor="black", lw=0.6))
    for i in (0, 2, 4):
        v = paso / 4 * i / div
        e.text(0.04 + frac / 4 * i, 0.35, f"{v:g}".replace(".", ","), ha="center", fontsize=5.5,
               transform=e.transAxes)
    e.text(0.04 + frac + 0.02, 0.15, "Kilómetros" if unidad == "km" else "Metros", fontsize=8,
           transform=e.transAxes)
    p["escala"] = escala


def guardar(fig, dpi=200):
    buf = io.BytesIO()
    fig.savefig(buf, format="jpg", dpi=dpi, pil_kwargs={"quality": 90})
    plt.close(fig)
    return buf.getvalue()
