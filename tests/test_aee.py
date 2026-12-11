# -*- coding: utf-8 -*-
"""Pruebas sin red: coberturas, AEE, probabilidad y salidas."""
import io
import zipfile

import geopandas as gpd
import pandas as pd
import pytest
from lxml import etree
from shapely.geometry import box

from core import aee, aee_fauna as af, aee_salidas as sal


@pytest.mark.parametrize("nombre,tipo", [
    ("Pastos limpios", "Pastos limpios"),
    ("Pastos arbolados", "Pastos arbolados o enmalezados"),
    ("Mosaico de pastos con espacios naturales", "Mosaicos con espacios naturales"),
    ("Mosaico de pastos y cultivos", "Cultivos y mosaicos agrícolas"),
    ("Territorios agrícolas", "Cultivos y mosaicos agrícolas"),
    ("Vegetación secundaria o en transición", "Vegetación secundaria y arbustales"),
    ("Bosque de galería y ripario", "Bosque"),
    ("Bosque inundable", "Bosque"),
    ("Lagunas, lagos y ciénagas naturales", "Agua y humedales"),
    ("Herbazal denso inundable", "Agua y humedales"),
    ("Tejido urbano continuo", "Áreas artificializadas"),
    ("Algo raro", "Otras"),
])
def test_tipo_cobertura(nombre, tipo):
    assert aee.tipo_cobertura(nombre) == tipo


def _zona():
    unidad = box(-75.5, 9.0, -75.4, 9.1)
    eco = gpd.GeoDataFrame({
        "COBERTURA": ["Pastos limpios", "Bosque fragmentado", "Pastos limpios", "Vegetación secundaria o en transición"],
        "GRADO_TRAN": ["Transformado", "Natural", "Transformado", "Natural"],
    }, geometry=[box(-75.6, 9.0, -75.45, 9.05), box(-75.45, 9.0, -75.3, 9.05),
                 box(-75.5, 9.05, -75.45, 9.1), box(-75.45, 9.05, -75.4, 9.1)], crs=4326)
    return aee.armar_zona(eco, unidad, "Municipio de Prueba", "Rango 1")


def test_armar_zona_recorta_y_suma():
    z = _zona()
    assert z["ha"] == pytest.approx(z["ha_unidad"], rel=1e-3)        # el bioma cubre toda la unidad
    t = z["tabla"]
    assert t["% del AEE"].sum() == pytest.approx(100, abs=0.1)
    pastos = t[t["Cobertura"] == "Pastos limpios"].iloc[0]
    assert pastos["% del AEE"] == pytest.approx(50, abs=0.5)         # dos polígonos unidos
    assert pastos["Medida que admite"] == "Restauración activa"
    med = aee.resumen_medidas(z)
    assert list(med["Medida que admite"]) == ["Restauración activa", "Preservación"]


def test_sugerir_objetivo():
    nombres = ["Bosque abierto", "Pastos limpios", "Pastos arbolados"]
    assert aee.sugerir_objetivo(nombres, ["pastos limpios"]) == ["Pastos limpios"]
    assert aee.sugerir_objetivo(nombres) == ["Pastos limpios"]
    assert aee.sugerir_objetivo(["Pastos arbolados", "Bosque"]) == ["Pastos arbolados"]


def test_tabla_habitat_lee_comas():
    t = af.tabla_habitat()
    assert t[("familia", "anhimidae")][0] == "Acuático"
    assert "ciénagas" in t[("familia", "anhimidae")][1]          # la descripción trae comas
    assert af.habitat_de("Sturnella magna", "Icteridae", t)[0] == "Áreas abiertas"   # gana el género
    assert af.habitat_de("Cebus versicolor", "Cebidae", t)[2] == "especie"
    assert af.habitat_de("Xus yus", "Familiainventada", t) == (None, "", None)


def _especies():
    base = {"Orden": "", "Nombre común": "", "MADS 0126/2024": "No listada", "IUCN": "LC", "CITES": "No listada",
            "Migratoria": "No listada", "Endémica": "No listada", "Exótica o invasora": "No listada",
            "Registros AEE Rango 1": 5}
    return pd.DataFrame([
        {**base, "speciesKey": 1, "Grupo": "Aves", "Familia": "Icteridae", "Especie": "Sturnella magna"},
        {**base, "speciesKey": 2, "Grupo": "Mamíferos", "Familia": "Cebidae", "Especie": "Cebus versicolor",
         "IUCN": "EN", "MADS 0126/2024": "EN"},
        {**base, "speciesKey": 3, "Grupo": "Aves", "Familia": "Thraupidae", "Especie": "Dacnis hartlaubi"},
        {**base, "speciesKey": 4, "Grupo": "Aves", "Familia": "Ardeidae", "Especie": "Ardea alba"},
        {**base, "speciesKey": 5, "Grupo": "Aves", "Familia": "Thraupidae", "Especie": "Thraupis episcopus"},
    ])


def _pts():
    filas = []
    for k, cob, n in [(4, "Pastos limpios", 1), (4, "Lagunas", 9), (5, "Pastos limpios", 4), (5, "Bosque", 2)]:
        filas += [{"speciesKey": k, "COBERTURA": cob, "Tipo": aee.tipo_cobertura(cob)}] * n
    return pd.DataFrame(filas)


def test_probabilidad_reglas():
    esp = af.probabilidad(_especies(), _pts(), ["Pastos limpios"], ["Pastos limpios"], "Pastos limpios",
                          "Registros AEE Rango 1")
    p = dict(zip(esp["Especie"], esp["Probabilidad en Pastos limpios"]))
    assert p["Sturnella magna"] == "Alta"      # género de áreas abiertas
    assert p["Cebus versicolor"] == "Baja"     # primate de bosque sin registros
    assert p["Dacnis hartlaubi"] == "Media"    # familia generalista sin registros: no se infla a Alta
    assert p["Ardea alba"] == "Media"          # acuática con un registro en pastos
    assert p["Thraupis episcopus"] == "Alta"   # 4 de 6 registros en la cobertura
    # Si la cobertura ocupa el 90 % del AEE, 4 de 6 registros (67 %) siguen siendo suficientes; con 4 de 10 no.
    esp2 = af.probabilidad(_especies(), _pts(), ["Pastos limpios"], ["Pastos limpios"], "Pastos limpios", "x", 0.9)
    assert dict(zip(esp2["Especie"], esp2["Probabilidad en Pastos limpios"]))["Thraupis episcopus"] == "Alta"
    j = esp.set_index("Especie")["Justificación"]
    assert "4 de 6 registros" in j["Thraupis episcopus"]
    assert "1 de 10 registros de la especie en el AEE cae" in j["Ardea alba"]


def test_kmz_es_kml_valido():
    z = _zona()
    ubic = {"municipio": "Prueba", "bioma": "Zonobioma de prueba"}
    datos = sal.kmz(box(-75.46, 9.04, -75.45, 9.05), ubic, {"Rango 1": z}, ["Pastos limpios"])
    with zipfile.ZipFile(io.BytesIO(datos)) as zf:
        raiz = etree.fromstring(zf.read("doc.kml"))
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    nombres = [n.text for n in raiz.iterfind(".//k:Folder/k:name", ns)]
    assert "Proyecto" in nombres and "Coberturas" in nombres
    assert any(n.startswith("AEE en Pastos limpios") for n in nombres)
    assert len(raiz.findall(".//k:Placemark", ns)) >= 6


def test_word_y_excel_sin_fauna():
    z = _zona()
    ubic = {"municipio": "Prueba", "departamento": "Córdoba", "szh": "SZH", "zh": "ZH", "bioma": "Bioma",
            "coberturas_proyecto": []}
    proyecto = box(-75.46, 9.04, -75.45, 9.05)
    mapas = {"zona Rango 1": sal.mapa_zona(proyecto, ubic, z, ["Pastos limpios"], fondo=False)}
    assert sal.word(proyecto, ubic, {"Rango 1": z}, ["Pastos limpios"], mapas, None, {"at": 8.05, "fc": 1})[:2] == b"PK"
    assert sal.excel(ubic, {"Rango 1": z}, ["Pastos limpios"])[:2] == b"PK"
    t = sal.tabla_rangos(ubic, {"Rango 1": z}, ["Pastos limpios"], {"at": 8.05, "fc": 1.0})
    assert t["Área a compensar (ha)"].iloc[0] == pytest.approx(8.05)
