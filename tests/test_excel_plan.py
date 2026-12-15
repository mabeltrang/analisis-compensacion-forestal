import io

import pandas as pd

from core import aee_salidas as sal, exportar_excel


def _datos(alertas=None):
    return {
        "proyecto": {"nombre": "Prueba", "municipio": "Chinú", "car": "CVS", "ecosistema": "Bosque seco",
                     "area_impacto_ha": 8.05},
        "coberturas": [{"cobertura": "Pastos limpios", "area_ha": 8.05, "A": 1, "B": 0, "C": 0, "N": 163,
                        "n_amenazadas": 0, "n_veda": 0}],
        "rangos": [{"descripcion": "Bioma en el municipio", "factor": 0, "tasa_bau": 1.029},
                   {"descripcion": "Bioma en la subzona", "factor": 0.3, "tasa_bau": 0.48}],
        "tasas": {"municipio": 1.029, "szh": 0.48, "zh": 0.5},
        "params": {"f_conservar": 0.85, "f_restaurar": 0.75, "k": 0.08, "horizontes": [5, 10],
                   "horizonte_tabla": 5, "max_anios": 40},
        "especies": [], "amenazadas": [], "vedas": [], "obligaciones": [], "iniciativas": [],
        "especies_zona_vida": ("bs-T", []), "alertas": alertas, "fuentes": ["Fuente A.", "Fuente B."],
    }


def test_excel_del_plan_solo_con_hojas_que_van_al_plan():
    xl = pd.ExcelFile(io.BytesIO(exportar_excel.build_excel(_datos())))
    assert xl.sheet_names == ["Resumen", "Coberturas y FCAFU", "ATC por rango", "Especies compensación",
                              "Adicionalidad", "Alertas recientes", "Iniciativas", "Especies y amenaza"]
    resumen = pd.read_excel(xl, "Resumen", header=None).astype(str).to_string()
    assert "Fuente A." in resumen


def test_excel_del_plan_con_tablas_del_aee_en_orden_del_pccb():
    import sys
    sys.path.insert(0, "tests")
    import test_aee as T
    res, F = T._fauna(T._res())
    res["cambio"] = {"Rango 1": {"ultimo_hansen": 2025, "bosque_2000_ha": 50.0,
                                 "tabla_perdida": pd.DataFrame({"Año": [2001], "Pérdida de bosque (ha)": [6.0]})}}
    datos = _datos()
    datos["aee"] = sal.tablas_plan(res, ["Pastos limpios"], F)
    xl = pd.ExcelFile(io.BytesIO(exportar_excel.build_excel(datos)))
    assert xl.sheet_names == ["Resumen", "Coberturas y FCAFU", "ATC por rango", "Coberturas 10 m", "Fauna AEE", "Especies compensación",
                              "Medidas por rango", "Adicionalidad", "Alertas recientes", "Iniciativas",
                              "Especies y amenaza"]
    fauna = pd.read_excel(xl, "Fauna AEE", header=None).astype(str).to_string()
    assert all(f"Tabla {n}." in fauna for n in (12, 13, 14, 15))
    adic = pd.read_excel(xl, "Adicionalidad", header=None).astype(str).to_string()
    assert "Tabla 21." in adic and "Tabla 25." in adic and "Tabla 22." in adic
