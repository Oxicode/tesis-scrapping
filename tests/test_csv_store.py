from audiencias.csv_store import COLUMNAS, MetadataStore

def fila(vid, **kw):
    return {"fuente": "TC", "video_id": vid, "titulo": "Audiencia Pública", "estado": "filtrado"} | kw

def test_columnas_en_orden_de_la_spec():
    assert COLUMNAS == ("fuente", "video_id", "url", "titulo", "fecha_audiencia", "fecha_publicacion", "organo",
                        "duracion_seg", "descripcion", "ruta_archivo", "subtitulos", "ruta_subtitulos",
                        "fecha_descarga", "estado", "motivo")

def test_guarda_con_bom_y_relee_texto_dificil(tmp_path):
    s = MetadataStore(tmp_path / "m.csv")
    s.upsert(fila("a", descripcion='línea 1\nlínea, "2"'))
    s.guardar()
    raw = (tmp_path / "m.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and raw.splitlines()[0].decode("utf-8-sig") == ",".join(COLUMNAS)
    assert MetadataStore(tmp_path / "m.csv").get("a")["descripcion"] == 'línea 1\nlínea, "2"'

def test_upsert_no_duplica(tmp_path):
    s = MetadataStore(tmp_path / "m.csv")
    s.upsert(fila("a"))
    s.upsert(fila("a", estado="descargado"))
    s.guardar()
    s2 = MetadataStore(tmp_path / "m.csv")
    assert len(s2) == 1 and s2.get("a")["estado"] == "descargado"

def test_columnas_faltantes_quedan_vacias(tmp_path):
    s = MetadataStore(tmp_path / "m.csv")
    s.upsert({"video_id": "b", "fuente": "PJ"})
    assert s.get("b")["motivo"] == ""

def test_guardar_no_deja_temporales(tmp_path):
    s = MetadataStore(tmp_path / "sub" / "m.csv")
    s.upsert(fila("a"))
    s.guardar()
    assert [p.name for p in (tmp_path / "sub").iterdir()] == ["m.csv"]

def test_csv_viejo_sin_columnas_nuevas(tmp_path):
    viejas = [c for c in COLUMNAS if c not in ("subtitulos", "ruta_subtitulos")]
    (tmp_path / "m.csv").write_text(",".join(viejas) + "\nTC,a,,,,,,,,videos/x.mp4,,descargado,\n", encoding="utf-8-sig")
    f = MetadataStore(tmp_path / "m.csv").get("a")
    assert (f["ruta_archivo"], f["estado"], f["subtitulos"], f["ruta_subtitulos"]) == ("videos/x.mp4", "descargado", "", "")
