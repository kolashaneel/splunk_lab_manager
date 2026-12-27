# Splunk GCP Lab Manager

An interactive Python CLI utility for provisioning, monitoring, and tearing down **Splunk Enterprise** and **Splunk Universal Forwarder** lab infrastructure on Google Cloud Platform (GCP).

Built with a `rich`-powered terminal UI, **Splunk GCP Lab Manager** reserves regional static IPs, creates Compute Engine VMs in parallel with automatic same-region zone fallback, installs Splunk via VM startup scripts with live guest-attribute progress tracking, and maintains a managed OpenSSH/Tabby configuration block.

## Video Demo

[![Splunk GCP Lab Manager video demo](https://img.youtube.com/vi/pmmorW2PZ0s/hqdefault.jpg)](https://www.youtube.com/watch?v=pmmorW2PZ0s&t=5s)

Select the thumbnail to watch the demo on YouTube.

## Table of Contents

* [Features](#features)
* [Video Demo](#video-demo)
* [Included Topologies](#included-topologies)
* [Windows / WSL Installation](#windows--wsl-installation)
* [GCP Account and Safety](#gcp-account-and-safety)
* [Prerequisites & Installation](#prerequisites--installation)
* [Firewall Ports (Manual GCP Console Setup)](#firewall-ports-manual-gcp-console-setup)
* [Configuration](#configuration)
* [Usage](#usage)
* [Topology Format](#topology-format)
* [Generated State & SSH Entries](#generated-state--ssh-entries)
* [Startup Installation & Monitoring](#startup-installation--monitoring)
* [Project Structure](#project-structure)
* [Teardown & Notes](#teardown--notes)

## Features

* **Predefined & Custom Topologies:** Deploy included `.conf` topologies or drop your own into `topologies/`.
* **Parallel Provisioning & Fast Teardown:** Reserves static IPs, creates VMs concurrently, and deletes active labs rapidly using `--no-graceful-shutdown`.
* **Automatic Zone Fallback:** Automatically retries other `UP` zones in the same region if a preferred zone reports `ZONE_RESOURCE_POOL_EXHAUSTED`.
* **Interactive Splunk Version Selection:** Fetches available Splunk Enterprise and Universal Forwarder releases, auto-matches the UF version to your selected Enterprise version, or accepts custom `.tgz` / `.tar.gz` / `gs://` URLs.
* **Live Startup Progress Tracking:** Polls GCP guest attributes (`splunk/status`) in real time with a live `rich` status table.
* **Managed OpenSSH / Tabby Config:** Automatically inserts and cleans up a managed host block in your SSH config with multi-site prefix grouping and WSL/Windows path support.
* **Clean Lab Switching:** Detects existing lab resources (`managed-by=splunk-lab`) and removes VMs, static IPs, SSH entries, and `.active_lab.json` before deploying a new topology.

## Included Topologies

Topology files are located in [`topologies/`](topologies/):

* `standalone.conf`
* `distributed.conf`
* `idx_cluster.conf`
* `full_cluster.conf`
* `multisite_idx_cluster.conf`
* `multisite_shc.conf`
* `multisite_stretched_shc.conf`

## Windows / WSL Installation

This repository must be installed and run inside **Windows Subsystem for Linux (WSL)**. On Windows, follow the [How to Setup WSL](https://docs.learnsplunkeasy.workers.dev/Lab%20Environment%20Setup/1.%20WSL%20Setup/How%20To%20Setup%20WSL/) guide to install and configure WSL.

After WSL is installed, open a WSL terminal and clone the repository inside the WSL environment (for example, under `~/projects`). Run all setup and manager commands from that WSL terminal.

## GCP Account and Safety

> **Warning:** Use a dedicated GCP **free-trial account** for this lab. Do **not** use a normal or production GCP account.

This project was built and tested in a 90-day GCP free-trial account. If you choose to use it with a real or paid account, do so at your own risk—lab provisioning creates billable resources and teardown deletes matching VMs and static IP addresses.

Set up GCP in this order:

1. [Create a GCP account](https://docs.learnsplunkeasy.workers.dev/Lab%20Environment%20Setup/2.%20GCP%20Setup/1.%20gcp_account_creation/)
2. [Create SSH keys](https://docs.learnsplunkeasy.workers.dev/Lab%20Environment%20Setup/2.%20GCP%20Setup/2.%20create%20SSH%20Keys/)
3. [Set up the GCP CLI on WSL Ubuntu](https://docs.learnsplunkeasy.workers.dev/Lab%20Environment%20Setup/2.%20GCP%20Setup/3.%20google_cloud_cli_setup/)

## Prerequisites & Installation

### Requirements

* Windows with WSL installed (running from a WSL Linux terminal)
* Python 3
* Google Cloud CLI (`gcloud`), authenticated with an active project
* `curl`
* GCP permissions for Compute Engine instances, regional addresses, zones, networking, and guest attributes
* Local SSH key and OpenSSH config access for generated Tabby/SSH entries

### Install

```bash
git clone https://github.com/kolashaneel/splunk_lab_manager.git
cd splunk_lab_manager
chmod +x setup.sh lab_manager.sh
```

The launcher scripts are tracked as executable, but `chmod +x` ensures they
can be run directly if file permissions were changed or the files were copied
to a filesystem that does not preserve executable bits.

## Firewall Ports (Manual GCP Console Setup)

Firewall rules are **intentionally not automated** by this tool. You should create and manage them directly in the **GCP Console** so you build hands-on familiarity with the network ports required by Splunk components.

> **Ingress vs. Egress:** You only need to configure **Ingress (inbound)** allow rules. GCP VPC networks allow all **Egress (outbound)** traffic by default, and GCP firewalls are stateful.

### Required Ports

| Port | Protocol | Service / Purpose | Scope |
| :--- | :--- | :--- | :--- |
| **22** | TCP | SSH access (Tabby / OpenSSH) | External (your IP) |
| **8000** | TCP | Splunk Web UI | External (your IP) |
| **8089** | TCP | Splunk Management / REST API (deployment, clustering, search head communication) | Internal / External |
| **9997** | TCP | Splunk Indexing / Data Receiving (UF / HF to Indexers) | Internal |
| **9887** | TCP | Indexer Cluster Replication (Indexer-to-Indexer) | Internal |
| **8191** | TCP | KV Store (MongoDB / SHC / Enterprise) | Internal |
| **8088** | TCP | HTTP Event Collector (HEC) | Internal / External |
| **514** | TCP / UDP | Syslog (optional, if configured) | Internal |

### How to Create the Rule in GCP Console

1. Open the **GCP Console** and navigate to **VPC network** → **Firewall**.
2. Click **Create Firewall Rule**.
3. Configure the rule:
   * **Name:** e.g., `splunk-lab-allow-ingress`
   * **Network:** `default` (or your lab VPC)
   * **Direction of traffic:** **Ingress**
   * **Action on match:** **Allow**
   * **Targets:** **All instances in the network** (or specific target tags if you prefer)
   * **Source IPv4 ranges:** Your public IP (`<your-ip>/32`) for external access, or `0.0.0.0/0` for temporary lab testing (and your VPC subnet CIDR for internal node-to-node traffic)
   * **Protocols and ports:** Select **Specified protocols and ports** and enter:
     * **TCP:** `22, 8000, 8088, 8089, 8191, 9887, 9997` (plus `514` if using Syslog)
     * **UDP:** `514` *(optional, only if using Syslog)*
4. Click **Create**.

> **Tip:** For better lab security, restrict external access on ports `22` and `8000` to your own IP address (`/32`), and allow inter-node Splunk ports (`8089`, `9997`, `9887`, `8191`, `8088`) internally within your VPC subnet.

## Configuration

Run the interactive setup wizard from the repository root with:

```bash
./setup.sh
```

`setup.sh` resolves the repository directory automatically and starts
`scripts/setup.py`, so it can also be run from another working directory:

```bash
/path/to/splunk_lab_manager/setup.sh
```

The Python setup wizard can be run directly from the repository root as an
alternative:

```bash
python3 scripts/setup.py
```

The wizard verifies your `gcloud` CLI installation, active GCP account, and configured project, then writes [`settings.conf`](settings.conf):

```ini
[ssh_settings]
ssh_config_path = /mnt/c/Users/<user>/.ssh/config
ssh_user = <ssh-user>
ssh_key = C:\Users\<user>\.ssh\<private_key>
```

The setup script asks for the SSH configuration file path, SSH user, and SSH
private-key path. It also asks whether to continue when a prerequisite check
fails or is not configured and, before writing, asks for confirmation to save
the settings. It may exit setup if an answer is not provided in an
interactive terminal.

> **Note:** When integrating with **Tabby** on Windows from WSL, use the WSL mount path (e.g., `/mnt/c/Users/.../.ssh/config`) for `ssh_config_path` and the Windows path for `ssh_key`.

## Usage

Launch the interactive Lab Manager from the repository root:

```bash
./lab_manager.sh
```

`lab_manager.sh` changes to the repository directory before starting
`scripts/main.py`, so it can be invoked from another working directory:

```bash
/path/to/splunk_lab_manager/lab_manager.sh
```

Arguments passed to `lab_manager.sh` are forwarded to `scripts/main.py`.
For direct Python usage from the repository root:

```bash
python3 scripts/main.py
```

### Menu Options

* **`1`–`N` (Topology Number):** Deploy a topology (or tear down and replace the active lab)
* **`s`:** Show active VMs, external IP addresses, and live Splunk setup status
* **`d`:** Destroy all active lab VMs, static IP addresses, and managed SSH entries
* **`q`:** Quit

### Splunk Installation Prompts

When deploying a topology containing Enterprise and/or Universal Forwarder nodes, you can choose to:

* Skip installation
* Select a release fetched from Splunk download pages (UF automatically highlights the version matching your selected Enterprise release)
* Enter a custom `.tgz`, `.tar.gz`, or `gs://` package URL (`c`)
* Auto-resolve the package directly on each VM (`a`)

## Topology Format

Each `[section]` in a topology `.conf` file represents a VM name:

```ini
[splunk-standalone]
server_type = splunk_enterprise
role = all_in_one
site = site1
zone = us-central1-a
region = us-central1
machine-type = e2-medium
image-family = ubuntu-2204-lts
image-project = ubuntu-os-cloud
boot-disk-size = 25GB
address = splunk-standalone-ip
```

### Required Keys

* `zone`
* `region`
* `machine-type`
* `image-family`
* `image-project`
* `boot-disk-size`
* `address`

### Universal Forwarder Detection

A node is treated as a **Universal Forwarder** when:

* `server_type` is `splunk_universal_forwarder`, **or**
* `group` / `role` contains `splunk_uf`, `universal_forwarder`, or `uf`, **or**
* The VM name starts with `splunk-uf`.

To add a custom topology, create `topologies/<name>.conf` and relaunch
`lab_manager.sh` (or `scripts/main.py` directly).

## Generated State & SSH Entries

* **`.active_lab.json`**: Tracks the active topology, VM zones, static IPs, and install settings (ignored by git).
* **Managed SSH Config Block**: `scripts/generators.py` writes host entries between:

  ```text
  # >>> SPLUNK_LAB_MANAGER START >>>
  ...
  # <<< SPLUNK_LAB_MANAGER END <<<
  ```

* Multi-site topologies automatically group and prefix host aliases by `site` (e.g., `site1-splunk-idx1`).
* Destroying or replacing the lab cleanly removes both `.active_lab.json` and the managed SSH block.

## Startup Installation & Monitoring

When installation is enabled, VMs are provisioned with [`scripts/startupscript.sh`](scripts/startupscript.sh) and metadata (`enable-guest-attributes=TRUE`, `splunk-product`, and optional `splunk-tar-url`). The script:

* Downloads or resolves the selected Splunk archive
* Installs Splunk Enterprise under `/opt/splunk` or Universal Forwarder under `/opt/splunkforwarder`
* Starts the service
* Reports progress via the `splunk/status` GCP guest attribute

You can press `Ctrl+C` during live tracking without interrupting VM-side installation, and check progress later with `[s]`. To inspect startup logs directly on a VM:

```bash
sudo journalctl -u google-startup-scripts.service -n 100
```

## Project Structure

```text
splunk_lab_manager/
├── setup.sh                 # Launcher for scripts/setup.py
├── lab_manager.sh           # Launcher for scripts/main.py
├── scripts/
│   ├── main.py              # Interactive CLI menu & version selection
│   ├── setup.py             # Prerequisite checker & settings.conf wizard
│   ├── lab.py               # Lab deploy, zone fallback, status & teardown
│   ├── gcloud.py            # Parallel gcloud runner & guest-attribute polling
│   ├── generators.py        # Managed OpenSSH / Tabby config generator
│   ├── config.py            # settings.conf & topology .conf loader/validator
│   ├── banner.py            # Rich CLI banner and mascot
│   ├── splunk_url.py        # Splunk Enterprise & UF release URL fetcher
│   ├── ui.py                # Shared Rich console & progress helpers
│   └── startupscript.sh     # VM startup script for Splunk installation
├── topologies/              # Predefined & custom lab topology .conf files
├── settings.conf            # Local SSH configuration (generated by setup.sh/setup.py)
├── .gitignore
└── README.md
```

## Teardown & Notes

* Choose **`d`** in the main menu (or deploy a new topology and confirm replacement) to delete all lab VMs, release regional static IPs, and remove the managed SSH block.
* GCP VM and static IP names must be unique within their scopes.
* Review topology machine types, disk sizes, and GCP quotas before deploying large multi-site topologies.