#pragma once

#include <chrono>
#include <filesystem>

namespace
{
    // An empty folder under the system temporary folder, removed with everything in it when the test ends
    struct ScratchFolder
    {
        std::filesystem::path path;
        ScratchFolder()
        {
            const auto tick = std::chrono::steady_clock::now().time_since_epoch().count();
            path = std::filesystem::temp_directory_path() / ("hdmapping_step1_test_" + std::to_string(tick));
            std::filesystem::create_directories(path);
        }
        ~ScratchFolder()
        {
            std::error_code ignored;
            std::filesystem::remove_all(path, ignored);
        }
    };
} // namespace
