from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import os
import re
import subprocess
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
import zipfile

import requests

ROOT = Path(__file__).resolve().parent
API = "https://aisweb.decea.mil.br/api/"


def credentials():
    if os.getenv("AISWEB_KEY") and os.getenv("AISWEB_PASS"):
        return os.environ["AISWEB_KEY"], os.environ["AISWEB_PASS"]
    try:
        data = subprocess.check_output([
            "powershell.exe", "-NoProfile", "-Command",
            '[Net.NetworkCredential]::new("",(Get-Content .aiskey | ConvertTo-SecureString)).Password'
        ], cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW, stderr=subprocess.DEVNULL)
        key, password = data.decode().strip().split(":")
        return key, password
    except (AttributeError, OSError, ValueError, subprocess.SubprocessError):
        raise ValueError("Configure AISWEB_KEY e AISWEB_PASS ou execute configurar.ps1.") from None


def today():
    return datetime.now(timezone.utc).date()


def cycle(start):
    # AIRAC 2001, início da sequência de períodos de 28 dias.
    if (start - date(2020, 1, 2)).days % 28:
        raise ValueError("Data da publicação fora do calendário AIRAC.")
    return f"{start:%y}{(start.timetuple().tm_yday - 1) // 28 + 1:02}"


def select(xml, day):
    for item in ET.fromstring(xml).findall("./pub/item"):
        if item.findtext("name") != "Completo":
            continue
        start = date.fromisoformat(re.search(r"\d{4}-\d\d-\d\d", item.findtext("amdt")).group())
        if start <= day < start + timedelta(days=28):
            url = item.findtext("file").split('"')[0]
            if urlsplit(url).netloc != "aisweb.decea.mil.br" or not url.startswith("https://"):
                raise ValueError("Endereço de publicação inesperado.")
            return start, url
    raise ValueError("Nenhum AIXM vigente. Confira as credenciais e a data do computador.")


def current():
    key, password = credentials()
    try:
        r = requests.get(API, params=dict(apiKey=key, apiPass=password, area="pub", type="aixm"),
                         timeout=30, allow_redirects=False)
        r.raise_for_status()
        return select(r.content, today())
    except (requests.RequestException, ET.ParseError, AttributeError, TypeError):
        raise ValueError("Falha na consulta ao AISWEB. Verifique rede e credenciais.") from None


def download(start, url):
    target = ROOT / f".ais-{cycle(start)}.zip"
    if target.exists() and zipfile.is_zipfile(target):
        return target
    temp = target.with_suffix(".part")
    try:
        with requests.get(url, stream=True, timeout=120) as response:
            response.raise_for_status()
            with temp.open("wb") as out:
                for chunk in response.iter_content(262144):
                    out.write(chunk)
        with zipfile.ZipFile(temp) as archive:
            if archive.testzip():
                raise ValueError("Arquivo AIXM corrompido.")
        temp.replace(target)
        return target
    finally:
        temp.unlink(missing_ok=True)
