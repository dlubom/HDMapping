#pragma once

#include <Core/session.h>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <nlohmann/json.hpp>

// Only included in the two benchmark builds. Each invocation gets a private copy of its sessions.
namespace benchmark
{
    using Json = nlohmann::json;
    using Clock = std::chrono::steady_clock;

    inline double elapsed(Clock::time_point start)
    {
        return std::chrono::duration<double>(Clock::now() - start).count();
    }

    inline Json snapshot(const std::vector<Session>& input)
    {
        Json result = Json::array();
        for (const auto& session : input)
        {
            Json clouds = Json::array();
            for (const auto& cloud : session.point_clouds_container.point_clouds)
            {
                if (cloud.points_local.empty() || !cloud.m_pose.matrix().allFinite())
                    throw std::runtime_error("Invalid cloud or pose");
                Json pose = Json::array();
                for (int i = 0; i < 3; ++i)
                    for (int j = 0; j < 4; ++j)
                        pose.push_back(cloud.m_pose(i, j));
                clouds.push_back({ { "id", std::filesystem::path(cloud.file_name).filename().string() }, { "matrix", pose } });
            }
            result.push_back(clouds);
        }
        return result;
    }

    template<typename Solve>
    int measure(const Json& cfg, const std::vector<std::string>& paths, Solve solve)
    {
        std::vector<Session> input(paths.size());
        const double voxel = cfg.at("voxel");
        const auto start = Clock::now();
        for (size_t i = 0; i < paths.size(); ++i)
        {
            if (!input[i].load(paths[i], true, voxel, voxel, voxel, false) || input[i].is_ground_truth ||
                input[i].point_clouds_container.point_clouds.size() < 2)
                throw std::runtime_error("Expected a complete, movable session");
        }

        Json result;
        result["load_s"] = elapsed(start);
        result["before"] = snapshot(input);
        const auto begin = Clock::now();
        if (!solve(input))
            throw std::runtime_error("Registration failed");
        result["solve_s"] = elapsed(begin);
        result["after"] = snapshot(input);
        const auto save = Clock::now();
        for (auto& session : input)
        {
            auto& clouds = session.point_clouds_container;
            if (!clouds.save_poses(clouds.poses_file_name, false))
                throw std::runtime_error("Cannot save registration");
        }
        result["save_s"] = elapsed(save);
        std::ofstream out(cfg.at("out").get<std::string>());
        out << result.dump() << std::endl;
        return out.good() ? 0 : 1;
    }
} // namespace benchmark
