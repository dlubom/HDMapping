#include <doctest.h>

#include "../trajectory_propagation.h"

#include <cmath>

namespace
{
    // Rotations by multiples of 90 degrees and translations in steps of 1/8: inverses and products are exact,
    // so gluing in a different order gives bit-identical poses.
    Eigen::Affine3d exactPose(int a, int b, int c)
    {
        Eigen::Affine3d pose = Eigen::Affine3d::Identity();
        pose.linear() = (Eigen::AngleAxisd(M_PI / 2 * (a % 4), Eigen::Vector3d::UnitZ()) *
                         Eigen::AngleAxisd(M_PI / 2 * (b % 4), Eigen::Vector3d::UnitX()))
                            .toRotationMatrix()
                            .array()
                            .round()
                            .matrix();
        pose.translation() = Eigen::Vector3d(a, -b, c) / 8.0;
        return pose;
    }

    std::vector<WorkerData> exactNodes(int count, int poses)
    {
        std::vector<WorkerData> workers(count);
        for (int j = 0; j < count; j++)
            for (int k = 0; k < poses; k++)
                workers[j].intermediate_trajectory.push_back(exactPose(3 * j + k, j + 2 * k, 5 * j - k));
        return workers;
    }

    // The loop step 1 ran after every node before it glued only the next one.
    void glueAllAfter(std::vector<WorkerData>& workers, int i)
    {
        for (int j = i + 1; j < workers.size(); j++)
        {
            Eigen::Affine3d m_last = workers[j - 1].intermediate_trajectory[workers[j - 1].intermediate_trajectory.size() - 1];
            auto tmp = workers[j].intermediate_trajectory;
            workers[j].intermediate_trajectory[0] = m_last;
            for (int k = 1; k < tmp.size(); k++)
            {
                Eigen::Affine3d m_update = tmp[k - 1].inverse() * tmp[k];
                m_last = m_last * m_update;
                workers[j].intermediate_trajectory[k] = m_last;
            }
        }
    }

    // Stands in for odometry moving node i away from where it was glued.
    void optimize(WorkerData& worker, int i)
    {
        for (auto& pose : worker.intermediate_trajectory)
            pose = exactPose(i + 1, 2 * i, 1) * pose;
    }

    bool same(const std::vector<Eigen::Affine3d>& a, const std::vector<Eigen::Affine3d>& b)
    {
        if (a.size() != b.size())
            return false;
        for (size_t k = 0; k < a.size(); k++)
            if (a[k].matrix() != b[k].matrix())
                return false;
        return true;
    }
} // namespace

TEST_CASE("glue_node: the next node gets the same bits as from the loop that glued every remaining node")
{
    std::vector<WorkerData> workers(2);
    for (int k = 0; k < 7; k++)
    {
        workers[0].intermediate_trajectory.push_back(
            Eigen::Translation3d(0.1 * k, std::sin(k), 0.3) * Eigen::AngleAxisd(0.07 * k, Eigen::Vector3d(1, 2, 3).normalized()));
        workers[1].intermediate_trajectory.push_back(
            Eigen::Translation3d(1.7 + 0.11 * k, std::cos(k), 0.2) * Eigen::AngleAxisd(0.05 * k, Eigen::Vector3d(3, 1, 2).normalized()));
    }
    auto loop = workers;
    glueAllAfter(loop, 0);
    glue_nodes(workers, 1, 2);
    CHECK(same(workers[0].intermediate_trajectory, loop[0].intermediate_trajectory));
    CHECK(same(workers[1].intermediate_trajectory, loop[1].intermediate_trajectory));
}

TEST_CASE("TrajectoryTail: the preview equals gluing every remaining node, computed nodes are copied unchanged")
{
    const int count = 6;
    auto full = exactNodes(count, 5);
    auto next_only = full;
    TrajectoryTail tail;
    tail.build(next_only);
    for (int i = 0; i < count; i++)
    {
        optimize(full[i], i);
        optimize(next_only[i], i);
        glueAllAfter(full, i);
        glue_nodes(next_only, i + 1, i + 2);

        REQUIRE(tail.fits(next_only));
        const size_t first = std::min(i + 2, count);
        std::vector<WorkerData> preview(count);
        for (size_t j = 0; j < first; j++)
            preview[j].intermediate_trajectory = next_only[j].intermediate_trajectory;
        tail.place(next_only, first, preview);
        for (int j = 0; j < count; j++)
        {
            CAPTURE(i);
            CAPTURE(j);
            CHECK(same(preview[j].intermediate_trajectory, full[j].intermediate_trajectory));
            if (j < first)
                CHECK(same(next_only[j].intermediate_trajectory, full[j].intermediate_trajectory));
        }
    }
}

TEST_CASE("TrajectoryTail: the poses of a node no gluing reaches stay as they are")
{
    auto workers = exactNodes(3, 4);
    workers[0].intermediate_trajectory.clear();
    TrajectoryTail tail;
    tail.build(workers);
    std::vector<WorkerData> preview(3);
    tail.place(workers, 1, preview);
    CHECK(same(preview[1].intermediate_trajectory, workers[1].intermediate_trajectory));
    CHECK(preview[2].intermediate_trajectory.size() == 4);
}
