#include "node_cache_prefetcher.h"

#include <utility>

NodeCachePrefetcher::NodeCachePrefetcher(Loader loader)
    : loader_(std::move(loader))
{
    if (!loader_)
    {
        loader_ = [](const std::string& file_name, std::vector<Point3Di>& out)
        {
            return load_vector_data(file_name, out);
        };
    }
    thread_ = std::thread(
        [this]
        {
            run();
        });
}

NodeCachePrefetcher::~NodeCachePrefetcher()
{
    {
        std::lock_guard<std::mutex> lock(mutex_);
        stop_ = true;
    }
    cv_.notify_all();
    thread_.join();
}

void NodeCachePrefetcher::request(std::string file_name)
{
    {
        std::lock_guard<std::mutex> lock(mutex_);
        file_name_ = std::move(file_name);
        requested_ = true;
        ready_ = false;
    }
    cv_.notify_all();
}

bool NodeCachePrefetcher::take(std::vector<Point3Di>& out)
{
    std::unique_lock<std::mutex> lock(mutex_);
    cv_.wait(
        lock,
        [this]
        {
            return ready_;
        });
    ready_ = false;
    out = std::move(points_);
    points_ = {};
    if (error_)
        std::rethrow_exception(std::exchange(error_, nullptr));
    return ok_;
}

void NodeCachePrefetcher::run()
{
    std::unique_lock<std::mutex> lock(mutex_);
    for (;;)
    {
        cv_.wait(
            lock,
            [this]
            {
                return stop_ || requested_;
            });
        if (stop_)
            return;
        requested_ = false;
        const std::string file_name = file_name_;
        lock.unlock();

        std::vector<Point3Di> points;
        bool ok = false;
        std::exception_ptr error;
        try
        {
            ok = loader_(file_name, points);
        } catch (...)
        {
            error = std::current_exception();
        }

        lock.lock();
        points_ = std::move(points);
        ok_ = ok;
        error_ = error;
        ready_ = true;
        cv_.notify_all();
    }
}
