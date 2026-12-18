#pragma once

#include <condition_variable>
#include <cstddef>
#include <deque>
#include <exception>
#include <functional>
#include <mutex>
#include <thread>
#include <utility>
#include <vector>

//! Runs the cache writes of step 1 on background threads while the calling thread cuts the next node (compute_step_1).
//! A job carries its own points and file names, so the files get the same names and bytes as when written in place; only
//! the order in which they appear on disk changes. The jobs waiting in the queue are bounded by their size in bytes.
class CacheWriterPool
{
public:
    //! @param threads number of writing threads (at least 1)
    //! @param max_queued_bytes submit waits while more than this is queued
    CacheWriterPool(size_t threads, size_t max_queued_bytes);
    //! Drops the queued jobs and waits for the running ones, without rethrowing (the caller left without finish()).
    ~CacheWriterPool();
    CacheWriterPool(const CacheWriterPool&) = delete;
    CacheWriterPool& operator=(const CacheWriterPool&) = delete;

    //! Queues a job of the given size; the job returns false on a failed write. Once a job has failed, the queued jobs are
    //! dropped and no new ones are taken.
    //! @return false if a job has failed: the caller stops and calls finish()
    bool submit(std::function<bool()> job, size_t bytes);
    //! Waits for the running and queued jobs and stops the threads. Rethrows the first exception thrown by a job.
    //! @return false if a job failed
    bool finish();

private:
    void run();

    std::mutex mutex_;
    std::condition_variable work_, space_;
    std::deque<std::pair<std::function<bool()>, size_t>> queue_;
    size_t queued_bytes_ = 0;
    const size_t max_queued_bytes_;
    bool stop_ = false;
    bool failed_ = false;
    std::exception_ptr exception_;
    std::vector<std::thread> threads_;
};
