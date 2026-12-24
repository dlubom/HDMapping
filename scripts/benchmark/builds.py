"""Fresh product builds, effective flags from the CMake File API and tests of the shipped files."""

import os
import re
import shutil
import stat
import zipfile

from fixtures import HERE
from measurements import read, sha, write
from pipeline import APPS, command

ROOT = HERE.parents[1]
TOOLS = ("win", "linux", "deb", "mac")
EXPERIMENTS = {
    "win": {
        "E01": ["avx"],
        "E02": ["avx2"],
        "E08": ["no-ltcg"],
        "E09": ["tune"],
        "E11": ["clang-cl"],
        "E14": ["strict", "fast"],
        "E15": ["parallel", "ninja", "compress"],
    },
    "linux": {
        "E03": ["avx2"],
        "E04": ["fma"],
        "E05": ["O3"],
        "E06": ["lto"],
        "E09": ["tune"],
        "E11": ["clang"],
        "E12": ["lld", "mold"],
        "E13": ["pgo"],
        "E14": ["contract", "fast"],
        "E15": ["parallel", "ninja"],
    },
    "deb": {"E10": ["generic"], "E15": ["parallel", "ninja", "compress"]},
    "mac": {
        "E05": ["O2"],
        "E07": ["thin"],
        "E09": ["m4", "thin+m4"],
        "E13": ["pgo"],
        "E14": ["contract", "fast"],
        "E15": ["parallel", "ninja", "compress"],
    },
}
OS = {"win": "Windows", "linux": "Linux", "mac": "macOS", "deb": "Linux"}


def retry_readonly(remove, path, error):
    """Retry removal of read-only Git pack files in disposable Windows builds."""
    if not isinstance(error, PermissionError) or os.path.islink(path):
        raise error
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    remove(path)


def supported(platform, variant, features, cpu):
    if variant == "parallel" and os.cpu_count() == 2:
        return False
    if variant == "lld-exe" and not shutil.which("ld.lld"):
        return False
    req = set()
    parts = variant.split("+")
    if "m4" in parts and "Apple M4" not in cpu:
        return False
    if "avx" in parts:
        req.add("avx")
    if set(parts) & {"avx2", "fma"}:
        req.update(("avx", "avx2"))
    if "fma" in parts or ("avx2" in parts and platform == "win"):
        req.add("fma")
    if "tune" in parts and platform == "win" and not re.search("AMD|Intel", cpu, re.IGNORECASE):
        return False
    if any(link in parts and not shutil.which("ld." + link) for link in ["lld", "mold"]):
        return False
    return req.issubset(features)


def flags(platform, variant, training=False):
    win = platform == "win"
    parts = variant.split("+")
    cc = []
    ld = []
    if "avx" in parts:
        cc += ["/arch:AVX"]
    if "avx2" in parts:
        cc += ["/arch:AVX2"] if win else ["-mavx2", "-mno-fma"]
    if "fma" in parts:
        cc += ["-mavx2", "-mfma"]
    for k in ("O2", "O3"):
        if k in parts:
            cc += ["-" + k]
    if "tune" in parts:
        cc += [
            ("/favor:AMD64" if "AMD" in os.environ.get("PROCESSOR_IDENTIFIER", "").upper() else "/favor:INTEL64")
            if win
            else "-mtune=native"
        ]
    if "m4" in parts:
        cc += ["-mtune=apple-m4"]
    for k, f in [("lto", "-flto"), ("thin", "-flto=thin")]:
        if k in parts:
            cc += [f]
            ld += [f]
    if "pgo" in parts:
        if platform == "mac":
            f = (
                "-fprofile-instr-generate"
                if training
                else "-fprofile-instr-use=" + str(ROOT / "profiles/default.profdata")
            )
        else:
            f = ("-fprofile-generate=" if training else "-fprofile-use=") + str(ROOT / "profiles")
            if training:
                cc += ["-fprofile-update=atomic"]
        cc += [f]
        ld += [f]
    if variant == "lld-exe":
        ld += ["-fuse-ld=lld"]
    for k in ("lld", "mold"):
        if k in parts:
            ld += ["-fuse-ld=" + k]
    if "fast" in parts:
        cc += ["/fp:fast" if win else "-ffast-math"]
    if "contract" in parts:
        cc += ["-ffp-contract=off"]
    if "strict" in parts or variant == "strict-cxx":
        cc += ["/fp:strict"]
    if "scalar" in parts:
        cc += ["/DEIGEN_DONT_VECTORIZE" if win else "-DEIGEN_DONT_VECTORIZE"]
    return cc, ld


def options(platform, variant, training=False):
    parts = variant.split("+")
    cpu = "AUTO" if platform in ("deb", "mac") and "generic" not in parts else "GENERIC"
    cfg = [
        "-DCMAKE_BUILD_TYPE=Release",
        "-DBUILD_TESTING=ON",
        "-DBUILD_WITH_UTILITY_APPLICATION=ON",
        "-DHD_BENCHMARK=ON",
        "-DHD_CPU_OPTIMIZATION=" + cpu,
        "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
    ]
    if platform == "deb":
        cfg += ["-DBUILD_WITH_BUNDLED_" + k + "=OFF" for k in ("FREEGLUT", "EIGEN", "LIBLASZIP", "ONETBB")]
        cfg += ["-DCPACK_PACKAGE_FILE_NAME=hd_mapping-benchmark-amd64"]
    if platform == "mac":
        cfg += ["-DBUILD_WITH_BUNDLED_ONETBB=OFF", "-DFREEGLUT_COCOA=ON"]
    if "ninja" in parts:
        cfg += ["-G", "Ninja Multi-Config" if platform == "win" else "Ninja"]
        if platform == "win":
            # Ninja otherwise creates an empty RelWithDebInfo folder that deploy prefers.
            cfg += ["-DCMAKE_CONFIGURATION_TYPES=Release"]
    if "clang-cl" in parts:
        cfg += ["-T", "ClangCL"]
    if "clang" in parts:
        cfg += ["-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++"]
    if "no-ltcg" in parts:
        cfg += ["-DHD_BENCH_NO_LTCG=ON"]
    cc, ld = flags(platform, variant, training)
    if variant == "strict-cxx":
        cc = ["$<$<COMPILE_LANGUAGE:CXX>:/fp:strict>"]
    if variant == "lld-exe":
        ld = ["$<$<STREQUAL:$<TARGET_PROPERTY:TYPE>,EXECUTABLE>:-fuse-ld=lld>"]
    return cfg + ["-DHD_BENCH_FLAGS=" + ";".join(cc), "-DHD_BENCH_LINK=" + ";".join(ld)]


def check_flags(command_line, link_line, cc, ld):
    for line, expected in [(command_line, cc), (link_line, ld)]:
        for f in expected:
            if f not in line.replace('"', "").split():
                raise ValueError(f"Option absent from generated commands: {f}")
            if f.startswith("-O") and re.findall(r"-O[0123sgz]|-Ofast", line)[-1] != f:
                raise ValueError("Overridden optimization level")


def inspect(folder, platform, variant, out, training):
    api = folder / ".cmake/api/v1/reply"
    model = read(next(api.glob("codemodel-v2-*.json")))
    config = next(c for c in model["configurations"] if c["name"] == "Release")
    targets = {}
    for target in config["targets"]:
        if target["name"] not in (*APPS, "core_math", "core"):
            continue
        data = read(api / target["jsonFile"])

        def combine(lines):
            return " ".join(x["fragment"] for x in lines)

        cc = [combine(c["compileCommandFragments"]) for c in data["compileGroups"] if c["language"] == "CXX"]
        link = combine(data.get("link", {}).get("commandFragments", []))
        targets[target["name"]] = dict(compile=cc, link=link)
    write(out / "commands.json", targets)
    if not set(APPS).issubset(targets):
        raise ValueError("Missing benchmark targets")
    for name, t in targets.items():
        cc, ld = flags(platform, variant, training)
        if not t["compile"]:
            raise ValueError("No C++ flags recorded")
        for line in t["compile"]:
            check_flags(line, t["link"], cc, ld if name in APPS else [])
            if "no-ltcg" in variant and ("/GL" in line or "/LTCG" in t["link"]):
                raise ValueError("LTCG still enabled")


def prepare(platform, variant, out, training=False):
    folder = ROOT / "build"
    if folder.exists():
        raise ValueError("A clean checkout without build/ is required")
    query = folder / ".cmake/api/v1/query"
    query.mkdir(parents=True)
    (query / "codemodel-v2").touch()
    opts = options(platform, variant, training)
    write(out / "options.json", opts)
    cfg = command(["cmake", "-B", folder, *opts], out / "configure.log", ROOT)
    shutil.copyfile(folder / "CMakeCache.txt", out / "CMakeCache.txt")
    inspect(folder, platform, variant, out, training)
    parallel = (os.cpu_count() or 2) if platform == "mac" else 2
    if "parallel" in variant:
        parallel = 2 if platform == "mac" else (os.cpu_count() or 4)
    cmd = ["cmake", "--build", folder, "--config", "Release", "--parallel", str(parallel), "--verbose"]
    if training:
        cmd += ["--target", *APPS]
    build = command(cmd, out / "build.log", ROOT)
    probe = [x.strip()[:500] for x in (out / "build.log").open(errors="replace") if "HD_EIGEN_" in x]
    if not probe:
        raise ValueError("No Eigen diagnostics in compiler output")
    return dict(configure_s=cfg, build_s=build, workers=parallel, eigen=sorted(set(probe)))


def check_deb(members, variant):
    expected = "data.tar.zst" if "compress" in variant else "data.tar.gz"
    if expected not in members.splitlines():
        raise ValueError(f"Expected DEB payload {expected}")


def package(platform, variant, out, dest):
    folder = ROOT / "build"
    fast = "compress" in variant
    meta = {}
    if platform == "linux":
        return folder / "bin", meta
    if platform in ("win", "deb"):
        args = ["cpack", "-C", "Release"]
        if fast and platform == "deb":
            args += ["-D", "CPACK_DEBIAN_COMPRESSION_TYPE=zstd"]
        meta["cpack_s"] = command(args, out / "cpack.log", folder)
    if platform == "win":
        target = dest / "deploy" / "mandeye"
        env = dict(os.environ, HD_BENCH_ZIP="Fastest" if fast else "")
        meta["deploy_s"] = command(["cmd", "/c", "deploy_mandeye.bat", target], out / "zip.log", ROOT, env)
        (artifact,) = target.parent.glob("*.zip")
        with zipfile.ZipFile(artifact) as z:
            z.extractall(dest / "unpacked")
        binary = dest / "unpacked"
        expected = re.search('set "EXPECTED=([^"]+)', (ROOT / "deploy_mandeye.bat").read_text()).group(1).split()
        meta["missing_optional"] = [f for f in ("proj.db", "egm96_15.gtx") if not (binary / f).is_file()]
        if any(not (binary / f).is_file() for f in expected):
            raise ValueError("Missing file in deployment ZIP")
        meta["package_s"] = meta["deploy_s"] + meta["cpack_s"]
    elif platform == "deb":
        (artifact,) = folder.glob("*.deb")
        command(["ar", "t", artifact], out / "members.log")
        check_deb((out / "members.log").read_text(), variant)
        command(["dpkg-deb", "-x", artifact, dest], out / "extract.log")
        binary = next(dest.rglob("hdmapping-" + APPS[0])).parent
        meta["package_s"] = meta["cpack_s"]
    else:
        meta["bundle_s"] = command(["bash", "macos_bundle_toolkit/create_dir_bundle.sh"], out / "bundle.log", ROOT)
        env = dict(os.environ, HD_BENCH_DMG="ULFO" if fast else "")
        meta["dmg_s"] = command(["bash", "macos_bundle_toolkit/create_dir_bundle_dmg.sh"], out / "dmg.log", ROOT, env)
        artifact = folder / "HDMapping.dmg"
        mount = dest / "mount"
        command(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", mount, artifact], out / "attach.log")
        try:
            shutil.copytree(mount / "HDMapping", dest / "unpacked", symlinks=True)
        finally:
            command(["hdiutil", "detach", mount], out / "detach.log")
        binary = dest / "unpacked/bin"
        meta["package_s"] = meta["bundle_s"] + meta["dmg_s"]
    meta.update(size=artifact.stat().st_size, sha=sha(artifact))
    write(
        out / "contents.json",
        {
            p.relative_to(binary.parent if platform == "mac" else binary).as_posix(): p.stat().st_size
            for p in (binary.parent if platform == "mac" else binary).rglob("*")
            if p.is_file()
        },
    )
    return binary, meta
