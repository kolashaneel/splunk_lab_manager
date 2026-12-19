import configparser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
TOPOLOGIES_DIR = BASE_DIR / "topologies"
STATE_FILE = BASE_DIR / ".active_lab.json"
INVENTORY_FILE = BASE_DIR / "inventory.ini"
SETTINGS_FILE = BASE_DIR / "settings.conf"
LAB_LABEL = "managed-by=splunk-lab"

REQUIRED_CONFIG_KEYS = {
    "zone",
    "region",
    "machine-type",
    "image-family",
    "image-project",
    "boot-disk-size",
    "address",
}


def load_settings(file_path=SETTINGS_FILE):
    cp = configparser.ConfigParser(interpolation=None)
    if not cp.read(file_path):
        raise FileNotFoundError(f"Settings file not found: {file_path}")

    try:
        mobaxterm_dir = Path(
            cp.get("mobxterm_settings", "mobxterm_session_file_path").strip()
        )
        return {
            "ansible_ssh_user": cp.get("ansible_settings", "ansible_ssh_user").strip(),
            "ansible_ssh_key": cp.get("ansible_settings", "ansible_ssh_key").strip(),
            "mobaxterm_file": mobaxterm_dir / "splunk_lab.mxtsessions",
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
