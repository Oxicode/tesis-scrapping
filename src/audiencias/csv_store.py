"""metadata.csv: una fila por video evaluado, indexada por video_id."""

from __future__ import annotations

import csv
import os
from pathlib import Path

COLUMNAS: tuple[str, ...] = (
    "fuente", "video_id", "url", "titulo", "fecha_audiencia", "fecha_publicacion", "organo",
    "duracion_seg", "descripcion", "ruta_archivo", "subtitulos", "ruta_subtitulos", "fecha_descarga", "estado",
    "motivo",
)


class MetadataStore:
    def __init__(self, ruta: Path) -> None:
        self.ruta = Path(ruta)
        self._filas: dict[str, dict[str, str]] = {}
        if self.ruta.exists():
            with self.ruta.open(encoding="utf-8-sig", newline="") as f:
                for fila in csv.DictReader(f):
                    self.upsert(fila)

    def get(self, video_id: str) -> dict[str, str] | None:
        fila = self._filas.get(video_id)
        return dict(fila) if fila is not None else None

    def upsert(self, fila: dict[str, str]) -> None:
        self._filas[fila["video_id"]] = {c: str(fila.get(c) or "") for c in COLUMNAS}

    def guardar(self) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ruta.with_name(self.ruta.name + ".tmp")
        with tmp.open("w", encoding="utf-8-sig", newline="") as f:
            escritor = csv.DictWriter(f, fieldnames=COLUMNAS)
            escritor.writeheader()
            escritor.writerows(self._filas.values())
        os.replace(tmp, self.ruta)

    def __len__(self) -> int:
        return len(self._filas)
