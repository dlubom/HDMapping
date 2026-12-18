#pragma once

#include <Core/structures.h>

#include <Eigen/Geometry>

#include <algorithm>
#include <cstddef>
#include <vector>

//! Moves `poses` so that the first one becomes `anchor`, keeping the motion between consecutive poses
//! (the arithmetic of the loop step 1 used when it propagated every remaining node).
inline void glue_node(std::vector<Eigen::Affine3d>& poses, Eigen::Affine3d anchor)
{
    if (poses.empty())
        return;
    Eigen::Affine3d previous = poses[0];
    poses[0] = anchor;
    for (size_t k = 1; k < poses.size(); k++)
    {
        const Eigen::Affine3d current = poses[k];
        Eigen::Affine3d m_update = previous.inverse() * current;
        anchor = anchor * m_update;
        poses[k] = anchor;
        previous = current;
    }
}

//! Glues the nodes [first, last) one after another, each onto the last pose of the node before it.
inline void glue_nodes(std::vector<WorkerData>& workers, size_t first, size_t last)
{
    for (size_t j = std::max<size_t>(first, 1); j < std::min(last, workers.size()); j++)
        if (!workers[j - 1].intermediate_trajectory.empty())
            glue_node(workers[j].intermediate_trajectory, workers[j - 1].intermediate_trajectory.back());
}

//! The part of the trajectory odometry has not reached yet, glued onto the computed part for a live preview.
//! Odometry glues only the next node; the nodes after it keep their poses until their turn, so they are glued
//! once (the reference) and every preview moves them with one transform.
class TrajectoryTail
{
public:
    //! Glues every node onto the one before it, as the nodes are now.
    void build(const std::vector<WorkerData>& workers);
    //! The reference has the nodes of `workers` (same count, same number of poses in each node).
    bool fits(const std::vector<WorkerData>& workers) const;
    void clear();

    //! Sets `preview[j].intermediate_trajectory` for the nodes j >= first: the reference moved so that node `first`
    //! starts at the last pose of node first - 1 of `workers` (copied unglued when that node is empty).
    //! Needs fits(workers) and preview.size() == workers.size().
    void place(const std::vector<WorkerData>& workers, size_t first, std::vector<WorkerData>& preview) const;

private:
    std::vector<std::vector<Eigen::Affine3d>> reference_;
};
