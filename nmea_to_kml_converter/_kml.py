import re
from pathlib import Path
from xml.sax.saxutils import escape


def nmea_to_decimal(coord_str, direction):
    """Convert NMEA degrees and minutes to signed decimal degrees."""
    if direction not in ("N", "S", "E", "W"):
        return None
    degrees_len = 2 if direction in ("N", "S") else 3
    if not re.fullmatch(rf"[0-9]{{{degrees_len + 2}}}(?:\.[0-9]+)?", coord_str or ""):
        return None
    minutes = float(coord_str[degrees_len:])
    decimal = int(coord_str[:degrees_len]) + minutes / 60
    limit = 90 if degrees_len == 2 else 180
    if minutes >= 60 or decimal > limit:
        return None
    return decimal if direction in ("N", "E") else -decimal


def convert(sentence, output_name, title):
    folder = Path(input("Enter the path to the input folder with nmea: "))
    placemarks = []
    for path in folder.iterdir():
        if path.suffix.lower() != ".nmea" or not path.is_file():
            continue
        coordinates = []
        with path.open(encoding="utf-8", errors="ignore") as file:
            for line in file:
                _, marker, payload = line.partition(sentence + ",")
                if not marker:
                    continue
                parts = payload.rstrip().split(",")
                if sentence == "$GNGGA":
                    if len(parts) < 6:
                        continue
                    lat, ns, lon, ew = parts[1:5]
                else:
                    if len(parts) < 11 or parts[1] != "A":
                        continue
                    lat, ns, lon, ew = parts[2:6]
                if ns not in ("N", "S") or ew not in ("E", "W"):
                    continue
                latitude = nmea_to_decimal(lat, ns)
                longitude = nmea_to_decimal(lon, ew)
                if latitude is not None and longitude is not None:
                    coordinates.append(f"          {longitude},{latitude},0\n")
        if coordinates:
            placemarks.append(
                f"    <Placemark>\n      <name>{escape(path.name)}</name>\n"
                "      <LineString>\n        <coordinates>\n"
                + "".join(coordinates)
                + "        </coordinates>\n      </LineString>\n    </Placemark>\n"
            )

    output_path = folder / output_name
    with output_path.open("w", encoding="utf-8") as kml:
        kml.write('<?xml version="1.0" encoding="UTF-8"?>\n')
        kml.write('<kml xmlns="http://www.opengis.net/kml/2.2">\n  <Document>\n')
        kml.write(f"    <name>{title}</name>\n")
        kml.writelines(placemarks)
        kml.write("  </Document>\n</kml>\n")
    print(f"Created combined file: {output_path}")
