# App de Planes de Compensación del Componente Biótico · Unergy

Aplicación en Streamlit para preparar los Planes de Compensación del Componente Biótico (PCCB) según el
**Manual de Compensaciones 2026 (Resolución 0305 de 2026 del MADS)**.

## Qué hace

Dos herramientas en la misma app, con el aspecto de las demás de la plataforma Unergy (menú arriba):

**Compensación.** Formulario con el **nombre del proyecto**, el **técnico forestal** y su **tarjeta profesional**,
el **logo** (opcional; por defecto el de Unergy), el **KMZ del proyecto** (carpetas «Proyecto» y «Coberturas
vegetales») y el **inventario forestal**, más unas opciones avanzadas plegadas. Al pulsar **Ejecutar** los
insumos se guardan (`core/corridas.py`) y los resultados se abren en una **pestaña nueva** del navegador
(`?corrida=<id>`), con el diseño morado de la app y sus pestañas:

Contexto → FCAFU → ATC → **AEE y fauna** → Adicionalidad → Alertas → Vedas del inventario →
Especies por zona de vida → **Exportar** (un **ZIP con todo**: Excel del plan, Excel del AEE con hoja de **texto
sugerido**, Word, KMZ, **planchas en JPG** y CSV; los archivos llevan el nombre del proyecto). Arriba de las
pestañas se puede escribir el **factor aprobado en la resolución**, si ya lo hay, y reemplaza al FCAFU calculado.

**Especies en veda.** Se sube un listado de especies (Excel, CSV o TXT; sirve el inventario) o se escriben los
nombres, y devuelve la categoría de amenaza (MADS, CITES, UICN) y la veda nacional o de las 31 CAR, con Excel.
La consulta libre y el navegador de vedas por CAR están solo aquí; en Compensación queda el cruce con el inventario.

### Planchas

`core/plancha.py` arma cada mapa con el formato oficial (carta horizontal): mapa sobre imagen satelital con
coordenadas, título del proyecto, logo, datos del mapa y «Elaborado por» con la tarjeta profesional,
convenciones, localización (Colombia, departamento y municipio), sistema de referencia, fuentes y escala
numérica y gráfica. Mapas: ecosistemas del proyecto (coberturas del KMZ), zonificación del AEE, coberturas
IDEAM por rango, cobertura a 10 m, concordancia IDEAM frente a 10 m y registros de fauna.

### IDEAM 1:100.000 frente a ESA 10 m, y pérdida de bosque

- **Cruce IDEAM × ESA** (`aee.cruce_ideam_10m`): hectáreas de cada clase de ESA WorldCover dentro de cada
  cobertura IDEAM (Corine Land Cover) del AEE, con una tabla de homologación (qué clases de 10 m confirman cada
  tipo CLC), el porcentaje que concuerda y un mapa de dónde difiere (árboles donde el IDEAM dice pastos, pastos
  donde dice bosque...). La cobertura válida es la del IDEAM; la de 10 m da el detalle.
- **Pérdida de bosque** (`core/aee_cambio.py`), en planchas: Esri Land Cover 10 m 2024, cobertura natural
  del IDEAM y Hansen (bosque en 2000 con dosel > 30 % y lo que se perdió de ese bosque por periodo de cinco
  años, la misma fuente de la tasa BAU). Los píxeles de pérdida (30 m) se engruesan en el mapa para que se
  vean; las hectáreas salen de los píxeles reales.

### AEE, coberturas y fauna: cómo funciona

Arranca al pulsar Ejecutar y corre en segundo plano (`core/aee_proceso.py`); mientras tanto se pueden revisar
las demás secciones. Tarda entre 3 y 8 minutos.

1. **Ubicación.** El municipio (archivo local `municipios_colombia.fgb`) es el **área de influencia**. La subzona,
   la zona hidrográfica y el Bioma-Unidad Biótica (`BIOMA_IAvH`, Mapa de Ecosistemas IDEAM 2017) vienen del
   contexto de la app o, si falta, de Earth Engine por mayor área de cruce.
2. **AEE por rango.** Polígonos del mismo `BIOMA_IAvH` recortados a la unidad de cada rango: Rango 1 = bioma en
   el municipio (+0,0), Rango 2 = bioma en la subzona hidrográfica (+0,3), Rango 3 = bioma en la zona
   hidrográfica (+0,6). Rangos 4 y 5: otros biomas en el municipio y la subzona (+0,9). Por defecto 1 y 2.
3. **Coberturas.** Campo `COBERTURA` del mismo mapa (1:100.000), agrupado en tipos (pastos limpios, pastos
   arbolados, mosaicos, vegetación secundaria, bosque, agua...) con la medida que admite cada uno.
   **Detalle a 10 m** con ESA WorldCover 2021: composición del AEE y de la cobertura objetivo (p. ej. cuánto de
   los «pastos limpios» 1:100.000 tiene árboles), imagen para mapas y KMZ, y clase de cada registro de fauna.
4. **Fauna.** Lista completa por rango (facetas de GBIF) con MADS 0126/2024 (lista oficial del SiB Colombia,
   la misma del repo Hotspots), UICN, CITES, migratoria, endémica (listado de referencia + listas de
   distribución de GBIF para Colombia) y exótica. Para la zona de análisis (Rango 2) se descargan hasta 30.000
   registros y se cruzan con los polígonos de cobertura y con la clase a 10 m.
5. **Probabilidad en la cobertura objetivo (Alta / Media / Baja).** Combina el hábitat típico del taxón
   (`config/fauna_habitat.csv`, por especie, género o familia) con los registros que caen en la cobertura
   (solo cuentan si a 10 m el punto también es compatible, p. ej. pastizal y no un parche de árboles). Cada
   especie lleva una justificación; las especies de interés salen agrupadas en una tabla como la del informe de
   biodiversidad (Especie | Categoría UICN/MADS | Endemismo | Presencia esperada | Justificación). Cambiar la
   cobertura objetivo recalcula al instante, sin volver a consultar GBIF.
6. **Lista Roja UICN.** Se leen solos los ZIP descargados de la UICN («redlist_species_data_...») de la carpeta
   de Drive del secreto `iucn_drive_folder`, compartida como lector con la cuenta de servicio de Earth Engine
   (si no está configurada, se pueden subir a mano en la sección AEE y fauna). Se leen solo en memoria (no se guardan ni se suben al repo, que es público, y
   los términos de la UICN prohíben redistribuirlos). Del texto de cada evaluación se derivan la tendencia
   poblacional y una señal de hábitat: «usa áreas abiertas o intervenidas» sube un nivel la afinidad con
   coberturas abiertas; «depende de bosque poco intervenido» baja la afinidad asignada por familia. También
   completa la categoría UICN cuando GBIF no la trae. El uso comercial de los datos de la UICN requiere permiso.
7. **Salidas.** Mapas con el municipio (área de influencia) en morado y la subzona en azul discontinuo en todos
   los mapas; un mapa general con los rangos anidados; KMZ con proyecto, unidades, AEE por rango, coberturas,
   cobertura objetivo, imagen a 10 m y todos los registros de GBIF por grupo (especies de interés aparte).

> Es información secundaria para orientar la selección del predio y el diseño de la siembra. No reemplaza la
> caracterización primaria. La tabla de hábitats por familia es una aproximación que debe revisar un especialista.

## Estructura

```
app.py                         Las dos herramientas: formulario, resultados (pestaña nueva) y vedas
core/
  aee.py                       AEE por rango, coberturas 1:100.000 y 10 m (Earth Engine + shapely)
  aee_proceso.py               Proceso completo en segundo plano (AEE → 10 m → GBIF → cruce)
  aee_ui.py                    Sección AEE y fauna (progreso, mapas, tablas, descargas)
  estilo_unergy.py             Aspecto de herramienta de la plataforma Unergy (CSS y encabezado)
  plancha.py                   Planchas con el formato oficial (logo, técnico, localización, escala)
  aee_cambio.py                Esri 10 m 2024, IDEAM natural y Hansen (pérdida de bosque)
  corridas.py                  Insumos guardados para abrir los resultados en otra pestaña
  aee_fauna.py                 Registros GBIF × coberturas y probabilidad de presencia
  aee_salidas.py               KMZ, mapas, Excel, Word y ZIP del AEE y la fauna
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
3. Cada push a `main` redespliega la app.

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
