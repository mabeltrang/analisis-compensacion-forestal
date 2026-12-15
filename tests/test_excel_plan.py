import io

import pandas as pd

from core import exportar_excel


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
    assert xl.sheet_names == ["Resumen", "Coberturas y FCAFU", "ATC por rango", "Adicionalidad",
                              "Especies y amenaza", "Iniciativas", "Especies compensación", "Alertas recientes"]
    resumen = pd.read_excel(xl, "Resumen", header=None).astype(str).to_string()
    assert "Fuente A." in resumen
