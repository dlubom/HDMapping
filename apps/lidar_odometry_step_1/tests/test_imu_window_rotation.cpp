#include "../lidar_odometry.h"
#include "scratch_folder.h"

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
    next.imu_rotation_from_previous = Eigen::AngleAxisd(boundary_turn, Eigen::Vector3d::UnitZ()).toRotationMatrix();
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

namespace
{
    constexpr double degree = std::numbers::pi_v<double> / 180.0;

    void check_last_boundary(
        Trajectory& trajectory,
        const std::vector<int>& point_counts,
        size_t retained_windows,
        const Eigen::AngleAxisd& expected,
        double tolerance_deg)
    {
        LidarOdometryParams params{};
        params.in_out_params_indoor = { .resolution_X = 1, .resolution_Y = 1, .resolution_Z = 1 };
        params.in_out_params_outdoor = params.in_out_params_indoor;
        params.threshold_nr_poses = 2;
        params.decimation = 0.0;
        params.nr_iter = 0; // inspect the seed before any LiDAR correction
        params.use_imu_preintegration = false;
        ScratchFolder cache;
        params.working_directory_cache = cache.path.string();
        std::vector<std::vector<Point3Di>> cloud(1);
        REQUIRE(trajectory.size() == 2 * point_counts.size());
        auto sample = trajectory.begin();
        for (const int count : point_counts)
        {
            const double first = (sample++)->first;
            const double last = (sample++)->first;
            Point3Di p{};
            p.point = Eigen::Vector3d::UnitX();
            p.timestamp = (first + last) / 2;
            cloud.front().insert(cloud.front().end(), count, p);
        }
        std::atomic<bool> pause{ false }, parked{ false };
        std::atomic<float> progress{ 0.0f };
        double failure_time = 0.0;
        std::vector<WorkerData> windows;
        REQUIRE(compute_step_1(cloud, params, trajectory, windows, pause));
        REQUIRE(windows.size() == retained_windows);
        params.m_g = Eigen::Translation3d(3, -2, 1) * Eigen::AngleAxisd(0.4, Eigen::Vector3d::UnitX());
        REQUIRE(compute_step_2(windows, params, failure_time, progress, pause, false, parked));

        const auto& end = windows[retained_windows - 2].intermediate_trajectory.back();
        const auto& start = windows.back().intermediate_trajectory.front();
        const Eigen::Matrix3d increment = end.linear().inverse() * start.linear();
        const Eigen::AngleAxisd error(increment * expected.inverse());
        CHECK(error.angle() / degree < tolerance_deg);
        CHECK((increment.transpose() * increment).isIdentity(1e-12));
        CHECK(start.translation().isApprox(end.translation()));
    }

    void check_fusion_boundary(int first_pitch, int boundary)
    {
        constexpr double dt = 0.005;
        const auto timestamp = [](int sample)
        {
            return (1000 + sample) * dt;
        };
        // Five stationary seconds for Fusion startup, then one degree about body Y per sample.
        Imu samples;
        for (int i = -999; i <= first_pitch + 2 * boundary + 1; ++i)
        {
            const double pitch = std::max(i, 0) * degree;
            const Eigen::Vector3f gyro(0, i > 0 ? 200 * degree : 0, 0);
            const Eigen::Vector3f gravity(-std::sin(pitch), 0, std::cos(pitch));
            samples.emplace_back(std::make_pair(timestamp(i), timestamp(i)), gyro, gravity);
        }
        LidarOdometryParams params{};
        Trajectory trajectory;
        calculate_trajectory(trajectory, samples, params, false);
        trajectory.erase(trajectory.begin(), trajectory.lower_bound(timestamp(first_pitch)));

        check_last_boundary(
            trajectory,
            std::vector<int>(boundary + 1, 1001),
            boundary + 1,
            Eigen::AngleAxisd(degree, Eigen::Vector3d::UnitY()),
            0.01); // allow Fusion gravity feedback
    }

    Trajectory yaw_trajectory(std::initializer_list<double> yaw_degrees)
    {
        Trajectory trajectory;
        for (const double yaw : yaw_degrees)
        {
            const double time = 1.0 + 0.005 * trajectory.size();
            const Eigen::Quaterniond orientation(Eigen::AngleAxisd(yaw * degree, Eigen::Vector3d::UnitZ()));
            trajectory.emplace(
                time, std::make_tuple(orientation, time, RawIMUData{ time, Eigen::Vector3d::Zero(), Eigen::Vector3d::Zero() }));
        }
        return trajectory;
    }
} // namespace

TEST_CASE("Step 1 propagates the first boundary from a nonzero Fusion orientation")
{
    check_fusion_boundary(28, 1); // [28, 29] -> [30, 31] degrees
}

TEST_CASE("Step 1 predicts the Fusion turn from 89 to 90 degrees of pitch")
{
    check_fusion_boundary(86, 2); // [86, 87], [88, 89] -> [90, 91] degrees
}

TEST_CASE("Step 1 preserves the turn inside a discarded window")
{
    auto trajectory = yaw_trajectory({ 12, 12, 12, 47, 47, 47 });
    check_last_boundary(trajectory, { 1001, 999, 1001 }, 2, Eigen::AngleAxisd(35 * degree, Eigen::Vector3d::UnitZ()), 1e-8);
}

TEST_CASE("Step 1 predicts a positive two-degree yaw increment from +179 to -179 degrees")
{
    auto trajectory = yaw_trajectory({ 179, 179, 179, 179, -179, -179 });
    check_last_boundary(trajectory, { 1001, 1001, 1001 }, 3, Eigen::AngleAxisd(2 * degree, Eigen::Vector3d::UnitZ()), 1e-8);
}
