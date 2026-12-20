from datetime import date
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import ond
import main
import xplane
import gns430
import procedures
import cifp


class Tests(TestCase):
    def test_force_current_cycle(self):
        from unittest.mock import Mock
        start = date(2026, 11, 26)
        with TemporaryDirectory() as folder:
            for name in main.FORMATS:
                export = Mock(return_value="ok")
                with self.subTest(name=name), patch.dict(main.FORMATS, {name: export}):
                    (Path(folder) / "cycle.json").write_text(main.json.dumps({"cycle": "2612", "name": name}))
                    targets = [(name, folder)]
                    main.update_targets(targets, start, "base.ond")
                    export.assert_not_called()
                    result = main.update_targets(targets, start, "base.ond", force=True)
                    self.assertEqual(result, ("done", "Destinos de exportação atualizados!"))
                    export.assert_called_once_with("base.ond", start, folder)

    @patch("ond.today", return_value=date(2026, 12, 20))
    @patch("procedures.convert", return_value={"Proc/SBGR.txt": "novo", "Proc.log": "teste"})
    @patch("gns430.records", return_value=(["A,SBGR"], ["A,Z82,1"], ["ADA"], ["KETUL"]))
    def test_gns430(self, *_):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = root / "Proc"
            proc.mkdir()
            (proc / "SBGR.txt").write_text("original")
            for name in xplane.GNS_FILES:
                (root / name).write_text("old")
            main.FORMATS[gns430.NAME](root / "cycle.json", date(2026, 11, 26), tmp)
            self.assertEqual(main.local_cycle(tmp, gns430.NAME), "2612")
            self.assertIsNone(main.local_cycle(tmp, "X-Plane 11.50+"))
            self.assertEqual(main.json.loads((root / "cycle.json").read_bytes())["name"], gns430.NAME)
            self.assertTrue((root / "Airports.txt").read_text().startswith("X,2612,26NOV24DEC/26"))
            self.assertEqual((proc / "SBGR.txt").read_text().strip(), "novo")
            self.assertEqual((root / "backup/Proc/SBGR.txt").read_text(), "original")
            xplane.restore(tmp)
            self.assertEqual((proc / "SBGR.txt").read_text(), "original")
            for name in xplane.GNS_FILES:
                self.assertEqual((root / name).read_text(), "old")

    def test_procedure_legs(self):
        row = dict(seq="10", transition="IVTIG", path="CA", turn="N/A", course="201.71 Mag",
                   fix="N/A", role="OTHER", lower_ft="+3000", upper_ft="N/A", speed_kt="N/A",
                   fly_over="N/A", rec_navaid="N/A", distance_nm="N/A")
        legs = [row, dict(row, seq="20", path="DF", fix="PIR", lower_ft="N/A", turn="L"),
                dict(row, seq="30", path="CF", fix="IVTIG", course="356.21 Mag", distance_nm="43.82")]
        coords = {"PIR": ("-21.984561", "-47.344502"), "IVTIG": ("-21.323833", "-47.683667")}
        result = procedures.routes("SID", "SID IVTIG 2B", ["20C"], [legs], coords)
        lines = result["SID,IVTI2B,20C,2"]
        self.assertEqual(lines[0], "CA,0,201.7,2,3000,0,0,0,0,0,0")
        self.assertEqual(lines[1].split(",")[4], "1")
        self.assertTrue(lines[2].startswith("CF,IVTIG,"))
        self.assertEqual(procedures.restrictions(dict(row, upper_ft="B9000", lower_ft="B7000",
                                                     speed_kt="180", speed_description="-")), (4,9000,7000,1,180))
        with self.assertRaises(ValueError):
            procedures.leg(dict(row, path="RF"), coords)
        self.assertFalse(xplane.safe_name("Proc/../../other.txt"))

    def test_user_destinations(self):
        name = next(iter(main.FORMATS))
        with TemporaryDirectory() as tmp, patch.object(main, "CONFIG", Path(tmp)/"user"/"config.json"), \
                patch.object(main, "LEGACY_CONFIG", Path(tmp)/"config.json"):
            main.LEGACY_CONFIG.write_text(main.json.dumps({name: "A"}))
            self.assertEqual(main.load_destinations(), [(name, "A")])
            self.assertTrue(main.CONFIG.exists())
            rows = [(name, "A"), (name, "Simulação")]
            main.save_destinations(rows)
            self.assertEqual(main.load_destinations(), rows)
            main.save_destinations([])
            self.assertEqual(main.load_destinations(), [])

    def test_batch(self):
        name = next(iter(main.FORMATS))
        with TemporaryDirectory() as folder:
            Path(folder, "cycle.json").write_text('{"cycle":"2612"}')
            targets = [(name, folder), (name, ""), (name, "A"), (name, "A"), (name, "B")]
            with patch.dict(main.FORMATS) as formats:
                from unittest.mock import Mock
                export = formats[name] = Mock(side_effect=[OSError("falha"), "ok"])
                status, message = main.update_targets(targets, date(2026, 11, 26), "actual.ond")
                self.assertEqual(status, "error")
                self.assertIn("falha", message)
                self.assertEqual([c.args[-1] for c in export.call_args_list], ["A", "B"])
                self.assertTrue(all(c.args[0] == "actual.ond" for c in export.call_args_list))

    def test_boundary(self):
        polygon = {"features": [{"geometry": {"coordinates": [[[[-60,-20],[-40,-20],[-40,0],[-60,0],[-60,-20]]]]}}]}
        with patch.object(ond, "territory", return_value=main.json.dumps(polygon)):
            inside = xplane.boundary(None)
        self.assertTrue(inside(-15.8, -47.9))
        self.assertFalse(inside(-25.3, -57.6))

    def test_cifp(self):
        row = dict(path="TF", fix="RWY02C", turn="N/A", upper_ft="N/A", lower_ft="@2018",
                   speed_kt="N/A", course="21.70 Mag", distance_nm="5.00", fly_over="Y",
                   vertical_angle="-3.00", rec_navaid="N/A", role="LTP", navigation="RNP APCH")
        context = {}, {}, {"RW02C"}, 7000, set()
        encoded = cifp.encode(row, {"RW02C": None}, True, True)
        missed = cifp.encode(dict(row, path="CA", fix="N/A", lower_ft="+4000", fly_over="N"), {})
        lines = cifp.render("FINAL,R02CZ,02C,R,1", [encoded, missed], context)
        self.assertTrue(lines[0].startswith("APPCH:010,R,R02CZ, ,RW02C,SB,P,G,GY M,"))
        self.assertEqual(len(lines[0].split(",")), 38)
        self.assertIn("0217,0050, ,02018,", lines[0])
        self.assertIn(",-300,", lines[0])
        self.assertEqual(lines[1].split(",")[8], "  M ")
        self.assertEqual(cifp.dms(-47.5, False), "W047300000")
        self.assertFalse(xplane.safe_name("CIFP/../SBYS.dat"))

    @patch("cifp.convert", return_value=({"CIFP/SBYS.dat": "novo\n"}, {}))
    @patch("xplane.today", return_value=date(2026, 12, 20))
    @patch("xplane.records", return_value=({"A": "FIX"}, {"B": "NAV"}, {"C": "AWY"}))
    def test_replace(self, *_):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            original = '{"cycle":"2602","name":"X-Plane"}'
            (root / "cycle.json").write_text(original)
            (root / "earth_nav.dat").write_text("original")
            (root / "user_nav.dat").write_text("manual")
            (root / "CIFP").mkdir()
            procedure = root / "CIFP/SBYS.dat"
            procedure.write_text("anterior")
            xplane.export(None, date(2026, 11, 26), folder)
            backup = root / "backup"
            self.assertEqual(procedure.read_text(), "novo\n")
            self.assertEqual((backup / "CIFP/SBYS.dat").read_text(), "anterior")
            self.assertEqual((backup / "cycle.json").read_text(), original)
            self.assertEqual((backup / "earth_nav.dat").read_text(), "original")
            self.assertEqual((root / "user_nav.dat").read_text(), "manual")
            self.assertEqual(main.local_cycle(folder), "2612")
            for name in ("nav", "fix", "awy"):
                lines = (root / f"earth_{name}.dat").read_text().splitlines()
                self.assertIn("2612", lines[1])
                self.assertEqual(lines[-2:], [name.upper(), "99"])
            xplane.restore(root)
            self.assertEqual(procedure.read_text(), "anterior")
            self.assertEqual((root / "earth_nav.dat").read_text(), "original")
            self.assertEqual(main.local_cycle(root), "2602")
            self.assertEqual((root / "user_nav.dat").read_text(), "manual")
            (root / "earth_nav.dat").write_text("segunda")
            xplane.export(None, date(2026, 11, 26), folder)
            xplane.restore(root)
            self.assertEqual((root / "earth_nav.dat").read_text(), "segunda")
            (backup / "cycle.json").unlink()
            self.assertFalse(xplane.backup_files(root))
            with self.assertRaises(ValueError):
                xplane.restore(root)

    def test_segment(self):
        node = xplane.ET.fromstring("""<segment xmlns:xlink="http://www.w3.org/1999/xlink">
            <level>UPPER</level><routeFormed xlink:href="urn:uuid:r"/>
            <start><EnRouteSegmentPoint><fix xlink:href="urn:uuid:a"/></EnRouteSegmentPoint></start>
            <end><EnRouteSegmentPoint><fix xlink:href="urn:uuid:b"/></EnRouteSegmentPoint></end>
            <lowerLimit uom="FL">245</lowerLimit><upperLimit uom="FL">999</upperLimit>
            <minimumEnrouteAltitude uom="FL">250</minimumEnrouteAltitude>
            <RouteAvailability><status>OPEN</status><direction>BACKWARD</direction></RouteAvailability>
            </segment>""")
        self.assertEqual(xplane.segment(node), ("r", "a", "b", "B 2 250 600"))
        node.find(".//status").text = "CLOSED"
        self.assertIsNone(xplane.segment(node))
