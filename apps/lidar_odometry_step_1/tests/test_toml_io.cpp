#include <doctest.h>

#include "toml_io.h"

#include <chrono>
#include <filesystem>

TEST_CASE("Step 1 can reload its own TOML with non-default motion, filter and grid settings")
{
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    const auto path = std::filesystem::temp_directory_path() / ("hdmapping params " + std::to_string(stamp) + ".toml");

    LidarOdometryParams saved{};
    saved.motion_model_correction.om = 0.125;
    saved.motion_model_correction.fi = -0.25;
    saved.motion_model_correction.ka = 0.375;
    saved.filter_threshold_xy_inner = 0.625;
    saved.threshold_nr_poses = 37;
    saved.useMultithread = false;
    saved.in_out_params_indoor.resolution_X = 0.0625;
    saved.in_out_params_outdoor.resolution_X = 0.75;
    TomlIO io;
    REQUIRE(io.SaveParametersToTomlFile(path.string(), saved));

    // Keep the public section name even if both writer and reader change together.
    const auto file = toml::parse_file(path.string());
    CHECK(file["motion_model_correction"]["motion_model_correction_fi"].value<double>() == -0.25);

    LidarOdometryParams loaded{};
    REQUIRE(io.LoadParametersFromTomlFile(path.string(), loaded));
    CHECK(loaded.motion_model_correction.om == saved.motion_model_correction.om);
    CHECK(loaded.motion_model_correction.fi == saved.motion_model_correction.fi);
    CHECK(loaded.motion_model_correction.ka == saved.motion_model_correction.ka);
    CHECK(loaded.filter_threshold_xy_inner == saved.filter_threshold_xy_inner);
    CHECK(loaded.threshold_nr_poses == saved.threshold_nr_poses);
    CHECK(loaded.useMultithread == saved.useMultithread);
    CHECK(loaded.in_out_params_indoor.resolution_X == saved.in_out_params_indoor.resolution_X);
    CHECK(loaded.in_out_params_outdoor.resolution_X == saved.in_out_params_outdoor.resolution_X);
    CHECK(std::filesystem::remove(path));
}
