import configparser
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parent
BASE_DIR = MODULE_DIR.parent
TOPOLOGIES_DIR = BASE_DIR / "topologies"
STATE_FILE = BASE_DIR / ".active_lab.json"
SETTINGS_FILE = BASE_DIR / "settings.conf"
LAB_LABEL = "managed-by=splunk-lab"

STARTUP_SCRIPT_FILE = (
    MODULE_DIR / "startupscript.sh"
    if (MODULE_DIR / "startupscript.sh").exists()
    else BASE_DIR / "startupscript.sh"
)

UF_ROLES = {"splunk_uf", "universal_forwarder", "uf"}

REQUIRED_CONFIG_KEYS = {
    "zone",
    "region",
    "machine-type",
    "image-family",
    "image-project",
    "boot-disk-size",
    "address",
}


def is_uf_node(server_name, details):
    """Returns True if the node is a Universal Forwarder rather than Splunk Enterprise."""
    if details.get("server_type", "").strip().lower() == "splunk_universal_forwarder":
        return True
    raw_group = (details.get("group") or details.get(
        "role") or "").strip().lower()
    roles = {r.strip() for r in raw_group.split(",") if r.strip()}
    return bool(roles & UF_ROLES) or server_name.lower().startswith("splunk-uf")


def load_settings(file_path=SETTINGS_FILE):
    cp = configparser.ConfigParser(interpolation=None)
    if not cp.read(file_path):
        raise FileNotFoundError(f"Settings file not found: {file_path}")

    try:
        ssh_config_path = Path(
            cp.get("ssh_settings", "ssh_config_path").strip()
        ).expanduser()
        return {
            "ssh_config_file": ssh_config_path,
            "ssh_user": cp.get("ssh_settings", "ssh_user").strip(),
            "ssh_key": cp.get("ssh_settings", "ssh_key").strip(),
        }
    except (configparser.NoSectionError, configparser.NoOptionError) as e:
        raise ValueError(f"Invalid settings.conf: {e}") from e


def read_config_file(file_path):
    cp = configparser.ConfigParser()
    if not cp.read(file_path):
        raise FileNotFoundError(f"Config file not found: {file_path}")
    if not cp.sections():
        raise ValueError(f"Config file has no server sections: {file_path}")

    config_data = {}
    for section in cp.sections():
        details = dict(cp.items(section))
        missing = REQUIRED_CONFIG_KEYS - details.keys()
        if missing:
            raise ValueError(
                f"Section [{section}] in {Path(file_path).name} is missing keys: {', '.join(sorted(missing))}"
            )
        config_data[section] = details
    return config_data


SETTINGS = load_settings()
