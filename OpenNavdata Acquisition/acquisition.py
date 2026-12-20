"""Aquisição, consolidação das tabelas e publicação do arquivo OND."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import timedelta
import filecmp
import json
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory

import analisar_cartas
import cartas
import decea
import ond


def inventory(source):
    airports = Counter()
    names = {}
    fixes = Counter()
    for feature in ond.features(source, ("AirportHeliport", "DesignatedPoint", "VOR", "NDB")):
        ident = feature.findtext(".//{*}designator")
        if feature.tag.endswith("AirportHeliport"):
            airports[feature.findtext(".//{*}type")] += 1
            names[ident] = feature.findtext(".//{*}name") or ""
        elif ident:
            fixes[ident] += 1
    return airports, names, fixes


def consolidate(db, source, root, start):
    airports, names, fixes = inventory(source)
    counts = Counter(dict(db.execute("SELECT kind,count(*) FROM features GROUP BY kind")))
    db.execute("UPDATE metadata SET version=2")
    db.execute("CREATE TABLE territory(geojson BLOB NOT NULL)")
    db.execute("INSERT INTO territory VALUES (?)", ((decea.ROOT / "brasil.geojson").read_bytes(),))
    db.execute("""CREATE TABLE charts(id INTEGER PRIMARY KEY, icao TEXT, kind TEXT, name TEXT,
                  source_id TEXT, tabcode TEXT, status TEXT)""")
    db.execute("""CREATE TABLE procedures(id INTEGER PRIMARY KEY, chart_id INTEGER REFERENCES charts,
                  page INTEGER, title TEXT, candidates INTEGER, legs_json TEXT)""")
    db.execute("CREATE INDEX charts_icao ON charts(icao, kind)")
    db.execute("CREATE INDEX procedure_chart ON procedures(chart_id)")
    catalog = json.loads((root / "index.json").read_bytes())
    gaps = json.loads((root / "sem_tabcode.json").read_bytes())
    by_kind = Counter(r["kind"] for r in catalog)
    missing = Counter(r["kind"] for r in gaps)
    procedures, paths, status = Counter(), Counter(), Counter()
    issues = defaultdict(list)
    titles = set()
    stats = json.loads((root / "analise" / "resumo.json").read_bytes())
    previous = None
    for row in sorted(catalog + gaps, key=lambda r: (r["icao"], r["kind"], r["tag"])):
        icao, kind, tag = row["icao"], row["kind"], row["tag"]
        desc = f"{icao} | {names.get(icao, '')} | {kind} | {row['name']} | {tag or row['id']}"
        if previous != icao:
            file = root / "analise" / f"{icao}.json"
            tables = json.loads(file.read_bytes()) if file.exists() else {}
            previous = icao
        filename = f"{icao}_{kind}_{tag}_{row['id']}.pdf"
        blocks = tables.get(filename)
        state = "OK"
        if not tag:
            state = f"{kind} sem tabcode"
        elif not (root / filename).is_file() or not cartas.valid((root / filename).read_bytes()):
            state = "PDF ausente ou inválido"
        elif not isinstance(blocks, list):
            state = "Erro de extração"
        elif not any(b["legs"] for b in blocks):
            state = "PDF sem pernas extraídas"
        elif any(len(b["legs"]) != b["candidates"] for b in blocks):
            state = "Extração parcial"
        status[state] += 1
        if state != "OK":
            issues[state].append(desc)
        chart = db.execute("INSERT INTO charts VALUES (NULL,?,?,?,?,?,?)",
                           (icao, kind, row["name"], row["id"], tag, state)).lastrowid
        if state not in ("OK", "Extração parcial"):
            continue
        for block in blocks:
            title, legs = block["title"].strip(), block["legs"]
            context = f"{desc} | pág. {block['page']} | {title}"
            if len(legs) != block["candidates"]:
                issues["Linhas não reconhecidas"].append(
                    f"{context} | extraídas {len(legs)} de {block['candidates']}")
            if not legs:
                continue
            db.execute("INSERT INTO procedures VALUES (NULL,?,?,?,?,?)",
                       (chart, block["page"], title, block["candidates"], json.dumps(legs, ensure_ascii=False)))
            procedures[kind] += 1
            if title and title.startswith(kind):
                titles.add((icao, kind, title))
            else:
                issues["Título ausente ou divergente"].append(context)
            for leg in legs:
                paths[leg["path"]] += 1
                ident = leg["fix"]
                if re.fullmatch("[A-Z0-9]{2,5}", ident) and fixes[ident] != 1:
                    reason = "Identificador ambíguo" if fixes[ident] else "Identificador sem correspondência"
                    issues[reason].append(f"{context} | seq {leg['seq']} | {leg['path']} | {ident}")

    lines = [
        f"OpenNavdata Acquisition | actual.ond | AIRAC {decea.cycle(start)}",
        f"Vigência UTC: {start} a {start + timedelta(days=27)}",
        "", "INVENTÁRIO AIXM | totais da publicação antes dos filtros de cada exportador",
        f"Registros: {sum(counts.values())} de {len(counts)} tipos",
        f"Aeródromos (AD): {airports['AD']} | Mistos (AH): {airports['AH']} | Helipontos (HP): {airports['HP']}",
        f"Pistas e áreas de pouso: {counts['Runway']} | Direções: {counts['RunwayDirection']}",
        f"Fixos: {counts['DesignatedPoint']} | Rotas: {counts['Route']} | Trechos: {counts['RouteSegment']}",
        f"Sistemas de auxílio: {counts['Navaid']} | VOR: {counts['VOR']} | NDB: {counts['NDB']} | DME: {counts['DME']}",
        f"Localizadores: {counts['Localizer']} | Glidepaths: {counts['Glidepath']}",
        "", "CARTAS E PROCEDIMENTOS | SID, STAR e IAC",
        f"Cartas: {len(catalog)+len(gaps)} | Com tabcode: {len(catalog)} | Sem tabcode: {len(gaps)}",
        f"Aeródromos com tabelas: {len(set(r['icao'] for r in catalog))}",
        f"PDFs com pernas: {status['OK']+status['Extração parcial']} | Páginas lidas: {sum(s['pages'] for s in stats.values() if 'pages' in s)}",
        f"Blocos de procedimentos: {sum(procedures.values())} | Títulos distintos por aeródromo: {len(titles)}",
        f"Pernas extraídas: {sum(paths.values())}",
        "Uma carta pode conter vários procedimentos. Títulos e blocos são extrações experimentais.",
    ]
    for kind in ("SID", "STAR", "IAC"):
        lines.append(f"{kind}: {by_kind[kind]} tabelas | {missing[kind]} sem tabcode | "
                     f"{procedures[kind]} blocos | {sum(t[1] == kind for t in titles)} títulos distintos")
    lines.extend(["", "DISCREPÂNCIAS | confronto dos identificadores com DesignatedPoint, VOR e NDB",
                  "Inclui pontos fictícios e cabeceiras. Uma divergência não comprova erro da carta."])
    for reason, details in sorted(issues.items(), key=lambda pair: ("sem tabcode" not in pair[0], pair[0])):
        affected = sorted({d.split(" | ")[0] for d in details})
        lines.extend(["", f"{reason}: {len(details)} | {len(affected)} aeródromos afetados",
                      ", ".join(affected), *sorted(details)])
    lines.extend(["", "TIPOS DE PERNA", *(f"{k}: {v}" for k, v in sorted(paths.items())),
                  "", "TODOS OS TIPOS AIXM", *(f"{k}: {v}" for k, v in sorted(counts.items()))])
    return "\n".join(lines) + "\n"


def run():
    base = ond.cached()
    if base:
        start, source = base
    else:
        start, url = decea.current()
        source = ond.prepare(start, url)
    cycle = decea.cycle(start)
    print(f"AIRAC {cycle} | Verificando as tabelas de procedimentos…")
    total, missing = cartas.sync(start)
    root = decea.ROOT / "cartas" / cycle
    print(f"{total-missing}/{total} PDFs. Analisando tabelas…")
    analisar_cartas.analyze(root)
    output = decea.ROOT / "actual_cycle"
    output.mkdir(exist_ok=True)
    target = output / "actual.ond"
    with TemporaryDirectory(dir=output) as tmp:
        staged = Path(tmp) / target.name
        shutil.copyfile(source, staged)
        with closing(sqlite3.connect(staged)) as db:
            with db:
                report = consolidate(db, source, root, start)
            if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("Falha na integridade da base gerada.")
        log = Path(tmp) / "ond.log"
        log.write_text(report, encoding="utf-8-sig")
        if not target.exists() or not filecmp.cmp(staged, target, shallow=False):
            staged.replace(target)
        log.replace(output / "ond.log")
    print(report.split("DISCREPÂNCIAS")[0])
    print(f"Arquivos gerados em {target.parent}: {target.name} e ond.log")


if __name__ == "__main__":
    run()
