# Splunk GCP Lab Manager

An interactive Python tool for provisioning Splunk lab infrastructure on Google Cloud Platform (GCP). It reserves regional static IP addresses, creates Ubuntu Compute Engine VMs, tracks the active lab, and generates an Ansible inventory and MobaXterm sessions.

## Included Topologies

- `standalone.conf` - standalone Splunk instance with Universal Forwarders
- `distributed.conf` - distributed deployment
- `idx_cluster.conf` - indexer cluster
- `full_cluster.conf` - search, indexer, and management cluster components
- `multisite_idx_cluster.conf` - multisite indexer cluster
- `multisite_shc.conf` - multisite search head cluster
- `multisite_stretched_shc.conf` - stretched multisite search head cluster

Topology files live in `topologies/`; each file defines the VM names, roles, zones, regions, machine types, disks, images, and static IP names.

## Prerequisites

- Linux environment with Python 3
- Google Cloud CLI (`gcloud`) authenticated with an active GCP project
- Ansible installed
- Python package: `rich`
- GCP permissions to create/delete Compute Engine instances and regional static addresses
- SSH access between the lab environment and the generated hosts

Install the Python dependency:

```bash
python3 -m pip install rich
```

## Initial Setup

Run the configuration wizard from the repository root:

```bash
python3 scripts/setup.py
```

The wizard checks `gcloud` authentication, the active GCP project, and Ansible. It saves the following settings to `settings.conf`:

- Ansible SSH user and private key
- MobaXterm sessions folder
- MobaXterm SSH user and private key

Existing values remain available as defaults. The setup wizard does not create GCP resources.

## Run the Lab Manager

```bash
python3 scripts/main.py
```

The menu lists every `*.conf` topology in `topologies/`.

- Enter a topology number to deploy it
- Press `s` to show active VMs and external IP addresses
- Press `d` to destroy the active lab
- Press `q` to quit

When deploying a topology, the manager removes matching existing lab VMs and static IP addresses before creating the new resources.

## Generated Files

- `inventory.ini` - Ansible inventory grouped by topology role
- `splunk_lab.mxtsessions` - MobaXterm bookmarks, written to the configured sessions folder
- `.active_lab.json` - active topology and resource state used by the manager

## Configuration

### GCP settings

Each node section in `topologies/*.conf` supports:

```ini
[server-name]
server_type = splunk_enterprise
role = search_head
site = site1
zone = us-central1-a
machine-type = e2-medium
image-family = ubuntu-2204-lts
image-project = ubuntu-os-cloud
boot-disk-size = 25GB
address = server-name-ip
region = us-central1
```

The required keys are `zone`, `region`, `machine-type`, `image-family`, `image-project`, `boot-disk-size`, and `address`. Optional `role` and `site` values control Ansible groups and MobaXterm folder organization.

### SSH settings

Settings are stored in `settings.conf`:

```ini
[ansible_settings]
ansible_ssh_user = ansible_user
ansible_ssh_key = ~/.ssh/gcp_ansible_key

[mobxterm_settings]
mobxterm_session_file_path = /mnt/c/mobxterm_sessions

[ssh_settings]
ssh_user = ssck
ssh_key = C:\Users\example\.ssh\gcp_key
```

## Teardown

Choose `d` in the interactive menu, or choose a new topology when deployment detects existing resources and confirm replacement. Teardown deletes lab VMs and releases static IP addresses with the `managed-by=splunk-lab` label or matching topology names.

## Notes

- GCP static IP names and VM names must be unique within their respective GCP scopes.
- The setup wizard may continue if prerequisites are missing, but deployment requires working `gcloud`, project configuration, and SSH credentials.
- Generated MobaXterm paths depend on the host environment and should be adjusted in `settings.conf` when needed.
