"""Graba a la vez varias radios en vivo del catálogo insumos-clase2/radios.csv.

Uso (desde la raíz del repositorio):
  .venv\\Scripts\\python scripts\\grabar_radios.py                     # Huánuco, 3 min
  .venv\\Scripts\\python scripts\\grabar_radios.py --departamento Puno --segundos 60 --max 5
  .venv\\Scripts\\python scripts\\grabar_radios.py --verificar        # re-medir lo ya grabado

Elige hasta --max radios del departamento que respondieron (respondio_30nov = si),
las graba en paralelo (un hilo por radio) y guarda en audio/:
  <departamento>_<radio>_<fecha-hora>.mp3|.aac   el audio tal como llega (sin recodificar)
  registro_grabaciones.csv                        resultado de cada intento (se van agregando)

Si una señal se corta, reintenta mientras quede tiempo. Al final abre cada archivo
con PyAV para medir cuántos segundos de audio válido quedaron.
"""

import argparse
import csv
import re
import ssl
import threading
import time
import unicodedata
import urllib.request
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CATALOGO = RAIZ / "insumos-clase2" / "radios.csv"
SALIDA = RAIZ / "audio"
EXTENSIONES = {"audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/aac": ".aac",
               "audio/aacp": ".aac", "audio/x-aac": ".aac", "audio/ogg": ".ogg"}
MINIMO = 0.9  # se considera grabada si tiene al menos el 90 % de la duración pedida


def slug(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def grabar(radio, segundos, marca, resultados):
    nombre = radio["medio"]
    base = SALIDA / f"{slug(radio['departamento'])}_{slug(nombre)}_{marca}"
    fin = time.time() + segundos
    bytes_, intentos, errores, archivo, tipo = 0, 0, [], None, ""
    while time.time() < fin - 2:
        intentos += 1
        try:
            req = urllib.request.Request(radio["stream"], headers={"User-Agent": "Mozilla/5.0 (grabador-radios)"})
            with urllib.request.urlopen(req, timeout=15, context=ssl.create_default_context()) as r:
                tipo = r.headers.get("Content-Type", "").split(";")[0].strip().lower()
                if archivo is None:
                    archivo = base.with_suffix(EXTENSIONES.get(tipo, ".mp3"))
                with open(archivo, "ab") as f:
                    while time.time() < fin:
                        bloque = r.read(16384)
                        if not bloque:
                            raise ConnectionError("la señal se cortó")
                        f.write(bloque)
                        bytes_ += len(bloque)
        except Exception as e:  # noqa: BLE001 - registrar cualquier fallo y reintentar
            errores.append(f"{type(e).__name__}: {str(e)[:120]}")
            time.sleep(2)
    resultados[nombre] = {"radio": radio, "archivo": archivo, "bytes": bytes_,
                          "intentos": intentos, "errores": errores, "tipo": tipo}


def duracion_valida(archivo):
    """Segundos de audio que se pueden decodificar (0 si el archivo no sirve).

    Salta paquetes dañados sueltos: al conectarse a mitad de transmisión el primer
    paquete suele llegar cortado, y eso no invalida el resto de la grabación.
    """
    import av
    try:
        with av.open(str(archivo)) as cont:
            total = 0.0
            for paquete in cont.demux(audio=0):
                try:
                    for frame in paquete.decode():
                        total += frame.samples / frame.sample_rate
                except av.error.InvalidDataError:
                    continue
            return total
    except Exception:  # noqa: BLE001
        return 0.0


def verificar_registro(segundos):
    """Vuelve a medir los archivos del registro y actualiza las columnas grabo/segundos_audio."""
    registro = SALIDA / "registro_grabaciones.csv"
    with open(registro, encoding="utf-8-sig") as f:
        filas = list(csv.DictReader(f))
    for fila in filas:
        archivo = SALIDA / fila["archivo"]
        if fila["archivo"] and archivo.exists():
            dur = duracion_valida(archivo)
            fila["segundos_audio"] = round(dur, 1)
            fila["grabo"] = "si" if dur >= MINIMO * segundos else "no"
        print(f"{fila['fecha']}  {fila['grabo']:2s}  {fila['medio']:34s} {fila['segundos_audio']} s")
    with open(registro, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--departamento", default="Huanuco")
    ap.add_argument("--max", type=int, default=8)
    ap.add_argument("--segundos", type=int, default=180)
    ap.add_argument("--verificar", action="store_true",
                    help="no grabar: volver a medir los archivos ya grabados y actualizar el registro")
    args = ap.parse_args()
    if args.verificar:
        verificar_registro(args.segundos)
        return

    with open(CATALOGO, encoding="utf-8") as f:
        radios = [r for r in csv.DictReader(f)
                  if slug(r["departamento"]) == slug(args.departamento)
                  and r["respondio_30nov"].strip().lower() == "si"][: args.max]
    if not radios:
        raise SystemExit(f"No hay radios de '{args.departamento}' que hayan respondido.")

    SALIDA.mkdir(exist_ok=True)
    marca = datetime.now().strftime("%Y%m%d-%H%M")
    print(f"Grabando {len(radios)} radio(s) de {args.departamento} durante {args.segundos} s, todas a la vez...")
    resultados = {}
    hilos = [threading.Thread(target=grabar, args=(r, args.segundos, marca, resultados)) for r in radios]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    filas = []
    for r in radios:
        res = resultados[r["medio"]]
        dur = duracion_valida(res["archivo"]) if res["archivo"] and res["bytes"] else 0.0
        ok = dur >= MINIMO * args.segundos
        filas.append({
            "fecha": marca, "medio": r["medio"], "departamento": r["departamento"],
            "provincia": r["provincia"], "stream": r["stream"],
            "grabo": "si" if ok else "no", "segundos_audio": round(dur, 1),
            "kb": round(res["bytes"] / 1024), "formato": res["tipo"],
            "conexiones": res["intentos"], "archivo": res["archivo"].name if res["archivo"] else "",
            "errores": " | ".join(dict.fromkeys(res["errores"])),
        })
        estado = "GRABÓ   " if ok else "NO GRABÓ"
        print(f"{estado} {r['medio']:34s} {dur:6.1f} s  {res['bytes'] / 1024:7.0f} KB  "
              f"{res['intentos']} conexión(es)  {filas[-1]['errores'][:80]}")

    registro = SALIDA / "registro_grabaciones.csv"
    nuevo = not registro.exists()
    with open(registro, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        if nuevo:
            w.writeheader()
        w.writerows(filas)
    print(f"\nRegistro en {registro}")


if __name__ == "__main__":
    main()
