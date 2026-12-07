#!/usr/bin/python3

import os
import subprocess
import sys

SCRIPT_DIR = os.path.abspath(os.path.dirname(__file__))
PROJECT_DIRECTORY = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))

FILE_LOCATIONS = [
    os.path.join(PROJECT_DIRECTORY, "core"),
    os.path.join(PROJECT_DIRECTORY, "apps"),
    os.path.join(PROJECT_DIRECTORY, "pybind"),
    os.path.join(PROJECT_DIRECTORY, "shared"),
    os.path.join(PROJECT_DIRECTORY, "raylib_widgets"),
    os.path.join(PROJECT_DIRECTORY, "rosbags"),
    os.path.join(PROJECT_DIRECTORY, "recording_sources"),
]

FILE_EXTENSIONS = [".cpp", ".hpp", ".c", ".h"]


def get_files(input_paths: list[str], extensions: list[str]) -> list[str]:
    files = []

    for input_path in input_paths:
        for dirpath, dirnames, filenames in os.walk(input_path):
            for filename in filenames:
                if filename.endswith(tuple(extensions)):
                    files.append(os.path.join(dirpath, filename))
    return files


def format_file(file_path: str) -> int:
    print(f"Formatting: {file_path}")

    command = ["clang-format", "-i", file_path]
    return subprocess.run(command, check=False).returncode


def format_files(file_paths: list[str]) -> None:
    for file_path in file_paths:
        result = format_file(file_path)
        if result:
            sys.exit(result)


def main() -> None:
    format_files(get_files(FILE_LOCATIONS, FILE_EXTENSIONS))


if __name__ == "__main__":
    main()
