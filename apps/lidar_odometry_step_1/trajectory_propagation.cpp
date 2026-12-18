#include "trajectory_propagation.h"

void TrajectoryTail::build(const std::vector<WorkerData>& workers)
{
    reference_.resize(workers.size());
    for (size_t j = 0; j < workers.size(); j++)
    {
        reference_[j] = workers[j].intermediate_trajectory;
        if (j > 0 && !reference_[j - 1].empty())
            glue_node(reference_[j], reference_[j - 1].back());
    }
}

bool TrajectoryTail::fits(const std::vector<WorkerData>& workers) const
{
    if (reference_.size() != workers.size())
        return false;
    for (size_t j = 0; j < workers.size(); j++)
        if (reference_[j].size() != workers[j].intermediate_trajectory.size())
            return false;
    return true;
}

void TrajectoryTail::clear()
{
    reference_.clear();
    reference_.shrink_to_fit();
}

void TrajectoryTail::place(const std::vector<WorkerData>& workers, size_t first, std::vector<WorkerData>& preview) const
{
    if (first >= reference_.size())
        return;
    if (first == 0 || reference_[first].empty() || workers[first - 1].intermediate_trajectory.empty())
    {
        for (size_t j = first; j < reference_.size(); j++) // nothing to glue onto: the nodes as they are
            preview[j].intermediate_trajectory = workers[j].intermediate_trajectory;
        return;
    }
    const Eigen::Affine3d placement = workers[first - 1].intermediate_trajectory.back() * reference_[first].front().inverse();
    for (size_t j = first; j < reference_.size(); j++)
    {
        auto& poses = preview[j].intermediate_trajectory;
        poses.resize(reference_[j].size());
        for (size_t k = 0; k < poses.size(); k++)
            poses[k] = placement * reference_[j][k];
    }
}
