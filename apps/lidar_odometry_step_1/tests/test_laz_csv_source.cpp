#include <doctest.h>

#include "laz_csv_source.h"
#include <Core/export_laz.h>

#include <chrono>
#include <filesystem>
#include <fstream>
#include <numeric>
#include <stdexcept>

TEST_CASE("LazCsvSource rejects a truncated LAZ instead of returning the points read so far")
{
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    const auto folder = std::filesystem::temp_directory_path() / ("hdmapping_laz_" + std::to_string(stamp));
    REQUIRE(std::filesystem::create_directory(folder));
    const auto path = folder / "lidar0000.laz";
    std::ofstream(folder / "imu0000.csv") << "1000000000 0 0 0 0 0 1 0\n";
    std::ofstream(folder / "lidar0000.sn") << "0 MID360\n";

    constexpr size_t count = 1000;
    std::vector<double> timestamps(count);
    std::iota(timestamps.begin(), timestamps.end(), 1.0);
    REQUIRE(exportLaz(path.string(), std::vector<Eigen::Vector3d>(count, { 1, 2, 3 }), std::vector<unsigned short>(count), timestamps));

    std::string error;
    const auto source = LazCsvSource::open({ folder }, error);
    REQUIRE(source);
    const PointFilter filter{ true, 0.3, 70.0 };
    REQUIRE(source->loadPoints(0, filter).size() == count);

    std::filesystem::resize_file(path, std::filesystem::file_size(path) / 2);
    CHECK_THROWS_WITH_AS(source->loadPoints(0, filter), doctest::Contains("lidar0000.laz"), std::runtime_error);
    std::filesystem::remove_all(folder);
}

TEST_CASE("LazCsvSource opens legacy recordings and applies the calibration for the recorded serial numbers")
{
    namespace fs = std::filesystem;
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    const auto folder = fs::temp_directory_path() / ("hdmapping recording " + std::to_string(stamp));
    REQUIRE(fs::create_directory(folder));
    for (const auto* id : { "0000", "0001" })
    {
        std::ofstream(folder / (std::string("imu") + id + ".csv"), std::ios::binary) << "1000000000 0 0 0 0 0 1 0\r\n";
        REQUIRE(exportLaz((folder / (std::string("lidar") + id + ".laz")).string(), { { 1, 2, 3 } }, { 42 }, { 1.0 }));
    }

    std::string error;
    const PointFilter filter{ true, 0.3, 70.0 };
    const auto legacy = LazCsvSource::open({ folder }, error);
    REQUIRE(legacy);
    REQUIRE(legacy->chunkCount() == 2);
    CHECK(fs::path(legacy->chunkName(0)).filename() == "lidar0000.laz");
    const auto points = legacy->loadPoints(0, filter);
    REQUIRE(points.size() == 1);
    CHECK(points.front().point.isApprox(Eigen::Vector3d(1, 2, 3)));

    std::ofstream(folder / "lidar0000.sn", std::ios::binary) << "0 MID360_A\r\n1 MID360_B\r\n";
    CHECK_THROWS_WITH_AS(LazCsvSource::open({ folder }, error), doctest::Contains("MID360_B"), std::runtime_error);

    std::ofstream(folder / "calibration.mjc") << R"({
        "imuToUse": "MID360_A", "calibration": {
            "MID360_A": {"data": [1,0,0,4, 0,1,0,0, 0,0,1,0, 0,0,0,1]},
            "MID360_B": {"identity": "true"}
        }
    })";
    const auto calibrated = LazCsvSource::open({ folder }, error);
    REQUIRE(calibrated);
    const auto corrected = calibrated->loadPoints(0, filter);
    REQUIRE(corrected.size() == 1);
    CHECK(corrected.front().point.isApprox(Eigen::Vector3d(5, 2, 3)));
    fs::remove_all(folder);
}
