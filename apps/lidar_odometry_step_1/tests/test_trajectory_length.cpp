#include <doctest.h>

#include "../lidar_odometry_utils.h"

namespace
{
    // A window of two nodes: the first at the given place, the second 100 m above it.
    WorkerData window_at(double x, double y, double z)
    {
        Eigen::Affine3d first = Eigen::Affine3d::Identity(), second = Eigen::Affine3d::Identity();
        first.translation() = Eigen::Vector3d(x, y, z);
        second.translation() = Eigen::Vector3d(x, y, z + 100.0);
        WorkerData wd;
        wd.intermediate_trajectory = { first, second };
        return wd;
    }
} // namespace

TEST_CASE("trajectory_length: distances between the first nodes of consecutive windows")
{
    CHECK(trajectory_length({ window_at(0.0, 0.0, 0.0), window_at(3.0, 4.0, 0.0), window_at(3.0, 4.0, 12.0) }) == doctest::Approx(17.0));
    // there and back counts twice
    CHECK(trajectory_length({ window_at(1.0, 0.0, 0.0), window_at(3.0, 0.0, 0.0), window_at(1.0, 0.0, 0.0) }) == doctest::Approx(4.0));
}

TEST_CASE("trajectory_length: fewer than two windows have no length")
{
    CHECK(trajectory_length({}) == 0.0);
    CHECK(trajectory_length({ window_at(5.0, 6.0, 7.0) }) == 0.0);
}

TEST_CASE("trajectory_length: a window without nodes is skipped")
{
    CHECK(trajectory_length({ window_at(0.0, 0.0, 0.0), WorkerData{}, window_at(0.0, 6.0, 8.0) }) == doctest::Approx(10.0));
    CHECK(trajectory_length({ WorkerData{}, window_at(0.0, 0.0, 0.0), window_at(0.0, 0.0, 2.0), WorkerData{} }) == doctest::Approx(2.0));
    CHECK(trajectory_length({ WorkerData{}, WorkerData{} }) == 0.0);
}
