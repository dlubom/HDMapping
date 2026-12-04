#include <doctest.h>

#include "../revisit_slip_correction.h"

#include <algorithm>
#include <cmath>
#include <filesystem>
#include <limits>
#include <string>

namespace
{
    using Cloud = std::vector<Eigen::Vector3d>;

    // Points of a rectangle spanned from origin along the unit vectors e1 and e2, on a 0.05 m grid that starts 0.025 m in.
    // Axis-parallel test planes sit at coordinates like 0.025 or 3.025, never on a voxel boundary.
    void add_plane(
        Cloud& cloud, const Eigen::Vector3d& origin, const Eigen::Vector3d& e1, const Eigen::Vector3d& e2, double len1, double len2)
    {
        for (double s = 0.025; s < len1; s += 0.05)
            for (double t = 0.025; t < len2; t += 0.05)
                cloud.push_back(origin + s * e1 + t * e2);
    }

    // The four walls of a square shaft of the given width, from corner along the unit axis; u and w span its cross-section.
    void add_shaft(
        Cloud& cloud,
        const Eigen::Vector3d& start,
        const Eigen::Vector3d& axis,
        const Eigen::Vector3d& u,
        const Eigen::Vector3d& w,
        double length,
        double width)
    {
        const double h = 0.5 * width;
        add_plane(cloud, start - h * u - h * w, axis, u, length, width);
        add_plane(cloud, start - h * u + h * w, axis, u, length, width);
        add_plane(cloud, start - h * u - h * w, axis, w, length, width);
        add_plane(cloud, start + h * u - h * w, axis, w, length, width);
    }

    // The six faces of a box from corner, spanned by the unit vectors e1, e2, e3.
    void add_box(
        Cloud& cloud,
        const Eigen::Vector3d& corner,
        const Eigen::Vector3d& e1,
        const Eigen::Vector3d& e2,
        const Eigen::Vector3d& e3,
        double l1,
        double l2,
        double l3)
    {
        add_plane(cloud, corner, e1, e2, l1, l2);
        add_plane(cloud, corner + l3 * e3, e1, e2, l1, l2);
        add_plane(cloud, corner, e1, e3, l1, l3);
        add_plane(cloud, corner + l2 * e2, e1, e3, l1, l3);
        add_plane(cloud, corner, e2, e3, l2, l3);
        add_plane(cloud, corner + l1 * e1, e2, e3, l2, l3);
    }

    const Eigen::Vector3d kAxis(0.8, 0.0, 0.6);
    const Eigen::Vector3d kU(0.0, 1.0, 0.0);
    const Eigen::Vector3d kW = kAxis.cross(kU);
    const Eigen::Vector3d kCorner(0.025, 0.025, 0.025);
} // namespace

TEST_CASE("revisit slip: weak direction of a shaft is its axis")
{
    Cloud cloud;
    add_shaft(cloud, Eigen::Vector3d::Zero(), kAxis, kU, kW, 6.0, 1.0);

    const revisit_slip::WeakDirection wd = revisit_slip::weak_direction(cloud);

    CHECK(std::abs(wd.axis.dot(kAxis)) > 0.99);
    CHECK(wd.ratio < 0.05);
    CHECK(wd.degenerate());
}

TEST_CASE("revisit slip: a closed room has no weak direction")
{
    Cloud cloud;
    add_box(cloud, kCorner, Eigen::Vector3d::UnitX(), Eigen::Vector3d::UnitY(), Eigen::Vector3d::UnitZ(), 3.0, 3.0, 3.0);

    const revisit_slip::WeakDirection wd = revisit_slip::weak_direction(cloud);

    CHECK(wd.ratio > 0.5);
    CHECK_FALSE(wd.degenerate());
}

TEST_CASE("revisit slip: too few points give no weak direction")
{
    const Cloud few = { { 0.0, 0.0, 0.0 }, { 1.0, 0.0, 0.0 }, { 0.0, 1.0, 0.0 }, { 0.0, 0.0, 1.0 }, { 1.0, 1.0, 1.0 } };

    for (const Cloud& cloud : { few, Cloud{} })
    {
        const revisit_slip::WeakDirection wd = revisit_slip::weak_direction(cloud);
        CHECK(wd.ratio == 1.0);
        CHECK(wd.axis.isZero());
        CHECK_FALSE(wd.degenerate());
    }
}

namespace
{
    // A 3 m room with two small plates inside: distinct enough to fit its own map in one place only.
    Cloud room_with_plates()
    {
        Cloud cloud;
        add_box(cloud, kCorner, Eigen::Vector3d::UnitX(), Eigen::Vector3d::UnitY(), Eigen::Vector3d::UnitZ(), 3.0, 3.0, 3.0);
        add_plane(cloud, { 1.025, 1.0, 1.0 }, Eigen::Vector3d::UnitY(), Eigen::Vector3d::UnitZ(), 0.5, 0.5);
        add_plane(cloud, { 2.0, 0.5, 2.025 }, Eigen::Vector3d::UnitX(), Eigen::Vector3d::UnitY(), 0.5, 0.5);
        return cloud;
    }

    Cloud moved(const Cloud& cloud, const Eigen::Vector3d& shift)
    {
        Cloud result;
        result.reserve(cloud.size());
        for (const Eigen::Vector3d& p : cloud)
            result.push_back(p + shift);
        return result;
    }

    int argmax(const std::vector<double>& values)
    {
        return static_cast<int>(std::max_element(values.begin(), values.end()) - values.begin());
    }

    const Eigen::Vector3d kZero = Eigen::Vector3d::Zero();
} // namespace

TEST_CASE("revisit slip: a cloud fits its own map")
{
    const Cloud cloud = room_with_plates();
    revisit_slip::OccupancyMap map;
    map.insert(cloud, kZero);

    CHECK(map.fit(cloud, kZero) == 1.0);
    CHECK(map.fit(cloud, { 20.0, 20.0, 20.0 }) == 0.0);
    CHECK(map.fit({}, kZero) == 0.0);
}

TEST_CASE("revisit slip: voxels do not merge across zero")
{
    revisit_slip::OccupancyMap map;
    map.insert({ { -0.05, 0.05, 0.05 } }, kZero);

    CHECK(map.fit({ { 0.05, 0.05, 0.05 } }, kZero) == 0.0);
    CHECK(map.size() == 1);
}

TEST_CASE("revisit slip: profile peaks at the offset along the axis")
{
    const Cloud cloud = room_with_plates();
    revisit_slip::OccupancyMap map;
    map.insert(cloud, kZero);

    const std::vector<double> profile = revisit_slip::fit_profile(map, moved(cloud, { -1.3, 0.2, 0.0 }), kZero, Eigen::Vector3d::UnitX());

    REQUIRE(profile.size() == 181);
    CHECK(argmax(profile) == 103);
    CHECK(profile[103] == 1.0);
}

TEST_CASE("revisit slip: profile along a vertical axis")
{
    const Cloud cloud = room_with_plates();
    revisit_slip::OccupancyMap map;
    map.insert(cloud, kZero);

    const std::vector<double> profile = revisit_slip::fit_profile(map, moved(cloud, { 0.2, 0.0, -1.3 }), kZero, Eigen::Vector3d::UnitZ());

    REQUIRE(profile.size() == 181);
    CHECK(argmax(profile) == 103);
    CHECK(profile[103] == 1.0); // the search across the axis works for a vertical axis too
    for (const double value : profile)
        CHECK(value == value);
}

TEST_CASE("revisit slip: sample keeps at most 2000 points")
{
    CHECK(revisit_slip::profile_sample(Cloud(5001, kZero)).size() == 2000);
    CHECK(revisit_slip::profile_sample(Cloud(10, kZero)).size() == 10);
    CHECK(revisit_slip::profile_sample(Cloud(2000, kZero)).size() == 2000);
    CHECK(revisit_slip::profile_sample({}).empty());
}

TEST_CASE("revisit slip: sample is spread over the whole cloud")
{
    // x is the index of the point
    for (const int size : { 2001, 3999, 5001, 123457 })
    {
        Cloud cloud;
        for (int i = 0; i < size; i++)
            cloud.push_back(Eigen::Vector3d(i, 0.0, 0.0));

        const Cloud sample = revisit_slip::profile_sample(cloud);

        REQUIRE(sample.size() == 2000);
        const double spacing = size / 2000.0;
        CHECK(sample.front().x() == 0.0);
        CHECK(sample.back().x() >= size - 1 - spacing);
        for (size_t i = 1; i < sample.size(); i++)
        {
            const double step = sample[i].x() - sample[i - 1].x();
            if (step < std::floor(spacing) || step > std::ceil(spacing))
                FAIL_CHECK("points " << sample[i - 1].x() << " and " << sample[i].x() << " of " << size);
        }
    }
}

namespace
{
    // A fit profile that is base everywhere and top in one state.
    std::vector<double> peak(int state, double top = 0.9, double base = 0.5)
    {
        std::vector<double> profile(revisit_slip::kOffsetStates, base);
        profile[state] = top;
        return profile;
    }

    revisit_slip::TrackedBlock tracked(bool degenerate, std::vector<double> profile, double fit_at_slam = 0.0)
    {
        return { degenerate, fit_at_slam, std::move(profile) };
    }
} // namespace

TEST_CASE("revisit slip: tracker stays at zero")
{
    const std::vector<int> states =
        revisit_slip::track_offsets({ tracked(true, peak(90)), tracked(true, peak(90)), tracked(true, peak(90)) });

    CHECK(states == std::vector<int>{ 90, 90, 90 });
}

TEST_CASE("revisit slip: tracker follows a growing offset")
{
    const std::vector<int> states = revisit_slip::track_offsets(
        { tracked(true, peak(90)), tracked(true, peak(95)), tracked(true, peak(105)), tracked(true, peak(120)), tracked(true, peak(130)) });

    CHECK(states == std::vector<int>{ 90, 95, 105, 120, 130 });
}

TEST_CASE("revisit slip: constrained block keeps the offset")
{
    std::vector<double> two_peaks = peak(125);
    two_peaks[110] = 0.8;

    const std::vector<int> states = revisit_slip::track_offsets({ tracked(true, peak(110)), tracked(false, two_peaks) });

    CHECK(states == std::vector<int>{ 110, 110 });
}

TEST_CASE("revisit slip: later block resolves two equal peaks")
{
    std::vector<double> two_peaks = peak(75);
    two_peaks[105] = 0.9;

    const std::vector<int> states = revisit_slip::track_offsets({ tracked(true, two_peaks), tracked(true, peak(108)) });

    CHECK(states == std::vector<int>{ 105, 108 });
}

TEST_CASE("revisit slip: offset moves at most 2 m per block")
{
    CHECK(revisit_slip::track_offsets({ tracked(true, peak(130)) }) == std::vector<int>{ 90 });
    CHECK(revisit_slip::track_offsets({}).empty());
}

TEST_CASE("revisit slip: a profile of the wrong length is neither tracked nor accepted")
{
    const std::vector<double> too_short(revisit_slip::kOffsetStates - 1, 0.5);
    CHECK(revisit_slip::track_offsets({ tracked(true, peak(90)), tracked(true, too_short) }).empty());
    CHECK(revisit_slip::track_offsets({ tracked(true, {}) }).empty());

    std::vector<revisit_slip::TrackedBlock> blocks(7, tracked(true, peak(110, 0.9, 0.1), 0.3));
    REQUIRE(revisit_slip::accept(blocks, std::vector<int>(7, 110), 0.0).accepted);
    CHECK_FALSE(revisit_slip::accept(blocks, std::vector<int>(7, revisit_slip::kOffsetStates), 0.0).accepted);
    CHECK_FALSE(revisit_slip::accept(blocks, std::vector<int>(7, -1), 0.0).accepted);
    blocks[1].profile.resize(100);
    CHECK_FALSE(revisit_slip::accept(blocks, std::vector<int>(7, 110), 0.0).accepted);
}

TEST_CASE("revisit slip: acceptance")
{
    // blocks without support along the axis first, then constrained ones, all with a peak of top at +2 m
    const auto segment = [](double top, double fit_at_slam, int degenerate = 4, int constrained = 3)
    {
        std::vector<revisit_slip::TrackedBlock> blocks(degenerate, tracked(true, peak(110, top, 0.1), fit_at_slam));
        blocks.insert(blocks.end(), constrained, tracked(false, peak(110, top, 0.1), fit_at_slam));
        return blocks;
    };
    const auto at = [](int state, size_t blocks = 7)
    {
        return std::vector<int>(blocks, state);
    };

    const revisit_slip::Acceptance clear = revisit_slip::accept(segment(0.9, 0.3), at(110), 0.0);
    CHECK(clear.accepted);
    CHECK(clear.fit == doctest::Approx(0.9));
    CHECK(clear.gain == doctest::Approx(0.6));
    CHECK(clear.degenerate_blocks == 4);
    CHECK(clear.contrast == doctest::Approx(0.8));

    CHECK_FALSE(revisit_slip::accept(segment(0.9, 0.85), at(110), 0.0).accepted); // hardly better than the odometry pose
    CHECK(revisit_slip::accept(segment(0.45, 0.1), at(110), 0.0).accepted); // a modest fit will do when the gain is clear
    CHECK_FALSE(revisit_slip::accept(segment(0.35, 0.1), at(110), 0.0).accepted); // poor fit even at the best place
    CHECK_FALSE(revisit_slip::accept(segment(0.9, 0.3, 3), at(110, 6), 0.0).accepted); // too short a stretch without support
    CHECK(revisit_slip::accept(segment(0.9, 0.3, 4, 0), at(110, 4), 0.0).accepted); // a recording may end inside the stretch
    CHECK_FALSE(revisit_slip::accept({ 7, tracked(true, peak(92, 0.9, 0.1), 0.3) }, at(92), 0.0).accepted); // 0.2 m only
    CHECK_FALSE(revisit_slip::accept({}, {}, 0.0).accepted);

    // the limits themselves: a gain of 0.15 and an offset of 0.3 m
    CHECK(revisit_slip::accept(segment(0.9, 0.74), at(110), 0.0).accepted);
    CHECK_FALSE(revisit_slip::accept(segment(0.9, 0.76), at(110), 0.0).accepted);
    CHECK(revisit_slip::accept({ 7, tracked(true, peak(93, 0.9, 0.1), 0.3) }, at(93), 0.0).accepted);
    CHECK(revisit_slip::accept({ 7, tracked(true, peak(87, 0.9, 0.1), 0.3) }, at(87), 0.0).accepted);
    CHECK_FALSE(revisit_slip::accept({ 7, tracked(true, peak(88, 0.9, 0.1), 0.3) }, at(88), 0.0).accepted);
}

TEST_CASE("revisit slip: the blocks within the map end at the last one that fits it at some offset")
{
    const revisit_slip::TrackedBlock fits = tracked(true, peak(30, 0.4, 0.1)), fits_nowhere = tracked(false, peak(30, 0.39, 0.1));

    CHECK(revisit_slip::blocks_within_map({ fits, fits, fits_nowhere, fits_nowhere }) == 2);
    CHECK(revisit_slip::blocks_within_map({ fits, fits_nowhere, fits }) == 3);
    CHECK(revisit_slip::blocks_within_map({ fits_nowhere, fits_nowhere }) == 0);
    CHECK(revisit_slip::blocks_within_map({ fits, tracked(true, {}) }) == 1);
    CHECK(revisit_slip::blocks_within_map({}) == 0);
}

TEST_CASE("revisit slip: blocks after the last one within the map keep its offset")
{
    // without support along the axis the tracker follows even a faint peak
    const revisit_slip::TrackedBlock faint_125 = tracked(true, peak(125, 0.3, 0.1)), faint_130 = tracked(true, peak(130, 0.3, 0.1));
    const std::vector<revisit_slip::TrackedBlock> blocks{ tracked(true, peak(110)), tracked(true, peak(110)), faint_125, faint_130 };
    REQUIRE(revisit_slip::track_offsets(blocks) == std::vector<int>{ 110, 110, 125, 130 });

    CHECK(revisit_slip::segment_offsets(blocks) == std::vector<int>{ 110, 110, 110, 110 });
    // a faint block before the last one within the map is tracked like any other
    CHECK(
        revisit_slip::segment_offsets({ tracked(true, peak(110)), faint_125, tracked(true, peak(112)) }) ==
        std::vector<int>{ 110, 125, 112 });

    // no block within the map: nothing to follow
    CHECK(revisit_slip::segment_offsets({ faint_125, faint_130 }) == std::vector<int>{ 90, 90 });
    CHECK(revisit_slip::segment_offsets({}).empty());
    CHECK(revisit_slip::segment_offsets({ tracked(true, peak(110)), tracked(true, {}) }).empty());
}

TEST_CASE("revisit slip: blocks at the end of a segment that fit the map at no offset are not judged")
{
    // +2 m pinned by seven blocks, then three blocks of a place the map does not hold
    std::vector<revisit_slip::TrackedBlock> blocks(7, tracked(true, peak(110, 0.9, 0.1), 0.3));
    blocks.insert(blocks.end(), 3, tracked(false, peak(110, 0.2, 0.1), 0.1));
    const std::vector<int> states(10, 110);

    const revisit_slip::Acceptance left = revisit_slip::accept(blocks, states, 0.0);
    CHECK(left.accepted);
    CHECK(left.fit == doctest::Approx(0.9));
    CHECK(left.gain == doctest::Approx(0.6));
    CHECK(left.contrast == doctest::Approx(0.8));
    CHECK(left.degenerate_blocks == 7);

    // the offset is the one of the last block judged
    std::vector<int> drifting = states;
    drifting[8] = drifting[9] = 150;
    CHECK(revisit_slip::accept(blocks, drifting, 3.0).net_advance == doctest::Approx(5.0));

    // a block that fits the map somewhere is judged, at its own offset: the limit is a best fit of 0.4
    blocks[8] = blocks[9] = tracked(false, peak(60, 0.4, 0.0), 0.0);
    const revisit_slip::Acceptance elsewhere = revisit_slip::accept(blocks, states, 0.0);
    CHECK_FALSE(elsewhere.accepted);
    CHECK(elsewhere.fit == doctest::Approx(0.2 / 3.0));
    blocks[8] = blocks[9] = tracked(false, peak(60, 0.39, 0.0), 0.0);
    CHECK(revisit_slip::accept(blocks, states, 0.0).accepted);

    // no block fits the map: nothing is judged
    const revisit_slip::Acceptance none =
        revisit_slip::accept({ 7, tracked(true, peak(110, 0.39, 0.1), 0.1) }, std::vector<int>(7, 110), 0.0);
    CHECK_FALSE(none.accepted);
    CHECK(none.fit == 0.0);
    CHECK(none.gain == 0.0);
    CHECK(none.contrast == 0.0);
    CHECK(none.degenerate_blocks == 7);
}

TEST_CASE("revisit slip: an offset must be pinned from the far side")
{
    // the fit stays as good further from zero: the scan was only pulled back into a uniform stretch of the old map
    std::vector<double> forward(revisit_slip::kOffsetStates, 0.1), backward(revisit_slip::kOffsetStates, 0.1);
    std::fill(forward.begin() + 110, forward.end(), 0.9);
    std::fill(backward.begin(), backward.begin() + 71, 0.9);
    const std::vector<int> at_110(7, 110), at_70(7, 70);

    const revisit_slip::Acceptance pulled = revisit_slip::accept({ 7, tracked(true, forward, 0.3) }, at_110, 0.0);
    CHECK_FALSE(pulled.accepted);
    CHECK(pulled.contrast == doctest::Approx(0.0));
    CHECK_FALSE(revisit_slip::accept({ 7, tracked(true, backward, 0.3) }, at_70, 0.0).accepted);

    // a plateau toward zero does not matter: the far side is what pins the offset
    CHECK(revisit_slip::accept({ 7, tracked(true, backward, 0.3) }, at_110, 0.0).contrast == doctest::Approx(0.0));
    std::vector<double> near_side(revisit_slip::kOffsetStates, 0.1);
    std::fill(near_side.begin() + 90, near_side.begin() + 111, 0.9);
    CHECK(revisit_slip::accept({ 7, tracked(true, near_side, 0.3) }, at_110, 0.0).accepted);

    // a peak narrower than 1 m is enough, one 1 m wide is not
    std::vector<double> narrow(revisit_slip::kOffsetStates, 0.1), wide(revisit_slip::kOffsetStates, 0.1);
    std::fill(narrow.begin() + 110, narrow.begin() + 120, 0.9);
    std::fill(wide.begin() + 110, wide.begin() + 121, 0.9);
    CHECK(revisit_slip::accept({ 7, tracked(true, narrow, 0.3) }, at_110, 0.0).accepted);
    CHECK_FALSE(revisit_slip::accept({ 7, tracked(true, wide, 0.3) }, at_110, 0.0).accepted);

    // closer than 1 m to the end of the offset range the far side cannot be checked
    CHECK(revisit_slip::accept({ 7, tracked(true, peak(10, 0.9, 0.1), 0.3) }, std::vector<int>(7, 10), 0.0).accepted);
    CHECK_FALSE(revisit_slip::accept({ 7, tracked(true, peak(9, 0.9, 0.1), 0.3) }, std::vector<int>(7, 9), 0.0).accepted);
    CHECK(revisit_slip::accept({ 7, tracked(true, peak(170, 0.9, 0.1), 0.3) }, std::vector<int>(7, 170), 0.0).accepted);
    CHECK_FALSE(revisit_slip::accept({ 7, tracked(true, peak(171, 0.9, 0.1), 0.3) }, std::vector<int>(7, 171), 0.0).accepted);
}

TEST_CASE("revisit slip: a correction that only undoes the advance of the odometry is not accepted")
{
    const std::vector<revisit_slip::TrackedBlock> blocks(7, tracked(true, peak(110, 0.9, 0.1), 0.3)); // offset +2 m
    const std::vector<int> states(7, 110);

    const revisit_slip::Acceptance behind = revisit_slip::accept(blocks, states, 3.0); // the odometry fell behind
    CHECK(behind.accepted);
    CHECK(behind.net_advance == doctest::Approx(5.0));

    const revisit_slip::Acceptance back = revisit_slip::accept(blocks, states, -2.0); // back where the segment opened
    CHECK_FALSE(back.accepted);
    CHECK(back.net_advance == doctest::Approx(0.0));

    // at least half of the offset must remain as motion along the axis, either way
    CHECK(revisit_slip::accept(blocks, states, -0.9).accepted);
    CHECK_FALSE(revisit_slip::accept(blocks, states, -1.1).accepted);
    CHECK_FALSE(revisit_slip::accept(blocks, states, -2.9).accepted);
    CHECK(revisit_slip::accept(blocks, states, -3.1).accepted);
}

TEST_CASE("revisit slip: correction is interpolated between blocks")
{
    const std::vector<double> times = { 10.0, 20.0, 30.0 };
    const std::vector<Eigen::Vector3d> corrections = { kZero, Eigen::Vector3d::UnitX(), Eigen::Vector3d::UnitX() };

    CHECK(revisit_slip::interpolate_correction(times, corrections, 5.0).isZero());
    CHECK(revisit_slip::interpolate_correction(times, corrections, 15.0).isApprox(Eigen::Vector3d(0.5, 0.0, 0.0)));
    CHECK(revisit_slip::interpolate_correction(times, corrections, 25.0).isApprox(Eigen::Vector3d::UnitX()));
    CHECK(revisit_slip::interpolate_correction(times, corrections, 40.0).isApprox(Eigen::Vector3d::UnitX()));
    CHECK(revisit_slip::interpolate_correction({}, {}, 15.0).isZero());
}

TEST_CASE("revisit slip: corrections move positions only")
{
    Eigen::Affine3d pose = Eigen::Affine3d::Identity();
    pose.linear() = Eigen::AngleAxisd(0.7, Eigen::Vector3d(1.0, 2.0, 3.0).normalized()).toRotationMatrix();
    pose.translation() = Eigen::Vector3d(4.0, 5.0, 6.0);
    std::vector<WorkerData> worker_data(2);
    worker_data[0].intermediate_trajectory = { pose, pose };
    worker_data[0].intermediate_trajectory_timestamps = { { 12.0, 0.0 }, { 18.0, 0.0 } };
    worker_data[1].intermediate_trajectory = { pose, pose };
    worker_data[1].intermediate_trajectory_timestamps = { { 22.0, 0.0 }, { 35.0, 0.0 } };

    revisit_slip::apply_corrections(worker_data, { 10.0, 20.0, 30.0 }, { kZero, Eigen::Vector3d::UnitX(), Eigen::Vector3d::UnitX() });

    const double expected[] = { 0.2, 0.8, 1.0, 1.0 };
    for (int i = 0; i < 4; i++)
    {
        const Eigen::Affine3d& node = worker_data[i / 2].intermediate_trajectory[i % 2];
        CHECK(node.translation().isApprox(pose.translation() + expected[i] * Eigen::Vector3d::UnitX()));
        CHECK(node.linear() == pose.linear());
    }
}

TEST_CASE("revisit slip: a window without timestamps moves with the node before it")
{
    Eigen::Affine3d pose = Eigen::Affine3d::Identity();
    pose.translation() = Eigen::Vector3d(4.0, 5.0, 6.0);
    std::vector<WorkerData> worker_data(4);
    for (WorkerData& wd : worker_data)
        wd.intermediate_trajectory = { pose, pose };
    worker_data[1].intermediate_trajectory_timestamps = { { 12.0, 0.0 }, { 18.0, 0.0 } };
    worker_data[3].intermediate_trajectory_timestamps = { { 22.0, 0.0 }, { 35.0, 0.0 } };

    revisit_slip::apply_corrections(
        worker_data, { 10.0, 20.0, 30.0 }, { 0.5 * Eigen::Vector3d::UnitX(), Eigen::Vector3d::UnitX(), Eigen::Vector3d::UnitX() });

    // the first window has no node before it: it takes the correction of the first block
    const double expected[] = { 0.5, 0.5, 0.6, 0.9, 0.9, 0.9, 1.0, 1.0 };
    for (int i = 0; i < 8; i++)
        CHECK(
            worker_data[i / 2].intermediate_trajectory[i % 2].translation().isApprox(
                pose.translation() + expected[i] * Eigen::Vector3d::UnitX()));

    std::vector<WorkerData> no_blocks(1);
    no_blocks[0].intermediate_trajectory = { pose };
    revisit_slip::apply_corrections(no_blocks, {}, {});
    CHECK(no_blocks[0].intermediate_trajectory[0].matrix() == pose.matrix());
}

namespace
{
    // A square shaft with rungs between two chambers, tilted along kAxis. s is the position along the axis: lower chamber
    // from -4 to 0, shaft from 0 to 14, upper chamber from 14 to 18.
    Cloud shaft_scene()
    {
        Cloud scene;
        add_box(scene, -4.0 * kAxis - 2.0 * kU - 2.0 * kW, kAxis, kU, kW, 4.0, 4.0, 4.0);
        add_box(scene, 14.0 * kAxis - 2.0 * kU - 2.0 * kW, kAxis, kU, kW, 4.0, 4.0, 4.0);
        add_shaft(scene, kZero, kAxis, kU, kW, 14.0, 1.0);
        for (const double s : { 0.7, 1.9, 2.6, 4.1, 5.0, 6.4, 7.1, 8.6, 9.3, 10.8, 11.7, 13.2 })
            add_plane(scene, s * kAxis - 0.5 * kU + 0.3 * kW, kU, kW, 1.0, 0.2);
        // the walls across kU would lie exactly on voxel boundaries (y = +-0.5, +-2): move the scene off them
        return moved(scene, { 0.013, 0.037, 0.021 });
    }

    constexpr double kSlip = 5.4;

    // What a scanner at true_s along the axis of the scene sees within 5 m, placed where the odometry reports it.
    revisit_slip::Block shaft_block(const Cloud& scene, double true_s, double reported_s, double time)
    {
        revisit_slip::Block block;
        block.origin = reported_s * kAxis;
        block.time = time;
        const Eigen::Vector3d true_position = true_s * kAxis;
        for (const Eigen::Vector3d& p : scene)
            if ((p - true_position).norm() < 5.0)
                block.points.push_back(p - true_position + block.origin);
        return block;
    }

    // Down from the upper chamber to the lower one (blocks 0-18) and back up (19-36), 1 m per block. On the way back the
    // reported position advances only 0.1 m per block while the scanner is between s = 2 and s = 8: it falls kSlip behind.
    const std::vector<revisit_slip::Block>& shaft_blocks()
    {
        static const std::vector<revisit_slip::Block> blocks = []
        {
            const Cloud scene = shaft_scene();
            std::vector<double> true_s;
            for (int s = 16; s >= -2; s--)
                true_s.push_back(s);
            for (int s = -1; s <= 16; s++)
                true_s.push_back(s);

            std::vector<revisit_slip::Block> result;
            double reported_s = true_s[0];
            for (size_t k = 0; k < true_s.size(); k++)
            {
                if (k > 0)
                    reported_s += k > 18 && true_s[k] > 2.0 && true_s[k] <= 8.0 ? 0.1 : true_s[k] - true_s[k - 1];
                result.push_back(shaft_block(scene, true_s[k], reported_s, static_cast<double>(k)));
            }
            return result;
        }();
        return blocks;
    }

    revisit_slip::RevisitSlipCorrection run_blocks(size_t count)
    {
        revisit_slip::RevisitSlipCorrection correction;
        for (size_t k = 0; k < count; k++)
            correction.add_block(shaft_blocks()[k]);
        correction.finish();
        return correction;
    }
} // namespace

TEST_CASE("revisit slip: slip on the way back through a shaft is corrected")
{
    const revisit_slip::RevisitSlipCorrection correction = run_blocks(37);

    std::vector<revisit_slip::Segment> applied;
    for (const revisit_slip::Segment& segment : correction.segments())
        if (segment.applied)
            applied.push_back(segment);
    REQUIRE(applied.size() == 1);
    CHECK(std::abs(applied[0].axis.dot(kAxis)) > 0.98);
    CHECK((applied[0].final_offset * applied[0].axis - kSlip * kAxis).norm() <= 0.3);
    CHECK(applied[0].degenerate_blocks >= revisit_slip::kAcceptMinDegenerateBlocks);
    const Eigen::Vector3d reported = shaft_blocks()[applied[0].last_block].origin - shaft_blocks()[applied[0].first_block].origin;
    CHECK(applied[0].advance == doctest::Approx(reported.dot(applied[0].axis)));
    CHECK(applied[0].advance > 1.0);

    REQUIRE(correction.corrections().size() == 37);
    for (int k = 0; k <= 24; k++)
        CHECK(correction.corrections()[k].isZero());
    CHECK((correction.corrections()[36] - kSlip * kAxis).norm() <= 0.3);
    CHECK(correction.corrections()[33] == correction.corrections()[36]);
}

TEST_CASE("revisit slip: a slip is corrected when the scanner then leaves what the map holds")
{
    // Back up the shaft until two blocks have the upper chamber in view again (30 and 31), then on through a passage
    // never seen before, where the recording ends. The blocks in the passage fit the map at no offset.
    const size_t back = 31;
    revisit_slip::RevisitSlipCorrection correction;
    for (size_t k = 0; k <= back; k++)
        correction.add_block(shaft_blocks()[k]);
    Cloud passage;
    add_shaft(passage, -6.0 * kAxis, kAxis, (kU + kW).normalized(), (kW - kU).normalized(), 12.0, 2.0);
    for (size_t k = back + 1; k <= back + 3; k++)
    {
        revisit_slip::Block block;
        block.origin = shaft_blocks()[back].origin + static_cast<double>(k - back) * kAxis;
        block.time = static_cast<double>(k);
        block.points = moved(passage, block.origin);
        correction.add_block(block);
    }
    correction.finish();

    REQUIRE_FALSE(correction.segments().empty());
    const revisit_slip::Segment& last = correction.segments().back();
    CHECK(last.first_block == 25);
    CHECK(last.last_block == static_cast<int>(back) + 3);
    CHECK(last.applied);
    CHECK((last.final_offset * last.axis - kSlip * kAxis).norm() <= 0.3);
    REQUIRE(correction.corrections().size() == back + 4);
    CHECK((correction.corrections()[back] - kSlip * kAxis).norm() <= 0.3);
    CHECK(correction.corrections()[back + 3] == correction.corrections()[back]);
}

TEST_CASE("revisit slip: a correction back to where the segment opened is left alone")
{
    // Down the shaft and up again to s = 5, where the segment opens. The scans then go on to s = 7 and come back to
    // s = 4, but the reported position keeps climbing for two more blocks. The fit asks to take nearly all of the reported
    // advance back; a scan pulled back to the old map looks the same, so the trajectory is left as it is.
    const Cloud scene = shaft_scene();
    revisit_slip::RevisitSlipCorrection correction;
    int k = 0;
    for (int s = 16; s >= -2; s--)
        correction.add_block(shaft_block(scene, s, s, k++));
    for (int s = -1; s <= 4; s++)
        correction.add_block(shaft_block(scene, s, s, k++));
    const double true_s[] = { 5.0, 6.0, 7.0, 6.0, 5.0, 4.0, 4.0, 4.0 };
    const double reported_s[] = { 5.0, 6.0, 7.0, 8.0, 9.0, 8.0, 8.0, 8.0 };
    for (int i = 0; i < 8; i++)
        correction.add_block(shaft_block(scene, true_s[i], reported_s[i], k++));
    correction.finish();

    REQUIRE_FALSE(correction.segments().empty());
    const revisit_slip::Segment& last = correction.segments().back();
    CHECK(last.final_offset == doctest::Approx(-4.0).epsilon(0.08));
    CHECK(last.advance == doctest::Approx(3.0).epsilon(0.05));
    CHECK(last.fit >= revisit_slip::kAcceptFit);
    CHECK(last.gain >= revisit_slip::kAcceptGain);
    CHECK(last.contrast >= revisit_slip::kAcceptContrast);
    CHECK(last.degenerate_blocks >= revisit_slip::kAcceptMinDegenerateBlocks);
    CHECK_FALSE(last.applied);
    for (const Eigen::Vector3d& c : correction.corrections())
        CHECK(c.isZero());
}

TEST_CASE("revisit slip: a first pass is left alone")
{
    const revisit_slip::RevisitSlipCorrection correction = run_blocks(19);

    for (const revisit_slip::Segment& segment : correction.segments())
        CHECK_FALSE(segment.applied);
    for (const Eigen::Vector3d& c : correction.corrections())
        CHECK(c.isZero());
}

namespace
{
    // A first pass with exact positions through a shaft without rungs between two chambers: from s = -2 to last_s, step per
    // block. Returns the corrections found.
    revisit_slip::RevisitSlipCorrection first_pass(double shaft_length, double step, double last_s)
    {
        Cloud scene;
        add_box(scene, -4.0 * kAxis - 2.0 * kU - 2.0 * kW, kAxis, kU, kW, 4.0, 4.0, 4.0);
        add_box(scene, shaft_length * kAxis - 2.0 * kU - 2.0 * kW, kAxis, kU, kW, 4.0, 4.0, 4.0);
        add_shaft(scene, kZero, kAxis, kU, kW, shaft_length, 1.0);
        scene = moved(scene, { 0.013, 0.037, 0.021 });

        revisit_slip::RevisitSlipCorrection correction;
        int k = 0;
        for (double s = -2.0; s <= last_s + 1e-9; s += step, k++)
        {
            revisit_slip::Block block;
            block.origin = s * kAxis;
            block.time = k;
            for (const Eigen::Vector3d& p : scene)
                if ((p - block.origin).norm() < 5.0)
                    block.points.push_back(p);
            correction.add_block(block);
        }
        correction.finish();
        return correction;
    }
} // namespace

TEST_CASE("revisit slip: a slow first pass through a uniform shaft is left alone")
{
    // slow enough that the map of a few blocks ago still covers the place, so a segment opens without any revisit
    for (const revisit_slip::RevisitSlipCorrection& correction : { first_pass(14.0, 0.5, 16.0), first_pass(20.0, 0.25, 15.0) })
    {
        CHECK_FALSE(correction.segments().empty());
        for (const revisit_slip::Segment& segment : correction.segments())
            CHECK_FALSE(segment.applied);
        CHECK(
            std::all_of(
                correction.corrections().begin(),
                correction.corrections().end(),
                [](const Eigen::Vector3d& c)
                {
                    return c.isZero();
                }));
    }
}

TEST_CASE("revisit slip: a block without support in a place never seen opens no segment")
{
    // 2 m per block: the map of four blocks ago covers a fifth of what the scanner sees
    CHECK(first_pass(30.0, 2.0, 20.0).segments().empty());
}

TEST_CASE("revisit slip: every voxel of a block enters the map four blocks later")
{
    revisit_slip::RevisitSlipCorrection correction;
    revisit_slip::Block block;
    block.points = { { 0.02, 0.02, 0.02 }, { 1.02, 0.02, 0.02 }, { 1.03, 0.02, 0.02 }, { 2.02, 0.02, 0.02 } };
    correction.add_block(block);
    for (int k = 1; k <= 3; k++)
    {
        correction.add_block({});
        CHECK(correction.map_voxels() == 0);
    }
    correction.add_block({});
    CHECK(correction.map_voxels() == 3);
}

TEST_CASE("revisit slip: the map waits while a segment is open")
{
    revisit_slip::RevisitSlipCorrection correction;
    std::vector<size_t> voxels;
    for (size_t k = 0; k <= 28; k++)
    {
        correction.add_block(shaft_blocks()[k]);
        voxels.push_back(correction.map_voxels());
    }
    CHECK(voxels[28] == voxels[25]); // the segment of the way back opened at block 25

    correction.finish();
    CHECK(correction.map_voxels() > voxels[28]);
}

TEST_CASE("revisit slip: corrected blocks do not enter the map twice")
{
    // the whole walk, then five more blocks standing in the upper chamber so that the blocks after the segment enter too
    revisit_slip::RevisitSlipCorrection correction;
    revisit_slip::OccupancyMap scene, uncorrected;
    scene.insert(shaft_scene(), kZero);
    for (const revisit_slip::Block& block : shaft_blocks())
    {
        correction.add_block(block);
        uncorrected.insert(block.points, kZero);
    }
    for (int k = 0; k < 5; k++)
        correction.add_block(shaft_blocks().back());
    correction.finish();

    // once corrected, the blocks of the way back lie on the scene again; left where the odometry put them, the rungs and
    // the upper chamber would be in the map a second time, 5.4 m lower
    REQUIRE(uncorrected.size() > scene.size() + scene.size() / 2);
    CHECK(correction.map_voxels() < scene.size() + (uncorrected.size() - scene.size()) / 2);
}

TEST_CASE("revisit slip: a recording ending inside a segment")
{
    const revisit_slip::RevisitSlipCorrection correction = run_blocks(32);

    CHECK(correction.corrections().size() == 32);
    CHECK(correction.times().size() == 32);
    REQUIRE_FALSE(correction.segments().empty());
    CHECK(correction.segments().back().last_block == 31);
}

TEST_CASE("revisit slip: empty blocks")
{
    revisit_slip::RevisitSlipCorrection correction;
    for (int k = 0; k < 6; k++)
        correction.add_block({});
    correction.finish();

    CHECK(correction.segments().empty());
    REQUIRE(correction.corrections().size() == 6);
    for (const Eigen::Vector3d& c : correction.corrections())
        CHECK(c.isZero());
}

namespace
{
    // Windows of two nodes standing in the 3 m room, their points cached in files the way step 1 keeps them.
    struct CachedRoom
    {
        std::filesystem::path directory;
        std::vector<WorkerData> worker_data;

        explicit CachedRoom(int windows)
        {
            directory = std::filesystem::temp_directory_path() / "hdmapping_test_revisit_slip";
            std::filesystem::remove_all(directory);
            std::filesystem::create_directories(directory);
            Cloud room;
            add_box(room, kCorner, Eigen::Vector3d::UnitX(), Eigen::Vector3d::UnitY(), Eigen::Vector3d::UnitZ(), 3.0, 3.0, 3.0);
            for (int i = 0; i < windows; i++)
            {
                Eigen::Affine3d pose = Eigen::Affine3d::Identity();
                pose.linear() = Eigen::AngleAxisd(0.1 * i, Eigen::Vector3d::UnitZ()).toRotationMatrix();
                pose.translation() = Eigen::Vector3d(1.4 + 0.05 * i, 1.5, 1.5);
                std::vector<Point3Di> points;
                for (const Eigen::Vector3d& p : room)
                {
                    Point3Di point{};
                    point.point = pose.inverse() * p;
                    point.index_pose = 0;
                    points.push_back(point);
                }
                WorkerData wd;
                wd.intermediate_trajectory = { pose, pose };
                wd.intermediate_trajectory_timestamps = { { i, 0.0 }, { i + 0.5, 0.0 } };
                wd.intermediate_points_cache_file_name = directory / ("window_" + std::to_string(i) + ".bin");
                REQUIRE(save_vector_data(wd.intermediate_points_cache_file_name.string(), points));
                worker_data.push_back(wd);
            }
        }
        ~CachedRoom()
        {
            std::filesystem::remove_all(directory);
        }
    };

    void check_unchanged(const std::vector<WorkerData>& now, const std::vector<WorkerData>& before)
    {
        REQUIRE(now.size() == before.size());
        for (size_t i = 0; i < now.size(); i++)
        {
            REQUIRE(now[i].intermediate_trajectory.size() == before[i].intermediate_trajectory.size());
            for (size_t k = 0; k < now[i].intermediate_trajectory.size(); k++)
                CHECK(now[i].intermediate_trajectory[k].matrix() == before[i].intermediate_trajectory[k].matrix());
        }
    }
} // namespace

namespace
{
    // The blocks of the shaft scene as step 1 keeps them: one window of two nodes per block, the points cached in files in
    // the frame of their node.
    struct CachedShaft
    {
        std::filesystem::path directory;
        std::vector<WorkerData> worker_data;

        CachedShaft()
        {
            directory = std::filesystem::temp_directory_path() / "hdmapping_test_revisit_slip_shaft";
            std::filesystem::remove_all(directory);
            std::filesystem::create_directories(directory);
            for (size_t k = 0; k < shaft_blocks().size(); k++)
            {
                const revisit_slip::Block& block = shaft_blocks()[k];
                Eigen::Affine3d first = Eigen::Affine3d::Identity(), second = Eigen::Affine3d::Identity();
                first.linear() = Eigen::AngleAxisd(0.3 * static_cast<double>(k), Eigen::Vector3d::UnitZ()).toRotationMatrix();
                second.linear() = Eigen::AngleAxisd(0.3 * static_cast<double>(k) + 0.1, Eigen::Vector3d::UnitY()).toRotationMatrix();
                first.translation() = block.origin;
                second.translation() = block.origin;
                std::vector<Point3Di> points;
                for (size_t i = 0; i < block.points.size(); i++)
                {
                    Point3Di point{};
                    point.index_pose = static_cast<int>(i % 2);
                    point.point = (i % 2 == 0 ? first : second).inverse() * block.points[i];
                    points.push_back(point);
                }
                WorkerData wd;
                wd.intermediate_trajectory = { first, second };
                wd.intermediate_trajectory_timestamps = { { static_cast<double>(k), 0.0 }, { static_cast<double>(k) + 0.5, 0.0 } };
                wd.intermediate_points_cache_file_name = directory / ("window_" + std::to_string(k) + ".bin");
                REQUIRE(save_vector_data(wd.intermediate_points_cache_file_name.string(), points));
                worker_data.push_back(wd);
            }
        }
        ~CachedShaft()
        {
            std::filesystem::remove_all(directory);
        }
    };
} // namespace

TEST_CASE("revisit slip: the nodes of step 1 are moved by the slip")
{
    CachedShaft shaft;
    const std::vector<WorkerData> before = shaft.worker_data;

    const std::vector<revisit_slip::Segment> segments = revisit_slip::correct_revisit_slip(shaft.worker_data, 1.0);

    CHECK(
        std::count_if(
            segments.begin(),
            segments.end(),
            [](const revisit_slip::Segment& segment)
            {
                return segment.applied;
            }) == 1);
    REQUIRE(shaft.worker_data.size() == 37);
    for (size_t i = 0; i < 37; i++)
        for (size_t k = 0; k < 2; k++)
        {
            const Eigen::Vector3d moved_by =
                shaft.worker_data[i].intermediate_trajectory[k].translation() - before[i].intermediate_trajectory[k].translation();
            CHECK(shaft.worker_data[i].intermediate_trajectory[k].linear() == before[i].intermediate_trajectory[k].linear());
            if (i <= 23) // the correction of block 25 already reaches the second node of window 24
                CHECK(moved_by.isZero());
            if (i >= 33)
                CHECK((moved_by - kSlip * kAxis).norm() <= 0.3);
        }
    // inside the segment the correction grows from node to node
    const Eigen::Vector3d at_27 =
        shaft.worker_data[27].intermediate_trajectory[0].translation() - before[27].intermediate_trajectory[0].translation();
    const Eigen::Vector3d at_28 =
        shaft.worker_data[28].intermediate_trajectory[0].translation() - before[28].intermediate_trajectory[0].translation();
    CHECK(at_27.dot(kAxis) > 0.5);
    CHECK(at_28.dot(kAxis) > at_27.dot(kAxis) + 0.3);
}

namespace
{
    // Windows that start at the given times; a negative time stands for a window without timestamps.
    std::vector<WorkerData> windows_at(const std::vector<double>& times)
    {
        std::vector<WorkerData> worker_data(times.size());
        for (size_t i = 0; i < times.size(); i++)
            if (times[i] >= 0.0)
                worker_data[i].intermediate_trajectory_timestamps = { { times[i], 0.0 }, { times[i] + 0.05, 0.0 } };
        return worker_data;
    }
} // namespace

TEST_CASE("revisit slip: a block takes the windows that start within its length of its first one")
{
    std::vector<double> times;
    for (int i = 0; i < 120; i++)
        times.push_back(1000.0 + 0.125 * i);

    CHECK(revisit_slip::block_starts(windows_at(times), 5.0) == std::vector<size_t>{ 0, 40, 80 });
    CHECK(revisit_slip::block_starts(windows_at(times), 2.5) == std::vector<size_t>{ 0, 20, 40, 60, 80, 100 });
}

TEST_CASE("revisit slip: skipped windows and gaps do not lengthen a block")
{
    // nothing between 1 s and 4.5 s, nothing between 5.5 s and 20 s
    CHECK(revisit_slip::block_starts(windows_at({ 0.0, 0.5, 1.0, 4.5, 5.0, 5.5, 20.0, 20.5 }), 5.0) == std::vector<size_t>{ 0, 4, 6 });
}

TEST_CASE("revisit slip: a window without timestamps stays in the block before it")
{
    CHECK(revisit_slip::block_starts(windows_at({ 0.0, -1.0, 3.0, -1.0, 6.0, -1.0 }), 5.0) == std::vector<size_t>{ 0, 4 });
    // the first block is timed from the first window that has timestamps
    CHECK(revisit_slip::block_starts(windows_at({ -1.0, -1.0, 7.0, 9.0, 12.0 }), 5.0) == std::vector<size_t>{ 0, 4 });
    CHECK(revisit_slip::block_starts(windows_at({ -1.0, -1.0 }), 5.0) == std::vector<size_t>{ 0 });
}

TEST_CASE("revisit slip: no windows or no block length give no blocks")
{
    CHECK(revisit_slip::block_starts({}, 5.0).empty());
    CHECK(revisit_slip::block_starts(windows_at({ 0.0, 1.0 }), 0.0).empty());
    CHECK(revisit_slip::block_starts(windows_at({ 0.0, 1.0 }), -1.0).empty());
}

TEST_CASE("revisit slip: the windows of step 1 are grouped into blocks by time")
{
    CachedShaft shaft;

    // windows one second apart, two per block: 19 blocks instead of 37
    const std::vector<revisit_slip::Segment> segments = revisit_slip::correct_revisit_slip(shaft.worker_data, 2.0);

    REQUIRE_FALSE(segments.empty());
    for (const revisit_slip::Segment& segment : segments)
        CHECK(segment.last_block <= 18);
}

TEST_CASE("revisit slip: points closer than 0.4 m or further than 6 m from the scanner are not used")
{
    CHECK_FALSE(revisit_slip::in_range(Eigen::Vector3d(0.39, 0.0, 0.0)));
    CHECK(revisit_slip::in_range(Eigen::Vector3d(0.0, 0.41, 0.0)));
    CHECK(revisit_slip::in_range(Eigen::Vector3d(0.0, 0.0, -5.99)));
    CHECK_FALSE(revisit_slip::in_range(Eigen::Vector3d(3.5, 3.5, 3.5))); // 6.06 m
    CHECK_FALSE(revisit_slip::in_range(kZero));
}

TEST_CASE("revisit slip: a point that is not finite is not used")
{
    const double nan = std::numeric_limits<double>::quiet_NaN();
    CHECK_FALSE(revisit_slip::in_range(Eigen::Vector3d(nan, 1.0, 1.0)));
    CHECK_FALSE(revisit_slip::in_range(Eigen::Vector3d(1.0, 1.0, nan)));
    CHECK_FALSE(revisit_slip::in_range(Eigen::Vector3d(1.0, std::numeric_limits<double>::infinity(), 1.0)));
}

TEST_CASE("revisit slip: a room without revisit is left unchanged")
{
    CachedRoom room(6);
    const std::vector<WorkerData> before = room.worker_data;

    const std::vector<revisit_slip::Segment> segments = revisit_slip::correct_revisit_slip(room.worker_data, 1.0);

    for (const revisit_slip::Segment& segment : segments)
        CHECK_FALSE(segment.applied);
    check_unchanged(room.worker_data, before);
}

TEST_CASE("revisit slip: unreadable windows are skipped")
{
    CachedRoom room(6);
    room.worker_data[2].intermediate_points_cache_file_name = room.directory / "missing.bin";
    room.worker_data[3].intermediate_trajectory.clear();
    room.worker_data[3].intermediate_trajectory_timestamps.clear();
    std::vector<Point3Di> points;
    REQUIRE(load_vector_data(room.worker_data[4].intermediate_points_cache_file_name.string(), points));
    points[0].index_pose = 99;
    points[1].index_pose = -1;
    REQUIRE(save_vector_data(room.worker_data[4].intermediate_points_cache_file_name.string(), points));
    const std::vector<WorkerData> before = room.worker_data;

    revisit_slip::correct_revisit_slip(room.worker_data, 2.0);

    check_unchanged(room.worker_data, before);
    CHECK(revisit_slip::correct_revisit_slip(room.worker_data, 0.0).empty());
    std::vector<WorkerData> none;
    CHECK(revisit_slip::correct_revisit_slip(none, 5.0).empty());
}
