# -*- coding: utf-8 -*-
"""
core/siembra.py

Arma la lista de especies para siembra: catálogo de la zona de vida +
especies del inventario, quitando exóticas y nombres que solo llegan a género.
"""
import os
import re
from functools import lru_cache

import pandas as pd

from config.especies_no_nativas import es_no_apta_colombia
from config.nombres import norm_especie

_COLS_NOMBRE = ["nombre cientifico", "nombre_cientifico", "especie", "nombre sp",
                "nombre_sp", "sp", "species", "nombre"]
_COLS_COMUN  = ["nombre comun", "nombre_comun"]
_COLS_FAMILIA = ["familia", "family"]

_SIN_IDENTIFICAR = {"nn", "n.n", "n.n.", "indeterminado", "indeterminada",
                    "indet", "indet.", "desconocido", "desconocida",
                    "morfoespecie", "sin"}

COLUMNAS = ["Zona de vida", "Nombre científico", "Nombre común", "Familia",
            "Grupo sucesional", "Amenaza (IUCN/Nacional)", "Origen"]


@lru_cache(maxsize=1)
def _origen_colombia() -> dict:
    """
    {nombre: 'nativa' | 'introducida'} para las especies registradas en Colombia,
    según la World Checklist of Vascular Plants (WCVP), Royal Botanic Gardens,
    Kew (la base de POWO). Incluye sinónimos.
    """
    ruta = os.path.join(os.path.dirname(__file__), "..", "config",
                        "origen_colombia_wcvp.csv")
    df = pd.read_csv(ruta)
    return dict(zip(df["nombre"], df["origen"]))


def solo_hasta_genero(nombre) -> bool:
    """True si el nombre no llega a especie (Ficus sp., Ficus, NN, Fabaceae...)."""
    partes = norm_especie(nombre).split()
    if len(partes) < 2 or partes[0] in _SIN_IDENTIFICAR:
        return True
    segunda = partes[1].strip("()")
    # "aff." = parecida a, pero NO es esa especie
    if segunda in {"aff", "aff."} or segunda in _SIN_IDENTIFICAR:
        return True
    return bool(re.match(r"^(spp?\.?\d*|\d+)$", segunda))


def _binomio(nombre) -> str:
    """Género + epíteto normalizados (ignora autor, 'cf.' y la x de híbridos)."""
    partes = [p for p in norm_especie(nombre).split() if p not in {"cf", "cf.", "x", "×"}]
    return " ".join(partes[:2])


def leer_especies_inventario(archivo) -> pd.DataFrame:
    """
    Lee un Excel de inventario y devuelve una fila por especie:
    nombre, comun, familia, individuos. Busca la columna de nombre científico
    en cualquier hoja y en las primeras 30 filas.
    """
    libro = pd.read_excel(archivo, header=None, sheet_name=None)
    for hoja in libro.values():
        for i in range(min(30, len(hoja))):
            encabezado = [norm_especie(x) for x in hoja.iloc[i].tolist()]
            col = next((c for c in _COLS_NOMBRE if c in encabezado), None)
            if col is None:
                continue
            datos = hoja.iloc[i + 1:]

            def _columna(opciones):
                c = next((o for o in opciones if o in encabezado), None)
                if c is None:
                    return pd.Series("", index=datos.index)
                return datos.iloc[:, encabezado.index(c)].fillna("").astype(str).str.strip()

            df = pd.DataFrame({
                "nombre": datos.iloc[:, encabezado.index(col)].fillna("").astype(str)
                               .str.split().str.join(" ").str.capitalize(),
                "comun": _columna(_COLS_COMUN),
                "familia": _columna(_COLS_FAMILIA),
            })
            df = df[df["nombre"] != ""]
            df["clave"] = df["nombre"].apply(
                lambda n: norm_especie(n) if solo_hasta_genero(n) else _binomio(n))
            return (df.groupby("clave", sort=True)
                      .agg(nombre=("nombre", "first"), comun=("comun", "first"),
                           familia=("familia", "first"), individuos=("nombre", "size"))
                      .reset_index(drop=True))
    raise ValueError(
        "No encontré la columna del nombre científico. Debe llamarse, por ejemplo, "
        "'Nombre cientifico' o 'Especie'.")


def armar_lista_siembra(catalogo, zona_nombre, inventario, amenaza_de,
                        excluir_exoticas=True, excluir_genero=True,
                        excluir_por_confirmar=False):
    """
    catalogo    : catálogo completo (todas las zonas), ya filtrado a nativas.
    zona_nombre : nombre de la zona de vida, o None para todas.
    inventario  : salida de leer_especies_inventario(), o None.
    amenaza_de  : función nombre_científico -> categoría de amenaza.

    Devuelve (lista, excluidas).

    Origen:
      <tipo de bosque>           -> viene del catálogo de esa zona de vida
      Inventario                 -> está en el inventario (aunque también esté en el catálogo)
      Inventario (por confirmar) -> no aparece registrada en Colombia (catálogo y WCVP)
      Inventario (exótica)       -> solo si se desactiva el filtro de exóticas
    """
    base = catalogo if zona_nombre is None else catalogo[catalogo["Zona de vida"] == zona_nombre]
    filas, excluidas, claves_base = [], [], {}

    for _, r in base.iterrows():
        nombre = r["Nombre científico"]
        if excluir_genero and solo_hasta_genero(nombre):
            excluidas.append({"Nombre científico": nombre, "Motivo": "Solo hasta género",
                              "Viene de": "Catálogo"})
            continue
        fila = {c: r.get(c, "") for c in COLUMNAS}
        fila["Origen"] = r["Zona de vida"]
        claves_base.setdefault(_binomio(nombre), []).append(len(filas))
        filas.append(fila)

    en_catalogo = {_binomio(r["Nombre científico"]): r for _, r in catalogo.iterrows()}

    if inventario is not None:
        for _, r in inventario.iterrows():
            nombre, clave = r["nombre"], _binomio(r["nombre"])
            genero_solo = solo_hasta_genero(nombre)
            wcvp = None if genero_solo else _origen_colombia().get(clave)
            # El catálogo curado y la lista de exóticas mandan sobre WCVP
            exotica = es_no_apta_colombia(clave) or (
                wcvp == "introducida" and clave not in en_catalogo)

            if exotica and excluir_exoticas:
                motivo = "Exótica"
            elif genero_solo and excluir_genero:
                motivo = "Solo hasta género"
            else:
                motivo = None

            if not motivo and not genero_solo and clave in claves_base:
                for i in claves_base[clave]:
                    filas[i]["Origen"] = "Inventario"
                continue

            ref = None if genero_solo else en_catalogo.get(clave)
            nativa = ref is not None or wcvp == "nativa"
            origen = ("Inventario (exótica)" if exotica else "Inventario" if nativa
                      else "Inventario (por confirmar)")
            if not motivo and origen == "Inventario (por confirmar)" and excluir_por_confirmar:
                motivo = "Origen por confirmar"
            if motivo:
                excluidas.append({"Nombre científico": nombre, "Motivo": motivo,
                                  "Viene de": "Inventario"})
                continue

            filas.append({
                "Zona de vida": zona_nombre or "Sin zona asignada",
                "Nombre científico": nombre,
                "Nombre común": r["comun"] or (ref["Nombre común"] if ref is not None else ""),
                "Familia": r["familia"] or (ref["Familia"] if ref is not None else ""),
                "Grupo sucesional": ref["Grupo sucesional"] if ref is not None else "",
                "Amenaza (IUCN/Nacional)": amenaza_de(nombre),
                "Origen": origen,
            })

    return (pd.DataFrame(filas, columns=COLUMNAS),
            pd.DataFrame(excluidas, columns=["Nombre científico", "Motivo", "Viene de"]))
