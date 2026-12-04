#include "revisit_slip_correction.h"

#include <spdlog/spdlog.h>
#include <spdlog/stopwatch.h>

#include <algorithm>
#include <cmath>
#include <limits>

namespace revisit_slip
{
    namespace
    {
        // Voxel of a point: floor per axis, 21 bits each. get_rgd_index_3d() truncates towards zero and holds int16 only.
        uint64_t voxel_key(const Eigen::Vector3d& p, double size)
        {
            const auto index = [size](double v)
            {
                return (static_cast<uint64_t>(static_cast<int64_t>(std::floor(v / size)) + (int64_t{ 1 } << 20))) & 0x1FFFFF;
            };
            return (index(p.x()) << 42) | (index(p.y()) << 21) | index(p.z());
        }

        bool has_full_profile(const TrackedBlock& block)
        {
            return block.profile.size() == static_cast<size_t>(kOffsetStates);
        }
    } // namespace

    WeakDirection weak_direction(const std::vector<Eigen::Vector3d>& points)
    {
        struct Sums
        {
            int count = 0;
            Eigen::Vector3d sum = Eigen::Vector3d::Zero();
            Eigen::Matrix3d outer = Eigen::Matrix3d::Zero();
        };
        ankerl::unordered_dense::map<uint64_t, Sums> voxels;
        for (const Eigen::Vector3d& p : points)
        {
            Sums& sums = voxels[voxel_key(p, kNormalVoxel)];
            sums.count++;
            sums.sum += p;
            sums.outer += p * p.transpose();
        }

        Eigen::Matrix3d normals = Eigen::Matrix3d::Zero();
        int planar_voxels = 0;
        for (const auto& [key, sums] : voxels)
        {
            if (sums.count < kMinPointsPerNormalVoxel)
                continue;
            const Eigen::Vector3d mean = sums.sum / sums.count;
            const Eigen::SelfAdjointEigenSolver<Eigen::Matrix3d> solver(sums.outer / sums.count - mean * mean.transpose());
            if (!(solver.eigenvalues()[0] < kPlanarity * solver.eigenvalues()[1]))
                continue;
            const Eigen::Vector3d normal = solver.eigenvectors().col(0);
            normals += normal * normal.transpose();
            planar_voxels++;
        }
        if (planar_voxels < kMinPlanarVoxels)
            return {};

        const Eigen::SelfAdjointEigenSolver<Eigen::Matrix3d> solver(normals / planar_voxels);
        if (!(solver.eigenvalues()[1] > 0.0))
            return {};
        return { solver.eigenvectors().col(0), solver.eigenvalues()[0] / solver.eigenvalues()[1] };
    }

    void OccupancyMap::insert(const std::vector<Eigen::Vector3d>& points, const Eigen::Vector3d& shift, size_t stride)
    {
        for (size_t i = 0; i < points.size(); i += std::max<size_t>(stride, 1))
            voxels.insert(voxel_key(points[i] + shift, kOccupancyVoxel));
    }

    double OccupancyMap::fit(const std::vector<Eigen::Vector3d>& points, const Eigen::Vector3d& shift) const
    {
        if (points.empty())
            return 0.0;
        size_t hits = 0;
        for (const Eigen::Vector3d& p : points)
            hits += voxels.contains(voxel_key(p + shift, kOccupancyVoxel));
        return static_cast<double>(hits) / points.size();
    }

    std::vector<Eigen::Vector3d> profile_sample(const std::vector<Eigen::Vector3d>& points)
    {
        if (points.size() <= kProfileSample)
            return points;
        std::vector<Eigen::Vector3d> sample;
        sample.reserve(kProfileSample);
        for (size_t i = 0; i < kProfileSample; i++)
            sample.push_back(points[i * points.size() / kProfileSample]);
        return sample;
    }

    std::vector<double> fit_profile(
        const OccupancyMap& map, const std::vector<Eigen::Vector3d>& sample, const Eigen::Vector3d& shift, const Eigen::Vector3d& axis)
    {
        Eigen::Vector3d u = axis.cross(Eigen::Vector3d::UnitZ());
        u = u.norm() < 0.1 ? axis.unitOrthogonal() : u.normalized();
        const Eigen::Vector3d w = axis.cross(u);

        std::vector<Eigen::Vector3d> lateral;
        const int lateral_steps = static_cast<int>(std::lround(kLateralRange / kLateralStep));
        for (int i = -lateral_steps; i <= lateral_steps; i++)
            for (int j = -lateral_steps; j <= lateral_steps; j++)
                lateral.push_back(i * kLateralStep * u + j * kLateralStep * w);

        std::vector<double> profile(kOffsetStates, 0.0);
        for (int state = 0; state < kOffsetStates; state++)
        {
            const Eigen::Vector3d along = shift + offset_of_state(state) * axis;
            for (const Eigen::Vector3d& across : lateral)
                profile[state] = std::max(profile[state], map.fit(sample, along + across));
        }
        return profile;
    }

    std::vector<int> track_offsets(const std::vector<TrackedBlock>& blocks)
    {
        if (blocks.empty() || !std::all_of(blocks.begin(), blocks.end(), has_full_profile))
            return {};
        constexpr double kForbidden = 1e9;
        std::vector<double> cost(kOffsetStates, kForbidden);
        cost[kZeroState] = 0.0;
        std::vector<std::vector<int>> previous(blocks.size(), std::vector<int>(kOffsetStates, kZeroState));

        for (size_t b = 0; b < blocks.size(); b++)
        {
            const std::vector<double>& profile = blocks[b].profile;
            const double best_fit = *std::max_element(profile.begin(), profile.end());
            const double scale = blocks[b].degenerate ? kSlipScaleDegenerate : kSlipScaleConstrained;
            std::vector<double> next(kOffsetStates, kForbidden);
            for (int to = 0; to < kOffsetStates; to++)
            {
                for (int from = std::max(to - kMaxStepStates, 0); from <= std::min(to + kMaxStepStates, kOffsetStates - 1); from++)
                {
                    const double candidate = cost[from] + std::abs(to - from) * kOffsetStep / scale;
                    if (candidate < next[to])
                    {
                        next[to] = candidate;
                        previous[b][to] = from;
                    }
                }
                next[to] += (best_fit - profile[to]) / kFitScale;
            }
            cost = std::move(next);
        }

        std::vector<int> states(blocks.size());
        states.back() = static_cast<int>(std::min_element(cost.begin(), cost.end()) - cost.begin());
        for (size_t b = blocks.size() - 1; b > 0; b--)
            states[b - 1] = previous[b][states[b]];
        return states;
    }

    size_t blocks_within_map(const std::vector<TrackedBlock>& blocks)
    {
        size_t within = blocks.size();
        while (within > 0 &&
               (blocks[within - 1].profile.empty() ||
                *std::max_element(blocks[within - 1].profile.begin(), blocks[within - 1].profile.end()) < kAcceptFit))
            within--;
        return within;
    }

    std::vector<int> segment_offsets(const std::vector<TrackedBlock>& blocks)
    {
        if (!std::all_of(blocks.begin(), blocks.end(), has_full_profile))
            return {};
        const size_t within = blocks_within_map(blocks);
        std::vector<int> states = track_offsets({ blocks.begin(), blocks.begin() + within });
        states.resize(blocks.size(), states.empty() ? kZeroState : states.back());
        return states;
    }

    Acceptance accept(const std::vector<TrackedBlock>& blocks, const std::vector<int>& states, double advance)
    {
        Acceptance result;
        const auto is_state = [](int state)
        {
            return state >= 0 && state < kOffsetStates;
        };
        if (blocks.empty() || blocks.size() != states.size() || !std::all_of(blocks.begin(), blocks.end(), has_full_profile) ||
            !std::all_of(states.begin(), states.end(), is_state))
            return result;
        for (const TrackedBlock& block : blocks)
            result.degenerate_blocks += block.degenerate;
        const size_t last = blocks_within_map(blocks); // one past the last block judged
        if (last == 0)
            return result;
        const size_t first = last > kAcceptBlocks ? last - kAcceptBlocks : 0;
        for (size_t b = first; b < last; b++)
        {
            result.fit += blocks[b].profile[states[b]];
            result.gain += blocks[b].profile[states[b]] - blocks[b].fit_at_slam;
        }
        result.fit /= last - first;
        result.gain /= last - first;

        // the best fit from kContrastNearStates to kContrastFarStates further from zero than the tracked offset
        const int outward = states[last - 1] >= kZeroState ? 1 : -1;
        bool far_side_seen = true;
        for (size_t b = first; b < last; b++)
        {
            double beyond = -1.0;
            for (int step = kContrastNearStates; step <= kContrastFarStates; step++)
            {
                const int state = states[b] + outward * step;
                if (state >= 0 && state < kOffsetStates)
                    beyond = std::max(beyond, blocks[b].profile[state]);
            }
            far_side_seen = far_side_seen && beyond >= 0.0;
            result.contrast += blocks[b].profile[states[b]] - beyond;
        }
        result.contrast = far_side_seen ? result.contrast / (last - first) : 0.0;

        const double offset = offset_of_state(states[last - 1]);
        result.net_advance = advance + offset;
        result.accepted = result.fit >= kAcceptFit && result.gain >= kAcceptGain && result.contrast >= kAcceptContrast &&
            std::abs(offset) >= kAcceptMinOffset && result.degenerate_blocks >= kAcceptMinDegenerateBlocks &&
            std::abs(result.net_advance) >= kAcceptNetAdvance * std::abs(offset);
        return result;
    }

    void RevisitSlipCorrection::add_block(const Block& block)
    {
        const int k = static_cast<int>(block_corrections.size());
        while (!segment_open && !pending.empty() && pending.front().block <= k - kMapDelayBlocks)
        {
            map.insert(pending.front().points, block_corrections[pending.front().block]);
            pending.pop_front();
        }

        std::vector<Eigen::Vector3d> relative;
        relative.reserve(block.points.size());
        for (const Eigen::Vector3d& p : block.points)
            relative.push_back(p - block.origin);
        const WeakDirection weak = weak_direction(relative);
        const std::vector<Eigen::Vector3d> sample = profile_sample(block.points);
        const double fit_at_slam = map.fit(sample, correction);

        // one point per half map voxel: enough to fill the map after any shift, and bounded by what the block sees
        Pending waiting;
        waiting.block = k;
        ankerl::unordered_dense::set<uint64_t> kept;
        for (const Eigen::Vector3d& p : block.points)
            if (kept.insert(voxel_key(p, 0.5 * kOccupancyVoxel)).second)
                waiting.points.push_back(p);
        pending.push_back(std::move(waiting));
        block_corrections.push_back(correction);
        block_times.push_back(block.time);

        if (!segment_open && weak.degenerate() && fit_at_slam >= kRevisitFit)
        {
            segment_open = true;
            segment_first_block = k;
            segment_first_origin = block.origin;
            axis_sum.setZero();
            calm_blocks = 0;
            tracked.clear();
        }
        if (segment_open)
        {
            if (weak.degenerate())
            {
                // the first axis points the way the scanner moves, the following ones the way of those before
                const Eigen::Vector3d reference = axis_sum.isZero() && k > 0 ? Eigen::Vector3d(block.origin - previous_origin) : axis_sum;
                axis_sum += reference.dot(weak.axis) < 0.0 ? Eigen::Vector3d(-weak.axis) : weak.axis;
                calm_blocks = 0;
            }
            else
                calm_blocks++;
            tracked.push_back({ weak.degenerate(), fit_at_slam, fit_profile(map, sample, correction, axis_sum.normalized()) });
            segment_last_origin = block.origin;
            if (calm_blocks >= kCalmBlocksToClose)
                close_segment();
        }
        previous_origin = block.origin;
    }

    void RevisitSlipCorrection::finish()
    {
        if (segment_open)
            close_segment();
    }

    void RevisitSlipCorrection::close_segment()
    {
        const std::vector<int> states = segment_offsets(tracked);
        Segment segment;
        segment.first_block = segment_first_block;
        segment.last_block = segment_first_block + static_cast<int>(tracked.size()) - 1;
        segment.axis = axis_sum.normalized();
        segment.advance = (segment_last_origin - segment_first_origin).dot(segment.axis);
        const Acceptance acceptance = accept(tracked, states, segment.advance);
        segment.final_offset = offset_of_state(states.back());
        segment.fit = acceptance.fit;
        segment.gain = acceptance.gain;
        segment.degenerate_blocks = acceptance.degenerate_blocks;
        segment.contrast = acceptance.contrast;
        segment.applied = acceptance.accepted;
        if (segment.applied)
        {
            for (size_t i = 0; i < states.size(); i++)
                block_corrections[segment_first_block + i] = correction + offset_of_state(states[i]) * segment.axis;
            correction += segment.final_offset * segment.axis;
        }
        found_segments.push_back(segment);

        for (const Pending& waiting : pending)
            map.insert(waiting.points, block_corrections[waiting.block]);
        pending.clear();
        segment_open = false;
    }

    Eigen::Vector3d interpolate_correction(
        const std::vector<double>& block_times, const std::vector<Eigen::Vector3d>& block_corrections, double time)
    {
        if (block_times.empty() || block_times.size() != block_corrections.size())
            return Eigen::Vector3d::Zero();
        const auto after = std::upper_bound(block_times.begin(), block_times.end(), time);
        if (after == block_times.begin())
            return block_corrections.front();
        if (after == block_times.end())
            return block_corrections.back();
        const size_t i = after - block_times.begin();
        const double t = (time - block_times[i - 1]) / (block_times[i] - block_times[i - 1]);
        return (1.0 - t) * block_corrections[i - 1] + t * block_corrections[i];
    }

    void apply_corrections(
        std::vector<WorkerData>& worker_data, const std::vector<double>& block_times, const std::vector<Eigen::Vector3d>& block_corrections)
    {
        // of the node before; the correction of the first block until a node has a timestamp
        Eigen::Vector3d correction = interpolate_correction(block_times, block_corrections, std::numeric_limits<double>::lowest());
        for (WorkerData& wd : worker_data)
        {
            const auto& timestamps = wd.intermediate_trajectory_timestamps;
            const bool per_node = timestamps.size() == wd.intermediate_trajectory.size();
            for (size_t k = 0; k < wd.intermediate_trajectory.size(); k++)
            {
                if (!timestamps.empty())
                    correction = interpolate_correction(block_times, block_corrections, timestamps[per_node ? k : 0].first);
                wd.intermediate_trajectory[k].translation() += correction;
            }
        }
    }

    bool in_range(const Eigen::Vector3d& point)
    {
        const double range = point.norm(); // not a number when a coordinate is not
        return range >= kMinRange && range <= kMaxRange;
    }

    std::vector<size_t> block_starts(const std::vector<WorkerData>& worker_data, double block_seconds)
    {
        std::vector<size_t> starts;
        if (!(block_seconds > 0.0))
            return starts;
        bool timed = false; // the open block has seen a window with timestamps
        double block_time = 0.0; // of the first such window
        for (size_t i = 0; i < worker_data.size(); i++)
        {
            const auto& timestamps = worker_data[i].intermediate_trajectory_timestamps;
            if (starts.empty() || (timed && !timestamps.empty() && timestamps.front().first >= block_time + block_seconds))
            {
                starts.push_back(i);
                timed = false;
            }
            if (!timed && !timestamps.empty())
            {
                block_time = timestamps.front().first;
                timed = true;
            }
        }
        return starts;
    }

    std::vector<Segment> correct_revisit_slip(std::vector<WorkerData>& worker_data, double block_seconds)
    {
        const std::vector<size_t> starts = block_starts(worker_data, block_seconds);
        if (starts.empty())
            return {};
        const spdlog::stopwatch stopwatch;

        RevisitSlipCorrection correction;
        Block block;
        for (size_t b = 0; b < starts.size(); b++)
        {
            const size_t first = starts[b];
            const size_t end = b + 1 < starts.size() ? starts[b + 1] : worker_data.size();
            block.points.clear(); // origin and time stay those of the block before when this one has no usable window
            bool has_origin = false;
            bool has_time = false;
            double first_time = 0.0;
            double last_time = 0.0;
            for (size_t i = first; i < end; i++)
            {
                const WorkerData& wd = worker_data[i];
                if (wd.intermediate_trajectory.empty())
                {
                    spdlog::warn("revisit slip correction: window {} has no trajectory, skipped", i);
                    continue;
                }
                if (!has_origin)
                {
                    block.origin = wd.intermediate_trajectory.front().translation();
                    has_origin = true;
                }
                if (!wd.intermediate_trajectory_timestamps.empty())
                {
                    if (!has_time)
                        first_time = wd.intermediate_trajectory_timestamps.front().first;
                    last_time = wd.intermediate_trajectory_timestamps.back().first;
                    has_time = true;
                }
                std::vector<Point3Di> points;
                if (!load_vector_data(wd.intermediate_points_cache_file_name.string(), points))
                {
                    spdlog::warn("revisit slip correction: cannot read the points of window {}, skipped", i);
                    continue;
                }
                for (const Point3Di& p : points)
                {
                    if (!in_range(p.point) || p.index_pose < 0 || p.index_pose >= static_cast<int>(wd.intermediate_trajectory.size()))
                        continue;
                    block.points.push_back(wd.intermediate_trajectory[p.index_pose] * p.point);
                }
            }
            if (has_time)
                block.time = 0.5 * (first_time + last_time);
            correction.add_block(block);
        }
        correction.finish();

        int applied = 0;
        for (const Segment& segment : correction.segments())
        {
            applied += segment.applied;
            spdlog::info(
                "revisit slip correction: blocks {}-{} (time {:.1f}-{:.1f}), axis ({:.2f} {:.2f} {:.2f}), offset {:+.2f} m, fit {:.2f}, "
                "gain {:+.2f}, {} degenerate blocks, contrast {:+.2f}, advance {:+.2f} m: {}",
                segment.first_block,
                segment.last_block,
                correction.times()[segment.first_block],
                correction.times()[segment.last_block],
                segment.axis.x(),
                segment.axis.y(),
                segment.axis.z(),
                segment.final_offset,
                segment.fit,
                segment.gain,
                segment.degenerate_blocks,
                segment.contrast,
                segment.advance,
                segment.applied ? "applied" : "left as is");
        }
        if (applied > 0)
            apply_corrections(worker_data, correction.times(), correction.corrections());
        spdlog::info(
            "revisit slip correction: {} blocks, {} segments, {} applied, {} map voxels, {:.1f} s",
            correction.times().size(),
            correction.segments().size(),
            applied,
            correction.map_voxels(),
            stopwatch.elapsed().count());
        return correction.segments();
    }
} // namespace revisit_slip
