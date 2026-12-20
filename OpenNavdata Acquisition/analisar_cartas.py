"""Inspeção offline das tabelas. Não escreve na instalação do simulador."""
from collections import Counter, defaultdict
import json
import csv
from pathlib import Path
import re
import sys

import hashlib
if (Path(__file__).parent / ".pdf-tools").is_dir():
    sys.path.insert(0, str(Path(__file__).parent / ".pdf-tools"))
import pymupdf

COLS = ("seq", "transition", "fly_over", "rec_navaid", "fix", "path", "course",
        "turn", "upper_ft", "lower_ft", "speed_kt", "speed_description",
        "distance_nm", "vertical_angle", "role", "navigation")
CENTERS = (51, 94, 140, 179, 223, 276, 339, 388, 430, 481, 528, 582, 634, 676, 720, 778)


def columns(words, x, y):
    header = [(a, w.lower()) for a, b, w in words if y-4 <= b <= y+13]
    def center(*names):
        values = [a for a, w in header if w in names]
        return sum(values)/len(values) if values else None
    speeds = sorted(a for a, w in header if w == "speed")
    fix = center("ident")
    centers = [x, center("transition"), center("fly", "over"), center("rec", "navaid"),
               fix-7 if fix else None, center("terminator"), center("course", "angle"),
               center("turn"), center("upper"), center("lower"),
               speeds[0] if speeds else None, center("description"), center("tm", "dst"),
               center("va"), center("role"), center("navigation")]
    for i in (8, 9, 13, 14):
        if centers[i]:
            centers[i] += 9
    scale = ((centers[5] or x+225)-x)/225
    return [v or x+(c-51)*scale for v, c in zip(centers, CENTERS)]


def extract(page):
    raw = page.get_text("words")
    rotated = any(w == "Seq" and y > page.mediabox.height * .85 and bottom-y > right-x
                  for x, y, right, bottom, w, *_ in raw)
    if rotated:
        words = [(round(page.mediabox.height-(y+bottom)/2), round(x), value)
                 for x, y, _, bottom, value, *_ in raw]
    else:
        words = [(round((x + right) / 2), round(y), value)
                 for x, y, right, _, value, *_ in raw]
    headers = [(x, y) for x, y, word in words if word.lower() == "seq" and x < 110]
    for idx, (x, y) in enumerate(headers):
        end = headers[idx+1][1] - 12 if idx+1 < len(headers) else float("inf")
        centers = columns(words, x, y)
        title = " ".join(w for a, b, w in words if y-31 <= b <= y-6 and a < centers[5]-20)
        data = [(a, b, w) for a, b, w in words if y+11 < b < end]
        anchors = [(b, w) for a, b, w in data if abs(a-x) < 10 and w.isdigit()]
        legs = []
        for cy, seq in anchors:
            cells = [[] for _ in CENTERS]
            for a, b, w in data:
                if abs(b-cy) <= 6:
                    col = min(range(len(centers)), key=lambda i: abs(a-centers[i]))
                    cells[col].append(w)
            row = dict(zip(COLS, (" ".join(c) for c in cells)))
            if row["seq"] == seq and re.fullmatch("[A-Z]{2}", row["path"]):
                legs.append(row)
        yield dict(page=page.number+1, title=title, candidates=len(anchors), legs=legs)


def analyze(root):
    out = root / "analise"
    out.mkdir(exist_ok=True)
    airports = defaultdict(list)
    for path in sorted(root.glob("*.pdf")):
        airports[path.name[:4]].append(path)
    summary = {}
    for icao, paths in airports.items():
        cache = out / f"{icao}.json"
        digest = out / f"{icao}.sha256"
        fingerprint = hashlib.sha256(Path(__file__).read_bytes())
        for path in paths:
            fingerprint.update(path.name.encode())
            fingerprint.update(path.read_bytes())
        if (cache.exists() and (out / f"{icao}.stats").exists() and digest.exists()
                and digest.read_text() == fingerprint.hexdigest()):
            summary[icao] = json.loads((out / f"{icao}.stats").read_bytes())
            continue
        result = {}
        count = Counter()
        for path in paths:
            try:
                with pymupdf.open(path) as doc:
                    tables = [t for p in doc for t in extract(p)]
                    count["pages"] += len(doc)
            except Exception as exc:
                result[path.name] = {"error": str(exc)}
                count["errors"] += 1
                continue
            result[path.name] = tables
            n = sum(len(t["legs"]) for t in tables)
            count["pdf"] += 1
            count["with_rows"] += bool(n)
            count["legs"] += n
            count["candidates"] += sum(t["candidates"] for t in tables)
        (out / f"{icao}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
        summary[icao] = dict(count)
        (out / f"{icao}.stats").write_text(json.dumps(summary[icao]))
        if not count["errors"]:
            digest.write_text(fingerprint.hexdigest())
    (out / "resumo.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    print(len(summary), sum((Counter(c) for c in summary.values()), Counter()))


def compare(root, proc):
    """Conta coincidências de tipo de perna e fixo, sem presumir procedimentos iguais."""
    import ond
    def field(node, tag):
        return node.findtext(".//{*}" + tag)
    out = root / "analise"
    db = root.parent.parent / "actual_cycle" / "actual.ond"
    fixes = Counter(field(n, "designator") for n in ond.features(db, ("DesignatedPoint", "VOR", "NDB")))
    with (out / "comparacao.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["ICAO", "Proc existente", "PDFs", "PDFs com pernas", "Pernas", "Com fixo",
                         "Fixo encontrado na OND", "Mesmo tipo de perna e fixo no Proc"])
        for file in sorted(out.glob("????.json")):
            ref = proc / (file.stem + ".txt")
            pairs = set()
            if ref.is_file():
                for line in ref.read_text(encoding="latin1").splitlines():
                    fields = line.split(",")
                    if len(fields) > 2:
                        pairs.add(tuple(fields[:2]))
            tables = json.loads(file.read_bytes())
            counts = Counter()
            for blocks in tables.values():
                if not isinstance(blocks, list):
                    continue
                counts["read"] += any(b["legs"] for b in blocks)
                for b in blocks:
                    for leg in b["legs"]:
                        counts["legs"] += 1
                        ident = leg["fix"]
                        if re.fullmatch("[A-Z0-9]{2,5}", ident):
                            counts["fix"] += 1
                            counts["ond"] += ident in fixes
                            counts["match"] += (leg["path"], ident) in pairs
            writer.writerow([file.stem, int(ref.is_file()), len(tables), counts["read"],
                             counts["legs"], counts["fix"], counts["ond"], counts["match"]])


if __name__ == "__main__":
    root = Path(sys.argv[1])
    analyze(root)
    if len(sys.argv) > 2:
        compare(root, Path(sys.argv[2]))
