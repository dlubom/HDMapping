#!/usr/bin/env python

import csv
import sys
from pathlib import Path

import matplotlib.pyplot as plt


def read_csv_data(fname):
    with open(fname, newline="") as file:
        reader = csv.reader(file)
        next(reader, None)
        return list(zip(*[(float(row[0]), float(row[1])) for row in reader if row]))


def main():
    if len(sys.argv) != 3:
        print(f"Usage:\n{sys.argv[0]} hist.csv func.csv")
        sys.exit(1)
    hist_fname, func_fname = sys.argv[1:]
    func_data = read_csv_data(func_fname)
    hist_data = read_csv_data(hist_fname)
    if not hist_data or not func_data:
        sys.exit("Histogram and function CSV files must each contain at least one sample.")

    hist_name = Path(hist_fname.replace("\\", "/")).stem
    func_name = Path(func_fname.replace("\\", "/")).stem
    centers, counts = hist_data
    spacing = centers[1] - centers[0] if len(centers) > 1 else 1.0
    plt.bar(centers, counts, width=0.75 * spacing, label=hist_name)
    plt.plot(*func_data, "r", label=func_name)
    plt.legend()

    plt.savefig(hist_name + "-" + func_name + ".png")
    plt.show()


if __name__ == "__main__":
    main()
