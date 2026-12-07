# Python Bindings for HDMapping

Here, Python bindings for the general registration process are available. To compile the bindings when building the project, select `BUILD_WITH_PYBIND` option in the CMake project. This will create the bindings for step 1 and step 2 of the registration process.

**Make sure to set the same Python interpreter that you plan to use in your project where you require bindings.**

The bindings can be freely imported to Python after compilation and used to speed up the processing once the suitable parameters for the given dataset are known and GUI is not anymore required for the experimentation. Add the build's `bin` directory to `PYTHONPATH`. Run the [Step 1 and Step 2 example](example.py) with `python pybind/example.py /path/to/continousScanning_0000`. The following example also exports a merged cloud.

```
import Release.core_py as core
import Release.lidar_odometry_py as lo
from pathlib import Path

# Fill the input directory and desired working directory
DATA_DIR = ...
WORKING_DIR = ...
OUTPUT_DIR = ...

session = core.Session()

lo_params = lo.LidarOdometryParams()
lo_params.decimation = 0.01
lo_params.in_out_params_indoor.resolution_X = 0.1
lo_params.in_out_params_indoor.resolution_Y = 0.1
lo_params.in_out_params_indoor.resolution_Z = 0.1
lo_params.in_out_params_outdoor.resolution_X = 0.3
lo_params.in_out_params_outdoor.resolution_Y = 0.3
lo_params.in_out_params_outdoor.resolution_Z = 0.3
lo_params.filter_threshold_xy_inner = 0.3
lo_params.filter_threshold_xy_outer = 70.0
lo_params.nr_iter = 100  
lo_params.sliding_window_trajectory_length_threshold = 200
lo_params.distance_bucket = 0.2
lo_params.polar_angle_deg = 10.0
lo_params.azimutal_angle_deg = 10.0
lo_params.robust_and_accurate_lidar_odometry_iterations = 20
lo_params.max_distance_lidar = 30.0
lo_params.use_robust_and_accurate_lidar_odometry = False
lo_params.fusionConventionNed = True
lo_params.fusionConventionNwu = False
lo_params.fusionConventionEnu = False
lo_params.threshold_nr_poses = 20
lo_params.num_constistency_iter = 10   
lo_params.threshould_output_filter = 0.3 

worker_data = lo.run_lidar_odometry(DATA_DIR, lo_params)
current_output_dir = lo.save_results_automatic(
    lo_params, worker_data, WORKING_DIR, 0.0
)
session.load(str(Path(current_output_dir) / "session.mjs"), False, 0.1, 0.1, 0.1, False)
core.save_all_to_las(session, str(Path(OUTPUT_DIR) / "all_lo.laz"))
```

Multi-view registration:

```
from pathlib import Path
import Release.multi_view_tls_registration_py as mvr

SESSION_PATH = Path(current_output_dir) / "session.mjs"
mvr_params = mvr.TLSRegistration()
mvr_params.use_icp = True
mvr_params.save_poses = True
mvr.run_multi_view_tls_registration(str(SESSION_PATH), mvr_params, current_output_dir)
```
