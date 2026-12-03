# Security Policy

## Supported versions

Security fixes are provided for the latest released version. Please make sure
you are running the most recent release before reporting an issue.

## Security model

How MaintenanceManagerProPlus handles maintenance data and connections:

- **Permissions.** Viewing tasks, counters, the schedule and the history needs
  a logged-in OctoPrint user. Adding, changing, deleting and completing tasks
  and resetting trip counters need the plugin's *Manage maintenance* permission
  (admins only by default). The printer setup and the MQTT status need
  OctoPrint's *Settings* permission.
- **Local storage.** Tasks, counters and the history live in a SQLite database
  in the plugin's data folder.
- **MQTT.** Off by default. Publishing goes through the OctoPrint-MQTT plugin,
  which holds the broker connection and its credentials. The plugin subscribes
  only to announcements (Home Assistant's birth message, its own status and
  discovery topics) to publish again; no MQTT message can change tasks or
  counters.
- **Printer queries.** With the Moonraker connector, the printer setup reads
  Klipper printer objects through the connector's connection, or over HTTP with
  the connector's host, port and API key. These queries only read.

## Reporting a vulnerability

**Please do not open a public GitHub issue for security vulnerabilities.**

Report it privately through GitHub's
[private vulnerability reporting](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/security/advisories/new)
or by email to **ajimaru_gdr [at] pm [dot] me**. Include:

- A description of the vulnerability and its potential impact.
- Steps to reproduce or a proof-of-concept (if safe to share).
- Any suggested mitigations you are aware of.

You will receive an acknowledgement of your report, followed by a status update
once it has been reviewed. If the issue is confirmed, a patch and coordinated
disclosure will follow as quickly as possible.

## Scope

Issues in scope for this project:

- Authentication or authorization bypasses in the plugin's API endpoints.
- Changes to tasks, counters or settings by users without the required
  permission, including over MQTT.
- Arbitrary file read/write via plugin settings or API.
- Script injection through task data shown in the UI.
- Denial of service caused by the plugin's tracking or MQTT logic.

Out of scope:

- Vulnerabilities in OctoPrint itself — please report those to the
  [OctoPrint project](https://github.com/OctoPrint/OctoPrint/security).
- Vulnerabilities in the OctoPrint-MQTT plugin, the MQTT broker or Home
  Assistant — please report those to the respective project.
- Issues that require physical access to the OctoPrint host.
