#pragma once

#include <Core/structures.h>

#include <condition_variable>
#include <exception>
#include <functional>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

//! Reads the cache file of the next odometry node on one background thread while the current node is optimized.
//! The file holds the node's points in its local frame and is written before the odometry starts, so reading it
//! early gives the same points as reading it on the odometry thread.
//!
//! One request at a time: request(), then take() before the next request(). take() waits for the read and returns
//! what the loader returned on that thread: the points, the result (on failure the vector stays empty) or the
//! exception it threw. The destructor waits for a read in progress, so every exit from the odometry loop cleans up.
class NodeCachePrefetcher
{
public:
    using Loader = std::function<bool(const std::string& file_name, std::vector<Point3Di>& out)>;

    //! loader defaults to load_vector_data()
    explicit NodeCachePrefetcher(Loader loader = {});
    ~NodeCachePrefetcher();

    NodeCachePrefetcher(const NodeCachePrefetcher&) = delete;
    NodeCachePrefetcher& operator=(const NodeCachePrefetcher&) = delete;

    void request(std::string file_name);
    bool take(std::vector<Point3Di>& out);

private:
    void run();

    Loader loader_;
    std::mutex mutex_;
    std::condition_variable cv_;
    std::string file_name_;
    std::vector<Point3Di> points_;
    bool ok_ = false;
    std::exception_ptr error_;
    bool requested_ = false;
    bool ready_ = false;
    bool stop_ = false;
    std::thread thread_; // started in the constructor body, after every member above is initialized
};
