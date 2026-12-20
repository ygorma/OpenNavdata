"""Conversão das tabelas de codificação OND para blocos GNS430."""
from collections import defaultdict, Counter
from contextlib import closing
import json
import re

import ond


def restrictions(row):
    upper, lower = row["upper_ft"], row["lower_ft"]
    if upper == lower == "N/A":
        altitude = (0, 0, 0)
    elif re.fullmatch(r"[B-]\d+", upper) and re.fullmatch(r"[B+]\d+", lower):
        altitude = (4, int(upper[1:]), int(lower[1:]))
        if altitude[1] < altitude[2]:
            raise ValueError("janela de altitude invertida")
    else:
        limit = lower if upper == "N/A" else upper
        if "N/A" not in (upper, lower) or not re.fullmatch(r"[@+R-]\d+", limit):
            raise ValueError(f"altitude {upper}/{lower}")
        altitude = ({"@": 1, "+": 2, "R": 2, "-": 3}[limit[0]], int(limit[1:]), 0)
    speed = row["speed_kt"]
    if speed == "N/A":
        return (*altitude, 0, 0)
    if not re.fullmatch(r"[0-9]{2,3}", speed) or row["speed_description"] not in ("-", "@", "N/A"):
        raise ValueError(f"velocidade {speed}")
    return (*altitude, 1, int(speed))


def leg(row, coords, final=False, last=False):
    code = row["path"]
    ident = re.sub(r"^RWY(?=\d)", "RW", row["fix"].rstrip("*"))
    turn = {"N/A": 0, "L": 1, "R": 2}.get(row["turn"])
    if turn is None:
        raise ValueError("curva não reconhecida")
    role = {"FAF": 2, "LTP": 3, "FTP": 3, "MAPT": 3}.get(row["role"], 0) if final else 0
    if final and last:
        role = 3
    tail = (*restrictions(row), 0, role, int(row["fly_over"].upper() == "Y" or (final and last)))
    match = re.match(r"([0-9]+(?:\.[0-9]+)?)[^0-9]*Mag", row["course"], re.I)
    if code in ("CA", "VA", "VI", "VM", "CF", "FC", "FM", "HM", "HF") and not match:
        raise ValueError(f"{code} sem rumo magnético")
    course = f"{float(match[1]):.1f}" if match else "0.0"
    if code in ("CA", "VA"):
        if not tail[0]:
            raise ValueError(f"{code} sem altitude")
        fields = (code, turn, course)
    elif code in ("VI", "VM"):
        fields = (code, turn, " ", "0.0", course)
    elif code in ("IF", "DF", "TF", "CF", "FC", "FM", "HM", "HF"):
        if ident not in coords:
            raise ValueError(f"fixo ausente ou ambíguo: {ident}")
        rec = row["rec_navaid"]
        if rec == "N/A" or not re.fullmatch("[A-Z0-9]{1,4}", rec):
            rec = " "
        fields = (code, ident, *coords[ident])
        if code != "IF":
            fields += (turn,)
        fields += (rec, "0.0", "0.0")
        if code not in ("IF", "DF"):
            fields += (course,)
            if code != "FM":
                dist = row["distance_nm"]
                if code in ("HM", "HF"):
                    if re.fullmatch(r"1(?:\.0+|:00)?\s*min", dist):
                        dist = "04.3"
                    elif not re.fullmatch(r"\d+(?:\.\d+)?", dist):
                        raise ValueError(f"espera sem distância: {dist}")
                    tail = (*tail[:-1], 0, 0)
                elif dist == "N/A" and code != "FC":
                    dist = "0.0"
                elif not re.fullmatch(r"\d+(?:\.\d+)?", dist):
                    raise ValueError(f"distância {dist}")
                fields += (dist,)
    else:
        raise ValueError(f"perna não suportada: {code}")
    return ",".join(map(str, (*fields, *tail)))


def sequences(legs):
    groups = []
    for row in legs:
        if not groups or int(row["seq"]) <= int(groups[-1][-1]["seq"]):
            groups.append([])
        groups[-1].append(row)
    return groups


def approach(title, runway, groups, coords, encode=leg):
    match = re.match(r"IAC (RNP|ILS|VOR|LOC|NDB)(?: ([A-Z])\b)?", title)
    if not match:
        raise ValueError("tipo de aproximação")
    kind = {"RNP": "R", "ILS": "I", "VOR": "D", "LOC": "L", "NDB": "N"}[match[1]]
    name = kind + runway + (match[2] or "")
    parts = defaultdict(list)
    for group in groups:
        parts[group[0]["transition"]].append(group)
    if len(parts["FINAL"]) != 1 or len(parts["MA"]) != 1:
        raise ValueError("final ou arremetida incompleta")
    final, missed = parts["FINAL"][0], parts["MA"][0]
    if final[0]["path"] != "IF":
        raise ValueError("início de final indefinido")
    lines = [encode(row, coords, True, idx == len(final)-1) for idx, row in enumerate(final)]
    lines.extend(encode(row, coords) for row in missed)
    result = {}
    for group in parts["APCH"]:
        if group[-1]["fix"] != final[0]["fix"] or group[0]["path"] != "IF":
            raise ValueError("transição desconectada da final")
        header = f"APPTR,{name},{runway},{group[0]['fix'].rstrip('*')}"
        result[header] = [encode(row, coords) for row in group]
    result[f"FINAL,{name},{runway},{kind},{len(final)}"] = lines
    return result


def routes(kind, title, runways, groups, coords, encode=leg):
    match = re.search(r"\b([A-Z0-9]{2,5})\s*([0-9][A-Z])\s*$", title)
    if not match:
        raise ValueError("designador não reconhecido")
    fix, suffix = match.groups()
    name = fix[:4] + suffix
    rnav = "RNAV" in title or "RNP" in title
    result = {}

    def add(key, typ, rows):
        if not re.fullmatch("[A-Z0-9]{1,5}", key):
            raise ValueError("identificador de transição")
        header = f"{kind},{name},{key},{typ if rnav else typ-3}"
        lines = [encode(row, coords) for row in rows]
        if header in result and result[header] != lines:
            raise ValueError("transições conflitantes")
        result[header] = lines

    if (kind == "STAR" and len(groups) > 1
            and not any(g[0]["transition"].startswith("RW") for g in groups)
            and all(any(r["fix"] == fix for r in g) for g in groups)):
        # Algumas tabelas repetem a parte comum em cada transição de chegada.
        tails = []
        for group in groups:
            pos = next(i for i, r in enumerate(group) if r["fix"] == fix)
            if pos:
                add(group[0]["fix"], 4, group[:pos+1])
            tails.append([dict(group[pos], path="IF", rec_navaid="N/A"), *group[pos+1:]])
        # A curva de entrada no primeiro TF depende da transição escolhida.
        if all(len(t) > 1 and t[1]["path"] == "TF" for t in tails) and len({t[1]["turn"] for t in tails}) > 1:
            for tail in tails:
                tail[1] = dict(tail[1], turn="N/A")
        for runway in runways:
            for tail in tails:
                add(runway, 5, tail)
        return result

    common = [g for g in groups if g[0]["transition"] in ("COMMON", "COMON")]
    for idx, group in enumerate(groups):
        key = group[0]["transition"].replace(" ", "")
        if group in common:
            continue
        rw = re.fullmatch(r"RWY?([0-9]{2}[LCR]?)?", key)
        if rw or len(groups) == 1 or (kind == "SID" and idx == 0):
            selected = [rw[1]] if rw and rw[1] else runways
            for runway in selected:
                if runway not in runways:
                    raise ValueError("pista incompatível")
                rows = group
                if common:
                    first, second = (group, common[0]) if kind == "SID" else (common[0], group)
                    if len(common) != 1 or first[-1]["fix"] != second[0]["fix"]:
                        raise ValueError("trecho comum desconectado")
                    rows = first + second[1:]
                add(runway, 4 if kind == "SID" and len(runways)>1 else 5, rows)
        else:
            add(key, 6 if kind == "SID" else 4, group)
    if not any(h.split(",")[2] in runways for h in result):
        raise ValueError("trecho de pista ausente")
    return result


def convert(path, airports, radios, fixes):
    points = defaultdict(set)
    for line in fixes:
        ident, lat, lon, _ = line.split(",")
        points[ident].add((lat, lon))
    for line in radios:
        values = line.split(",")
        points[values[0]].add(tuple(values[6:8]))
    # A malha terrestre exclui fixos costeiros. Use-os apenas quando referenciados
    # por uma carta de aeródromo brasileiro e identificados sem ambiguidade.
    for feature in ond.features(path, ("DesignatedPoint",)):
        node = feature.find("{*}timeSlice/{*}DesignatedPointTimeSlice")
        if node is None or node.findtext(".//{*}icaocode") not in (None, "", "SB"):
            continue
        ident = node.findtext("{*}designator")
        pos = (node.findtext(".//{*}pos") or "").split()
        if ident and len(pos) == 2:
            points[ident].add(tuple(f"{float(v):.6f}" for v in pos))
    coords = {k: next(iter(v)) for k, v in points.items() if len(v) == 1}
    thresholds = {}
    for block in airports:
        airport, *lines = block.splitlines()
        thresholds[airport.split(",")[1]] = {r[1]: tuple(r[8:10]) for r in (line.split(",") for line in lines)}
    output, skipped = grouped(path, thresholds, coords)
    return proc_files(output, skipped)


def grouped(path, thresholds, coords, encode=leg, render=None):
    output = defaultdict(dict)
    skipped = []
    sql = """SELECT icao,kind,name,status,title,candidates,legs_json FROM charts
             LEFT JOIN procedures ON chart_id=charts.id ORDER BY icao,charts.id,procedures.id"""
    with closing(ond.connect(path)) as db:
        for icao, kind, chart, status, title, size, payload in db.execute(sql):
            try:
                if status != "OK" or not payload:
                    raise ValueError(status if status != "OK" else "sem dados")
                if icao not in thresholds or not re.fullmatch("S[A-Z0-9]{3}", icao):
                    raise ValueError("aeródromo sem cabeceiras")
                text = " ".join(title.upper().split())
                if not text.startswith(kind+" "):
                    raise ValueError("título incompatível")
                prefix, _, rw = text.partition("RWY")
                if not rw.strip():
                    rw = chart.upper().partition("RWY")[2]
                runways = re.findall(r"\b[0-3][0-9][LCR]?\b", rw)
                if not runways or not set(runways).issubset(thresholds[icao]):
                    raise ValueError(f"pista não identificada: {rw}")
                legs = json.loads(payload)
                if not legs or len(legs) != size:
                    raise ValueError("tabela incompleta")
                groups = sequences(legs)
                if kind == "IAC":
                    if len(runways) != 1:
                        raise ValueError("aproximação para múltiplas pistas")
                    runway = runways[0]
                    local = dict(coords, **{"RW"+runway: thresholds[icao][runway]})
                    blocks = approach(prefix, runway, groups, local, encode)
                else:
                    blocks = routes(kind, prefix, runways, groups, coords, encode)
                if render:
                    blocks = render(icao, blocks)
                if any(h in output[icao] and output[icao][h] != v for h, v in blocks.items()):
                    raise ValueError("designador duplicado com conteúdo divergente")
                output[icao].update(blocks)
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                skipped.append(f"{icao} | {title or chart} | {exc}")
    return output, skipped


def proc_files(output, skipped):
    files = {}
    totals = Counter()
    order = ("SID", "STAR", "APPTR", "FINAL")
    for icao, blocks in output.items():
        if not blocks:
            continue
        headers = sorted(blocks, key=lambda h: (order.index(h.split(",")[0]), h))
        totals.update(h.split(",")[0] for h in headers)
        files[f"Proc/{icao}.txt"] = "\n\n".join("\n".join([h, *blocks[h]]) for h in headers)
    if not files:
        raise ValueError("Nenhum procedimento convertido. Confira a base OND.")
    report = [f"Aeródromos: {len(files)}", *(f"{key}: {totals[key]}" for key in order),
              f"Cartas ou blocos omitidos: {len(skipped)}", *skipped]
    files["Proc.log"] = "\n".join(report)
    return files
