"""Base local de objetos AIXM, independente do formato de saída."""
from contextlib import closing
from datetime import timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
import zipfile
import zlib

import decea


def connect(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def valid(path, start):
    if not path.is_file():
        return False
    try:
        with closing(connect(path)) as db:
            return (db.execute("SELECT version, effective FROM metadata").fetchone()
                    == (1, start.isoformat()) and
                    db.execute("SELECT count(*) FROM features").fetchone()[0] > 0 and
                    db.execute("PRAGMA quick_check").fetchone() == ("ok",))
    except sqlite3.Error:
        return False


def build(archive, start, path):
    with TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        with closing(sqlite3.connect(staged)) as db, db:
            db.execute("CREATE TABLE metadata(version INTEGER, effective TEXT, cycle TEXT)")
            db.execute("INSERT INTO metadata VALUES (1, ?, ?)", (start.isoformat(), decea.cycle(start)))
            db.execute("CREATE TABLE features(kind TEXT, uid TEXT, xml BLOB)")
            with zipfile.ZipFile(archive) as package, package.open("BL_.xml") as stream:
                for _, member in ET.iterparse(stream):
                    if member.tag.rsplit("}", 1)[-1] != "hasMember":
                        continue
                    for feature in member:
                        kind = feature.tag.rsplit("}", 1)[-1]
                        uid = feature.findtext("{*}identifier")
                        payload = zlib.compress(ET.tostring(feature, encoding="utf-8"), 1)
                        db.execute("INSERT INTO features VALUES (?, ?, ?)", (kind, uid, payload))
                    member.clear()
            db.execute("CREATE INDEX feature_kind ON features(kind)")
            db.execute("CREATE INDEX feature_uid ON features(uid)")
        if not valid(staged, start):
            raise ValueError("Falha na validação da base OpenNavdata.")
        staged.replace(path)


def prepare(start, url):
    path = decea.ROOT / f".ais-{decea.cycle(start)}.sqlite"
    if not valid(path, start):
        build(decea.download(start, url), start, path)
    return path


def active(base):
    return base and base[0] <= decea.today() < base[0] + timedelta(days=28) and base[1].is_file()


def cached():
    day = decea.today()
    start = day - timedelta(days=(day - decea.date(2020, 1, 2)).days % 28)
    path = decea.ROOT / f".ais-{decea.cycle(start)}.sqlite"
    return (start, path) if valid(path, start) else None


def features(path, kinds):
    placeholders = ",".join("?" for _ in kinds)
    with closing(connect(path)) as db:
        sql = f"SELECT xml FROM features WHERE kind IN ({placeholders}) ORDER BY rowid"
        for (payload,) in db.execute(sql, tuple(kinds)):
            yield ET.fromstring(zlib.decompress(payload))
