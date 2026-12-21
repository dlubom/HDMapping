#include <doctest.h>

#include <Core/export_laz.h>

#include <array>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <vector>

namespace
{
    struct SessionFiles
    {
        const fs::path dir = fs::temp_directory_path() /
            ("hdmapping_session_" + std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
        const fs::path session = dir / "session.mjs";
        const fs::path initial = dir / "initial.mri";
        const fs::path current = dir / "current.mrp";
        const fs::path first = dir / "scan_0.las";
        const fs::path second = dir / "second scan_1.laz";
        const std::vector<std::array<uint8_t, 3>> colors{ { 1, 2, 255 }, { 4, 5, 6 } };

        SessionFiles()
        {
            REQUIRE(fs::create_directory(dir));
        }

        ~SessionFiles()
        {
            std::error_code ec;
            fs::remove_all(dir, ec);
        }

        void write()
        {
            REQUIRE(exportLaz(first.string(), { { 1, 0, 0 } }, { 7 }, { 1 }, 100, 0, 0));
            REQUIRE(exportLaz(second.string(), { { 0, 0, 0 }, { 1, 0, 0 } }, { 10, 20 }, { 2, 3 }, 100, 0, 0, nullptr, &colors));
            std::ofstream(dir / "trajectory_lio_1.csv") << "header\n123 1 0 0 3 0 1 0 4 0 0 1 5 456\n";

            Session source;
            auto& clouds = source.point_clouds_container;
            clouds.offset.x() = 100;
            clouds.point_clouds.resize(2);
            clouds.point_clouds[0].file_name = first.string();
            clouds.point_clouds[1].file_name = second.string();
            clouds.point_clouds[1].m_pose.translation().x() = 5;
            REQUIRE(clouds.save_poses(initial.string(), false));
            clouds.point_clouds[1].m_pose.translation().x() = 12.5;
            clouds.point_clouds[1].fixed_z = true;
            REQUIRE(clouds.save_poses(current.string(), false));
            REQUIRE(source.save(session.string(), current.string(), initial.string(), false));
        }

        bool load(Session& target) const
        {
            return target.load(session.string(), false, 0.1, 0.1, 0.1, false);
        }
    };
} // namespace

TEST_CASE_FIXTURE(SessionFiles, "Session I/O preserves scan poses, attributes and global coordinates across reloads")
{
    write();
    Session loaded;
    for (int pass = 0; pass < 2; ++pass)
    {
        REQUIRE(load(loaded));
        auto& clouds = loaded.point_clouds_container;
        CHECK(clouds.offset.x() == 100);
        REQUIRE(clouds.point_clouds.size() == 2);
        CHECK(clouds.point_clouds[0].colors.empty());
        const auto& pc = clouds.point_clouds[1];
        CHECK(pc.fixed_z);
        CHECK(pc.m_initial_pose.translation().x() == 5);
        CHECK(pc.m_pose.translation().x() == 12.5);
        REQUIRE(pc.points_local.size() == 2);
        CHECK(pc.points_local[1].isApprox(Eigen::Vector3d(1, 0, 0)));
        CHECK(pc.intensities == std::vector<unsigned short>{ 10, 20 });
        CHECK(pc.timestamps == std::vector<double>{ 2e9, 3e9 });
        CHECK(pc.colors == colors);
        REQUIRE(pc.local_trajectory.size() == 1);
        CHECK(pc.local_trajectory[0].timestamps.first == 123);
        CHECK(pc.local_trajectory[0].timestamps.second == 456);
        CHECK(pc.local_trajectory[0].m_pose.translation().isApprox(Eigen::Vector3d(3, 4, 5)));

        const auto output = dir / "global.laz";
        REQUIRE(save_all_to_las(loaded, output.string(), false, true));
        PointCloud exported;
        REQUIRE(exported.load_pc(output.string(), false));
        REQUIRE(exported.points_local.size() == 3);
        CHECK(exported.points_local[0].x() == doctest::Approx(101));
        CHECK(exported.points_local[1].x() == doctest::Approx(112.5));
        CHECK(exported.points_local[2].x() == doctest::Approx(113.5));
    }
}

TEST_CASE_FIXTURE(SessionFiles, "Session I/O matches reordered CRLF poses by scan name")
{
    write();
    std::ofstream(current, std::ios::binary) << "2\r\nsecond scan_1.laz\r\n0 -1 0 8\r\n1 0 0 0\r\n0 0 1 0\r\n0 0 0 1\r\n"
                                             << "scan_0.las\r\n1 0 0 4\r\n0 1 0 0\r\n0 0 1 0\r\n0 0 0 1\r\n";
    Session loaded;
    REQUIRE(load(loaded));
    const auto& scans = loaded.point_clouds_container.point_clouds;
    REQUIRE(scans.size() == 2);
    CHECK(scans[0].m_pose.translation().x() == 4);
    CHECK((scans[1].m_pose * Eigen::Vector3d(1, 0, 0)).isApprox(Eigen::Vector3d(8, 1, 0)));
}

TEST_CASE_FIXTURE(SessionFiles, "Session I/O falls back to initial poses for missing or empty current poses")
{
    write();
    SUBCASE("missing")
    {
        REQUIRE(fs::remove(current));
    }
    SUBCASE("empty")
    {
        fs::resize_file(current, 0);
    }
    Session loaded;
    REQUIRE(load(loaded));
    REQUIRE(loaded.point_clouds_container.point_clouds.size() == 2);
    CHECK(loaded.point_clouds_container.point_clouds[1].m_pose.translation().x() == 5);
}

TEST_CASE_FIXTURE(SessionFiles, "Session I/O rejects incomplete inputs and can retry after repair")
{
    write();
    SUBCASE("missing LAZ")
    {
        REQUIRE(fs::remove(second));
    }
    SUBCASE("truncated LAS point")
    {
        fs::resize_file(first, fs::file_size(first) - 1);
    }
    SUBCASE("truncated initial pose")
    {
        std::ofstream(initial) << "2\nscan_0.las\n1 0 0 1\n";
    }
    SUBCASE("truncated current pose")
    {
        std::ofstream(current) << "2\nscan_0.las\n1 0 0 1\n";
    }
    SUBCASE("missing initial pose")
    {
        std::ofstream(initial) << "1\nscan_0.las\n1 0 0 1\n0 1 0 0\n0 0 1 0\n0 0 0 1\n";
    }
    SUBCASE("same count but a different scan")
    {
        std::ofstream(current) << "2\nscan_0.las\n1 0 0 1\n0 1 0 0\n0 0 1 0\n0 0 0 1\n"
                               << "other.laz\n1 0 0 2\n0 1 0 0\n0 0 1 0\n0 0 0 1\n";
    }

    Session loaded;
    CHECK_FALSE(load(loaded));
    write();
    REQUIRE(load(loaded));
    REQUIRE(loaded.point_clouds_container.point_clouds.size() == 2);
    CHECK(loaded.point_clouds_container.point_clouds[0].points_local.size() == 1);
}

TEST_CASE_FIXTURE(SessionFiles, "Session I/O retains millimetres in large pose translations")
{
    PointClouds clouds;
    auto& pc = clouds.point_clouds.emplace_back();
    pc.file_name = first.string();
    pc.m_pose.translation().x() = 456789.123;
    REQUIRE(clouds.save_poses(current.string(), false));
    pc.m_pose.setIdentity();
    REQUIRE(clouds.update_poses_from_RESSO(dir.string(), current.string()));
    CHECK(std::abs(pc.m_pose.translation().x() - 456789.123) < 0.0005);
}

TEST_CASE("PointCloud::decimate keeps one point per occupied cell with its attributes")
{
    PointCloud pc;
    pc.points_local = { { 1, 0, 0 }, { 0, 0, 0 }, { 0.01, 0, 0 } };
    pc.intensities = { 10, 20, 30 };
    pc.timestamps = { 1, 2, 3 };
    pc.colors = { { 1, 0, 0 }, { 2, 0, 0 }, { 3, 0, 0 } };
    pc.decimate(0.1, 0.1, 0.1);
    REQUIRE(pc.points_local.size() == 2);
    REQUIRE(pc.intensities.size() == 2);
    REQUIRE(pc.timestamps.size() == 2);
    REQUIRE(pc.colors.size() == 2);
    CHECK(pc.points_local[0].x() < 0.1);
    CHECK(pc.points_local[1].x() == 1);
    for (size_t i = 0; i < 2; ++i)
    {
        const int id = pc.points_local[i].x() == 1 ? 1 : (pc.points_local[i].x() == 0 ? 2 : 3);
        CHECK(pc.intensities[i] == 10 * id);
        CHECK(pc.timestamps[i] == id);
        CHECK(pc.colors[i][0] == id);
    }
    pc.decimate(10, 10, 10);
    CHECK(pc.points_local.size() == 1);
}
