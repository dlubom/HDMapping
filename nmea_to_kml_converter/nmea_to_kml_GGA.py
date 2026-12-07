if __package__:
    from ._kml import convert, nmea_to_decimal
else:
    from _kml import convert, nmea_to_decimal


__all__ = ["nmea_to_decimal"]


if __name__ == "__main__":
    convert("$GNGGA", "output_all_gga.kml", "All routes (GGA)")
