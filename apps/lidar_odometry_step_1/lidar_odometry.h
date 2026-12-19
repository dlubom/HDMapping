#pragma once

#include <iomanip>
#include <sstream>

#include "lidar_odometry_utils.h"
#include "recording_source.h"
#include "run_report.h"
#include "toml_io.h"
#include <HDMapping/HDMAPPING_ConfigureInfo.hpp>
#include <laszip/laszip_api.h>
#include <nlohmann/json.hpp>

#include <Core/export_laz.h>
#include <Core/session.h>

using Trajectory = std::map<double, std::tuple<Eigen::Matrix4d, double, RawIMUData>>;
//! Per-file spans load_data reports when asked, e.g. for a Gantt chart of the session.
struct InputFileSpans
{
    //! LAZ files paired with an IMU file, the first one included although load_data drops its points
    //! (count 0 for it with lazy_load_raw_clouds, which never reads it)
    std::vector<InputFileSpan> laz;
    //! IMU files the samples came from: imu****.csv, or MURATA_IMU's csv files when those are used
    std::vector<InputFileSpan> imu;
};

//! Use the default Step 1 preset shared by the CLI, GUI and managed operations.
void set_lidar_odometry_default_params(LidarOdometryParams& params);

bool load_data(
    std::vector<std::string>& input_file_names,
    LidarOdometryParams& params,
    std::vector<std::vector<Point3Di>>& pointsPerFile,
    Imu& imu_data,
    bool debugMsg,
    const OdometryControl& control = {},
    const fs::path& working_directory_override = {});
//! As above, and reports each input file's time span.
//! @param fileSpans receives the spans; reset first
bool load_data(
    std::vector<std::string>& input_file_names,
    LidarOdometryParams& params,
    std::vector<std::vector<Point3Di>>& pointsPerFile,
    Imu& imu_data,
    bool debugMsg,
    InputFileSpans& fileSpans,
    const OdometryControl& control = {},
    const fs::path& working_directory_override = {});
//! Loads any recording; the file-list overloads above open the folder as a LazCsvSource and continue here.
//! @param fileSpans receives the spans; reset first
bool load_data(
    const std::shared_ptr<RecordingSource>& source,
    LidarOdometryParams& params,
    std::vector<std::vector<Point3Di>>& pointsPerFile,
    Imu& imu_data,
    InputFileSpans& fileSpans);
void calculate_trajectory(
    Trajectory& trajectory, Imu& imu_data, LidarOdometryParams& params, bool debugMsg, const OdometryControl& control = {});
// pointsPerFile is read, and with lazy_load_raw_clouds loaded and freed file by file
bool compute_step_1(
    std::vector<std::vector<Point3Di>>& pointsPerFile,
    LidarOdometryParams& params,
    Trajectory& trajectory,
    std::vector<WorkerData>& worker_data,
    const std::atomic<bool>& pause,
    const OdometryControl& control = {});
// after a successful step 1: free the raw clouds (and the lazy loader) — nothing after step 1 reads them
void release_raw_clouds(std::vector<std::vector<Point3Di>>& pointsPerFile, LidarOdometryParams& params);
// remove params.working_directory_cache; call only once nothing reads worker_data[*].*_cache_file_name any more
void remove_cache(const LidarOdometryParams& params);
//! Smooths the trajectory. On a node cache file that cannot be read: false, @p error names the file, trajectory unchanged.
bool run_consistency(
    std::vector<WorkerData>& worker_data, const LidarOdometryParams& params, std::string& error, const OdometryControl& control = {});
void filter_reference_buckets(LidarOdometryParams& params, std::stop_token stop = {});
bool load_reference_point_clouds(
    const std::vector<std::string>& input_file_names, LidarOdometryParams& params, const OdometryControl& control = {});
bool save_result(
    std::vector<WorkerData>& worker_data,
    LidarOdometryParams& params,
    fs::path outwd,
    double elapsed_seconds,
    const OdometryControl& control = {});
bool save_parameters_toml(const LidarOdometryParams& params, const fs::path& outwd, double elapsed_seconds);
bool save_processing_results_json(const LidarOdometryParams& params, const fs::path& outwd, double elapsed_seconds);
bool save_trajectory_to_ascii(const std::vector<WorkerData>& worker_data, const fs::path& output_file_name, std::stop_token stop = {});
std::string save_results_automatic(
    LidarOdometryParams& params, std::vector<WorkerData>& worker_data, const std::string& working_directory, double elapsed_seconds);
std::vector<WorkerData> run_lidar_odometry(const std::string& input_dir, LidarOdometryParams& params);
// bool SaveParametersToTomlFile(const std::string &filepath, const LidarOdometryParams &params);
// bool LoadParametersFromTomlFile(const std::string &filepath, LidarOdometryParams &params);

bool save_failed_run_report(LidarOdometryParams& params, const fs::path& output, const std::string& error);

bool save_run_status_report(LidarOdometryParams& params, const fs::path& output, const std::string& status, const std::string& error);
