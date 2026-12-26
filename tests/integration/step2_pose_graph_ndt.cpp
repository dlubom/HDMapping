#define DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN
#include <doctest.h>

#include "multi_view_tls_registration.h"
#include <imgui_internal.h>

#include <cmath>
#include <string>
#include <vector>

extern TLSRegistration tls_registration;
extern bool is_pose_graph_slam;
void pose_graph_slam_gui();

TEST_CASE("Step 2 NDT methods compute the relative pose of overlapping scans")
{
    // Both scans observe the same grid from origins 25 cm apart.
    constexpr double offset = 0.25;
    std::vector<PointCloud> scans(2);
    scans[1].m_pose.translation().x() = offset;
    for (int i = 0; i < 12; ++i)
        for (int j = 0; j < 12; ++j)
            for (int k = 0; k < 12; ++k)
            {
                scans[0].points_local.emplace_back(i * 0.15, j * 0.15, k * 0.15);
                scans[1].points_local.emplace_back(i * 0.15 - offset, j * 0.15, k * 0.15);
            }

    auto& slam = tls_registration.pose_graph_slam;
    slam.number_of_threads = 1;
    auto& edge = slam.edges.emplace_back();
    edge.index_from = 0;
    edge.index_to = 1;

    ImGui::CreateContext();
    auto& io = ImGui::GetIO();
    io.DisplaySize = ImVec2(1200, 800);
    io.IniFilename = nullptr;
    io.Fonts->Build();
    is_pose_graph_slam = true;
    const auto frame = [&]()
    {
        ImGui::NewFrame();
        ImGui::SetNextWindowSize(io.DisplaySize);
        pose_graph_slam_gui();
        ImGui::EndFrame();
    };
    frame();
    auto* window = ImGui::FindWindowByName("Pose Graph SLAM");
    REQUIRE(window != nullptr);

    const auto check_method = [&](const char* method, const bool& selected)
    {
        CAPTURE(std::string(method));
        ImGui::ActivateItemByID(window->GetID(method));
        frame();
        CHECK(selected);
        CHECK(slam.pair_wise_matching_type == PoseGraphSLAM::PairWiseMatchingType::general);

        // A skipped edge must not inherit the previous method's result.
        edge.m_relative_pose.setIdentity();
        edge.m_relative_pose.translation().x() = 12345;
        slam.calculate_edges(scans);
        const double tx = edge.m_relative_pose.translation().x();
        CAPTURE(tx);
        CHECK(std::abs(tx - offset) < 0.001);
    };
    check_method("Optimize NDT (Lie-algebra left Jacobian)", slam.is_ndt_lie_algebra_left_jacobian);
    check_method("Optimize NDT (Lie-algebra right Jacobian)", slam.is_ndt_lie_algebra_right_jacobian);
    check_method("NDT", slam.is_ndt);
    ImGui::DestroyContext();
}
