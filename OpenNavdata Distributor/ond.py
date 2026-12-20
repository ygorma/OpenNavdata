"""Base local de objetos AIXM, independente do formato de saída."""
from contextlib import closing
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
import sqlite3
import xml.etree.ElementTree as ET
import zlib

ROOT = Path(__file__).resolve().parent


def today():
    return datetime.now(timezone.utc).date()


def cycle(start):
    # AIRAC 2001, início da sequência de períodos de 28 dias.
    if (start - date(2020, 1, 2)).days % 28:
        raise ValueError("Data da publicação fora do calendário AIRAC.")
    return f"{start:%y}{(start.timetuple().tm_yday - 1) // 28 + 1:02}"


def connect(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def valid(path, start):
    if not path.is_file():
        return False
    try:
        with closing(connect(path)) as db:
            return (db.execute("SELECT version, effective, cycle FROM metadata").fetchone()
                    == (2, start.isoformat(), cycle(start)) and
                    db.execute("SELECT count(*) FROM territory WHERE length(geojson)>0").fetchone() == (1,) and
                    db.execute("SELECT count(*) FROM features").fetchone()[0] > 0 and
                    db.execute("PRAGMA quick_check").fetchone() == ("ok",))
    except sqlite3.Error:
        return False


def active(base):
    return base and base[0] <= today() < base[0] + timedelta(days=28) and base[1].is_file()


def cached():
    day = today()
    start = day - timedelta(days=(day - date(2020, 1, 2)).days % 28)
    name = "actual.ond"
    for directory in (ROOT, ROOT.parent / "OpenNavdata Acquisition" / "actual_cycle"):
        path = directory / name
        if valid(path, start):
            return start, path
    raise ValueError(f"Base ausente ou inválida. Coloque {name} na pasta do Distributor.")


def territory(path):
    with closing(connect(path)) as db:
        return db.execute("SELECT geojson FROM territory").fetchone()[0]


def features(path, kinds):
    placeholders = ",".join("?" for _ in kinds)
    with closing(connect(path)) as db:
        sql = f"SELECT xml FROM features WHERE kind IN ({placeholders}) ORDER BY rowid"
        for (payload,) in db.execute(sql, tuple(kinds)):
            yield ET.fromstring(zlib.decompress(payload))
