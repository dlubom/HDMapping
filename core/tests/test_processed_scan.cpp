#include <doctest.h>

#include <Core/export_laz.h>

#include <chrono>
#include <filesystem>

TEST_CASE("Separate global scan export handles LAZ points without extra bytes")
{
    namespace fs = std::filesystem;
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    const auto dir = fs::temp_directory_path() / ("hdmapping_scan_" + std::to_string(stamp));
    REQUIRE(fs::create_directory(dir));
    const auto input = dir / "scan.laz";
    const auto output = dir / "scan_processed.laz";
    Session session;
    auto& clouds = session.point_clouds_container;
    SUBCASE("Local scan")
    {
        REQUIRE(exportLaz(input.string(), { { 1, 2, 3 } }, { 42 }, { 1.25 }));
    }
    SUBCASE("Scan recentered on import")
    {
        // The LAS header offset can differ from both the import and export offsets.
        REQUIRE(exportLaz(input.string(), { { 6, 12, 18 } }, { 42 }, { 1.25 }, 5, 10, 15));
        clouds.offset = Eigen::Vector3d(10, 20, 30);
    }
    REQUIRE(clouds.load_whu_tls({ input.string() }, false, 0.1, 0.1, 0.1, false, false));
    REQUIRE(clouds.point_clouds.size() == 1);
    auto& source = clouds.point_clouds.front();
    source.m_pose.linear() << 0, -1, 0, 1, 0, 0, 0, 0, 1;
    source.m_pose.translation() = Eigen::Vector3d(20, 30, 40);
    clouds.offset = Eigen::Vector3d(100, 200, 300);

    const auto merged = dir / "merged.laz";
    REQUIRE(save_all_to_las(session, merged.string(), false, true));
    PointCloud reference;
    REQUIRE(reference.load_pc(merged.string(), false));
    REQUIRE(reference.points_local.size() == 1);
    CHECK(reference.points_local.front().isApprox(Eigen::Vector3d(118, 231, 343)));

    save_processed_pc(input, output, source.m_pose, clouds.offset, false, 0, source.load_offset);
    PointCloud scan;
    REQUIRE(scan.load_pc(output.string(), false));
    REQUIRE(scan.points_local.size() == 1);
    CAPTURE(scan.points_local.front().transpose());
    CHECK(scan.points_local.front().isApprox(reference.points_local.front()));
    CHECK(scan.intensities == std::vector<unsigned short>{ 42 });
    CHECK(scan.timestamps == std::vector<double>{ 1.25e9 });
    fs::remove_all(dir);
}

TEST_CASE("Separate export uses the origin of the saved session scan")
{
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    const auto dir = fs::temp_directory_path() / ("hdmapping_saved_scan_" + std::to_string(stamp));
    REQUIRE(fs::create_directory(dir));
    const auto input = dir / "source.laz";
    REQUIRE(exportLaz(input.string(), { { 10, 20, 30 }, { 11, 22, 33 } }, { 41, 42 }, { 1.25, 1.5 }));
    Session session;
    auto& clouds = session.point_clouds_container;
    REQUIRE(clouds.load_whu_tls({ input.string() }, false, 0.1, 0.1, 0.1, true, false));
    REQUIRE(clouds.point_clouds.size() == 1);

    SUBCASE("Fill in session copies a recentered scan")
    {
        REQUIRE(save_session_scan(clouds.point_clouds.front(), dir / "copy.laz"));
        const auto poses = (dir / "poses.mrp").string();
        const auto file = (dir / "session.mjs").string();
        REQUIRE(clouds.save_poses(poses, false));
        REQUIRE(session.save(file, poses, poses, false));
        Session reopened;
        REQUIRE(reopened.load(file, false, 0.1, 0.1, 0.1, false));
        REQUIRE(reopened.point_clouds_container.point_clouds.size() == 1);
        const auto& points = reopened.point_clouds_container.point_clouds.front().points_local;
        REQUIRE(points.size() == 2);
        CHECK(points.back().isApprox(Eigen::Vector3d(1, 2, 3)));
    }
    SUBCASE("An in-memory E57 scan replaces the recentered scan")
    {
        clouds.point_clouds.clear();
        clouds.offset.setZero();
        auto& scan = clouds.point_clouds.emplace_back();
        scan.laz_in_memory_only = true;
        scan.points_local.emplace_back(11, 22, 33);
        scan.intensities.push_back(42);
        scan.timestamps.push_back(1.5);
        REQUIRE(save_session_scan(scan, dir / "e57.laz"));
    }

    const auto& scan = clouds.point_clouds.front();
    const auto output = dir / "processed.laz";
    save_processed_pc(scan.file_name, output, scan.m_pose, clouds.offset, false, 0, scan.load_offset);
    PointCloud result;
    REQUIRE(result.load_pc(output.string(), false));
    REQUIRE(result.points_local.size() == scan.points_local.size());
    CHECK(result.points_local.back().isApprox(Eigen::Vector3d(11, 22, 33)));
    fs::remove_all(dir);
}
