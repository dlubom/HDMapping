import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from nmea_to_kml_converter import nmea_to_kml_GGA, nmea_to_kml_GNRMC

ROOT = Path(__file__).resolve().parents[2]
KML = {"k": "http://www.opengis.net/kml/2.2"}


@pytest.mark.parametrize("convert", [nmea_to_kml_GGA.nmea_to_decimal, nmea_to_kml_GNRMC.nmea_to_decimal])
def test_degrees_minutes_and_boundaries(convert):
    assert convert("0123.4", "S") == pytest.approx(-(1 + 23.4 / 60))
    assert convert("00123.4", "E") == pytest.approx(1 + 23.4 / 60)
    assert convert("9000.0", "N") == 90
    assert convert("18000", "W") == -180
    for value, direction in [
        ("", "N"),
        ("invalid", "W"),
        ("0060.0", "S"),
        ("9000.1", "N"),
        ("18000.1", "E"),
        ("4910.0", ""),
        ("4910.0", "E"),
        ("00000", "?"),
    ]:
        assert convert(value, direction) is None


@pytest.mark.parametrize(
    ("script", "output", "title", "sentence", "other"),
    [
        ("GGA", "output_all_gga.kml", "All routes (GGA)", "$GNGGA,120000,{coords},1,05,1", "$GNRMC"),
        ("GNRMC", "output_all_gnmrc.kml", "All routes GNRMC", "$GNRMC,120000,A,{coords},1,0,010101,0,E", "$GNGGA"),
    ],
)
def test_converter_cli_preserves_routes_and_skips_invalid_fixes(tmp_path, script, output, title, sentence, other):
    name = "Pętla & powrót.NMEA"
    valid = sentence.format(coords="4930.0,N,01915.0,E")
    records = [
        f"100 200 {valid}",
        sentence.format(coords="invalid,N,01915.0,E"),
        sentence.format(coords="4930.0,E,01915.0,N"),
        sentence.format(coords="4930.0,N,,E"),
        other + ",1,2",
        valid.split(",")[0] + ",1",
        sentence.format(coords="4900,S,01930,W"),
    ]
    if script == "GNRMC":
        records.append(valid.replace(",A,", ",V,"))
    (tmp_path / name).write_text("\n".join(records), encoding="utf-8")
    (tmp_path / "empty.nmea").write_text("no fix")
    (tmp_path / "unrelated.txt").write_text(valid)
    (tmp_path / "directory.nmea").mkdir()
    (tmp_path / "start.nmea").write_text(sentence.format(coords="0000,N,00000,E"))
    result = subprocess.run(
        [sys.executable, ROOT / "nmea_to_kml_converter" / f"nmea_to_kml_{script}.py"],
        input=f"{tmp_path}\n",
        capture_output=True,
        text=True,
        check=True,
    )
    assert output in result.stdout
    doc = ET.parse(tmp_path / output)
    assert doc.findtext("k:Document/k:name", namespaces=KML) == title
    routes = {
        pm.findtext("k:name", namespaces=KML): (pm.findtext("k:LineString/k:coordinates", namespaces=KML) or "").split()
        for pm in doc.findall(".//k:Placemark", KML)
    }
    assert routes == {name: ["19.25,49.5,0", "-19.5,-49.0,0"], "start.nmea": ["0.0,0.0,0"]}


@pytest.mark.parametrize(("script", "output"), [("GGA", "output_all_gga.kml"), ("GNRMC", "output_all_gnmrc.kml")])
def test_copied_script_runs_on_its_own(tmp_path, script, output):
    entry = shutil.copy(ROOT / "nmea_to_kml_converter" / f"nmea_to_kml_{script}.py", tmp_path)
    subprocess.run(
        [sys.executable, "-I", entry], cwd=tmp_path, input=f"{tmp_path}\n", text=True, capture_output=True, check=True
    )
    assert ET.parse(tmp_path / output).find("k:Document", KML) is not None
