#include "../lidar_odometry_utils.h"

#include <doctest.h>
#include <numbers>

namespace
{
    WorkerData imu_window(double timestamp, double first_yaw, double last_yaw)
    {
        WorkerData window;
        for (double yaw : { first_yaw, last_yaw })
        {
            Eigen::Affine3d pose = Eigen::Affine3d::Identity();
            pose.rotate(Eigen::AngleAxisd(yaw, Eigen::Vector3d::UnitZ()));
            window.intermediate_trajectory.push_back(pose);
            window.intermediate_trajectory_motion_model.push_back(pose);
            window.intermediate_trajectory_timestamps.emplace_back(timestamp, timestamp);
            window.imu_om_fi_ka.emplace_back(0.0, 0.0, yaw);
            timestamp += 0.005;
        }
        return window;
    }
} // namespace

TEST_CASE("Step 1 preserves an IMU turn at a window boundary")
{
    constexpr double turn = std::numbers::pi_v<double> / 180.0;
    const Eigen::Matrix3d previous_rotation = Eigen::AngleAxisd(0.4, Eigen::Vector3d::UnitX()).toRotationMatrix();
    const Eigen::Vector3d previous_translation(3.0, -2.0, 1.0);
    WorkerData previous = imu_window(1.010, 0.0, 0.0);
    for (auto& pose : previous.intermediate_trajectory)
    {
        pose.linear() = previous_rotation;
        pose.translation() = previous_translation;
    }
    WorkerData older = previous;

    double boundary_turn = 0.0;
    SUBCASE("the turn is across windows")
    {
        boundary_turn = turn;
    }
    SUBCASE("the turn is inside a window")
    {
    }

    WorkerData next = imu_window(1.020, boundary_turn, turn);
    LidarOdometryParams params;
    params.use_motion_from_previous_step = true;
    params.use_imu_preintegration = false;
    params.lidar_only_odometry = false;
    LookupStats stats;
    const std::atomic<bool> pause{ false };
    std::atomic<float> progress{ 0.0f };
    int64_t iterations = 0;
    double elapsed = 0.0, distance = 0.0, failure_time = 0.0;
    REQUIRE(process_worker_step_1(
        next, previous, older, params, pause, 2, false, stats, false, iterations, elapsed, distance, 3, progress, failure_time));

    const auto& prediction = next.intermediate_trajectory_prediction;
    REQUIRE(prediction.size() == 2);
    const Eigen::Matrix3d expected_start = previous_rotation * Eigen::AngleAxisd(boundary_turn, Eigen::Vector3d::UnitZ());
    const Eigen::Matrix3d expected_end = previous_rotation * Eigen::AngleAxisd(turn, Eigen::Vector3d::UnitZ());
    CHECK(Eigen::AngleAxisd(expected_start.transpose() * prediction.front().linear()).angle() < 1e-8);
    CHECK(Eigen::AngleAxisd(expected_end.transpose() * prediction.back().linear()).angle() < 1e-8);
    CHECK(prediction.front().translation().isApprox(previous_translation));
    CHECK(prediction.back().translation().isApprox(previous_translation));
}
