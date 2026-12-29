<!-- markdownlint-disable MD033 MD041 -->
<p align="center">
  <img src="assets/img/maintenancemanagerproplus.svg" alt="OctoPrint‑MaintenanceManagerProPlus icon" width="96" />
</p>
<h1 align="center">OctoPrint‑MaintenanceManagerProPlus</h1>
<!-- markdownlint-enable MD033 MD041 -->

[![License](https://img.shields.io/github/license/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=gnu&logoColor=white)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9--3.15-blue?style=flat-square&logo=python&logoColor=white)](https://www.python.org)
[![OctoPrint](https://img.shields.io/badge/OctoPrint-2.0.0%2B-blue?style=flat-square&logo=octoprint&logoColor=white)](https://octoprint.org)
[![Release](https://img.shields.io/github/v/release/Ajimaru/OctoPrint-MaintenanceManagerProPlus?sort=semver&style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/releases/latest)
[![Pre-release](https://img.shields.io/github/v/release/Ajimaru/OctoPrint-MaintenanceManagerProPlus?include_prereleases&sort=semver&label=pre-release&style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/releases)
[![Downloads](https://img.shields.io/github/downloads/Ajimaru/OctoPrint-MaintenanceManagerProPlus/total?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/releases)
[![Made with Love](https://img.shields.io/badge/made_with-%E2%9D%A4%EF%B8%8F-ff69b4?style=flat-square)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus)

**An odometer for your printer: print and power-on time, heater and fan hours, axis and extruder travel, tool changes.**\
**Maintenance tasks on those counters, or on days, tell you when belts, rails or the nozzle are due.**

<!-- markdownlint-disable MD033 -->
<p align="center">
  <img src="assets/img/task-list.png" width="588" alt="Task list with one task due, one due soon and the others in time">
  <br>
  <em>Task list – progress per trigger, due and due-soon tasks marked</em>
</p>

<br>

<p align="center">
  <img src="assets/img/counters.png" width="588" alt="Counters sub-tab with lifetime, last job, Trip A and Trip B">
  <br>
  <em>Counters – lifetime, last job and two resettable trips</em>
</p>

<!-- markdownlint-enable MD033 -->

## Highlights

- ⏱️ **Counts everything** – print time, power-on time, heater and fan run times, X/Y/Z travel, CoreXY motor travel, extruder travel and tool changes per tool head, filament changes, on serial, Klipper and Bambu printers
- 🌬️ **Air filters** – run time per filter from a fan, a heater, the print, a Panda Breath, the printer's own counter or a switch, with a replacement task
- 🔩 **Parts** – single parts such as `#1 Nozzle 0.4`, in stock (also several equal spares), installed or retired, with what each counted while installed; tasks count on them, *Done* swaps them
- 🧰 **Maintenance tasks** – every so many hours or metres, or at the latest after so many days; with the parts they use, kept in the history when done
- 🗂️ **Task history** – who did what and when, searchable by task, note, part and user, by date; export as CSV, Excel or PDF
- 📖 **Guides** – links to manuals, maintenance guides, videos and support pages, linked to tasks and parts and shown where the work is done
- 🛠️ **Maintenance mode** – blocks loading files and print starts while the printer is serviced, and stays off while a job is loaded; navbar, tab, API and a Home Assistant switch
- 📏 **Display units** – automatic, or fixed units for distances, extrusion and times
- 📅 **Schedule** – a month view with done tasks and projected due dates
- 🔔 **Alerts** – browser notices, MQTT messages and a warning at print start
- 🖨️ **Printer setup** – parts and fans detected for serial, Klipper and Bambu printers
- 🏠 **MQTT and Home Assistant** – counters and task states with autodiscovery
- 🚗 **Trips** – job counters and two trip meters next to the lifetime values
- 🗄️ **Shared database** – local SQLite, or one MySQL/MariaDB for several OctoPrint instances, each with its own data; copies the local data over

## About this fork

Forked from [viktak/OctoPrint-MaintenanceManager](https://github.com/viktak/OctoPrint-MaintenanceManager) (MQTT support),\
based on the original [OctoPrint-MaintenanceManager](https://github.com/OllisGit/OctoPrint-MaintenanceManager) by **OllisGit**.

> [!NOTE]
> I maintain this fork for my own printer setup with the help of
> AI, and if it helps others, even better. I have tested my changes to the best of my
> knowledge and ability; every change runs through an automated test suite, CI and security scanning
> (CodeQL, secret scanning). Disclosed here per the OctoPrint plugin guidelines. Issues
> and discussions are welcome.

## Installation

> [!CAUTION]
> This is a personal project, in an early development stage,
> and I make no guarantees about its functionality or safety.
> It has not been fully tested and should not be used in production environments.
> **Use at your own risk.**
> [!WARNING]
> Back up OctoPrint before installing. Coming from MaintenanceManager? Read the
> [migration notes](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/wiki/User-Guide#migrating-from-maintenancemanager) first.

In OctoPrint, open **Settings → Plugin Manager → Get More…**, paste this URL
under **… from URL**, click **Install** and restart OctoPrint:

```text
https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/archive/refs/heads/master.zip
```

The link installs the newest release from the `master` branch, for now a beta. Updates
arrive through OctoPrint's Software Update; to be offered further betas, select its
**Pre-release** channel there. All versions are on the
[releases page](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/releases).

## Documentation

Configuration, usage and development notes live in the **[wiki](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/wiki)**:

- [Configuration](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/wiki/Configuration) – printer setup, display, alerts and MQTT settings
- [User Guide](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/wiki/User-Guide) – counters, tasks, parts, guides, schedule, alerts and migration
- [MQTT](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/wiki/MQTT) – topics, payloads and Home Assistant discovery
- [Development Guide](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/wiki/Development-Guide) – architecture, hooks, REST API and code reference

## Code of Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).

## License

AGPL-3.0 – see [LICENSE](LICENSE). The original repository ships the GPLv3 text while its
code declares AGPLv3; this fork ships the AGPLv3 text to match. `utils/odometer.py` is derived
from OctoPrint's G-code interpreter, which is AGPLv3 as well.

## Support

- 🐛 [Issues](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/issues) – bug reports and feature requests
- 💬 [Discussions](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/discussions) – questions, ideas and show-and-tell

## 100% Badge Coverage

Every status and quality badge of this project, grouped by topic.

<!-- markdownlint-disable MD033 -->
<details>
<summary>Show all badges</summary>

### 🏗️ Build & Test

[![CI](https://img.shields.io/github/actions/workflow/status/Ajimaru/OctoPrint-MaintenanceManagerProPlus/ci.yml?branch=master&style=flat-square&label=CI&logo=githubactions&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/actions/workflows/ci.yml?query=branch%3Amaster)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/Ajimaru/OctoPrint-MaintenanceManagerProPlus/codeql.yml?branch=master&style=flat-square&label=CodeQL&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/actions/workflows/codeql.yml?query=branch%3Amaster)
[![Release](https://img.shields.io/github/actions/workflow/status/Ajimaru/OctoPrint-MaintenanceManagerProPlus/release.yaml?style=flat-square&label=release&logo=githubactions&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/actions/workflows/release.yaml)
[![Wiki sync](https://img.shields.io/github/actions/workflow/status/Ajimaru/OctoPrint-MaintenanceManagerProPlus/wiki-sync.yml?branch=master&style=flat-square&label=wiki&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/actions/workflows/wiki-sync.yml?query=branch%3Amaster)

### 🧪 Code Quality

[![Code style: Ruff](https://img.shields.io/badge/code%20style-ruff-261230?style=flat-square&logo=ruff&logoColor=D7FF64)](https://github.com/astral-sh/ruff)
[![Imports: isort](https://img.shields.io/badge/%20imports-isort-%231674b1?style=flat-square&labelColor=ef8336&logo=python&logoColor=white)](https://pycqa.github.io/isort/)
[![Code style: prettier](https://img.shields.io/badge/code_style-prettier-ff69b4?style=flat-square&logo=prettier&logoColor=white)](https://github.com/prettier/prettier)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?style=flat-square&logo=pre-commit&logoColor=white)](https://pre-commit.com/)
[![Codacy](https://img.shields.io/codacy/grade/652a6f82b22a48f99c2f62ca70e6d9bb/master?style=flat-square&logo=codacy&logoColor=white)](https://app.codacy.com/gh/Ajimaru/OctoPrint-MaintenanceManagerProPlus/dashboard?branch=master)
[![Coverage](https://img.shields.io/codecov/c/github/Ajimaru/OctoPrint-MaintenanceManagerProPlus/master?style=flat-square&logo=codecov&logoColor=white)](https://app.codecov.io/gh/Ajimaru/OctoPrint-MaintenanceManagerProPlus/tree/master)

### 🔄 Release

[![Versioning: PEP 440](https://img.shields.io/badge/versioning-PEP%20440-blue?style=flat-square&logo=python&logoColor=white)](https://peps.python.org/pep-0440/)
[![Release date](https://img.shields.io/github/release-date/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/releases)
[![Maintenance](https://img.shields.io/maintenance/yes/2026?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/graphs/commit-activity)

### 📊 Activity

[![Open issues](https://img.shields.io/github/issues/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/issues?q=is%3Aissue%20state%3Aopen)
[![Closed issues](https://img.shields.io/github/issues-closed-raw/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/issues?q=is%3Aissue%20state%3Aclosed)
[![Open PRs](https://img.shields.io/github/issues-pr/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/pulls?q=is%3Apr%20is%3Aopen)
[![Closed PRs](https://img.shields.io/github/issues-pr-closed/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/pulls?q=is%3Apr%20is%3Aclosed)
[![Last commit](https://img.shields.io/github/last-commit/Ajimaru/OctoPrint-MaintenanceManagerProPlus/master?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/commits/master)
[![Commit activity](https://img.shields.io/github/commit-activity/y/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/graphs/commit-activity)
[![Contributors](https://img.shields.io/github/contributors/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=github&logoColor=white)](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/graphs/contributors)

### 🧾 Metadata

![Code size](https://img.shields.io/github/languages/code-size/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=github&logoColor=white)
[![Security policy](https://img.shields.io/badge/security-policy-blue?style=flat-square&logo=github&logoColor=white)](SECURITY.md)
![Languages](https://img.shields.io/github/languages/count/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=github&logoColor=white)
![Top language](https://img.shields.io/github/languages/top/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=github&logoColor=white)

</details>
<!-- markdownlint-enable MD033 -->

---

![Stars](https://img.shields.io/github/stars/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=social&logo=github)
![Forks](https://img.shields.io/github/forks/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=social&logo=github)
![Watchers](https://img.shields.io/github/watchers/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=social&logo=github)

**Like this plugin?** ⭐ Star the repo and share it with the OctoPrint community!
