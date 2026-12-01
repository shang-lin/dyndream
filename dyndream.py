#!/usr/bin/env python

"""
dyndream.py is a program that uses Dreamhost's API to configure dynamic DNS.

"""
import requests
import uuid
import os
import os.path
import sys
import logging
import time

DEFAULT_CONFIG_FILE = ".dyndream"
required_config_fields = ['API_KEY', 'DREAMHOST_URL', 'IP_URL', 'DYNAMIC_URL']
optional_config_fields = ['LOGFILE', 'DNS_ZONE']
config = {}

REQUEST_TIMEOUT = 30        # seconds per HTTP request
TASK_POLL_INTERVAL = 5      # seconds between task status checks
TASK_POLL_TIMEOUT = 60      # stop waiting on a DNS task after this many seconds;
                            # the change still completes, and the next run verifies it


class DreamhostAPIError(Exception):
    pass


def read_config(config_file):
    """ Reads configuration file. """
    print("Reading configuration from {}".format(config_file))
    with open(config_file, 'r') as fh:
        for line in fh.readlines():
            fields = line.strip().split('=',1)
            if fields[0] in required_config_fields or fields[0] in optional_config_fields:
                config[fields[0]] = fields[1]

    for f in required_config_fields:
        if f not in config:
            raise LookupError("No value for {}".format(f))


def get_zone_and_name():
    """
    Splits DYNAMIC_URL into the DNS zone (the domain registered at Dreamhost)
    and the record name relative to that zone. Uses DNS_ZONE if configured,
    otherwise assumes the zone is the last two labels of DYNAMIC_URL.
    """
    host = config['DYNAMIC_URL'].strip().rstrip('.').lower()
    zone = config.get('DNS_ZONE', '').strip().rstrip('.').lower()
    if not zone:
        zone = '.'.join(host.split('.')[-2:])

    if host == zone:
        name = '@'
    elif host.endswith('.' + zone):
        name = host[:-(len(zone) + 1)]
    else:
        raise LookupError("DYNAMIC_URL {} is not inside DNS_ZONE {}".format(host, zone))
    return zone, name


def get_ip():
    """
    Gets this computer's IP address from a web service.
    """
    response = requests.get(config['IP_URL'], timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    ip = response.json()['ip']
    return ip


def send_dreamhost_request(method, path, **kwargs):
    """
    Send a request to the Dreamhost API and return the decoded JSON response.
    Raises DreamhostAPIError on any non-2xx response.
    """
    headers = {
        'Authorization': 'Bearer {}'.format(config['API_KEY']),
        'Accept': 'application/json',
    }
    if method in ('POST', 'PUT', 'DELETE'):
        # Lets a retried request be recognised instead of applied twice.
        headers['Idempotency-Key'] = str(uuid.uuid4())

    url = config['DREAMHOST_URL'].rstrip('/') + path
    response = requests.request(method, url, headers=headers, timeout=REQUEST_TIMEOUT, **kwargs)

    if not response.ok:
        try:
            err = response.json()
            detail = '{}: {} (correlationId {})'.format(
                err.get('code'), err.get('message'), err.get('correlationId'))
            if err.get('details'):
                detail += ' details: {}'.format(err['details'])
        except ValueError:
            detail = response.text.strip()[:200]
        raise DreamhostAPIError('{} {} failed with HTTP {}: {}'.format(
            method, path, response.status_code, detail))

    return response.json()


def wait_for_task(task):
    """
    DNS changes are processed asynchronously. Polls the task until it finishes
    and returns its final status.
    """
    task_id = task['taskId']
    status = task['status']
    logging.info('DNS change accepted as task {} (status {})'.format(task_id, status))
    start = time.time()
    while status == 'scheduled' and time.time() - start < TASK_POLL_TIMEOUT:
        time.sleep(TASK_POLL_INTERVAL)
        status = send_dreamhost_request('GET', '/v1/tasks/{}'.format(task_id))['status']
        logging.info('Task {} status after {:.0f}s: {}'.format(task_id, time.time() - start, status))
    return status


def get_dns_ip():
    """
    Retrieves the current IP of DYNAMIC_URL from DNS.
    """
    zone, name = get_zone_and_name()
    dns = send_dreamhost_request('GET', '/v1/dns/{}'.format(zone),
                                 params={'name': name, 'type': 'A'})
    ip = ''
    for dns_record in dns['data']:
        if dns_record['name'] == name and dns_record['type'] == 'A':
            ip = dns_record['value']
            logging.info('Found record with IP ' + ip)
    return ip


def update_ip(old_ip, new_ip):
    """
    Sets the A record of DYNAMIC_URL to the current IP.
    Updates the existing record if there is one, otherwise creates it.
    """
    zone, name = get_zone_and_name()
    new_record = {'name': name, 'type': 'A', 'fields': {'ip': new_ip}}
    path = '/v1/dns/{}'.format(zone)

    try:
        if old_ip:
            task = send_dreamhost_request('PUT', path, json={
                'currentRecord': {'name': name, 'type': 'A', 'value': old_ip},
                'newRecord': new_record,
            })
        else:
            task = send_dreamhost_request('POST', path, json={'records': [new_record]})
        status = wait_for_task(task)
    except (DreamhostAPIError, requests.RequestException) as e:
        logging.error('Failed to set ' + config['DYNAMIC_URL'] + ' to ' + new_ip + '. Error: ' + str(e))
        print('Error: ' + str(e))
        return False

    if status == 'success':
        logging.info('Changed IP for ' + config['DYNAMIC_URL'] + ' from ' + (old_ip or '(none)') + ' to ' + new_ip)
        return True
    if status == 'scheduled':
        logging.warning('Change of ' + config['DYNAMIC_URL'] + ' to ' + new_ip + ' still pending after '
                        + str(TASK_POLL_TIMEOUT) + 's; not waiting longer. The next run will verify it.')
        return True
    logging.error('Failed to set ' + config['DYNAMIC_URL'] + ' to ' + new_ip + ': task status ' + status)
    print('Error: DNS update task ended with status ' + status)
    return False


def main():

    if len(sys.argv) >= 2:
        config_file = sys.argv[1]
    else:
        config_file = os.path.join(os.environ['HOME'], DEFAULT_CONFIG_FILE)
        if not os.path.isfile(config_file):
            config_file = os.path.join(os.path.dirname(os.path.realpath(__file__)), DEFAULT_CONFIG_FILE)
            if not os.path.isfile(config_file):
                print("Configuration file {} not found in $HOME or in {}'s directory."
                      .format(DEFAULT_CONFIG_FILE, sys.argv[0]))
                sys.exit(2)
    read_config(config_file)

    if 'LOGFILE' in config:
        logfile = config['LOGFILE']
        if not(os.access(logfile, os.W_OK)):
            logfile = ''
            print("Cannot open requested log file {}, logging to stdout"
                  .format(logfile))
    else:
        logfile = ''

    logging.basicConfig(filename=logfile, filemode='a', level=logging.INFO, format='%(message)s')
    if logfile and sys.stderr.isatty():
        # Run by hand: show progress on the terminal as well as in LOGFILE.
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter('%(message)s'))
        logging.getLogger().addHandler(console)
        print("Logging to {}".format(logfile))
    logging.info('** Starting {} on {} **'.format(os.path.basename(sys.argv[0]), time.asctime()))
    logging.info('Using config file {}'.format(config_file))
    exit_code = 0
    try:
        ip = get_ip()
        old_ip = get_dns_ip()
        if ip == old_ip:
            logging.info("IP address has not changed.")
        elif not update_ip(old_ip, ip):
            exit_code = 1
    except (DreamhostAPIError, requests.RequestException, ValueError, KeyError) as e:
        logging.error('Error: ' + str(e))
        print('Error: ' + str(e))
        exit_code = 1
    logging.info('** Ending {} on {} **'.format(os.path.basename(sys.argv[0]), time.asctime()))
    sys.exit(exit_code)

if __name__ == "__main__":
    main()
