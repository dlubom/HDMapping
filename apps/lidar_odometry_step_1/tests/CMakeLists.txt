cmake_minimum_required(VERSION 4.0.0)

project(lidar_odometry_step_1_tests)

# Headless Step 1 tests include the production IMU, window preparation and odometry paths.
include(${REPOSITORY_DIRECTORY}/recording_sources/recording_sources.cmake)
add_executable(lidar_odometry_step_1_tests
    test_mlvx_calib.cpp
    test_lidar_gaps.cpp
    test_imu_load.cpp
    test_imu_window_rotation.cpp
    ../lidar_odometry.cpp
    ../raw_cloud_loader.cpp
    ../toml_io.cpp
    ${RECORDING_SOURCE_CORE_FILES}
    ../lidar_odometry_utils.cpp
    ../lidar_odometry_utils_optimizers.cpp
    ../points_global_spill.cpp
    ../output_folders.cpp
    test_output_folders.cpp
)

target_include_directories(lidar_odometry_step_1_tests PRIVATE
    ${REPOSITORY_DIRECTORY}/recording_sources
    ${THIRDPARTY_DIRECTORY}/tomlplusplus/include
    ${THIRDPARTY_DIRECTORY}/doctest
    ${REPOSITORY_DIRECTORY}/core/include
    ${THIRDPARTY_DIRECTORY}
    ${EIGEN3_INCLUDE_DIR}
    ${THIRDPARTY_DIRECTORY}/json/include
    ${LASZIP_INCLUDE_DIR}/LASzip/include
    ${THIRDPARTY_DIRECTORY}/observation_equations/codes
    ${THIRDPARTY_DIRECTORY}/vqf/vqf/cpp
    ${THIRDPARTY_DIRECTORY}/Fusion/Fusion
)

target_link_libraries(lidar_odometry_step_1_tests PRIVATE
    core_no_gui
    step1_run_report
    vqf
    Fusion
    unordered_dense::unordered_dense
    spdlog::spdlog
    UTL::include
    ${PLATFORM_LASZIP_LIB}
    ${PLATFORM_MISCELLANEOUS_LIBS}
)

if (MSVC)
    target_compile_definitions(lidar_odometry_step_1_tests PRIVATE _USE_MATH_DEFINES)
    target_compile_options(lidar_odometry_step_1_tests PRIVATE /bigobj)
endif()

include(CTest)
add_test(NAME lidar_odometry_step_1_tests COMMAND lidar_odometry_step_1_tests)
