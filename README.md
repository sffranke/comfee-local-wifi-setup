# Comfee Local Wi-Fi Setup

**Experimental release 0.1.0** — A standalone Python CLI for configuring Wi-Fi on compatible Comfee/Midea dehumidifiers over Bluetooth Low Energy (BLE).

Connect your dehumidifier to your local network and integrate it into home automation systems such as ioBroker.

- No manufacturer app
- No active cloud account
- No cloud API calls during Wi-Fi provisioning
- No hardware modifications
- No firmware replacement

Successfully tested on a Comfee 20L dehumidifier with no active Midea cloud account and no manufacturer's app installed. 

Existing V3 tokens and keys remain usable for local device communication in our tested setup. Obtaining these credentials from a factory-new device without a cloud account has not yet been tested.

**Your device. Your network. Your control.**

No firmware changes, hardware modifications, Home Assistant or ioBroker are required for provisioning. The tool communicates locally with the appliance's existing BLE configuration service. It does not retrieve LAN credentials or provide ongoing appliance control.

## Compatibility and evidence

| Item | Result |
| --- | --- |
| Appliance | Comfee 20 L, labeled as `CDDKE-20DEN7(EU)` |
| Internal model | `00000Q12`, device type `0xA1` |
| Host | Linux, BlueZ 5.85, Python 3.14 |
| BLE handshake and identity query | Successful on original experimental script |
| Wi-Fi setup, mode 2 | ACK 0; status `010400` |
| Local LAN access after setup | Midea V3, using previously saved token and key |

The original experimental script successfully reconnected one previously registered appliance after its vendor account had been deleted. This release reorganizes that script into a reusable CLI. The revised CLI has software tests but has not yet been rerun on the physical appliance. Other models, mode 1, factory-new units, Windows and macOS are unverified.

**Important distinction:** the CLI itself makes no cloud requests. Whether the original appliance firmware contacts the vendor cloud during setup is not established. Provisioning with Internet blocked, long-term offline operation and persistence across power loss have not yet been verified. This is not a claim of fully cloud-free first-time commissioning.

## Persistence after a power cycle

Successfully verified that the Comfee dehumidifier retains its Wi-Fi configuration and local authentication credentials (token and key) after a complete power cycle, without an active Midea cloud account or the manufacturer's app.

- Wi-Fi configuration survives a power cycle.
- The original device ID remains unchanged.
- Existing token and key remain valid.
- Local V3 communication works without a cloud account.
- No repeated Bluetooth provisioning is required.

**Known ioBroker issue:** The Midea adapter (v1.9.0) did not automatically reconnect after the dehumidifier was disconnected from power. Restarting the adapter immediately restored local communication.

This appears to be a reconnection issue in the ioBroker Midea adapter, rather than a limitation of the Bluetooth provisioning tool.

A possible workaround is to implement a watchdog that automatically restarts the adapter whenever the dehumidifier is reachable on the network but reported as offline by ioBroker.

## Install

Linux with a working BLE adapter, BlueZ and Python 3.11 or newer. On Debian/Ubuntu, install the system packages if needed:

```sh
sudo apt install bluez python3-venv
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Run the Python CLI as your normal desktop user, not as root. Dependency installation may need Internet access; the CLI does not.

## Usage

1. Place the computer close to the appliance (ideally within one metre).
2. Enable Wi-Fi setup mode according to the appliance manual. Its indicator should blink. Keep the computer on the home network; do not connect to the appliance's temporary Wi-Fi AP.
3. Scan for candidates:

```sh
python comfee-setup.py --scan
```

Optionally verify the BLE handshake and read the serial number without writing Wi-Fi settings:

```sh
python comfee-setup.py --probe --mac AA:BB:CC:DD:EE:FF
```

Provision the appliance:

```sh
python comfee-setup.py --ssid 'MyHomeWiFi' --mac AA:BB:CC:DD:EE:FF
```

Replace the example MAC with the **Bluetooth** address from the scan, not the Wi-Fi address. If exactly one Midea candidate is visible, `--mac` may be omitted. Multiple candidates require explicit selection. Confirm the selected appliance is yours before proceeding.

Use a compatible 2.4 GHz password-protected Wi-Fi network; the tested protocol mode is `2`. Mode `1` is available as an unverified alternative. This CLI accepts SSIDs of 1–32 UTF-8 bytes and passwords of 8–63 UTF-8 bytes. The password is prompted without echo and is not written to a file or passed as a command-line argument.

Expected final messages for the observed successful flow:

```text
Handshake successful.
Wi-Fi ACK: 0
Configuration accepted; waiting for network status.
Network status: stage=4, error=0
Device reported stage 4, error 0. Verify its IP and LAN access independently.
```

ACK 3 means the device reports existing Wi-Fi information; it does not prove that the new network settings were saved. A timeout after a write is ambiguous. The tool does not automatically resend credentials.

## Verify local access

Find the appliance in your router's DHCP/client list. Its Wi-Fi MAC may differ from the BLE MAC. Test the actual assigned IP, for example:

```sh
nc -vz -w 3 192.0.2.10 6444
```

`192.0.2.10` is a documentation-only placeholder. A reachable TCP port does not prove that LAN authentication works.

For Midea V3 LAN control, preserve an existing token and key privately before changing settings. Use a compatible local integration such as ioBroker Midea or [midea-beautiful-air](https://github.com/nbogojevic/midea-beautiful-air). The previously saved credentials worked on the tested appliance; this project cannot guarantee that they survive every setup or reset, and does not generate new credentials for factory-new appliances.

To assess offline operation, block the appliance's WAN access at the router after provisioning, then verify local reads, restart your integration and test persistence after a safe power interruption following the appliance instructions. These checks are still pending for this release. Do not rely on an unverified configuration for unattended operation.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Device not found | Move closer, enable setup mode, check `bluetoothctl --timeout 15 scan le`. |
| RSSI around -99 dBm | Signal is very weak; move the computer next to the appliance. |
| BLE timeout | Close competing Bluetooth clients, verify the adapter and try again. |
| Multiple candidates | Select the correct BLE address with `--mac`. |
| ACK 1 / 2 / 5 / 6 | Device rejected setup; do not assume the settings changed. |
| ACK 3 | Existing settings reported; check router. |
| No final network status | Check the router before attempting another write. |
| V3 authentication fails | Check previously saved credentials; no credential recovery is implemented here. |

Use `python comfee-setup.py --help` for timeout options. Do not factory-reset the appliance merely to troubleshoot a connection.

## Security and privacy

Use only with appliances you own or have explicit permission to configure. The BLE exchange follows the vendor protocol, including its legacy cryptographic choices; it is not an independently audited secure provisioning scheme and does not establish a certificate-backed device identity. Avoid provisioning near untrusted parties. Keep Wi-Fi passwords, LAN tokens, keys, serial numbers, MAC addresses and raw Bluetooth captures out of public bug reports. The CLI prints the device serial and address locally; redact these before sharing output. `.gitignore` is a convenience, not a substitute for checking staged files.

## Tests

```sh
python -m unittest discover -s tests -v
```

These tests exercise framing, encryption, Wi-Fi payload construction, response parsing and a simulated BLE handshake/provisioning exchange. They do not prove physical-device compatibility.

## Credits and license

The BLE protocol implementation is adapted from [Midea Connect](https://github.com/fiam/home-assistant-midea-connect), particularly its [Bluetooth transport](https://github.com/fiam/home-assistant-midea-connect/blob/main/custom_components/midea_connect/bluetooth_transport.py). The original copyright notices and MIT license are retained in `LICENSE`. Thanks to the upstream contributors for documenting and implementing the protocol.

This independent project is not affiliated with or endorsed by Midea or Comfee. Brand names identify compatible devices only.
