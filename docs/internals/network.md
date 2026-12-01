# Network

**TL;DR.** The headset reaches the internet over Wi-Fi (ath11k on the QCA6390 with PICO OS's firmware,
NetworkManager with iwd), or over the USB cable through a computer that shares its connection. Part of the system
([userspace.md](userspace.md)).

## Internet over USB

[`overpressure-usb-internet.service`](https://github.com/overpressure/packages/blob/main/common/overpressure-base/overpressure-usb-internet.service) adds the PC's end
of the link (`overpressure.host_ip=`, default 172.16.42.2) to the USB link's network file (`50-overpressure-usb.network`) as default
gateway and DNS server, at route metric 2048, below NetworkManager's Wi-Fi and Ethernet routes. Without sharing on the
PC that route leads nowhere. `systemd-timesyncd` corrects the clock once a time server answers.

On Windows, internet connection sharing (ICS) shares one connection with the headset's adapter ("UsbNcm Host
Device"). ICS renumbers the shared adapter to 192.168.137.1 unless its `ScopeAddress` keeps it at 172.16.42.2, which
overpressure's script sets. In an elevated PowerShell 7, with the headset's link up:

```sh
pwsh -File overpressure/windows-share-internet.ps1            # share the default route's adapter
pwsh -File overpressure/windows-share-internet.ps1 -Off       # sharing off, 192.168.137.1 restored
```

[`windows-share-internet.ps1`](https://github.com/overpressure/overpressure/blob/main/overpressure/windows-share-internet.ps1) turns off any existing sharing (ICS shares one
connection per PC), sets `ScopeAddress` and shares the default route's adapter (or `-Internet NAME`). Sharing survives
the headset's reboots and the NCM initialization of a recovery on the stock kernel. ICS's DNS proxy does not answer EDNS0, so
`systemd-resolved` falls back to plain UDP only about 30 s after boot; lookups are quick after that.

## Wi-Fi

The kernel's ath11k drives the QCA6390 with PICO OS's firmware and board data from PICO's public package (modem and
bluetooth partitions); only the addresses are the headset's, from `persist`. NetworkManager uses the Frame's iwd
backend. ath11k's first probe, while the kernel starts, finds no firmware;
[`wlan-probe`](https://github.com/overpressure/packages/blob/main/sm8250/sm8250-base/wlan-probe) probes the chip again once the system image is
mounted ([installed-system.md](installed-system.md#how-it-starts)), and [`wlan-address`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-base/wlan-address)
sets `wlan0`'s address before NetworkManager starts. WPA2 and WPA3 networks join and reconnect after a reboot
([kernel.md](kernel.md#results)).
