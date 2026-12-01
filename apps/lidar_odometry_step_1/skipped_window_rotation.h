#pragma once

#include <Eigen/Eigen>

#include <optional>

//! Tracks, while step 1 cuts the IMU stream into windows, the rotation the IMU measured across skipped windows.
//! A window with too few points is skipped together with its IMU samples; without this its rotation is lost.
class SkippedWindowRotation
{
public:
    //! Call for a window that is skipped.
    void skip()
    {
        skipped_since_kept = true;
    }

    //! Call for a window that is kept, with the AHRS poses of its first and last node.
    //! @return the rotation from the previous kept window's last node to this window's first node when a window
    //! between them was skipped, identity otherwise
    Eigen::Matrix3d keep(const Eigen::Affine3d& first_node, const Eigen::Affine3d& last_node)
    {
        Eigen::Matrix3d rotation = Eigen::Matrix3d::Identity();
        if (skipped_since_kept && last_kept_node)
        {
            // AHRS matrices are not exactly orthonormal: take the nearest rotation
            const Eigen::JacobiSVD<Eigen::Matrix3d> svd(
                last_kept_node->inverse() * first_node.linear(), Eigen::ComputeFullU | Eigen::ComputeFullV);
            rotation = svd.matrixU() * svd.matrixV().transpose();
            if (rotation.determinant() < 0.0)
                rotation = Eigen::Matrix3d::Identity();
        }
        last_kept_node = last_node.linear();
        skipped_since_kept = false;
        return rotation;
    }

private:
    std::optional<Eigen::Matrix3d> last_kept_node;
    bool skipped_since_kept = false;
};

//! First node of a window that follows skipped windows: the previous window's last node turned by the rotation the
//! IMU measured in between. The position is kept, the IMU does not give it.
inline Eigen::Affine3d node_after_skipped_windows(const Eigen::Affine3d& previous_last_node, const Eigen::Matrix3d& imu_rotation)
{
    Eigen::Affine3d node = previous_last_node;
    if (!imu_rotation.isIdentity(0.0))
        node.linear() = previous_last_node.linear() * imu_rotation;
    return node;
}
