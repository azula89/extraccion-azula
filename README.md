# Extracción: conflictos sociales y radio de Huánuco

Este repositorio convierte en datos dos fuentes difíciles de usar tal como vienen:

1. **Reportes de la Defensoría del Pueblo escaneados como imagen.** Se leen con OCR, se reconstruyen
   los cuadros y se dejan en CSV, uno por cuadro, con una columna `mes`.
2. **Radio en vivo.** Se graban a la vez varias emisoras de Huánuco, se transcriben con Whisper y se
   clasifica cada tramo como noticia, anuncio, publicidad, música o ruido.

Con esos datos se escribió un informe de dos páginas, [`informe/informe.tex`](informe/informe.tex), y una
[presentación de 4 diapositivas](#presentación).

## Qué se hizo

| Paso | Script | Resultado |
|---|---|---|
| OCR de 10 PDF escaneados (50 páginas) con PaddleOCR, en paralelo | `scripts/ocr_pdfs.py` | `datos/ocr/<pdf>/pagina-NN.txt` (texto renglón por renglón) y `.json` (cada caja con coordenadas y confianza) |
| Reconstrucción de los cuadros y unión de los diez meses | `scripts/extraer_cuadros.py` | `datos/cuadro_*.csv` (6 cuadros presentes en los diez meses), `datos/cuadros_por_pdf.csv` (80 cuadros: PDF, página, número y título), `datos/filas_por_cuadro_y_mes.csv` |
| Verificación: sumas contra el TOTAL, categorías completas, nombres iguales entre meses | `scripts/validar_cuadros.py` | `datos/validacion_cuadros.csv` (lo que no cuadra, con PDF y página; no corrige nada) |
| Grabación simultánea de radios en vivo (3 min) | `scripts/grabar_radios.py` | `audio/*.mp3, *.aac` y `audio/registro_grabaciones.csv` |
| Transcripción con Whisper (faster-whisper) | `scripts/transcribir_audios.py` | `datos/transcripciones/` (no se publica: ver abajo) |
| Tabla de las radios a partir de la anotación manual de tramos | `scripts/armar_radios_csv.py` | `datos/radios.csv` (radio, provincia, minuto, tipo, tema, lugar, cita literal) |

**Resultados principales**

- Los cuadros reconstruidos cuadran con su fila TOTAL. Las únicas excepciones también están mal en el PDF
  original y se documentan en `datos/validacion_cuadros.csv` y en el informe.
- Las 5 radios de Huánuco grabaron bien, pero a las 20:55 solo transmitían música y cuñas propias: no
  hubo noticias. El informe trata esto como una limitación de la muestra.

## De dónde vienen los datos

- **Defensoría del Pueblo del Perú.** *Reportes Mensuales de Conflictos Sociales* N.º 258 a 269 (agosto
  2025 a julio 2026; faltan noviembre 2025 y enero 2026), 5 páginas por reporte, convertidas a imagen.
  Originales en <https://www.defensoria.gob.pe/categorias_de_documentos/reportes/>.
  Los PDF no se suben al repositorio; deben ir en `insumos-clase2/pdfs-escaneados/`.
- **Catálogo de radios** (`insumos-clase2/radios.csv`): 348 radios del Perú con la dirección de su señal
  en vivo. Viene del proyecto [Tremor](https://github.com/nicosil02/tremor) de Nicolás Silva Andújar
  (licencia MIT). La columna `respondio_30nov` indica qué radios respondieron en una prueba previa.
- **Grabaciones propias** de 5 radios de Huánuco, del 30/11/2026 a las 20:55. Los audios no se suben.

### Qué no está en el repositorio

`.gitignore` deja fuera:

- los PDF (incluido `informe/informe.pdf`, que se genera al compilar);
- los audios;
- el entorno de Python;
- `datos/transcripciones/`, porque contiene letras completas de canciones con derechos de autor.

Todo se regenera con los pasos de abajo.

## Cómo repetirlo

Requisitos: Windows, Python 3.13 y, para el informe, una distribución de LaTeX (por ejemplo, MiKTeX).
Funciona solo con el procesador; no hace falta una tarjeta gráfica.

```powershell
# 1. Entorno
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

# 2. Defensoría: copiar los PDF a insumos-clase2\pdfs-escaneados\ y luego
.venv\Scripts\python scripts\ocr_pdfs.py            # unos 20 min para los 50 páginas
.venv\Scripts\python scripts\extraer_cuadros.py
.venv\Scripts\python scripts\validar_cuadros.py

# 3. Radios
.venv\Scripts\python scripts\grabar_radios.py       # --departamento, --segundos, --max
.venv\Scripts\python scripts\transcribir_audios.py
#    anotar los tramos de cada audio en datos\anotaciones_radios.csv (ver abajo) y luego
.venv\Scripts\python scripts\armar_radios_csv.py

# 4. Informe
cd informe; pdflatex informe.tex
```

**Anotación de tramos.** Separar un audio en noticias, anuncios, publicidad o música, y ponerles tema y
lugar, requiere criterio. Por eso es un paso manual. Cada fila de `datos/anotaciones_radios.csv` tiene
estas columnas: `archivo, desde, hasta, tipo, tema, lugar, nota`. `armar_radios_csv.py` copia la cita
literal desde la transcripción, así que ninguna cita se escribe a mano. Si se graba en otro momento,
hay que volver a anotar.

### Detalles técnicos que conviene saber

- **Modelos de OCR.** Se usan los modelos PP-OCRv6 *small*. En una prueba leyeron los cuadros igual que
  los *medium* y fueron de 3 a 4 veces más rápidos en CPU.
- **oneDNN desactivado.** `ocr_pdfs.py` lo desactiva (`enable_mkldnn=False`) porque con oneDNN
  PaddlePaddle 3.3 falla en CPU.
- **Orden de importación.** Si se usan PaddleOCR y faster-whisper en el mismo proceso, hay que importar
  `faster_whisper` **antes** que `paddle`: las dos librerías traen su propio `libiomp5md.dll` y chocan.
- **Decodificación del audio.** faster-whisper 1.2 no funciona con PyAV 19 al abrir archivos, así que
  `transcribir_audios.py` decodifica el audio por su cuenta.
- **Sin filtro de voz.** Whisper se usa sin filtro de voz (VAD), porque ese filtro borraba la voz que
  suena sobre música. A cambio, el script marca como sospechosos los segmentos que parecen inventados
  (por ejemplo «Subtítulos… Amara.org» o «Música»).

## Presentación

Las 4 diapositivas son: la pregunta, la tabla de la Defensoría, el hallazgo y un error de la fuente
detectado al verificar. Todas las cifras salen de los CSV de `datos/`.

| | |
|---|---|
| ![Pregunta](presentacion/diapositivas/1-pregunta.png) | ![Tabla](presentacion/diapositivas/2-tabla.png) |
| ![Hallazgo](presentacion/diapositivas/3-hallazgo.png) | ![Error](presentacion/diapositivas/4-error.png) |

Hay dos formas de verla completa:

- Descargar [`presentacion/presentacion.html`](presentacion/presentacion.html) y abrirlo en el
  navegador. GitHub no muestra páginas HTML, solo su código.
- Usar los archivos fuente de `presentacion/fuente/` (`deck.json`, `deck.css` y una página HTML por
  diapositiva, con las notas del presentador).

## Estructura

```
insumos-clase2/   datos de partida (LEEME.md, radios.csv; los PDF no se publican)
scripts/          los seis programas descritos arriba
datos/            resultados: OCR, cuadros en CSV, validación, radios.csv
audio/            registro de grabaciones (los audios no se publican)
informe/          informe.tex
presentacion/     diapositivas en PNG, versión HTML y archivos fuente
requirements.txt  paquetes y versiones exactas del entorno
```
