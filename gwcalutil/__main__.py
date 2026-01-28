from xml.etree import ElementTree
import click
import os
from dotenv import load_dotenv
import keyring
import getpass
import requests

@click.group()
def cli():
    """GroupWise CalDAV Utility"""
    pass



@cli.command()
def find_principal():
    """Fetch /principals/users/ and print entries containing the username substring."""
    load_dotenv()
    uri = os.getenv('GWCALSRV_URI')
    username = os.getenv('GWCALSRV_USERNAME')
    verify_cert = os.getenv('GWCALSRV_VERIFY_CERTIFICATE', 'true').lower() == 'true'
    displayname = os.getenv("GWCALSRV_DISPLAYNAME", None)
    service = 'GroupWiseCalSrv'
    password = keyring.get_password(service, username)
    if not uri or not username or not password:
        click.echo("Missing configuration or password.")
        return
    url = uri.rstrip('/') + '/principals/users/'
    click.echo(f'Fetching {url}...')
    try:
        headers = {
            'Depth': '1',
            'Content-Type': 'application/xml',
        }
        # Minimal PROPFIND body to request displayname and resourcetype
        propfind_body = '''<?xml version="1.0" encoding="utf-8"?>\n<d:propfind xmlns:d="DAV:"><d:prop><d:displayname/><d:resourcetype/></d:prop></d:propfind>'''
        resp = requests.request('PROPFIND', url, data=propfind_body, headers=headers, auth=(username, password), timeout=10, verify=verify_cert)
        if resp.status_code not in (200, 207):
            click.echo(f'FAIL: Server returned status code {resp.status_code}.')
            return
        # Try to parse XML and search for matching principal
        try:
            found = False
            root = ElementTree.fromstring(resp.text)
            ns = {
                'd': 'DAV:',
            }
            for response in root.findall('d:response', ns):
                href = response.find('d:href', ns)
                prop = response.find('d:propstat/d:prop', ns)
                display = prop.find('d:displayname', ns) if prop is not None else None
                href_text = href.text if href is not None else ''
                display_text = display.text if display is not None else ''
                # Match on username in href or displayname
                if (username.lower() in href_text.lower()) or (displayname and displayname.lower() in display_text.lower()):
                    click.echo(f"Found principal: {display_text} -> {href_text}")
                    found = True
            if not found:
                click.echo("No matching principal found for username or displayname.")
        except Exception as e:
            click.echo('FAIL: Could not parse XML response. Here is a snippet of the response:')
            click.echo(resp.text[:200])
            click.echo(f'XML parsing error: {e}')
    except Exception as e:
        click.echo(f'FAIL: Error fetching principals: {e}')


@cli.command()
def list_calendars():
    """List available calendars for the authenticated user via CalDAV."""
    load_dotenv()
    uri = os.getenv('GWCALSRV_URI')
    username = os.getenv('GWCALSRV_USERNAME')
    verify_cert = os.getenv('GWCALSRV_VERIFY_CERTIFICATE', 'true').lower() == 'true'
    if not uri or not username:
        click.echo('GWCALSRV_URI and GWCALSRV_USERNAME must be set in the .env file.')
        return
    service = 'GroupWiseCalSrv'
    password = keyring.get_password(service, username)
    if not password:
        click.echo(f'No password found in keyring for service {service} and user {username}.')
        return
    principal_url = os.getenv('GWCALSRV_PRINCIPAL_URL')
    try:
        if not principal_url:
            # Fallback to /.well-known/caldav discovery if principal URL is not set
            well_known_url = uri.rstrip('/') + '/.well-known/caldav'
            resp = requests.get(well_known_url, auth=(username, password), timeout=10, verify=verify_cert, allow_redirects=True)
            if resp.status_code not in (200, 207):
                click.echo(f'FAIL: Server returned status code {resp.status_code} at discovery step.')
                return
            principal_url = resp.url
        # If principal_url is relative, prepend base URI
        if not principal_url.startswith('http'):
            principal_url = uri.rstrip('/') + principal_url
        # Step 2: PROPFIND to principal URL to get calendar-home-set
        propfind_body = '''<?xml version="1.0" encoding="utf-8"?>
<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">
  <D:prop>
    <C:calendar-home-set/>
  </D:prop>
</D:propfind>'''
        headers = {'Depth': '0', 'Content-Type': 'application/xml'}
        resp2 = requests.request('PROPFIND', principal_url, data=propfind_body, headers=headers, auth=(username, password), verify=verify_cert)
        if resp2.status_code not in (200, 207):
            click.echo(f'FAIL: Could not get calendar-home-set (status {resp2.status_code}).')
            return
        tree = ElementTree.fromstring(resp2.content)
        ns = {'D': 'DAV:', 'C': 'urn:ietf:params:xml:ns:caldav'}
        home_set = tree.find('.//C:calendar-home-set/D:href', ns)
        if home_set is None or not home_set.text:
            # Fallback: try /calendars/ under the principal URL
            click.echo('No calendar-home-set found, trying /calendars/ under principal URL...')
            if principal_url.endswith('/'):
                calendar_home = principal_url + 'calendars/'
            else:
                calendar_home = principal_url + '/calendars/'
        else:
            calendar_home = home_set.text
            if not calendar_home.startswith('http'):
                calendar_home = uri.rstrip('/') + calendar_home
        # Step 3: PROPFIND to calendar home to list calendars
        propfind_body2 = '''<?xml version="1.0" encoding="utf-8"?>
<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">
  <D:prop>
    <D:displayname/>
    <C:calendar-description/>
    <D:resourcetype/>
  </D:prop>
</D:propfind>'''
        headers2 = {'Depth': '1', 'Content-Type': 'application/xml'}
        resp3 = requests.request('PROPFIND', calendar_home, data=propfind_body2, headers=headers2, auth=(username, password), verify=verify_cert)
        if resp3.status_code not in (200, 207):
            click.echo(f'FAIL: Could not list calendars (status {resp3.status_code}).')
            return
        tree2 = ElementTree.fromstring(resp3.content)
        calendars = []
        for resp_el in tree2.findall('.//D:response', ns):
            res_type = resp_el.find('.//D:resourcetype', ns)
            if res_type is not None and res_type.find('C:calendar', ns) is not None:
                displayname = resp_el.find('.//D:displayname', ns)
                cal_name = displayname.text if displayname is not None else '(No name)'
                href = resp_el.find('.//D:href', ns)
                cal_url = href.text if href is not None else ''
                # If the URL is relative, prepend base URI
                if cal_url and not cal_url.startswith('http'):
                    cal_url = uri.rstrip('/') + cal_url
                calendars.append((cal_name, cal_url))
        if calendars:
            click.echo('Available calendars:')
            for idx, (name, url) in enumerate(calendars, 1):
                click.echo(f'{idx}. {name}\n   {url}')
        else:
            click.echo('No calendars found.')
    except Exception as e:
        click.echo(f'FAIL: Error during calendar discovery: {e}')

@cli.command(name='test-authentication')
def test_authentication():
    """Test authentication and connection to the /.well-known/caldav endpoint using credentials from .env and keyring."""
    load_dotenv()
    uri = os.getenv('GWCALSRV_URI')
    username = os.getenv('GWCALSRV_USERNAME')
    verify_cert = os.getenv('GWCALSRV_VERIFY_CERTIFICATE', 'true').lower() == 'true'
    if not uri or not username:
        click.echo('GWCALSRV_URI and GWCALSRV_USERNAME must be set in the .env file.')
        return
    service = 'GroupWiseCalSrv'
    password = keyring.get_password(service, username)
    if not password:
        click.echo(f'No password found in keyring for service {service} and user {username}.')
        return
    well_known_url = uri.rstrip('/') + '/.well-known/caldav'
    click.echo(f'Testing authentication at {well_known_url} as {username}... (verify_cert={verify_cert})')
    try:
        resp = requests.get(well_known_url, auth=(username, password), timeout=10, verify=verify_cert)
        if resp.status_code == 200:
            click.echo('PASS: Authentication and connection successful.')
        else:
            click.echo(f'FAIL: Server returned status code {resp.status_code}.')
    except Exception as e:
        click.echo(f'FAIL: Error connecting to {well_known_url}: {e}')

@cli.command()
def set_password():
    """Set the GroupWise password in the wallet/keyring."""
    load_dotenv()
    service = 'GroupWiseCalSrv'
    username = os.getenv('GWCALSRV_USERNAME')
    if not username:
        click.echo('GWCALSRV_USERNAME is not set in the .env file.')
        return
    click.echo(f'Username from .env: {username}')
    while True:
        pw1 = getpass.getpass(f'Enter password for {username}: ')
        pw2 = getpass.getpass('Re-enter password to confirm: ')
        if pw1 != pw2:
            click.echo('Passwords do not match. Please try again.')
        elif not pw1:
            click.echo('Password cannot be empty. Please try again.')
        else:
            break
    keyring.set_password(service, username, pw1)
    click.echo(f'Password for {username} stored securely in the wallet (service: {service}).')

@cli.command()
def update_password():
    """Update the GroupWise password in the wallet/keyring."""
    load_dotenv()
    service = 'GroupWiseCalSrv'
    username = os.getenv('GWCALSRV_USERNAME')
    if not username:
        click.echo('GWCALSRV_USERNAME is not set in the .env file.')
        return
    click.echo(f'Username from .env: {username}')
    while True:
        pw1 = getpass.getpass(f'Enter new password for {username}: ')
        pw2 = getpass.getpass('Re-enter new password to confirm: ')
        if pw1 != pw2:
            click.echo('Passwords do not match. Please try again.')
        elif not pw1:
            click.echo('Password cannot be empty. Please try again.')
        else:
            break
    keyring.set_password(service, username, pw1)
    click.echo(f'Password for {username} updated in the wallet (service: {service}).')

@cli.command()
def delete_password():
    """Delete the GroupWise password from the wallet/keyring."""
    load_dotenv()
    service = 'GroupWiseCalSrv'
    username = os.getenv('GWCALSRV_USERNAME')
    if not username:
        click.echo('GWCALSRV_USERNAME is not set in the .env file.')
        return
    try:
        keyring.delete_password(service, username)
        click.echo(f'Password for {username} deleted from the wallet (service: {service}).')
    except keyring.errors.PasswordDeleteError:
        click.echo(f'No password found for {username} in the wallet (service: {service}).')

if __name__ == '__main__':
    cli()
