"""Carga y validación de config.yaml."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

CANALES: dict[str, str] = {
    "TC": "UCsJUUlnSgzaIFeA_ZAyz4lA",
    "JNE": "UCxWXQ1Ma8gHkMRxtOMc6K_Q",
    "PJ": "UCvCLoltBg5y32b0oBG8j0EQ",
}

# formato → (carpeta, extensión del archivo final)
FORMATOS: dict[str, tuple[str, str]] = {"audio": ("audios", "m4a"), "video": ("videos", "mp4")}

_CLAVES = ("anios", "formato", "subtitulos_youtube", "calidad_max", "pausa_entre_descargas_seg",
           "carpeta_salida", "fuentes")
_CLAVES_FUENTE = ("activa", "duracion_min_min", "duracion_max_min", "incluir", "excluir")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class FuenteConfig:
    activa: bool
    duracion_min_min: float
    duracion_max_min: float
    incluir: tuple[str, ...]
    excluir: tuple[str, ...]


@dataclass(frozen=True)
class Config:
    anios: tuple[int, ...]
    calidad_max: int
    pausa_entre_descargas_seg: float
    carpeta_salida: Path
    fuentes: dict[str, FuenteConfig]
    formato: str
    subtitulos_youtube: bool


def _cargar_fuente(nombre: str, datos: object) -> FuenteConfig:
    if nombre not in CANALES:
        raise ConfigError(f"fuente desconocida: {nombre} (válidas: {', '.join(CANALES)})")
    if not isinstance(datos, dict):
        raise ConfigError(f"la fuente {nombre} debe ser un mapa con {', '.join(_CLAVES_FUENTE)}")
    for clave in _CLAVES_FUENTE:
        if clave not in datos:
            raise ConfigError(f"falta la clave '{clave}' en la fuente {nombre}")
    fuente = FuenteConfig(
        activa=bool(datos["activa"]),
        duracion_min_min=float(datos["duracion_min_min"]),
        duracion_max_min=float(datos["duracion_max_min"]),
        incluir=tuple(str(k) for k in datos["incluir"] or ()),
        excluir=tuple(str(k) for k in datos["excluir"] or ()),
    )
    if fuente.duracion_min_min > fuente.duracion_max_min:
        raise ConfigError(f"en la fuente {nombre}, duracion_min_min es mayor que duracion_max_min")
    return fuente


def cargar_config(ruta: Path) -> Config:
    ruta = Path(ruta)
    try:
        datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    except OSError as e:
        raise ConfigError(f"no se pudo leer {ruta}: {e}") from e
    except yaml.YAMLError as e:
        raise ConfigError(f"YAML inválido en {ruta}: {e}") from e
    if not isinstance(datos, dict):
        raise ConfigError(f"{ruta} debe contener un mapa de claves")
    if "subtitulos_sin_fecha" in datos and "subtitulos_youtube" not in datos:
        raise ConfigError("subtitulos_sin_fecha se reemplazó por subtitulos_youtube (true o false): "
                          f"renombra la clave en {ruta}")
    for clave in _CLAVES:
        if clave not in datos:
            raise ConfigError(f"falta la clave '{clave}' en {ruta}")
    anios = tuple(int(a) for a in datos["anios"] or ())
    if not anios:
        raise ConfigError("anios no puede estar vacío")
    formato = str(datos["formato"])
    if formato not in FORMATOS:
        raise ConfigError(f"formato debe ser audio o video, no '{formato}'")
    if not isinstance(datos["subtitulos_youtube"], bool):
        raise ConfigError("subtitulos_youtube debe ser true o false")
    if not isinstance(datos["fuentes"], dict):
        raise ConfigError("fuentes debe ser un mapa")
    fuentes = {str(n): _cargar_fuente(str(n), f) for n, f in datos["fuentes"].items()}
    return Config(
        anios=anios,
        calidad_max=int(datos["calidad_max"]),
        pausa_entre_descargas_seg=float(datos["pausa_entre_descargas_seg"]),
        carpeta_salida=(ruta.resolve().parent / str(datos["carpeta_salida"])).resolve(),
        fuentes=fuentes,
        formato=formato,
        subtitulos_youtube=datos["subtitulos_youtube"],
    )


def verificar_carpeta_salida(config: Config) -> None:
    """Si E: no está montado, /mnt/e sigue existiendo vacío y se escribiría en el disco de WSL sin avisar."""
    if not config.carpeta_salida.is_dir():
        raise ConfigError(f"no existe carpeta_salida {config.carpeta_salida}. Revisa que el disco esté conectado; "
                          "si lo está, crea la carpeta")
