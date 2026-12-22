#include <doctest.h>

#include <Core/point_cloud.h>

#include <algorithm>
#include <utility>
#include <vector>

TEST_CASE("PointCloud::nns finds the closest point of the same type in the common frame")
{
    PointCloud target;
    target.num_threads = 1;
    target.m_pose.translation() = Eigen::Vector3d(10, 0, 0);
    target.points_local = { { 0, 0, 0 }, { 0.125, 0, 0 }, { 0.25, 0, 0 }, { 3, 0, 0 } };
    target.points_type = { 0, 1, 0, 0 };
    REQUIRE(target.build_rgd());

    PointCloud source;
    source.num_threads = 2;
    source.m_pose.translation() = Eigen::Vector3d(9, 0, 0);
    // In the target frame the first point is at x = 0.15625. Its closest neighbour has the wrong type.
    // The second point is exactly at the search radius from its match, the third is out of range.
    source.points_local = { { 1.15625, 0, 0 }, { 0.9375, 0, 0 }, { 1.75, 0, 0 } };
    source.points_type = { 0, 1, 0 };
    auto matches = source.nns(target, 0.1875);
    std::sort(matches.begin(), matches.end());
    const std::vector<std::pair<int, int>> expected = { { 0, 2 }, { 1, 1 } };
    CHECK(matches == expected);
}

TEST_CASE("PointCloud::nns finds every distinct point when a cloud is matched against itself")
{
    PointCloud cloud;
    cloud.num_threads = 2;
    SUBCASE("one point")
    {
        cloud.points_local = { { 0, 0, 0 } };
    }
    SUBCASE("one occupied cell")
    {
        cloud.points_local = { { 0, 0, 0 }, { 0.25, 0, 0 } };
    }
    SUBCASE("a single point in the first cell")
    {
        cloud.points_local = { { 4, 0, 0 }, { 0, 0, 0 }, { 4.25, 0, 0 } };
    }
    SUBCASE("a single point in the last cell")
    {
        cloud.points_local = { { 0, 0, 0 }, { 0.25, 0, 0 }, { 4, 0, 0 } };
    }
    cloud.points_type.assign(cloud.points_local.size(), 0);
    REQUIRE(cloud.build_rgd());
    auto matches = cloud.nns(cloud, 0.01);
    std::sort(matches.begin(), matches.end());
    REQUIRE(matches.size() == cloud.points_local.size());
    for (int i = 0; i < static_cast<int>(matches.size()); ++i)
        CHECK(matches[i] == std::make_pair(i, i));
}
