from collections import defaultdict
from datetime import timedelta
import shutil
from tempfile import TemporaryDirectory
import json
import math
from pathlib import Path
import re
import unicodedata
import xml.etree.ElementTree as ET
from functools import lru_cache

import ond

from ond import cycle, today


def boundary(path):
    edges = defaultdict(list)
    data = json.loads(ond.territory(path))
    for polygon in data["features"][0]["geometry"]["coordinates"]:
        for ring in polygon:
            for (x, y), (u, v) in zip(ring, ring[1:]):
                for band in range(math.floor(min(y, v)), math.floor(max(y, v)) + 1):
                    edges[band].append((x, y, u, v))

    def inside(lat, lon):
        return sum((y > lat) != (v > lat) and lon < x + (lat-y)*(u-x)/(v-y)
                   for x, y, u, v in edges[math.floor(lat)]) % 2
    return inside


def reference(node):
    return node.get("{http://www.w3.org/1999/xlink}href", "").removeprefix("urn:uuid:")


def segment(node):
    layer = {"LOWER": 1, "UPPER": 2}.get(node.findtext("{*}level"))
    route = node.find("{*}routeFormed")
    if not layer or route is None:
        return
    ends = []
    for side in ("start", "end"):
        point = node.find(f"{{*}}{side}/{{*}}EnRouteSegmentPoint")
        if point is None:
            return
        ends.append(next((reference(p) for p in point if reference(p)), ""))

    def altitude(tag, rounding):
        item = node.find("{*}" + tag)
        if item is None or item.get("uom") not in ("FL", "FT") or not item.text:
            return None
        return rounding(float(item.text) / (100 if item.get("uom") == "FT" else 1))

    low = altitude("lowerLimit", math.ceil)
    high = altitude("upperLimit", math.floor)
    if low is None or high is None:
        return
    low = max(low, altitude("minimumEnrouteAltitude", math.ceil) or 0)
    high = min(high, 600)
    directions = {a.findtext("{*}direction") for a in node.findall(".//{*}RouteAvailability")
                  if a.findtext("{*}status") == "OPEN"}
    if not directions or low > high:
        return
    if directions == {"FORWARD", "BACKWARD"}:
        direction = "N"
    elif directions == {"FORWARD"}:
        direction = "F"
    elif directions == {"BACKWARD"}:
        direction = "B"
    else:
        return
    return reference(route), *ends, f"{direction} {layer} {low:3} {high:3}"


def records(path, start):
    return _records(path, start, Path(path).stat().st_mtime_ns)


@lru_cache(maxsize=1)
def _records(path, start, modified):
    inside = boundary(path)
    fixes, radios = {}, {}
    routes, points, systems, segments = {}, {}, {}, []
    kinds = ("DesignatedPoint", "VOR", "NDB", "Navaid", "Route", "RouteSegment")
    for feature in ond.features(path, kinds):
        kind = feature.tag.split("}")[-1]
        uid = feature.findtext("{*}identifier")
        node = feature.find("{*}timeSlice/{*}" + kind + "TimeSlice")
        if not uid or node is None:
            continue

        def field(name):
            return (node.findtext(".//{*}" + name) or "").strip()

        begin, end = field("beginPosition")[:10], field("endPosition")[:10]
        if begin > str(start) or (end and end <= str(start)):
            continue
        if kind == "Route":
            if re.fullmatch("[A-Z0-9]+", field("name")):
                routes[uid] = field("name")
            continue
        if kind == "RouteSegment":
            if part := segment(node):
                segments.append(part)
            continue
        if kind == "Navaid":
            systems[uid] = [reference(n) for n in node.findall(".//{*}theNavaidEquipment")]
            continue
        ident = field("designator")
        if field("icaocode") not in ("", "SB") or not re.fullmatch("[A-Z0-9]{1,5}", ident):
            continue
        pos = field("pos").split()
        if len(pos) != 2:
            continue
        lat, lon = map(float, pos)
        if not inside(lat, lon):
            continue
        coords = f"{lat:13.9f} {lon:14.9f}"
        if kind == "DesignatedPoint":
            if field("type") == "ICAO":
                points[uid] = f"{ident} SB 11"
                fixes[ident] = f"{coords} {ident:>5} ENRT SB 2105431"
            continue
        if field("operationalStatus") != "OPERATIONAL" or not field("elevation"):
            continue
        vor = kind == "VOR"
        height = node.find(".//{*}elevation")
        unit = height.get("uom")
        if unit not in ("M", "FT"):
            continue
        feet = round(float(height.text) / (0.3048 if unit == "M" else 1))
        freq = node.find(".//{*}frequency")
        if freq is None or freq.get("uom", "").upper() != ("MHZ" if vor else "KHZ"):
            continue
        value = float(freq.text) * (100 if vor else 1)
        if abs(round(value)-value) > 0.001 or (vor and not field("magneticVariation")):
            continue
        variation = float(field("magneticVariation")) if vor else 0
        name = unicodedata.normalize("NFKD", field("name")).encode("ascii", "ignore").decode()
        code, power, suffix = (3, 40, "VOR") if vor else (2, 50, "NDB")
        points[uid] = f"{ident} SB {code}"
        radios[code, ident] = (f"{code} {coords} {feet} {round(value)} {power} "
                               f"{variation:.3f} {ident} ENRT SB {name} {suffix}")
    if not fixes or not radios:
        raise ValueError("Pacote sem fixos ou auxílios válidos. Confira a versão do AIXM.")
    for uid, equipment in systems.items():
        for ref in equipment:
            if ref in points:
                points[uid] = points[ref]
                break
    groups = defaultdict(set)
    for route, a, b, limits in segments:
        if route in routes and a in points and b in points and points[a] != points[b]:
            groups[f"{points[a]} {points[b]} {limits}"].add(routes[route])
    if not groups:
        raise ValueError("Nenhuma aerovia válida no pacote AIXM.")
    return fixes, radios, {key: key + " " + "-".join(sorted(names)) for key, names in groups.items()}


FILES = ("earth_fix.dat", "earth_nav.dat", "earth_awy.dat", "cycle.json", "CIFP.log")
GNS_FILES = ("Airports.txt", "ATS.txt", "Navaids.txt", "Waypoints.txt", "cycle_info.txt", "cycle.json", "Proc.log")
MANIFEST = "opennavdata.json"


def safe_name(name):
    return isinstance(name, str) and (name in FILES + GNS_FILES or
                                      bool(re.fullmatch(r"Proc/S[A-Z0-9]{3}\.txt|CIFP/S[A-Z0-9]{3}\.dat", name)))


def backup_files(folder):
    if not folder:
        return []
    backup = Path(folder) / "backup"
    try:
        names = json.loads((backup / MANIFEST).read_bytes())
        if (not isinstance(names, list) or backup.resolve() != Path(folder).resolve() / "backup"
                or any(not safe_name(n) or not (backup / n).is_file()
                       or (backup / n).resolve() != backup.resolve() / n
                       or (backup / n).is_symlink() for n in names)):
            return []
        return names
    except (OSError, ValueError):
        return []


def replace_files(staged, root, names, rollback):
    installed = []
    try:
        for name in names:
            (staged / name).replace(root / name)
            installed.append(name)
    except OSError:
        for name in reversed(installed):
            dest = root / name
            original = rollback / name
            if original.exists():
                shutil.copy2(original, dest)
            else:
                dest.unlink(missing_ok=True)
        raise


def prepare_subfolders(names, roots):
    for subfolder in ("Proc", "CIFP"):
        if any(n.startswith(subfolder + "/") for n in names):
            for root in roots:
                path = root / subfolder
                if path.resolve() != root.resolve() / subfolder:
                    raise ValueError(f"Pasta {subfolder} redirecionada para fora do destino.")
                path.mkdir(exist_ok=True)


def restore(folder):
    names = backup_files(folder)
    if not names:
        raise ValueError("Nenhum backup completo disponível neste destino.")
    root = Path(folder)
    with TemporaryDirectory(dir=root) as tmp:
        staged = Path(tmp)
        rollback = staged / "original"
        rollback.mkdir()
        prepare_subfolders(names, (root, staged, rollback))
        for name in names:
            shutil.copy2(root / "backup" / name, staged / name)
            if (root / name).exists():
                shutil.copy2(root / name, rollback / name)
        replace_files(staged, root, names, rollback)
    return f"Restauração concluída. Arquivos restaurados: {len(names)}."


def install(staged, folder, files):
    backup = folder / "backup"
    backup.mkdir(exist_ok=True)
    if backup.resolve() != folder.resolve() / "backup":
        raise ValueError("A pasta backup deve estar dentro do destino.")
    managed = tuple(dest.relative_to(folder).as_posix() for dest in files)
    if not all(safe_name(n) for n in managed):
        raise ValueError("Arquivo fora do formato de exportação.")
    if not (backup / MANIFEST).exists() and any((backup / n).exists() for n in managed):
        raise ValueError("A pasta backup contém uma cópia externa. Mova essa cópia antes de atualizar.")
    previous = staged / "previous"
    previous.mkdir()
    names = [name for name in managed if (folder / name).exists()]
    snapshot = staged / "snapshot"
    snapshot.mkdir()
    prepare_subfolders(managed, (folder, backup, previous, snapshot))
    for name in names:
        shutil.copy2(folder / name, snapshot / name)
    (snapshot / MANIFEST).write_text(json.dumps(names), encoding="utf8")
    moved, written = [], []
    try:
        for name in (*managed, MANIFEST):
            dest = backup / name
            if dest.is_dir():
                raise ValueError(f"Há uma pasta no lugar do arquivo {dest}.")
            if dest.exists():
                dest.replace(previous / name)
                moved.append(dest)
            if (snapshot / name).exists():
                (snapshot / name).replace(dest)
                written.append(dest)
        replace_files(staged, folder, managed, backup)
    except (OSError, ValueError):
        for dest in written:
            dest.unlink(missing_ok=True)
        for dest in moved:
            (previous / dest.relative_to(backup)).replace(dest)
        raise


def export(path, start, folder):
    import cifp
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError("Escolha uma pasta existente.")
    fixes, radios, airways = records(path, start)
    if not start <= today() < start + timedelta(days=28):
        raise ValueError("Ciclo expirado. Consulte novamente.")
    procedures, terminal = cifp.convert(path, start, fixes, radios)
    datasets = [("fix", 1101, fixes | terminal), ("nav", 1150, radios), ("awy", 1100, airways)]
    with TemporaryDirectory(dir=folder) as tmp:
        files = []
        for name, version, data in datasets:
            dest = folder / f"earth_{name}.dat"
            header = (f"I\n{version} Version - data cycle {cycle(start)}, build {today():%Y%m%d}, "
                      f"metadata {name.title()}XP{version}. OpenNavdata DECEA\n\n")
            (Path(tmp) / dest.name).write_bytes(
                (header + "\n".join(data[k] for k in sorted(data)) + "\n99\n").encode("ascii"))
            files.append(dest)
        (Path(tmp) / "CIFP").mkdir()
        for name, content in procedures.items():
            (Path(tmp) / name).write_text(content, encoding="utf8" if name == "CIFP.log" else "ascii")
            files.append(folder / name)
        files.append(folder / "cycle.json")
        (Path(tmp) / "cycle.json").write_text(json.dumps({
            "cycle": cycle(start), "name": "OpenNavdata Brasil (X-Plane 11.50+)"
        }), encoding="utf8")
        install(Path(tmp), folder, files)
    return "Destinos de exportação atualizados!"
