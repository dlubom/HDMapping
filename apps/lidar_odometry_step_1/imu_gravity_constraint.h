#pragma once

#include <Core/structures.h>

#include <Eigen/Eigen>

//! Direction of a map-frame axis seen from a trajectory node: R^T * axis_in_map, R = Rx(om) * Ry(fi) * Rz(ka).
inline Eigen::Vector3d map_axis_in_node_frame(const TaitBryanPose& pose, const Eigen::Vector3d& axis_in_map)
{
    return Eigen::AngleAxisd(-pose.ka, Eigen::Vector3d::UnitZ()) *
        (Eigen::AngleAxisd(-pose.fi, Eigen::Vector3d::UnitY()) * (Eigen::AngleAxisd(-pose.om, Eigen::Vector3d::UnitX()) * axis_in_map));
}

//! Adds one node's gravity observation to the rotation block (om, fi, ka) of its normal equations.
//! The residual is imu_gravity_axis - map_axis_in_node_frame(pose, gravity_axis_in_map); solving AtPA * x = AtPB
//! gives the Gauss-Newton step.
//! @param gravity_axis_in_map - the z axis of the IMU's world frame in map coordinates, unit length
//! @param imu_gravity_axis - the same axis seen from the node, as the IMU measured it, unit length
//! @param weight - 1 / sigma^2, sigma in radians
//! @return false, leaving AtPA and AtPB untouched, when the weight is not positive or an axis is not usable
inline bool add_imu_gravity_observation(
    const TaitBryanPose& pose,
    const Eigen::Vector3d& gravity_axis_in_map,
    const Eigen::Vector3d& imu_gravity_axis,
    double weight,
    Eigen::Matrix3d& AtPA,
    Eigen::Vector3d& AtPB)
{
    const auto usable = [](const Eigen::Vector3d& axis)
    {
        return axis.allFinite() && axis.norm() > 0.5;
    };
    if (!(weight > 0.0) || !usable(gravity_axis_in_map) || !usable(imu_gravity_axis))
        return false;

    // predicted = Rz^T * Ry^T * Rx^T * axis; d(R(angle)^T * v) / d angle = (R^T * v) x rotation axis
    const Eigen::AngleAxisd rx_t(-pose.om, Eigen::Vector3d::UnitX());
    const Eigen::AngleAxisd ry_t(-pose.fi, Eigen::Vector3d::UnitY());
    const Eigen::AngleAxisd rz_t(-pose.ka, Eigen::Vector3d::UnitZ());
    const Eigen::Vector3d after_x = rx_t * gravity_axis_in_map;
    const Eigen::Vector3d after_y = ry_t * after_x;
    const Eigen::Vector3d predicted = rz_t * after_y;

    Eigen::Matrix3d jacobian; // columns: d predicted / d om, d fi, d ka
    jacobian.col(0) = rz_t * (ry_t * after_x.cross(Eigen::Vector3d::UnitX()));
    jacobian.col(1) = rz_t * after_y.cross(Eigen::Vector3d::UnitY());
    jacobian.col(2) = predicted.cross(Eigen::Vector3d::UnitZ());

    AtPA += weight * jacobian.transpose() * jacobian;
    AtPB += weight * jacobian.transpose() * (imu_gravity_axis - predicted);
    return true;
}
