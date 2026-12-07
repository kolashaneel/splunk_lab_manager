# imports
from utilities import *
from banner import banner


def main():
    print(banner)
    action, topology = parse_arguments()
    check_gcloud_cli_status()
    do_action(action, topology)
    


if __name__ == "__main__":
    main()
