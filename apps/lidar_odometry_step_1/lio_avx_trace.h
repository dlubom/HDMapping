#pragma once

#include <cstdlib>
#include <fstream>
#include <mutex>

// Only the draft Windows diagnostic build includes this header. One CLI run per process.
// Each ASCII header (one-based node, iteration, stage, count) precedes count binary64 values.
namespace lio_trace
{
    inline int node = 0;
    inline int iteration = 0;
    inline constexpr int first_node = 599;
    inline constexpr int last_node = 605;

    inline bool in_window()
    {
        return node >= first_node && node <= last_node;
    }

    inline std::vector<unsigned char> accepted;
    inline thread_local unsigned char mask = 0;

    inline void record(const char* stage, const std::vector<double>& values)
    {
        // Indoor and outdoor cells are populated concurrently.
        static std::mutex mutex;
        std::scoped_lock lock(mutex);
        static const char* path = std::getenv("LIO_TRACE_FILE");
        if (!path)
            throw std::runtime_error("Missing LIO_TRACE_FILE");
        static std::ofstream out(std::filesystem::path(path), std::ios::binary);
        out << node << ' ' << iteration << ' ' << stage << ' ' << values.size() << '\n';
        if (!values.empty())
            out.write(reinterpret_cast<const char*>(values.data()), values.size() * sizeof(double));
        if (!out)
            throw std::runtime_error("Cannot write LIO trace");
    }

    inline void append(std::vector<double>& values, const auto& matrix)
    {
        for (int r = 0; r < matrix.rows(); ++r)
            for (int c = 0; c < matrix.cols(); ++c)
                values.push_back(matrix(r, c));
    }

    inline void poses(const char* stage, const std::vector<Eigen::Affine3d>& trajectory)
    {
        std::vector<double> values;
        for (const auto& pose : trajectory)
            append(values, pose.matrix().topRows<3>());
        record(stage, values);
    }

    inline void points(const char* stage, const std::vector<Point3Di>& cloud)
    {
        std::vector<double> values;
        for (const auto& point : cloud)
            append(values, point.point);
        record(stage, values);
    }

    // Buckets are immutable within one node. Emit the initial matches and every change, in point order.
    inline void matches(const std::vector<PointBuckets>& buckets)
    {
        static std::vector<PointBuckets> previous;
        std::vector<double> keys, data;
        for (size_t i = 0; i < buckets.size(); ++i)
        {
            const auto& b = buckets[i];
            auto add = [&](int layer, uint64_t key, int bin, const NDT::Bucket* bucket)
            {
                keys.insert(keys.end(), { double(i), double(layer), double(key >> 32), double(key & 0xffffffffu), double(bin) });
                if (bucket)
                {
                    data.insert(data.end(), { double(i), double(layer), double(bucket->number_of_points), double(bucket->number_of_hits) });
                    append(data, bucket->mean);
                    append(data, bucket->cov);
                    append(data, bucket->cov_inverse);
                    append(data, bucket->normal_vector);
                }
            };
            if (iteration == 1 || previous[i].key_indoor != b.key_indoor)
                add(0, b.key_indoor, b.nv_bin_indoor, b.indoor);
            if (iteration == 1 || previous[i].key_outdoor != b.key_outdoor)
                add(1, b.key_outdoor, b.nv_bin_outdoor, b.outdoor);
        }
        previous = buckets;
        record("keys", keys);
        record("buckets", data);
        accepted.resize(buckets.size());
    }

    // LiDAR contributes diagonal 6x6 blocks. Odometry adds the two adjacent block diagonals.
    inline void system_blocks(const char* stage, const auto& matrix, int width)
    {
        std::vector<double> values;
        for (int row = 0; row < matrix.rows(); ++row)
            for (int column = 6 * (row / 6 - width); column < 6 * (row / 6 + width + 1); ++column)
                values.push_back(column < 0 || column >= matrix.cols() ? 0.0 : matrix.coeff(row, column));
        record(stage, values);
    }

    inline void vector(const char* stage, const auto& matrix)
    {
        std::vector<double> values;
        for (int row = 0; row < matrix.rows(); ++row)
            values.push_back(matrix.coeff(row, 0));
        record(stage, values);
    }
} // namespace lio_trace
