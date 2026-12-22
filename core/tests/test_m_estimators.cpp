#include <doctest.h>

#include <Core/m_estimators.h>

#include <cmath>
#include <initializer_list>
#include <limits>
#include <numbers>

TEST_CASE("Barron weights are symmetric and match the loss at known shapes and scale two")
{
    for (double sign : { -1.0, 1.0 })
    {
        CAPTURE(sign);
        const double r = sign * 4;
        CHECK(get_barron_rho(r, 2, 2) == doctest::Approx(2));
        CHECK(get_barron_w(r, 2, 2) == doctest::Approx(0.25));
        CHECK(get_barron_rho(r, 0, 2) == doctest::Approx(std::log(3.0)));
        CHECK(get_barron_w(r, 0, 2) == doctest::Approx(1.0 / 12));
        CHECK(get_barron_rho(sign * 1.5, 1, 2) == doctest::Approx(0.25));
        CHECK(get_barron_w(sign * 1.5, 1, 2) == doctest::Approx(0.2));

        constexpr double negative_infinity = -std::numeric_limits<double>::infinity();
        CHECK(get_barron_rho(r, negative_infinity, 2) == doctest::Approx(1 - std::exp(-2.0)));
        CHECK(get_barron_w(r, negative_infinity, 2) == doctest::Approx(0.25 * std::exp(-2.0)));
    }
    CHECK(get_barron_w(0, 0, 1) == 1);
}

TEST_CASE("The truncated quadratic kernel agrees with the Gaussian integral over one standard deviation")
{
    const double integral = std::sqrt(2 * std::numbers::pi) * std::erf(1 / std::sqrt(2.0));
    const double partition = get_approximate_partition_function(-1, 1, 2, 1, 1000);
    CHECK(partition == doctest::Approx(integral).epsilon(1e-6));
    CHECK(get_truncated_robust_kernel(1, 2, 2, partition) == doctest::Approx(0.125 + std::log(2 * integral)).epsilon(1e-6));
}
