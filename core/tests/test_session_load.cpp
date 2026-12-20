#include <doctest.h>

#include <Core/export_laz.h>
#include <Core/session.h>

#include <chrono>
#include <filesystem>
#include <fstream>
#include <string>

namespace
{
    struct SessionFiles
    {
        const std::filesystem::path dir = std::filesystem::temp_directory_path() /
            ("hdmapping_session_load_" + std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
        Session session;

        SessionFiles()
        {
            REQUIRE(std::filesystem::create_directory(dir));
        }

        ~SessionFiles()
        {
            std::error_code ec;
            std::filesystem::remove_all(dir, ec);
        }

        void write(const char* name, const char* contents) const
        {
            std::ofstream file(dir / name);
            file << contents;
            file.close();
            REQUIRE(file.good());
        }

        void write_session() const
        {
            write("session.mjs", R"({
                "Session Settings": {"initial_poses_file_name": "initial.mri", "poses_file_name": "poses.mrp"},
                "laz_file_names": [{"file_name": "scan.laz"}]
            })");
            write("initial.mri", "1\nscan.laz\n1 0 0 1\n0 1 0 0\n0 0 1 0\n0 0 0 1\n");
            write("poses.mrp", "1\nscan.laz\n1 0 0 10\n0 1 0 0\n0 0 1 0\n0 0 0 1\n");
        }

        bool load()
        {
            return session.load((dir / "session.mjs").string(), false, 0.1, 0.1, 0.1, false);
        }
    };
} // namespace

TEST_CASE_FIXTURE(SessionFiles, "Session::load rejects a missing session file")
{
    CHECK_FALSE(load());
}

TEST_CASE_FIXTURE(SessionFiles, "Session::load rejects malformed JSON")
{
    write("session.mjs", "{");
    CHECK_FALSE(load());
}

TEST_CASE_FIXTURE(SessionFiles, "Session::load rejects a missing LAZ scan")
{
    write_session();
    CHECK_FALSE(load());
}

TEST_CASE_FIXTURE(SessionFiles, "Session::load reads the scan and both poses relative to the session file")
{
    write_session();
    const Eigen::Vector3d point(1, 2, 3);
    REQUIRE(exportLaz((dir / "scan.laz").string(), { point }, { 42 }, { 1.0 }));

    REQUIRE(load());
    const auto& clouds = session.point_clouds_container.point_clouds;
    REQUIRE(clouds.size() == 1);
    REQUIRE(clouds.front().points_local.size() == 1);
    CHECK(clouds.front().points_local.front().isApprox(point));
    CHECK(clouds.front().m_initial_pose.translation().x() == 1);
    CHECK(clouds.front().m_pose.translation().x() == 10);
}
