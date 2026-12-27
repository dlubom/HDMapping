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
    REQUIRE(exportLaz(input.string(), { { 1, 2, 3 } }, { 42 }, { 1.25 }));

    Eigen::Affine3d pose = Eigen::Affine3d::Identity();
    pose.translation() = Eigen::Vector3d(20, 30, 40);
    save_processed_pc(input, output, pose, Eigen::Vector3d(100, 200, 300));

    PointCloud scan;
    REQUIRE(scan.load_pc(output.string(), false));
    REQUIRE(scan.points_local.size() == 1);
    CHECK(scan.points_local.front().isApprox(Eigen::Vector3d(121, 232, 343)));
    CHECK(scan.intensities == std::vector<unsigned short>{ 42 });
    CHECK(scan.timestamps == std::vector<double>{ 1.25e9 });
    fs::remove_all(dir);
}
