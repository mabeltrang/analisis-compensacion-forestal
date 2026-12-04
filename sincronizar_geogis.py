# -*- coding: utf-8 -*-
"""
sincronizar_geogis.py  (va en la raíz del repo analisis-compensacion-forestal)

Conecta tus datos de amenaza (los CSV de este repo) con el catálogo de especies
de GeoGIS usando su API. Tres comandos, de menor a mayor riesgo:

  1) revisar   -> SOLO LEE. Baja todas las especies de GeoGIS, las compara con
                  tus CSV y genera un Excel con lo que no coincide.
  2) preparar  -> SOLO LEE. Recibe una lista de nombres, mira cuáles no están
                  en GeoGIS y arma fichas.csv con todo lo que se puede llenar
                  solo (GBIF + tus CSV). Tú completas Uso y Distribución.
  3) cargar    -> Lee fichas.csv. Sin --aplicar solo muestra qué haría.
                  Con --aplicar crea las especies en GeoGIS (POST).
  4) corregir  -> Compara GeoGIS con tus CSV y corrige UICN, MADS y CITES donde
                  tus CSV traen un dato explícito distinto. Sin --aplicar solo
                  escribe cambios_propuestos.csv. Con --aplicar guarda primero
                  un respaldo de TODO GeoGIS y luego hace los PATCH.
                  Por defecto nunca cambia un dato por "no aparece en el CSV".
                  Con --csv-completo SÍ lo hace para MADS y CITES (no nombrada =
                  No aplica), salvo en nombres dudosos (typos, duplicados) y "sp".
                  Para UICN existe --uicn-completo, pero NO se recomienda: el CSV
                  de UICN tiene huecos (ej. Leucaena leucocephala) y nombres nuevos
                  (ej. Neltuma juliflora en vez de Prosopis juliflora).

Sinónimos: el archivo config/sinonimos_geogis.csv (columnas alias,nombre_geogis)
dice "este nombre de tus CSV es esta especie de GeoGIS". Ejemplo: Neltuma juliflora
(nombre actual en el CSV de UICN) -> Prosopis juliflora (nombre en GeoGIS). 'corregir'
lo usa para emparejar; 'preparar' lo va completando solo.

Opción útil en cargar y corregir:  --solo "Tectona grandis"  (una sola especie,
para la primera prueba real).

Cómo se autentica (elige una):
  GEOGIS_API_KEY                      llave que te dio el administrador. Por defecto se
                                      envía como cabecera X-API-Key; si no funciona,
                                      prueba GEOGIS_API_KEY_MODO=bearer
  GEOGIS_JWT                          token ya obtenido, o
  AUTH_URL + GEOGIS_USER + GEOGIS_PASSWORD   el script hace el login solo
                                      (POST {AUTH_URL}/auth/login/)
Otras variables:
  GEOGIS_BASE   por defecto https://geogis.uner.gy
  GBIF_BASE     por defecto https://api.gbif.org/v1
"""
import argparse
import csv
import difflib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))

GEOGIS_BASE = os.environ.get("GEOGIS_BASE", "https://geogis.uner.gy").rstrip("/")
GBIF_BASE = os.environ.get("GBIF_BASE", "https://api.gbif.org/v1").rstrip("/")
SINONIMOS = RAIZ / "config" / "sinonimos_geogis.csv"  # alias,nombre_geogis

# Textos EXACTOS de los desplegables de GeoGIS (UICN y MADS comparten lista).
ETIQUETAS = {
    "CR": "Peligro crítico (CR)", "EN": "Peligro (EN)", "VU": "Vulnerable (VU)",
    "NT": "Casi amenazado (NT)", "LC": "Preocupación menor (LC)",
    "DD": "Datos insuficientes (DD)", "NE": "No evaluado (NE)",
    "NA": "No aplica (NA)",
}
USOS = ["Actividades productivas", "Uso cultural", "Otro", "Subsistencia", "Cultivo"]
DISTRIBUCIONES = ["Cosmopolita", "Casi endémica", "Restringida", "Endémica"]

COLS_FICHA = [
    "nombre_buscado", "scientific", "common", "division", "clase", "order",
    "gender", "family", "cites", "uicn", "mads", "uso", "distribution",
    "nota",
]


# ───────────────────────── GeoGIS (API) ─────────────────────────
_JWT = []


def _cabecera_auth():
    """Devuelve la cabecera de autenticación según lo que haya definido el usuario."""
    llave = os.environ.get("GEOGIS_API_KEY")
    if llave:
        modo = os.environ.get("GEOGIS_API_KEY_MODO", "x-api-key").lower()
        if modo == "bearer":
            return {"Authorization": f"Bearer {llave}"}
        return {"X-API-Key": llave}
    return {"Authorization": f"Bearer {_token()}"}


def _token():
    if _JWT:
        return _JWT[0]
    jwt = os.environ.get("GEOGIS_JWT")
    if not jwt:
        auth = os.environ.get("AUTH_URL", "").rstrip("/")
        user, clave = os.environ.get("GEOGIS_USER"), os.environ.get("GEOGIS_PASSWORD")
        if not (auth and user and clave):
            sys.exit("Falta autenticación: define GEOGIS_JWT, o AUTH_URL + "
                     "GEOGIS_USER + GEOGIS_PASSWORD.")
        req = urllib.request.Request(
            f"{auth}/auth/login/", method="POST",
            data=json.dumps({"username": user, "password": clave}).encode(),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                jwt = json.loads(r.read()).get("access")
        except urllib.error.HTTPError as e:
            sys.exit(f"El login falló ({e.code}): revisa usuario y contraseña.")
        if not jwt:
            sys.exit("El login no devolvió token de acceso.")
    _JWT.append(jwt)
    return jwt


def _geogis(metodo, ruta, cuerpo=None):
    url = ruta if ruta.startswith("http") else f"{GEOGIS_BASE}{ruta}"
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(url, data=datos, method=metodo, headers={
        **_cabecera_auth(), "Content-Type": "application/json",
        "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        sys.exit(f"GeoGIS respondió {e.code} en {metodo} {ruta}: "
                 f"{e.read().decode('utf-8', 'replace')[:300]}")


def _listar(ruta):
    sep = "&" if "?" in ruta else "?"
    url, todos = f"{ruta}{sep}page_size=200", []
    while url:
        pag = _geogis("GET", url)
        todos += pag["results"]
        url = pag.get("next")
    return todos


def especies_geogis():
    return _listar("/forest/specie/")


def familias_geogis():
    return {f["name"].lower(): f["id"] for f in _listar("/forest/family-specie/")}


# ───────────────────────── Amenaza (tus CSV) ─────────────────────────
def _cargar_reglas():
    from config.generos_alta_amenaza import es_genero_alta_amenaza
    from config.nombres import es_indeterminado, norm_especie
    from core.inventario import _cargar_indices
    mads, mads_gen, cites, cites_gen, uicn = _cargar_indices()
    # Especies que el CSV de CITES nombra a nivel de especie (incluso con "NC" =
    # no listada). Si la especie tiene fila propia, esa fila manda sobre el
    # listado del género (ej. Pterocarpus officinalis es NC aunque el género sea II).
    con_fila, gen_mixto = set(), set()
    with open(RAIZ / "config" / "Listado_CITES.csv", newline="", encoding="utf-8") as f:
        for fila in csv.DictReader(f):
            rango = (fila.get("RankName") or "").strip().upper()
            if rango == "GENUS" and "NC" in (fila.get("CurrentListing") or ""):
                gen_mixto.add(norm_especie(fila.get("Genus", "")))  # ej. "II/NC"
            if rango in ("SPECIES", "SUBSPECIES"):
                g, e = norm_especie(fila.get("Genus", "")), norm_especie(fila.get("Species", ""))
                if g and e:
                    con_fila.add(f"{g} {e}")
    return dict(norm=norm_especie, indet=es_indeterminado,
                alta=es_genero_alta_amenaza, mads=mads, mads_gen=mads_gen,
                cites=cites, cites_gen=cites_gen, uicn=uicn, cites_fila=con_fila, gen_mixto=gen_mixto)


def _cites_de(n, R):
    """Apéndice CITES de un nombre normalizado: la fila de la especie manda;
    solo si la especie no tiene fila se hereda el listado del género."""
    if n in R["cites_fila"]:
        return R["cites"].get(n)
    gen = n.split()[0] if n.split() else ""
    if gen in R["gen_mixto"]:  # género con especies listadas y otras NC: no se hereda
        return None
    return R["cites_gen"].get(gen)


def amenaza(nombre, R):
    """Devuelve (uicn, mads, cites, aviso). uicn/mads: códigos CR..NA; '' = sin dato.
    cites: 'I','II','III' o None.

    Nombre indeterminado ('Genero sp'): UICN y MADS = NA, salvo que el género
    esté en tu lista de géneros de alta amenaza (config/generos_alta_amenaza.py).
    CITES hereda el listado del género (igual que la app de compensación)."""
    n = R["norm"](nombre)
    gen = n.split()[0] if n.split() else ""
    cites = _cites_de(n, R)
    if R["indet"](n):
        mads = "NA"
        if R["alta"](gen) and R["mads_gen"].get(gen, "LC") != "LC":
            mads = R["mads_gen"][gen]
        return "NA", mads, R["cites_gen"].get(gen), "nombre indeterminado (solo género)"
    uicn = R["uicn"].get(" ".join(n.split()[:2]), "")
    aviso = "" if uicn else "UICN: no está en Listado_UICN.csv"
    if n not in R["cites_fila"] and gen in R["gen_mixto"]:
        aviso += "; CITES: el género tiene listados mixtos (II/NC), no se heredó"
    return uicn, R["mads"].get(n, "NA"), cites, aviso


def _codigo(etiqueta):
    m = re.search(r"\((\w+)\)\s*$", etiqueta or "")
    return m.group(1) if m else ""


def _cites_codigo(txt):
    m = re.search(r"\b(I{1,3})\b\s*$", txt or "")
    return m.group(1) if m else None


def _cites_txt(cod):
    return f"Apéndice {cod}" if cod else "No aplica"


# ───────────────────────── GBIF ─────────────────────────
def _gbif(ruta):
    try:
        with urllib.request.urlopen(f"{GBIF_BASE}{ruta}", timeout=15) as r:
            return json.loads(r.read())
    except Exception:
        return None


def gbif_ficha(nombre):
    """Nombre aceptado + taxonomía + nombre común. None si GBIF no responde."""
    q = urllib.parse.urlencode({"name": nombre, "kingdom": "Plantae"})
    m = _gbif(f"/species/match?{q}")
    if m is None:
        return None
    if m.get("matchType") != "EXACT" or "usageKey" not in m:
        return {"_aviso": f"GBIF no la reconoce con certeza (match {m.get('matchType')})"}
    clave, aviso = m["usageKey"], ""
    if m.get("synonym") and m.get("acceptedUsageKey"):
        clave = m["acceptedUsageKey"]
        acept = _gbif(f"/species/{clave}") or {}
        m = {**m, **{k: acept[k] for k in
                     ("canonicalName", "phylum", "class", "order", "family", "genus")
                     if k in acept}}
        aviso = f"'{nombre}' es sinónimo de '{m.get('canonicalName')}'"
    comun = ""
    vn = _gbif(f"/species/{clave}/vernacularNames?limit=50") or {}
    es = [v["vernacularName"] for v in vn.get("results", []) if v.get("language") == "spa"]
    if es:
        comun = es[0]
    return {"scientific": m.get("canonicalName", nombre), "common": comun,
            "division": m.get("phylum", ""), "clase": m.get("class", ""),
            "order": m.get("order", ""), "gender": m.get("genus", ""),
            "family": m.get("family", ""), "_aviso": aviso}


# ───────────────────────── Sinónimos (tu CSV) ─────────────────────────
def _leer_sinonimos():
    if not SINONIMOS.exists():
        return {}
    with open(SINONIMOS, newline="", encoding="utf-8-sig") as f:
        return {r["alias"].strip().lower(): r["nombre_geogis"].strip()
                for r in csv.DictReader(f)}


def _alias_por_especie(norm):
    """{nombre de GeoGIS normalizado: [alias normalizados]} desde sinonimos_geogis.csv."""
    out = {}
    for alias, nombre in _leer_sinonimos().items():
        out.setdefault(norm(nombre), []).append(norm(alias))
    return out


def _anotar_sinonimo(alias, nombre):
    nuevo = not SINONIMOS.exists()
    with open(SINONIMOS, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if nuevo:
            w.writerow(["alias", "nombre_geogis"])
        w.writerow([alias, nombre])


# ───────────────────────── Comandos ─────────────────────────
def cmd_revisar(args):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    R = _cargar_reglas()
    esp = especies_geogis()
    amen, nom = [], []
    for e in esp:
        n = e["scientific"]
        parts = n.split()
        if len(parts) < 2 or parts[1].startswith("sp"):
            nom.append((n, "Nombre indeterminado (sp)", "Solo género: UICN/MADS = NA salvo género de alta amenaza"))
            continue
        uicn, mads, cites, aviso = amenaza(n, R)
        gu, gm = _codigo(e.get("uicn")), _codigo(e.get("mads"))
        gc = _cites_codigo(e.get("cites"))
        if not uicn:
            amen.append((n, "UICN", gu, "(no está en el CSV)", "Consultar UICN / revisar nombre"))
        elif uicn != gu:
            amen.append((n, "UICN", gu, uicn, "Distinto: confirmar cuál es el vigente"))
        if mads != gm and not (mads == "NA" and gm == "NE"):
            amen.append((n, "MADS", gm, mads, "Distinto: confirmar"))
        if cites != gc:
            amen.append((n, "CITES", gc or "No aplica", cites or "No aplica", "Distinto: confirmar"))
        if parts[0].lower() != (e.get("gender") or "").lower():
            nom.append((n, f"Género escrito '{e.get('gender')}' no coincide", "Probable error de digitación"))
    nombres = sorted(e["scientific"] for e in esp)
    for i, a in enumerate(nombres):
        for b in nombres[i + 1:i + 4]:
            if a.split()[0] == b.split()[0] and difflib.SequenceMatcher(None, a, b).ratio() > 0.9:
                nom.append((a, f"Casi igual a '{b}'", "Probable duplicado o error de digitación"))
    wb = Workbook()
    for hoja, enc, filas in (
        (wb.active, ["Especie", "Campo", "GeoGIS hoy", "Tus CSV", "Qué hacer"], amen),
        (wb.create_sheet(), ["Especie", "Problema", "Comentario"], nom),
    ):
        hoja.append(enc)
        for fila in filas:
            hoja.append(list(fila))
        for c in hoja[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="2E7D32")
        hoja.freeze_panes = "A2"
    wb.worksheets[0].title, wb.worksheets[1].title = "Amenaza a revisar", "Nombres"
    wb.save(args.salida)
    print(f"{len(esp)} especies revisadas -> {args.salida} "
          f"({len(amen)} de amenaza, {len(nom)} de nombres)")


def _leer_nombres(ruta):
    with open(ruta, newline="", encoding="utf-8-sig") as f:
        filas = list(csv.reader(f))
    enc = [c.strip().lower() for c in filas[0]] if filas else []
    col = next((i for i, c in enumerate(enc) if "cient" in c), 0)
    ini = 1 if any("cient" in c for c in enc) else 0
    return [" ".join(r[col].split()) for r in filas[ini:] if len(r) > col and r[col].strip()]


def cmd_preparar(args):
    R = _cargar_reglas()
    existentes = {e["scientific"].lower(): e["scientific"] for e in especies_geogis()}
    familias = familias_geogis()
    sinon = _leer_sinonimos()
    fichas, ya = [], 0
    for nombre in dict.fromkeys(_leer_nombres(args.nombres)):
        k = nombre.lower()
        if k in existentes or sinon.get(k, "").lower() in existentes:
            ya += 1
            continue
        g = gbif_ficha(nombre)
        notas = []
        if g is None:
            notas.append("GBIF no respondió: llenar taxonomía a mano")
            g = {}
        notas.append(g.pop("_aviso", ""))
        acept = g.get("scientific", nombre)
        if acept.lower() in existentes:  # el nombre buscado era sinónimo de uno ya cargado
            _anotar_sinonimo(nombre, existentes[acept.lower()])
            print(f"  {nombre} -> ya está en GeoGIS como {existentes[acept.lower()]} (sinónimo anotado)")
            ya += 1
            continue
        uicn, mads, cites, aviso = amenaza(acept, R)
        notas.append(aviso)
        if g.get("family") and g["family"].lower() not in familias:
            notas.append(f"Familia {g['family']} no existe en GeoGIS: crearla primero")
        fichas.append({
            "nombre_buscado": nombre, "scientific": acept,
            "common": g.get("common", ""), "division": g.get("division", ""),
            "clase": g.get("clase", ""), "order": g.get("order", ""),
            "gender": g.get("gender", acept.split()[0]),
            "family": g.get("family", ""),
            "cites": _cites_txt(cites), "uicn": ETIQUETAS.get(uicn, ""),
            "mads": ETIQUETAS.get(mads, ""), "uso": "", "distribution": "",
            "nota": "; ".join(x for x in notas if x),
        })
    with open(args.salida, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLS_FICHA)
        w.writeheader()
        w.writerows(fichas)
    print(f"{ya} ya estaban en GeoGIS; {len(fichas)} nuevas -> {args.salida}")
    print("Completa en el Excel: uso, distribution (y lo que diga 'nota'). "
          f"Usos válidos: {', '.join(USOS)}. Distribuciones: {', '.join(DISTRIBUCIONES)}.")


def cmd_cargar(args):
    familias = familias_geogis()
    with open(args.fichas, newline="", encoding="utf-8-sig") as f:
        fichas = list(csv.DictReader(f))
    if args.solo:
        fichas = [r for r in fichas if r["scientific"].lower() == args.solo.lower()]
    listas, incompletas = [], []
    for r in fichas:
        falta = [c for c in ("scientific", "common", "uicn", "mads", "cites", "uso", "distribution", "family")
                 if not (r.get(c) or "").strip()]
        if r.get("uso") and r["uso"] not in USOS:
            falta.append(f"uso inválido '{r['uso']}'")
        if r.get("distribution") and r["distribution"] not in DISTRIBUCIONES:
            falta.append(f"distribution inválida '{r['distribution']}'")
        fam = familias.get((r.get("family") or "").lower())
        if r.get("family") and fam is None:
            falta.append("familia no existe en GeoGIS")
        if falta:
            incompletas.append((r["scientific"], falta))
            continue
        listas.append({
            "scientific": r["scientific"], "common": r["common"],
            "division": r["division"], "clase": r["clase"], "order": r["order"],
            "gender": r["gender"], "cites": r["cites"], "uicn": r["uicn"],
            "mads": r["mads"], "uso": r["uso"], "distribution": r["distribution"],
            "family": fam, "veda": None})
    for n, falta in incompletas:
        print(f"  FALTA en {n}: {', '.join(falta)}")
    print(f"{len(listas)} listas, {len(incompletas)} incompletas.")
    if not args.aplicar:
        print("Simulacro: no se escribió nada en GeoGIS. Repite con --aplicar para crearlas.")
        return
    for cuerpo in listas:
        _geogis("POST", "/forest/specie/", cuerpo)
        print(f"  creada: {cuerpo['scientific']}")


def _nombres_dudosos(esp):
    """Nombres con pinta de error de digitación, duplicado o sinónimo: no se
    deben 'corregir' hasta arreglar el nombre (si no, el CSV 'no dice nada' por
    culpa del nombre y no de la especie)."""
    dudosos = set()
    for e in esp:
        n = e["scientific"]
        if n.split()[0].lower() != (e.get("gender") or "").lower():
            dudosos.add(n)
    nombres = sorted(e["scientific"] for e in esp)
    for i, a in enumerate(nombres):
        for b in nombres[i + 1:i + 4]:
            if a.split()[0] == b.split()[0] and difflib.SequenceMatcher(None, a, b).ratio() > 0.9:
                dudosos.update((a, b))
    return dudosos


def cmd_corregir(args):
    import datetime
    R = _cargar_reglas()
    esp = especies_geogis()
    alias = _alias_por_especie(R["norm"])
    dudosos = _nombres_dudosos(esp) if args.csv_completo else set()
    # Un nombre dudoso por género distinto o sinónimo ya resuelto con alias deja de serlo.
    dudosos = {d for d in dudosos if R["norm"](d) not in alias}
    objetivo = [e for e in esp if not args.solo or e["scientific"].lower() == args.solo.lower()]
    if args.solo and not objetivo:
        sys.exit(f"'{args.solo}' no está en GeoGIS.")
    cambios = []  # (nombre, {campo: nuevo}, filas para mostrar)
    for e in objetivo:
        n = e["scientific"]
        parts = n.split()
        if len(parts) < 2 or parts[1].startswith("sp"):
            continue  # solo género: no se corrige a ciegas
        nn = R["norm"](n)
        gen = nn.split()[0]
        nuevo, filas = {}, []
        # Nombres con los que esta especie puede aparecer en tus CSV: el suyo y sus alias.
        cand = [nn] + alias.get(nn, [])
        u = next((x for x in (R["uicn"].get(" ".join(c.split()[:2])) for c in cand) if x), None)
        if u in ETIQUETAS and u != _codigo(e.get("uicn")):
            nuevo["uicn"] = ETIQUETAS[u]
            filas.append(("UICN", e.get("uicn"), ETIQUETAS[u]))
        m = next((x for x in (R["mads"].get(c) for c in cand) if x is not None), None)
        if m in ETIQUETAS and m != _codigo(e.get("mads")):
            nuevo["mads"] = ETIQUETAS[m]
            filas.append(("MADS", e.get("mads"), ETIQUETAS[m]))
        c = next((x for x in (_cites_de(c, R) for c in cand) if x is not None), None)
        if c and c != _cites_codigo(e.get("cites")):
            nuevo["cites"] = _cites_txt(c)
            filas.append(("CITES", e.get("cites"), _cites_txt(c)))
        if args.csv_completo and n in dudosos:
            print(f"  nombre dudoso, no se tocó lo que el CSV no dice: {n}")
        elif args.csv_completo:
            # Tus CSV son la verdad completa: si no la nombran, no está listada.
            if args.uicn_completo and not u and "uicn" not in nuevo and _codigo(e.get("uicn")) != "NE":
                nuevo["uicn"] = ETIQUETAS["NE"]
                filas.append(("UICN", e.get("uicn"), ETIQUETAS["NE"]))
            if m is None and "mads" not in nuevo and _codigo(e.get("mads")) != "NA":
                nuevo["mads"] = ETIQUETAS["NA"]
                filas.append(("MADS", e.get("mads"), ETIQUETAS["NA"]))
            if c is None and "cites" not in nuevo and _cites_codigo(e.get("cites")):
                nuevo["cites"] = _cites_txt(None)
                filas.append(("CITES", e.get("cites"), _cites_txt(None)))
        if nuevo:
            cambios.append((n, nuevo, filas))
    with open(args.salida, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["especie", "campo", "GeoGIS hoy", "pasaría a"])
        for n, _, filas in cambios:
            for campo, antes, despues in filas:
                w.writerow([n, campo, antes, despues])
    total = sum(len(f) for _, _, f in cambios)
    print(f"{len(cambios)} especies con {total} cambios -> {args.salida}")
    if not args.aplicar:
        print("Simulacro: no se escribió nada en GeoGIS. Revisa el archivo y repite con --aplicar.")
        return
    respaldo = f"respaldo_geogis_{datetime.date.today():%Y%m%d}.json"
    with open(respaldo, "w", encoding="utf-8") as f:
        json.dump(esp, f, ensure_ascii=False, indent=1)
    print(f"Respaldo de las {len(esp)} especies actuales -> {respaldo}")
    for n, nuevo, _ in cambios:
        _geogis("PATCH", f"/forest/specie/{urllib.parse.quote(n, safe='')}/", nuevo)
        print(f"  corregida: {n} {list(nuevo)}")


def cmd_probar(args):
    """Prueba de solo lectura: ¿la llave entra a GeoGIS? No cambia nada."""
    pag = _geogis("GET", "/forest/specie/?page_size=1")
    print(f"OK: la llave funciona. GeoGIS tiene {pag.get('count')} especies.")
    print("Esto solo LEYÓ. Para saber si también puede ESCRIBIR, usa el paso de "
          "prueba con una sola especie (corregir --solo ... --aplicar).")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("probar")
    a = s.add_parser("revisar"); a.add_argument("--salida", default="revision_geogis.xlsx")
    b = s.add_parser("preparar"); b.add_argument("nombres"); b.add_argument("--salida", default="fichas.csv")
    c = s.add_parser("cargar"); c.add_argument("fichas"); c.add_argument("--aplicar", action="store_true")
    c.add_argument("--solo")
    d = s.add_parser("corregir"); d.add_argument("--aplicar", action="store_true")
    d.add_argument("--solo"); d.add_argument("--salida", default="cambios_propuestos.csv")
    d.add_argument("--csv-completo", action="store_true",
                   help="tratar los CSV de MADS y CITES como listas completas: lo que "
                        "no nombran queda MADS=No aplica, CITES=No aplica")
    d.add_argument("--uicn-completo", action="store_true",
                   help="ADEMÁS tratar el CSV de UICN como completo (UICN no nombrada = "
                        "No evaluado). No recomendado: el CSV tiene huecos y nombres viejos")
    args = p.parse_args()
    {"probar": cmd_probar, "revisar": cmd_revisar, "preparar": cmd_preparar, "cargar": cmd_cargar,
     "corregir": cmd_corregir}[args.cmd](args)


if __name__ == "__main__":
    main()
