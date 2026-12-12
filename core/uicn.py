# -*- coding: utf-8 -*-
"""
Descargas de la Lista Roja de la UICN (ZIP «redlist_species_data_...»), opcionales.

Los datos de la UICN no se guardan en el repositorio ni en disco: el usuario sube
sus ZIP en la app, se leen en memoria y solo se conservan campos derivados por
especie (categoría, tendencia, sistemas y una señal de hábitat en español).
El texto original de la evaluación no se guarda ni se copia en las salidas.

Uso sujeto a los términos de la UICN (www.iucnredlist.org/terms/terms-of-use);
el uso comercial requiere permiso de la UICN.
"""
import io
import re
import zipfile

import pandas as pd

from config.nombres import norm_especie

MAX_CSV = 300 * 1024 * 1024        # tamaño máximo descomprimido de un CSV
CLASES_FAUNA = {"AVES", "MAMMALIA", "AMPHIBIA", "REPTILIA"}

CATEGORIA = {
    "Critically Endangered": "CR", "Endangered": "EN", "Vulnerable": "VU", "Near Threatened": "NT",
    "Least Concern": "LC", "Data Deficient": "DD", "Extinct in the Wild": "EW", "Extinct": "EX",
    "Lower Risk/near threatened": "NT", "Lower Risk/least concern": "LC", "Lower Risk/conservation dependent": "NT",
}
TENDENCIA = {"Decreasing": "Decreciente", "Increasing": "Creciente", "Stable": "Estable", "Unknown": "Desconocida"}

# Señales en el texto de hábitat (inglés). Una frase con negación no cuenta.
# Solo hábitats realmente abiertos: «bosque secundario» o «degradado» no implican que use potreros
_ABIERTO = re.compile(r"pastur|grassland|savann|open (?:areas|country|habitats?|landscapes?|grass)|farmland|"
                      r"agricultural (?:land|areas?|fields?)|cattle|ranch|cropland|crop fields|rice fields|"
                      r"gardens|urban|towns|hedgerow|living fences?|scattered trees", re.I)
_BOSQUE = re.compile(r"primary forest|undisturbed|intolerant|does not tolerate|not tolerate|restricted to "
                     r"(?:mature|primary|old|closed|undisturbed)|old-growth|closed[- ]canopy|forest interior|"
                     r"sensitive to (?:habitat )?(?:disturbance|degradation|fragmentation)|avoids? (?:open|disturbed)",
                     re.I)
_NEGACION = re.compile(r"\b(?:not|never|avoid\w*|absent|rarely|unable|cannot|does not|do not|without)\b", re.I)

ABIERTO = "Usa áreas abiertas o intervenidas"
BOSQUE = "Depende de bosque poco intervenido"


def _senal(texto):
    if not isinstance(texto, str) or len(texto) < 20:
        return ""
    abierto = bosque = False
    for frase in re.split(r"(?<=[.;])\s+", texto):
        if _BOSQUE.search(frase):
            bosque = True
        else:
            # cuenta si alguna mención no tiene una negación justo antes («avoids pastures», «not in fields»)
            for m in _ABIERTO.finditer(frase):
                if not _NEGACION.search(frase[max(0, m.start() - 40):m.start()]):
                    abierto = True
                    break
    if abierto and not bosque:
        return ABIERTO
    if bosque and not abierto:
        return BOSQUE
    return ""


def _sistemas(s):
    s = str(s or "")
    partes = [p for p, k in (("terrestre", "Terrestrial"), ("agua dulce", "Freshwater"), ("marino", "Marine"))
              if k in s]
    return ", ".join(partes)


def _leer_csv(zf, nombre, columnas):
    info = next((i for i in zf.infolist() if i.filename.rsplit("/", 1)[-1] == nombre), None)
    if info is None:
        return None
    if info.file_size > MAX_CSV:
        raise ValueError(f"{nombre} es demasiado grande ({info.file_size / 1e6:.0f} MB).")
    return pd.read_csv(io.BytesIO(zf.read(info)), dtype=str, usecols=lambda c: c in columnas)


def leer(archivos):
    """
    archivos: lista de (nombre, bytes) de ZIP de la UICN.
    Devuelve (DataFrame por especie normalizada, avisos). Solo fauna terrestre.
    """
    tablas, avisos = [], []
    for nombre, datos in archivos:
        try:
            with zipfile.ZipFile(io.BytesIO(datos)) as zf:
                a = _leer_csv(zf, "assessments.csv", {"internalTaxonId", "scientificName", "redlistCategory",
                                                       "populationTrend", "systems", "habitat", "yearPublished"})
                t = _leer_csv(zf, "taxonomy.csv", {"internalTaxonId", "className"})
        except (zipfile.BadZipFile, ValueError) as e:
            avisos.append(f"{nombre}: {e}")
            continue
        if a is None:
            avisos.append(f"{nombre}: no trae assessments.csv")
            continue
        if t is not None:
            a = a.merge(t, on="internalTaxonId", how="left")
            a = a[a["className"].str.upper().isin(CLASES_FAUNA)]
        if a.empty:
            continue
        tablas.append(pd.DataFrame({
            "clave": a["scientificName"].map(norm_especie),
            "Categoría UICN": a["redlistCategory"].map(CATEGORIA).fillna(""),
            "Tendencia UICN": a["populationTrend"].map(TENDENCIA).fillna(""),
            "Sistemas UICN": a["systems"].map(_sistemas),
            "Hábitat según UICN": a["habitat"].map(_senal),       # el texto original se descarta aquí
            "Año evaluación UICN": a.get("yearPublished", pd.Series(dtype=str)).fillna(""),
        }))
    if not tablas:
        return pd.DataFrame(), avisos
    df = pd.concat(tablas).drop_duplicates("clave", keep="last").set_index("clave")
    return df, avisos


def completar(esp, uicn):
    """Agrega a `esp` las columnas de la UICN; la categoría completa la de GBIF si falta."""
    if uicn is None or uicn.empty:
        return esp
    esp = esp.copy()
    claves = esp["Especie"].map(norm_especie)
    for col in ("Tendencia UICN", "Hábitat según UICN"):
        esp[col] = claves.map(uicn[col]).fillna("")
    cat = claves.map(uicn["Categoría UICN"]).fillna("")
    falta = esp["IUCN"].isin(("", "Sin dato", "NE")) | esp["IUCN"].isna()
    esp.loc[falta & (cat != ""), "IUCN"] = cat[falta & (cat != "")]
    return esp


# ═════════════════════════════════════════════════════════════════════════════
# Carpeta de Drive (secreto «iucn_drive_folder», compartida con la cuenta de servicio)
# ═════════════════════════════════════════════════════════════════════════════
import threading
import time

_DRIVE = {"estado": None, "tabla": None, "id": "", "error": "", "avisos": [], "inicio": 0.0}
_CANDADO = threading.Lock()
VIGENCIA_S = 24 * 3600          # se vuelve a leer una vez al día
REINTENTO_S = 10 * 60           # tras un error, espera antes de reintentar
EXCLUIR_DRIVE = r"plant|alga|flora|fung|hongo"     # los ZIP de plantas no se necesitan


def config_drive():
    """(carpeta, credenciales) desde Streamlit Secrets o variables de entorno; (None, None) si no hay."""
    import json
    import os
    carpeta, cred = None, None
    try:
        import streamlit as st
        carpeta = st.secrets.get("iucn_drive_folder")
        if "gee_credentials" in st.secrets:
            cred = dict(st.secrets["gee_credentials"])
    except Exception:
        pass
    carpeta = carpeta or os.environ.get("IUCN_DRIVE_FOLDER")
    if not cred and os.environ.get("GEE_CREDENTIALS_JSON"):
        try:
            cred = json.loads(os.environ["GEE_CREDENTIALS_JSON"])
        except ValueError:
            cred = None
    return (carpeta, cred) if carpeta and cred else (None, None)


def drive_iniciar(carpeta, credenciales):
    """Empieza a leer la UICN de Drive en un hilo (si no está lista, cargando o recién fallida)."""
    with _CANDADO:
        e, edad = _DRIVE["estado"], time.time() - _DRIVE["inicio"]
        if e == "cargando" or (e == "listo" and edad < VIGENCIA_S) or (e == "error" and edad < REINTENTO_S):
            return _DRIVE
        _DRIVE.update(estado="cargando", error="", inicio=time.time())

    def correr():
        try:
            from core.fauna_fichas import leer_drive
            archivos = leer_drive(carpeta, credenciales, excluir=EXCLUIR_DRIVE, con_nombres=True)
            tabla, avisos = leer(archivos)
            if tabla.empty:
                raise ValueError("los ZIP de la carpeta no traen evaluaciones de fauna")
            _DRIVE.update(estado="listo", tabla=tabla, avisos=avisos,
                          id="drive:" + "|".join(sorted(f"{n}:{len(d)}" for n, d in archivos)))
        except Exception as ex:
            _DRIVE.update(estado="error", error=str(ex)[:300])

    threading.Thread(target=correr, daemon=True, name="uicn-drive").start()
    return _DRIVE


def drive_estado():
    return _DRIVE
