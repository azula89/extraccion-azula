"""Transcribe con Whisper (faster-whisper, CPU) los audios de audio/.

Por cada audio escribe en datos/transcripciones/:
  <audio>.json  segmentos con inicio, fin, texto y señales de calidad, más los
                tramos sin voz detectada (música, ruido o silencio)
  <audio>.txt   texto legible con marca de tiempo [mm:ss] por segmento

Uso (desde la raíz del repositorio):
  .venv\\Scripts\\python scripts\\transcribir_audios.py              # los que falten
  .venv\\Scripts\\python scripts\\transcribir_audios.py --rehacer --modelo medium
"""

import argparse
import json
import re
import time
from pathlib import Path

# faster_whisper debe importarse antes que paddle si ambos se usan en el mismo proceso
from faster_whisper import WhisperModel

RAIZ = Path(__file__).resolve().parent.parent
AUDIO = RAIZ / "audio"
SALIDA = RAIZ / "datos" / "transcripciones"
EXTENSIONES = {".mp3", ".aac", ".m4a", ".wav", ".ogg", ".flac", ".opus"}
HUECO_MIN = 3.0  # segundos sin voz a partir de los cuales se registra un tramo "sin voz"


def mmss(seg):
    return f"{int(seg // 60):02d}:{int(seg % 60):02d}"


def cargar_audio(archivo, sr=16000):
    """Decodifica a mono float32 a 16 kHz, saltando paquetes dañados.

    (faster-whisper 1.2 abre los audios con una opción que PyAV 19 ya no acepta,
    así que le pasamos el audio ya decodificado.)
    """
    import av
    import numpy as np

    partes = []
    remuestreo = av.AudioResampler(format="flt", layout="mono", rate=sr)
    with av.open(str(archivo)) as cont:
        for paquete in cont.demux(audio=0):
            try:
                for frame in paquete.decode():
                    for f in remuestreo.resample(frame):
                        partes.append(f.to_ndarray().reshape(-1))
            except av.error.InvalidDataError:
                continue
    for f in remuestreo.resample(None):
        partes.append(f.to_ndarray().reshape(-1))
    return np.concatenate(partes).astype(np.float32)


ALUCINACIONES = re.compile(r"amara\.org|subt[ií]tulos|suscr[ií]bete|^m[uú]sica\.?$|^\d+\.?$|gracias por ver", re.I)


def sospechoso(s, previo):
    """Marca segmentos que probablemente Whisper inventó sobre música o ruido."""
    if ALUCINACIONES.search(s["texto"]):
        return "frase típica de alucinación"
    if s["logprob"] < -1.0:
        return "baja confianza"
    if s["prob_sin_voz"] > 0.8 and s["logprob"] < -0.5:
        return "probablemente sin voz"
    if s["compresion"] > 2.4:
        return "texto repetitivo"
    if previo and s["texto"] == previo["texto"] and len(s["texto"]) < 15:
        return "repetición"
    return ""


def transcribir(modelo, archivo, vad):
    # Sin filtro de voz (VAD) por defecto: en radios con música de fondo el VAD
    # descartaba voz real (cuñas, locutores). Lo dudoso se marca en "sospechoso".
    segmentos, info = modelo.transcribe(
        cargar_audio(archivo), language="es", beam_size=5,
        vad_filter=vad, vad_parameters={"min_silence_duration_ms": 700},
        condition_on_previous_text=False,  # evita que una alucinación se arrastre
    )
    segs = []
    for s in segmentos:
        seg = {
            "inicio": round(s.start, 2), "fin": round(s.end, 2), "texto": s.text.strip(),
            "logprob": round(s.avg_logprob, 3), "prob_sin_voz": round(s.no_speech_prob, 3),
            "compresion": round(s.compression_ratio, 2),
        }
        seg["sospechoso"] = sospechoso(seg, segs[-1] if segs else None)
        segs.append(seg)
    # tramos sin voz: huecos entre segmentos confiables (y al principio/final)
    sin_voz, cursor = [], 0.0
    for s in [s for s in segs if not s["sospechoso"]] + [{"inicio": info.duration, "fin": info.duration}]:
        if s["inicio"] - cursor >= HUECO_MIN:
            sin_voz.append({"inicio": round(cursor, 2), "fin": round(s["inicio"], 2)})
        cursor = max(cursor, s["fin"])
    return {"audio": archivo.name, "duracion": round(info.duration, 2),
            "idioma": info.language, "prob_idioma": round(info.language_probability, 3),
            "segmentos": segs, "sin_voz": sin_voz}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modelo", default="small", help="tiny, base, small, medium... (small: buen balance en CPU)")
    ap.add_argument("--rehacer", action="store_true")
    ap.add_argument("--vad", action="store_true",
                    help="usar filtro de voz (útil en audios hablados; pierde voz sobre música)")
    args = ap.parse_args()

    audios = sorted(p for p in AUDIO.iterdir() if p.suffix.lower() in EXTENSIONES)
    SALIDA.mkdir(parents=True, exist_ok=True)
    pendientes = [a for a in audios if args.rehacer or not (SALIDA / f"{a.stem}.json").exists()]
    if not pendientes:
        print("Nada que hacer (usa --rehacer para repetir).")
        return

    modelo = WhisperModel(args.modelo, device="cpu", compute_type="int8")
    for a in pendientes:
        t = time.time()
        res = transcribir(modelo, a, args.vad)
        res["modelo"] = args.modelo
        res["vad"] = args.vad
        (SALIDA / f"{a.stem}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        lineas = [f"[{mmss(s['inicio'])}-{mmss(s['fin'])}] "
                  + (f"(¿{s['sospechoso']}?) " if s["sospechoso"] else "") + s["texto"]
                  for s in res["segmentos"]]
        (SALIDA / f"{a.stem}.txt").write_text("\n".join(lineas) + "\n", encoding="utf-8")
        voz = sum(s["fin"] - s["inicio"] for s in res["segmentos"] if not s["sospechoso"])
        print(f"{a.name}: {len(res['segmentos'])} segmentos, {voz:.0f} de {res['duracion']:.0f} s con voz confiable, "
              f"{len(res['sin_voz'])} tramos sin voz ({time.time() - t:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
