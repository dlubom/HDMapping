add_test(NAME step1_invalid_toml
    COMMAND "${CMAKE_COMMAND}"
        "-DSTEP1=$<TARGET_FILE:lidar_odometry_step_1>"
        "-DLAUNCHER=${CMAKE_TEST_LAUNCHER}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/step1_invalid_toml.cmake")
set_tests_properties(step1_invalid_toml PROPERTIES LABELS integration)

set(step2 multi_view_tls_registration_step_2)
set(step2_dir "${REPOSITORY_DIRECTORY}/apps/multi_view_tls_registration")
add_executable(step2_pose_graph_ndt step2_pose_graph_ndt.cpp
    "$<PATH:ABSOLUTE_PATH,$<FILTER:$<TARGET_PROPERTY:${step2},SOURCES>,INCLUDE,[.]cpp$>,${step2_dir}>")
# Only the test target needs the GUI translation unit without its entry point.
set_source_files_properties("${step2_dir}/multi_view_tls_registration_gui.cpp"
    PROPERTIES COMPILE_DEFINITIONS "main=step2_app_main")
target_include_directories(step2_pose_graph_ndt PRIVATE
    ${THIRDPARTY_DIRECTORY}/doctest ${step2_dir} "$<TARGET_PROPERTY:${step2},INCLUDE_DIRECTORIES>")
target_compile_definitions(step2_pose_graph_ndt PRIVATE "$<TARGET_PROPERTY:${step2},COMPILE_DEFINITIONS>")
target_compile_options(step2_pose_graph_ndt PRIVATE "$<TARGET_PROPERTY:${step2},COMPILE_OPTIONS>")
# Step 2's link list can itself contain generator expressions on MSVC.
target_link_libraries(step2_pose_graph_ndt PRIVATE
    "$<TARGET_GENEX_EVAL:${step2},$<TARGET_PROPERTY:${step2},LINK_LIBRARIES>>")
# Windows and macOS package every executable in bin.
set_target_properties(step2_pose_graph_ndt PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}")
hdmapping_copy_runtime_dlls(step2_pose_graph_ndt)
add_test(NAME step2_pose_graph_ndt COMMAND step2_pose_graph_ndt)
set_tests_properties(step2_pose_graph_ndt PROPERTIES LABELS integration)
