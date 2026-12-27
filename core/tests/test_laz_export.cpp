#include <doctest.h>

#include <Core/export_laz.h>

#include <chrono>
#include <filesystem>

TEST_CASE("Global LAZ export applies each pose and offset once and preserves scan identity")
{
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    const auto path = std::filesystem::temp_directory_path() / ("hdmapping export " + std::to_string(stamp) + ".laz");
    std::vector<Session> sessions(2);
    auto& first = sessions[0].point_clouds_container;
    first.offset = { 450000, 550000, 100 };
    auto& a = first.point_clouds.emplace_back();
    a.m_pose.translation() = Eigen::Vector3d(10, -5, 1);
    a.points_local = { { 1.23456, 2, -3 } };
    a.intensities = { 13 };
    a.timestamps = { 1.25 };

    SUBCASE("Step 2 skips zero timestamps and hidden scans")
    {
        auto& b = first.point_clouds.emplace_back();
        b.points_local = { { 9, 9, 9 }, { -2.34567, 3, 5 } };
        b.intensities = { 17, 23 };
        b.timestamps = { 0, 2.5 };
        auto& hidden = first.point_clouds.emplace_back();
        hidden.visible = false;
        hidden.points_local = { { 1, 2, 3 } };
        hidden.timestamps = { 3 };
        REQUIRE(save_all_to_las(sessions.front(), path.string(), false, true));
    }
    SUBCASE("Step 3 aligns sessions with different offsets")
    {
        auto& second = sessions[1].point_clouds_container;
        second.offset = { 450010, 550001, 101 };
        auto& b = second.point_clouds.emplace_back();
        b.points_local = { { -12.34567, 2, 4 } };
        b.intensities = { 23 };
        b.timestamps = { 2.5 };
        REQUIRE(save_all_sessions_to_las(sessions, path.string()));
    }

    laszip_POINTER reader = nullptr;
    REQUIRE(laszip_create(&reader) == 0);
    laszip_BOOL compressed = 0;
    REQUIRE(laszip_open_reader(reader, path.string().c_str(), &compressed) == 0);
    CHECK(compressed);
    laszip_header* header = nullptr;
    REQUIRE(laszip_get_header_pointer(reader, &header) == 0);
    CHECK(header->number_of_point_records == 2);
    CHECK(header->number_of_points_by_return[0] == 2);
    CHECK(header->x_scale_factor == 0.0001);
    CHECK(header->y_scale_factor == 0.0001);
    CHECK(header->z_scale_factor == 0.0001);

    // Check bounds against the quantized points actually written, including outward rounding.
    laszip_point* point = nullptr;
    REQUIRE(laszip_get_point_pointer(reader, &point) == 0);
    for (int i = 0; i < 2; ++i)
    {
        REQUIRE(laszip_read_point(reader) == 0);
        laszip_F64 xyz[3];
        REQUIRE(laszip_get_coordinates(reader, xyz) == 0);
        CHECK(xyz[0] == (i == 0 ? header->max_x : header->min_x));
        CHECK(xyz[1] == (i == 0 ? header->min_y : header->max_y));
        CHECK(xyz[2] == (i == 0 ? header->min_z : header->max_z));
        CHECK(point->point_source_ID == i);
        CHECK(static_cast<int>(point->return_number) == 1);
        CHECK(static_cast<int>(point->number_of_returns) == 1);
    }
    REQUIRE(laszip_close_reader(reader) == 0);
    REQUIRE(laszip_destroy(reader) == 0);

    PointCloud reloaded;
    REQUIRE(reloaded.load_pc(path.string(), false));
    CHECK(std::filesystem::remove(path));
    REQUIRE(reloaded.points_local.size() == 2);
    CHECK((reloaded.points_local[0] - Eigen::Vector3d(450011.2346, 549997, 98)).norm() < 1e-8);
    CHECK((reloaded.points_local[1] - Eigen::Vector3d(449997.6543, 550003, 105)).norm() < 1e-8);
    CHECK(reloaded.intensities == std::vector<unsigned short>{ 13, 23 });
    CHECK(reloaded.timestamps == std::vector<double>{ 1.25e9, 2.5e9 });
}
