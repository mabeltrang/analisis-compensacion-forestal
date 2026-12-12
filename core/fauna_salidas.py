# -*- coding: utf-8 -*-
"""Mapas, Excel y Word del módulo de fauna secundaria."""
import io
import datetime as dt
from html import escape

import folium
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.shared import Inches, Pt
from shapely.geometry import mapping

from core.fauna_secundaria import COLORES, amenazadas, area_ha, resumen

BORDES = ["#d62728", "#6a3d9a"]
SATELITE = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"


def mapa_interactivo(areas, esp, pts):
    union = list(areas.values())
    minx = min(g.bounds[0] for g in union); miny = min(g.bounds[1] for g in union)
    maxx = max(g.bounds[2] for g in union); maxy = max(g.bounds[3] for g in union)
    m = folium.Map(control_scale=True)
    folium.TileLayer(SATELITE, attr="Esri", name="Satélite").add_to(m)
    folium.TileLayer("OpenStreetMap", name="Calles").add_to(m)
    for (nombre, g), color in zip(areas.items(), BORDES):
        folium.GeoJson(mapping(g), name=nombre,
                       style_function=lambda _, c=color: {"color": c, "weight": 3, "fillOpacity": 0}).add_to(m)
    if not pts.empty:
        amen = set(amenazadas(esp)["Especie"])
        for grupo, d in pts.groupby("grupo"):
            capa = folium.FeatureGroup(name=grupo).add_to(m)
            for r in d.itertuples():
                folium.CircleMarker(
                    [r.lat, r.lon], radius=6 if r.especie in amen else 3,
                    color="#d62728" if r.especie in amen else COLORES[grupo],
                    fill=True, fill_color=COLORES[grupo], fill_opacity=0.8, weight=2,
                    popup=escape(f"{r.especie} ({'' if pd.isna(r.anio) else int(r.anio)})"),
                ).add_to(capa)
    folium.LayerControl(collapsed=False).add_to(m)
    m.fit_bounds([[miny, minx], [maxy, maxx]])
    return m


def mapa_png(nombre, geom, pts, titulo):
    """Mapa estático para el informe."""
    fig, ax = plt.subplots(figsize=(8, 7), dpi=200)
    for p in getattr(geom, "geoms", [geom]):
        ax.plot(*p.exterior.xy, color="#d62728", lw=1.6)
    for grupo, d in (pts.groupby("grupo") if not pts.empty else []):
        ax.scatter(d["lon"], d["lat"], s=14, color=COLORES[grupo], label=grupo,
                   edgecolors="white", linewidths=0.4, zorder=3)
    minx, miny, maxx, maxy = geom.bounds
    margen = max(maxx - minx, maxy - miny) * 0.08
    ax.set_xlim(minx - margen, maxx + margen)
    ax.set_ylim(miny - margen, maxy + margen)
    ax.set_aspect("equal")
    try:
        import contextily as cx
        cx.add_basemap(ax, crs="EPSG:4326", source=cx.providers.Esri.WorldImagery, attribution_size=5)
    except Exception:
        ax.grid(alpha=0.3)   # sin internet para el fondo: mapa con cuadrícula
    ax.set_title(titulo, fontsize=10)
    ax.tick_params(labelsize=6)
    ax.ticklabel_format(useOffset=False, style="plain")
    ax.annotate("N", xy=(0.95, 0.95), xytext=(0.95, 0.85), xycoords="axes fraction",
                ha="center", color="black", fontweight="bold",
                bbox=dict(fc="white", ec="none", pad=1), arrowprops=dict(arrowstyle="->"))
    if ax.get_legend_handles_labels()[0]:
        ax.legend(fontsize=7, loc="lower left")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def mapas_informe(areas, esp, pts):
    salida = {}
    amen = set(amenazadas(esp)["Especie"])
    for nombre, geom in areas.items():
        d = pts[pts["area"] == nombre] if not pts.empty else pts
        # un registro puede caer en las dos áreas y quedar asignado a una sola
        if not pts.empty:
            from shapely.geometry import Point
            from shapely.prepared import prep
            dentro = prep(geom.buffer(0.0005))
            d = pts[[dentro.contains(Point(x, y)) for x, y in zip(pts["lon"], pts["lat"])]]
        salida[f"Registros de fauna - {nombre}"] = mapa_png(nombre, geom, d, f"Registros GBIF - {nombre}")
        if not d.empty and d["especie"].isin(amen).any():
            salida[f"Especies amenazadas - {nombre}"] = mapa_png(
                nombre, geom, d[d["especie"].isin(amen)], f"Especies amenazadas - {nombre}")
    return salida


def texto_metodo(areas, anio_desde, notas, coberturas=(), con_uicn=False):
    areas_txt = "; ".join(f"{n} ({area_ha(g):,.1f} ha)" for n, g in areas.items())
    periodo = f"desde {int(anio_desde)}" if anio_desde else "sin restricción de año"
    parrafos = [
        f"La caracterización preliminar de fauna se elaboró con información secundaria consultada "
        f"en la API de GBIF (Global Biodiversity Information Facility) el {dt.date.today():%d/%m/%Y}, "
        f"para las siguientes áreas: {areas_txt}. Se incluyeron aves, mamíferos, reptiles o anfibios "
        f"según la selección, con registros georreferenciados {periodo}, sin problemas geoespaciales "
        f"reportados, y se excluyeron fósiles y ejemplares vivos en cautiverio.",
        "La categoría nacional de amenaza corresponde a la Resolución 0126 de 2024; la categoría global, "
        "a la UICN según la publica GBIF. El apéndice CITES, la condición migratoria y el endemismo se "
        "asignaron con listados de referencia; para los grupos distintos de aves se marca además como «probable "
        "endémica» la especie con el 97 % o más de sus registros de GBIF en Colombia. El endemismo debe verificarse.",
        "Limitaciones: los registros reflejan dónde y cuánto se ha muestreado. La ausencia de una especie "
        "no demuestra que no esté en el área, y el número de registros no mide abundancia. Estos resultados "
        "no reemplazan la información primaria, que deberá levantarse cuando se definan las áreas o predios.",
    ]
    if con_uicn:
        parrafos.insert(2, "El hábitat, las amenazas, la población y la tendencia provienen de las evaluaciones de la "
            "Lista Roja de la UICN (descargas oficiales; texto original en inglés). La probabilidad de presencia es: "
            "con registros en el área; probable o poco probable según coincida el hábitat descrito con las coberturas "
            f"presentes ({', '.join(coberturas) or 'no indicadas'}). La atención es alta para especies amenazadas o "
            "endémicas con presencia registrada o probable; media para otras amenazadas o endémicas, y para especies "
            "presentes con CITES, migración o amenazas de riesgo alto. La asignación es automática por palabras clave, "
            "no considera altitud y debe revisarla un especialista.")
    return parrafos + notas


def excel(esp, pts, fuentes, areas, metodo, fichas=None):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        hojas = {"Resumen": resumen(esp, areas), "Especies": esp, "Amenazadas": amenazadas(esp),
                 "Registros (muestra)": pts, "Fuentes": fuentes,
                 "Método": pd.DataFrame({"Texto": metodo})}
        if fichas is not None and not fichas.empty:
            hojas["Fichas UICN"] = fichas
        for nombre, df in hojas.items():
            df.to_excel(w, sheet_name=nombre, index=False)
            ws = w.sheets[nombre]
            ws.freeze_panes = "A2"
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = min(
                    max(len(str(c.value or "")) for c in col) + 2, 60)
    return buf.getvalue()


def _tabla(doc, df):
    t = doc.add_table(rows=1, cols=len(df.columns), style="Light Grid Accent 1")
    for c, nombre in zip(t.rows[0].cells, df.columns):
        c.text = str(nombre)
    for fila in df.itertuples(index=False):
        for c, v in zip(t.add_row().cells, fila):
            c.text = str(v)


def word(esp, fuentes, areas, metodo, mapas, fichas=None):
    doc = Document()
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = Inches(11), Inches(8.5)
    sec.left_margin = sec.right_margin = Inches(0.7)
    doc.styles["Normal"].font.size = Pt(9)
    doc.add_heading("Caracterización preliminar de fauna con información secundaria", 1)
    doc.add_heading("Método y alcance", 2)
    for p in metodo:
        doc.add_paragraph(p)
    doc.add_heading("Resumen por grupo", 2)
    _tabla(doc, resumen(esp, areas))
    doc.add_heading("Mapas", 2)
    for titulo, png in mapas.items():
        doc.add_picture(io.BytesIO(png), height=Inches(5.2))
        doc.add_paragraph(titulo)
    cols = ["Grupo", "Especie", "Nombre común", *[c for c in esp.columns if c.startswith("Registros")],
            "MADS 0126/2024", "IUCN", "CITES", "Migratoria", "Endémica", "Exótica o invasora"]
    cols += [c for c in ("Probabilidad de presencia", "Atención") if c in esp.columns]
    doc.add_heading("Especies amenazadas", 2)
    a = amenazadas(esp)
    if a.empty:
        doc.add_paragraph("No se identificaron especies en categoría CR, EN o VU entre los registros consultados.")
    else:
        _tabla(doc, a[cols])
    from core.fauna_secundaria import es_exotica
    exoticas = esp[esp["Exótica o invasora"].map(es_exotica)]
    if not exoticas.empty:
        doc.add_heading("Especies exóticas e invasoras", 2)
        _tabla(doc, exoticas[["Grupo", "Especie", "Exótica o invasora"]])
    if fichas is not None and not fichas.empty:
        doc.add_heading("Fichas de especies que requieren atención", 2)
        for f in fichas.to_dict("records"):
            doc.add_heading(f"{f['Especie']} {f['Nombre común']}".strip(), 3)
            doc.add_paragraph(f"Atención {f['Atención'].lower()}. {f['Probabilidad de presencia']}. "
                              f"MADS: {f['MADS']}. UICN: {f['UICN']} (evaluación {f['Año evaluación UICN']}).")
            for campo in ("Hábitat", "Amenazas", "Relación con el proyecto"):
                if f[campo]:
                    texto = f[campo] if len(f[campo]) <= 900 else f[campo][:900].rsplit(" ", 1)[0] + " [...]"
                    p = doc.add_paragraph()
                    p.add_run(f"{campo}: ").bold = True
                    p.add_run(texto)
    doc.add_heading("Fuentes de los registros", 2)
    _tabla(doc, fuentes)
    doc.add_heading("Anexo. Listado completo de especies", 2)
    _tabla(doc, esp[cols])
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
