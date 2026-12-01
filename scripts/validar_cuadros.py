"""Revisa los CSV de datos/cuadro_*.csv sin modificarlos.

Por cada cuadro y mes comprueba:
  1. Sumas: las filas suman la fila TOTAL en cada columna (y, donde aplica, las
     columnas de una fila suman su columna Total).
  2. Categorías: cada mes tiene todas las categorías que aparecen en algún mes.
  3. Nombres: una misma categoría se escribe igual en todos los meses.
Cada hallazgo se informa con el PDF y la página (de datos/cuadros_por_pdf.csv).

Uso: .venv\\Scripts\\python scripts\\validar_cuadros.py
"""

import csv
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

DATOS = Path(__file__).resolve().parent.parent / "datos"
TOL_PCT = 0.15  # tolerancia de redondeo para porcentajes


def num(s):
    s = (s or "").strip().replace("%", "").replace(",", ".")
    if s in ("", "-", "–", "—"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return None


def norm(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", s.lower())


def fmt(x):
    return f"{x:g}"


def main():
    ubic = {}
    for r in csv.DictReader(open(DATOS / "cuadros_por_pdf.csv", encoding="utf-8-sig")):
        lugar = f"{r['pdf']}.pdf, p. {r['pagina']}"
        ubic[(r["mes"], r["cuadro"])] = lugar
        if "nuevosregistrados" in norm(r["titulo"]):  # la serie no guarda cuadro_n
            ubic[(r["mes"], "")] = lugar

    hallazgos = []

    def anotar(archivo, mes, cuadro, tipo, detalle):
        hallazgos.append((archivo, mes, ubic.get((mes, cuadro), "?"), tipo, detalle))

    for f in sorted(DATOS.glob("cuadro_*.csv")):
        filas = list(csv.DictReader(open(f, encoding="utf-8-sig")))
        cols = list(filas[0])
        serie = "periodo" in cols
        por_mes = defaultdict(list)
        for r in filas:
            por_mes[r["mes"]].append(r)
        meses = sorted(por_mes)

        if serie:
            # cada reporte debe traer sus 13 meses con valor; un mismo periodo debe valer igual en todos
            valores = defaultdict(dict)
            for mes in meses:
                cu = por_mes[mes][0]["cuadro_n"] if "cuadro_n" in cols else ""
                for r in por_mes[mes]:
                    if num(r["valor"]) is None or r["valor"].strip() == "":
                        anotar(f.name, mes, cu, "valor faltante o ilegible",
                               f"periodo {r['periodo']}: '{r['valor']}'")
                    valores[r["periodo"]][mes] = r["valor"]
                if len(por_mes[mes]) != 13:
                    anotar(f.name, mes, cu, "categorías", f"{len(por_mes[mes])} meses en vez de 13")
            for periodo, vs in sorted(valores.items()):
                if len(set(vs.values())) > 1:
                    for mes, v in vs.items():
                        anotar(f.name, mes, por_mes[mes][0].get("cuadro_n", ""), "dato distinto entre reportes",
                               f"periodo {periodo} = {v}  (otros reportes: "
                               + ", ".join(f"{m}: {x}" for m, x in vs.items() if m != mes) + ")")
            continue

        etiq = cols[2]
        numericas = cols[3:]
        es_casos = "muertos" in f.name  # filas = casos, cambian cada mes

        # --- 1. sumas verticales
        for mes in meses:
            rs = por_mes[mes]
            cu = rs[0]["cuadro_n"]
            tot = [r for r in rs if r[etiq].strip().upper() == "TOTAL"]
            if len(tot) != 1:
                anotar(f.name, mes, cu, "fila TOTAL", f"{len(tot)} filas TOTAL")
                continue
            tot = tot[0]
            resto = [r for r in rs if r is not tot]
            for c in numericas:
                ilegibles = [r[etiq] for r in rs if num(r[c]) is None]
                if ilegibles:
                    anotar(f.name, mes, cu, "valor ilegible", f"columna '{c}' en: {ilegibles}")
                    continue
                suma = sum(num(r[c]) for r in resto)
                t = num(tot[c])
                if c == "%":
                    if abs(suma - 100) > TOL_PCT * max(1, len(resto)) / 2 or abs(t - 100) > 0.01:
                        anotar(f.name, mes, cu, "suma de %", f"las filas suman {suma:.1f}%; TOTAL dice {tot[c]}")
                elif abs(suma - t) > 1e-9 and resto:
                    anotar(f.name, mes, cu, "suma de filas ≠ TOTAL",
                           f"columna '{c}': filas suman {fmt(suma)}, TOTAL dice {fmt(t)}")

            # --- 1b. sumas horizontales: Total = suma de sus partes
            grupos = []
            if "autoridad" in f.name:
                total_col = next(c for c in numericas if c.upper() == "TOTAL")
                partes = [c for c in numericas if c not in (total_col, "%")]
                grupos.append((total_col, partes))
            if es_casos:
                for g in ("Muertos", "Heridos"):
                    tc = f"{g} Total"
                    grupos.append((tc, [c for c in numericas if c.startswith(g) and c != tc]))
            for tc, partes in grupos:
                for r in rs:
                    vals = [num(r[c]) for c in partes]
                    if num(r[tc]) is None or None in vals:
                        continue
                    if abs(sum(vals) - num(r[tc])) > 1e-9:
                        anotar(f.name, mes, cu, "suma de columnas ≠ Total",
                               f"fila '{r[etiq]}': {' + '.join(r[c] or '0' for c in partes)} "
                               f"= {fmt(sum(vals))}, pero '{tc}' dice {r[tc] or '(vacío)'}")

        if es_casos:
            continue  # los casos cambian de un mes a otro: no se exige el mismo listado

        # --- 2. categorías completas y 3. mismos nombres
        # (dos nombres que difieren en una letra se tratan como la misma categoría mal escrita)
        grafias = defaultdict(lambda: defaultdict(list))  # clave -> grafía -> [meses]
        for mes in meses:
            for r in por_mes[mes]:
                k = norm(r[etiq])
                k = next((g for g in grafias if _dist1(g, k)), k)
                grafias[k][r[etiq]].append(mes)
        for clave, variantes in grafias.items():
            presentes = {m for ms in variantes.values() for m in ms}
            nombre = max(variantes, key=lambda v: len(variantes[v]))
            for mes in meses:
                if mes not in presentes:
                    anotar(f.name, mes, por_mes[mes][0]["cuadro_n"], "categoría faltante",
                           f"no aparece '{nombre}' (sí está en {len(presentes)} de {len(meses)} meses)")
            if len(variantes) > 1:
                for v, ms in variantes.items():
                    if v != nombre:
                        for mes in ms:
                            anotar(f.name, mes, por_mes[mes][0]["cuadro_n"], "nombre escrito distinto",
                                   f"'{v}' en vez de '{nombre}' (como en {len(variantes[nombre])} meses)")

    salida = DATOS / "validacion_cuadros.csv"
    with open(salida, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["archivo", "mes", "pdf_pagina", "problema", "detalle"])
        w.writerows(sorted(hallazgos))
    for h in sorted(hallazgos):
        print(" | ".join(h))
    print(f"\n{len(hallazgos)} hallazgos -> {salida}")


def _dist1(a, b):
    """True si a y b difieren en una sola edición (sustitución, inserción o borrado)."""
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    if len(a) > len(b):
        a, b = b, a
    return any(a == b[:k] + b[k + 1:] for k in range(len(b)))


if __name__ == "__main__":
    main()
