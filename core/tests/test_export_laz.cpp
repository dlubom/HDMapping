#include <doctest.h>

#include <Core/export_laz.h>

#include <array>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

TEST_CASE("exportLaz applies the offset once and preserves point attributes on reload")
{
    const std::vector<Eigen::Vector3d> points = { { 1.25, -2.5, 0.75 }, { -3.5, 4, -1.25 } };
    const std::vector<unsigned short> intensities = { 7, 65535 };
    const std::vector<double> seconds = { 0.125, 2.5 };
    std::vector<std::array<uint8_t, 3>> colors;
    SUBCASE("complete RGB")
    {
        colors = { { 1, 128, 255 }, { 0, 0, 0 } };
    }
    SUBCASE("incomplete RGB is omitted for the whole scan")
    {
        colors = { { 1, 128, 255 } };
    }

    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    const auto folder = std::filesystem::temp_directory_path() / ("hdmapping_export_" + std::to_string(stamp));
    REQUIRE(std::filesystem::create_directory(folder));
    const auto path = folder / "scan.laz";
    REQUIRE(exportLaz(path.string(), points, intensities, seconds, 500000, 600000, 100, nullptr, &colors));
    PointCloud loaded;
    REQUIRE(loaded.load_pc(path.string(), false));
    CHECK(std::filesystem::remove(path));
    CHECK(std::filesystem::remove(folder));

    REQUIRE(loaded.points_local.size() == 2);
    CHECK((loaded.points_local[0] - Eigen::Vector3d(500001.25, 599997.5, 100.75)).norm() < 1e-6);
    CHECK((loaded.points_local[1] - Eigen::Vector3d(499996.5, 600004, 98.75)).norm() < 1e-6);
    CHECK(loaded.intensities == intensities);
    const std::vector<double> nanoseconds = { 125000000, 2500000000.0 };
    CHECK(loaded.timestamps == nanoseconds);
    if (colors.size() == 2)
    {
        CHECK_FALSE(loaded.las_without_rgb);
        CHECK(loaded.colors == colors);
    }
    else
    {
        CHECK(loaded.las_without_rgb);
        CHECK(loaded.colors.empty());
    }
}
