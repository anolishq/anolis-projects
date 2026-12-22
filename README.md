# anolis-projects

Realization projects for the [anolis](https://github.com/anolishq/anolis) runtime platform.

Each subdirectory of `projects/` is an independent, self-contained application project: a `machine-profile.yaml`, runtime configs, provider configs, and (where the project uses them) behavior trees for a specific physical deployment target.

## Projects

| Directory                                            | Description                                                          | Status |
| ---------------------------------------------------- | -------------------------------------------------------------------- | ------ |
| [`projects/bioreactor-dual-dosing/`](projects/bioreactor-dual-dosing/) | Stirred bioreactor with dual dosing, temperature, pH, and DO sensing | Active |
| [`projects/bioreactor-twin-vessel/`](projects/bioreactor-twin-vessel/) | Two vessels with bioreactor-dual-dosing's stirring and heating and its room-air sensor, for testing stirring, heating and the exhaust conditioner | Active |
| [`projects/bioreactor-lab-grade/`](projects/bioreactor-lab-grade/) | Lab-grade successor to bioreactor-dual-dosing, adding off-gas CO2 and O2 and an RTD; placeholder | Planned |
| [`projects/mixed-bus-dev/`](projects/mixed-bus-dev/) | `bread0` + `ezo0` shared-I2C development and validation profile      | Dev    |
| [`projects/i2c-sensor-bench/`](projects/i2c-sensor-bench/) | Vendor I2C sensor breakouts on their own bus, for testing providers | Dev    |

## Conventions

- **One directory per deployment target.** Each project owns its runtime YAML variants and provider YAML configs, plus behavior XML trees where it uses them. `install.sh --project <dir>` reads a project's `machine-profile.yaml` (which must have a `components:` block), `config/` and `behaviors/`; the workbench imports a project's `machine-profile.yaml`, `config/`, `behaviors/` and any other top-level directory the profile references, verbatim.
- **Names.** `<machine>-<what sets it apart>`: lowercase letters, digits and hyphens, with no version number, host or site. The directory name, `machine_id` and the project name in the config paths are the same; the workbench does not save or launch a project whose config paths name anything but its `machine_id`. `install.sh` rewrites only paths whose project name uses those characters.
- **Runtime name.** `runtime.name` is the machine's identity: the runtime tags every telemetry row with it and starts every run id with it ([configuration schema](https://github.com/anolishq/anolis/blob/main/docs/configuration-schema.md#runtime)). A project that is one machine uses its `machine_id` as `runtime.name` in every runtime config, so switching variants does not make it a different machine. `mixed-bus-dev` runs on more than one host, a Linux machine and Windows mock setups, so each of its variants keeps its own name.
- **Tags.** A release of a project is tagged `<project>-X.Y.Z`. The tag fixes the project's files and the component versions its profile pins. It does not cover a `runtime.yaml` edited on the machine, parameters changed during a run, slice firmware, or packages installed from apt, such as InfluxDB and Grafana.
- **No generated artifacts committed.** `.anpkg` files are gitignored.
- **Schema CI.** Each project's `machine-profile.yaml` is validated against the **canonical** machine-profile schema (published with every [anolis](https://github.com/anolishq/anolis) release; this repo pins the release in [`schema-source.json`](schema-source.json), Renovate bumps it) on every push to `main` and every pull request targeting `main`.
- **Provider binary paths.** Runtime configs under `config/` reference sibling-repo build outputs; for a project that pins `components:`, `install.sh` fetches the provider binaries pinned in `machine-profile.yaml` and rewrites those paths. See each project's `README.md` (and, for bioreactor-dual-dosing, `docs/runbook.md`) for setup steps.

## Renamed projects

| Was | Now |
| --- | --- |
| `bioreactor-v1` | `bioreactor-dual-dosing` |
| `bioreactor-v1-mechtwin` | `bioreactor-twin-vessel` |
| `bioreactor-v2` | `bioreactor-lab-grade` |

Every commit from before the rename holds the old directory names. `bioreactor-dual-dosing-0.2.0` is on such a commit, so its project is in `projects/bioreactor-v1/` and installs under that name.

### Switching an installed machine

Do this between runs: the install in step 1 and the restart in step 3 each restart the runtime, which closes an open run as abandoned.

1. Install from the new directory. This adds `/opt/anolis/projects/<new name>/` and keeps both the old directory and the existing `runtime.yaml`, which still names the old one for its provider configs and its behavior tree. `install.sh` warns about the provider configs, not about the tree.
2. Note any edits made in `/opt/anolis/config/runtime.yaml`, and keep a copy of it.
3. Copy the variant the machine runs over it, from `/opt/anolis/projects/<new name>/config/`, make the edits again, and restart `anolis-runtime` (for the automation variant, [quickstart §3](projects/bioreactor-dual-dosing/docs/quickstart-on-pi.md)). Do not use `--replace-config` on a machine that runs automation: without `--variant` it installs `manual`, with automation and telemetry off, and it refuses the automation variant.
4. If the workbench runs on the machine, restart it too (`sudo systemctl restart anolis-workbench` where it is a service): it picks up the installed project when it starts. It keeps an entry for the old name, which still shows the old configs: open the new one.
5. Check that `grep projects/ /opt/anolis/config/runtime.yaml` names only the new directory. The old one can then be removed.

## Runtime names

Each variant used to set its own `runtime.name`. A project that is one machine now uses its `machine_id` in all of them:

| Project | Was | Now |
| --- | --- | --- |
| `bioreactor-dual-dosing` | `bioreactor-manual`, `bioreactor-telemetry`, `bioreactor-automation`, `bioreactor-full` | `bioreactor-dual-dosing` |
| `bioreactor-twin-vessel` | `mechtwin-manual`, `mechtwin-telemetry`, `mechtwin-automation` | `bioreactor-twin-vessel` |
| `i2c-sensor-bench` | `i2c-sensor-bench-manual` | `i2c-sensor-bench` |

An installed machine keeps its name until its `/opt/anolis/config/runtime.yaml` changes: an upgrade keeps that file. It takes the new name when a variant is copied over it, as in step 3 above, or when its `name:` line is edited, and then the runtime restarts. Do either between runs. Two `install.sh` options also change the file: `--replace-config` installs a variant from the project, with the new name, and `--rollback` restores the previous file, with the name it had.

From then on, the machine's telemetry rows carry the new `runtime_name` and its new runs start with the new name. Rows and runs from before keep the old name, so a dashboard or query that spans the change has to select both names, and a process dashboard generated for the old name has to be generated again. The software-stop latch is keyed by the config directory and is not affected.

## Deployment

This repo holds deployment descriptors (examples/config) plus a few per-project helper scripts (host prep, workbench bootstrap, HTTP validation). Building and
installing a deployment is handled by `install.sh` in the
[anolis](https://github.com/anolishq/anolis) repo — an online install driven by a
config, or `install.sh --stage` to build an offline bundle locally. No packaging
machinery (bundle CI, systemd units, config rendering) lives here.

## Getting Started

Clone this repo alongside the other anolis repos:

```
anolis/
anolis-projects/           ← this repo
anolis-provider-bread/
anolis-provider-ezo/
```

Follow the runbook in the project you want to deploy:

- [Dual-dosing bioreactor runbook](projects/bioreactor-dual-dosing/docs/runbook.md)

## License

[AGPL-3.0](LICENSE)
