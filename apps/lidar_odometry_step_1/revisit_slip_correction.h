#pragma once

#include <Core/structures.h>

#include <Eigen/Eigen>
#include <ankerl/unordered_dense.h>

#include <cstddef>
#include <cstdint>
#include <deque>
#include <vector>

//! Correction of the slip along a shaft or narrow tunnel when step 1 passes it again.
//! Where the walls look the same along one axis the odometry cannot see motion along it and the trajectory falls
//! behind. On a second pass the earlier map shows where the scanner really is.
namespace revisit_slip
{
    inline constexpr double kNormalVoxel = 0.3; // [m]
    inline constexpr int kMinPointsPerNormalVoxel = 10;
    inline constexpr double kPlanarity = 0.2; // a voxel is planar when its smallest eigenvalue < kPlanarity * the middle one
    inline constexpr int kMinPlanarVoxels = 20;
    inline constexpr double kDegenerateRatio = 0.3;
    inline constexpr double kOccupancyVoxel = 0.1; // [m]
    inline constexpr double kOffsetStep = 0.1; // [m] along the axis
    inline constexpr int kOffsetStates = 181; // offsets from -9 m to +9 m
    inline constexpr int kZeroState = 90;
    inline constexpr double kLateralRange = 0.6, kLateralStep = 0.2; // [m] across the axis
    inline constexpr size_t kProfileSample = 2000;
    inline constexpr double kFitScale = 0.05; // fit difference that costs as much as one unit of slip
    inline constexpr double kSlipScaleDegenerate = 1.0, kSlipScaleConstrained = 0.1; // [m] of offset change per cost unit
    inline constexpr int kMaxStepStates = 20; // the offset changes by at most 2 m per block
    inline constexpr double kAcceptFit = 0.4, kAcceptGain = 0.15, kAcceptMinOffset = 0.3;
    inline constexpr size_t kAcceptBlocks = 3;
    inline constexpr int kAcceptMinDegenerateBlocks = 4; // shorter stretches without support gave false corrections
    inline constexpr double kAcceptContrast = 0.15; // drop of the fit further from zero offset
    inline constexpr int kContrastNearStates = 10, kContrastFarStates = 30; // looked for 1 m to 3 m further
    inline constexpr double kAcceptNetAdvance = 0.5; // share of the offset that must remain as motion along the axis
    inline constexpr double kRevisitFit = 0.5; // share of a block's points already in the map that makes it a revisit
    inline constexpr int kMapDelayBlocks = 4; // a block enters the map this many blocks later
    inline constexpr int kCalmBlocksToClose = 3; // constrained blocks in a row that end a segment
    inline constexpr double kMinRange = 0.4, kMaxRange = 6.0; // [m] from the scanner; points outside are not used
    inline constexpr double kBlockSeconds = 5.0;

    struct WeakDirection
    {
        Eigen::Vector3d axis = Eigen::Vector3d::Zero(); //!< unit; zero when not available
        double ratio = 1.0; //!< smallest / middle eigenvalue of the mean n*n^T of the surface normals
        bool degenerate() const
        {
            return ratio < kDegenerateRatio;
        }
    };

    //! Direction along which the surfaces of a cloud do not constrain translation.
    WeakDirection weak_direction(const std::vector<Eigen::Vector3d>& points);

    //! Offset along the axis of a state of the fit profile, [m].
    inline double offset_of_state(int state)
    {
        return (state - kZeroState) * kOffsetStep;
    }

    //! Occupied 0.1 m voxels in map coordinates.
    class OccupancyMap
    {
    public:
        //! Marks the voxels of every stride-th point, moved by shift.
        void insert(const std::vector<Eigen::Vector3d>& points, const Eigen::Vector3d& shift, size_t stride = 1);
        //! Fraction of the points, moved by shift, that fall into occupied voxels; 0 for no points.
        double fit(const std::vector<Eigen::Vector3d>& points, const Eigen::Vector3d& shift) const;
        size_t size() const
        {
            return voxels.size();
        }

    private:
        ankerl::unordered_dense::set<uint64_t> voxels;
    };

    //! At most kProfileSample points of a cloud, evenly spaced by index over the whole cloud.
    std::vector<Eigen::Vector3d> profile_sample(const std::vector<Eigen::Vector3d>& points);

    //! fit() of the sample, moved by shift, for every offset state along axis; each value is the best over small shifts
    //! across the axis.
    std::vector<double> fit_profile(
        const OccupancyMap& map, const std::vector<Eigen::Vector3d>& sample, const Eigen::Vector3d& shift, const Eigen::Vector3d& axis);

    //! One block of a segment as the offset tracker sees it.
    struct TrackedBlock
    {
        bool degenerate = false; //!< the block's own surfaces do not constrain motion along the axis
        double fit_at_slam = 0.0; //!< fit at the pose the odometry gave
        std::vector<double> profile; //!< kOffsetStates values
    };

    //! Offset state of every block: the cheapest path through the profiles, starting at zero offset. The offset changes
    //! cheaply in degenerate blocks and hardly at all in the others. Empty when a profile has not kOffsetStates values.
    std::vector<int> track_offsets(const std::vector<TrackedBlock>& blocks);

    //! Number of blocks of a segment up to the last one that fits the map at some offset, that is whose profile reaches
    //! kAcceptFit. The blocks after it have left what the map holds and say nothing about the offset.
    size_t blocks_within_map(const std::vector<TrackedBlock>& blocks);

    //! Offset state of every block of a segment: track_offsets() of the blocks within the map; the blocks after them
    //! keep the offset of the last one within. Empty when a profile has not kOffsetStates values.
    std::vector<int> segment_offsets(const std::vector<TrackedBlock>& blocks);

    struct Acceptance
    {
        double fit = 0.0; //!< mean fit at the tracked offsets
        double gain = 0.0; //!< mean improvement over the odometry pose
        int degenerate_blocks = 0; //!< blocks of the segment without support along the axis
        double contrast = 0.0; //!< mean drop of the fit further from zero offset
        double net_advance = 0.0; //!< motion along the axis inside the segment once the offset is applied, [m]
        bool accepted = false;
    };

    //! Decides whether the offsets of a segment may be applied: the fit and the gain of the last kAcceptBlocks of its
    //! blocks within the map, the offset of the last of them and the number of blocks without support along the axis
    //! must all be large enough. The fit must also drop further from zero offset: a scan that has left the map fits a
    //! uniform stretch of it at any offset that pulls it back far enough, and that pins nothing. advance is how far the
    //! odometry moved along the axis from the first block to the last: an offset that takes most of it back would
    //! leave the scanner where the segment opened, which is also what a scan pulled back to the old map looks like.
    Acceptance accept(const std::vector<TrackedBlock>& blocks, const std::vector<int>& states, double advance);

    //! About five seconds of scanning.
    struct Block
    {
        std::vector<Eigen::Vector3d> points; //!< map coordinates
        Eigen::Vector3d origin = Eigen::Vector3d::Zero(); //!< scanner position at the start of the block, map coordinates
        double time = 0.0; //!< middle of the block
    };

    //! A stretch of blocks that passes again a place where motion along one axis cannot be seen.
    struct Segment
    {
        int first_block = 0;
        int last_block = 0;
        Eigen::Vector3d axis = Eigen::Vector3d::Zero();
        double final_offset = 0.0; //!< slip along the axis at the end of the segment, [m]
        double advance = 0.0; //!< motion of the odometry along the axis from the first block to the last, [m]
        double fit = 0.0; //!< see Acceptance
        double gain = 0.0;
        int degenerate_blocks = 0;
        double contrast = 0.0;
        bool applied = false;
    };

    //! Finds the revisits of places where the surfaces do not constrain motion along one axis and the slip along it.
    //! Keeps its own map of the blocks seen: a block enters it kMapDelayBlocks later, and while a segment is open
    //! nothing enters, so a segment is compared only with the map from before it.
    class RevisitSlipCorrection
    {
    public:
        //! Blocks in time order.
        void add_block(const Block& block);
        //! Closes a segment still open at the end of the recording.
        void finish();
        //! Correction of every block, valid after finish().
        const std::vector<Eigen::Vector3d>& corrections() const
        {
            return block_corrections;
        }
        const std::vector<double>& times() const
        {
            return block_times;
        }
        const std::vector<Segment>& segments() const
        {
            return found_segments;
        }
        size_t map_voxels() const
        {
            return map.size();
        }

    private:
        struct Pending
        {
            int block = 0;
            std::vector<Eigen::Vector3d> points;
        };
        void close_segment();

        OccupancyMap map;
        std::deque<Pending> pending; // blocks not in the map yet
        std::vector<Eigen::Vector3d> block_corrections;
        std::vector<double> block_times;
        std::vector<Segment> found_segments;
        Eigen::Vector3d correction = Eigen::Vector3d::Zero(); // of the blocks to come
        Eigen::Vector3d previous_origin = Eigen::Vector3d::Zero();

        bool segment_open = false;
        int segment_first_block = 0;
        Eigen::Vector3d segment_first_origin = Eigen::Vector3d::Zero(); // of the first and the last block so far
        Eigen::Vector3d segment_last_origin = Eigen::Vector3d::Zero();
        Eigen::Vector3d axis_sum = Eigen::Vector3d::Zero(); // of the degenerate blocks of the open segment
        int calm_blocks = 0;
        std::vector<TrackedBlock> tracked;
    };

    //! Correction at a time: linear between the block times, constant before the first and after the last.
    Eigen::Vector3d interpolate_correction(
        const std::vector<double>& block_times, const std::vector<Eigen::Vector3d>& block_corrections, double time);

    //! Moves every trajectory node by the correction at its timestamp; rotations stay. A window without timestamps moves
    //! with the node before it.
    void apply_corrections(
        std::vector<WorkerData>& worker_data,
        const std::vector<double>& block_times,
        const std::vector<Eigen::Vector3d>& block_corrections);

    //! Whether a point in the scanner frame is used: finite and kMinRange to kMaxRange from the scanner.
    bool in_range(const Eigen::Vector3d& point);

    //! Index of the first window of every block. A block takes the windows that start less than block_seconds after its
    //! first one; a window without timestamps stays in the block before it.
    std::vector<size_t> block_starts(const std::vector<WorkerData>& worker_data, double block_seconds);

    //! Runs the correction on the trajectory computed by step 1: reads the cached points of the windows, block_seconds
    //! of them per block, and moves the nodes in place. Returns the segments it found; a window that cannot be read is
    //! skipped.
    std::vector<Segment> correct_revisit_slip(std::vector<WorkerData>& worker_data, double block_seconds = kBlockSeconds);
} // namespace revisit_slip
