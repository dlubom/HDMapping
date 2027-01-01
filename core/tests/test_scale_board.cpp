#include <doctest.h>

#include "multi_view_tls_registration.h"

#include <laszip/laszip_api.h>

#include <filesystem>

TEST_CASE("Scale board keeps millimetre spacing far from the origin")
{
    Session session;
    auto& scan = session.point_clouds_container.point_clouds.emplace_back();
    scan.m_pose.translation() = Eigen::Vector3d(-20000, 20000, 0);
    scan.local_trajectory.emplace_back().m_pose.setIdentity();

    // The 100 m margin gives one 200 m line per axis when grid lines are 1 km apart.
    const auto path = std::filesystem::temp_directory_path() / "hdmapping_test_scale_board.laz";
    save_scale_board_to_laz(session, path.string(), 1000.0f);

    laszip_POINTER reader = nullptr;
    REQUIRE(laszip_create(&reader) == 0);
    laszip_BOOL compressed = 0;
    REQUIRE(laszip_open_reader(reader, path.string().c_str(), &compressed) == 0);
    laszip_header* header = nullptr;
    REQUIRE(laszip_get_header_pointer(reader, &header) == 0);
    const auto count = header->number_of_point_records;
    double xyz[3];
    REQUIRE(laszip_seek_point(reader, 1000) == 0);
    REQUIRE(laszip_read_point(reader) == 0);
    REQUIRE(laszip_get_coordinates(reader, xyz) == 0);
    laszip_close_reader(reader);
    laszip_destroy(reader);
    std::filesystem::remove(path);

    CHECK(count == 2 * 200001);
    CHECK(xyz[1] == doctest::Approx(19901.0).epsilon(1e-10));
}
