#include <doctest.h>

#include "../node_cache_prefetcher.h"

#include <atomic>
#include <chrono>
#include <filesystem>
#include <stdexcept>

namespace fs = std::filesystem;

namespace
{
    Point3Di makePoint(int index)
    {
        Point3Di p{};
        p.point = Eigen::Vector3d(index, 2.0 * index, -0.5 * index);
        p.timestamp = 1000.0 + index * 1e-3;
        p.intensity = static_cast<float>(index);
        p.index_pose = index / 10;
        p.lidarid = static_cast<uint8_t>(index % 2);
        p.index_point = index;
        return p;
    }

    bool samePoint(const Point3Di& a, const Point3Di& b)
    {
        return a.point == b.point && a.timestamp == b.timestamp && a.intensity == b.intensity && a.index_pose == b.index_pose &&
            a.lidarid == b.lidarid && a.index_point == b.index_point;
    }
} // namespace

TEST_CASE("NodeCachePrefetcher: returns what load_vector_data reads from the file")
{
    const auto tick = std::chrono::steady_clock::now().time_since_epoch().count();
    const fs::path file = fs::temp_directory_path() / ("hdmapping_test_node_cache_prefetcher_" + std::to_string(tick) + ".cache");
    std::vector<Point3Di> written;
    for (int i = 0; i < 1000; i++)
        written.push_back(makePoint(i));
    REQUIRE(save_vector_data(file.string(), written));

    std::vector<Point3Di> direct;
    REQUIRE(load_vector_data(file.string(), direct));

    NodeCachePrefetcher prefetcher;
    prefetcher.request(file.string());
    std::vector<Point3Di> prefetched;
    CHECK(prefetcher.take(prefetched));
    REQUIRE(prefetched.size() == direct.size());
    for (size_t i = 0; i < direct.size(); i++)
        CHECK(samePoint(prefetched[i], direct[i]));

    fs::remove(file);
}

TEST_CASE("NodeCachePrefetcher: a missing file gives false and no points, like load_vector_data")
{
    NodeCachePrefetcher prefetcher;
    prefetcher.request((fs::temp_directory_path() / "hdmapping_test_node_cache_prefetcher_missing.cache").string());
    std::vector<Point3Di> out;
    CHECK_FALSE(prefetcher.take(out));
    CHECK(out.empty());
}

TEST_CASE("NodeCachePrefetcher: hands over the files in the order they were requested")
{
    std::vector<std::string> read;
    NodeCachePrefetcher prefetcher(
        [&read](const std::string& file_name, std::vector<Point3Di>& out)
        {
            read.push_back(file_name);
            out.push_back(makePoint(std::stoi(file_name)));
            return true;
        });
    for (int i = 0; i < 5; i++)
    {
        prefetcher.request(std::to_string(i));
        std::vector<Point3Di> out;
        CHECK(prefetcher.take(out));
        REQUIRE(out.size() == 1);
        CHECK(out[0].index_point == i);
    }
    CHECK(read == std::vector<std::string>{ "0", "1", "2", "3", "4" });
}

TEST_CASE("NodeCachePrefetcher: an exception from the read is thrown by take, and the next read still works")
{
    NodeCachePrefetcher prefetcher(
        [](const std::string& file_name, std::vector<Point3Di>& out)
        {
            if (file_name == "bad")
                throw std::runtime_error("read failed");
            out.push_back(makePoint(7));
            return true;
        });
    std::vector<Point3Di> out;
    prefetcher.request("bad");
    CHECK_THROWS_WITH_AS(prefetcher.take(out), "read failed", std::runtime_error);
    CHECK(out.empty());

    prefetcher.request("good");
    CHECK(prefetcher.take(out));
    CHECK(out.size() == 1);
}

TEST_CASE("NodeCachePrefetcher: the destructor waits for a read in progress")
{
    std::atomic<bool> started{ false };
    std::atomic<bool> finished{ false };
    {
        NodeCachePrefetcher prefetcher(
            [&started, &finished](const std::string&, std::vector<Point3Di>&)
            {
                started = true;
                std::this_thread::sleep_for(std::chrono::milliseconds(50));
                finished = true;
                return true;
            });
        prefetcher.request("slow");
        while (!started)
            std::this_thread::yield();
    }
    CHECK(finished);
}

TEST_CASE("NodeCachePrefetcher: destroyed with a request that was never taken")
{
    NodeCachePrefetcher prefetcher;
    prefetcher.request((fs::temp_directory_path() / "hdmapping_test_node_cache_prefetcher_missing.cache").string());
}
