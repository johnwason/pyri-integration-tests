# PyRI Integration Tests

Integration and end-to-end tests for the PyRI Open Source Teach Pendant. The unit tests for each package live in that
package's repository. This repository tests the packages working together:

- **Service tests:** start `pyri-core` and the
  [Robot Raconteur mini training simulator](https://github.com/robotraconteur/robotraconteur-mini-training-sim) (UR5e
  robot, vacuum gripper and overhead camera, run with `--headless`), then drive the PyRI services as a Robot Raconteur
  client.
- **Browser tests:** drive the WebUI with [Playwright](https://playwright.dev/python/).

The tests run in podman, so the services and Robot Raconteur discovery stay off the local network.

## Status

This repository is being set up as part of the PyRI 0.4.0 modernization. The tests are not written yet.
