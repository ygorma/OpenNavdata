from datetime import date
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import decea
import ond


class Tests(TestCase):
    def test_chart_cache(self):
        import cartas
        from unittest.mock import Mock
        start = date(2026, 11, 26)
        item = ('<item><tipo>{}</tipo><IcaoCode>SBYS</IcaoCode><tabcode>'
                'https://aisweb.decea.mil.br/download/?tabela=test&amp;t=YS00D</tabcode></item>')
        xml = ('<aisweb><cartas emenda="2026-11-26">' +
               ''.join(item.format(t) for t in ("SID", "SID", "VAC")) +
               '<item><tipo>SID</tipo></item></cartas></aisweb>')
        self.assertEqual(len(cartas.index(xml, start)), 1)
        with TemporaryDirectory() as tmp, patch.object(decea, "ROOT", Path(tmp)), \
                patch.object(decea, "credentials", return_value=("key", "pass")), \
                patch.object(cartas.requests, "get", return_value=Mock(content=xml)) as catalog, \
                patch.object(cartas.requests.Session, "get") as get:
            get.return_value = Mock(status_code=200, content=b"<html>erro</html>")
            self.assertEqual(cartas.sync(start, lambda _: None), (1, 1))
            get.return_value = Mock(status_code=200, content=b"%PDF-1.7\n%%EOF")
            self.assertEqual(cartas.sync(start, lambda _: None), (1, 0))
            self.assertEqual(cartas.sync(start, lambda _: None), (1, 0))
            self.assertEqual(get.call_count, 2)
            catalog.assert_called_once()

    def test_ond(self):
        import zipfile
        import ond
        start = date(2026, 11, 26)
        with TemporaryDirectory() as tmp, patch.object(decea, "ROOT", Path(tmp)), patch.object(
                decea, "today", return_value=date(2026, 12, 20)):
            archive = Path(tmp) / "test.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("BL_.xml", "<root><hasMember><Route><identifier>R</identifier>"
                           "</Route></hasMember><hasMember><Airport/></hasMember></root>")
            with patch.object(decea, "download", return_value=archive) as download:
                path = ond.prepare(start, "url")
                self.assertEqual(ond.prepare(start, "url"), path)
                download.assert_called_once()
            self.assertEqual(ond.cached(), (start, path))
            self.assertEqual([n.tag for n in ond.features(path, ["Airport"])], ["Airport"])
            self.assertEqual(next(ond.features(path, ["Route"])).findtext("identifier"), "R")

    def test_cycle(self):
        xml = "<aisweb><pub>" + "".join(
            f'<item><name>Completo</name><amdt>{d}</amdt><file>https://aisweb.decea.mil.br/download/">x</file></item>'
            for d in ("2026-12-24", "2026-11-26")) + "</pub></aisweb>"
        for day, expected in [(23, "2612"), (24, "2613")]:
            start, url = decea.select(xml, date(2026, 12, day))
            self.assertEqual(decea.cycle(start), expected)
            self.assertTrue(url.endswith("/"))
        with self.assertRaises(ValueError):
            decea.select(xml, date(2027, 1, 21))

