# Progress-based damping in HDMapping Step 1

I compared the fixed damping schedule in Step 1 with a schedule based on how much the fit had improved, using one Mandeye recording of an underground car park. **I recommend a 0.3% improvement threshold and a cap of 200 iterations.** After aligning each map independently to a reference scan, I got the best agreement at an iteration count close to that of the existing method. **For a faster setting, I suggest a 1% threshold and a cap of 30 iterations.** It improved agreement with the reference under both alignment protocols.

## Why I changed the damping schedule

Step 1 fits successive trajectory windows against a growing map. The poses estimated for one window determine where its points enter the map and what geometry later windows are fitted against.

In the version I tested, Step 1 multiplies the damping by ten every ten iterations regardless of how the fitting error changes. Higher damping reduces the computed step. The stopping criterion also checks the size of that step. **Increasing damping can therefore satisfy the stopping criterion by making the step small.** A small step can mean that the poses already fit well, or that damping has strongly limited the correction. A fixed schedule can suppress corrections that are still improving the fit. It can also keep iterating after the fit has effectively stopped improving. [Damping schedule and stopping criterion in HDMapping](https://github.com/MapsHD/HDMapping/blob/48a5bd0eacf3ded7612c50d2d006bb08e5c1a835/apps/lidar_odometry_step_1/lidar_odometry_utils_optimizers.cpp#L2210-L2222)

In the alternative I tested, I check the relative decrease in fitting error over the last ten iterations at each damping update. I measure the cost of fitting the points to the local NDT map plus the cost of departing from the motion model. I increase the damping only when the error decreases by less than the chosen threshold. As long as the fit improves by at least that threshold, the damping stays where it is. The small-step criterion and iteration cap still determine when to end a window. With zero-based indices, the first increase in damping affected the step at index 11 in every window under the existing schedule. With the recommended setting it most often affected the step at index 21.

## How I compared the maps

I used one complete Mandeye recording from the Underground Parking Dataset and an independent terrestrial laser scan (TLS) of the car park. Each run processed the same data in 2,622 successive windows. I tested three improvement thresholds (0.3%, 0.5%, and 1%) with iteration caps of 30, 100, 200, 500, and 1,000. I also ran the existing schedule with its usual stopping criterion on this dataset and with caps of 30 and 100. The HDMapping revision underlying the measurement build was `48a5bd0e`. The output from the existing schedule was byte-for-byte identical with and without iteration-error logging. [Underground Parking Dataset revision](https://huggingface.co/datasets/MichalPelka/UndegroundParkingDataset/tree/3b5976b93664d9d1a8bf55c8e418e7d21127a859)

For the main comparison, I aligned each map independently to the TLS scan using rigid ICP. Then I measured distances to the nearest TLS point in the overlapping area. Independent alignment lets me assess map shape after removing overall translation and rotation. I also applied the transform found for the existing method to every map, so this second comparison includes changes in the overall placement of each map. I computed the mean over points in the comparison area within 250 mm of the TLS scan.

| Setting | Independent alignment, median / mean [mm] | Shared transform, median / mean [mm] | Mean iterations |
|---|---:|---:|---:|
| Existing method | 26.937 / 35.586 | 26.937 / 35.586 | 174.52 |
| Existing method, cap 30 | 25.810 / 34.454 | 27.272 / 35.618 | 30 |
| Existing method, cap 100 | 26.743 / 35.344 | 27.294 / 35.693 | 100 |
| **Recommended, 0.3% / 200** | **25.615 / 34.345** | **26.096 / 34.709** | **185.31** |
| **Fast, 1% / 30** | **26.120 / 34.777** | **26.039 / 34.737** | **30** |

**Recommended setting.** After independently aligning the maps, the median TLS distance fell by 1.322 mm and the mean by 1.241 mm compared with the existing method. Both measures also fell under the shared transform. The recommended setting took about 185 iterations per window, compared with 175 under the existing method.

**Fast setting.** Every window reached the 30-iteration cap. To see the effect of the cap alone, I ran the existing method at the same cap. Its median TLS distance went down after independent alignment and up under the shared transform. The fast setting with progress-based damping improved both the median and mean under both alignments.

## What the run times can and cannot show

I used two Windows PCs for these runs, which I call SIJUPC and OLA below. I ran both new settings on OLA with iteration logging enabled. I measured 111.17 s for the fast setting and 397.83 s for the recommended setting, so on that PC the fast setting took about 28% of the odometry time of the recommended one. I ran the existing method in this series on SIJUPC, where it took 282.30 s with iteration logging and 232.87 s without it. I have no run of the existing method on OLA in the same series, so the similar iteration counts do not tell me whether the recommended setting takes a similar time.

In an earlier baseline measurement I ran the same official build with the same car-park settings on both PCs. Two runs took on average 225.19 s of odometry on SIJUPC and 308.07 s on OLA. That shows the scale of the difference between the two PCs for that build. Comparing the time of either new setting with the existing method needs a set of runs on one PC with the same level of logging.

## What a cap of 1,000 iterations adds

With the existing method, the median relative drop in fitting error from around iteration 20 to the end of the window was 0.00155%. Windows still ran for 162–192 iterations. With the 0.3% threshold and a cap of 1,000, the median drop from around iteration 20 was 0.00174%, and the drop from around iteration 100 was just 0.00055%. In that run, windows ended after 172–272 iterations.

| Cap at the 0.3% threshold | Windows that reached the cap | Independent alignment, median / mean [mm] | Shared transform, median / mean [mm] |
|---|---:|---:|---:|
| 100 | 2,622 | 26.600 / 35.244 | 26.780 / 35.366 |
| 200 | 71 | 25.615 / 34.345 | 26.096 / 34.709 |
| 500 | 0 | 26.271 / 34.907 | 26.176 / 34.807 |
| 1,000 | 0 | 26.271 / 34.907 | 26.176 / 34.807 |

At the 0.3% threshold, raising the cap from 100 to 200 improved the map. Raising it to 500 made the TLS result worse under both alignments. I compared the cloud and trajectory files between the 500 and 1,000 caps at each of the three improvement thresholds. Each pair was byte-for-byte identical. The longest-running window needed 332 iterations. In the 1% / 500 run I did get smaller distances with the shared transform (25.773 mm median and 34.634 mm mean). I recommend 0.3% / 200 based on the primary comparison of map geometry after independent alignment.

## Scope of the result

I evaluated both settings on the same recording I used to choose them. Adjacent windows share the trajectory and the growing map, so these results describe a single case. When I changed only the small-step threshold in the existing method, the median TLS distance moved by up to 0.426 mm after independent alignment and up to 0.963 mm with the shared transform. The recommended setting's improvement after independent alignment (1.322 mm) exceeded the shift seen in that check. Its improvement under the shared transform (0.841 mm) was within that range.

At the end of each window, I also measured how far the points were from nearby planes in the growing map. Both settings had a slightly higher median distance than the existing method, and the direction of the difference varied along the route. Each method builds the map used for its own local measurement. My recommendation is to base damping on observed progress, supported here by better agreement between the **whole parking map** and the TLS scan.
