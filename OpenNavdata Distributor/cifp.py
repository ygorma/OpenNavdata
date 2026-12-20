"""X-Plane 11.50+ — registros XP CIFP 1102 por aeródromo."""
from collections import Counter, defaultdict
import re

import gns430
import procedures
import xplane


def dms(value, latitude):
    hemi = ("NS" if latitude else "EW")[value < 0]
    deg, rest = divmod(round(abs(value) * 360000), 360000)
    minute, seconds = divmod(rest, 6000)
    return f"{hemi}{deg:0{2 if latitude else 3}d}{minute:02}{seconds:04}"


def runway(ident, data, ils):
    uid, coords, elevation, displaced, _ = data
    lat, lon = map(float, coords.split(","))
    loc, category = ils.get(uid, ("", " "))
    return (f"RWY:RW{ident},     ,      ,{elevation:05}, ,{loc:4},{category},   ;"
            f"{dms(lat, True)},{dms(lon, False)},{displaced:04};")


def scaled(value, width=4, factor=10):
    text = str(round(float(value) * factor))
    if len(text) > width:
        raise ValueError(f"valor fora do campo CIFP: {value}")
    return text.zfill(width)


def encode(row, coords, final=False, last=False):
    """Mantém os dados de origem para o formato nativo, inclusive esperas em minutos."""
    code = row["path"]
    if code not in ("CA", "VA", "VI", "VM", "IF", "TF", "CF", "DF", "FC", "FM", "HF", "HM"):
        raise ValueError(f"perna não suportada: {code}")
    fix = re.sub(r"^RWY(?=\d)", "RW", row["fix"].rstrip("*"))
    if code in ("CA", "VA", "VI", "VM"):
        fix = ""
    elif fix not in coords:
        raise ValueError(f"fixo ausente ou ambíguo: {fix}")
    turn = {"N/A": " ", "L": "L", "R": "R"}.get(row["turn"])
    if not turn:
        raise ValueError("curva indefinida")
    alt, upper, lower, _, speed = procedures.restrictions(row)
    if code in ("CA", "VA") and not alt:
        raise ValueError("altitude ausente")
    course, distance = "    ", "    "
    if code not in ("IF", "DF") and (code != "TF" or final):
        match = re.match(r"([0-9.]+)[^0-9]*Mag", row["course"], re.I)
        if match:
            course = scaled(match[1])
        elif code != "TF":
            raise ValueError("rumo magnético ausente")
        if code in ("TF", "CF", "FC", "HF", "HM"):
            raw = row["distance_nm"]
            if raw != "N/A":
                timed = re.fullmatch(r"(\d+(?:\.\d+)?)(?::00)?\s*min", raw)
                distance = "T"+scaled(timed[1], 3) if timed else scaled(raw)
            elif code in ("HM", "HF", "FC"):
                raise ValueError("espera ou percurso sem distância/tempo")
    angle = row["vertical_angle"]
    return dict(code=code, fix=fix, turn=turn, alt="  +-B"[alt],
                high=scaled(upper, 5, 1) if alt else "     ",
                low=scaled(lower, 5, 1) if alt == 4 else "     ",
                speed=f"{speed:03}" if speed else "   ",
                limit="-" if speed and row["speed_description"] == "-" else " ",
                course=course, distance=distance, over=row["fly_over"].upper()=="Y",
                angle=scaled(angle, 4, 100) if final and angle.startswith("-") else "    ",
                rec=row["rec_navaid"], role=row["role"], nav=row["navigation"])


def header(key):
    kind, name, trans, typ, *extra = key.split(",")
    if kind == "APPTR":
        return "APPCH", "A", name, typ, None
    if kind == "FINAL":
        return "APPCH", typ, name, " ", int(extra[0])
    if re.fullmatch(r"\d\d[LCR]?", trans):
        trans = "RW" + trans
    return kind, typ, name, trans, None


def render(key, legs, context):
    kind, typ, name, trans, final_count = header(key)
    enroute, radios, runways, transition, ils = context
    if not re.fullmatch("[A-Z0-9 ]{1,5}", trans):
        raise ValueError("transição inválida")
    lines = []
    for seq, leg in enumerate(legs, 1):
        fix, code = leg["fix"], leg["code"]
        section, sub, flag = " ", " ", " "
        if fix:
            if fix in runways:
                section, sub, flag = "P", "G", "G"
            elif fix in radios:
                section, sub, flag = "D", radios[fix], "V" if radios[fix]==" " else "B"
            elif fix in enroute:
                section, sub, flag = "E", "A", "E"
            else:
                section, sub, flag = "P", "C", "E"
        end = seq == len(legs)
        missed = final_count is not None and seq == final_count+1
        map_point = seq == final_count
        role = " "
        if kind == "APPCH":
            if map_point:
                role = "M"
            elif code in ("HF", "HM"):
                role = "H"
            elif typ == "A":
                role = "A" if seq == 1 else "B" if end else " "
            elif seq == 1:
                role = "I"
            elif leg["role"] == "FAF":
                role = "F"
        over = "Y" if leg["over"] or map_point else " "
        if end and fix:
            over = "B" if over=="Y" and code != "HM" else "E"
        if not fix:
            over = " "
        desc = flag + over + ("M" if missed else " ") + role
        rec = leg["rec"]
        ref = [" "]*4
        if rec in radios:
            ref = [rec, "SB", "D", radios[rec]]
        elif rec in ils:
            ref = [rec, "SB", "P", "I"]
        rnp = "   "
        if code != "IF" and "RNP" in leg["nav"]:
            rnp = "302" if map_point or leg["nav"] == "RNP 0.3" else "010"
        ta = f"{transition:05}" if transition and seq == 1 and kind == "SID" else "     "
        suffix = [" "]*4
        if kind == "APPCH":
            suffix = [" ", "B", "J", "S"] if name.startswith("R") else [" ", "0", "N" if name.startswith("I") else " ", "S"]
        fields = [f"{kind}:{seq*10:03}", typ, name, trans, fix or " ", "SB" if fix else " ",
                  section, sub, desc, leg["turn"], rnp, code, " ", *ref,
                  "      ", "    ", "    ", leg["course"], leg["distance"],
                  leg["alt"], leg["high"], leg["low"], ta, leg["limit"], leg["speed"],
                  leg["angle"], "   ", " ", " ", " ", " ", *suffix]
        lines.append(",".join(fields)+";")
    return lines


def convert(path, start, fixes, radios):
    runways = defaultdict(dict)
    gns430.airports(path, start, xplane.boundary(path), {}, runways)
    ils = {}
    points = defaultdict(set)
    for kind, uid, node in gns430.objects(path, start, ("DesignatedPoint", "Navaid")):
        ident = gns430.field(node, "designator")
        if kind == "Navaid":
            if gns430.field(node, "type") in ("ILS", "ILS_DME") and re.fullmatch("[A-Z0-9]{1,4}", ident):
                category = {"I":"1", "II":"2", "III":"3"}.get(gns430.field(node, "signalPerformance"), " ")
                ils[gns430.link(node, "runwayDirection")] = (ident, category)
            continue
        pos = gns430.field(node, "pos").split()
        if (len(pos)==2 and re.fullmatch("[A-Z0-9]{1,5}", ident)
                and gns430.field(node, "icaocode") in ("", "SB")):
            points[ident].add(tuple(map(float, pos)))
    coords = {k: next(iter(v)) for k,v in points.items() if len(v)==1}
    radio_ids = {ident: " " if code == 3 else "B" for code, ident in radios}
    coords.update(dict.fromkeys(radio_ids))

    def render_blocks(icao, blocks):
        strips = runways[icao]
        locs = {ils[r[0]][0] for r in strips.values() if r[0] in ils}
        context = fixes, radio_ids, {"RW"+r for r in strips}, next(iter(strips.values()))[-1], locs
        # O comprimento da final faz parte do cabeçalho legado, mas não
        # distingue duas aproximações no CIFP.
        return {(key.rsplit(",", 1)[0] if key.startswith("FINAL,") else key):
                render(key, rows, context) for key, rows in blocks.items()}

    output, skipped = procedures.grouped(path, runways, coords, encode, render_blocks)
    files, terminal, counts = {}, {}, Counter()
    for icao, blocks in sorted(output.items()):
        if not blocks:
            continue
        lines = []
        for key in sorted(blocks, key=lambda k: (("SID","STAR","APPTR","FINAL").index(k.split(",")[0]), k)):
            counts[key.split(",")[0]] += 1
            for line in blocks[key]:
                fields = line.split(",")
                if fields[6:8] == ["P", "C"]:
                    ident = fields[4]
                    lat, lon = coords[ident]
                    terminal[f"{ident}/{icao}"] = f"{lat:13.9f} {lon:14.9f} {ident:>5} {icao} SB 4595794"
                lines.append(line)
        lines.extend(runway(k, v, ils) for k, v in sorted(runways[icao].items()))
        files[f"CIFP/{icao}.dat"] = "\n".join(lines)+"\n"
    if not files:
        raise ValueError("Nenhuma tabela CIFP pôde ser convertida.")
    files["CIFP.log"] = "\n".join([f"Aeródromos: {len(files)}",
        *(f"{k}: {counts[k]}" for k in ("SID","STAR","APPTR","FINAL")),
        f"Cartas ou blocos omitidos: {len(skipped)}", *skipped])+"\n"
    return files, terminal
