#pragma once

#include "../../apps/multi_view_tls_registration/multi_view_tls_registration.h"
#include "registration.h"
#include <random>

// The production PoseGraphSLAM solver owns this generator in pose_graph_slam.cpp.
extern std::mt19937 gen;

#ifdef EIGEN_VECTORIZE_FMA
#pragma message("HD_EIGEN_FMA=1")
#else
#pragma message("HD_EIGEN_FMA=0")
#endif
#if defined(EIGEN_VECTORIZE_AVX2)
#pragma message("HD_EIGEN_SIMD=AVX2")
#elif defined(EIGEN_VECTORIZE_AVX)
#pragma message("HD_EIGEN_SIMD=AVX")
#elif defined(EIGEN_VECTORIZE_NEON)
#pragma message("HD_EIGEN_SIMD=NEON")
#elif defined(EIGEN_VECTORIZE_SSE2)
#pragma message("HD_EIGEN_SIMD=SSE2")
#else
#pragma message("HD_EIGEN_SIMD=other")
#endif

namespace benchmark
{
    inline int registerSession(const Json& cfg)
    {
        TLSRegistration settings;
        auto& icp = settings.icp;
        auto& plane = settings.registration_plane_feature;
        auto& ndt = settings.ndt;
        auto& graph = settings.pose_graph_slam;
        icp.is_fix_first_node = plane.is_fix_first_node = graph.is_fix_first_node = ndt.is_fix_first_node = true;
        icp.is_cw = plane.is_cw = ndt.is_cw = true;
        icp.is_wc = plane.is_wc = ndt.is_wc = false;
        icp.number_of_threads = plane.number_of_threads = graph.number_of_threads = ndt.number_of_threads = cfg.at("threads").get<int>();
        icp.number_of_iterations = plane.number_of_iterations = graph.iterations = ndt.number_of_iterations =
            cfg.at("iterations").get<int>();
        return measure(
            cfg,
            { cfg.at("input").get<std::string>() },
            [&](std::vector<Session>& input)
            {
                auto& clouds = input.front().point_clouds_container;
                for (auto& cloud : clouds.point_clouds)
                    cloud.num_threads = icp.number_of_threads;
                if (cfg.at("method") == "icp")
                    return icp.optimization_point_to_point_source_to_target(clouds);
                if (cfg.at("method") == "ndt")
                    return ndt.optimize(clouds.point_clouds, false, false);
                if (cfg.at("method") == "plane")
                    return plane.optimize_distance_point_to_plane_source_to_target(clouds);
                if (cfg.at("method") == "pgslam")
                {
                    ::gen.seed(cfg.at("seed").get<unsigned>());
                    return graph.optimize(clouds);
                }
                throw std::runtime_error("Unknown benchmark method");
            });
    }
} // namespace benchmark
