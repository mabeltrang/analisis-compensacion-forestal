# -*- coding: utf-8 -*-
"""
Fichas por especie con las descargas ZIP de la UICN (hábitat, amenazas,
población), probabilidad de presencia y nivel de atención para el proyecto.
Los ZIP NO se guardan en el repo: se suben en la app o se leen de una carpeta
privada de Drive.
"""
import io
import re
import html
import zipfile

import pandas as pd

from config.nombres import norm_especie

CAMPOS = ["scientificName", "redlistCategory", "yearPublished", "populationTrend", "habitat",
          "threats", "population", "range", "conservationActions", "scopes"]
CATEGORIAS = {
    "Extinct": "EX", "Extinct in the Wild": "EW", "Critically Endangered": "CR", "Endangered": "EN",
    "Vulnerable": "VU", "Near Threatened": "NT", "Least Concern": "LC", "Data Deficient": "DD",
    "Lower Risk/near threatened": "NT", "Lower Risk/conservation dependent": "NT",
    "Lower Risk/least concern": "LC",
}
# Palabras (inicio de palabra) que delatan cada cobertura en el texto de hábitat
HABITATS = {
    "Bosque": r"forest|woodland|mangrove",
    "Vegetación secundaria / arbustal": r"secondary|shrub|scrub|thicket|degraded",
    "Pastos y sabanas": r"grassland|savanna|pasture|llanos|open area|open country",
    "Cultivos": r"agricultur|plantation|crop|farmland|orchard|arable",
    "Humedales y cuerpos de agua": r"wetland|river|stream|lake|pond|marsh|swamp|lagoon|freshwater",
    "Zonas construidas": r"urban|garden|town|village",
}
# (actividad del proyecto, riesgo, palabras en el texto de amenazas)
AMENAZAS = [
    ("Aprovechamiento forestal / remoción de cobertura", "Alto",
     r"habitat loss|deforestation|forest loss|clearance|clearing|logging|conversion"),
    ("Líneas eléctricas aéreas", "Alto", r"power ?lines?|electrocut|transmission lines?"),
    ("Construcción de infraestructura", "Alto", r"urban|infrastructure|construction|housing"),
    ("Fragmentación del hábitat", "Alto", r"fragment|isolat"),
    ("Vías y tránsito de maquinaria", "Medio", r"roads?\b|roadkill|highway|traffic|vehicle"),
    ("Caza o captura asociada a nuevos accesos", "Medio", r"hunt|poach|trapp|persecut|pet trade"),
    ("Contaminación / agroquímicos", "Medio", r"pollut|pesticide|contamina|chemical"),
    ("Alteración de cuerpos de agua", "Medio", r"dams?\b|water extraction|hydrolog|drainage|irrigation"),
    ("Ruido y presencia humana", "Medio", r"noise|disturbance"),
    ("Introducción de especies invasoras", "Medio", r"invasive|introduced species"),
]


def limpiar(texto):
    t = html.unescape(re.sub(r"<[^>]+>", " ", str(texto or "")))
    return re.sub(r"\s+([.,;:])", r"\1", re.sub(r"\s+", " ", t)).strip()


def leer_zips(archivos, nombres_buscados):
    """archivos: lista de bytes. Devuelve {nombre normalizado: evaluación} solo de lo buscado."""
    datos = {}
    for contenido in archivos:
        with zipfile.ZipFile(io.BytesIO(contenido)) as z:
            ruta = next((n for n in z.namelist() if n.split("/")[-1] == "assessments.csv"), None)
            if not ruta:
                raise ValueError("Un ZIP no trae assessments.csv: no parece una descarga de la UICN.")
            with z.open(ruta) as f:
                for bloque in pd.read_csv(f, usecols=lambda c: c in CAMPOS, dtype=str,
                                          chunksize=2000, encoding="utf-8-sig"):
                    for r in bloque.fillna("").to_dict("records"):
                        clave = norm_especie(r["scientificName"])
                        if clave not in nombres_buscados:
                            continue
                        es_global = "Global" in r.get("scopes", "Global")
                        if clave not in datos or es_global:
                            datos[clave] = r
    return datos


def leer_drive(carpeta_id, credenciales, excluir=None, con_nombres=False):
    """
    Descarga los ZIP de una carpeta de Drive compartida con la cuenta de servicio.
    `excluir`: regex de nombres a omitir. Con `con_nombres` devuelve [(nombre, bytes)].
    """
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaIoBaseDownload
    cred = service_account.Credentials.from_service_account_info(
        credenciales, scopes=["https://www.googleapis.com/auth/drive.readonly"])
    api = build("drive", "v3", credentials=cred, cache_discovery=False)
    lista = api.files().list(
        q=f"'{carpeta_id}' in parents and trashed = false", fields="files(id,name)",
        pageSize=100, supportsAllDrives=True, includeItemsFromAllDrives=True).execute()["files"]
    salida = []
    for f in lista:
        if not f["name"].lower().endswith(".zip"):
            continue
        if excluir and re.search(excluir, f["name"], re.I):
            continue
        buf = io.BytesIO()
        bajada = MediaIoBaseDownload(buf, api.files().get_media(fileId=f["id"], supportsAllDrives=True))
        listo = False
        while not listo:
            _, listo = bajada.next_chunk()
        salida.append((f["name"], buf.getvalue()) if con_nombres else buf.getvalue())
    if not salida:
        raise ValueError("No hay ZIP en la carpeta de Drive (¿la compartiste con la cuenta de servicio?).")
    return salida


def _habitats(texto):
    return [h for h, patron in HABITATS.items() if re.search(rf"\b(?:{patron})", texto, re.I)]


def _amenazas_proyecto(texto):
    salida = []
    oraciones = re.split(r"(?<=[.!?])\s+", texto)
    for actividad, riesgo, patron in AMENAZAS:
        hit = next((o for o in oraciones if re.search(rf"\b(?:{patron})", o, re.I)), None)
        if hit:
            salida.append((actividad, riesgo, hit))
    return salida


def _probabilidad(registros_ai, habitats, coberturas):
    if registros_ai > 0:
        return "Con registros en el área"
    if not habitats or not coberturas:
        return "Sin información suficiente"
    return "Probable por hábitat" if set(habitats) & set(coberturas) else "Poco probable por hábitat"


def enriquecer(esp, evaluaciones, coberturas, col_ai):
    """Agrega las columnas a la tabla de especies. Devuelve (especies, fichas)."""
    esp = esp.copy()
    extra, fichas = [], []
    for i, r in esp.iterrows():
        nombres = [r["Especie"], *str(r.get("Otros nombres", "")).split(";")]
        ev = next((evaluaciones[norm_especie(n)] for n in nombres if norm_especie(n) in evaluaciones), None)
        habitat = limpiar(ev["habitat"]) if ev else ""
        amen_txt = limpiar(ev["threats"]) if ev else ""
        habitats = _habitats(habitat)
        amenazas = _amenazas_proyecto(amen_txt)
        if ev and ev["redlistCategory"] in CATEGORIAS:
            esp.at[i, "IUCN"] = CATEGORIAS[ev["redlistCategory"]]
        prob = _probabilidad(r[col_ai], habitats, coberturas)
        presente = prob in ("Con registros en el área", "Probable por hábitat")
        en_riesgo = (r["MADS 0126/2024"] in ("CR", "EN", "VU") or esp.at[i, "IUCN"] in ("CR", "EN", "VU")
                     or r["Endémica"] != "No listada")
        otro = (r["CITES"] != "No listada" or r["Migratoria"] != "No listada"
                or any(a[1] == "Alto" for a in amenazas))
        atencion = "Alta" if en_riesgo and presente else "Media" if en_riesgo or (presente and otro) else "Baja"
        extra.append({
            "Probabilidad de presencia": prob, "Atención": atencion,
            "Hábitat (UICN)": ", ".join(habitats) or "Sin dato",
            "Amenazas que el proyecto puede replicar": "; ".join(a[0] for a in amenazas) or "Sin dato",
            "Tendencia poblacional": (ev or {}).get("populationTrend") or "Sin dato",
        })
        if ev and atencion != "Baja":
            fichas.append({
                "Especie": r["Especie"], "Nombre común": r["Nombre común"], "Atención": atencion,
                "Probabilidad de presencia": prob, "MADS": r["MADS 0126/2024"], "UICN": esp.at[i, "IUCN"],
                "Exótica / invasora": r["Exótica o invasora"],
                "Año evaluación UICN": ev["yearPublished"], "Hábitat": habitat,
                "Población": limpiar(ev["population"]), "Distribución": limpiar(ev["range"]),
                "Amenazas": amen_txt,
                "Relación con el proyecto": " | ".join(f"{a} (riesgo {n.lower()}): «{o}»" for a, n, o in amenazas),
                "Acciones de conservación": limpiar(ev["conservationActions"]),
            })
    esp = pd.concat([esp, pd.DataFrame(extra, index=esp.index)], axis=1)
    orden = {"Alta": 0, "Media": 1, "Baja": 2}
    fichas.sort(key=lambda f: (orden[f["Atención"]], f["Especie"]))
    return esp, pd.DataFrame(fichas)
