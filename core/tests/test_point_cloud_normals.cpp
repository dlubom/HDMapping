#include <doctest.h>

#include <Core/point_cloud.h>

TEST_CASE("PointCloud::compute_normal_vectors returns unit normals for a symmetric XY neighbourhood")
{
    // Rounding at the repeated eigenvalue depends on the scale and compiler.
    for (double d : { 0.10, 0.14 })
    {
        CAPTURE(d);
        PointCloud pc;
        pc.num_threads = 1;
        pc.points_local = { { d, d, 0 }, { d, -d, 0 }, { -d, d, 0 }, { -d, -d, 0 }, { 0, d, 0 }, { 0, -d, 0 }, { d, 0, 0 }, { -d, 0, 0 } };

        pc.build_rgd();
        pc.compute_normal_vectors(0.5);

        REQUIRE(pc.normal_vectors_local.size() == pc.points_local.size());
        for (const auto& normal : pc.normal_vectors_local)
        {
            CHECK(normal.allFinite());
            CHECK(normal.cwiseAbs().isApprox(Eigen::Vector3d::UnitZ()));
        }
    }
}
