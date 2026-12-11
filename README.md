# App de Planes de Compensación del Componente Biótico · Unergy

Aplicación en Streamlit para preparar los Planes de Compensación del Componente Biótico (PCCB) según el
**Manual de Compensaciones 2026 (Resolución 0305 de 2026 del MADS)**.

## Qué hace

| Página | Para qué sirve | Qué necesita |
|---|---|---|
| **Compensación** (`app.py`) | FCAFU por cobertura, área a compensar (ATC) por rango R1–R6, tasa BAU (Hansen), adicionalidad, alertas MapBiomas, iniciativas de conservación, vedas y especies por zona de vida. Exporta el Excel del plan. | KMZ del proyecto + inventario forestal |
| **Fauna secundaria** | Fauna de GBIF del área de influencia y del Bioma × subzona, con fichas UICN opcionales. | KMZ del área de influencia |
| **AEE, coberturas y fauna** | Para planes **sin predio definido**: zonificación potencial del AEE por rango, coberturas del AEE y medida que admite cada una, fauna potencial con probabilidad de presencia en la cobertura a compensar (p. ej. pastos limpios). Exporta KMZ, mapas PNG, Excel y un Word listo para el PCCB. | Solo el KMZ del proyecto |

### AEE, coberturas y fauna: cómo funciona

1. **Ubicación.** Del polígono del proyecto salen el municipio (archivo local `municipios_colombia.fgb`), la
   subzona y zona hidrográfica y el Bioma-Unidad Biótica (`BIOMA_IAvH`) del Mapa de Ecosistemas IDEAM 2017
   (Earth Engine), por mayor área de cruce.
2. **AEE por rango.** Polígonos del mismo `BIOMA_IAvH` recortados a la unidad de cada rango:
   Rango 1 = municipio (+0,0), Rango 2 = subzona hidrográfica (+0,3), Rango 3 = zona hidrográfica (+0,6).
3. **Coberturas.** Campo `COBERTURA` del mismo mapa (1:100.000), agrupado en tipos (pastos limpios, pastos
   arbolados, mosaicos, vegetación secundaria, bosque, agua...). Cada tipo indica la medida que admite:
   restauración activa, rehabilitación con enriquecimiento, preservación o no apta.
4. **Fauna.** Lista completa por rango con las facetas de GBIF y categorías MADS 0126/2024, UICN, CITES,
   migratoria, endémica y exótica. Para la zona de análisis se descargan hasta 30.000 registros y se cruzan
   con los polígonos de cobertura.
5. **Probabilidad en la cobertura objetivo (Alta / Media / Baja).** Combina el hábitat típico del taxón
   (`config/fauna_habitat.csv`, por especie, género o familia) con los registros que caen en la cobertura.
   Cada especie lleva una justificación escrita. Las reglas están en `core/aee_fauna.py::probabilidad`.

> Es información secundaria para orientar la selección del predio y el diseño de la siembra. No reemplaza la
> caracterización primaria. La tabla de hábitats por familia es una aproximación que debe revisar un especialista.

## Estructura

```
app.py                         Página principal (FCAFU, ATC, adicionalidad, exportar)
pages/1_Fauna_secundaria.py    Fauna del área de influencia
pages/2_AEE_coberturas_y_fauna.py  AEE, coberturas y fauna sin predio
core/
  aee.py                       AEE por rango y coberturas (Earth Engine + shapely)
  aee_fauna.py                 Registros GBIF × coberturas y probabilidad de presencia
  aee_salidas.py               KMZ, mapas, Excel y Word del AEE
  fauna_secundaria.py          Consultas a GBIF y categorías de amenaza
  contexto.py, atc.py, ...     Cálculos de la página principal
config/                        Listados de referencia (amenaza, CITES, vedas, hábitats de fauna...)
manual_2026/                   Tablas de la Res. 0305/2026 en JSON
tests/                         Pruebas sin red (pytest)
docs/                          Notas de cambios anteriores
```

## Uso local

Requiere Python 3.11 o superior (probado en 3.11 y 3.14) y una cuenta de servicio de Earth Engine con acceso al proyecto `ndvi-restauracion`.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml   # y pega las credenciales
streamlit run app.py
```

Alternativa a `secrets.toml`: guardar el JSON de la cuenta de servicio en `credentials/gee_service_account.json`.
Ninguna de las dos se sube al repo (están en `.gitignore`).

Pruebas: `pip install pytest` y `python -m pytest -q tests`. GitHub Actions las corre en cada push y pull request.

## Despliegue

**Streamlit Community Cloud** (actual):

1. *New app* → repo `analisis-compensacion-forestal`, rama `main`, archivo `app.py` (sirve la versión de Python por defecto).
2. *Settings → Secrets*: pegar el contenido de `.streamlit/secrets.toml.example` con las credenciales reales.
3. Cada push a `main` redespliega la app. Las páginas de `pages/` aparecen solas en la barra lateral.

**Docker** (Cloud Run, Azure o un servidor propio):

```bash
docker build -t compensacion .
docker run -p 8501:8501 -e GEE_CREDENTIALS_JSON="$(cat cuenta_servicio.json)" compensacion
```

## Fuentes

- IDEAM et al. (2017). Mapa de Ecosistemas Continentales, Costeros y Marinos de Colombia, 1:100.000.
- IDEAM (2013). Zonificación hidrográfica de Colombia.
- MADS (2026). Resolución 0305, Manual de Compensaciones del Componente Biótico.
- MADS (2024). Resolución 0126, especies silvestres amenazadas.
- GBIF.org, API de ocurrencias. Hansen et al., Global Forest Change. MapBiomas Alerta Colombia.
