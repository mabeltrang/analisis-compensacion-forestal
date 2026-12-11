# -*- coding: utf-8 -*-
"""KMZ, mapas, Excel y Word de la zonificación del AEE, sus coberturas y su fauna."""
import io
import zipfile
import datetime as dt
from html import escape

import folium
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
import pandas as pd
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from shapely.geometry import mapping

from core import aee
from core import aee_fauna as af
from core.fauna_secundaria import COLORES as COLORES_GRUPO, resumen as resumen_grupos

MORADO = "#5B2C83"
ROJO = "#d62728"
COLOR_PROB = {"Alta": "#1a9850", "Media": "#fdae61", "Baja": "#bdbdbd"}


# ═════════════════════════════════════════════════════════════════════════════
# KMZ
# ═════════════════════════════════════════════════════════════════════════════
def _kml_color(hex_rgb, alfa):
    h = hex_rgb.lstrip("#")
    return f"{alfa:02x}{h[4:6]}{h[2:4]}{h[0:2]}"


def _anillo(coords):
    return " ".join(f"{x:.6f},{y:.6f},0" for x, y, *_ in coords)


def _poligonos_kml(geom):
    partes = []
    for p in aee_partes(geom):
        huecos = "".join(f"<innerBoundaryIs><LinearRing><coordinates>{_anillo(i.coords)}</coordinates>"
                         f"</LinearRing></innerBoundaryIs>" for i in p.interiors)
        partes.append(f"<Polygon><tessellate>1</tessellate><outerBoundaryIs><LinearRing><coordinates>"
                      f"{_anillo(p.exterior.coords)}</coordinates></LinearRing></outerBoundaryIs>{huecos}</Polygon>")
    if not partes:
        return ""
    return partes[0] if len(partes) == 1 else "<MultiGeometry>" + "".join(partes) + "</MultiGeometry>"


def aee_partes(geom):
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    return [p for g in getattr(geom, "geoms", []) for p in aee_partes(g)]


def _placemark(nombre, geom, estilo, descripcion=""):
    cuerpo = _poligonos_kml(geom)
    if not cuerpo:
        return ""
    return (f"<Placemark><name>{escape(nombre)}</name><styleUrl>#{estilo}</styleUrl>"
            f"<description><![CDATA[{descripcion}]]></description>{cuerpo}</Placemark>")


def kmz(proyecto, ubic, zonas, objetivos=(), registros=None):
    """
    KMZ con: proyecto, y por rango una carpeta con el límite de la unidad, el AEE
    (Bioma × unidad), las coberturas por tipo y la cobertura objetivo resaltada.
    `registros`: DataFrame opcional de registros en la cobertura objetivo.
    """
    estilos = [
        f'<Style id="proyecto"><LineStyle><color>{_kml_color("#ffff00", 255)}</color><width>3</width></LineStyle>'
        f'<PolyStyle><color>{_kml_color("#ffff00", 90)}</color></PolyStyle></Style>',
        f'<Style id="unidad"><LineStyle><color>{_kml_color("#000000", 255)}</color><width>2</width></LineStyle>'
        f'<PolyStyle><fill>0</fill></PolyStyle></Style>',
        f'<Style id="aee"><LineStyle><color>{_kml_color(MORADO, 255)}</color><width>2</width></LineStyle>'
        f'<PolyStyle><fill>0</fill></PolyStyle></Style>',
        f'<Style id="objetivo"><LineStyle><color>{_kml_color(ROJO, 255)}</color><width>2</width></LineStyle>'
        f'<PolyStyle><color>{_kml_color(ROJO, 110)}</color></PolyStyle></Style>',
        f'<Style id="punto"><IconStyle><color>{_kml_color("#ffffff", 255)}</color><scale>0.6</scale>'
        f'<Icon><href>http://maps.google.com/mapfiles/kml/shapes/shaded_dot.png</href></Icon></IconStyle></Style>',
    ]
    for i, (tipo, color) in enumerate(aee.COLORES_TIPO.items()):
        estilos.append(f'<Style id="t{i}"><LineStyle><color>{_kml_color(color, 255)}</color><width>0.5</width>'
                       f'</LineStyle><PolyStyle><color>{_kml_color(color, 170)}</color></PolyStyle></Style>')
    id_tipo = {t: f"t{i}" for i, t in enumerate(aee.COLORES_TIPO)}

    partes = [f"<Folder><name>Proyecto</name>{_placemark('Polígono del proyecto', proyecto, 'proyecto')}</Folder>"]
    for rango, z in zonas.items():
        inc = aee.RANGOS[rango]["incremento"]
        desc_aee = (f"{escape(ubic['bioma'])} dentro de {escape(z['unidad'])}<br>"
                    f"Área AEE: {_fmt(z['ha'])} ha · incremento del factor: {inc}")
        carpeta = [_placemark(z["unidad"], z["geom_unidad"], "unidad"),
                   _placemark(f"AEE {rango}", z["geom"], "aee", desc_aee)]
        cob = z["coberturas"]
        sub = []
        for r in cob.sort_values("ha", ascending=False).itertuples(index=False):
            medida = aee.MEDIDA_POR_TIPO.get(r.Tipo, aee.MEDIDA_POR_TIPO["Otras"])[0]
            sub.append(_placemark(r.COBERTURA, r.geometry, id_tipo.get(r.Tipo, id_tipo["Otras"]),
                                  f"{escape(r.COBERTURA)}<br>Tipo: {escape(r.Tipo)}<br>"
                                  f"Grado de transformación: {escape(str(r.GRADO_TRAN))}<br>"
                                  f"Área: {_fmt(r.ha, 2)} ha<br>Medida que admite: {escape(medida)}"))
        carpeta.append(f"<Folder><name>Coberturas</name><open>0</open>{''.join(sub)}</Folder>")
        obj = aee.coberturas_objetivo(z, objetivos)
        if not obj.empty:
            nombre = " + ".join(objetivos)
            carpeta.append("<Folder><name>AEE en " + escape(nombre) + "</name>" + "".join(
                _placemark(r.COBERTURA, r.geometry, "objetivo", f"{_fmt(r.ha, 2)} ha")
                for r in obj.itertuples(index=False)) + "</Folder>")
        partes.append(f"<Folder><name>{escape(rango)} · {escape(z['unidad'])}</name><open>0</open>"
                      + "".join(carpeta) + "</Folder>")
    if registros is not None and not registros.empty:
        pm = "".join(
            f"<Placemark><name>{escape(str(r.Especie))}</name><styleUrl>#punto</styleUrl>"
            f"<description>{escape(str(r.Grupo))} · {escape(str(r.COBERTURA))} · "
            f"{'' if pd.isna(r.anio) else int(r.anio)} · gbifID {r.gbifID}</description>"
            f"<Point><coordinates>{r.lon:.6f},{r.lat:.6f},0</coordinates></Point></Placemark>"
            for r in registros.itertuples(index=False))
        partes.append(f"<Folder><name>Registros GBIF en la cobertura objetivo</name><open>0</open>{pm}</Folder>")
    doc = ('<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
           f"<name>AEE {escape(ubic['municipio'])} - {escape(ubic['bioma'])}</name>" + "".join(estilos)
           + "".join(partes) + "</Document></kml>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("doc.kml", doc.encode("utf-8"))
    return buf.getvalue()


# ═════════════════════════════════════════════════════════════════════════════
# Mapas
# ═════════════════════════════════════════════════════════════════════════════
def _decorar(ax, bounds, titulo, fondo=True):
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
    ax.set_title(titulo, fontsize=10, fontweight="bold")
    ax.tick_params(labelsize=6)
    ax.ticklabel_format(useOffset=False, style="plain")
    ax.set_xlabel("Longitud (°)", fontsize=7)
    ax.set_ylabel("Latitud (°)", fontsize=7)
    ax.annotate("N", xy=(0.95, 0.96), xytext=(0.95, 0.86), xycoords="axes fraction", ha="center",
                fontweight="bold", bbox=dict(fc="white", ec="none", pad=1), arrowprops=dict(arrowstyle="->"))
    # Barra de escala aproximada (1° lon ≈ 111 km · cos(lat))
    import math
    lat = (miny + maxy) / 2
    ancho_km = (maxx - minx) * 111.32 * math.cos(math.radians(lat))
    paso = next((p for p in (1, 2, 5, 10, 20, 25, 50, 100, 200) if p >= ancho_km / 5), 200)
    largo = paso / (111.32 * math.cos(math.radians(lat)))
    x0, y0 = minx, miny - m * 0.5
    ax.plot([x0, x0 + largo], [y0, y0], color="black", lw=3, solid_capstyle="butt", zorder=5)
    ax.text(x0 + largo / 2, y0 + m * 0.25, f"{paso} km", ha="center", fontsize=7, zorder=5,
            bbox=dict(fc="white", ec="none", alpha=0.7, pad=0.5))


def _guardar(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=200)
    plt.close(fig)
    return buf.getvalue()


def mapa_zona(proyecto, ubic, z, objetivos=(), fondo=True):
    """Mapa del AEE de un rango con las coberturas por tipo y la cobertura objetivo."""
    fig, ax = plt.subplots(figsize=(8.5, 7.5))
    cob = z["coberturas"]
    tipos = []
    if not cob.empty:
        for tipo, d in cob.groupby("Tipo"):
            d.plot(ax=ax, color=aee.COLORES_TIPO.get(tipo, "#bdbdbd"), linewidth=0, alpha=0.9, zorder=2)
            tipos.append(tipo)
        obj = aee.coberturas_objetivo(z, objetivos)
        if not obj.empty:
            obj.plot(ax=ax, facecolor="none", edgecolor=ROJO, linewidth=0.6, hatch="////", zorder=3)
    import geopandas as gpd
    gpd.GeoSeries([z["geom_unidad"]], crs=4326).boundary.plot(ax=ax, color="black", lw=1.2, ls="--", zorder=4)
    c = proyecto.centroid
    ax.plot(c.x, c.y, marker="*", color="#ffd400", markersize=16, markeredgecolor="black", zorder=6)
    leyenda = [Patch(color=aee.COLORES_TIPO.get(t, "#bdbdbd"), label=t) for t in sorted(tipos)]
    if objetivos:
        leyenda.append(Patch(facecolor="none", edgecolor=ROJO, hatch="////", label="Cobertura objetivo"))
    leyenda += [Line2D([], [], color="black", ls="--", label=z["unidad"]),
                Line2D([], [], marker="*", color="#ffd400", markeredgecolor="black", ls="", markersize=12,
                       label="Proyecto")]
    ax.legend(handles=leyenda, fontsize=6.5, loc="lower right", framealpha=0.9)
    _decorar(ax, z["geom_unidad"].bounds,
             f"{z['rango']} · {ubic['bioma']}\n{z['unidad']} — AEE {_fmt(z['ha'], 0)} ha", fondo)
    return _guardar(fig)


def mapa_fauna(proyecto, z, objetivos, pts_obj, nombre_obj, fondo=True):
    """Registros GBIF que caen en la cobertura objetivo del AEE."""
    fig, ax = plt.subplots(figsize=(8.5, 7.5))
    obj = aee.coberturas_objetivo(z, objetivos)
    if not obj.empty:
        obj.plot(ax=ax, color="#f6e8a6", edgecolor="#b59f3b", linewidth=0.3, zorder=2)
    import geopandas as gpd
    gpd.GeoSeries([z["geom_unidad"]], crs=4326).boundary.plot(ax=ax, color="black", lw=1.2, ls="--", zorder=4)
    if pts_obj is not None and not pts_obj.empty:
        for grupo, d in pts_obj.groupby("Grupo"):
            ax.scatter(d["lon"], d["lat"], s=12, color=COLORES_GRUPO.get(grupo, "#333"), label=grupo,
                       edgecolors="white", linewidths=0.3, zorder=5)
    c = proyecto.centroid
    ax.plot(c.x, c.y, marker="*", color="#ffd400", markersize=16, markeredgecolor="black", zorder=6)
    ax.legend(fontsize=7, loc="lower right", framealpha=0.9)
    _decorar(ax, z["geom_unidad"].bounds, f"Registros GBIF en {nombre_obj.lower()} · {z['rango']}", fondo)
    return _guardar(fig)


def mapa_interactivo(proyecto, zonas, objetivos=(), pts_obj=None):
    b = [z["geom_unidad"].bounds for z in zonas.values()] or [proyecto.bounds]
    m = folium.Map(control_scale=True, tiles=None)
    folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
                     attr="Esri", name="Gris").add_to(m)
    folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                     attr="Esri", name="Satélite").add_to(m)
    for i, (rango, z) in enumerate(zonas.items()):
        capa = folium.FeatureGroup(name=f"{rango} · coberturas", show=(i == 0))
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
        folium.GeoJson(mapping(z["geom_unidad"]), name=z["unidad"],
                       style_function=lambda _: {"color": "black", "weight": 2, "dashArray": "6 4",
                                                 "fillOpacity": 0}).add_to(capa)
        obj = aee.coberturas_objetivo(z, objetivos)
        if not obj.empty:
            folium.GeoJson(obj[["COBERTURA", "geometry"]].to_json(),
                           style_function=lambda _: {"color": ROJO, "weight": 1.2, "fillOpacity": 0}).add_to(capa)
        capa.add_to(m)
    folium.GeoJson(mapping(proyecto), name="Proyecto",
                   style_function=lambda _: {"color": "#ffd400", "weight": 3, "fillOpacity": 0.4}).add_to(m)
    if pts_obj is not None and not pts_obj.empty:
        capa = folium.FeatureGroup(name="Registros en la cobertura objetivo")
        for r in pts_obj.head(3000).itertuples(index=False):
            folium.CircleMarker([r.lat, r.lon], radius=3, color=COLORES_GRUPO.get(r.Grupo, "#333"),
                                fill=True, fill_opacity=0.9, weight=1,
                                popup=escape(f"{r.Especie} ({'' if pd.isna(r.anio) else int(r.anio)})")).add_to(capa)
        capa.add_to(m)
    folium.LayerControl(collapsed=False).add_to(m)
    m.fit_bounds([[min(x[1] for x in b), min(x[0] for x in b)], [max(x[3] for x in b), max(x[2] for x in b)]])
    return m


# ═════════════════════════════════════════════════════════════════════════════
# Tablas
# ═════════════════════════════════════════════════════════════════════════════
def tabla_rangos(ubic, zonas, objetivos=(), atc=None):
    filas = []
    for rango, z in zonas.items():
        inc = aee.RANGOS[rango]["incremento"]
        obj = aee.coberturas_objetivo(z, objetivos)
        ha_obj = float(obj["ha"].sum()) if not obj.empty else 0.0
        fila = {"Rango": rango, "Unidad": z["unidad"], "Incremento (n)": inc,
                "Área de la unidad (ha)": round(z["ha_unidad"], 1),
                "AEE: Bioma en la unidad (ha)": round(z["ha"], 1),
                "AEE en cobertura objetivo (ha)": round(ha_obj, 1),
                "% del AEE en cobertura objetivo": round(ha_obj / z["ha"] * 100, 1) if z["ha"] else 0}
        if atc:
            fila["Área a compensar (ha)"] = round(atc["at"] * (atc["fc"] + inc), 3)
        filas.append(fila)
    return pd.DataFrame(filas)


def _columnas_especies(esp, col_prob, nombre_obj):
    zonas = [c for c in esp.columns if c.startswith("Registros ") and c not in
             (f"Registros en {nombre_obj}", "Registros con cobertura")]
    return ["Grupo", "Orden", "Familia", "Especie", "Nombre común", *zonas,
            "MADS 0126/2024", "IUCN", "CITES", "Migratoria", "Endémica", "Exótica o invasora",
            "Hábitat típico", f"Registros en {nombre_obj}", col_prob, "Justificación"]


# ═════════════════════════════════════════════════════════════════════════════
# Excel
# ═════════════════════════════════════════════════════════════════════════════
def excel(ubic, zonas, objetivos, fauna=None, atc=None):
    from openpyxl.styles import Alignment, Font, PatternFill
    buf = io.BytesIO()
    hojas = {"Rangos AEE": tabla_rangos(ubic, zonas, objetivos, atc)}
    for rango, z in zonas.items():
        hojas[f"Coberturas {rango}"] = z["tabla"]
    if fauna:
        esp, col_prob, nom = fauna["esp"], fauna["col_prob"], fauna["nombre_obj"]
        cols = _columnas_especies(esp, col_prob, nom)
        hojas["Resumen fauna"] = resumen_grupos(esp, fauna["areas"])
        hojas["Probabilidad"] = af.resumen_probabilidad(esp, col_prob)
        hojas["Especies de interés"] = af.ordenar_por_probabilidad(af.de_interes(esp), col_prob)[cols]
        hojas["Fauna potencial"] = af.ordenar_por_probabilidad(esp, col_prob)[cols]
        hojas["Registros en objetivo"] = fauna["pts_obj"].drop(columns=["speciesKey"], errors="ignore")
        hojas["Fuentes GBIF"] = fauna["fuentes"]
        hojas["Método"] = pd.DataFrame({"Texto": fauna.get("metodo") or texto_metodo_fauna(ubic, fauna)})
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for nombre, df in hojas.items():
            df.to_excel(w, sheet_name=nombre[:31], index=False)
            ws = w.sheets[nombre[:31]]
            ws.freeze_panes = "A2"
            for c in ws[1]:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor="5B2C83")
                c.alignment = Alignment(wrap_text=True, vertical="center")
            for col in ws.columns:
                largo = max(len(str(c.value or "")) for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(max(largo + 2, 10), 70)
    return buf.getvalue()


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


def _tabla(doc, df, anchos=None, color_col=None):
    t = doc.add_table(rows=1, cols=len(df.columns))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for c, nombre in zip(t.rows[0].cells, df.columns):
        c.text = ""
        run = c.paragraphs[0].add_run(str(nombre))
        run.bold = True
        run.font.size = Pt(8)
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        _sombrear(c, MORADO)
    for fila in df.itertuples(index=False):
        celdas = t.add_row().cells
        for j, (c, v) in enumerate(zip(celdas, fila)):
            if isinstance(v, float):
                v = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            c.text = ""
            run = c.paragraphs[0].add_run("" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v))
            run.font.size = Pt(8)
            if color_col is not None and df.columns[j] == color_col and str(v) in COLOR_PROB:
                _sombrear(c, COLOR_PROB[str(v)])
    if anchos:
        for fila in t.rows:
            for c, a in zip(fila.cells, anchos):
                c.width = Inches(a)
    return t


def _leyenda(doc, texto):
    p = doc.add_paragraph()
    r = p.add_run(texto)
    r.italic = True
    r.font.size = Pt(8)


def _de_unidad(rango, ubic):
    return {"Rango 1": f"del municipio de {ubic['municipio']}",
            "Rango 2": f"de la subzona hidrográfica {ubic['szh']}",
            "Rango 3": f"de la zona hidrográfica {ubic['zh']}"}[rango]


MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


def _fecha(d=None):
    d = d or dt.date.today()
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def _fmt(x, dec=1):
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def texto_metodo_fauna(ubic, fauna):
    nom = fauna["nombre_obj"]
    zona = fauna["zona_analisis"]
    return [
        f"La fauna potencial del Área Ecológicamente Equivalente (AEE) se construyó con información secundaria "
        f"de GBIF (Global Biodiversity Information Facility), consultada el {dt.date.today():%d/%m/%Y}, para el "
        f"Bioma-Unidad Biótica {ubic['bioma']} dentro de cada unidad de la zonificación potencial. Se incluyeron "
        f"{', '.join(g.lower() for g in fauna['grupos'])}, con registros georreferenciados "
        f"{'desde ' + str(fauna['anio']) if fauna['anio'] else 'sin restricción de año'}, sin problemas "
        "geoespaciales reportados, y se excluyeron fósiles y ejemplares en cautiverio.",
        "Para cada especie se registró la categoría nacional de amenaza (Resolución 0126 de 2024 del MADS), la "
        "categoría global (UICN, según GBIF), el apéndice CITES, la condición migratoria, el endemismo para "
        "Colombia y el carácter exótico o invasor.",
        f"Como no se conoce aún el predio, la probabilidad de presencia se estimó para la cobertura objetivo de la "
        f"compensación ({nom.lower()}) dentro del AEE del {zona}. Se combinaron dos criterios: (i) el hábitat típico "
        "de la especie, asignado por especie, género o familia (bosque, borde y árboles dispersos, áreas abiertas, "
        "acuático o generalista), y su afinidad con la cobertura objetivo; y (ii) los registros de GBIF de la "
        f"especie que caen dentro de los polígonos de {nom.lower()} del Mapa de Ecosistemas (IDEAM et al. 2017, "
        "1:100.000). Los registros con incertidumbre mayor a 2 km no se asignaron a ninguna cobertura.",
        "Alta: hábitat afín a la cobertura según la especie o el género (o según la familia, con al menos un "
        "registro en la cobertura), o al menos tres registros en ella que representan 20 % o más de los registros "
        "de la especie en el AEE y no menos de la mitad de la fracción del AEE que ocupa la cobertura (para especies "
        "de bosque o acuáticas se exigen cinco registros y 50 %). Media: hábitat de afinidad intermedia (por ejemplo, especies de borde que usan "
        "árboles dispersos y cercas vivas), familias afines sin registros que lo confirmen para la especie, o "
        "especies de bosque o agua con algún registro en la cobertura. Baja: especies de bosque o acuáticas sin "
        "registros en la cobertura objetivo.",
        "Limitaciones: los registros reflejan el esfuerzo de muestreo y no la abundancia; la ausencia de registros "
        "no demuestra ausencia de la especie. El mapa de coberturas es de escala 1:100.000 y no detecta árboles "
        "dispersos, cercas vivas ni jagüeyes, que en los pastos aumentan la oferta de hábitat. El hábitat por "
        "familia es una aproximación y debe revisarlo un especialista. Estos resultados orientan la selección del "
        "predio y el diseño de la siembra; no reemplazan la caracterización primaria del área de compensación.",
        *fauna.get("notas", []),
    ]


def word(proyecto, ubic, zonas, objetivos, mapas, fauna=None, atc=None):
    doc = Document()
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = Inches(11), Inches(8.5)
    sec.left_margin = sec.right_margin = Inches(0.8)
    estilo = doc.styles["Normal"]
    estilo.font.name = "Arial"
    estilo.font.size = Pt(10)
    nom = " y ".join(objetivos) if objetivos else "la cobertura objetivo"
    tabla_n = [0]
    fig_n = [0]

    def titulo_tabla(texto):
        tabla_n[0] += 1
        p = doc.add_paragraph()
        p.add_run(f"Tabla {tabla_n[0]}. ").bold = True
        p.add_run(texto)

    def figura(png, texto):
        fig_n[0] += 1
        doc.add_picture(io.BytesIO(png), height=Inches(5.6))
        p = doc.add_paragraph()
        p.add_run(f"Figura {fig_n[0]}. ").bold = True
        p.add_run(texto)

    doc.add_heading("Zonificación potencial del AEE, coberturas y fauna potencial", 0)
    _leyenda(doc, f"Generado con la app de Planes de Compensación Biótica de Unergy el {dt.date.today():%d/%m/%Y}. "
                  "Texto base para el PCCB: revisar y ajustar antes de radicar.")

    # 1. Ubicación
    doc.add_heading("1. Bioma-Unidad Biótica y unidades de análisis", 1)
    cob_p = ", ".join(f"{c['COBERTURA']} ({_fmt(c['ha'], 2)} ha)" for c in ubic.get("coberturas_proyecto", []))
    doc.add_paragraph(
        f"Mediante el cruce del polígono del proyecto con el Mapa Nacional de Ecosistemas Continentales, Costeros y "
        f"Marinos de Colombia (IDEAM et al., 2017), el área de intervención, en el municipio de {ubic['municipio']} "
        f"({ubic['departamento']}), se ubica en el {ubic['bioma']}, dentro de la subzona hidrográfica {ubic['szh']} "
        f"y la zona hidrográfica {ubic['zh']}."
        + (f" Según ese mapa, la cobertura en el polígono es: {cob_p}." if cob_p else ""))
    titulo_tabla("Unidades de análisis del proyecto.")
    _tabla(doc, pd.DataFrame([
        ("Municipio", f"{ubic['municipio']} ({ubic['departamento']})"),
        ("Subzona hidrográfica (SZH)", ubic["szh"]), ("Zona hidrográfica (ZH)", ubic["zh"]),
        ("Bioma-Unidad Biótica (BIOMA-IAvH)", ubic["bioma"]),
        ("Cobertura objetivo de la compensación", nom),
    ], columns=["Elemento", "Valor"]), anchos=[3, 6])

    # 2. Zonificación
    doc.add_heading("2. Zonificación potencial del AEE", 1)
    doc.add_paragraph(
        "Conforme al numeral 3 de la Parte II del Manual de Compensaciones del Componente Biótico (Res. 0305 de "
        "2026), el AEE se identifica a partir del BIOMA-IAvH del proyecto, y su búsqueda sigue en orden jerárquico "
        "los rangos geográficos, con un incremento del factor cuando no es posible compensar en el rango anterior. "
        f"La tabla siguiente presenta, para cada rango, el área del {ubic['bioma']} dentro de la unidad y la parte "
        f"de esa área que corresponde a {nom.lower()}.")
    titulo_tabla("Rangos geográficos y área del AEE por rango.")
    _tabla(doc, tabla_rangos(ubic, zonas, objetivos, atc))
    for rango, z in zonas.items():
        doc.add_heading(f"{rango} · {z['unidad']}", 2)
        obj = aee.coberturas_objetivo(z, objetivos)
        ha_obj = float(obj["ha"].sum()) if not obj.empty else 0.0
        med = aee.resumen_medidas(z)
        txt_med = "; ".join(f"{r['Medida que admite'].lower()} {_fmt(r['Área (ha)'])} ha "
                            f"({_fmt(r['% del AEE'])} %)" for _, r in med.iterrows())
        doc.add_paragraph(
            f"El {ubic['bioma']} ocupa {_fmt(z['ha'])} ha dentro {_de_unidad(rango, ubic)} "
            f"({_fmt(z['ha'] / z['ha_unidad'] * 100 if z['ha_unidad'] else 0)} % de la unidad). De esa área, "
            f"{_fmt(ha_obj)} ha ({_fmt(ha_obj / z['ha'] * 100 if z['ha'] else 0)} %) corresponden a {nom.lower()}. "
            f"Según la cobertura, el AEE admite: {txt_med}.")
        if f"zona {rango}" in mapas:
            figura(mapas[f"zona {rango}"], f"Coberturas del AEE en el {rango.lower()} ({z['unidad']}).")
        titulo_tabla(f"Coberturas del AEE en el {rango.lower()} y medida que admite cada una.")
        _tabla(doc, z["tabla"].drop(columns=["Grado de transformación"]), anchos=[2.3, 1.6, 0.8, 0.7, 1.4, 2.6])

    doc.add_heading("3. Implicaciones para la siembra", 1)
    doc.add_paragraph(
        "La medida aplicable depende de la cobertura que se encuentre en el predio. En pastos limpios sin "
        "regeneración se hace restauración activa a la densidad exigida, con predominio de especies pioneras e "
        "intermedias. En pastos arbolados o enmalezados y en mosaicos con espacios naturales, la siembra se "
        "concentra en especies de estados sucesionales más avanzados y complementa la regeneración existente. La "
        "vegetación secundaria, los arbustales y los bosques se destinan a preservación y no se cuentan dentro del "
        "área de siembra. La clasificación definitiva se hará en el diagnóstico del predio (fase 0).")

    # 4. Fauna
    if fauna:
        esp, col_prob = fauna["esp"], fauna["col_prob"]
        nom_f = fauna["nombre_obj"]
        doc.add_heading("4. Fauna potencial en el AEE", 1)
        for p in texto_metodo_fauna(ubic, fauna):
            doc.add_paragraph(p)
        res = resumen_grupos(esp, fauna["areas"])
        n_tot = len(esp)
        por_g = ", ".join(f"{int((esp['Grupo'] == g).sum())} {g.lower()}" for g in fauna["grupos"]
                          if (esp["Grupo"] == g).any())
        prob = esp[col_prob].value_counts()
        doc.add_paragraph(
            f"La lista de fauna potencial del AEE comprende {n_tot} especies: {por_g}. De ellas, "
            f"{int(prob.get('Alta', 0))} tienen probabilidad alta de usar {nom_f.lower()}, "
            f"{int(prob.get('Media', 0))} media y {int(prob.get('Baja', 0))} baja.")
        titulo_tabla("Número de especies potenciales por grupo y rango.")
        _tabla(doc, res)
        titulo_tabla(f"Especies por probabilidad de presencia en {nom_f.lower()}.")
        _tabla(doc, af.resumen_probabilidad(esp, col_prob))
        if "fauna" in mapas:
            figura(mapas["fauna"], f"Registros de GBIF en {nom_f.lower()} del AEE ({fauna['zona_analisis']}).")

        interes = af.ordenar_por_probabilidad(af.de_interes(esp), col_prob)
        doc.add_heading("Especies de interés y su presencia esperada", 2)
        if interes.empty:
            doc.add_paragraph("No se identificaron especies amenazadas, endémicas ni exóticas en la fauna potencial.")
        else:
            amen = interes[interes["MADS 0126/2024"].isin(("CR", "EN", "VU")) | interes["IUCN"].isin(("CR", "EN", "VU"))]
            doc.add_paragraph(
                f"Se identificaron {len(interes)} especies de interés por amenaza (MADS o UICN, incluida la categoría "
                f"Casi Amenazada), endemismo o carácter exótico; {len(amen)} están en categoría CR, EN o VU. La tabla "
                f"presenta su probabilidad de presencia en {nom_f.lower()} y la justificación.")
            titulo_tabla(f"Especies de interés y probabilidad de presencia en {nom_f.lower()}.")
            t = interes.assign(**{"Categoría (UICN / MADS)": interes["IUCN"].str.replace("Sin dato", "-")
                                  + " / " + interes["MADS 0126/2024"].str.replace("No listada", "-"),
                                  "Endemismo": interes["Endémica"].where(interes["Endémica"] != "No listada", "-")})
            _tabla(doc, t[["Grupo", "Especie", "Nombre común", "Categoría (UICN / MADS)", "Endemismo",
                           col_prob, "Justificación"]],
                   anchos=[0.8, 1.5, 1.2, 1.0, 0.8, 0.8, 3.3], color_col=col_prob)
        alta = esp[esp[col_prob] == "Alta"]
        doc.add_heading(f"Fauna esperada en {nom_f.lower()}", 2)
        con_reg = alta.sort_values(f"Registros en {nom_f}", ascending=False).head(12)
        if not con_reg.empty:
            doc.add_paragraph(
                f"Las especies con mayor probabilidad de usar {nom_f.lower()} son de áreas abiertas, generalistas o "
                "de borde, entre ellas: " + ", ".join(
                    sp + (f" ({c})" if c else "") for sp, c in zip(con_reg["Especie"], con_reg["Nombre común"]))
                + ". Estas especies orientan el monitoreo de fauna "
                "del componente complementario y la selección de especies vegetales que ofrezcan alimento y percha "
                "(frutos, flores y árboles de copa amplia).")

        doc.add_heading("Fuentes de los registros", 2)
        _tabla(doc, fauna["fuentes"].head(40), anchos=[5.5, 2.5, 1.2])
        doc.add_heading("Anexo. Listado de fauna potencial del AEE", 2)
        cols = ["Grupo", "Familia", "Especie", "Nombre común", "IUCN", "MADS 0126/2024", "CITES",
                "Hábitat típico", col_prob]
        _tabla(doc, af.ordenar_por_probabilidad(esp, col_prob)[cols], color_col=col_prob)

    doc.add_heading("Fuentes", 1)
    for f in [
        "IDEAM, IAvH, Invemar, SINCHI, IIAP, PNN e IGAC (2017). Mapa de Ecosistemas Continentales, Costeros y "
        "Marinos de Colombia, escala 1:100.000.",
        "IDEAM (2013). Zonificación y codificación de unidades hidrográficas e hidrogeológicas de Colombia.",
        "Ministerio de Ambiente y Desarrollo Sostenible (2026). Resolución 0305 de 2026, Manual de Compensaciones "
        "del Componente Biótico.",
        "Ministerio de Ambiente y Desarrollo Sostenible (2024). Resolución 0126 de 2024, listado de especies "
        "silvestres amenazadas.",
        f"GBIF.org ({_fecha()}). Registros de ocurrencia consultados mediante la API de GBIF.",
    ]:
        doc.add_paragraph(f, style="List Bullet")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
