import shutil
import subprocess
import sys
import os
import configparser
import shlex


home_path = os.path.dirname(os.path.abspath(os.path.join(__file__, "..")))
topologies_path = os.path.join(home_path, "topologies")
inventory_path = os.path.join(home_path, "inventory")
config = configparser.ConfigParser(allow_no_value=True)
config.optionxform = str  # Preserve case sensitivity for keys
ansible_user = "ansible_user"
ansible_key = os.path.join("~/", ".ssh", "gcp_ansible_key")

# ANSI Color Codes
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
BOLD = "\033[1m"
RESET = "\033[0m"

SETUP_GUIDE_URL = "https://docs.learnsplunkeasy.workers.dev/Lab%20Environment%20Setup/2.%20GCP%20Setup/3.%20google_cloud_cli_setup/"


def progress_bar(current, total, bar_length=20, prefix="Progress"):
    percent = current/total
    filled = int(bar_length*percent)
    bar = "🟦" * filled + "⬜" * (bar_length - filled)
    sys.stdout.write(f"\r{prefix}: [{bar}] {percent:.0%}\033[K")
    sys.stdout.flush()
    if current == total:
        print()


def check_gcloud_cli_version() -> str:
    version = subprocess.check_output(
        [shutil.which("gcloud"), "version",
         '--format=value("Google Cloud SDK")'],
        text=True
    ).strip()
    return version


def get_active_gcloud_account() -> str | None:
    gcloud_path = shutil.which("gcloud")
    if not gcloud_path:
        return None
    try:
        account = subprocess.check_output(
            [gcloud_path, "auth", "list", "--filter=status:ACTIVE",
                "--format=value(account)"],
            text=True
        ).strip()
        return account if account else None
    except subprocess.SubprocessError:
        return None


def check_gcloud_cli_status():
    print(
        f"\n{CYAN}{BOLD}============= Checking Google CLI Setup ================={RESET}\n")

    if shutil.which("gcloud") is not None:
        print(f"{'Google Cloud CLI':<26} : {GREEN}Installed{RESET}")
        print(
            f"{'Google Cloud CLI Version':<26} : {CYAN}{check_gcloud_cli_version()}{RESET}")

        active_account = get_active_gcloud_account()
        if active_account:
            print(f"{'Account Status':<26} : {GREEN}Active ({active_account}){RESET}")
        else:
            print(
                f"{'Active Account':<26} : {YELLOW}No active account configured{RESET}")
            print(f"{'Setup Guide':<26} : {CYAN}{SETUP_GUIDE_URL}{RESET}")
    else:
        print(f"{'Google Cloud CLI':<26} : {RED}Missing{RESET}")
        print(f"{'Setup Guide':<26} : {CYAN}{SETUP_GUIDE_URL}{RESET}")

    print(
        f"\n{CYAN}{BOLD}========================================================={RESET}\n")


def parse_arguments() -> tuple[str, str]:
    VALID_ACTIONS = ("provision", "destroy")
    if len(sys.argv) != 3 or sys.argv[1].lower() not in VALID_ACTIONS:
        print(f"{RED}Error:{RESET} Arguments missing or invalid.")
        print(
            f"{YELLOW}Usage:{RESET} python3 lab-manager.py <provision|destroy> <topology>")
        sys.exit(1)

    action = sys.argv[1].lower()
    topology = sys.argv[2]
    return action, topology


def read_config_file(file_name):
    config.read(os.path.join(topologies_path, file_name))
    config_dict = {section: dict(config.items(section))
                   for section in config.sections()}
    return config_dict


def generate_commands_list(action, topology):
    static_ip_commands = []
    vm_commands = []
    config_file_name = f"{topology}.conf"
    config_file_content = read_config_file(config_file_name)
    if action == "provision":
        for server in config_file_content:
            static_ip_command = f"gcloud compute addresses create {config_file_content[server]["address"]} --region {config_file_content[server]["region"]}"
            vm_command = f"gcloud compute instances create {server} \
  --zone {config_file_content[server]["zone"]} \
  --machine-type {config_file_content[server]["machine-type"]} \
  --image-family {config_file_content[server]["image-family"]} \
  --image-project {config_file_content[server]["image-project"]} \
  --boot-disk-size {config_file_content[server]["boot-disk-size"]} \
  --address {config_file_content[server]["address"]}"
            static_ip_commands.append(static_ip_command)
            vm_commands.append(vm_command)
    if action == "destroy":
        for server in config_file_content:
            vm_command = f"gcloud compute instances delete {server} --zone={config_file_content[server]["zone"]} --quiet"
            static_ip_command = f"gcloud compute addresses delete {config_file_content[server]["address"]} --region={config_file_content[server]["region"]} --quiet"
            static_ip_commands.append(static_ip_command)
            vm_commands.append(vm_command)
    return vm_commands, static_ip_commands


def create_static_ips(commads_list):
    for i, command in enumerate(commads_list, start=1):
        progress_bar(i, len(commads_list),
                     prefix=f"Creating Static IP's : {command.split()[4]}")
        subprocess.run(shlex.split(command),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def create_servers(commads_list):
    for i, command in enumerate(commads_list, start=1):
        progress_bar(i, len(commads_list),
                     prefix=f"creating VM's : {command.split()[4]}")
        subprocess.run(shlex.split(command),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def destroy_servers(commads_list):
    for i, command in enumerate(commads_list, start=1):
        progress_bar(i, len(commads_list),
                     prefix=f"Destroying VM's : {command.split()[4]}")
        subprocess.run(shlex.split(command),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def relese_static_ip(commads_list):
    for i, command in enumerate(commads_list, start=1):
        progress_bar(i, len(commads_list),
                     prefix=f"Releasing Static IP's : {command.split()[4]}")
        subprocess.run(shlex.split(command),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def do_action(action, topology):
    if action == "provision":
        print(
            f"\n{CYAN}{BOLD}============= Creating {topology} lab ================={RESET}\n")
        vm_commands, static_ip_commands = generate_commands_list(
            action, topology)
        create_static_ips(static_ip_commands)
        create_servers(vm_commands)
        update_inventory(action, topology)
        print(
            f"\n{CYAN}{BOLD}========================================================={RESET}\n")
    if action == "destroy":
        print(
            f"\n{CYAN}{BOLD}============= Destroying {topology} lab ================={RESET}\n")
        vm_commands, static_ip_commands = generate_commands_list(
            action, topology)
        destroy_servers(vm_commands)
        relese_static_ip(static_ip_commands)
        update_inventory(action, topology)
        print(
            f"\n{CYAN}{BOLD}========================================================={RESET}\n")


def write_conf_file(config_dict, file_name):
    with open(file_name, 'w') as configfile:
        for section, options in config_dict.items():
            configfile.write(f"[{section}]\n")
            for key, value in options.items():
                delimiter = "=" if section == "all:vars" else ":"
                if value is None:
                    configfile.write(f"{key}\n")
                else:
                    configfile.write(f"{key} {delimiter} {value}\n")
            configfile.write("\n")


def update_inventory(action, topology):
    """
    Updates the Ansible inventory file based on the action (provision or destroy) and topology
    1. Reads the configuration file for the specified topology.
    2. If the action is 'provision', it creates an inventory dictionary with server types and their corresponding public IPs, and writes it to the inventory file.
    3. If the action is 'destroy', it removes the inventory file if it exists.
    """

    config_file_content = read_config_file(f"{topology}.conf")
    inventory_file_path = os.path.join(
        inventory_path, topology, "inventory.ini")
    inventory_dict = {}
    if action == "provision":
        for server in config_file_content:
            inventory_dict[config_file_content[server]["server_type"]] = {}
        for server in config_file_content:
            server_type = config_file_content[server]["server_type"]
            public_ip = subprocess.run(shlex.split(
                f'gcloud compute instances list --filter="name={server}" --format="get(networkInterfaces[0].accessConfigs[0].natIP)"'), capture_output=True, text=True).stdout.strip()
            inventory_dict[server_type].update(
                {f"{server} ansible_host={public_ip}": None})
        inventory_dict["all:vars"] = {"ansible_user": ansible_user, "ansible_ssh_private_key_file": os.path.expanduser(
            ansible_key), "ansible_python_interpreter": "/usr/bin/python3", "ansible_ssh_common_args": "'-o StrictHostKeyChecking=no'"}
        write_conf_file(inventory_dict, inventory_file_path)
        print(f"{GREEN}Inventory file {inventory_file_path} updated.{RESET}")
    if action == "destroy":
        if os.path.exists(inventory_file_path):
            os.remove(inventory_file_path)
            print(f"{YELLOW}Inventory file {inventory_file_path} removed.{RESET}")
        else:
            print(
                f"{YELLOW}Inventory file {inventory_file_path} does not exist.{RESET}")


# if __name__ == "__main__":
#     update_inventory("provision", "standalone")
