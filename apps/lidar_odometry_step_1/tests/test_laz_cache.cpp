#include <doctest.h>

#include "../lidar_odometry_utils.h"

#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <filesystem>

TEST_CASE("LAZ points round-trip through the Step 1 cache" * doctest::skip(std::getenv("HDMAPPING_TEST_LAZ") == nullptr))
{
    const auto* input = std::getenv("HDMAPPING_TEST_LAZ");
    REQUIRE(input != nullptr);
    REQUIRE(std::filesystem::is_regular_file(input));
    auto points = load_point_cloud(input, false, 0, 10000, {});
    REQUIRE_FALSE(points.empty());

    // Step 1 assigns a pose before caching. Leave the point index as loaded.
    for (auto& point : points)
        point.index_pose = 0;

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
                return a.point == b.point && a.timestamp == b.timestamp && b.index_pose == 0 && b.index_point == 0;
            }));
}
