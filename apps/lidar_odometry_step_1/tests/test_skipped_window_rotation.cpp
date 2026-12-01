#include <doctest.h>

#include "../skipped_window_rotation.h"

#include <cmath>

namespace
{
    Eigen::Affine3d make_pose(double om, double fi, double ka, const Eigen::Vector3d& translation = Eigen::Vector3d::Zero())
    {
        Eigen::Affine3d pose = Eigen::Affine3d::Identity();
        pose.linear() = (Eigen::AngleAxisd(om, Eigen::Vector3d::UnitX()) * Eigen::AngleAxisd(fi, Eigen::Vector3d::UnitY()) *
                         Eigen::AngleAxisd(ka, Eigen::Vector3d::UnitZ()))
                            .toRotationMatrix();
        pose.translation() = translation;
        return pose;
    }

    // AHRS poses of four consecutive windows: first and last node of each
    const Eigen::Affine3d kFirst[] = {
        make_pose(0.0, 0.0, 0.0), make_pose(0.1, 0.0, 0.2), make_pose(0.6, -0.4, 0.9), make_pose(1.5, 0.3, -2.0)
    };
    const Eigen::Affine3d kLast[] = {
        make_pose(0.05, 0.0, 0.1), make_pose(0.3, -0.2, 0.5), make_pose(1.2, 0.1, -1.0), make_pose(1.6, 0.4, -2.2)
    };

    double max_abs_difference(const Eigen::Matrix3d& a, const Eigen::Matrix3d& b)
    {
        return (a - b).cwiseAbs().maxCoeff();
    }
} // namespace

TEST_CASE("adjacent kept windows carry no rotation")
{
    SkippedWindowRotation tracker;
    CHECK(tracker.keep(kFirst[0], kLast[0]).isIdentity(0.0));
    CHECK(tracker.keep(kFirst[1], kLast[1]).isIdentity(0.0));
    CHECK(tracker.keep(kFirst[2], kLast[2]).isIdentity(0.0));
}

TEST_CASE("a window after a skipped one carries the IMU rotation since the last kept node")
{
    SkippedWindowRotation tracker;
    tracker.keep(kFirst[0], kLast[0]);
    tracker.skip();
    const Eigen::Matrix3d carried = tracker.keep(kFirst[2], kLast[2]);
    CHECK(max_abs_difference(carried, kLast[0].linear().transpose() * kFirst[2].linear()) < 1e-12);
}

TEST_CASE("the carried rotation spans every skipped window")
{
    SkippedWindowRotation tracker;
    tracker.keep(kFirst[0], kLast[0]);
    tracker.skip();
    tracker.skip();
    const Eigen::Matrix3d carried = tracker.keep(kFirst[3], kLast[3]);
    CHECK(max_abs_difference(carried, kLast[0].linear().transpose() * kFirst[3].linear()) < 1e-12);
}

TEST_CASE("windows skipped before the first kept one carry nothing")
{
    SkippedWindowRotation tracker;
    tracker.skip();
    tracker.skip();
    CHECK(tracker.keep(kFirst[2], kLast[2]).isIdentity(0.0));
}

TEST_CASE("the window after a carried one is adjacent again")
{
    SkippedWindowRotation tracker;
    tracker.keep(kFirst[0], kLast[0]);
    tracker.skip();
    tracker.keep(kFirst[2], kLast[2]);
    CHECK(tracker.keep(kFirst[3], kLast[3]).isIdentity(0.0));
}

TEST_CASE("the carried rotation is a proper rotation for a slightly non-orthonormal AHRS matrix")
{
    Eigen::Affine3d scaled_last = kLast[0];
    scaled_last.linear() *= 1.0005;
    Eigen::Affine3d scaled_first = kFirst[2];
    scaled_first.linear() *= 0.9995;

    SkippedWindowRotation tracker;
    tracker.keep(kFirst[0], scaled_last);
    tracker.skip();
    const Eigen::Matrix3d carried = tracker.keep(scaled_first, kLast[2]);
    CHECK(max_abs_difference(carried.transpose() * carried, Eigen::Matrix3d::Identity()) < 1e-12);
    CHECK(carried.determinant() == doctest::Approx(1.0));
    CHECK(max_abs_difference(carried, kLast[0].linear().transpose() * kFirst[2].linear()) < 1e-9);
}

TEST_CASE("the node after skipped windows keeps the map's offset to the AHRS frame and its position")
{
    // the map differs from the AHRS frame by a constant rotation, as after any drift correction by the lidar
    const Eigen::Matrix3d map_from_ahrs = make_pose(-0.2, 0.5, 1.1).linear();
    Eigen::Affine3d previous_last_node = Eigen::Affine3d::Identity();
    previous_last_node.linear() = map_from_ahrs * kLast[0].linear();
    previous_last_node.translation() = Eigen::Vector3d(3.0, -1.0, 0.5);

    SkippedWindowRotation tracker;
    tracker.keep(kFirst[0], kLast[0]);
    tracker.skip();
    const Eigen::Affine3d node = node_after_skipped_windows(previous_last_node, tracker.keep(kFirst[2], kLast[2]));

    CHECK(max_abs_difference(node.linear(), map_from_ahrs * kFirst[2].linear()) < 1e-12);
    CHECK((node.translation() - previous_last_node.translation()).norm() == 0.0);
}

TEST_CASE("an identity rotation leaves the node unchanged")
{
    const Eigen::Affine3d previous_last_node = make_pose(0.3, -0.7, 2.1, Eigen::Vector3d(1.0, 2.0, 3.0));
    const Eigen::Affine3d node = node_after_skipped_windows(previous_last_node, Eigen::Matrix3d::Identity());
    CHECK(node.matrix() == previous_last_node.matrix());
}
