# -*- coding: utf-8 -*-
"""
Proceso completo del AEE y la fauna, en un solo paso y en segundo plano.

    ubicación → AEE por rango → coberturas (1:100.000 y 10 m) → fauna GBIF
    → registros cruzados con coberturas

La probabilidad por cobertura objetivo NO se calcula aquí: se calcula al
mostrar los resultados (fauna_para), así cambiar la cobertura objetivo no
vuelve a consultar GBIF ni Earth Engine.

El trabajo corre en un hilo del mismo proceso de Streamlit y su estado queda en
un diccionario del módulo, así la app sigue respondiendo y otras pestañas se
pueden usar mientras tanto.
"""
import hashlib
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from core import aee, aee_fauna as af
from core import fauna_secundaria as fs

RANGOS_DEFECTO = ("Rango 1", "Rango 2")
ZONA_ANALISIS_DEFECTO = "Rango 2"


def calcular(geom, ctx=None, rangos=RANGOS_DEFECTO, zona_analisis=ZONA_ANALISIS_DEFECTO,
             grupos=None, anio=None, coberturas_proyecto=(), avance=lambda t, p: None, coberturas_geom=None):
    grupos = list(grupos or fs.GRUPOS)
    geom = aee.solo_2d(geom)
    avisos = []
    avance("Ubicando el proyecto: municipio, subzona, zona hidrográfica y bioma", 0.01)
    ubic = aee.ubicar(geom, ctx)

    zonas = {}
    for i, r in enumerate(rangos):
        avance(f"AEE {r}: {aee.RANGOS[r]['nombre'].lower()}", 0.03 + 0.12 * i / len(rangos))
        zonas[r] = aee.zona_aee(ubic, r)
    vacias = [r for r, z in zonas.items() if z["geom"] is None]
    for r in vacias:
        avisos.append(f"{r}: no hay polígonos del bioma en la unidad; se omite.")
        zonas.pop(r)
    if not zonas:
        raise RuntimeError("Ningún rango tiene AEE: revisa el bioma del proyecto.")
    if zona_analisis not in zonas:
        zona_analisis = max(zonas, key=lambda r: zonas[r]["ha"])

    nombres = sorted({c for z in zonas.values() for c in z["coberturas"]["COBERTURA"]})
    objetivos = aee.sugerir_objetivo(
        nombres, list(coberturas_proyecto) or [c["COBERTURA"] for c in ubic.get("coberturas_proyecto", [])])

    avance("Coberturas a 10 m (ESA WorldCover) dentro del AEE", 0.16)
    detalle, miniaturas = {}, {}
    for r, z in zonas.items():
        try:
            detalle[r] = aee.detalle_10m(z, objetivos)
        except Exception as e:
            avisos.append(f"No se pudo calcular la cobertura a 10 m del {r}: {e}")
        try:
            miniaturas[r] = aee.miniatura_10m(z["geom"], 2048 if r in ("Rango 1", "Rango 4") else 3000)
        except Exception as e:
            avisos.append(f"No se pudo descargar la imagen a 10 m del {r}: {e}")

    poligonos_10m = {}
    r1 = next(iter(zonas))
    avance(f"{r1}: polígonos de coberturas a detalle (10 m, CLC)", 0.17)
    try:
        poligonos_10m[r1] = aee.poligonos_clc_10m(zonas[r1]["geom"])
    except Exception as e:
        avisos.append(f"No se pudieron delimitar los polígonos de coberturas a 10 m del {r1}: {e}")

    cruce, concordancia, cambio = {}, {}, {}
    for i, (r, z) in enumerate(zonas.items()):
        avance(f"{r}: IDEAM 1:100.000 frente a ESA 10 m", 0.18 + 0.12 * i / len(zonas))
        try:
            cruce[r] = aee.cruce_ideam_10m(ubic, z)
            mc = aee.miniatura_concordancia(ubic, z, 2048 if r in ("Rango 1", "Rango 4") else 3000)
            if mc:
                concordancia[r] = mc
        except Exception as e:
            avisos.append(f"No se pudo comparar el IDEAM con la cobertura a 10 m del {r}: {e}")
        avance(f"{r}: pérdida de bosque (Hansen)", 0.18 + 0.12 * (i + 0.5) / len(zonas))
        try:
            from core import aee_cambio
            cambio[r] = aee_cambio.calcular(z)
        except Exception as e:
            avisos.append(f"No se pudo calcular la pérdida de bosque y el cambio de coberturas del {r}: {e}")

    areas = {f"AEE {r}": z["geom"] for r, z in zonas.items()}
    esp, _, fuentes, notas = fs.consultar(
        areas, grupos, anio, max_puntos=0, puntos_amenazadas=False,
        avance=lambda t, p: avance(f"GBIF · {t}", 0.3 + 0.4 * min(p, 1)))
    if esp.empty:
        raise RuntimeError("GBIF no tiene registros de fauna en el AEE.")

    z = zonas[zona_analisis]
    pts, total, nota = af.registros_zona(
        z["geom"], grupos, anio, avance=lambda t, p: avance(f"GBIF · {t}", 0.7 + 0.2 * p))
    if nota:
        notas.append(nota)
    avance("Cruzando registros con las coberturas", 0.92)
    pts_cob = af.cruzar_coberturas(pts, z["coberturas"])
    try:
        avance("Clase a 10 m de cada registro (ESA WorldCover)", 0.94)
        pts_cob = aee.muestrear_10m(pts_cob)
    except Exception as e:
        avisos.append(f"No se pudo asignar la cobertura a 10 m a los registros: {e}")
    # nombre y grupo desde la lista de especies (los puntos traen el nombre aceptado de GBIF)
    nombre = dict(zip(esp["speciesKey"], esp["Especie"]))
    pts_cob["Especie"] = pts_cob["speciesKey"].map(nombre).fillna(pts_cob["Especie"])
    avance("Listo", 1.0)
    return dict(geom=geom, ubic=ubic, zonas=zonas, objetivos=objetivos, detalle_10m=detalle,
                miniaturas=miniaturas, poligonos_10m=poligonos_10m, cruce=cruce, concordancia=concordancia, cambio=cambio,
                coberturas_proyecto_geom=dict(coberturas_geom or {}), esp_base=esp, pts_cob=pts_cob, fuentes=fuentes,
                notas=notas, avisos=avisos, grupos=grupos, anio=anio, zona_analisis=zona_analisis,
                total_registros=total, fecha=time.strftime("%Y-%m-%d"))


def fauna_para(res, objetivos, datos_uicn=None):
    """
    Probabilidad de presencia para la cobertura objetivo elegida (sin consultas).
    `datos_uicn`: tabla de core.uicn.leer (opcional, subida por el usuario).
    """
    from core import uicn
    objetivos = list(objetivos)
    nombre_obj = " y ".join(objetivos) if objetivos else "la cobertura objetivo"
    tipos = sorted({aee.tipo_cobertura(o) for o in objetivos})
    z = res["zonas"][res["zona_analisis"]]
    obj = aee.coberturas_objetivo(z, objetivos)
    frac = float(obj["ha"].sum()) / z["ha"] if z["ha"] and not obj.empty else 0.0
    base = fs.ajustar_a_departamento(uicn.completar(res["esp_base"], datos_uicn), res["ubic"]["departamento"])
    con_uicn = "Hábitat según UICN" in base and bool((base["Hábitat según UICN"] != "").any() or
                                                    (base["Tendencia UICN"] != "").any())
    esp = af.probabilidad(base, res["pts_cob"], objetivos, tipos, nombre_obj,
                          f"Registros AEE {res['zona_analisis']}", frac)
    pts_cob = res["pts_cob"]
    sin = int(pts_cob["COBERTURA"].isna().sum()) if not pts_cob.empty else 0
    notas = list(res["notas"])
    if sin:
        notas.append(f"{sin:,} de {len(pts_cob):,} registros descargados no se asignaron a una cobertura "
                     "(fuera de los polígonos del bioma o con incertidumbre mayor a 2 km).".replace(",", "."))
    return dict(esp=esp, col_prob=f"Probabilidad en {nombre_obj}", nombre_obj=nombre_obj, objetivos=objetivos,
                tipos=tipos, fraccion_objetivo=frac,
                pts_obj=af.registros_en_objetivo(pts_cob, objetivos, tipos), pts_cob=pts_cob,
                fuentes=res["fuentes"], notas=notas, areas={f"AEE {r}": zz["geom"] for r, zz in res["zonas"].items()},
                zona_analisis=res["zona_analisis"], grupos=res["grupos"], anio=res["anio"],
                con_10m="clase_10m" in pts_cob and pts_cob["clase_10m"].notna().any(), con_uicn=con_uicn)


# ── Trabajos en segundo plano ────────────────────────────────────────────────
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="aee")
_TRABAJOS = {}
_CANDADO = threading.Lock()
_MAX_TRABAJOS = 8


def clave(datos: bytes, *partes):
    h = hashlib.sha1(datos)
    for p in partes:
        h.update(repr(p).encode())
    return h.hexdigest()[:16]


def estado(cl):
    return _TRABAJOS.get(cl)


def iniciar(cl, **kwargs):
    """Lanza el cálculo si no existe ya (o si el anterior falló). Devuelve su estado."""
    with _CANDADO:
        t = _TRABAJOS.get(cl)
        if t and t["estado"] in ("corriendo", "listo"):
            return t
        if len(_TRABAJOS) >= _MAX_TRABAJOS:   # se olvida el más viejo terminado
            viejos = sorted((v["inicio"], k) for k, v in _TRABAJOS.items() if v["estado"] != "corriendo")
            for _, k in viejos[: len(_TRABAJOS) - _MAX_TRABAJOS + 1]:
                _TRABAJOS.pop(k, None)
        t = {"estado": "corriendo", "texto": "En cola...", "avance": 0.0, "resultado": None,
             "error": None, "inicio": time.time(), "fin": None}
        _TRABAJOS[cl] = t

    def avance(texto, p):
        t["texto"], t["avance"] = texto, max(t["avance"], min(float(p), 1.0))

    def correr():
        try:
            t["resultado"] = calcular(avance=avance, **kwargs)
            t["estado"] = "listo"
        except Exception as e:
            t["error"] = f"{e}"
            t["detalle"] = traceback.format_exc()
            t["estado"] = "error"
        finally:
            t["fin"] = time.time()

    _POOL.submit(correr)
    return t


def olvidar(cl):
    with _CANDADO:
        t = _TRABAJOS.get(cl)
        if t and t["estado"] != "corriendo":
            _TRABAJOS.pop(cl, None)
