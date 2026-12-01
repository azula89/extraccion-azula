"""Arma datos/radios.csv a partir de las transcripciones y de una anotación manual.

Entradas:
  datos/transcripciones/<audio>.json   (de scripts/transcribir_audios.py)
  datos/anotaciones_radios.csv          tramos anotados a mano:
      archivo, desde (mm:ss), hasta (mm:ss), tipo, tema, lugar, nota
      tipo: noticia | anuncio | publicidad | música | ruido
  audio/registro_grabaciones.csv        radio y provincia de cada archivo

Salida: datos/radios.csv, una fila por tramo:
  radio, provincia, minuto, hasta, tipo, es_contenido, tema, lugar, cita_literal, nota, archivo
  - es_contenido = si para noticias y anuncios; no para música, publicidad y ruido
  - cita_literal se copia tal cual de la transcripción (segmentos no sospechosos
    que caen dentro del tramo); en música y ruido se deja vacía

Uso: .venv\\Scripts\\python scripts\\armar_radios_csv.py
"""

import csv
import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
TRANS = RAIZ / "datos" / "transcripciones"
ANOT = RAIZ / "datos" / "anotaciones_radios.csv"
REGISTRO = RAIZ / "audio" / "registro_grabaciones.csv"
SALIDA = RAIZ / "datos" / "radios.csv"
TIPOS = {"noticia", "anuncio", "publicidad", "música", "ruido"}
CONTENIDO = {"noticia", "anuncio"}
CON_CITA = {"noticia", "anuncio", "publicidad"}


def seg(mmss):
    m, s = mmss.split(":")
    return int(m) * 60 + float(s)


def main():
    with open(REGISTRO, encoding="utf-8-sig") as f:
        radios = {r["archivo"]: r for r in csv.DictReader(f)}
    with open(ANOT, encoding="utf-8-sig") as f:
        anotaciones = list(csv.DictReader(f))

    filas = []
    for a in anotaciones:
        if a["tipo"] not in TIPOS:
            raise SystemExit(f"Tipo desconocido '{a['tipo']}' en {a['archivo']} {a['desde']}")
        t = json.loads((TRANS / (Path(a["archivo"]).stem + ".json")).read_text(encoding="utf-8"))
        ini, fin = seg(a["desde"]), seg(a["hasta"])
        cita = ""
        if a["tipo"] in CON_CITA:
            partes = [s["texto"] for s in t["segmentos"]
                      if not s["sospechoso"] and s["inicio"] >= ini - 1 and s["fin"] <= fin + 1]
            cita = " ".join(partes)
            if not cita:
                print(f"AVISO: sin texto transcrito para {a['archivo']} {a['desde']}-{a['hasta']}")
        r = radios.get(a["archivo"], {})
        filas.append({
            "radio": r.get("medio", ""), "provincia": r.get("provincia", ""),
            "minuto": a["desde"], "hasta": a["hasta"], "tipo": a["tipo"],
            "es_contenido": "si" if a["tipo"] in CONTENIDO else "no",
            "tema": a["tema"], "lugar": a["lugar"], "cita_literal": cita,
            "nota": a["nota"], "archivo": a["archivo"],
        })

    with open(SALIDA, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    n = sum(f["es_contenido"] == "si" for f in filas)
    print(f"{len(filas)} filas en {SALIDA}: {n} noticias/anuncios, {len(filas) - n} de música, publicidad o ruido")


if __name__ == "__main__":
    main()
