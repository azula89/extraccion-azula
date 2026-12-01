"""OCR de los PDFs escaneados con PaddleOCR, en paralelo.

Lee insumos-clase2/pdfs-escaneados/*.pdf y, por cada página, escribe:
  datos/ocr/<nombre-pdf>/pagina-NN.txt   texto renglón por renglón
                                         (las celdas de un mismo renglón van separadas por TAB)
  datos/ocr/<nombre-pdf>/pagina-NN.json  cada caja detectada: texto, confianza y coordenadas

Uso (desde la raíz del repositorio):
  .venv\\Scripts\\python scripts\\ocr_pdfs.py                    # todos los PDFs
  .venv\\Scripts\\python scripts\\ocr_pdfs.py reporte-258        # solo los que contengan ese texto
  .venv\\Scripts\\python scripts\\ocr_pdfs.py --procesos 2 --rehacer

Las páginas que ya tienen su .txt se saltan (salvo con --rehacer), así que se
puede interrumpir y volver a lanzar.
"""

import argparse
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

RAIZ = Path(__file__).resolve().parent.parent
ENTRADA = RAIZ / "insumos-clase2" / "pdfs-escaneados"
SALIDA = RAIZ / "datos" / "ocr"
ESCALA = 2  # 72 dpi x 2 = 144 dpi al convertir la página en imagen
# Modelos "small": en CPU son ~3-4x más rápidos que los "medium" por defecto y,
# en la prueba con el reporte 258, dieron el mismo texto en todos los cuadros.
MODELO_DET = "PP-OCRv6_small_det"
MODELO_REC = "PP-OCRv6_small_rec"

_ocr = None  # un PaddleOCR por proceso


def _iniciar_proceso(hilos):
    """Se ejecuta una vez en cada proceso: carga el modelo."""
    global _ocr
    from paddleocr import PaddleOCR

    _ocr = PaddleOCR(
        text_detection_model_name=MODELO_DET,
        text_recognition_model_name=MODELO_REC,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        enable_mkldnn=False,  # oneDNN falla en paddle 3.3 sobre CPU
        cpu_threads=hilos,
    )


def agrupar_renglones(cajas):
    """Junta en un renglón las cajas cuya franja vertical se superpone.

    cajas: lista de dicts con 'texto', 'x0', 'y0', 'x1', 'y1'.
    Devuelve una lista de renglones; cada renglón es una lista de cajas ordenadas de izquierda a derecha.
    """
    renglones = []
    for c in sorted(cajas, key=lambda c: (c["y0"] + c["y1"]) / 2):
        centro = (c["y0"] + c["y1"]) / 2
        alto = c["y1"] - c["y0"]
        if renglones:
            ult = renglones[-1]
            ref_y0 = min(k["y0"] for k in ult)
            ref_y1 = max(k["y1"] for k in ult)
            ref_centro = (ref_y0 + ref_y1) / 2
            # mismo renglón si el centro cae dentro de la franja del renglón anterior
            if abs(centro - ref_centro) < 0.5 * min(alto, ref_y1 - ref_y0):
                ult.append(c)
                continue
        renglones.append([c])
    return [sorted(r, key=lambda c: c["x0"]) for r in renglones]


def procesar_pagina(pdf, n_pagina, destino):
    import numpy as np
    import pypdfium2 as pdfium

    inicio = time.time()
    doc = pdfium.PdfDocument(pdf)
    img = doc[n_pagina].render(scale=ESCALA).to_pil().convert("RGB")
    doc.close()
    res = _ocr.predict(np.array(img)[:, :, ::-1])[0]  # PaddleOCR espera BGR

    cajas = []
    for texto, conf, poly in zip(res["rec_texts"], res["rec_scores"], res["rec_polys"]):
        xs, ys = poly[:, 0], poly[:, 1]
        cajas.append({
            "texto": texto,
            "confianza": round(float(conf), 4),
            "x0": int(xs.min()), "y0": int(ys.min()),
            "x1": int(xs.max()), "y1": int(ys.max()),
        })

    renglones = agrupar_renglones(cajas)
    base = destino / f"pagina-{n_pagina + 1:02d}"
    base.with_suffix(".txt").write_text(
        "\n".join("\t".join(c["texto"] for c in r) for r in renglones) + "\n",
        encoding="utf-8",
    )
    base.with_suffix(".json").write_text(
        json.dumps({"pdf": pdf.name, "pagina": n_pagina + 1, "escala": ESCALA,
                    "ancho": img.width, "alto": img.height, "cajas": cajas},
                   ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return pdf.name, n_pagina + 1, len(renglones), time.time() - inicio


def main():
    import pypdfium2 as pdfium

    nucleos = os.cpu_count() or 4
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("filtro", nargs="?", default="", help="procesar solo los PDFs cuyo nombre contenga este texto")
    ap.add_argument("--procesos", type=int, default=max(1, nucleos // 2 - 1),
                    help="procesos en paralelo (cada uno carga su propio modelo, ~1 GB de RAM)")
    ap.add_argument("--rehacer", action="store_true", help="volver a procesar páginas ya hechas")
    args = ap.parse_args()

    pdfs = sorted(p for p in ENTRADA.glob("*.pdf") if args.filtro in p.name)
    if not pdfs:
        raise SystemExit(f"No hay PDFs que coincidan con '{args.filtro}' en {ENTRADA}")

    tareas = []
    for pdf in pdfs:
        destino = SALIDA / pdf.stem
        destino.mkdir(parents=True, exist_ok=True)
        doc = pdfium.PdfDocument(pdf)
        for n in range(len(doc)):
            if args.rehacer or not (destino / f"pagina-{n + 1:02d}.txt").exists():
                tareas.append((pdf, n, destino))
        doc.close()

    if not tareas:
        print("Nada que hacer: todas las páginas ya tienen su .txt (usa --rehacer para repetir).")
        return

    procesos = min(args.procesos, len(tareas))
    hilos = max(1, nucleos // procesos)
    print(f"{len(pdfs)} PDF(s), {len(tareas)} página(s); {procesos} procesos x {hilos} hilos")

    inicio = time.time()
    with ProcessPoolExecutor(procesos, initializer=_iniciar_proceso, initargs=(hilos,)) as pool:
        futuros = [pool.submit(procesar_pagina, *t) for t in tareas]
        for i, f in enumerate(as_completed(futuros), 1):
            nombre, pag, n_renglones, seg = f.result()
            print(f"[{i}/{len(tareas)}] {nombre} p.{pag}: {n_renglones} renglones ({seg:.0f}s)", flush=True)
    print(f"Listo en {time.time() - inicio:.0f}s. Resultados en {SALIDA}")


if __name__ == "__main__":
    main()
