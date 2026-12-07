import os
import re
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


def main():
    input_folder = input("Enter the path to the input folder with nmea: ")

    output_kml_path = os.path.join(input_folder, "output_all_gga.kml")

    placemarks = []

    for filename in os.listdir(input_folder):
        if filename.lower().endswith(".nmea"):
            input_path = os.path.join(input_folder, filename)
            if not os.path.isfile(input_path):
                continue
            gnga_points = []

            with open(input_path, "r", encoding="utf-8", errors="ignore") as file:
                for line in file:
                    if "$GNGGA," in line:
                        parts = line.strip().split(",")
                        if len(parts) < 7 or not parts[2] or not parts[4]:
                            continue
                        if parts[3] not in ("N", "S") or parts[5] not in ("E", "W"):
                            continue
                        lat = nmea_to_decimal(parts[2], parts[3])
                        lon = nmea_to_decimal(parts[4], parts[5])
                        if lat is not None and lon is not None:
                            gnga_points.append((lon, lat))

            if gnga_points:
                placemark = f"""    <Placemark>
      <name>{escape(filename)}</name>
      <LineString>
        <coordinates>
"""
                for lon, lat in gnga_points:
                    placemark += f"          {lon},{lat},0\n"
                placemark += """        </coordinates>
      </LineString>
    </Placemark>
"""
                placemarks.append(placemark)

    with open(output_kml_path, "w", encoding="utf-8") as kml:
        kml.write("""<?xml version="1.0" encoding="UTF-8"?>\n""")
        kml.write("""<kml xmlns="http://www.opengis.net/kml/2.2">\n""")
        kml.write("""  <Document>\n""")
        kml.write("""    <name>All routes (GGA)</name>\n""")
        for placemark in placemarks:
            kml.write(placemark)
        kml.write("""  </Document>\n</kml>\n""")

    print(f"Created combined file: {output_kml_path}")


if __name__ == "__main__":
    main()
