# -*- coding: utf-8 -*-
"""Cruce de las alertas de MapBiomas Alerta Colombia con las unidades del plan."""
import math
import pandas as pd
import geopandas as gpd
from shapely import make_valid, wkt
from shapely.ops import unary_union

CRS_AREA = "EPSG:9377"

# Qué rango del plan corresponde a cada unidad
RANGOS = {"Municipio": "1 y 4", "Subzona hidrográfica": "2 y 5", "Zona hidrográfica": "3"}

VECTORES = {"livestock_farming": "Ganadería", "agriculture": "Agricultura",
            "farming": "Agricultura y ganadería", "mining": "Minería"}


def cruzar(alertas, unidades):
    """
    unidades: {escala: (nombre, geometría shapely en EPSG:4326)}
    Devuelve (resumen, por_anio, detalle). Las hectáreas son solo la parte de
    cada alerta que cae DENTRO de la unidad.
    """
    def _proyectar(geoms):
        return gpd.GeoSeries(geoms, crs="EPSG:4326").to_crs(CRS_AREA)

    validas = [a for a in alertas if a.get("geometryWkt")]
    geoms = _proyectar([make_valid(wkt.loads(a["geometryWkt"])) for a in validas])

    resumen, filas = [], []
    for escala, (nombre, geom) in unidades.items():
        unidad = make_valid(_proyectar([geom]).iloc[0])
        n, ha = 0, 0.0
        if len(geoms):
            for i in geoms.sindex.query(unidad, predicate="intersects"):
                dentro = geoms.iloc[i].intersection(unidad).area / 10_000
                if dentro < 0.001:      # solo se tocan en el borde
                    continue
                a = validas[i]
                n, ha = n + 1, ha + dentro
                filas.append({
                    "Escala": escala, "Unidad": nombre, "Código alerta": a["alertCode"],
                    "Fecha de detección": str(a.get("detectedAt") or "")[:10],
                    "Año": str(a.get("detectedAt") or "")[:4],
                    "Área en la unidad (ha)": round(dentro, 4),
                    "Área total alerta (ha)": a.get("areaHa"),
                    "Fuentes": ", ".join(a.get("sources") or []),
                    "Causa": VECTORES.get(a.get("vector"), a.get("vector") or "Sin dato"),
                })
        resumen.append({"Escala": escala, "Unidad": nombre,
                        "Área de la unidad (ha)": round(unidad.area / 10_000, 2),
                        "Alertas": n, "Pérdida en alertas (ha)": round(ha, 2)})

    detalle = pd.DataFrame(filas)
    por_anio = pd.DataFrame()
    if not detalle.empty:
        por_anio = (detalle.pivot_table(index="Año", columns="Escala",
                                        values="Área en la unidad (ha)", aggfunc="sum")
                    .fillna(0).round(2).reset_index())
    return pd.DataFrame(resumen), por_anio, detalle


def caja_envolvente(unidades):
    """[oeste, sur, este, norte] que cubre todas las unidades."""
    return list(unary_union([g.envelope for _, g in unidades.values()]).bounds)


def numero(x, dec=1):
    """1234.5 → '1.234,5'. Redondea la mitad hacia arriba, como Excel (921,15 → 921,2)."""
    from decimal import Decimal, ROUND_HALF_UP
    if math.isfinite(float(x)):
        x = float(Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-dec), rounding=ROUND_HALF_UP))
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def por_vector(detalle):
    if detalle.empty:
        return pd.DataFrame()
    t = (detalle.groupby(["Escala", "Unidad", "Causa"], sort=False)
         .agg(**{"Alertas": ("Código alerta", "size"),
                 "Hectáreas perdidas": ("Área en la unidad (ha)", "sum")}).reset_index())
    t["% de lo perdido"] = (100 * t["Hectáreas perdidas"]
                       / t.groupby("Escala")["Hectáreas perdidas"].transform("sum")).round(1)
    orden = {e: i for i, e in enumerate(resumen_orden)}
    t["_o"] = t["Escala"].map(orden)
    t = t.sort_values(["_o", "Hectáreas perdidas"], ascending=[True, False]).drop(columns="_o")
    t["Hectáreas perdidas"] = t["Hectáreas perdidas"].round(2)
    return t.reset_index(drop=True)


resumen_orden = ["Polígono del KMZ", "Municipio", "Subzona hidrográfica", "Zona hidrográfica"]


MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]


def periodo(detalle, escala):
    """'diciembre 2023 a abril 2025', según las fechas de detección de las alertas."""
    if detalle.empty:
        return "—"
    fechas = sorted(str(f) for f in detalle.loc[detalle["Escala"] == escala, "Fecha de detección"])
    if not fechas:
        return "—"

    def corta(f):
        if len(f) >= 7 and f[5:7].isdigit():
            return f"{MESES[int(f[5:7]) - 1]} {f[:4]}"
        return f[:4]

    ini, fin = corta(fechas[0]), corta(fechas[-1])
    return ini if ini == fin else f"{ini} a {fin}"


def tabla_principal(resumen, detalle, vectores):
    """Una fila por unidad: cuánto se perdió y cuál fue la causa principal."""
    filas = []
    for r in resumen.to_dict("records"):
        if r["Escala"] not in RANGOS:
            continue
        causa, parte = "Sin alertas", "—"
        if r["Alertas"]:
            top = vectores[vectores["Escala"] == r["Escala"]].iloc[0]
            causa = top["Causa"]
            parte = (f"{numero(top['% de lo perdido'], 0)} % "
                     f"({numero(top['Hectáreas perdidas'])} ha)")
        filas.append({"Dónde": f"{r['Escala']}: {r['Unidad']}",
                      "Rango del plan": RANGOS[r["Escala"]],
                      "Fechas de detección": periodo(detalle, r["Escala"]),
                      "Total de cobertura natural perdida detectada (ha)": r["Pérdida en alertas (ha)"],
                      "Principal causa": causa,
                      "Cuánto se perdió por esa causa": parte})
    return pd.DataFrame(filas)


def redactar(resumen, detalle, vectores):
    """Párrafos listos para pegar en el plan."""
    nombres = {"Municipio": "Municipio de {}", "Subzona hidrográfica": "Subzona hidrográfica {}",
               "Zona hidrográfica": "Zona hidrográfica {}"}
    parrafos = ["La pérdida reciente de vegetación natural se analiza con las alertas de "
                "MapBiomas Alerta Colombia, que registran cada evento y su causa más probable "
                "(vector de presión). Los porcentajes indican qué parte de la vegetación natural perdida corresponde a cada causa."]
    sintesis, concentra_2025 = [], False
    for r in resumen.to_dict("records"):
        escala, n = r["Escala"], int(r["Alertas"])
        if escala not in RANGOS:
            parrafos.append(
                f"Área de impacto del proyecto ({numero(r['Área de la unidad (ha)'], 2)} ha): "
                + ("no se registran alertas." if not n else
                   f"{n} alerta(s), {numero(r['Pérdida en alertas (ha)'], 2)} ha dentro del polígono."))
            continue
        titulo = (f"{nombres[escala].format(r['Unidad'])} "
                  f"({'Rangos' if 'y' in RANGOS[escala] else 'Rango'} {RANGOS[escala]})")
        if not n:
            parrafos.append(f"{titulo}: no se registran alertas.")
            continue
        d = detalle[detalle["Escala"] == escala]
        anios = d.groupby("Año")["Área en la unidad (ha)"].sum()
        total = anios.sum()
        concentra_2025 = concentra_2025 or anios.get("2025", 0) > total / 2
        por_anio = "; ".join(f"{a}, {numero(h)} ha" for a, h in anios.items())
        causas = vectores[vectores["Escala"] == escala].to_dict("records")
        frases = [f"{c['Causa'].lower()}, {numero(c['% de lo perdido'], 0)} % "
                  f"({numero(c['Hectáreas perdidas'])} ha)" for c in causas]
        texto = (f"{titulo}: las alertas detectadas de {periodo(detalle, escala)} registran "
                 f"{numero(r['Pérdida en alertas (ha)'])} ha de cobertura natural perdida "
                 f"({n} alerta{'s' if n != 1 else ''}). "
                 f"De esa área, la principal causa es {frases[0]}")
        if frases[1:]:
            texto += "; le siguen " if len(frases) > 2 else "; le sigue "
            texto += "; ".join(frases[1:])
        texto += f". Por año de detección: {por_anio}."
        if n < 10:
            texto += " Al ser pocas alertas, los porcentajes dependen de pocos eventos."
        parrafos.append(texto)
        sintesis.append(f"en {nombres[escala].format(r['Unidad'])}, {causas[0]['Causa'].lower()} "
                        f"({numero(causas[0]['% de lo perdido'], 0)} % de lo perdido)")
    if sintesis:
        parrafos.append("En síntesis, la principal causa de pérdida de vegetación natural es: " + "; ".join(sintesis) + ".")
    cierre = ("Las alertas cubren un periodo corto y solo detectan pérdida de vegetación natural "
              "en parches de 0,1 ha o más: no registran el aprovechamiento de árboles dispersos ni "
              "reemplazan la tasa de pérdida de cobertura (TPACB). Que no haya alertas antes de las "
              "fechas indicadas no significa que no hubiera pérdida: la validación de años anteriores "
              "puede estar incompleta.")
    if concentra_2025:
        cierre = ("La concentración en 2025 puede deberse en parte a una mayor detección y validación "
                  "de la plataforma, por lo que no se interpreta como tendencia. ") + cierre
    parrafos.append(cierre)
    return parrafos
