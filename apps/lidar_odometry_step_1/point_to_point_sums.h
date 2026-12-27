#pragma once

#include <Core/structures.h>

#include <Eigen/Dense>

#include <array>
#include <cmath>
#include <cstddef>

// From point_to_point_source_to_target_tait_bryan_wc_jacobian_simplified.h; reordering any sum changes the trajectory.

//! Terms that depend only on the pose.
struct PoseTerms
{
    explicit PoseTerms(const TaitBryanPose& pose)
        : translation(pose.px, pose.py, pose.pz)
        , sin_om(std::sin(pose.om))
        , cos_om(std::cos(pose.om))
        , sin_fi(std::sin(pose.fi))
        , cos_fi(std::cos(pose.fi))
        , sin_ka(std::sin(pose.ka))
        , cos_ka(std::cos(pose.ka))
    {
        const double cos_ka_sin_om = cos_ka * sin_om;
        const double cos_om_sin_ka = cos_om * sin_ka;
        const double sin_ka_sin_om = sin_ka * sin_om;
        const double cos_ka_cos_om = cos_ka * cos_om;
        r10 = sin_fi * cos_ka_sin_om + cos_om_sin_ka;
        r11 = -sin_fi * sin_ka_sin_om + cos_ka_cos_om;
        minus_r20 = sin_fi * cos_ka_cos_om - sin_ka_sin_om;
        r21 = sin_fi * cos_om_sin_ka + cos_ka_sin_om;
    }

    Eigen::Vector3d translation;
    double sin_om, cos_om;
    double sin_fi, cos_fi;
    double sin_ka, cos_ka;
    double r10, r11, minus_r20, r21; //!< entries of the rotation matrix
};

//! Terms that depend only on the pose and the point.
struct PointTerms
{
    PointTerms(const PoseTerms& pose, const Eigen::Vector3d& point)
    {
        const double x = point.x();
        const double y = point.y();
        const double z = point.z();
        const double cos_fi_z = pose.cos_fi * z;
        const double sin_ka_y = pose.sin_ka * y;
        const double cos_ka_x = pose.cos_ka * x;

        rotated_y = -pose.sin_om * cos_fi_z + pose.r10 * x + pose.r11 * y;
        rotated_z = pose.cos_om * cos_fi_z + pose.r21 * y - pose.minus_r20 * x;
        ka_x = pose.cos_fi * (pose.cos_ka * y + pose.sin_ka * x);
        ka_y = -pose.r10 * y + pose.r11 * x;
        ka_z = pose.r21 * x + pose.minus_r20 * y;

        const double rotated_x_a = -pose.cos_fi * sin_ka_y + pose.cos_fi * cos_ka_x + pose.sin_fi * z;
        fi_x_a = pose.sin_fi * sin_ka_y - pose.sin_fi * cos_ka_x + cos_fi_z;
        fi_y_a = pose.sin_om * rotated_x_a;
        fi_z_a = pose.cos_om * rotated_x_a;

        rotated_x = pose.cos_fi * cos_ka_x - pose.cos_fi * sin_ka_y + pose.sin_fi * z;
        fi_x_b = -pose.sin_fi * cos_ka_x + pose.sin_fi * sin_ka_y + cos_fi_z;
        fi_y_b = pose.sin_om * rotated_x;
        fi_z_b = pose.cos_om * rotated_x;
    }

    double rotated_x, rotated_y, rotated_z;
    double ka_x, ka_y, ka_z; //!< derivative by ka (x negated)
    //! Derivative by fi (z negated), summed in the order AtPA (_a) and AtPB (_b) each need.
    double fi_x_a, fi_y_a, fi_z_a;
    double fi_x_b, fi_y_b, fi_z_b;
};

//! Sums of AtPA and AtPB for one pose.
struct PointToPointSums
{
    static constexpr size_t AtPB_offset = 21;

    //! Lower triangle of AtPA, row by row, then AtPB.
    std::array<double, AtPB_offset + 6> values{};

    //! Contribution of one point matched to one target.
    static PointToPointSums of_point(
        const PoseTerms& pose, const PointTerms& point, const Eigen::Vector3d& target, const Eigen::Matrix3d& information)
    {
        const double p11 = information(0, 0), p12 = information(0, 1), p13 = information(0, 2);
        const double p21 = information(1, 0), p22 = information(1, 1), p23 = information(1, 2);
        const double p31 = information(2, 0), p32 = information(2, 1), p33 = information(2, 2);
        const double ry = point.rotated_y, rz = point.rotated_z;
        const double kx = point.ka_x, ky = point.ka_y, kz = point.ka_z;

        // AtPA, numbered as in the original
        const double fx_a = point.fi_x_a, fy_a = point.fi_y_a, fz_a = point.fi_z_a;
        const double x14 = p11 * fx_a;
        const double x21 = -p11 * kx;
        const double x22 = p22 * rz;
        const double x23 = p22 * fy_a;
        const double x24 = p22 * ky;
        const double x25 = -p33 * ry;
        const double x26 = -p33 * fz_a;
        const double x27 = p33 * kz;
        const double x28 = -p32 * ry + x22;
        const double x29 = p23 * rz + x25;
        const double x34 = p21 * fy_a - p31 * fz_a + x14;
        const double x35 = p12 * fx_a - p32 * fz_a + x23;
        const double x36 = p13 * fx_a + p23 * fy_a + x26;
        const double x37 = p21 * ky + p31 * kz + x21;
        const double x38 = -p12 * kx + p32 * kz + x24;
        const double x39 = -p13 * kx + p23 * ky + x27;

        // AtPB
        const double fx_b = point.fi_x_b, fy_b = point.fi_y_b, fz_b = point.fi_z_b;
        const double dx = pose.translation.x() + point.rotated_x - target.x();
        const double dy = pose.translation.y() + ry - target.y();
        const double dz = pose.translation.z() + rz - target.z();
        const double minus_rz = -rz;

        return PointToPointSums{ {
            // row 0
            p11,
            // row 1
            p21,
            p22,
            // row 2
            p31,
            p32,
            p33,
            // row 3
            -p21 * rz + p31 * ry,
            -x28,
            -x29,
            -ry * x29 + x28 * rz,
            // row 4
            x34,
            x35,
            x36,
            ry * x36 - x35 * rz,
            fx_a * x34 + fy_a * x35 - fz_a * x36,
            // row 5
            x37,
            x38,
            x39,
            ry * x39 - x38 * rz,
            fx_a * x37 + fy_a * x38 - fz_a * x39,
            ky * x38 + kz * x39 - kx * x37,
            // AtPB
            p11 * dx + p12 * dy + p13 * dz,
            p21 * dx + p22 * dy + p23 * dz,
            p31 * dx + p32 * dy + p33 * dz,
            dy * (p22 * minus_rz + p32 * ry) + dz * (p23 * minus_rz + p33 * ry) + dx * (p21 * minus_rz + p31 * ry),
            dy * (p12 * fx_b + p22 * fy_b - p32 * fz_b) + dz * (p13 * fx_b + p23 * fy_b - p33 * fz_b) +
                dx * (p11 * fx_b + p21 * fy_b - p31 * fz_b),
            dy * (-p12 * kx + p22 * ky + p32 * kz) + dz * (-p13 * kx + p23 * ky + p33 * kz) + dx * (-p11 * kx + p21 * ky + p31 * kz),
        } };
    }

    void add(const PointToPointSums& other)
    {
        for (size_t i = 0; i < values.size(); ++i)
            values[i] += other.values[i];
    }

    void add_divided(const PointToPointSums& other, double divisor)
    {
        for (size_t i = 0; i < values.size(); ++i)
            values[i] += other.values[i] / divisor;
    }

    void multiply(double factor)
    {
        for (double& value : values)
            value *= factor;
    }
};
