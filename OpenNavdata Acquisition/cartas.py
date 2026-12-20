"""Cache das tabelas de codificação do AISWEB por ciclo."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit
import xml.etree.ElementTree as ET

import requests
import decea


def index(xml, start, missing=None):
    charts = ET.fromstring(xml).find("cartas")
    if charts is None or charts.get("emenda") != start.isoformat():
        raise ValueError("Catálogo de cartas fora do ciclo.")
    rows = {}
    for item in charts.findall("item"):
        kind = item.findtext("tipo")
        url = (item.findtext("tabcode") or "").strip()
        if kind not in ("SID", "STAR", "IAC"):
            continue
        code = item.findtext("IcaoCode")
        if not url:
            if missing is not None:
                missing.append(dict(icao=code or "?", kind=kind, name=item.findtext("nome"),
                                    id=item.findtext("id"), tag=""))
            continue
        parts = urlsplit(url)
        params = parse_qs(parts.query)
        key = params.get("tabela", [""])[0]
        tag = params.get("t", [""])[0]
        if (not url.startswith("https://aisweb.decea.mil.br/download/?")
                or not re.fullmatch("[a-zA-Z0-9-]+", key)
                or not re.fullmatch("[a-zA-Z0-9_()-]+", tag)
                or not re.fullmatch("[A-Z0-9]{4}", code or "")):
            raise ValueError(f"Link tabcode inesperado em {code}: {tag!r}")
        rows[key] = dict(icao=code, kind=kind, tag=tag, id=key, name=item.findtext("nome"))
    if not rows:
        raise ValueError("Catálogo sem tabelas de codificação.")
    return list(rows.values())


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(path)


def catalog(root, start):
    path = root / "index.json"
    gaps = root / "sem_tabcode.json"
    if path.exists() and gaps.exists():
        return json.loads(path.read_bytes())
    legacy = decea.ROOT / "cartas-resposta.xml"
    if legacy.is_file():
        try:
            return store_catalog(root, start, legacy.read_bytes())
        except (ET.ParseError, ValueError):
            pass
    key, password = decea.credentials()
    try:
        response = requests.get(decea.API, params=dict(apiKey=key, apiPass=password, area="cartas"),
                                timeout=45, allow_redirects=False)
        response.raise_for_status()
        return store_catalog(root, start, response.content)
    except (requests.RequestException, ET.ParseError):
        raise ValueError("Falha ao consultar cartas do AISWEB.") from None


def store_catalog(root, start, xml):
    missing = []
    rows = index(xml, start, missing)
    save(root / "sem_tabcode.json", json.dumps(missing, indent=2).encode())
    save(root / "index.json", json.dumps(rows, indent=2).encode())
    return rows


def valid(data):
    return data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:]


def sync(start, progress=print):
    root = decea.ROOT / "cartas" / decea.cycle(start)
    root.mkdir(parents=True, exist_ok=True)
    rows = catalog(root, start)
    jobs = []
    for row in rows:
        name = "{icao}_{kind}_{tag}_{id}.pdf".format(**row)
        if not re.fullmatch(r"[A-Za-z0-9_()-]+\.pdf", name):
            raise ValueError("Nome de tabela inválido.")
        path = root / name
        if not path.exists() or not valid(path.read_bytes()):
            jobs.append((row, path))
    if not jobs:
        return len(rows), 0
    local = threading.local()
    stop = threading.Event()

    def fetch(job):
        row, path = job
        if not hasattr(local, "session"):
            local.session = requests.Session()
        for attempt in range(3):
            if stop.is_set():
                return False
            try:
                response = local.session.get("https://aisweb.decea.mil.br/download/",
                                             params={"tabela": row["id"], "t": row["tag"]},
                                             timeout=35)
                if response.status_code in (403, 429):
                    stop.set()
                    return False
                if response.status_code == 200 and valid(response.content):
                    save(path, response.content)
                    return True
                if response.status_code < 500:
                    return False
            except requests.RequestException:
                pass
            if attempt < 2:
                time.sleep(2 ** attempt)
        return False

    failures = 0
    jobs.sort(key=lambda j: j[0]["icao"] != "SBYS")
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i, ok in enumerate(pool.map(fetch, jobs), 1):
            failures += not ok
            if i == 1 or i % 20 == 0 or i == len(jobs):
                progress(f"Tabelas de procedimentos: {len(rows)-len(jobs)+i-failures}/{len(rows)}")
    return len(rows), failures


if __name__ == "__main__":
    import ond
    base = ond.cached()
    print(sync(base[0]) if base else "Sem base vigente")
