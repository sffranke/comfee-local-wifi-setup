#!/usr/bin/env python3
"""Interactive Linux CLI for local Comfee Wi-Fi setup."""
from __future__ import annotations

import argparse
import asyncio
import getpass
import re
import sys
import warnings

from comfee_ble import MANUFACTURER, ProtocolError, Session, validate_wifi, wifi_payload

VERSION = '0.1.0'


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--version', action='version', version=VERSION)
    actions = p.add_mutually_exclusive_group(required=True)
    actions.add_argument('--scan', action='store_true', help='List nearby Midea BLE candidates')
    actions.add_argument('--probe', action='store_true', help='Read device identity only')
    actions.add_argument('--ssid', help='Configure this Wi-Fi network; prompts for password')
    p.add_argument('--mac', help='Explicit Bluetooth MAC address')
    p.add_argument('--mode', type=int, choices=(1, 2), default=2, help='Setup mode (default: 2, tested)')
    p.add_argument('--scan-timeout', type=float, default=15)
    p.add_argument('--connect-timeout', type=float, default=40)
    p.add_argument('--status-timeout', type=float, default=75)
    args = p.parse_args()
    if args.mac and not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', args.mac):
        p.error('--mac must be a colon-separated Bluetooth MAC address')
    if min(args.scan_timeout, args.connect_timeout, args.status_timeout) <= 0:
        p.error('Timeouts must be positive')
    return args


async def discover(args, scanner):
    found = await scanner.discover(timeout=args.scan_timeout, return_adv=True)
    candidates = [(dev, adv) for dev, adv in found.values()
                  if MANUFACTURER in adv.manufacturer_data]
    candidates.sort(key=lambda pair: pair[1].rssi, reverse=True)
    if args.scan:
        for dev, adv in candidates:
            print(f'{dev.address}  {adv.local_name or dev.name or "(unnamed)"}  RSSI {adv.rssi} dBm')
        if not candidates:
            print('No Midea BLE advertisements found.')
        return None
    if args.mac:
        for dev, adv in found.values():
            if dev.address.upper() == args.mac.upper():
                if MANUFACTURER not in adv.manufacturer_data:
                    raise ProtocolError('Selected address did not advertise the Midea manufacturer ID; scan again')
                return dev, adv
        raise ProtocolError('Specified device not found; move closer and enable setup mode')
    if not candidates:
        raise ProtocolError('No Midea BLE candidates found; move closer and enable setup mode')
    if len(candidates) != 1:
        for dev, adv in candidates:
            print(f'{dev.address}  RSSI {adv.rssi} dBm')
        raise ProtocolError('Multiple candidates; specify --mac explicitly')
    return candidates[0]


async def run(args):
    from bleak import BleakClient, BleakScanner
    selected = await discover(args, BleakScanner)
    if args.scan:
        return 0
    dev, adv = selected
    print(f'Device: {dev.address}, RSSI {adv.rssi} dBm', flush=True)
    if adv.rssi < -85:
        print('Warning: weak signal. Move within about one metre of the appliance.')
    password = None
    if args.ssid is not None:
        if not sys.stdin.isatty():
            raise ProtocolError('An interactive terminal is required for password entry')
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            password = getpass.getpass('Wi-Fi password: ')
        validate_wifi(args.ssid, password)
        print(f'Target Wi-Fi: {args.ssid!r}; setup mode: {args.mode}')
        if input('Configure only your own/authorized appliance? [y/N] ').strip().lower() != 'y':
            print('Cancelled; no configuration sent.')
            return 1
    sent = False
    try:
        async with BleakClient(dev, timeout=args.connect_timeout) as client:
            session = Session(client)
            print('Bluetooth connected. Starting handshake...', flush=True)
            await session.handshake()
            print('Handshake successful.', flush=True)
            serial = await session.device_serial()
            print(f'Device serial: {serial}')
            if args.probe:
                return 0
            # The observed module uses the BLE MAC as the protocol's BSSID fallback.
            payload = wifi_payload(args.ssid, password, dev.address, args.mode)
            print('Sending Wi-Fi configuration once...', flush=True)
            sent = True
            ack = await session.configure_wifi(payload)
            print(f'Wi-Fi ACK: {ack}')
            if ack not in (0, 3):
                messages = {1: 'Invalid parameters', 2: 'Authentication required',
                            5: 'Unsupported Wi-Fi', 6: 'Device already bound'}
                raise ProtocolError(messages.get(ack, 'Configuration rejected'))
            if ack == 3:
                print('Device reports that Wi-Fi information already exists; new settings not confirmed.')
            else:
                print('Configuration accepted; waiting for network status.')
            stage, error = await session.wait_network(args.status_timeout)
            if error:
                raise ProtocolError(f'Network status reported error {error} (stage {stage})')
            print('Device reported stage 4, error 0. Verify its IP and LAN access independently.')
            return 0
    except (Exception, KeyboardInterrupt):
        if sent:
            print('A configuration write was attempted. Check the router before retrying; no automatic resend.', file=sys.stderr)
        raise


def main():
    args = arguments()
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        print('Interrupted. If setup was started, check your router before retrying.', file=sys.stderr)
        return 130
    except TimeoutError:
        print('Timeout. Check Bluetooth range, setup mode and router status.', file=sys.stderr)
        return 1
    except (ProtocolError, ValueError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    except ImportError:
        print('Install dependencies using: python -m pip install -r requirements.txt', file=sys.stderr)
        return 1
    except Exception as exc:
        # Avoid dumping raw packets, credentials or backend exception data.
        print(f'Error: {type(exc).__name__}. Check Bluetooth and terminal access.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
