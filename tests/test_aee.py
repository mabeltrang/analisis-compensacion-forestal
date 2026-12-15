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


def _res():
    z = _zona()
    unidad = z["geom_unidad"]
    grande = box(-75.7, 8.9, -75.2, 9.3)
    return {
        "geom": box(-75.46, 9.04, -75.45, 9.05),
        "ubic": {"municipio": "Prueba", "departamento": "Córdoba", "szh": "SZH", "zh": "ZH", "bioma": "Bioma",
                 "coberturas_proyecto": [],
                 "unidades": {"Municipio": ("Municipio de Prueba", unidad), "Subzona": ("Subzona hidrográfica SZH", grande),
                              "Zona": ("Zona hidrográfica ZH", grande)}},
        "zonas": {"Rango 1": z}, "objetivos": ["Pastos limpios"],
        "detalle_10m": {"Rango 1": {"AEE": aee.tabla_10m({30: 80.0, 10: 20.0}),
                                    "Cobertura objetivo": aee.tabla_10m({30: 90.0, 10: 10.0})}},
        "miniaturas": {},
    }


def _fauna(res):
    pts = _pts()
    pts = pts.assign(Especie="x", Grupo="Aves", anio=2020, gbifID=range(len(pts)), clase_10m=30,
                     lon=-75.47, lat=9.03, incertidumbre_m=10)
    esp = _especies()
    from core import aee_proceso as proc
    res = {**res, "esp_base": esp, "pts_cob": pts, "fuentes": pd.DataFrame({"Fuente": ["a"], "n": [1]}),
           "notas": [], "grupos": ["Aves"], "anio": None, "zona_analisis": "Rango 1"}
    return res, proc.fauna_para(res, ["Pastos limpios"])


def test_kmz_es_kml_valido():
    res, F = _fauna(_res())
    datos = sal.kmz(res, ["Pastos limpios"], F)
    with zipfile.ZipFile(io.BytesIO(datos)) as zf:
        raiz = etree.fromstring(zf.read("doc.kml"))
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    nombres = [n.text for n in raiz.iterfind(".//k:Folder/k:name", ns)]
    assert "Proyecto" in nombres and "Unidades de análisis" in nombres and "Coberturas IDEAM 1:100.000" in nombres
    assert any(n.startswith("AEE en Pastos limpios") for n in nombres)
    assert any(n.startswith("Registros GBIF") for n in nombres)
    assert any("(área de influencia)" in (n.text or "") for n in raiz.iterfind(".//k:Placemark/k:name", ns))
    assert len(raiz.findall(".//k:Point", ns)) == len(F["pts_cob"]) + len(
        F["pts_cob"][F["pts_cob"]["speciesKey"].isin(af.de_interes(F["esp"])["speciesKey"])])


def test_registro_en_arboles_a_10m_no_cuenta_en_pastos():
    res, _ = _fauna(_res())
    pts = res["pts_cob"].copy()
    pts["clase_10m"] = 10           # todos caen en árboles a 10 m
    res2 = {**res, "pts_cob": pts}
    from core import aee_proceso as proc
    F = proc.fauna_para(res2, ["Pastos limpios"])
    assert F["pts_obj"].empty
    assert (F["esp"]["Registros en Pastos limpios"] == 0).all()


def test_tabla_interes_agrupada_tipo_informe():
    res, F = _fauna(_res())
    t = sal.tabla_interes_agrupada(F)
    assert list(t.columns) == ["Especie", "Categoría (UICN / MADS)", "Endemismo", "Presencia esperada", "Justificación"]
    assert set(t["Presencia esperada"]) <= {"Alta", "Media", "Baja"}
    assert t["Justificación"].str.len().min() > 40


def test_word_excel_zip_con_y_sin_fauna():
    res, F = _fauna(_res())
    for fauna in (None, F):
        mapas = sal.todos_los_mapas(res, fauna, ["Pastos limpios"], fondo=False)
        assert "general" not in mapas and "coberturas Rango 1" in mapas
        assert sal.word(res, ["Pastos limpios"], mapas, fauna, {"Rango 1": 8.05})[:2] == b"PK"
        tp = sal.tablas_plan(res, ["Pastos limpios"], fauna)
        assert len(tp["fauna"]) == (4 if fauna else 0) and tp["medidas"][0].startswith("Tabla 20")
        z = sal.zip_todo(res, ["Pastos limpios"], fauna, mapas, {"Rango 1": 8.05})
        z = sal.agregar_al_zip(z, {"plan.xlsx": b"x"})
        nombres = zipfile.ZipFile(io.BytesIO(z)).namelist()
        assert [n for n in nombres if n.endswith(".xlsx")] == (["Especies_y_GBIF.xlsx", "plan.xlsx"] if fauna
                                                              else ["plan.xlsx"])
        assert {"plan.xlsx", "AEE_fauna_Prueba.kmz", "AEE_fauna_Prueba.docx",
                "LEEME.txt"} <= set(nombres) and not any(n.startswith("datos/") for n in nombres)
    t = sal.tabla_rangos(res, ["Pastos limpios"], {"Rango 1": 8.05})
    assert t["Área a compensar ATC (ha)"].iloc[0] == pytest.approx(8.05)
    assert "área de influencia" in t["AEE"].iloc[0]


def _zip_uicn():
    a = pd.DataFrame({
        "internalTaxonId": ["1", "2", "3"], "scientificName": ["Ardea alba", "Dacnis hartlaubi", "Cebus versicolor"],
        "redlistCategory": ["Least Concern", "Vulnerable", "Endangered"],
        "populationTrend": ["Stable", "Decreasing", "Decreasing"], "systems": ["Terrestrial", "Terrestrial", "Terrestrial"],
        "habitat": ["It forages in pastures, rice fields and flooded savannas.",
                    "Restricted to primary forest and does not tolerate disturbance.", ""],
    })
    t = pd.DataFrame({"internalTaxonId": ["1", "2", "3"], "className": ["AVES", "AVES", "MAMMALIA"]})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("assessments.csv", a.to_csv(index=False))
        zf.writestr("taxonomy.csv", t.to_csv(index=False))
    return buf.getvalue()


def test_uicn_lee_y_ajusta_probabilidad():
    from core import uicn
    tabla, avisos = uicn.leer([("x.zip", _zip_uicn()), ("malo.zip", b"no es zip")])
    assert len(avisos) == 1 and len(tabla) == 3
    assert tabla.loc["ardea alba", "Hábitat según UICN"] == uicn.ABIERTO
    assert tabla.loc["dacnis hartlaubi", "Hábitat según UICN"] == uicn.BOSQUE
    assert "habitat" not in " ".join(tabla.columns).lower().replace("hábitat según uicn", "")  # sin texto original
    esp = uicn.completar(_especies().assign(IUCN=["LC", "EN", "Sin dato", "LC", "LC"]), tabla)
    assert esp.set_index("Especie").loc["Dacnis hartlaubi", "IUCN"] == "VU"       # completa la que faltaba
    p = af.probabilidad(esp, _pts(), ["Pastos limpios"], ["Pastos limpios"], "Pastos limpios", "x")
    j = p.set_index("Especie")
    assert "UICN" in j.loc["Ardea alba", "Justificación"]
    assert j.loc["Ardea alba", "Fuente del hábitat"].endswith("UICN")


def test_uicn_desde_drive_en_segundo_plano(monkeypatch):
    import time
    from core import uicn, fauna_fichas
    pedidos = {}

    def falso(carpeta, cred, excluir=None, con_nombres=False):
        pedidos["excluir"] = excluir
        return [("aves.zip", _zip_uicn())]
    monkeypatch.setattr(fauna_fichas, "leer_drive", falso)
    uicn._DRIVE.update(estado=None, inicio=0.0)
    uicn.drive_iniciar("carpeta", {"client_email": "x"})
    for _ in range(50):
        if uicn.drive_estado()["estado"] != "cargando":
            break
        time.sleep(0.05)
    d = uicn.drive_estado()
    assert d["estado"] == "listo" and len(d["tabla"]) == 3 and d["id"].startswith("drive:")
    assert "plant" in pedidos["excluir"]
    uicn._DRIVE.update(estado=None, tabla=None, id="")


def test_origen_nativa_trasplantada_y_exotica():
    from core import fauna_secundaria as fs
    co = lambda **k: {"country": "CO", **k}
    # nativa del continente que la lista tipo GRIIS marca como exótica (introducida en San Andrés)
    nativa = [co(establishmentMeans="NATIVE"), {"locationId": "CO:88", "establishmentMeans": "INTRODUCED"}]
    o = fs.origen_colombia(nativa)
    assert fs.etiqueta_exotica("Exótica", o) == "Nativa; trasplantada en San Andrés"
    assert not fs.es_exotica("Nativa; trasplantada en San Andrés")
    # muchas listas silvestres y ninguna como introducida → nativa
    silvestre = [co(source=f"Aves de la reserva {i}") for i in range(12)]
    assert not fs.es_exotica(fs.etiqueta_exotica("Exótica", fs.origen_colombia(silvestre)))
    # introducida en el país y pocas listas → exótica; códigos de otros países no cuentan
    exotica = [co(establishmentMeans="INTRODUCED"), {"locationId": "ISO3166-2:US-CO", "establishmentMeans": "INTRODUCED"}]
    assert fs.es_exotica(fs.etiqueta_exotica("", fs.origen_colombia(exotica)))
    assert fs.origen_colombia([{"locationId": "US-CO", "establishmentMeans": "INTRODUCED"}])["introducida"] == 0
    # trasplantada en el departamento del proyecto → cuenta como exótica allí
    e = pd.DataFrame({"Exótica o invasora": ["Nativa; trasplantada en Córdoba, Meta"]})
    assert fs.es_exotica(fs.ajustar_a_departamento(e, "CÓRDOBA")["Exótica o invasora"].iloc[0])


def test_cruce_ideam_esa_y_homologacion():
    matriz, resumen = aee.armar_cruce([("Pastos limpios", 30, 800.0), ("Pastos limpios", 10, 200.0),
                                       ("Bosque denso", 10, 300.0), ("Bosque denso", 30, 100.0)])
    r = resumen.set_index("Tipo de cobertura IDEAM")
    assert r.loc["Pastos limpios", "% que concuerda"] == 80.0
    assert r.loc["Bosque", "Difiere (ha)"] == 100.0
    assert set(matriz["Cobertura IDEAM (CLC)"]) == {"Pastos limpios", "Bosque denso"}
    h = aee.tabla_homologacion()
    assert "Pastizal / pastos" in h.set_index("Tipo de cobertura IDEAM (CLC)").loc["Pastos limpios"].iloc[0]


def test_plancha_oficial_y_texto_sugerido():
    res, F = _fauna(_res())
    res["cruce"] = {"Rango 1": aee.armar_cruce([("Pastos limpios", 30, 50.0), ("Pastos limpios", 10, 5.0)])}
    res["coberturas_proyecto_geom"] = {"Pastos limpios": res["geom"]}
    info = {"proyecto": "Prueba", "tecnico": "Técnico", "tarjeta": "123", "logo": None, "fecha": None}
    mapas = sal.todos_los_mapas(res, F, ["Pastos limpios"], fondo=False, info=info)
    assert set(mapas) <= {"proyecto", "coberturas Rango 1", "fauna", "concordancia Rango 1", "hansen Rango 1"} and {"proyecto", "coberturas Rango 1", "fauna"} <= set(mapas)
    assert all(sal.extension(v) == "jpg" for v in mapas.values())
    t = sal.texto_sugerido(res, ["Pastos limpios"], F, {"Rango 1": 3.2})
    assert "IDEAM frente a 10 m · Rango 1" in set(t["Sección"])
    xl = pd.ExcelFile(io.BytesIO(sal.excel_fauna(F)))
    assert xl.sheet_names == ["Fauna potencial", "Registros GBIF", "Fuentes GBIF"]
    zp = zipfile.ZipFile(io.BytesIO(sal.zip_todo(res, ["Pastos limpios"], F, mapas, base="AEE_Prueba")))
    assert "mapas/proyecto.jpg" in zp.namelist() and "Especies_y_GBIF.xlsx" in zp.namelist()


def test_geometrias_coberturas_kmz_y_corridas():
    from core import inputs, corridas
    kml = b"""<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>
    <Folder><name>Coberturas vegetales</name><Placemark><name>1.1 Pastos limpios</name><Polygon><outerBoundaryIs>
    <LinearRing><coordinates>-75.46,9.04 -75.45,9.04 -75.45,9.05 -75.46,9.04</coordinates></LinearRing>
    </outerBoundaryIs></Polygon></Placemark></Folder></Document></kml>"""
    g = inputs.geometrias_coberturas_kmz(kml, "p.kml")
    assert list(g) == ["Pastos limpios"] and g["Pastos limpios"].area > 0
    cid = corridas.guardar({"kmz": ("p.kml", kml)})
    a = corridas.Archivo(*corridas.cargar(cid)["kmz"])
    assert a.name == "p.kml" and a.getvalue() == kml
    assert corridas.cargar("../../etc") is None


def test_endemismo_por_registros_y_referencia():
    from core import fauna_secundaria as f
    assert f.endemismo_por_registros([{"name": "CO", "count": 980}, {"name": "PA", "count": 10}]).startswith(
        "Probable endémica")
    assert f.endemismo_por_registros([{"name": "CO", "count": 50}, {"name": "VE", "count": 40}]) == ""
    assert f.endemismo_por_registros([{"name": "CO", "count": 5}]) == ""   # muy pocos registros
    ref = f.referencia()
    for sp in ("saguinus oedipus", "cebus versicolor", "mesoclemmys dahli"):
        assert ref[sp]["endemica"] == "Sí"


def test_redondeo_alertas_como_excel():
    from core import mapbiomas
    assert mapbiomas.numero(921.15) == "921,2"
    assert mapbiomas.numero(1234.5, 0) == "1.235"
    assert mapbiomas.numero(float("nan")) == "nan"


def test_iniciativas_omec_sin_nombre_propio():
    from core import iniciativas
    df = iniciativas.deduplicar_iniciativas([
        {"nivel": "Municipio", "figura": "OMEC", "categoria": "x", "nombre": "Omec,Humedales V3", "entidad": "MADS"},
        {"nivel": "SZH", "figura": "Area Protegida SINAP", "categoria": "DRMI", "nombre": "Ayapel", "entidad": "PNN"}])
    omec = df[df.figura == "OMEC"].iloc[0]
    assert omec.nombre.startswith("Sin nombre en la capa") and "Humedales V3" in omec.nombre
    assert "Ayapel" in df.nombre.tolist()


def test_png_desde_compute_pixels():
    import io
    import numpy as np
    from PIL import Image
    from core import aee
    assert aee.dimensiones((0, 0, 2, 1), 2000) == (2000, 1000)
    assert aee.dimensiones((0, 0, 1, 4), 2000) == (500, 2000)
    arr = np.zeros((3, 5), dtype=[("vis-red", "u1"), ("vis-green", "u1"), ("vis-blue", "u1"), ("alfa", "u1")])
    arr["vis-red"][0, 0], arr["alfa"][0, 0] = 200, 255
    im = Image.open(io.BytesIO(aee.rgba_a_png(arr)))
    assert im.size == (5, 3) and im.mode == "RGBA"
    assert im.getpixel((0, 0)) == (200, 0, 0, 255) and im.getpixel((4, 2))[3] == 0


def test_word_por_items_del_plan_con_cobertura_y_perdida():
    import docx
    res, F = _fauna(_res())
    r1 = list(res["zonas"])[0]
    res["detalle_10m"] = {r1: {"AEE": pd.DataFrame({"Clase (10 m)": ["Pastizal / pastos", "Árboles"],
                                                    "Área (ha)": [80.0, 20.0], "%": [80.0, 20.0]}),
                               "Cobertura objetivo": pd.DataFrame({"Clase (10 m)": ["Pastizal / pastos", "Árboles"],
                                                                   "Área (ha)": [9.0, 1.0], "%": [90.0, 10.0]})}}
    res["cambio"] = {r1: {"ultimo_hansen": 2025, "bosque_2000_ha": 50.0,
                          "tabla_perdida": pd.DataFrame({"Año": [2001, 2024], "Pérdida de bosque (ha)": [6.0, 4.0]})}}
    t = sal._perdida_rangos(res)
    assert len(t) == 6 and t["Periodo"].iloc[-1] == "Total" and t.iloc[-1, 1] == "10,0"
    d = docx.Document(io.BytesIO(sal.word(res, ["Pastos limpios"], {}, F, {r1: 8.05})))
    titulos = [p.text for p in d.paragraphs if p.style.name.startswith("Heading")]
    claves = ["¿Dónde compensar? · Zonificación potencial de AEE", "RANGO 1",
              "Caracterización de fauna asociada a las AEE del municipio y la subzona hidrográfica",
              "Composición de fauna registrada", "Especies de interés para la conservación",
              "Fauna esperada en la cobertura objetivo",
              "¿Cómo compensar? · Zonificación de las acciones de compensación",
              "Análisis de adicionalidad · Cobertura natural y pérdida de bosque dentro del AEE", "Bibliografía"]
    assert [x for x in titulos if x in claves] == claves      # en el orden del plan
    texto = " ".join(p.text for p in d.paragraphs)
    assert "Esri" not in texto and "Anexo" not in texto
    assert "10 ha en el rango 1 (4 ha en 2021–2025)" in texto
    assert len(d.tables) == 8      # 10 m (2), composición, probabilidad, interés, esperada, medidas, pérdida


def _res_10m():
    res, F = _fauna(_res())
    r1 = list(res["zonas"])[0]
    res["detalle_10m"] = {r1: {
        "AEE": pd.DataFrame({"Clase (10 m)": ["Pastizal / pastos", "Árboles", "Arbustal", "Manglar"],
                             "Área (ha)": [70.0, 20.0, 8.0, 2.0], "%": [70.0, 20.0, 8.0, 2.0]}),
        "Cobertura objetivo": pd.DataFrame({"Clase (10 m)": ["Pastizal / pastos", "Árboles"],
                                            "Área (ha)": [9.0, 1.0], "%": [90.0, 10.0]})}}
    res["cruce"] = {r1: aee.armar_cruce([("Pastos limpios", 30, 50.0), ("Pastos limpios", 10, 5.0)])}
    return res, F, r1


def test_coberturas_a_detalle_10m_homologadas_a_clc():
    import docx
    res, F, r1 = _res_10m()
    t = sal.tabla_coberturas_10m(res)
    assert list(t["Cobertura CLC (nivel 2)"]) == ["3.1 Bosques y árboles", "3.2 Arbustales y vegetación en transición",
                                                  "2.3 Pastos", "Total"]
    assert t.iloc[0, 1] == "22 ha (22,0 %)"            # árboles + manglar
    tc = sal.tabla_control_10m(res, ["Pastos limpios"]).set_index("Indicador")
    assert tc.loc["Dentro de pastos limpios del IDEAM: árboles", r1] == "10,0 %"
    assert "Concordancia ESA 10 m con el IDEAM 1:100.000" in tc.index
    tp = sal.tablas_plan(res, ["Pastos limpios"], F)
    assert [x[0][:12] for x in tp["coberturas10m"]] == ["Coberturas a", "Control fren", "Homologación"]
    d = docx.Document(io.BytesIO(sal.word(res, ["Pastos limpios"], {}, F, {r1: 8.05})))
    titulos = [p.text for p in d.paragraphs if p.style.name.startswith("Heading")]
    assert titulos.index("¿Dónde compensar? · Coberturas a detalle del AEE (complementario)") < titulos.index(
        "Caracterización de fauna asociada a las AEE del municipio y la subzona hidrográfica")
    texto = " ".join(p.text for p in d.paragraphs)
    assert "el 10,0 % son árboles" in texto and "1:10.000" in texto


def _capas_dosel():
    """Área de 600 × 600 m: oeste en pasto (NDVI 0,30); este con copa (NDVI 0,85) en el 80 % de las celdas."""
    import numpy as np
    ndvi = np.full((60, 60), 0.30)
    ndvi[:, 30:] = 0.85
    ndvi[::5, 30:] = 0.30
    ndvi[20, 10] = 0.85                               # árbol suelto en el pasto: no alcanza la unidad mínima
    ndvi = np.round(ndvi * 250).astype("uint8")
    cero = np.zeros_like(ndvi)
    return {"ndvi": ndvi, "r": cero, "g": cero, "b": cero, "esa": cero, "upa": cero.astype("uint16")}


def test_coberturas_por_densidad_de_dosel():
    from rasterio.transform import from_origin
    from shapely.geometry import box
    from core import dosel
    paso = 10 / 111_320
    capas = _capas_dosel()
    transform = from_origin(-75.4, 9.1, paso, paso)
    geom = box(-75.4, 9.1 - 60 * paso, -75.4 + 60 * paso, 9.1)
    assert dosel.extremos_ndvi(capas) == (0.3, 0.85)
    clase, fino = dosel.clasificar(capas, transform, ventana_m=50)
    assert clase.shape == (300, 300) and fino.a == pytest.approx(paso / 5)
    assert clase[150, 25] == 1 and clase[150, 275] == 5 and clase[101, 51] == 1
    res = dosel.analizar(geom, 50, capas=(capas, transform))
    t = res["tabla"].set_index("Cobertura")
    assert t.loc["Total", "Área (ha)"] == pytest.approx(36, rel=0.03)
    assert t.loc["3.1.1 Bosque denso", "Área (ha)"] > 12
    # copa cerrada fijada más alta (calibración): el este baja de clase
    res2 = dosel.analizar(geom, 50, ndvi_copa=0.95, capas=(capas, transform))
    t2 = res2["tabla"].set_index("Cobertura")["Área (ha)"]
    assert res2["extremos"] == (0.3, 0.95) and t2.get("3.1.1 Bosque denso", 0) < 3
    assert t2["3.1.2 Bosque abierto"] > 12
    with zipfile.ZipFile(io.BytesIO(dosel.kmz(res))) as z:
        kml = z.read("doc.kml").decode("utf-8")
    assert "3.1.1 Bosque denso · dosel ≥ 70 %" in kml and 'id="d5"' in kml
    assert dosel.mapa(res)[:4] == b"\x89PNG" and dosel.imagen_satelite(res)[:4] == b"\x89PNG"


def test_pasto_verde_con_pocos_arboles_es_pasto_limpio():
    """El pasto de referencia es el potrero típico, no el suelo pelado: 15 % de árboles no es pasto arbolado."""
    import numpy as np
    from rasterio.transform import from_origin
    from core import dosel
    rng = np.random.default_rng(1)
    n = 100
    ndvi = rng.normal(0.45, 0.04, (n, n))
    ndvi[rng.random((n, n)) < 0.05] = 0.22
    arb = rng.random((n, n)) < 0.15
    ndvi[arb] = rng.normal(0.80, 0.03, arb.sum())
    ndvi[:, :35] = rng.normal(0.82, 0.03, (n, 35))
    z = np.zeros((n, n), "uint8")
    capas = {"ndvi": np.clip(np.round(ndvi * 250), 1, 250).astype("uint8"), "r": z, "g": z, "b": z, "esa": z,
             "upa": z.astype("uint16")}
    paso = 10 / 111_320
    geom = box(-75.4, 9.1 - n * paso, -75.4 + n * paso, 9.1)
    res = dosel.analizar(geom, 50, capas=(capas, from_origin(-75.4, 9.1, paso, paso)))
    pasto, copa = res["extremos"]
    assert 0.42 <= pasto <= 0.48 and copa >= 0.8
    ha = res["tabla"].set_index("Cobertura")["%"]
    assert ha["2.3.1 Pastos limpios"] > 55 and ha.get("2.3.2 Pastos arbolados", 0) < 5
    assert list(dosel.tabla_homologacion()["Cobertura CLC Colombia"])[:2] == ["2.3.1 Pastos limpios",
                                                                             "2.3.2 Pastos arbolados"]


def test_calibracion_con_puntos_de_control():
    """Puntos dentro del área, separados y por tramos de NDVI; la calibración recupera las referencias reales."""
    import numpy as np
    from rasterio.transform import from_origin
    from core import dosel
    rng = np.random.default_rng(4)
    n = 120
    copa_real = np.clip(dosel.ampliar(rng.random((6, 6)), 20)[:n, :n] * 1.2 - 0.1, 0, 1)
    ndvi = 0.32 + copa_real * (0.84 - 0.32) + rng.normal(0, 0.01, (n, n))      # verdad: pasto 0,32 y copa 0,84
    z = np.zeros((n, n), "uint8")
    capas = {"ndvi": np.clip(np.round(ndvi * 250), 1, 250).astype("uint8"), "r": z, "g": z, "b": z, "esa": z,
             "upa": z.astype("uint16")}
    paso = 10 / 111_320
    t = from_origin(-75.4, 9.1, paso, paso)
    geom = box(-75.4 + 5 * paso, 9.1 - 115 * paso, -75.4 + 115 * paso, 9.1 - 5 * paso)
    res = dosel.analizar(geom, 50, capas=(capas, t))
    pts = dosel.puntos_control(res, 30)
    assert len(pts) == 30 and pts.within(geom).all() and pts["Punto"].iloc[0] == "P01"
    d = pts.to_crs(pts.estimate_utm_crs()).geometry
    assert min(d.iloc[i].distance(d.iloc[j]) for i in range(30) for j in range(i + 1, 30)) >= 55
    assert pts.equals(dosel.puntos_control(res, 30))                                  # siempre los mismos
    with zipfile.ZipFile(io.BytesIO(dosel.kmz_puntos(pts))) as z_:
        assert "<name>P01</name>" in z_.read("doc.kml").decode("utf-8")
    # la persona anota la copa que ve (verdad ± 5 %, redondeada a 10) en la plantilla y la sube
    plantilla = pd.read_excel(io.BytesIO(dosel.plantilla_puntos(pts)), sheet_name="Puntos")
    fila = lambda p: dosel._celda(t, p.Longitud, p.Latitud)
    verdad = [copa_real[f - 1:f + 2, c - 1:c + 2].mean() for f, c in (fila(p) for p in pts.itertuples())]
    plantilla[dosel.COL_COPA] = np.round(np.clip(np.array(verdad) * 100 + rng.normal(0, 5, 30), 0, 100), -1)
    plantilla.loc[3, dosel.COL_COPA] = None                                             # un punto con nube
    buf = io.BytesIO()
    plantilla.to_excel(buf, index=False)
    obs = dosel.leer_puntos(buf.getvalue(), "puntos.xlsx")
    assert len(obs) == 29
    cal = dosel.calibrar(capas, t, obs)
    assert cal["n"] == 29 and abs(cal["pasto"] - 0.32) < 0.04 and abs(cal["copa"] - 0.84) < 0.05
    assert cal["error_medio"] < 10 and cal["r2"] > 0.8
    res_cal = dosel.analizar(geom, 50, cal["pasto"], cal["copa"], capas=(capas, t))
    res_cal["calibracion"] = cal
    assert dosel.mapa(res_cal)[:4] == b"\x89PNG"
    with pytest.raises(ValueError):
        dosel.calibrar(capas, t, obs.head(5))


def test_calibracion_regional_con_los_puntos_guardados():
    """Los puntos del repo se leen todos; el ajuste regional se valida dejando fuera un área a la vez."""
    import numpy as np
    from core import dosel
    pts = dosel.cargar_calibraciones()
    assert len(pts) >= 90 and pts["Área"].nunique() >= 3
    assert pts[dosel.COL_COPA].between(0, 100).all() and pts["Latitud"].between(-5, 14).all()
    # NDVI simulado: lo que daría un satélite con pasto 0,35 y copa 0,80, más ruido
    rng = np.random.default_rng(2)
    x = 0.35 + pts[dosel.COL_COPA].to_numpy() / 100 * 0.45 + rng.normal(0, 0.02, len(pts))
    x[0] = np.nan                                                    # un punto sin imagen
    cal = dosel.calibracion_regional(pts, x)
    assert cal["tipo"] == "regional" and cal["n"] == len(pts) - 1 and cal["areas"] == pts["Área"].nunique()
    assert abs(cal["pasto"] - 0.35) < 0.03 and abs(cal["copa"] - 0.80) < 0.04
    assert len(cal["validacion"]) == pts["Área"].nunique() and cal["error_validacion"] < 10


def test_umbral_de_pastos_arbolados_ajustable():
    """Bajar el umbral (criterio del estudio) pasa potreros con 20–30 % de árboles a pastos arbolados."""
    import numpy as np
    from rasterio.transform import from_origin
    from shapely.geometry import box
    from core import dosel
    n = 100
    copa = np.full((n, n), 0.22)                                   # potrero con 22 % de árboles
    ndvi = np.round((0.35 + 0.45 * copa) * 250).astype("uint8")
    ndvi[:5, :5] = round(0.8 * 250)
    z = np.zeros((n, n), "uint8"); paso = 10 / 111_320
    capas = ({"ndvi": ndvi, "r": z, "g": z, "b": z, "esa": z, "upa": z.astype("uint16")},
             from_origin(-75.4, 9.1, paso, paso))
    geom = box(-75.4 + 20 * paso, 9.1 - 90 * paso, -75.4 + 90 * paso, 9.1 - 20 * paso)
    clc = dosel.analizar(geom, 50, 0.35, 0.80, capas=capas)
    est = dosel.analizar(geom, 50, 0.35, 0.80, capas=capas, umbral=20)
    assert set(clc["poligonos"]["codigo"]) == {1} and set(est["poligonos"]["codigo"]) == {3}
    assert est["umbral"] == 20 and est["tabla"]["Criterio"].iloc[0] == "árboles 20–50 %"
    assert "árboles 20–50 %" in __import__("zipfile").ZipFile(__import__("io").BytesIO(dosel.kmz(est))).read(
        "doc.kml").decode("utf-8")


def test_comparar_epocas_elige_la_que_ve_los_arboles_de_potrero():
    """Una época donde el NDVI de potrero no cambia con los árboles pierde frente a una donde sí cambia."""
    import numpy as np
    import pandas as pd
    from core import dosel
    rng = np.random.default_rng(5)
    copa = np.r_[rng.integers(0, 40, 40), rng.integers(70, 100, 10)].astype(float)
    pts = pd.DataFrame({"Punto": [f"P{i}" for i in range(50)], "Latitud": 8.9, "Longitud": -75.3,
                        dosel.COL_COPA: copa})
    ciega = np.where(copa < 50, 0.33 + rng.normal(0, 0.01, 50), 0.70)     # árboles de potrero sin hojas
    ve = 0.33 + copa / 100 * 0.40 + rng.normal(0, 0.01, 50)
    tabla, mejor = dosel.comparar_epocas(pts, {"seca_p25": ciega, "dic_ene": ve})
    assert mejor == "dic_ene"
    assert tabla.iloc[0]["Época de la imagen"] == dosel.EPOCAS["dic_ene"]["nombre"]
    assert tabla.iloc[0]["Error en potreros (% de copa)"] < tabla.iloc[1]["Error en potreros (% de copa)"]
    assert tabla.iloc[0]["Correlación NDVI–copa en potreros"] > 0.9


def test_revision_manual_desde_google_earth():
    """Polígonos dibujados en Google Earth (clase en el nombre o en la carpeta) mandan sobre la clasificación."""
    import io
    import zipfile
    import numpy as np
    from rasterio.transform import from_origin
    from shapely.geometry import box
    from core import dosel, dosel_ui
    n = 100
    ndvi = np.full((n, n), round(0.35 * 250), "uint8")                    # todo pasto limpio
    z = np.zeros((n, n), "uint8"); paso = 10 / 111_320
    capas = ({"ndvi": ndvi, "r": z, "g": z, "b": z, "esa": z, "upa": z.astype("uint16")},
             from_origin(-75.4, 9.1, paso, paso))
    geom = box(-75.4 + 20 * paso, 9.1 - 80 * paso, -75.4 + 80 * paso, 9.1 - 20 * paso)    # 36 ha
    res = dosel.analizar(geom, 50, 0.35, 0.80, capas=capas)
    assert set(res["poligonos"]["codigo"]) == {1}

    def anillo(x0, y0, x1, y1):
        return " ".join(f"{x},{y},0" for x, y in [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])
    pm = "<Placemark><name>{}</name><Polygon><outerBoundaryIs><LinearRing><coordinates>{}</coordinates>" \
         "</LinearRing></outerBoundaryIs></Polygon></Placemark>"
    x0, y0 = -75.4 + 20 * paso, 9.1 - 80 * paso
    kml = ('<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
           "<Folder><name>Correcciones</name>"
           + pm.format("pastos arbolados", anillo(x0, y0, x0 + 30 * paso, y0 + 30 * paso))          # 9 ha → 2.3.2
           + pm.format("Polígono sin título", anillo(x0 + 40 * paso, y0, x0 + 50 * paso, y0 + 10 * paso))
           + "</Folder><Folder><name>3.1.2 Bosque abierto · dosel 50–70 %</name>"
           + pm.format("Polígono sin título", anillo(x0 + 20 * paso, y0 + 20 * paso, x0 + 40 * paso, y0 + 40 * paso))
           + "</Folder></Document></kml>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("doc.kml", kml)
    corr, sin_clase = dosel.preparar_revision(dosel_ui.leer_poligonos(buf.getvalue(), "correcciones.kmz"))
    assert sin_clase == 1 and sorted(corr["codigo"]) == [3, 4]
    rev = dosel.aplicar_revision(res, corr)
    t = rev["tabla"].set_index("Cobertura")["Área (ha)"]
    assert t["Total"] == pytest.approx(res["tabla"].set_index("Cobertura")["Área (ha)"]["Total"], abs=0.3)
    assert t["3.1.2 Bosque abierto"] == pytest.approx(4, abs=0.3)                 # el último dibujo manda
    assert t["2.3.2 Pastos arbolados"] == pytest.approx(9 - 1, abs=0.3)
    assert rev["revision"]["ha"] == pytest.approx(12, abs=0.4) and rev["revision"]["n"] == 2
    assert set(rev["revision"]["cambios"]["Clase automática"]) == {"2.3.1 Pastos limpios"}
    assert "Corregido en la revisión manual" in zipfile.ZipFile(io.BytesIO(dosel.kmz(rev))).read(
        "doc.kml").decode("utf-8")
    dosel.mapa(rev)


def test_reglas_de_bosque_area_minima_y_galeria():
    import numpy as np
    from rasterio.transform import from_origin
    from shapely.geometry import LineString, box
    from core import dosel
    paso = 10 / 111_320
    t = from_origin(-75.4, 9.1, paso, paso)
    geom = box(-75.4, 9.1 - 60 * paso, -75.4 + 60 * paso, 9.1)
    ndvi = np.full((60, 60), 0.30)
    ndvi[5:11, 5:11] = 0.85            # mancha de 60 × 60 m (0,36 ha): no alcanza 1 ha → pastos arbolados
    ndvi[30:60, 0:30] = 0.85           # 9 ha de copa cerrada, lejos del drenaje → bosque denso
    ndvi[0:60, 45:60] = 0.85           # 9 ha a lo largo del drenaje → bosque de galería
    capas = {"ndvi": np.round(ndvi * 250).astype("uint8"), "esa": np.zeros((60, 60), "uint8"),
             "upa": np.zeros((60, 60), "uint16")}
    capas["upa"][:, 52] = 50          # MERIT: cauce con 5 km² de cuenca
    for k in ("r", "g", "b"):
        capas[k] = capas["esa"]
    res = dosel.analizar(geom, 50, capas=(capas, t))
    ha = res["tabla"].set_index("Cobertura")["Área (ha)"]
    assert res["fuente_drenajes"].startswith("MERIT") and ha["3.1.4 Bosque de galería y ripario"] > 6
    assert ha["3.1.1 Bosque denso"] > 6 and ha.get("2.3.2 Pastos arbolados", 0) > 0.1
    # la mancha pequeña no queda como bosque
    peq = res["poligonos"][res["poligonos"].intersects(box(-75.4 + 6 * paso, 9.1 - 10 * paso,
                                                            -75.4 + 10 * paso, 9.1 - 6 * paso))]
    assert not set(peq["codigo"]) & {4, 5, 9}
    # con una capa del IGAC que no toca nada, no hay galería
    lejos = gpd.GeoDataFrame(geometry=[LineString([(-75.5, 9.0), (-75.49, 9.01)])], crs=4326)
    res2 = dosel.analizar(geom, 50, capas=(capas, t), drenajes=dosel.drenajes_de_lineas(lejos))
    assert "3.1.4 Bosque de galería y ripario" not in set(res2["tabla"]["Cobertura"]) and res2["fuente_drenajes"] == "IGAC (capa subida)"
    with zipfile.ZipFile(io.BytesIO(dosel.kmz(res))) as z:
        assert "Drenajes: MERIT" in z.read("doc.kml").decode("utf-8")


def test_comparacion_con_referencia_de_dosel():
    from rasterio.transform import from_origin
    from shapely.geometry import box
    from core import dosel
    assert [dosel.codigo_de_texto(v) for v in ("<10 %", "10–30 %", "Pastos arbolados", "50-70", "≥70 %", "x")] == \
        [1, 1, 3, 4, 5, None]
    paso = 10 / 111_320
    geom = box(-75.4, 9.1 - 60 * paso, -75.4 + 60 * paso, 9.1)
    res = dosel.analizar(geom, 50, capas=(_capas_dosel(), from_origin(-75.4, 9.1, paso, paso)))
    ref = res["poligonos"][["Criterio", "geometry"]].rename(columns={"Criterio": "Densidad"})
    ref, col = dosel.preparar_referencia(ref)
    c = dosel.comparar(res, ref)
    assert col == "Densidad" and c["exacta"] == pytest.approx(100, abs=0.5) and c["total"] == pytest.approx(36, rel=0.03)


def test_kmz_sin_coberturas_de_esa():
    res, F, _ = _res_10m()
    with zipfile.ZipFile(io.BytesIO(sal.kmz(res, ["Pastos limpios"], F))) as z:
        kml = z.read("doc.kml").decode("utf-8")
    assert "Coberturas a detalle 10 m" not in kml and "GroundOverlay" not in kml


def test_curvas_de_ganancia_de_cobertura():
    from core import graficas
    c = graficas.curvas(0.01029, 0.076, 0.85, 0.75, "Bosque seco")
    assert list(c)[0] == "curva_ganancia_cobertura_15_anios.jpg" and all(v[:2] == b"\xff\xd8" for v in c.values())
