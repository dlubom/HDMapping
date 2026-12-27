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
    auto& pose = clouds.point_clouds.front().m_pose;
    pose.linear() << 0, -1, 0, 1, 0, 0, 0, 0, 1;
    pose.translation() = Eigen::Vector3d(20, 30, 40);
    clouds.offset = Eigen::Vector3d(100, 200, 300);

    const auto merged = dir / "merged.laz";
    REQUIRE(save_all_to_las(session, merged.string(), false, true));
    PointCloud reference;
    REQUIRE(reference.load_pc(merged.string(), false));
    REQUIRE(reference.points_local.size() == 1);
    CHECK(reference.points_local.front().isApprox(Eigen::Vector3d(118, 231, 343)));

    save_processed_pc(input, output, pose, clouds.offset, false, 0, clouds.load_offset);
    PointCloud scan;
    REQUIRE(scan.load_pc(output.string(), false));
    REQUIRE(scan.points_local.size() == 1);
    CAPTURE(scan.points_local.front().transpose());
    CHECK(scan.points_local.front().isApprox(reference.points_local.front()));
    CHECK(scan.intensities == std::vector<unsigned short>{ 42 });
    CHECK(scan.timestamps == std::vector<double>{ 1.25e9 });
    fs::remove_all(dir);
}
