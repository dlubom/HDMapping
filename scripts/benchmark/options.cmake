# Apply after the project's Release defaults. The default build never includes this file.
if(HD_BENCH_NO_LTCG)
    foreach(var CMAKE_CXX_FLAGS_RELEASE CMAKE_C_FLAGS_RELEASE CMAKE_EXE_LINKER_FLAGS_RELEASE
            CMAKE_SHARED_LINKER_FLAGS_RELEASE CMAKE_STATIC_LINKER_FLAGS_RELEASE)
        string(REGEX REPLACE " /(GL|LTCG)" "" ${var} "${${var}}")
    endforeach()
endif()
add_compile_options(${HD_BENCH_FLAGS})
add_link_options(${HD_BENCH_LINK})
