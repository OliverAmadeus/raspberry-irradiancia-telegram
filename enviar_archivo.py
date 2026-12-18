import json
import logging
import mimetypes
import urllib.request

from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


# ============================================================
# CONFIGURACION
# ============================================================

CARPETA_DATOS = Path("/srv/sisfijo/datos")
CARPETA_PROGRAMA = Path("/opt/irradiancia-telegram")

ARCHIVO_CONFIG = CARPETA_PROGRAMA / "config.env"
ARCHIVO_ENVIADOS = CARPETA_PROGRAMA / "enviados.json"

CARPETA_LOGS = Path("/var/log/irradiancia-telegram")
ARCHIVO_LOG = CARPETA_LOGS / "envios.log"

ZONA_HORARIA = "America/Mexico_City"

MESES = [
    "Jan", "Feb", "Mar", "Apr",
    "May", "Jun", "Jul", "Aug",
    "Sep", "Oct", "Nov", "Dec"
]


# ============================================================
# LOGS
# ============================================================

CARPETA_LOGS.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    filename=str(ARCHIVO_LOG),
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

logger = logging.getLogger(__name__)


# ============================================================
# CONFIGURACION DEL BOT
# ============================================================

def cargar_configuracion():

    if not ARCHIVO_CONFIG.exists():
        raise FileNotFoundError(
            f"No existe el archivo: {ARCHIVO_CONFIG}"
        )

    configuracion = {}

    with open(ARCHIVO_CONFIG, "r", encoding="utf-8") as archivo:
        for linea in archivo:

            linea = linea.strip()

            if not linea or linea.startswith("#"):
                continue

            if "=" in linea:
                clave, valor = linea.split("=", 1)
                configuracion[clave.strip()] = valor.strip()

    token = configuracion.get("BOT_TOKEN")
    chat_id = configuracion.get("CHAT_ID")

    if not token or not chat_id:
        raise ValueError(
            "Falta BOT_TOKEN o CHAT_ID en config.env"
        )

    return token, chat_id


# ============================================================
# REGISTRO DE ARCHIVOS ENVIADOS
# ============================================================

def cargar_enviados():

    if not ARCHIVO_ENVIADOS.exists():
        return []

    with open(ARCHIVO_ENVIADOS, "r", encoding="utf-8") as archivo:
        datos = json.load(archivo)

    if isinstance(datos, dict):
        registros = datos.get("enviados", [])
    elif isinstance(datos, list):
        registros = datos
    else:
        raise ValueError("Formato inválido en enviados.json")

    nombres = []

    for registro in registros:
        if isinstance(registro, str):
            nombres.append(registro.split(":", 1)[0])
        elif isinstance(registro, dict):
            nombre = registro.get("nombre")
            if nombre:
                nombres.append(nombre)

    return nombres


def guardar_enviado(archivo_enviado, resultado=None):

    if ARCHIVO_ENVIADOS.exists():
        with open(ARCHIVO_ENVIADOS, "r", encoding="utf-8") as archivo:
            datos = json.load(archivo)

        if isinstance(datos, dict):
            registros = datos.get("enviados", [])
        elif isinstance(datos, list):
            registros = datos
        else:
            raise ValueError("Formato inválido en enviados.json")
    else:
        registros = []

    if not isinstance(registros, list):
        raise ValueError("La lista de enviados no es válida")

    nombre = archivo_enviado.name

    for registro in registros:
        if isinstance(registro, str):
            nombre_guardado = registro.split(":", 1)[0]
        elif isinstance(registro, dict):
            nombre_guardado = registro.get("nombre")
        else:
            continue

        if nombre_guardado == nombre:
            return

    documento = {}
    if isinstance(resultado, dict):
        documento = resultado.get("result", {}).get("document", {})

    tamano = documento.get(
        "file_size",
        archivo_enviado.stat().st_size
    )
    identificador = documento.get("file_unique_id", "")

    registros.append(f"{nombre}:{tamano}:{identificador}")

    with open(ARCHIVO_ENVIADOS, "w", encoding="utf-8") as archivo:
        json.dump(
            {"enviados": registros},
            archivo,
            indent=4,
            ensure_ascii=False
        )


# ============================================================
# BUSCAR ARCHIVOS DEL DIA ANTERIOR
# ============================================================

def buscar_archivos():

    ahora = datetime.now(ZoneInfo(ZONA_HORARIA))
    fecha = ahora.date() - timedelta(days=1)

    fecha_csv = (
        f"{MESES[fecha.month - 1]}-"
        f"{fecha.day:02d}-"
        f"{fecha.year}"
    )

    fecha_txt = fecha.strftime("%Y-%m-%d")

    if not CARPETA_DATOS.exists():
        raise FileNotFoundError(
            f"No existe la carpeta: {CARPETA_DATOS}"
        )

    archivos_csv = list(
        CARPETA_DATOS.glob(f"*{fecha_csv}.csv")
    )

    archivos_txt = list(
        CARPETA_DATOS.glob(f"*_{fecha_txt}.txt")
    )

    if not archivos_csv:
        raise FileNotFoundError(
            f"No se encontró CSV para {fecha_csv}"
        )

    if not archivos_txt:
        raise FileNotFoundError(
            f"No se encontró TXT para {fecha_txt}"
        )

    archivo_csv = max(
        archivos_csv,
        key=lambda archivo: archivo.stat().st_mtime
    )

    archivo_txt = max(
        archivos_txt,
        key=lambda archivo: archivo.stat().st_mtime
    )

    logger.info(f"CSV encontrado: {archivo_csv.name}")
    logger.info(f"TXT encontrado: {archivo_txt.name}")

    return [archivo_csv, archivo_txt]


# ============================================================
# ENVIAR DOCUMENTO A TELEGRAM
# ============================================================

def enviar_documento(token, chat_id, ruta_archivo):

    url = f"https://api.telegram.org/bot{token}/sendDocument"

    nombre = ruta_archivo.name

    tipo_mime = (
        mimetypes.guess_type(nombre)[0]
        or "application/octet-stream"
    )

    boundary = "----TelegramBoundary7MA4YWxkTrZu0gW"

    with open(ruta_archivo, "rb") as archivo:
        contenido = archivo.read()

    campos = []

    campos.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="chat_id"\r\n\r\n'
            f"{chat_id}\r\n"
        ).encode()
    )

    campos.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="document"; '
            f'filename="{nombre}"\r\n'
            f"Content-Type: {tipo_mime}\r\n\r\n"
        ).encode()
        + contenido
        + b"\r\n"
    )

    campos.append(f"--{boundary}--\r\n".encode())

    cuerpo = b"".join(campos)

    solicitud = urllib.request.Request(
        url,
        data=cuerpo,
        headers={
            "Content-Type": (
                f"multipart/form-data; boundary={boundary}"
            )
        },
        method="POST"
    )

    with urllib.request.urlopen(solicitud, timeout=120) as respuesta:
        resultado = json.loads(
            respuesta.read().decode("utf-8")
        )

    if not resultado.get("ok"):
        raise RuntimeError(
            f"Telegram rechazó el archivo: {resultado}"
        )

    return resultado


# ============================================================
# PROCESO PRINCIPAL
# ============================================================

def main():

    logger.info("======================================")
    logger.info("Iniciando proceso de envío")

    token, chat_id = cargar_configuracion()

    archivos = buscar_archivos()
    enviados = cargar_enviados()

    for archivo in archivos:

        if archivo.name in enviados:
            logger.info(
                f"Archivo ya enviado, se omite: {archivo.name}"
            )
            continue

        logger.info(f"Enviando: {archivo.name}")

        resultado = enviar_documento(token, chat_id, archivo)

        guardar_enviado(archivo, resultado)

        logger.info(f"Envío exitoso: {archivo.name}")

    logger.info("Proceso finalizado correctamente.")
    logger.info("======================================")


# ============================================================
# EJECUCION
# ============================================================

if __name__ == "__main__":

    try:
        main()

    except Exception as error:
        logger.exception(f"Error durante el envío: {error}")
        raise
