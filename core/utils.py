import os
import json
import ee
import streamlit as st
from config import settings

_GEE_LISTO = False


def _secreto_gee():
    """Credenciales de Streamlit Secrets, o None si no hay archivo de secretos."""
    try:
        if "gee_credentials" in st.secrets:
            return dict(st.secrets["gee_credentials"])
    except Exception:
        pass   # sin .streamlit/secrets.toml Streamlit lanza un error al leerlo
    return None


def init_gee_session():
    """
    Inicializa Earth Engine una vez por proceso. Busca las credenciales, en orden:
      1. Streamlit Secrets [gee_credentials]          (Streamlit Community Cloud)
      2. Variable GEE_CREDENTIALS_JSON con el JSON     (Docker / Cloud Run)
      3. credentials/gee_service_account.json         (local)
    Devuelve (ok, mensaje).
    """
    global _GEE_LISTO
    if _GEE_LISTO:
        return True, "Earth Engine ya estaba inicializado."
    fuentes = []
    s = _secreto_gee()
    if s:
        fuentes.append(("Secrets", s))
    if os.environ.get("GEE_CREDENTIALS_JSON"):
        try:
            fuentes.append(("variable GEE_CREDENTIALS_JSON", json.loads(os.environ["GEE_CREDENTIALS_JSON"])))
        except ValueError:
            return False, "La variable GEE_CREDENTIALS_JSON no tiene un JSON válido."
    ruta = os.path.join(settings.CREDENTIALS_DIR, "gee_service_account.json")
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f:
            fuentes.append(("archivo local", json.load(f)))
    if not fuentes:
        return False, ("No se encontraron credenciales de Earth Engine (Secrets, variable "
                       "GEE_CREDENTIALS_JSON o credentials/gee_service_account.json).")
    nombre, info = fuentes[0]
    try:
        credenciales = ee.ServiceAccountCredentials(info["client_email"], key_data=json.dumps(info))
        ee.Initialize(credenciales)   # igual que antes: el proyecto sale de la cuenta de servicio
        _GEE_LISTO = True
        return True, f"Earth Engine inicializado desde {nombre}."
    except Exception as e:
        return False, f"Error al inicializar Earth Engine ({nombre}): {e}"


def save_gee_credentials(json_file):
    """Guarda el archivo JSON de credenciales en la carpeta credentials"""
    if not os.path.exists(settings.CREDENTIALS_DIR):
        os.makedirs(settings.CREDENTIALS_DIR)

    path = os.path.join(settings.CREDENTIALS_DIR, "gee_service_account.json")
    with open(path, "wb") as f:
        f.write(json_file.getbuffer())
    return path


def clean_scientific_name(name):
    """Normaliza nombres científicos"""
    if not isinstance(name, str):
        return ""
    parts = name.strip().split()
    if len(parts) >= 2:
        return f"{parts[0].capitalize()} {parts[1].lower()}"
    return name.capitalize()
