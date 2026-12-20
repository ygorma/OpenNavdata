"""Exportação da base brasileira para o formato legado GNS430."""
from collections import defaultdict
from datetime import timedelta
from functools import lru_cache
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unicodedata

import ond
import procedures
import xplane

NAME = ("X-Plane GNS430, FF757/767/777, X-Crafts Embraer E-175/195, Aerobask SkyView, "
        "JRollon Planes CRJ200, JARDesign A320/A330, ToLiss A319 (XP10), STMA Aircraft, Magknight 787AE")
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()


def field(node, name):
    return (node.findtext(".//{*}" + name) or "").strip()


def link(node, name):
    target = node.find(".//{*}" + name)
    return xplane.reference(target) if target is not None else ""


def feet(node, name, default=0):
    item = node.find(".//{*}" + name)
    if item is None or not item.text or item.get("uom") not in ("M", "FT"):
        return default
    return round(float(item.text) / (0.3048 if item.get("uom") == "M" else 1))


def label(node):
    text = unicodedata.normalize("NFKD", field(node, "name")).encode("ascii", "ignore").decode()
    return " ".join(text.upper().replace(",", " ").split())[:20]


def objects(path, start, kinds):
    for feature in ond.features(path, kinds):
        kind = feature.tag.split("}")[-1]
        uid = feature.findtext("{*}identifier")
        node = feature.find("{*}timeSlice/{*}" + kind + "TimeSlice")
        if not uid or node is None:
            continue
        begin, end = field(node, "beginPosition")[:10], field(node, "endPosition")[:10]
        if begin <= str(start) and (not end or end > str(start)):
            yield kind, uid, node


def position(node, inside):
    parts = field(node, "pos").split()
    if len(parts) == 2:
        lat, lon = map(float, parts)
        if inside(lat, lon):
            return f"{lat:.6f},{lon:.6f}"


def airports(path, start, inside, ils, runway_data=None):
    ads, strips, directions, thresholds = {}, {}, {}, {}
    # Aeródromos costeiros e insulares podem ficar fora da malha simplificada.
    def brazilian_position(lat, lon):
        return -35 <= lat <= 6 and -75 <= lon <= -28

    kinds = ("AirportHeliport", "Runway", "RunwayDirection", "RunwayCentrelinePoint")
    for kind, uid, n in objects(path, start, kinds):
        ident = field(n, "designator")
        if kind == "AirportHeliport":
            if field(n, "type") not in ("AD", "AH") or not re.fullmatch("S[A-Z0-9]{3}", ident):
                continue
            national = ident.startswith("SB") and field(n, "locationIndicatorICAO") == ident
            coords = position(n, brazilian_position if national else inside)
            if coords:
                ads[uid] = (ident, label(n), coords, feet(n, "fieldElevation"), feet(n, "transitionAltitude"))
        elif kind == "Runway":
            if field(n, "type") == "RWY" and field(n, "abandoned") != "YES":
                surface = 1 if field(n, "composition") in ("ASPH", "CONC", "BITUM", "PEM") else 2
                strips[uid] = (link(n, "associatedAirportHeliport"), feet(n, "nominalLength"),
                               feet(n, "nominalWidth"), surface)
        elif kind == "RunwayDirection":
            if re.fullmatch(r"[0-9]{2}[LCR]?", ident):
                bearing = field(n, "magneticBearing")
                heading = round(float(bearing)) if bearing else int(ident[:2])*10
                directions[uid] = (link(n, "usedRunway"), ident, heading % 360 or 360)
        elif field(n, "role") in ("THR", "DISTHR"):
            # A cabeceira só é exportada se vinculada a um aeródromo aceito.
            coords = position(n, brazilian_position)
            if coords:
                lda = next((feet(d, "distance") for d in n.findall(".//{*}RunwayDeclaredDistance")
                            if field(d, "type") == "LDA"), 0)
                thresholds[link(n, "onRunway")] = (coords, feet(n, "elevation", None), lda)
    rows = defaultdict(list)
    for uid, (strip, ident, heading) in directions.items():
        if strip not in strips or uid not in thresholds:
            continue
        ad, length, width, surface = strips[strip]
        if ad not in ads or not length or not width:
            continue
        coords, elevation, lda = thresholds[uid]
        freq, slope, height = ils.get(uid, (0, 0, 0))
        if elevation is None:
            elevation = ads[ad][3]
        if runway_data is not None:
            code, _, _, _, transition = ads[ad]
            runway_data[code][ident] = (uid, coords, elevation, max(0, length-lda) if lda else 0, transition)
        line = (f"R,{ident},{heading},{length},{width},{int(bool(freq))},{freq:.3f},"
                f"{heading if freq else 0},{coords},{elevation},{slope:.2f},{height},{surface},0")
        rows[ad].append((line, length))
    blocks = []
    for ad in sorted(rows, key=ads.get):
        code, name, coords, elev, transition = ads[ad]
        longest = max(length for _, length in rows[ad])
        header = f"A,{code},{name},{coords},{elev},{transition},0,{longest},0"
        blocks.append("\n".join([header] + sorted(line for line, _ in rows[ad])))
    return blocks


def airways(segments, routes, points):
    groups = defaultdict(list)
    for (route, a, b, limits), seq, track, reverse, distance in segments:
        if route not in routes or a not in points or b not in points or not distance:
            continue
        if points[a] != points[b] and track:
            groups[routes[route]].append((seq, points[a], points[b], track, reverse, float(distance), limits[0]))
    blocks = []
    for name, legs in sorted(groups.items()):
        lines = []
        last, previous = None, 0
        backwards = all(leg[-1] == "B" for leg in legs)
        for _, a, b, track, reverse, length, direction in sorted(legs, reverse=backwards):
            if direction == "B" or (direction == "N" and last == b):
                if not reverse:
                    continue
                a, b, track = b, a, reverse
            course = round(float(track))
            if a != last:
                previous = 0
            lines.append(f"S,{a},{b},{previous},{course},{length:.2f}")
            last, previous = b, course
        blocks.append("\n".join([f"A,{name},{len(lines)}"] + lines))
    return blocks


@lru_cache(maxsize=1)
def records(path, start, modified):
    inside = xplane.boundary(path)
    points, fixes, radios, systems, routes = {}, {}, {}, {}, {}
    loc, glide, ils, segments = {}, {}, {}, []
    kinds = ("DesignatedPoint", "VOR", "NDB", "Navaid", "Route", "RouteSegment", "Localizer", "Glidepath")
    for kind, uid, n in objects(path, start, kinds):
        ident = field(n, "designator")
        if kind == "Route":
            if re.fullmatch("[A-Z0-9]+", field(n, "name")):
                routes[uid] = field(n, "name")
        elif kind == "RouteSegment":
            part = xplane.segment(n)
            if part:
                segments.append((part, int(field(n, "seq") or 0), field(n, "magneticTrack"),
                                 field(n, "reverseMagneticTrack"), field(n, "length")))
        elif kind == "Navaid":
            refs = [xplane.reference(i) for i in n.findall(".//{*}theNavaidEquipment")]
            systems[uid] = field(n, "type"), refs, link(n, "runwayDirection")
        elif kind == "Localizer":
            if field(n, "operationalStatus") == "OPERATIONAL":
                loc[uid] = float(field(n, "frequency") or 0)
        elif kind == "Glidepath":
            if field(n, "operationalStatus") == "OPERATIONAL":
                glide[uid] = float(field(n, "slope") or 0), feet(n, "rdh")
        elif field(n, "icaocode") in ("", "SB") and re.fullmatch("[A-Z0-9]{1,5}", ident):
            coords = position(n, inside)
            if not coords:
                continue
            if kind == "DesignatedPoint":
                if field(n, "type") in ("ICAO", "TERMINAL"):
                    points[uid] = f"{ident},{coords}"
                    fixes[uid] = points[uid] + ",SB"
            elif field(n, "operationalStatus") == "OPERATIONAL" and field(n, "frequency"):
                points[uid] = f"{ident},{coords}"
                radios[uid] = (ident, label(n), float(field(n, "frequency")), kind == "VOR",
                               coords, feet(n, "elevation"))
    dme = set()
    for uid, (kind, refs, runway) in systems.items():
        for ref in refs:
            if ref in radios:
                points[uid] = points[ref]
                if kind == "VOR_DME":
                    dme.add(ref)
            if runway and ref in loc and kind in ("ILS", "ILS_DME"):
                slope, height = next((glide[r] for r in refs if r in glide), (0, 0))
                ils[runway] = loc[ref], slope, height
    nav = [f"{ident},{name},{freq:.3f},{int(vor)},{int(uid in dme)},195,{coords},{elev},SB,0"
           for uid, (ident, name, freq, vor, coords, elev) in radios.items()]
    return airports(path, start, inside, ils), airways(segments, routes, points), sorted(nav), sorted(set(fixes.values()))


def stamp(day, sep=""):
    return f"{day.day:02}{sep}{MONTHS[day.month-1]}"


def export(path, start, folder):
    root = Path(folder)
    if not root.is_dir():
        raise ValueError("Escolha uma pasta existente.")
    ads, ats, nav, fixes = records(path, start, Path(path).stat().st_mtime_ns)
    if not all((ads, ats, nav, fixes)):
        raise ValueError("Dados insuficientes para o GNS430.")
    end = start + timedelta(days=28)
    if not start <= ond.today() < end:
        raise ValueError("Ciclo expirado. Consulte novamente.")
    previous = start - timedelta(days=28)
    cycle = ond.cycle(start)
    header = (f"X,{cycle},{stamp(start)}{stamp(end)}/{end:%y},{ond.cycle(previous)},"
              f"{stamp(previous)}{stamp(start-timedelta(days=1))}/{previous:%y}")
    info = (f"AIRAC cycle    : {cycle}\nVersion        : 1\n"
            f"Valid (from/to): {stamp(start, '/')}/{start.year} - {stamp(end, '/')}/{end.year}\n\n"
            "OpenNavdata - DECEA Brasil - Simulation only. Partial procedures, see Proc.log.")
    contents = {"Airports.txt": "\n\n".join([header] + ads), "ATS.txt": "\n\n".join(ats),
                "Navaids.txt": "\n".join(nav), "Waypoints.txt": "\n".join(fixes),
                "cycle_info.txt": info, "cycle.json": json.dumps(
                    {"cycle": cycle, "revision": "1", "name": NAME}, separators=(",", ":"))}
    contents.update(procedures.convert(path, ads, nav, fixes))
    with TemporaryDirectory(dir=root) as temp:
        staged = Path(temp)
        (staged / "Proc").mkdir()
        for name, text in contents.items():
            (staged / name).write_text(text + "\n", encoding="utf8" if name == "Proc.log" else "ascii")
        xplane.install(staged, root, [root / name for name in contents])
    return "Destinos de exportação atualizados!"
