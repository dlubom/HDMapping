#pragma once

#include "../../apps/multi_session_registration/multi_session_factor_graph.h"
#include "registration.h"

namespace benchmark
{
    inline int registerProject(const Json& cfg, const std::vector<std::string>& paths, const std::vector<Edge>& links)
    {
        const int iterations = cfg.at("iterations");
        if (paths.size() != 2 || links.size() < 3 || iterations <= 0)
            throw std::runtime_error("Expected a two-session graph with at least three links");
        return measure(
            cfg,
            paths,
            [&](std::vector<Session>& input)
            {
                for (const auto& edge : links)
                {
                    if (!edge.is_valid || edge.index_session_from != 0 || edge.index_session_to != 1 ||
                        size_t(edge.index_from) >= input[0].point_clouds_container.point_clouds.size() ||
                        size_t(edge.index_to) >= input[1].point_clouds_container.point_clouds.size())
                        throw std::runtime_error("Invalid benchmark link");
                }
                auto& anchor = input.front().point_clouds_container.point_clouds.front();
                anchor.fixed_x = anchor.fixed_y = anchor.fixed_z = anchor.fixed_om = anchor.fixed_fi = anchor.fixed_ka = true;
                const double pos = cfg.at("sigma_m");
                const double rot = cfg.at("sigma_deg");
                for (int i = 0; i < iterations; ++i)
                    if (!optimize(input, links, { pos, pos, pos, rot, rot, rot }))
                        return false;
                return true;
            });
    }
} // namespace benchmark
