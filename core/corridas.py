# -*- coding: utf-8 -*-
"""
Corridas guardadas: al pulsar Ejecutar se guardan los insumos y los resultados
se abren en otra pestaña del navegador (?corrida=<id>), que es otra sesión de
Streamlit. Quedan en la carpeta temporal del servidor por unos días.
"""
import io
import os
import pickle
import re
import tempfile
import time
import uuid

CARPETA = os.path.join(tempfile.gettempdir(), "compensacion_corridas")
VIGENCIA_S = 3 * 24 * 3600


class Archivo(io.BytesIO):
    """Archivo guardado con la misma forma que un archivo subido (name, getvalue, getbuffer, read)."""

    def __init__(self, nombre, datos):
        super().__init__(datos)
        self.name = nombre


def _limpiar():
    ahora = time.time()
    for n in os.listdir(CARPETA):
        ruta = os.path.join(CARPETA, n)
        try:
            if ahora - os.path.getmtime(ruta) > VIGENCIA_S:
                os.remove(ruta)
        except OSError:
            pass


def guardar(datos):
    os.makedirs(CARPETA, exist_ok=True)
    _limpiar()
    cid = uuid.uuid4().hex[:12]
    with open(os.path.join(CARPETA, f"{cid}.pkl"), "wb") as f:
        pickle.dump(datos, f)
    return cid


def cargar(cid):
    if not cid or not re.fullmatch(r"[0-9a-f]{12}", str(cid)):
        return None
    ruta = os.path.join(CARPETA, f"{cid}.pkl")
    if not os.path.exists(ruta):
        return None
    with open(ruta, "rb") as f:
        return pickle.load(f)
