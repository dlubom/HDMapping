#include <doctest.h>

#include "../imu_gravity_constraint.h"

#include <Core/transformations.h>

#include <cmath>
#include <limits>

namespace
{
    TaitBryanPose make_pose(double om, double fi, double ka)
    {
        TaitBryanPose pose;
        pose.om = om;
        pose.fi = fi;
        pose.ka = ka;
        return pose;
    }

    const double kDeg = M_PI / 180.0;
    const Eigen::Vector3d kMapZ = Eigen::Vector3d::UnitZ();

    // identity, two general poses, one close to the fi = 90 deg singularity
    const TaitBryanPose kPoses[] = {
        make_pose(0.0, 0.0, 0.0), make_pose(0.3, -0.7, 2.1), make_pose(-2.5, 1.2, -0.4), make_pose(0.2, 89.9 * kDeg, 1.0)
    };

    double angle_between(const Eigen::Vector3d& a, const Eigen::Vector3d& b)
    {
        return std::atan2(a.cross(b).norm(), a.dot(b));
    }

    // d map_axis_in_node_frame / d (om, fi, ka) by central differences
    Eigen::Matrix3d numeric_jacobian(const TaitBryanPose& pose, const Eigen::Vector3d& axis_in_map)
    {
        const double h = 1e-6;
        Eigen::Matrix3d jacobian;
        double TaitBryanPose::* const angles[] = { &TaitBryanPose::om, &TaitBryanPose::fi, &TaitBryanPose::ka };
        for (int col = 0; col < 3; col++)
        {
            TaitBryanPose plus = pose;
            TaitBryanPose minus = pose;
            plus.*angles[col] += h;
            minus.*angles[col] -= h;
            jacobian.col(col) = (map_axis_in_node_frame(plus, axis_in_map) - map_axis_in_node_frame(minus, axis_in_map)) / (2.0 * h);
        }
        return jacobian;
    }

    // the pose seen from a map frame turned by `rotation` (a rotation of the world, not of the node)
    TaitBryanPose in_rotated_map(const Eigen::AngleAxisd& rotation, const TaitBryanPose& pose)
    {
        return pose_tait_bryan_from_affine_matrix(Eigen::Affine3d(rotation) * affine_matrix_from_pose_tait_bryan(pose));
    }
} // namespace

TEST_CASE("map_axis_in_node_frame is the pose rotation transposed times the axis")
{
    const Eigen::Vector3d axes[] = { kMapZ, Eigen::Vector3d(0.3, -0.5, 0.8).normalized() };
    for (const TaitBryanPose& pose : kPoses)
    {
        for (const Eigen::Vector3d& axis : axes)
        {
            const Eigen::Vector3d expected = affine_matrix_from_pose_tait_bryan(pose).linear().transpose() * axis;
            CHECK((map_axis_in_node_frame(pose, axis) - expected).norm() < 1e-12);
        }
    }
}

TEST_CASE("a measurement that agrees with the pose asks for no correction")
{
    for (const TaitBryanPose& pose : kPoses)
    {
        Eigen::Matrix3d AtPA = Eigen::Matrix3d::Zero();
        Eigen::Vector3d AtPB = Eigen::Vector3d::Zero();
        CHECK(add_imu_gravity_observation(pose, kMapZ, map_axis_in_node_frame(pose, kMapZ), 1.0, AtPA, AtPB));
        CHECK(AtPB.norm() < 1e-12);
    }
}

TEST_CASE("the observation does not depend on the heading of the map frame")
{
    for (const TaitBryanPose& pose : kPoses)
    {
        const TaitBryanPose turned = in_rotated_map(Eigen::AngleAxisd(0.8, Eigen::Vector3d::UnitZ()), pose);
        Eigen::Matrix3d AtPA = Eigen::Matrix3d::Zero();
        Eigen::Vector3d AtPB = Eigen::Vector3d::Zero();
        CHECK(add_imu_gravity_observation(turned, kMapZ, map_axis_in_node_frame(pose, kMapZ), 1.0, AtPA, AtPB));
        CHECK(AtPB.norm() < 1e-9);
    }
}

TEST_CASE("a map started away from gravity is observed along its own gravity axis")
{
    // the start pose was turned 5 deg about x (gizmo, align to reference): gravity is no longer the map's z axis
    const Eigen::AngleAxisd start_edit(5.0 * kDeg, Eigen::Vector3d::UnitX());
    const Eigen::Vector3d gravity_axis_in_map = start_edit * kMapZ;

    for (const TaitBryanPose& pose : kPoses)
    {
        const TaitBryanPose in_edited_map = in_rotated_map(start_edit, pose);
        const Eigen::Vector3d measured = map_axis_in_node_frame(pose, kMapZ);

        Eigen::Matrix3d AtPA = Eigen::Matrix3d::Zero();
        Eigen::Vector3d AtPB = Eigen::Vector3d::Zero();
        CHECK(add_imu_gravity_observation(in_edited_map, gravity_axis_in_map, measured, 1.0, AtPA, AtPB));
        CHECK(AtPB.norm() < 1e-9);
    }
}

TEST_CASE("the normal equations match a finite-difference Jacobian")
{
    const double weight = 7.0;
    const Eigen::Vector3d axes[] = { kMapZ, Eigen::Vector3d(0.3, -0.5, 0.8).normalized() };
    for (const TaitBryanPose& pose : kPoses)
    {
        for (const Eigen::Vector3d& axis : axes)
        {
            const Eigen::Vector3d measured = map_axis_in_node_frame(make_pose(pose.om + 0.2, pose.fi - 0.1, pose.ka + 0.3), axis);
            const Eigen::Matrix3d jacobian = numeric_jacobian(pose, axis);
            const Eigen::Vector3d residual = measured - map_axis_in_node_frame(pose, axis);

            Eigen::Matrix3d AtPA = Eigen::Matrix3d::Zero();
            Eigen::Vector3d AtPB = Eigen::Vector3d::Zero();
            CHECK(add_imu_gravity_observation(pose, axis, measured, weight, AtPA, AtPB));
            CHECK((AtPA - weight * jacobian.transpose() * jacobian).norm() < 1e-6);
            CHECK((AtPB - weight * jacobian.transpose() * residual).norm() < 1e-6);
        }
    }
}

TEST_CASE("Gauss-Newton steps turn a tilted pose onto the measured gravity axis")
{
    const TaitBryanPose target = make_pose(0.3, -0.7, 2.1);
    const Eigen::Vector3d measured = map_axis_in_node_frame(target, kMapZ);
    const TaitBryanPose starts[] = { make_pose(0.3 + 10.0 * kDeg, -0.7, 2.1), make_pose(0.3 + 40.0 * kDeg, -0.7 + 45.0 * kDeg, 2.1) };
    const double min_start_angle[] = { 5.0 * kDeg, 45.0 * kDeg };

    for (int s = 0; s < 2; s++)
    {
        TaitBryanPose pose = starts[s];
        REQUIRE(angle_between(map_axis_in_node_frame(pose, kMapZ), measured) > min_start_angle[s]);
        for (int iter = 0; iter < 20; iter++)
        {
            Eigen::Matrix3d AtPA = Eigen::Matrix3d::Zero();
            Eigen::Vector3d AtPB = Eigen::Vector3d::Zero();
            REQUIRE(add_imu_gravity_observation(pose, kMapZ, measured, 1.0, AtPA, AtPB));
            const Eigen::Vector3d step = AtPA.completeOrthogonalDecomposition().solve(AtPB);
            pose.om += step.x();
            pose.fi += step.y();
            pose.ka += step.z();
        }
        CHECK(angle_between(map_axis_in_node_frame(pose, kMapZ), measured) < 1e-6);
    }
}

TEST_CASE("an axis that points down (NED) is handled like one that points up")
{
    const TaitBryanPose pose = make_pose(0.3, -0.7, 2.1);
    const TaitBryanPose upside_down_map = in_rotated_map(Eigen::AngleAxisd(M_PI, Eigen::Vector3d::UnitX()), pose);
    Eigen::Matrix3d AtPA = Eigen::Matrix3d::Zero();
    Eigen::Vector3d AtPB = Eigen::Vector3d::Zero();
    CHECK(add_imu_gravity_observation(upside_down_map, kMapZ, -map_axis_in_node_frame(pose, kMapZ), 1.0, AtPA, AtPB));
    CHECK(AtPB.norm() < 1e-9);
}

TEST_CASE("unusable input adds nothing and says so")
{
    const TaitBryanPose pose = make_pose(0.3, -0.7, 2.1);
    const Eigen::Vector3d measured = map_axis_in_node_frame(make_pose(0.5, -0.6, 2.0), kMapZ);
    const double nan = std::numeric_limits<double>::quiet_NaN();

    Eigen::Matrix3d AtPA = Eigen::Matrix3d::Identity();
    Eigen::Vector3d AtPB = Eigen::Vector3d::Ones();
    CHECK_FALSE(add_imu_gravity_observation(pose, kMapZ, measured, 0.0, AtPA, AtPB));
    CHECK_FALSE(add_imu_gravity_observation(pose, kMapZ, measured, -1.0, AtPA, AtPB));
    CHECK_FALSE(add_imu_gravity_observation(pose, kMapZ, Eigen::Vector3d::Zero(), 1.0, AtPA, AtPB));
    CHECK_FALSE(add_imu_gravity_observation(pose, kMapZ, Eigen::Vector3d(nan, 0.0, 1.0), 1.0, AtPA, AtPB));
    CHECK_FALSE(add_imu_gravity_observation(pose, Eigen::Vector3d::Zero(), measured, 1.0, AtPA, AtPB));
    CHECK_FALSE(add_imu_gravity_observation(pose, Eigen::Vector3d(0.0, nan, 1.0), measured, 1.0, AtPA, AtPB));
    CHECK(AtPA == Eigen::Matrix3d::Identity());
    CHECK(AtPB == Eigen::Vector3d::Ones());
}

TEST_CASE("the contribution stays finite at the fi = +-90 deg singularity")
{
    const Eigen::Vector3d measured = Eigen::Vector3d(0.2, -0.5, 0.84).normalized();
    for (const double fi : { M_PI / 2.0, -M_PI / 2.0 })
    {
        Eigen::Matrix3d AtPA = Eigen::Matrix3d::Zero();
        Eigen::Vector3d AtPB = Eigen::Vector3d::Zero();
        CHECK(add_imu_gravity_observation(make_pose(0.4, fi, -1.1), kMapZ, measured, 1.0, AtPA, AtPB));
        CHECK(AtPA.allFinite());
        CHECK(AtPB.allFinite());
    }
}

TEST_CASE("contributions accumulate and scale with the weight")
{
    const TaitBryanPose pose = make_pose(0.3, -0.7, 2.1);
    const Eigen::Vector3d measured = map_axis_in_node_frame(make_pose(0.5, -0.6, 2.0), kMapZ);

    Eigen::Matrix3d once = Eigen::Matrix3d::Zero();
    Eigen::Vector3d once_b = Eigen::Vector3d::Zero();
    REQUIRE(add_imu_gravity_observation(pose, kMapZ, measured, 6.0, once, once_b));
    REQUIRE(once_b.norm() > 1e-3);

    Eigen::Matrix3d twice = Eigen::Matrix3d::Zero();
    Eigen::Vector3d twice_b = Eigen::Vector3d::Zero();
    REQUIRE(add_imu_gravity_observation(pose, kMapZ, measured, 3.0, twice, twice_b));
    REQUIRE(add_imu_gravity_observation(pose, kMapZ, measured, 3.0, twice, twice_b));

    CHECK((once - twice).norm() < 1e-12);
    CHECK((once_b - twice_b).norm() < 1e-12);
}
