#include <doctest.h>

#include <Core/transformations.h>

#include <Eigen/Geometry>

#include <initializer_list>
#include <numbers>

namespace
{
    using std::numbers::pi;
    constexpr double tolerance = 1e-12;
} // namespace

TEST_CASE("Tait-Bryan angles compose as Rx Ry Rz and preserve translation")
{
    const TaitBryanPose pose{ 3, -2, 1, 0.4, -0.3, 0.7 };
    const Eigen::Affine3d expected = Eigen::Translation3d(3, -2, 1) * Eigen::AngleAxisd(0.4, Eigen::Vector3d::UnitX()) *
        Eigen::AngleAxisd(-0.3, Eigen::Vector3d::UnitY()) * Eigen::AngleAxisd(0.7, Eigen::Vector3d::UnitZ());
    CHECK(affine_matrix_from_pose_tait_bryan(pose).isApprox(expected, tolerance));

    const auto recovered = pose_tait_bryan_from_affine_matrix(expected);
    CHECK(recovered.om == doctest::Approx(pose.om).epsilon(tolerance));
    CHECK(recovered.fi == doctest::Approx(pose.fi).epsilon(tolerance));
    CHECK(recovered.ka == doctest::Approx(pose.ka).epsilon(tolerance));
    CHECK(recovered.px == pose.px);
    CHECK(recovered.py == pose.py);
    CHECK(recovered.pz == pose.pz);
}

TEST_CASE("Tait-Bryan angles preserve the rotation at both pitch singularities")
{
    for (double sign : { -1.0, 1.0 })
    {
        CAPTURE(sign);
        // Ry(+/-90 degrees) * Rz(atan2(3, 4)). Set the singular entry exactly, without trigonometric rounding.
        Eigen::Affine3d expected = Eigen::Affine3d::Identity();
        expected.linear() << 0, 0, sign, 0.6, 0.8, 0, -0.8 * sign, 0.6 * sign, 0;
        const auto pose = pose_tait_bryan_from_affine_matrix(expected);
        CHECK(affine_matrix_from_pose_tait_bryan(pose).isApprox(expected, tolerance));
    }
}

TEST_CASE("Tait-Bryan extraction preserves a quarter turn rounded by quaternion composition")
{
    for (double sign : { -1.0, 1.0 })
    {
        CAPTURE(sign);
        // Ry(+/-90 degrees) * Rz(0.7 radians), as rounded by Eigen's quaternion product on arm64.
        Eigen::Affine3d expected = Eigen::Affine3d::Identity();
        expected.linear().row(0) << 2.2204460492503131e-16, -5.5511151231257827e-17, sign * 0.99999999999999989;
        expected.linear().row(1) << 0.64421768723769102, 0.76484218728448838, -sign * 5.5511151231257827e-17;
        expected.linear().row(2) << -sign * 0.76484218728448827, sign * 0.64421768723769102, 2.2204460492503131e-16;
        const auto pose = pose_tait_bryan_from_affine_matrix(expected);
        CHECK(affine_matrix_from_pose_tait_bryan(pose).isApprox(expected, tolerance));
    }
}

TEST_CASE("Rodrigues vectors encode the axis scaled by the angle in radians")
{
    const Eigen::Vector3d axis = Eigen::Vector3d(2, -3, 1).normalized();
    const Eigen::Affine3d expected = Eigen::Translation3d(-4, 2, 5) * Eigen::AngleAxisd(1.2, axis);
    const auto pose = pose_rodrigues_from_affine_matrix(expected);
    CHECK(Eigen::Vector3d(pose.sx, pose.sy, pose.sz).isApprox(1.2 * axis, tolerance));
    CHECK(affine_matrix_from_pose_rodrigues(pose).isApprox(expected, tolerance));
}

TEST_CASE("Rodrigues conversion preserves pure translation and a half turn with opposite axis signs")
{
    Eigen::Affine3d expected(Eigen::Translation3d(-4, 2, 5));
    SUBCASE("pure translation")
    {
        const auto pose = pose_rodrigues_from_affine_matrix(expected);
        CHECK(Eigen::Vector3d(pose.sx, pose.sy, pose.sz).isZero(tolerance));
        CHECK(affine_matrix_from_pose_rodrigues(pose).isApprox(expected, tolerance));
    }
    SUBCASE("half turn around (0, 1, -1)")
    {
        expected.linear() << -1, 0, 0, 0, 0, -1, 0, -1, 0;
        const auto pose = pose_rodrigues_from_affine_matrix(expected);
        CHECK(affine_matrix_from_pose_rodrigues(pose).isApprox(expected, tolerance));
    }
}

TEST_CASE("Quaternion poses use scalar first and preserve rotations including half turns")
{
    const Eigen::Vector3d axis = Eigen::Vector3d(1, -2, 3).normalized();
    for (const auto& rotation : { Eigen::AngleAxisd(1.1, axis),
                                  Eigen::AngleAxisd(pi, Eigen::Vector3d::UnitX()),
                                  Eigen::AngleAxisd(pi, Eigen::Vector3d::UnitY()),
                                  Eigen::AngleAxisd(pi, Eigen::Vector3d::UnitZ()) })
    {
        CAPTURE(rotation.axis().transpose());
        const Eigen::Affine3d expected = Eigen::Translation3d(2, -3, 4) * rotation;
        const auto pose = pose_quaternion_from_affine_matrix(expected);
        const Eigen::Quaterniond q(pose.q0, pose.q1, pose.q2, pose.q3);
        CHECK(q.norm() == doctest::Approx(1.0).epsilon(tolerance));
        CHECK(q.toRotationMatrix().isApprox(expected.linear(), tolerance));
        CHECK(affine_matrix_from_pose_quaternion(pose).isApprox(expected, tolerance));
    }
}

TEST_CASE("Angle conversions preserve signs and normalize multiple turns to (-pi, pi]")
{
    CHECK(deg2rad(-90) == doctest::Approx(-pi / 2));
    CHECK(rad2deg(1.5 * pi) == doctest::Approx(270));
    CHECK(normalize_angle(-pi) == doctest::Approx(pi));
    CHECK(normalize_angle(pi) == doctest::Approx(pi));
    CHECK(normalize_angle(5.5 * pi) == doctest::Approx(-pi / 2));
    CHECK(normalize_angle(-5.5 * pi) == doctest::Approx(pi / 2));
}

TEST_CASE("Pose interpolation follows the short arc across the angle wrap and uses the first pose for equal times")
{
    const Eigen::Affine3d start = Eigen::Translation3d(1, 3, 5) * Eigen::AngleAxisd(2 * pi / 3, Eigen::Vector3d::UnitZ());
    const Eigen::Affine3d end = Eigen::Translation3d(9, -1, 9) * Eigen::AngleAxisd(-2 * pi / 3, Eigen::Vector3d::UnitZ());
    const Eigen::Affine3d quarter = Eigen::Translation3d(3, 2, 6) * Eigen::AngleAxisd(5 * pi / 6, Eigen::Vector3d::UnitZ());
    CHECK(pose_interpolation(11, 10, 14, start, end).isApprox(quarter, tolerance));
    CHECK(pose_interpolation(10, 10, 10, start, end).isApprox(start, tolerance));
}
