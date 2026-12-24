add_test(NAME step1_invalid_toml
    COMMAND "${CMAKE_COMMAND}"
        "-DSTEP1=$<TARGET_FILE:lidar_odometry_step_1>"
        "-DLAUNCHER=${CMAKE_TEST_LAUNCHER}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/step1_invalid_toml.cmake")
set_tests_properties(step1_invalid_toml PROPERTIES LABELS integration)

find_package(Python3 COMPONENTS Interpreter)
if(Python3_Interpreter_FOUND)
    add_test(NAME step1_sparse_windows
        COMMAND Python3::Interpreter "${CMAKE_CURRENT_SOURCE_DIR}/step1_sparse_windows.py"
            ${CMAKE_TEST_LAUNCHER} $<TARGET_FILE:lidar_odometry_step_1>)
    set_tests_properties(step1_sparse_windows PROPERTIES LABELS integration)
endif()
