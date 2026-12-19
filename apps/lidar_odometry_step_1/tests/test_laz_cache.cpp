#include <doctest.h>

#include "../lidar_odometry_utils.h"
#include <Core/point_cloud.h>

#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <filesystem>

// The checksum-pinned calibration-room trial-1, lidar0000.laz. A short read can return a non-empty prefix.
namespace
{
    const char* const input = std::getenv("HDMAPPING_TEST_LAZ");
}

TEST_CASE("Core reads the entire calibration-room scan" * doctest::skip(input == nullptr))
{
    PointCloud cloud;
    REQUIRE(cloud.load_pc(input, false));
    CHECK(cloud.points_local.size() == 2'002'656);
}

TEST_CASE("LAZ points round-trip through the Step 1 cache" * doctest::skip(input == nullptr))
{
    REQUIRE(std::filesystem::is_regular_file(input));
    auto points = load_point_cloud(input, false, 0, 10000, {});
    REQUIRE(points.size() == 1'456'559); // after the XY range filter

    // Step 1 assigns a pose before caching. Leave the point index as loaded.
    for (auto& point : points)
        point.index_pose = 7;

    const auto tick = std::chrono::steady_clock::now().time_since_epoch().count();
    const auto cache = std::filesystem::temp_directory_path() / ("step1_" + std::to_string(tick) + ".cache");
    REQUIRE(save_vector_data(cache.string(), points));
    std::vector<Point3Di> restored;
    const bool loaded = load_vector_data(cache.string(), restored);
    std::filesystem::remove(cache);
    REQUIRE(loaded);
    REQUIRE(restored.size() == points.size());
    CHECK(
        std::equal(
            points.begin(),
            points.end(),
            restored.begin(),
            [](const Point3Di& a, const Point3Di& b)
            {
                return a.point == b.point && a.timestamp == b.timestamp && a.intensity == b.intensity && a.lidarid == b.lidarid &&
                    std::equal(std::begin(a.rgb), std::end(a.rgb), std::begin(b.rgb)) && a.index_pose == b.index_pose && b.index_point == 0;
            }));
}

TEST_CASE("LAZ readers detect an incomplete calibration-room scan" * doctest::skip(input == nullptr))
{
    const auto tick = std::chrono::steady_clock::now().time_since_epoch().count();
    const auto scan = std::filesystem::temp_directory_path() / ("truncated_" + std::to_string(tick) + ".laz");
    REQUIRE(std::filesystem::copy_file(input, scan));
    std::filesystem::resize_file(scan, std::filesystem::file_size(scan) / 2);

    PointCloud cloud;
    CHECK_FALSE(cloud.load_pc(scan.string(), false));
    // Step 1 returns the prefix it could decode before the read error.
    const auto points = load_point_cloud(scan.string(), false, 0, 10000, {});
    CHECK_FALSE(points.empty());
    CHECK(points.size() < 1'456'559);

    // Keep only the public LAS header of this recording, without its variable-length records.
    std::filesystem::resize_file(scan, 227);
    PointCloud incomplete;
    CHECK_FALSE(incomplete.load_pc(scan.string(), false));
    REQUIRE(std::filesystem::remove(scan));
    CHECK_FALSE(incomplete.load_pc(scan.string(), false));
}
