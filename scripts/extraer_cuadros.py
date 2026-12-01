"""Extrae los cuadros numerados del OCR (datos/ocr/*/pagina-NN.json).

1. Lista los cuadros que aparece en cada PDF  -> datos/cuadros_por_pdf.csv
2. Por cada cuadro que se repite en todos los meses, escribe datos/<cuadro>.csv
   con una columna "mes" (AAAA-MM del reporte).

Los cuadros se emparejan entre meses por su TÍTULO sin la fecha, no por su
número. Cada valor se asigna a la columna cuyo encabezado está más cerca en
horizontal (coordenadas del OCR), así las celdas vacías no corren los valores.

Uso: .venv\\Scripts\\python scripts\\extraer_cuadros.py
"""

import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ocr_pdfs import agrupar_renglones  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
OCR = RAIZ / "datos" / "ocr"
SALIDA = RAIZ / "datos"

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "set", "oct", "nov", "dic"]
MESES_LARGOS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
                "setiembre", "septiembre", "octubre", "noviembre", "diciembre"]
RE_CUADRO = re.compile(r"^Cuadro\s*N[.°º\s]*\s*(\d+)", re.I)
RE_NUM = re.compile(r"^-?\d{1,3}([.,]\d+)?%?$|^-?\d+$|^[-–—]$")


def sin_tildes(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def es_num(t):
    return bool(RE_NUM.match(t.strip()))


def es_fila_meses(fila):
    return sum(sin_tildes(c["texto"]).lower().strip(". ")[:3] in MESES for c in fila) >= 3


def clave_titulo(titulo):
    """Título sin fechas, para emparejar el mismo cuadro entre meses."""
    t = sin_tildes(titulo).upper()
    t = re.sub(r"\b(" + "|".join(m.upper() for m in MESES_LARGOS) + r")\b", " ", t)
    t = re.sub(r"\b\d{4}(-\d{2,4})?\b", " ", t)
    t = re.sub(r"^PERU\s*:\s*", "", t)
    t = re.sub(r"[^A-Z/ ]", " ", t)
    return re.sub(r"\s+", " ", t).strip(" ,")


def nombre_archivo(clave):
    s = clave.lower().replace("/", " ")
    s = re.sub(r"\b(y|o|de|del|la|las|los|en|por|segun|a)\b", " ", s)
    return "cuadro_" + re.sub(r"\s+", "_", s.strip())


def limpiar_encabezado(t):
    t = t.strip()
    return "%" if re.fullmatch(r"[0-9/]*%", t) else t


def mes_de(carpeta):
    m = re.search(r"-(\d{4})-(\d{2})-", carpeta)
    return f"{m.group(1)}-{m.group(2)}"


def renglones_pdf(carpeta):
    """Todos los renglones del PDF en orden, sin el encabezado ni el pie de página."""
    filas = []
    for f in sorted(carpeta.glob("pagina-*.json")):
        pag = json.loads(f.read_text(encoding="utf-8"))
        for fila in agrupar_renglones(pag["cajas"]):
            texto = " ".join(c["texto"] for c in fila)
            if texto.startswith("Reporte Mensual de Conflictos") or texto.startswith("ADJUNT"):
                continue
            for c in fila:
                c["pagina"] = pag["pagina"]
            filas.append(fila)
    return filas


def centro(c):
    return (c["x0"] + c["x1"]) / 2


def texto_fila(fila):
    return " ".join(c["texto"] for c in fila)


def agrupar_columnas(celdas, margen=3):
    """Agrupa en una columna las celdas del encabezado que se superponen en horizontal."""
    grupos, fin = [], None
    for c in sorted(celdas, key=lambda c: c["x0"]):
        if grupos and c["x0"] < fin - margen:
            grupos[-1].append(c)
            fin = max(fin, c["x1"])
        else:
            grupos.append([c])
            fin = c["x1"]
    return grupos


def clave_col(nombre):
    return re.sub(r"[^a-z%]", "", sin_tildes(nombre).lower())


def np_media(grupo):
    return sum(centro(c) for c in grupo) / len(grupo)


def mas_cercano(x, centros):
    return min(range(len(centros)), key=lambda k: abs(centros[k] - x))


def parsear_cuadro(filas, i):
    """filas[i] es el renglón 'Cuadro N° X'. Devuelve dict con título, columnas y filas."""
    numero = int(RE_CUADRO.match(filas[i][0]["texto"]).group(1))
    pagina = filas[i][0]["pagina"]

    def fin_de_cuadro(j):
        """El cuadro termina en 'Fuente', en otro 'Cuadro N°' o al cambiar de página."""
        return (j >= len(filas) or filas[j][0]["pagina"] != pagina
                or sin_tildes(filas[j][0]["texto"]).upper().startswith("FUENTE")
                or RE_CUADRO.match(filas[j][0]["texto"]))

    # título: uno o más renglones (sigue si el anterior termina en coma)
    j = i + 1
    titulo = []
    while not fin_de_cuadro(j) and (not titulo or titulo[-1].rstrip().endswith(",")):
        titulo.append(texto_fila(filas[j]))
        j += 1
    unidad = ""
    if not fin_de_cuadro(j) and filas[j][0]["texto"].startswith("("):
        unidad = texto_fila(filas[j])
        j += 1

    # encabezado: hasta la fila TOTAL (tablas con etiquetas) o hasta la fila de meses (series)
    # ("TOTAL" en mayúsculas es la fila de datos; "Total" en el encabezado es nombre de columna)
    encabezado, serie, cuerpo = [], False, []
    while not fin_de_cuadro(j):
        fila = filas[j]
        izq = min(fila, key=lambda c: c["x0"])
        if izq["texto"].strip(" .:") == "TOTAL":  # en la columna de etiquetas, no como nombre de columna
            # el OCR a veces junta en un renglón restos del encabezado con la fila TOTAL
            resto = [c for c in fila if c["texto"].strip(" .:") != "TOTAL" and not es_num(c["texto"])]
            if resto:
                encabezado.append(resto)
                cuerpo.append([c for c in fila if c not in resto])
                j += 1
            break
        encabezado.append(fila)
        j += 1
        if es_fila_meses(fila):
            serie = True
            break

    while not fin_de_cuadro(j):
        cuerpo.append(filas[j])
        j += 1

    if serie:
        # columnas = los meses; todas las celdas del cuerpo son una sola fila de valores
        meses_fila = sorted(encabezado[-1], key=centro)
        columnas = [c["texto"] for c in meses_fila]
        centros = [centro(c) for c in meses_fila]
        valores = [""] * len(columnas)
        for c in (c for f in cuerpo for c in f):
            k = mas_cercano(centro(c), centros)
            valores[k] = (valores[k] + " " + c["texto"]).strip()
        filas_datos = [valores] if cuerpo else []
    else:
        # renglón de grupos (p. ej. "Muertos | Heridos"): el de arriba, con pocas celdas
        grupos_fila = []
        celdas_enc = [c for f in encabezado for c in f]
        n_hojas = len(agrupar_columnas(celdas_enc))
        if len(encabezado) >= 2 and 2 <= len(encabezado[0]) <= (n_hojas - 1) / 2:
            grupos_fila = encabezado[0]
            celdas_enc = [c for f in encabezado[1:] for c in f]
        cols = agrupar_columnas(celdas_enc)
        centros = [np_media(g) for g in cols]
        columnas = []
        for k, g in enumerate(cols):
            nombre = " ".join(limpiar_encabezado(c["texto"]) for c in sorted(g, key=lambda c: c["y0"]))
            if grupos_fila and k > 0:
                cg = [centro(c) for c in grupos_fila]
                nombre = grupos_fila[mas_cercano(centros[k], cg)]["texto"] + " " + nombre
            columnas.append(nombre)

        # filas: la 1.ª columna es la etiqueta (texto); los números van a la columna más cercana
        filas_datos = []
        pendiente = ""
        for f in cuerpo:
            nums = [c for c in f if es_num(c["texto"])]
            etiqueta = " ".join(c["texto"] for c in f if not es_num(c["texto"]))
            es_total = sin_tildes(etiqueta).upper().startswith("TOTAL")
            if nums and not etiqueta and filas_datos:
                # valores sueltos un poco desalineados: completan la fila anterior
                for c in nums:
                    k = 1 + mas_cercano(centro(c), centros[1:])
                    filas_datos[-1][k] = (filas_datos[-1][k] + " " + c["texto"]).strip()
                continue
            if not nums and not es_total:
                if etiqueta[:1].islower() or etiqueta.startswith("(") and filas_datos:  # sigue la etiqueta anterior
                    filas_datos[-1][0] += " " + etiqueta
                else:                                        # etiqueta que sigue en el renglón de abajo
                    pendiente = (pendiente + " " + etiqueta).strip()
                continue
            # "(Loreto) CASO: ..." -> "(Loreto)" es el final de la etiqueta anterior
            m = re.match(r"^(.+?)\s+(CASO:.*)$", etiqueta, re.I)
            if m and filas_datos and not pendiente:
                filas_datos[-1][0] += " " + m.group(1)
                etiqueta = m.group(2)
            v = [""] * len(columnas)
            v[0] = (pendiente + " " + etiqueta).strip()
            pendiente = ""
            for c in nums:
                k = 1 + mas_cercano(centro(c), centros[1:])
                v[k] = (v[k] + " " + c["texto"]).strip()
            filas_datos.append(v)
        if pendiente and filas_datos:
            filas_datos[-1][0] += " " + pendiente

    return {"numero": numero, "titulo": " ".join(titulo), "unidad": unidad,
            "serie": serie, "columnas": columnas, "filas": filas_datos, "fin": j}


def periodos_serie(mes, n):
    """Los n meses que terminan en el mes del reporte, como 'AAAA-MM'."""
    a, m = map(int, mes.split("-"))
    out = []
    for _ in range(n):
        out.append(f"{a}-{m:02d}")
        m -= 1
        if m == 0:
            a, m = a - 1, 12
    return out[::-1]


def main():
    carpetas = sorted(p for p in OCR.iterdir() if p.is_dir())
    todos = defaultdict(dict)  # clave -> {mes: cuadro}
    inventario = []
    for carpeta in carpetas:
        mes = mes_de(carpeta.name)
        filas = renglones_pdf(carpeta)
        i = 0
        while i < len(filas):
            if RE_CUADRO.match(filas[i][0]["texto"]):
                cu = parsear_cuadro(filas, i)
                cu["clave"] = clave_titulo(cu["titulo"])
                cu["pagina"] = filas[i][0]["pagina"]
                todos[cu["clave"]][mes] = cu
                inventario.append({"pdf": carpeta.name, "mes": mes, "pagina": cu["pagina"],
                                   "cuadro": cu["numero"], "titulo": cu["titulo"],
                                   "filas": len(cu["filas"])})
                i = max(cu["fin"], i + 1)
            else:
                i += 1

    with open(SALIDA / "cuadros_por_pdf.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(inventario[0]))
        w.writeheader()
        w.writerows(inventario)

    meses = [mes_de(c.name) for c in carpetas]
    resumen = {}
    for clave, por_mes in todos.items():
        if set(por_mes) != set(meses):
            print(f"(no está en todos los meses, se omite) {clave}: {sorted(por_mes)}")
            continue
        serie = next(iter(por_mes.values()))["serie"]
        # nombres de columnas: el encabezado más frecuente entre meses. Los valores se
        # alinean por NOMBRE de columna (el orden puede cambiar de un mes a otro).
        columnas = list(Counter(tuple(c["columnas"]) for c in por_mes.values()).most_common(1)[0][0])
        if not serie:
            for cu in por_mes.values():
                for nombre in cu["columnas"][1:]:
                    if clave_col(nombre) not in [clave_col(c) for c in columnas]:
                        print(f"AVISO {clave} {cu['numero']}: columna nueva '{nombre}'")
                        columnas.append(nombre)
        archivo = SALIDA / f"{nombre_archivo(clave)}.csv"
        with open(archivo, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            if serie:
                w.writerow(["mes", "periodo", "etiqueta_ocr", "valor"])
            else:
                w.writerow(["mes", "cuadro_n"] + columnas)
            conteo = {}
            for mes in meses:
                cu = por_mes[mes]
                if serie:
                    periodos = periodos_serie(mes, len(cu["columnas"]))
                    n = 0
                    for p, etiqueta, v in zip(periodos, cu["columnas"], cu["filas"][0]):
                        w.writerow([mes, p, etiqueta, v])
                        n += 1
                else:
                    pos = [0] + [[clave_col(c) for c in columnas].index(clave_col(n)) for n in cu["columnas"][1:]]
                    for fila in cu["filas"]:
                        salida = [""] * len(columnas)
                        for k, v in zip(pos, fila):
                            salida[k] = v
                        w.writerow([mes, cu["numero"]] + salida)
                    n = len(cu["filas"])
                conteo[mes] = n
        resumen[archivo.name] = conteo

    with open(SALIDA / "filas_por_cuadro_y_mes.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["archivo"] + meses)
        for nombre, conteo in resumen.items():
            w.writerow([nombre] + [conteo[m] for m in meses])
    print(f"{len(inventario)} cuadros en {len(carpetas)} PDFs; {len(resumen)} CSV escritos en {SALIDA}")


if __name__ == "__main__":
    main()
