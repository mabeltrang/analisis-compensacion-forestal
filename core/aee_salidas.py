# -*- coding: utf-8 -*-
"""
Salidas del proceso AEE + fauna: mapas, KMZ, Excel, Word y ZIP con todo.

Todas las funciones reciben `res` (core.aee_proceso.calcular) y, si hay fauna,
`F` (core.aee_proceso.fauna_para).
"""
import base64
import io
import math
import zipfile
import datetime as dt
from html import escape

import folium
import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import pandas as pd
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from shapely.geometry import mapping

from core import aee
from core import aee_cambio, plancha
from core import aee_fauna as af
from core.fauna_secundaria import COLORES as COLORES_GRUPO, es_exotica, resumen as resumen_grupos

MORADO = "#5B2C83"
ROJO = "#d62728"
AZUL = "#1f4e9c"
COLOR_PROB = {"Alta": "#a1d99b", "Media": "#fdd0a2", "Baja": "#d9d9d9"}
COLOR_RANGO = {"Rango 1": "#238b45", "Rango 2": "#74c476", "Rango 3": "#c7e9c0",
               "Rango 4": "#fd8d3c", "Rango 5": "#fdd0a2"}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


def _fmt(x, dec=1):
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _fecha(d=None):
    d = d or dt.date.today()
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def _partes(geom):
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    return [p for g in getattr(geom, "geoms", []) for p in _partes(g)]


def nombre_area(res, rango):
    """Nombre explícito del AEE de un rango, p. ej. 'Zonobioma X en la subzona hidrográfica Y'."""
    u = res["ubic"]
    donde = {"Municipio": f"el municipio de {u['municipio']} (área de influencia)",
             "Subzona": f"la subzona hidrográfica {u['szh']}",
             "Zona": f"la zona hidrográfica {u['zh']}"}[aee.UNIDAD_DE[rango]]
    que = "Otros biomas" if aee.RANGOS[rango]["otro_bioma"] else u["bioma"]
    return f"{que} en {donde}"


# ═════════════════════════════════════════════════════════════════════════════
# Mapas estáticos
# ═════════════════════════════════════════════════════════════════════════════
FUENTES = {
    "ecosistemas": "Mapa de Ecosistemas IDEAM et al. 2017 (1:100.000); zonificación hidrográfica IDEAM 2013; "
                   "municipios DANE",
    "10m": "ESA WorldCover 2021 v200 (10 m); Mapa de Ecosistemas IDEAM 2017",
    "fauna": "GBIF.org; Mapa de Ecosistemas IDEAM 2017",
    "proyecto": "KMZ del proyecto; Mapa de Ecosistemas IDEAM 2017",
    "natural": "Mapa de Ecosistemas IDEAM et al. 2017 (1:100.000, Corine Land Cover)",
    "hansen": "Hansen et al. (2013) Global Forest Change v1.13 (30 m); Mapa de Ecosistemas IDEAM 2017",
}


def _lienzo(res, info=None):
    """Figura simple (pantalla) o plancha oficial (si hay datos del formulario)."""
    if info:
        c = res["geom"].centroid
        return plancha.nueva(info, dict(res["ubic"], centro=(c.x, c.y)))
    return plt.subplots(figsize=(9, 8))


def _decorar(ax, bounds, titulo, subtitulo="", fondo=True, fuentes=""):
    if plancha.es_plancha(ax.figure):
        return plancha.decorar(ax.figure, ax, bounds, titulo, subtitulo, fuentes, fondo)
    minx, miny, maxx, maxy = bounds
    m = max(maxx - minx, maxy - miny) * 0.06
    ax.set_xlim(minx - m, maxx + m)
    ax.set_ylim(miny - m, maxy + m)
    ax.set_aspect("equal")
    if fondo:
        try:
            import contextily as cx
            cx.add_basemap(ax, crs="EPSG:4326", source=cx.providers.Esri.WorldGrayCanvas,
                           attribution_size=5, zorder=0)
        except Exception:
            ax.grid(alpha=0.25)
    ax.set_title(titulo + (f"\n{subtitulo}" if subtitulo else ""), fontsize=10, fontweight="bold")
    ax.tick_params(labelsize=6)
    ax.ticklabel_format(useOffset=False, style="plain")
    ax.set_xlabel("Longitud (°)", fontsize=7)
    ax.set_ylabel("Latitud (°)", fontsize=7)
    ax.annotate("N", xy=(0.96, 0.97), xytext=(0.96, 0.88), xycoords="axes fraction", ha="center",
                fontweight="bold", bbox=dict(fc="white", ec="none", pad=1), arrowprops=dict(arrowstyle="->"))
    lat = (miny + maxy) / 2
    km_grado = 111.32 * math.cos(math.radians(lat))
    ancho_km = (maxx - minx) * km_grado
    paso = next((p for p in (0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200) if p >= ancho_km / 5), 200)
    x0, y0 = minx, miny - m * 0.5
    ax.plot([x0, x0 + paso / km_grado], [y0, y0], color="black", lw=3, solid_capstyle="butt", zorder=9)
    ax.text(x0 + paso / km_grado / 2, y0 + m * 0.25, f"{_fmt(paso, 1 if paso < 1 else 0)} km", ha="center",
            fontsize=7, zorder=9, bbox=dict(fc="white", ec="none", alpha=0.7, pad=0.5))


def _guardar(fig):
    if plancha.es_plancha(fig):
        return plancha.guardar(fig)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=200)
    plt.close(fig)
    return buf.getvalue()


def _contorno(ax, geom, **kw):
    gpd.GeoSeries([geom], crs=4326).boundary.plot(ax=ax, **kw)


def _proyecto(ax, res):
    c = res["geom"].centroid
    ax.plot(c.x, c.y, marker="*", color="#ffd400", markersize=17, markeredgecolor="black", zorder=12)
    return Line2D([], [], marker="*", color="#ffd400", markeredgecolor="black", ls="", markersize=12,
                  label="Proyecto")


def _referencias(ax, res, rango=None):
    """Municipio (área de influencia) y unidad del rango, siempre rotulados en la leyenda."""
    nom_mun, g_mun = res["ubic"]["unidades"]["Municipio"]
    _contorno(ax, g_mun, color=MORADO, lw=2.2, zorder=10)
    h = [Line2D([], [], color=MORADO, lw=2.2, label=f"{nom_mun} (área de influencia)")]
    if rango and aee.UNIDAD_DE[rango] != "Municipio":
        nom_u, g_u = aee.unidad(res["ubic"], rango)
        _contorno(ax, g_u, color=AZUL, lw=1.6, ls="--", zorder=10)
        h.append(Line2D([], [], color=AZUL, lw=1.6, ls="--", label=nom_u))
    return h


def _leyenda(ax, h):
    if plancha.es_plancha(ax.figure):
        return plancha.leyenda(ax.figure, h)
    import textwrap
    for x in h:
        x.set_label(textwrap.fill(x.get_label(), 55))
    ax.legend(handles=h, fontsize=6.5, loc="upper left", bbox_to_anchor=(1.01, 1), framealpha=0.95,
              labelspacing=0.8)


def mapa_general(res, fondo=True, info=None):
    """Todos los rangos anidados: deja claro qué es municipio, subzona, zona y bioma."""
    fig, ax = _lienzo(res, info)
    zonas = res["zonas"]
    h = []
    for r in sorted(zonas, key=lambda r: -zonas[r]["ha"]):   # el más grande abajo
        gpd.GeoSeries([zonas[r]["geom"]], crs=4326).plot(ax=ax, color=COLOR_RANGO.get(r, "#ccc"), alpha=0.85,
                                                         lw=0, zorder=2)
    for r in zonas:
        h.append(Patch(color=COLOR_RANGO.get(r, "#ccc"),
                       label=f"AEE {r} (+{aee.RANGOS[r]['incremento']}): {nombre_area(res, r)}"
                             f" · {_fmt(zonas[r]['ha'], 0)} ha"))
    u = res["ubic"]["unidades"]
    lim = u["Subzona"][1].bounds
    if any(aee.UNIDAD_DE[r] == "Zona" for r in zonas):
        _contorno(ax, u["Zona"][1], color="black", lw=1.2, ls=":", zorder=9)
        h.append(Line2D([], [], color="black", lw=1.2, ls=":", label=u["Zona"][0]))
        lim = u["Zona"][1].bounds
    _contorno(ax, u["Subzona"][1], color=AZUL, lw=1.6, ls="--", zorder=10)
    h.append(Line2D([], [], color=AZUL, lw=1.6, ls="--", label=u["Subzona"][0]))
    h += _referencias(ax, res)
    h.append(_proyecto(ax, res))
    _leyenda(ax, h)
    _decorar(ax, lim, "Zonificación potencial del AEE por rango",
             f"Bioma-Unidad Biótica del proyecto: {res['ubic']['bioma']}", fondo, FUENTES["ecosistemas"])
    return _guardar(fig)


def mapa_zona(res, rango, objetivos=(), fondo=True, info=None):
    """Coberturas 1:100.000 del AEE de un rango, con la cobertura objetivo resaltada."""
    z = res["zonas"][rango]
    fig, ax = _lienzo(res, info)
    gpd.GeoSeries([z["geom_unidad"]], crs=4326).plot(ax=ax, color="#eeeeee", lw=0, zorder=1)
    h = [Patch(color="#eeeeee", label="Bioma del proyecto (fuera de este rango)" if aee.RANGOS[rango]["otro_bioma"]
               else "Otros biomas (fuera del AEE)")]
    cob = z["coberturas"]
    if not cob.empty:
        tipos = []
        for tipo, d in cob.groupby("Tipo"):
            d.plot(ax=ax, color=aee.COLORES_TIPO.get(tipo, "#bdbdbd"), linewidth=0, zorder=2)
            tipos.append(tipo)
        h += [Patch(color=aee.COLORES_TIPO.get(t, "#bdbdbd"), label=t) for t in sorted(tipos)]
        obj = aee.coberturas_objetivo(z, objetivos)
        if not obj.empty:
            obj.plot(ax=ax, facecolor="none", edgecolor=ROJO, linewidth=0.5, hatch="////", zorder=3)
            h.append(Patch(facecolor="none", edgecolor=ROJO, hatch="////",
                           label=f"Cobertura objetivo: {' y '.join(objetivos)}"))
    h += _referencias(ax, res, rango)
    h.append(_proyecto(ax, res))
    _leyenda(ax, h)
    _decorar(ax, z["geom_unidad"].bounds, f"AEE {rango}: {nombre_area(res, rango)}",
             f"{_fmt(z['ha'], 0)} ha · coberturas IDEAM 1:100.000", fondo, FUENTES["ecosistemas"])
    return _guardar(fig)


def mapa_10m(res, rango, fondo=True, info=None):
    """Imagen ESA WorldCover (10 m) recortada al AEE."""
    if rango not in res.get("miniaturas", {}):
        return None
    png, (x0, y0, x1, y1) = res["miniaturas"][rango]
    z = res["zonas"][rango]
    fig, ax = _lienzo(res, info)
    ax.imshow(plt.imread(io.BytesIO(png)), extent=(x0, x1, y0, y1), zorder=3, interpolation="nearest")
    clases = res.get("detalle_10m", {}).get(rango, {}).get("AEE")
    presentes = set(clases["Clase (10 m)"]) if clases is not None else None
    h = [Patch(color=c, label=aee.CLC_10M[k][0]) for k, (n, c) in aee.CLASES_10M.items()
         if presentes is None or n in presentes]
    h += _referencias(ax, res, rango)
    h.append(_proyecto(ax, res))
    _leyenda(ax, h)
    _decorar(ax, z["geom_unidad"].bounds, f"AEE {rango}: coberturas a detalle (10 m, homologadas a CLC)",
             f"{nombre_area(res, rango)} · ESA WorldCover 2021", fondo, FUENTES["10m"])
    return _guardar(fig)


def mapa_fauna(res, F, fondo=True, info=None):
    """Registros GBIF de la zona de análisis; resaltados los que caen en la cobertura objetivo."""
    r = F["zona_analisis"]
    z = res["zonas"][r]
    fig, ax = _lienzo(res, info)
    gpd.GeoSeries([z["geom"]], crs=4326).plot(ax=ax, color="#e5f5e0", lw=0, zorder=1)
    h = [Patch(color="#e5f5e0", label=f"AEE {r}: {nombre_area(res, r)}")]
    obj = aee.coberturas_objetivo(z, F["objetivos"])
    if not obj.empty:
        obj.plot(ax=ax, color="#f6e8a6", lw=0, zorder=2)
        h.append(Patch(color="#f6e8a6", label=f"{F['nombre_obj']} en el AEE"))
    pts = F["pts_cob"]
    if not pts.empty:
        ax.scatter(pts["lon"], pts["lat"], s=2, color="#9e9e9e", zorder=4, linewidths=0)
        h.append(Line2D([], [], marker="o", color="#9e9e9e", ls="", markersize=3,
                        label=f"Registros GBIF en el AEE ({_fmt(len(pts), 0)})"))
    po = F["pts_obj"]
    for grupo, d in (po.groupby("Grupo") if not po.empty else []):
        ax.scatter(d["lon"], d["lat"], s=14, color=COLORES_GRUPO.get(grupo, "#333"), edgecolors="white",
                   linewidths=0.3, zorder=6)
        h.append(Line2D([], [], marker="o", color=COLORES_GRUPO.get(grupo, "#333"), ls="", markersize=5,
                        label=f"{grupo} en {F['nombre_obj'].lower()} ({len(d)})"))
    h += _referencias(ax, res, r)
    h.append(_proyecto(ax, res))
    _leyenda(ax, h)
    _decorar(ax, z["geom_unidad"].bounds, f"Registros de fauna (GBIF) en el AEE {r}",
             f"Resaltados: registros en {F['nombre_obj'].lower()}", fondo, FUENTES["fauna"])
    return _guardar(fig)


def mapa_concordancia(res, rango, fondo=True, info=None):
    """Dónde la cobertura a 10 m (ESA) concuerda con la del IDEAM 1:100.000 y dónde difiere."""
    if rango not in res.get("concordancia", {}):
        return None
    png, (x0, y0, x1, y1) = res["concordancia"][rango]
    z = res["zonas"][rango]
    fig, ax = _lienzo(res, info)
    ax.imshow(plt.imread(io.BytesIO(png)), extent=(x0, x1, y0, y1), zorder=3, interpolation="nearest")
    h = [Patch(color=c, label=n) for n, c in aee.CONCORDANCIA.values()]
    h += _referencias(ax, res, rango)
    h.append(_proyecto(ax, res))
    _leyenda(ax, h)
    resumen = res.get("cruce", {}).get(rango, (None, pd.DataFrame()))[1]
    pct = ""
    if resumen is not None and not resumen.empty:
        tot = resumen["Área IDEAM (ha)"].sum()
        pct = f" · concuerda el {_fmt(resumen['Concuerda a 10 m (ha)'].sum() / tot * 100 if tot else 0)} %"
    _decorar(ax, z["geom_unidad"].bounds, f"AEE {rango}: IDEAM 1:100.000 frente a ESA 10 m",
             f"{nombre_area(res, rango)}{pct}", fondo, FUENTES["10m"])
    return _guardar(fig)


def mapa_natural(res, rango, fondo=True, info=None):
    """Cobertura natural y no natural del AEE según el IDEAM 1:100.000."""
    z = res["zonas"][rango]
    if z["coberturas"].empty:
        return None
    pct, nat = aee_cambio.natural_ideam(z)
    fig, ax = _lienzo(res, info)
    gpd.GeoSeries([z["geom"]], crs=4326).plot(ax=ax, color=aee_cambio.COLOR_NO_NATURAL, lw=0, zorder=2)
    if not nat.empty:
        nat.plot(ax=ax, color=aee_cambio.COLOR_NATURAL, lw=0, zorder=3)
    h = [Patch(color=aee_cambio.COLOR_NATURAL, label=f"Natural: bosque, arbustal, herbazal, vegetación "
                                                     f"secundaria ({_fmt(pct)} %)"),
         Patch(color=aee_cambio.COLOR_NO_NATURAL, label=f"No natural ({_fmt(100 - pct)} %)")]
    h += _referencias(ax, res, rango)
    h.append(_proyecto(ax, res))
    _leyenda(ax, h)
    _decorar(ax, z["geom_unidad"].bounds, f"AEE {rango}: cobertura natural IDEAM 1:100.000",
             f"{nombre_area(res, rango)} · {_fmt(z['ha'], 0)} ha", fondo, FUENTES["natural"])
    return _guardar(fig)


def mapa_hansen(res, rango, fondo=True, info=None):
    """Bosque en 2000 (Hansen) y la pérdida de ese bosque por periodo: base de la tasa BAU."""
    c = res.get("cambio", {}).get(rango) or {}
    if not c.get("hansen"):
        return None
    x0, y0, x1, y1 = c["bounds"]
    z = res["zonas"][rango]
    fig, ax = _lienzo(res, info)
    gpd.GeoSeries([z["geom"]], crs=4326).plot(ax=ax, color="white", alpha=0.55, lw=0, zorder=2)
    ax.imshow(plt.imread(io.BytesIO(c["hansen"])), extent=(x0, x1, y0, y1), zorder=3, interpolation="nearest")
    tp = aee_cambio.tabla_periodos(c)
    total = float(tp["Pérdida de bosque (ha)"].sum())
    pal = aee_cambio.COLORES_PERIODO[-len(tp):]
    h = [Patch(color=aee_cambio.COLOR_BOSQUE,
               label=f"Bosque en 2000, dosel > {aee_cambio.TREECOVER_UMBRAL} % ({_fmt(c['bosque_2000_ha'], 0)} ha)"),
         Patch(color="none", label="PÉRDIDA DE ESE BOSQUE")]
    h += [Patch(color=col, label=f"{f['Periodo']}: {_fmt(f['Pérdida de bosque (ha)'])} ha")
          for col, (_, f) in zip(pal, tp.iterrows())]
    h += _referencias(ax, res, rango)
    h.append(_proyecto(ax, res))
    _leyenda(ax, h)
    _decorar(ax, z["geom_unidad"].bounds, f"AEE {rango}: bosque 2000 y pérdida de bosque (Hansen)",
             f"{_fmt(total)} ha perdidas en {aee_cambio.PRIMER_ANIO_HANSEN}–{c['ultimo_hansen']}; pérdida "
             "resaltada para que se vea a esta escala", fondo, FUENTES["hansen"])
    return _guardar(fig)


def mapa_proyecto(res, fondo=True, info=None):
    """Ecosistemas del proyecto: polígono y coberturas del KMZ sobre imagen satelital."""
    cobs = res.get("coberturas_proyecto_geom") or {}
    fig, ax = _lienzo(res, info)
    paleta = ["#c7f2c3", "#f5b82e", "#9ecae1", "#fdae6b", "#bcbddc", "#fb9a99", "#ccebc5", "#ffffb3"]
    h = [Patch(facecolor="none", edgecolor="#f2b705", lw=2, label="Área total")]
    gpd.GeoSeries([res["geom"]], crs=4326).boundary.plot(ax=ax, color="#f2b705", lw=2.4, zorder=6)
    bioma = res["ubic"]["bioma"]
    if cobs:
        h.append(Patch(color="none", label="ECOSISTEMAS"))
    for i, (nombre, g) in enumerate(cobs.items()):
        col = paleta[i % len(paleta)]
        gpd.GeoSeries([g], crs=4326).plot(ax=ax, color=col, alpha=0.55, edgecolor=col, lw=1.4, zorder=4)
        h.append(Patch(color=col, alpha=0.8, label=f"{nombre} del {bioma}"))
    _leyenda(ax, h)
    u = res["ubic"]
    _decorar(ax, res["geom"].bounds, f"Ecosistemas del proyecto {info.get('proyecto', '') if info else ''}".strip(),
             "", fondo, FUENTES["proyecto"])
    return _guardar(fig)


def todos_los_mapas(res, F=None, objetivos=(), fondo=True, info=None):
    """
    Solo las figuras que van en el PCCB: proyecto, AEE por rango (IDEAM y a 10 m), fauna, y concordancia y
    Hansen del rango 1.
    """
    mapas = {}
    if info:
        mapas["proyecto"] = mapa_proyecto(res, fondo, info)
    rangos = list(res["zonas"])
    for r in rangos:
        mapas[f"coberturas {r}"] = mapa_zona(res, r, objetivos, fondo, info)
        m10 = mapa_10m(res, r, fondo, info)
        if m10:
            mapas[f"10m {r}"] = m10
    if F:
        mapas["fauna"] = mapa_fauna(res, F, fondo, info)
    r1 = rangos[0]
    for clave, fn in (("concordancia", mapa_concordancia), ("hansen", mapa_hansen)):
        m = fn(res, r1, fondo, info)
        if m:
            mapas[f"{clave} {r1}"] = m
    return mapas


def extension(datos):
    return "jpg" if datos[:2] == b"\xff\xd8" else "png"


# ═════════════════════════════════════════════════════════════════════════════
# Mapa interactivo
# ═════════════════════════════════════════════════════════════════════════════
def mapa_interactivo(res, objetivos=(), F=None):
    zonas = res["zonas"]
    u = res["ubic"]["unidades"]
    b = u["Subzona"][1].bounds
    m = folium.Map(control_scale=True, tiles=None)
    folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/"
                     "MapServer/tile/{z}/{y}/{x}", attr="Esri", name="Gris").add_to(m)
    folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                     attr="Esri", name="Satélite").add_to(m)
    for i, (r, z) in enumerate(zonas.items()):
        capa = folium.FeatureGroup(name=f"AEE {r} · coberturas 1:100.000", show=(i == 0))
        cob = z["coberturas"]
        if not cob.empty:
            gj = cob[["COBERTURA", "Tipo", "ha", "geometry"]].copy()
            gj["ha"] = gj["ha"].round(1)
            folium.GeoJson(
                gj.to_json(),
                style_function=lambda f: {"fillColor": aee.COLORES_TIPO.get(f["properties"]["Tipo"], "#bdbdbd"),
                                          "color": "#555", "weight": 0.3, "fillOpacity": 0.75},
                tooltip=folium.GeoJsonTooltip(["COBERTURA", "Tipo", "ha"], aliases=["Cobertura", "Tipo", "ha"]),
            ).add_to(capa)
        obj = aee.coberturas_objetivo(z, objetivos)
        if not obj.empty:
            folium.GeoJson(obj[["COBERTURA", "geometry"]].to_json(),
                           style_function=lambda _: {"color": ROJO, "weight": 1.2, "fillOpacity": 0}).add_to(capa)
        capa.add_to(m)
        pol = res.get("poligonos_10m", {}).get(r)
        if pol is not None and not pol.empty:
            capas = []
            for k, d in pol.groupby("codigo"):
                nombre = aee.COBERTURAS_CLC_10M[k][0]
                capas.append(_carpeta(f"{nombre} ({_fmt(d['ha'].sum(), 0)} ha)", [
                    _pm(nombre, g, f"c10_{k}", f"{escape(nombre)}<br>Área: {_fmt(ha, 2)} ha<br>"
                                               "ESA WorldCover 2021 (10 m) homologado a CLC nivel 2")
                    for g, ha in zip(d.geometry, d["ha"])]))
            cont.append(_carpeta(f"Coberturas a detalle 10 m (CLC nivel 2, unidad mínima "
                                 f"{_fmt(aee.UMC_10M_HA, 2)} ha)", capas, abierta=True))
        if r in res.get("miniaturas", {}):
            png, (x0, y0, x1, y1) = res["miniaturas"][r]
            folium.raster_layers.ImageOverlay(
                "data:image/png;base64," + base64.b64encode(png).decode(), bounds=[[y0, x0], [y1, x1]],
                name=f"AEE {r} · cobertura a 10 m", show=False, opacity=0.85).add_to(m)
    for nombre, g, estilo in [
        (u["Zona"][0], u["Zona"][1], {"color": "black", "weight": 1.5, "dashArray": "2 4"}),
        (u["Subzona"][0], u["Subzona"][1], {"color": AZUL, "weight": 2, "dashArray": "8 4"}),
        (f"{u['Municipio'][0]} (área de influencia)", u["Municipio"][1], {"color": MORADO, "weight": 3}),
    ]:
        folium.GeoJson(mapping(g), name=nombre, tooltip=nombre,
                       style_function=lambda _, e=estilo: {**e, "fillOpacity": 0}).add_to(m)
    folium.GeoJson(mapping(res["geom"]), name="Proyecto", tooltip="Proyecto",
                   style_function=lambda _: {"color": "#ffd400", "weight": 3, "fillOpacity": 0.5}).add_to(m)
    if F is not None and not F["pts_obj"].empty:
        capa = folium.FeatureGroup(name=f"Registros en {F['nombre_obj'].lower()}")
        for p in F["pts_obj"].head(4000).itertuples(index=False):
            anio = "" if pd.isna(p.anio) else int(p.anio)
            folium.CircleMarker([p.lat, p.lon], radius=3.5, color=COLORES_GRUPO.get(p.Grupo, "#333"),
                                fill=True, fill_opacity=0.9, weight=1,
                                popup=escape(f"{p.Especie} · {p.Grupo} ({anio})")).add_to(capa)
        capa.add_to(m)
    folium.LayerControl(collapsed=False).add_to(m)
    m.fit_bounds([[b[1], b[0]], [b[3], b[2]]])
    return m


# ═════════════════════════════════════════════════════════════════════════════
# KMZ con todo
# ═════════════════════════════════════════════════════════════════════════════
def _kml_color(hex_rgb, alfa):
    h = hex_rgb.lstrip("#")
    return f"{alfa:02x}{h[4:6]}{h[2:4]}{h[0:2]}"


def _anillo(coords):
    return " ".join(f"{x:.6f},{y:.6f},0" for x, y, *_ in coords)


def _poligonos_kml(geom):
    partes = []
    for p in _partes(geom):
        huecos = "".join(f"<innerBoundaryIs><LinearRing><coordinates>{_anillo(i.coords)}</coordinates>"
                         f"</LinearRing></innerBoundaryIs>" for i in p.interiors)
        partes.append(f"<Polygon><tessellate>1</tessellate><outerBoundaryIs><LinearRing><coordinates>"
                      f"{_anillo(p.exterior.coords)}</coordinates></LinearRing></outerBoundaryIs>{huecos}</Polygon>")
    if not partes:
        return ""
    return partes[0] if len(partes) == 1 else "<MultiGeometry>" + "".join(partes) + "</MultiGeometry>"


def _pm(nombre, geom, estilo, descripcion=""):
    cuerpo = _poligonos_kml(geom)
    if not cuerpo:
        return ""
    return (f"<Placemark><name>{escape(nombre)}</name><styleUrl>#{estilo}</styleUrl>"
            f"<description><![CDATA[{descripcion}]]></description>{cuerpo}</Placemark>")


def _carpeta(nombre, contenido, abierta=False, visible=True):
    return (f"<Folder><name>{escape(nombre)}</name><open>{int(abierta)}</open>"
            f"<visibility>{int(visible)}</visibility>{''.join(contenido)}</Folder>")


def _punto(p, estilo, extra=""):
    anio = "" if pd.isna(p.anio) else int(p.anio)
    c10 = getattr(p, "clase_10m", None)
    c10 = aee.CLASES_10M.get(int(c10), ("",))[0] if c10 is not None and not pd.isna(c10) else "sin dato"
    cob = p.COBERTURA if isinstance(p.COBERTURA, str) and p.COBERTURA else "sin asignar"
    return (f"<Placemark><name>{escape(str(p.Especie))}</name><styleUrl>#{estilo}</styleUrl>"
            f"<description><![CDATA[{escape(str(p.Grupo))} · {anio}<br>Cobertura 1:100.000: {escape(cob)}"
            f"<br>Cobertura 10 m: {escape(c10)}{extra}<br>"
            f'<a href="https://www.gbif.org/occurrence/{p.gbifID}">gbifID {p.gbifID}</a>]]></description>'
            f"<Point><coordinates>{p.lon:.6f},{p.lat:.6f},0</coordinates></Point></Placemark>")


def kmz(res, objetivos=(), F=None):
    """
    Un KMZ con todo: proyecto, unidades (municipio = área de influencia, SZH, ZH),
    cada rango con su AEE, coberturas, cobertura objetivo, polígonos de coberturas a detalle (10 m, CLC nivel 2)
    del primer rango e imagen a 10 m, y los
    registros de GBIF por grupo (los de especies de interés aparte).
    """
    estilos = [
        f'<Style id="proyecto"><LineStyle><color>{_kml_color("#ffd400", 255)}</color><width>3</width></LineStyle>'
        f'<PolyStyle><color>{_kml_color("#ffd400", 110)}</color></PolyStyle></Style>',
        f'<Style id="municipio"><LineStyle><color>{_kml_color(MORADO, 255)}</color><width>3</width></LineStyle>'
        f'<PolyStyle><fill>0</fill></PolyStyle></Style>',
        f'<Style id="subzona"><LineStyle><color>{_kml_color(AZUL, 255)}</color><width>2.5</width></LineStyle>'
        f'<PolyStyle><fill>0</fill></PolyStyle></Style>',
        f'<Style id="zona"><LineStyle><color>{_kml_color("#000000", 255)}</color><width>1.5</width></LineStyle>'
        f'<PolyStyle><fill>0</fill></PolyStyle></Style>',
        f'<Style id="objetivo"><LineStyle><color>{_kml_color(ROJO, 255)}</color><width>1.5</width></LineStyle>'
        f'<PolyStyle><color>{_kml_color(ROJO, 90)}</color></PolyStyle></Style>',
    ]
    for r, c in COLOR_RANGO.items():
        estilos.append(f'<Style id="aee_{r[-1]}"><LineStyle><color>{_kml_color(c, 255)}</color><width>2</width>'
                       f'</LineStyle><PolyStyle><color>{_kml_color(c, 80)}</color></PolyStyle></Style>')
    id_tipo = {}
    for i, (tipo, color) in enumerate(aee.COLORES_TIPO.items()):
        id_tipo[tipo] = f"t{i}"
        estilos.append(f'<Style id="t{i}"><LineStyle><color>{_kml_color(color, 255)}</color><width>0.5</width>'
                       f'</LineStyle><PolyStyle><color>{_kml_color(color, 170)}</color></PolyStyle></Style>')
    for k, (_, color) in aee.COBERTURAS_CLC_10M.items():
        estilos.append(f'<Style id="c10_{k}"><LineStyle><color>{_kml_color(color, 255)}</color><width>0.6</width>'
                       f'</LineStyle><PolyStyle><color>{_kml_color(color, 140)}</color></PolyStyle></Style>')
    id_grupo = {}
    for i, (g, c) in enumerate(COLORES_GRUPO.items()):
        id_grupo[g] = f"g{i}"
        for sufijo, escala, icono in (("", 0.5, "placemark_circle"), ("i", 0.9, "star")):
            estilos.append(f'<Style id="g{i}{sufijo}"><IconStyle><color>{_kml_color(c, 255)}</color>'
                           f'<scale>{escala}</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/'
                           f'{icono}.png</href></Icon></IconStyle><LabelStyle><scale>0</scale></LabelStyle></Style>')
    u = res["ubic"]
    un = u["unidades"]
    imagenes = {}
    partes = [_carpeta("Proyecto", [_pm("Polígono del proyecto", res["geom"], "proyecto")], True),
              _carpeta("Unidades de análisis", [
                  _pm(f"{un['Municipio'][0]} (área de influencia)", un["Municipio"][1], "municipio",
                      "Área de influencia del proyecto (Rangos 1 y 4)"),
                  _pm(un["Subzona"][0], un["Subzona"][1], "subzona", "Rangos 2 y 5"),
                  _pm(un["Zona"][0], un["Zona"][1], "zona", "Rango 3")], True)]
    for r, z in res["zonas"].items():
        desc = (f"{escape(nombre_area(res, r))}<br>Área AEE: {_fmt(z['ha'])} ha<br>"
                f"Incremento del factor: {aee.RANGOS[r]['incremento']}")
        cont = [_pm(f"AEE {r}", z["geom"], f"aee_{r[-1]}", desc)]
        sub = []
        for c in z["coberturas"].sort_values("ha", ascending=False).itertuples(index=False):
            medida = aee.MEDIDA_POR_TIPO.get(c.Tipo, aee.MEDIDA_POR_TIPO["Otras"])[0]
            sub.append(_pm(c.COBERTURA, c.geometry, id_tipo.get(c.Tipo, id_tipo["Otras"]),
                           f"{escape(c.COBERTURA)}<br>Tipo: {escape(c.Tipo)}<br>Área: {_fmt(c.ha, 2)} ha<br>"
                           f"Medida que admite: {escape(medida)}"))
        cont.append(_carpeta("Coberturas IDEAM 1:100.000", sub))
        obj = aee.coberturas_objetivo(z, objetivos)
        if not obj.empty:
            cont.append(_carpeta(f"AEE en {' y '.join(objetivos)}", [
                _pm(c.COBERTURA, c.geometry, "objetivo", f"{_fmt(c.ha, 2)} ha") for c in obj.itertuples(index=False)]))
        pol = res.get("poligonos_10m", {}).get(r)
        if pol is not None and not pol.empty:
            capas = []
            for k, d in pol.groupby("codigo"):
                nombre = aee.COBERTURAS_CLC_10M[k][0]
                capas.append(_carpeta(f"{nombre} ({_fmt(d['ha'].sum(), 0)} ha)", [
                    _pm(nombre, g, f"c10_{k}", f"{escape(nombre)}<br>Área: {_fmt(ha, 2)} ha<br>"
                                               "ESA WorldCover 2021 (10 m) homologado a CLC nivel 2")
                    for g, ha in zip(d.geometry, d["ha"])]))
            cont.append(_carpeta(f"Coberturas a detalle 10 m (CLC nivel 2, unidad mínima "
                                 f"{_fmt(aee.UMC_10M_HA, 2)} ha)", capas, abierta=True))
        if r in res.get("miniaturas", {}):
            png, (x0, y0, x1, y1) = res["miniaturas"][r]
            archivo = f"imagenes/cobertura_10m_{r.replace(' ', '_')}.png"
            imagenes[archivo] = png
            cont.append(f"<GroundOverlay><name>Cobertura a 10 m (ESA WorldCover 2021)</name><visibility>0</visibility>"
                        f"<Icon><href>{archivo}</href></Icon><LatLonBox><north>{y1}</north><south>{y0}</south>"
                        f"<east>{x1}</east><west>{x0}</west></LatLonBox></GroundOverlay>")
        partes.append(_carpeta(f"AEE {r}: {nombre_area(res, r)}", cont, visible=(r == next(iter(res["zonas"])))))
    if F is not None and not F["pts_cob"].empty:
        interes = set(af.de_interes(F["esp"])["speciesKey"])
        prob = dict(zip(F["esp"]["speciesKey"], F["esp"][F["col_prob"]]))
        grupos = []
        pi = F["pts_cob"][F["pts_cob"]["speciesKey"].isin(interes)]
        if not pi.empty:
            grupos.append(_carpeta(f"Especies de interés: amenazadas, endémicas o exóticas ({len(pi)})", [
                _punto(p, f"{id_grupo.get(p.Grupo, 'g0')}i") for p in pi.itertuples(index=False)]))
        for g, d in F["pts_cob"].groupby("Grupo"):
            grupos.append(_carpeta(f"{g} ({len(d)})", [
                _punto(p, id_grupo.get(g, "g0"), f"<br>Probabilidad en {escape(F['nombre_obj'].lower())}: "
                                                 f"{prob.get(p.speciesKey, '')}") for p in d.itertuples(index=False)],
                visible=False))
        partes.append(_carpeta(f"Registros GBIF en el AEE {F['zona_analisis']}", grupos))
    doc = ('<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
           f"<name>AEE y fauna · {escape(u['municipio'])}</name>" + "".join(estilos) + "".join(partes)
           + "</Document></kml>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("doc.kml", doc.encode("utf-8"))
        for nombre, datos in imagenes.items():
            zf.writestr(nombre, datos)
    return buf.getvalue()


# ═════════════════════════════════════════════════════════════════════════════
# Tablas
# ═════════════════════════════════════════════════════════════════════════════
def tabla_rangos(res, objetivos=(), atc_por_rango=None):
    filas = []
    for r, z in res["zonas"].items():
        obj = aee.coberturas_objetivo(z, objetivos)
        ha_obj = float(obj["ha"].sum()) if not obj.empty else 0.0
        fila = {"Rango": r, "AEE": nombre_area(res, r), "Incremento (n)": aee.RANGOS[r]["incremento"],
                "Área de la unidad (ha)": round(z["ha_unidad"], 1), "AEE (ha)": round(z["ha"], 1),
                "AEE en cobertura objetivo (ha)": round(ha_obj, 1),
                "% del AEE en cobertura objetivo": round(ha_obj / z["ha"] * 100, 1) if z["ha"] else 0}
        if atc_por_rango and r in atc_por_rango:
            fila["Área a compensar ATC (ha)"] = round(atc_por_rango[r], 3)
        filas.append(fila)
    return pd.DataFrame(filas)


def columnas_especies(F):
    esp, nom = F["esp"], F["nombre_obj"]
    zonas = [c for c in esp.columns if c.startswith("Registros AEE")]
    return [c for c in ["Grupo", "Orden", "Familia", "Especie", "Nombre común", *zonas,
                        "MADS 0126/2024", "IUCN", "CITES", "Migratoria", "Endémica", "Exótica o invasora",
                        "Tendencia UICN", "Hábitat según UICN", "Hábitat típico", "Fuente del hábitat",
                        f"Registros en {nom}", F["col_prob"], "Justificación"] if c in esp.columns]


def _abrev(nombres):
    """'Trachemys callirostris, T. venusta', como en los informes."""
    salida, previo = [], None
    for n in nombres:
        g = n.split(" ")[0]
        salida.append(f"{g[0]}. {' '.join(n.split(' ')[1:])}" if g == previo else n)
        previo = g
    return ", ".join(salida)


def _frase_presencia(prob, desc, nom, pct):
    desc = (desc or "Sin hábitat de referencia").rstrip(".")
    if prob == "Alta":
        return f"{desc}. Ambientes bien representados en el AEE ({_fmt(pct)} % del AEE es {nom})."
    if prob == "Media":
        return (f"{desc}. Puede usar {nom} si en el predio hay árboles dispersos, cercas vivas, rastrojos o cuerpos "
                "de agua, de los que depende su presencia.")
    return f"{desc}. {nom[0].upper() + nom[1:]} no ofrece el hábitat que requiere; su uso del área es poco probable."


def tabla_interes_agrupada(F):
    """
    Especies de interés agrupadas por presencia esperada y hábitat, como la Tabla 6
    del informe de Mompox: especie(s), categoría, endemismo, presencia y justificación.
    """
    esp, col, nom = F["esp"], F["col_prob"], F["nombre_obj"].lower()
    reg = f"Registros en {F['nombre_obj']}"
    i = af.de_interes(esp)
    if i.empty:
        return pd.DataFrame(columns=["Especie", "Categoría (UICN / MADS)", "Endemismo", "Presencia esperada",
                                     "Justificación"])
    tabla = af.tabla_habitat()
    i = i.assign(_desc=[af.habitat_de(e, f, tabla)[1] or "" for e, f in zip(i["Especie"], i["Familia"])])
    pct = F.get("fraccion_objetivo", 0) * 100
    orden = {"Alta": 0, "Media": 1, "Baja": 2}
    filas = []
    for (prob, desc), d in sorted(i.groupby([col, "_desc"]), key=lambda x: (orden.get(x[0][0], 9), x[0][1])):
        d = d.sort_values("Especie")
        con = d[d[reg] > 0]
        evid = ""
        if not con.empty:
            evid = " Registros en la cobertura: " + ", ".join(
                f"{e} ({n})" for e, n in zip(con["Especie"], con[reg])) + "."
        uicn = ", ".join(x if x not in ("Sin dato", "NE", "") else "-" for x in d["IUCN"])
        mads = ", ".join("-" if x in ("No listada", "") else x for x in d["MADS 0126/2024"])
        endem = [e for e, x in zip(d["Especie"], d["Endémica"]) if x != "No listada"]
        exot = [e for e, x in zip(d["Especie"], d["Exótica o invasora"]) if es_exotica(x)]
        if endem:
            endemismo = "Endémica" if len(endem) == len(d) else f"Endémica: {_abrev(endem)}"
        elif exot:
            endemismo = "Exótica" if len(exot) == len(d) else f"Exótica: {_abrev(exot)}"
        else:
            endemismo = "-"
        filas.append({"Especie": _abrev(list(d["Especie"])), "Categoría (UICN / MADS)": f"{uicn} / {mads}",
                      "Endemismo": endemismo, "Presencia esperada": prob,
                      "Justificación": _frase_presencia(prob, desc, nom, pct) + evid})
    return pd.DataFrame(filas)


def tabla_esperada(F, n=40):
    """Fauna con probabilidad alta, ordenada por registros en la cobertura."""
    esp, col = F["esp"], F["col_prob"]
    reg = f"Registros en {F['nombre_obj']}"
    d = esp[esp[col] == "Alta"].sort_values([reg, "Grupo"], ascending=[False, True]).head(n)
    return d[["Grupo", "Especie", "Nombre común", "Hábitat típico", reg, "Justificación"]]


# ═════════════════════════════════════════════════════════════════════════════
# Excel
# ═════════════════════════════════════════════════════════════════════════════
def tablas_plan(res, objetivos, F=None):
    """
    Tablas del AEE que van en el PCCB, con la numeración del plan, para el Excel del plan de compensación:
    {"fauna": [(título, df), ...], "medidas": (título, df) | None, "perdida": (título, df) | None}.
    """
    out = {"fauna": [], "medidas": None, "perdida": None, "coberturas10m": []}
    t10, tc = tabla_coberturas_10m(res), tabla_control_10m(res, objetivos)
    if not t10.empty:
        out["coberturas10m"] = [
            ("Coberturas a detalle del AEE (ESA WorldCover 10 m homologado a CLC nivel 2)", t10),
            *([("Control frente al IDEAM 1:100.000", tc)] if not tc.empty else []),
            ("Homologación ESA WorldCover → CORINE Land Cover Colombia", aee.tabla_homologacion_clc()),
        ]
    if F:
        esp, col, nom = F["esp"], F["col_prob"], F["nombre_obj"].lower()
        te = tabla_esperada(F, 40)
        out["fauna"] = [
            ("Tabla 12. Composición de la fauna registrada en el AEE por grupo taxonómico",
             resumen_grupos(esp, F["areas"])),
            (f"Tabla 13. Especies por probabilidad de presencia en {nom}", af.resumen_probabilidad(esp, col)),
            ("Tabla 14. Especies de fauna de interés para la conservación en el AEE", tabla_interes_agrupada(F)),
            (f"Tabla 15. Especies con probabilidad alta de presencia en {nom} ({len(te)} con más registros)", te),
        ]
    tm = _medidas_rangos(res)
    if not tm.empty:
        out["medidas"] = ("Tabla 20. Área del AEE según la medida que admite su cobertura", tm)
    tp = _perdida_rangos(res)
    if not tp.empty:
        out["perdida"] = (f"Tabla 22. Pérdida de bosque (dosel > {aee_cambio.TREECOVER_UMBRAL} % en 2000) dentro del "
                          "AEE por periodo", tp)
    return out


def excel_fauna(F):
    """Un solo Excel de respaldo: la fauna potencial completa, los registros de GBIF y sus conjuntos de datos."""
    from openpyxl.styles import Alignment, Font, PatternFill
    esp, col = F["esp"], F["col_prob"]
    hojas = {"Fauna potencial": af.ordenar_por_probabilidad(esp, col)[columnas_especies(F)],
             "Registros GBIF": F["pts_cob"].drop(columns=["speciesKey", "geometry"], errors="ignore"),
             "Fuentes GBIF": F["fuentes"]}
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for nombre, df in hojas.items():
            hoja = nombre[:31]
            df.to_excel(w, sheet_name=hoja, index=False)
            ws = w.sheets[hoja]
            ws.freeze_panes = "A2"
            for c in ws[1]:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor=MORADO.lstrip("#"))
                c.alignment = Alignment(wrap_text=True, vertical="center")
            for colu in ws.columns:
                largo = max(len(str(c.value or "")) for c in colu[:300])
                ws.column_dimensions[colu[0].column_letter].width = min(max(largo + 2, 10), 70)
    return buf.getvalue()


def _frases_cruce(res, r, objetivos):
    matriz, resumen = res.get("cruce", {}).get(r, (pd.DataFrame(), pd.DataFrame()))
    if resumen.empty:
        return []
    tot = resumen["Área IDEAM (ha)"].sum()
    conc = resumen["Concuerda a 10 m (ha)"].sum()
    frases = [f"En el AEE del {r.lower()}, la cobertura a 10 m (ESA WorldCover 2021) concuerda con la del IDEAM "
              f"1:100.000 en {_fmt(conc, 0)} de {_fmt(tot, 0)} ha ({_fmt(conc / tot * 100 if tot else 0)} %)."]
    tipos_obj = {aee.tipo_cobertura(o) for o in objetivos}
    filas = resumen[resumen["Tipo de cobertura IDEAM"].isin(tipos_obj)] if tipos_obj else resumen.head(0)
    for _, f in pd.concat([filas, resumen.drop(filas.index).head(2)]).iterrows():
        clases = [c for c in resumen.columns if c in {n for n, _ in aee.CLASES_10M.values()}]
        reparto = sorted(((f[c], c) for c in clases if f[c] > 0), reverse=True)[:3]
        txt = ", ".join(f"{c.lower()} {_fmt(v / f['Área IDEAM (ha)'] * 100 if f['Área IDEAM (ha)'] else 0)} %"
                        for v, c in reparto)
        frases.append(f"De las {_fmt(f['Área IDEAM (ha)'], 0)} ha de {f['Tipo de cobertura IDEAM'].lower()} "
                      f"del IDEAM, a 10 m se ven: {txt}.")
    return frases


def texto_sugerido(res, objetivos, F=None, atc_por_rango=None):
    """Párrafos de apoyo para redactar el PCCB (para copiar y ajustar)."""
    u = res["ubic"]
    nom = " y ".join(objetivos).lower() if objetivos else "la cobertura objetivo"
    filas = []

    def add(seccion, texto):
        filas.append({"Sección": seccion, "Texto sugerido": texto})

    rangos = "; ".join(f"{r} ({nombre_area(res, r)}): {_fmt(z['ha'], 0)} ha" for r, z in res["zonas"].items())
    add("Área de influencia y AEE",
        f"El área de influencia del proyecto corresponde al municipio de {u['municipio']} ({u['departamento']}). "
        f"Según el Mapa de Ecosistemas (IDEAM et al., 2017), el proyecto está en el {u['bioma']}, en la subzona "
        f"hidrográfica {u['szh']} y la zona hidrográfica {u['zh']}. El área ecológicamente equivalente (AEE) se "
        f"delimitó por rangos geográficos según el Manual de Compensaciones (Res. 0305 de 2026): {rangos}.")
    for r, z in res["zonas"].items():
        t = z["tabla"]
        if t.empty:
            continue
        top = ", ".join(f"{c['Cobertura'].lower()} ({_fmt(c['% del AEE'])} %)" for _, c in t.head(3).iterrows())
        obj = aee.coberturas_objetivo(z, objetivos)
        ha_obj = float(obj["ha"].sum()) if not obj.empty else 0.0
        add(f"Coberturas del AEE · {r}",
            f"En el AEE del {r.lower()} predominan {top}. La cobertura que se compensa ({nom}) ocupa "
            f"{_fmt(ha_obj, 0)} ha ({_fmt(ha_obj / z['ha'] * 100 if z['ha'] else 0)} % del AEE).")
        fr = _frases_cruce(res, r, objetivos)
        if fr:
            add(f"IDEAM frente a 10 m · {r}",
                " ".join(fr) + " La cartografía oficial para el plan es la del IDEAM (1:100.000, metodología "
                "Corine Land Cover); la de 10 m se usa como apoyo para ver dentro de cada polígono dónde hay "
                "árboles, arbustos o pastos que esa escala no separa, y para priorizar predios.")
        c = res.get("cambio", {}).get(r)
        if c:
            add(f"Pérdida de bosque y cambio · {r}", " ".join(aee_cambio.resumen_texto(z, c)) +
                " La tasa de pérdida de Hansen es la misma fuente usada para la tasa BAU de la adicionalidad.")
    if atc_por_rango:
        add("Área a compensar",
            "Área total a compensar (ATC) por rango: " + "; ".join(
                f"{r} {_fmt(v, 2)} ha" for r, v in atc_por_rango.items() if v is not None) + ".")
    if F:
        esp, col = F["esp"], F["col_prob"]
        vc = esp[col].value_counts()
        add("Fauna potencial",
            f"Con registros de GBIF se identificaron {len(esp)} especies de fauna en el AEE; para {nom}, "
            f"{int(vc.get('Alta', 0))} tienen probabilidad alta de presencia, {int(vc.get('Media', 0))} media y "
            f"{int(vc.get('Baja', 0))} baja. " + " ".join(texto_metodo_fauna(res, F)[:2]))
    add("Selección del predio",
        f"Se recomienda buscar el predio dentro del AEE del Rango 1 y, si no es posible, del Rango 2, en {nom}, "
        "preferiblemente donde la cobertura a 10 m confirma pastos (sitios de restauración activa) y cerca de "
        "parches de bosque o vegetación secundaria que faciliten la conectividad. Verificar en campo la "
        "cobertura antes de definir el diseño de la siembra.")
    return pd.DataFrame(filas)


# ═════════════════════════════════════════════════════════════════════════════
# Word
# ═════════════════════════════════════════════════════════════════════════════
def _sombrear(celda, hex_color):
    tc = celda._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color.lstrip("#"))
    tc.append(shd)


def _tabla(doc, df, anchos=None, color_col=None, letra=8):
    t = doc.add_table(rows=1, cols=len(df.columns))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for c, nombre in zip(t.rows[0].cells, df.columns):
        c.text = ""
        run = c.paragraphs[0].add_run(str(nombre))
        run.bold = True
        run.font.size = Pt(letra)
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        _sombrear(c, MORADO)
    for fila in df.itertuples(index=False):
        celdas = t.add_row().cells
        for j, (c, v) in enumerate(zip(celdas, fila)):
            if isinstance(v, float):
                v = "" if pd.isna(v) else _fmt(v, 2)
            c.text = ""
            run = c.paragraphs[0].add_run("" if v is None else str(v))
            run.font.size = Pt(letra)
            if color_col is not None and df.columns[j] == color_col and str(v) in COLOR_PROB:
                _sombrear(c, COLOR_PROB[str(v)])
    if anchos:
        for fila in t.rows:
            for c, a in zip(fila.cells, anchos):
                c.width = Inches(a)
    return t


def texto_metodo_fauna(res, F):
    nom = F["nombre_obj"].lower()
    r = F["zona_analisis"]
    diez = (" Además, cada registro se ubicó en el mapa ESA WorldCover 2021 (10 m): solo cuenta como registro "
            f"en {nom} si a 10 m el punto corresponde a una clase compatible (por ejemplo, pastizal o cultivo para "
            "pastos), lo que descarta los registros en parches de árboles que el mapa 1:100.000 no separa."
            ) if F.get("con_10m") else ""
    return [
        "La fauna potencial se construyó con información secundaria de GBIF (Global Biodiversity Information "
        f"Facility), consultada el {_fecha()}, para el AEE de cada rango: "
        + "; ".join(f"{rr}, {nombre_area(res, rr)}" for rr in res["zonas"])
        + f". Se incluyeron {', '.join(g.lower() for g in F['grupos'])}, con registros georreferenciados "
        f"{'desde ' + str(F['anio']) if F['anio'] else 'sin restricción de año'}, sin problemas geoespaciales "
        "reportados, y se excluyeron fósiles y ejemplares en cautiverio.",
        "Para cada especie se registró la categoría nacional de amenaza (Resolución 0126 de 2024 del MADS, lista "
        "oficial publicada en el SiB Colombia), la categoría global (UICN, según GBIF), el apéndice CITES, la "
        "condición migratoria, el endemismo para Colombia y el carácter exótico o invasor. El endemismo combina un "
        "listado de referencia, las listas de distribución de GBIF para Colombia y, para los grupos distintos de "
        "aves, la proporción de registros de GBIF en el país (≥ 97 %, «probable endémica»), y debe verificarse."
        + (" Se incorporaron además las evaluaciones de la Lista Roja de la UICN (categoría global, tendencia "
           "poblacional y descripción del hábitat de cada especie)." if F.get("con_uicn") else ""),
        f"Como no se conoce aún el predio, la probabilidad de presencia se estimó para la cobertura que se va a "
        f"compensar ({nom}) dentro del AEE del {r.lower()} ({nombre_area(res, r)}). Se combinaron dos criterios: "
        "(i) el hábitat típico de la especie (bosque, borde y árboles dispersos, áreas abiertas, acuático o "
        "generalista), asignado por especie, género o familia, y su afinidad con la cobertura; y (ii) los registros "
        f"de GBIF de la especie que caen en los polígonos de {nom} del Mapa de Ecosistemas (IDEAM et al., 2017, "
        "1:100.000). Los registros con incertidumbre mayor a 2 km no se asignaron a ninguna cobertura." + diez
        + (" Cuando la evaluación de la UICN describe que la especie usa áreas abiertas o intervenidas (pasturas, "
           "cultivos, vegetación secundaria), su afinidad con coberturas abiertas sube un nivel; cuando la describe "
           "como dependiente de bosque poco intervenido, la afinidad asignada por familia baja a baja."
           if F.get("con_uicn") else ""),
        "Alta: hábitat afín a la cobertura según la especie o el género (o según la familia, con al menos un "
        "registro en la cobertura), o al menos tres registros en ella que representan 20 % o más de los registros "
        "de la especie en el AEE y no menos de la mitad de la fracción del AEE que ocupa la cobertura (para especies "
        "de bosque o acuáticas se exigen cinco registros y 50 %). Media: hábitat de afinidad intermedia (por "
        "ejemplo, especies de borde que usan árboles dispersos y cercas vivas), familias afines sin registros que "
        "lo confirmen para la especie, o especies de bosque o agua con algún registro en la cobertura. Baja: "
        "especies de bosque o acuáticas sin registros en la cobertura objetivo.",
        "Limitaciones: los registros reflejan el esfuerzo de muestreo y no la abundancia; la ausencia de registros "
        "no demuestra ausencia de la especie. El hábitat por familia es una aproximación y debe revisarlo un "
        "especialista. Estos resultados orientan la selección del predio, el diseño de la siembra y el monitoreo; "
        "no reemplazan la caracterización primaria del área de compensación.",
        *F.get("notas", []),
    ]


def _perdida_rangos(res):
    """Pérdida de bosque Hansen por periodo, una columna por rango, con total (Tabla del plan)."""
    cols = {}
    for r in res["zonas"]:
        c = res.get("cambio", {}).get(r)
        if c:
            cols[r] = aee_cambio.tabla_periodos(c).set_index("Periodo")["Pérdida de bosque (ha)"]
    if not cols:
        return pd.DataFrame()
    t = pd.DataFrame(cols)
    t.loc["Total"] = t.sum()
    return pd.DataFrame([[p, *[_fmt(v, 1) for v in t.loc[p]]] for p in t.index],
                        columns=["Periodo", *[f"Pérdida {r} (ha)" for r in cols]])


_NOMBRE_A_CODIGO = {n: k for k, (n, _) in aee.CLASES_10M.items()}


def _clc_de(nombre_esa):
    """Clase ESA (nombre) → cobertura CLC nivel 2 agrupada (la misma de los polígonos del KMZ)."""
    g = aee.GRUPO_CLC_10M.get(_NOMBRE_A_CODIGO.get(nombre_esa))
    return aee.COBERTURAS_CLC_10M[g][0] if g else nombre_esa


def tabla_coberturas_10m(res):
    """Coberturas a detalle del AEE (ESA 10 m homologado a CLC nivel 2): «ha (%)» por rango."""
    cols = {}
    for r in res["zonas"]:
        t = res.get("detalle_10m", {}).get(r, {}).get("AEE")
        if t is None or t.empty:
            continue
        t = t.assign(clc=t["Clase (10 m)"].map(_clc_de))
        cols[r] = t.groupby("clc")[["Área (ha)", "%"]].sum()
    if not cols:
        return pd.DataFrame()
    orden = [n for n, _ in aee.COBERTURAS_CLC_10M.values()]
    clases = sorted({c for t in cols.values() for c in t.index}, key=lambda c: orden.index(c) if c in orden else 99)
    filas = [[c, *[f"{_fmt(t.loc[c, 'Área (ha)'], 0)} ha ({_fmt(t.loc[c, '%'])} %)" if c in t.index else "—"
                   for t in cols.values()]] for c in clases]
    filas.append(["Total", *[f"{_fmt(t['Área (ha)'].sum(), 0)} ha (100 %)" for t in cols.values()]])
    return pd.DataFrame(filas, columns=["Cobertura CLC (nivel 2)", *cols])


def tabla_control_10m(res, objetivos):
    """Control frente al IDEAM: concordancia y composición a 10 m de la cobertura objetivo, por rango."""
    nom = " y ".join(objetivos).lower() if objetivos else "la cobertura objetivo"
    cols = {}
    for r in res["zonas"]:
        col = {}
        _, resumen = res.get("cruce", {}).get(r, (None, pd.DataFrame()))
        if resumen is not None and not resumen.empty and resumen["Área IDEAM (ha)"].sum():
            col["Concordancia ESA 10 m con el IDEAM 1:100.000"] = (
                f"{_fmt(resumen['Concuerda a 10 m (ha)'].sum() / resumen['Área IDEAM (ha)'].sum() * 100)} %")
        t = res.get("detalle_10m", {}).get(r, {}).get("Cobertura objetivo")
        if t is not None and not t.empty:
            p = t.set_index("Clase (10 m)")["%"]
            for clase, texto in (("Pastizal / pastos", "pastos"), ("Árboles", "árboles"),
                                 ("Arbustal", "arbustal o rastrojo"), ("Cultivos", "cultivos")):
                col[f"Dentro de {nom} del IDEAM: {texto}"] = f"{_fmt(float(p.get(clase, 0)))} %"
        if col:
            cols[r] = col
    if not cols:
        return pd.DataFrame()
    t = pd.DataFrame(cols).fillna("—")
    return t.reset_index().rename(columns={"index": "Indicador"})


def _parrafos_10m(res, objetivos):
    """Texto de la sección de coberturas a detalle."""
    nom = " y ".join(objetivos).lower() if objetivos else "la cobertura objetivo"
    rangos = [r for r in res["zonas"] if res.get("detalle_10m", {}).get(r, {}).get("AEE") is not None]
    if not rangos:
        return []
    salida = [
        "La cobertura oficial del AEE es la del Mapa de Ecosistemas del IDEAM (escala 1:100.000), cuya unidad mínima "
        "cartografiable es de unas 25 ha. Como análisis complementario y más detallado se usó ESA WorldCover 2021 "
        "(Zanaga et al., 2022), un mapa de cobertura de 10 m de resolución (0,01 ha por píxel) con evaluación de "
        "exactitud publicada, homologado a la leyenda CORINE Land Cover adaptada para Colombia hasta el nivel 2 "
        "(Tabla de homologación en el Excel del plan). ESA no separa los niveles 3 y 4 de CLC, por ejemplo el bosque "
        "de galería del bosque denso o la vegetación secundaria, por lo que estas distinciones se mantienen con el "
        "IDEAM."]
    for r in rangos:
        t = res["detalle_10m"][r]["AEE"]
        t = t.assign(clc=t["Clase (10 m)"].map(_clc_de))
        g = t.groupby("clc")["%"].sum().sort_values(ascending=False)
        partes = ", ".join(f"{k[k.index(' ') + 1:].lower()} ({_fmt(v)} %)" for k, v in g.head(4).items())
        frase = f"A 10 m, el AEE del {r.lower()} se compone de {partes}"
        _, resumen = res.get("cruce", {}).get(r, (None, pd.DataFrame()))
        if resumen is not None and not resumen.empty and resumen["Área IDEAM (ha)"].sum():
            frase += (f"; concuerda con el IDEAM en el {_fmt(resumen['Concuerda a 10 m (ha)'].sum() / resumen['Área IDEAM (ha)'].sum() * 100)} "
                      "% del área, lo que respalda su uso como complemento")
        o = res["detalle_10m"][r].get("Cobertura objetivo")
        if o is not None and not o.empty:
            p = o.set_index("Clase (10 m)")["%"]
            frase += (f". Dentro de los polígonos de {nom} del IDEAM, el {_fmt(float(p.get('Árboles', 0)))} % son árboles "
                      f"y el {_fmt(float(p.get('Arbustal', 0)))} % arbustal: cercas vivas, árboles dispersos, relictos y "
                      "rastrojos que la escala 1:100.000 no separa y que funcionan como núcleos para la restauración")
        salida.append(frase + ".")
    salida.append("La delimitación de coberturas del predio de compensación a escala 1:10.000, con verificación en "
                  "campo, se hará en la fase de diagnóstico (fase 0), una vez seleccionado el predio.")
    return salida


def _medidas_rangos(res):
    """Hectáreas del AEE por medida que admite, una columna por rango (Tabla del plan)."""
    cols = {}
    for r, z in res["zonas"].items():
        m = aee.resumen_medidas(z)
        if not m.empty:
            cols[r] = m.set_index("Medida que admite")
    if not cols:
        return pd.DataFrame()
    medidas = list(dict.fromkeys(k for m in cols.values() for k in m.index))
    filas = [[k, *[f"{_fmt(m.loc[k, 'Área (ha)'], 0)} ha ({_fmt(m.loc[k, '% del AEE'])} %)" if k in m.index else "—"
                   for m in cols.values()]] for k in medidas]
    return pd.DataFrame(filas, columns=["Medida que admite la cobertura", *cols])


def _parrafos_seleccion(res, objetivos):
    """Texto del ítem «Análisis de la información y relevancia para la selección de áreas»."""
    nom = " y ".join(objetivos).lower() if objetivos else "la cobertura objetivo"
    rangos = list(res["zonas"])
    partes = []
    for r in rangos:
        z = res["zonas"][r]
        obj = aee.coberturas_objetivo(z, objetivos)
        ha = float(obj["ha"].sum()) if not obj.empty else 0.0
        partes.append(f"{_fmt(ha, 0)} ha ({_fmt(ha / z['ha'] * 100 if z['ha'] else 0)} %) en el {r.lower()}")
    p1 = f"Los {nom} ocupan " + " y ".join(partes) + "."
    z1 = res["zonas"][rangos[0]]
    pct, nat = aee_cambio.natural_ideam(z1)
    if not nat.empty:
        g = nat.groupby("COBERTURA")["ha"].sum().sort_values(ascending=False)
        p1 += (" La cobertura natural es escasa: " + ", ".join(f"{k.lower()} ({_fmt(v, 0)} ha)" for k, v in g.items())
               + f", que juntos suman el {_fmt(pct)} % del AEE del {rangos[0].lower()}. La oferta de hábitat para la "
               "fauna de bosque depende de estos remanentes y de los elementos arbóreos dispersos dentro de los potreros.")
    salida = [p1]
    matriz, resumen = res.get("cruce", {}).get(rangos[0], (pd.DataFrame(), pd.DataFrame()))
    if not resumen.empty:
        tot = resumen["Área IDEAM (ha)"].sum()
        conc = resumen["Concuerda a 10 m (ha)"].sum()
        p2 = (f"La cobertura a 10 m (ESA WorldCover 2021) concuerda con la del IDEAM 1:100.000 en el "
              f"{_fmt(conc / tot * 100 if tot else 0)} % del AEE del {rangos[0].lower()}, pero muestra un detalle que "
              "la escala oficial no separa")
        tipos = {aee.tipo_cobertura(o) for o in objetivos}
        f = resumen[resumen["Tipo de cobertura IDEAM"].isin(tipos)]
        if not f.empty and "Árboles" in f:
            arb, area = float(f["Árboles"].sum()), float(f["Área IDEAM (ha)"].sum())
            p2 += (f": dentro de los polígonos de {nom}, el {_fmt(arb / area * 100 if area else 0)} % "
                   f"({_fmt(arb, 0)} ha) corresponde a árboles, es decir, a cercas vivas, árboles dispersos y "
                   "pequeños relictos")
        b = resumen[resumen["Tipo de cobertura IDEAM"] == "Bosque"]
        if not b.empty and "Pastizal / pastos" in b and float(b["Área IDEAM (ha)"].sum()):
            pas = float(b["Pastizal / pastos"].sum()) / float(b["Área IDEAM (ha)"].sum()) * 100
            p2 += (f". En sentido contrario, el {_fmt(pas)} % de los polígonos de bosque del IDEAM aparece como "
                   "pastizal a 10 m, lo que sugiere claros o pérdida del dosel")
        salida.append(p2 + ".")
    return salida


def word(res, objetivos, mapas, F=None, atc_por_rango=None):
    """
    Solo lo que va en el PCCB, en el orden del plan: mapas de la zonificación por rango, la caracterización
    de fauna (11.2.x), la tabla de medidas por rango (¿Cómo compensar?) y la cobertura natural y la pérdida de
    bosque dentro del AEE (Análisis de adicionalidad). El resto queda en la carpeta de mapas del ZIP.
    """
    doc = Document()
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = Inches(11), Inches(8.5)
    sec.left_margin = sec.right_margin = Inches(0.8)
    doc.styles["Normal"].font.name = "Arial"
    doc.styles["Normal"].font.size = Pt(10)
    nom = " y ".join(objetivos) if objetivos else "la cobertura objetivo"
    n = {"tabla": 0, "figura": 0}
    rangos = list(res["zonas"])

    def titulo_tabla(texto):
        n["tabla"] += 1
        p = doc.add_paragraph()
        p.add_run(f"Tabla {n['tabla']}. ").bold = True
        p.add_run(texto)

    def figura(clave, texto):
        if not mapas.get(clave):
            return
        n["figura"] += 1
        doc.add_picture(io.BytesIO(mapas[clave]), height=Inches(5.5))
        p = doc.add_paragraph()
        p.add_run(f"Figura {n['figura']}. ").bold = True
        p.add_run(texto)

    def guia(texto):
        """Nota para quien redacta (no va en el informe)."""
        p = doc.add_paragraph()
        r_ = p.add_run("Para el plan: " + texto)
        r_.italic = True
        r_.font.size = Pt(8)
        r_.font.color.rgb = RGBColor(0x7B, 0x4C, 0xC9)

    doc.add_heading("Contenido para el PCCB: zonificación, fauna y pérdida de bosque", 0)
    guia(f"generado el {_fecha()}. Cada título es un ítem del plan; copia el contenido en ese ítem. Las notas en "
         "morado no van en el informe y la numeración de tablas y figuras es solo de este documento.")

    # ══ ¿DÓNDE COMPENSAR? › Zonificación potencial ════════════════════════════
    doc.add_heading("¿Dónde compensar? · Zonificación potencial de AEE", 1)
    for r in rangos:
        doc.add_heading(r.upper(), 2)
        figura(f"coberturas {r}", f"Mapa de áreas potenciales para compensación en el {r.lower()}.")

    # ── Coberturas a detalle (10 m) ─────────────────────────────────────────
    t10 = tabla_coberturas_10m(res)
    if not t10.empty:
        doc.add_heading("¿Dónde compensar? · Coberturas a detalle del AEE (complementario)", 1)
        guia("sección nueva del plan; va después de la zonificación potencial. Al insertarla, renumera las tablas y "
             "figuras que siguen.")
        p10 = _parrafos_10m(res, objetivos)
        for p in p10[:-1]:
            doc.add_paragraph(p)
        titulo_tabla("Coberturas a detalle del AEE (ESA WorldCover 10 m, homologado a CLC nivel 2).")
        _tabla(doc, t10, anchos=[3.2] + [2.2] * (len(t10.columns) - 1))
        tc = tabla_control_10m(res, objetivos)
        if not tc.empty:
            titulo_tabla("Concordancia con el IDEAM 1:100.000 y composición a 10 m de la cobertura objetivo.")
            _tabla(doc, tc, anchos=[4.0] + [2.0] * (len(tc.columns) - 1))
        for r in rangos:
            figura(f"10m {r}", f"Coberturas a detalle del AEE del {r.lower()} (ESA WorldCover 10 m, homologado a CLC).")
        doc.add_paragraph(p10[-1])

    # ── Caracterización de fauna ─────────────────────────────────────────────
    if F:
        esp, col, nom_f = F["esp"], F["col_prob"], F["nombre_obj"]
        doc.add_heading("Caracterización de fauna asociada a las AEE del municipio y la subzona hidrográfica", 1)

        doc.add_heading("Fuentes de información y metodología de recopilación", 2)
        metodo = texto_metodo_fauna(res, F)
        for p in metodo[:4]:
            doc.add_paragraph(p)
        if F.get("notas"):
            guia("revisa antes de radicar: " + " ".join(F["notas"]))

        doc.add_heading("Composición de fauna registrada", 2)
        rg = resumen_grupos(esp, F["areas"])
        por_g = ", ".join(f"{int((esp['Grupo'] == g).sum())} {g.lower()}" for g in F["grupos"]
                          if (esp["Grupo"] == g).any())
        por_r = " y ".join(f"{int(rg[c].sum())} en el {c.replace('Especies ', '').replace('AEE ', '').lower()}"
                           for c in rg.columns if c.startswith("Especies "))
        prob = esp[col].value_counts()
        doc.add_paragraph(
            f"En el AEE se registraron {len(esp)} especies de fauna: {por_g}; {por_r}. De ellas, "
            f"{int(prob.get('Alta', 0))} tienen probabilidad alta de presencia en {nom_f.lower()}, "
            f"{int(prob.get('Media', 0))} media y {int(prob.get('Baja', 0))} baja.")
        titulo_tabla("Composición de la fauna registrada en el AEE por grupo taxonómico.")
        _tabla(doc, rg)
        titulo_tabla(f"Especies por probabilidad de presencia en {nom_f.lower()}.")
        _tabla(doc, af.resumen_probabilidad(esp, col))
        figura("fauna", f"Reportes de fauna en el AEE del {F['zona_analisis'].lower()}.")

        doc.add_heading("Especies de interés para la conservación", 2)
        ti = tabla_interes_agrupada(F)
        if ti.empty:
            doc.add_paragraph("No se identificaron especies amenazadas, endémicas ni exóticas en la fauna potencial.")
        else:
            i = af.de_interes(esp)
            amen = i[i["MADS 0126/2024"].isin(("CR", "EN", "VU")) | i["IUCN"].isin(("CR", "EN", "VU"))]
            doc.add_paragraph(
                f"Se identificaron {len(i)} especies de interés por amenaza (MADS o UICN, incluida la categoría Casi "
                f"Amenazada), endemismo o carácter exótico; {len(amen)} están en categoría CR, EN o VU.")
            titulo_tabla("Especies de fauna de interés para la conservación en el AEE.")
            _tabla(doc, ti, anchos=[2.0, 1.3, 1.0, 0.9, 4.2], color_col="Presencia esperada")
            guia("el endemismo sale de listas de referencia y de GBIF; verifícalo antes de radicar.")

        doc.add_heading("Análisis de la información y relevancia para la selección de áreas de compensación", 2)
        for p in _parrafos_seleccion(res, objetivos):
            doc.add_paragraph(p)
        figura(f"concordancia {rangos[0]}", f"Concordancia entre la cobertura del IDEAM 1:100.000 y ESA WorldCover "
                                            f"10 m en el AEE del {rangos[0].lower()}.")
        guia("añade aquí los criterios de selección del predio que se derivan de la fauna.")

        doc.add_heading("Fauna esperada en la cobertura objetivo", 2)
        te = tabla_esperada(F, 40)
        if te.empty:
            doc.add_paragraph(f"Ninguna especie tiene probabilidad alta de usar {nom_f.lower()}.")
        else:
            doc.add_paragraph(
                f"Las especies con probabilidad alta de usar {nom_f.lower()} son, en su mayoría, de áreas abiertas, "
                "generalistas o de borde. Orientan el monitoreo de fauna y la selección de especies vegetales que "
                f"ofrezcan alimento y percha. La tabla presenta las {len(te)} con más registros en la cobertura.")
            titulo_tabla(f"Especies con probabilidad alta de presencia en {nom_f.lower()} ({len(te)} con más "
                         "registros).")
            _tabla(doc, te, anchos=[0.8, 1.6, 1.3, 1.3, 0.8, 3.6])

        doc.add_heading("Especies exóticas e invasoras", 2)
        ex = esp[esp["Exótica o invasora"].map(es_exotica)] if "Exótica o invasora" in esp else esp.head(0)
        if ex.empty:
            doc.add_paragraph("No se registraron especies exóticas o invasoras en el AEE.")
        else:
            lista = "; ".join(f"{e['Especie']}" + (f" ({e['Nombre común']})" if e.get("Nombre común") else "")
                              + f", con probabilidad {str(e[col]).lower()} en {nom_f.lower()}"
                              for _, e in ex.iterrows())
            doc.add_paragraph(f"En el AEE se registraron {len(ex)} especies exóticas o potencialmente invasoras: "
                              f"{lista}. Conviene registrarlas en el monitoreo para separar su presencia de la "
                              "fauna nativa.")

    # ══ ¿CÓMO COMPENSAR? › Zonificación de las acciones ═══════════════════════
    tm = _medidas_rangos(res)
    if not tm.empty:
        doc.add_heading("¿Cómo compensar? · Zonificación de las acciones de compensación", 1)
        titulo_tabla("Área del AEE según la medida que admite su cobertura.")
        _tabla(doc, tm)

    # ══ ANÁLISIS DE ADICIONALIDAD › Cobertura natural y pérdida de bosque ══════
    tp = _perdida_rangos(res)
    if not tp.empty:
        doc.add_heading("Análisis de adicionalidad · Cobertura natural y pérdida de bosque dentro del AEE", 1)
        nat = [f"el {_fmt(aee_cambio.natural_ideam(res['zonas'][r])[0])} % del AEE del {r.lower()}" for r in rangos]
        doc.add_paragraph(
            "Según el Mapa de Ecosistemas del IDEAM (1:100.000), conserva cobertura natural (bosque, arbustal, "
            "herbazal o vegetación secundaria) " + " y ".join(nat) + ".")
        perd = []
        for r in rangos:
            per = aee_cambio.tabla_periodos(res["cambio"][r]) if res.get("cambio", {}).get(r) else pd.DataFrame()
            if not per.empty:
                v = per["Pérdida de bosque (ha)"]
                perd.append(f"{_fmt(float(v.sum()), 0)} ha en el {r.lower()} ({_fmt(v.iloc[-1], 0)} ha en "
                            f"{per['Periodo'].iloc[-1]})")
        primero, ultimo = tp["Periodo"].iloc[0], tp["Periodo"].iloc[-2]
        doc.add_paragraph(
            f"Dentro del AEE, Hansen et al. (2013) registra la pérdida de " + " y ".join(perd) + f" entre "
            f"{primero[:4]} y {ultimo[-4:]}. La pérdida fue mayor en el primer quinquenio y ha disminuido, en parte "
            "porque queda menos bosque por perder; aun así continúa, y sin intervención los remanentes siguen "
            "expuestos a esta presión. Hansen cuenta como bosque todo píxel de 30 m con más del "
            f"{aee_cambio.TREECOVER_UMBRAL} % de dosel en 2000, incluidos los árboles de los potreros; por eso su "
            "área no se compara con la del IDEAM y se usa para la tendencia.")
        titulo_tabla(f"Pérdida de bosque (dosel > {aee_cambio.TREECOVER_UMBRAL} % en 2000) dentro del AEE por "
                     "periodo.")
        _tabla(doc, tp, anchos=[2.0] + [1.8] * (len(tp.columns) - 1))
        figura(f"hansen {rangos[0]}", f"Bosque en 2000 y pérdida de bosque por periodo (Hansen) en el AEE del "
                                      f"{rangos[0].lower()}.")

    doc.add_heading("Bibliografía", 1)
    for f in [
        "IDEAM, IAvH, Invemar, SINCHI, IIAP, PNN e IGAC (2017). Mapa de Ecosistemas Continentales, Costeros y "
        "Marinos de Colombia, escala 1:100.000.",
        "Zanaga, D. et al. (2022). ESA WorldCover 10 m 2021 v200. https://doi.org/10.5281/zenodo.7254221",
        *(["Hansen, M. C. et al. (2013). High-resolution global maps of 21st-century forest cover change. "
           "Science 342: 850-853. https://doi.org/10.1126/science.1244693"] if res.get("cambio") else []),
        "Ministerio de Ambiente y Desarrollo Sostenible (2024). Lista de especies silvestres amenazadas, Resolución "
        "0126 de 2024. SiB Colombia. https://doi.org/10.15472/frowz3",
        f"GBIF.org ({_fecha()}). Registros de ocurrencia consultados mediante la API de GBIF.",
        *(["IUCN. The IUCN Red List of Threatened Species. https://www.iucnredlist.org (evaluaciones descargadas "
           "por el usuario)."] if F and F.get("con_uicn") else []),
    ]:
        doc.add_paragraph(f, style="List Bullet")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ═════════════════════════════════════════════════════════════════════════════
# ZIP con todo
# ═════════════════════════════════════════════════════════════════════════════
def zip_todo(res, objetivos, F=None, mapas=None, atc_por_rango=None, extras=None, base=None):
    """
    ZIP con el Word (solo lo que va en el PCCB), el Excel de especies y GBIF, el KMZ y las figuras del plan.
    Las tablas del AEE van en el Excel del plan de compensación, que se agrega desde la pestaña Exportar.
    `extras`: {nombre_archivo: bytes} que se agregan tal cual (p. ej. el Excel del plan).
    """
    mapas = mapas if mapas is not None else todos_los_mapas(res, F, objetivos)
    base = base or f"AEE_fauna_{res['ubic']['municipio']}".replace(" ", "_")
    archivos = dict(extras or {})
    if F:
        archivos["Especies_y_GBIF.xlsx"] = excel_fauna(F)
    archivos[f"{base}.docx"] = word(res, objetivos, mapas, F, atc_por_rango)
    archivos[f"{base}.kmz"] = kmz(res, objetivos, F)
    for nombre, img in mapas.items():
        if img:
            archivos[f"mapas/{nombre.replace(' ', '_')}.{extension(img)}"] = img
    leeme = [
        f"AEE, coberturas y fauna · {res['ubic']['municipio']} ({res['ubic']['departamento']})",
        f"Generado el {_fecha()} con la app de Planes de Compensación Biótica de Unergy.", "",
        f"Bioma: {res['ubic']['bioma']} · SZH: {res['ubic']['szh']} · ZH: {res['ubic']['zh']}",
        f"Cobertura objetivo: {' y '.join(objetivos) or '-'}", "",
        "Contenido:", *[f"  {n}" for n in sorted(archivos)], "",
        "El KMZ trae: proyecto, municipio (área de influencia), subzona y zona hidrográfica, el AEE de cada rango "
        "con sus coberturas, la cobertura objetivo, la imagen a 10 m (apagada) y los registros de GBIF por grupo, "
        "con las especies de interés aparte.",
    ]
    archivos["LEEME.txt"] = "\n".join(leeme).encode("utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for nombre, datos in archivos.items():
            zf.writestr(nombre, datos)
    return buf.getvalue()


def agregar_al_zip(zip_bytes, extras):
    """Copia de un ZIP con archivos adicionales {nombre: bytes}."""
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as origen, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in origen.infolist():
            if item.filename not in extras:
                zf.writestr(item, origen.read(item.filename))
        for nombre, datos in extras.items():
            zf.writestr(nombre, datos)
    return buf.getvalue()
