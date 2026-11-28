# switch2-hub-patcher

Offline patcher that turns one specific USB-C hub, the **Cable Matters 201031-BLK**,
into a working **Nintendo Switch 2 dock**: TV mode, faster docking and correct **HDR colours** on the HDMI port.

It takes firmware dumps **you made from your own hub**, applies small hash-checked
patches and writes new images. It never talks to hardware and contains no vendor
firmware. Background and the full story: <https://blog.nozomi.space/posts/sw2_dock/>.

> **Warning.** Flashing modified firmware can brick the hub. This was tested on one
> hub, with one firmware version of each chip and the Switch 2 system software of
> November 2026. You use it at your own risk.

## What it does

| Chip | Patch | Effect |
|---|---|---|
| VIA **VL103** (USB-PD controller) | Nintendo SVID, modes and vendor-message replies; the official dock's PD3 identity; 15 V power offer (2.8 A; 2.6 A after the last step); version-query replies | Switch 2 enters **TV mode** and docks without the ~3 s pause |
| VIA **VL103** | Switch 1 dock personality for PD 2.0 partners, modelled on the official dock's firmware: its identity (as power source only), SVIDs, DP pin assignments in the receptacle field, and its Nintendo command set including the firmware-version queries; with a charger, port A starts as power source, like the official dock | Switch 1 **TV mode** in HOS (tested on a Switch 1, system 23.0.1) and under Linux on the Switch 1; the Switch 2 keeps working |
| VIA **VL103** | The hub asks a PD 3.0 device for its identity first: only a Nintendo console (VID 057E) gets the Switch 2 dock identity; other PD 3.0 devices see the stock VIA one (VID 2109, PID 0103). PD 2.0 devices are not asked and keep the Nintendo identity (the Switch 1 can't be asked reliably before it asks the hub) | Phones, laptops and other docks see the hub as what it is (tested: Switch 1 in HOS and Linux, Switch 2) |
| VIA **VL103** | The 7 W hub reserve stays on every charger PDO, except that 15 V never drops below min(charger, 2.6 A), the Switch 1's minimum in HOS (2.5 A fails; the Switch 2 docks even at 1.8 A); 5 V is the charger's current minus 7 W instead of a fixed 0.9 A; the hub powered by a PD 2.0 console reports the stock identity | Switch 1 and Switch 2 dock in HOS with the **official Switch 1 power supply** (15 V / 2.6 A passes through) |
| Realtek **RTD2142** (DP→HDMI converter) | HDMI AVI InfoFrame marked BT.2020 whenever PQ/HLG HDR metadata is present; refreshed on HDR on/off | **HDR no longer washed out** on the hub's HDMI port |
| Realtek **RTD2142** | EDID passed to the console gains 2560×1440 @ 60 Hz when the monitor lists only faster 1440p timings (the monitor maker's own 1440p60 timing, CVT reduced blanking) | The Switch 2 can output **1440p60** on high-refresh monitors (tested: Switch 2 on the DP output with a 3440×1440 240 Hz monitor) |
| Realtek **RTD2142** | DisplayPort monitors' EDIDs gain the HDMI deep-colour blocks (DC_30bit, HDMI Forum 600 MHz) the console reads HDR support from | The Switch 2 offers **HDR on the DP output** |
| Realtek **RTD2142** | DP output: while the Switch 2 sends PQ/HLG HDR metadata, the outgoing stream is labelled BT.2020 (colorimetry index 0x0D and a BT.2020 VSC SDP), the DP counterpart of the HDMI AVI fix | **HDR colours correct on the DP output** (tested with a Switch 2 and a PC) |

Not fixed:
- **Switch 1: connect the hub's charger before the console.** Port A only starts
  as a power source (like the official dock) once the charger has finished
  negotiating; without a charger the console powers the hub and gets the generic
  DisplayPort path (no TV mode).
- **VRR does not work.** The Switch offers it because the hub now looks like the
  official dock; **turn VRR off** in the Switch settings.
- **1440p120 HDR is not offered on the DisplayPort output** (HDR at 60 Hz is); use the
  HDMI output for 120 Hz HDR.
- On 15 V the console gets at least min(charger, 2.6 A), with less than the usual
  7 W reserve left for the hub; with a 15 V charger under about 3.1 A, keep
  power-hungry USB devices off the hub while docked.

The replies to Nintendo's version queries are copied from the official dock; they
are not versions of anything in this hub, and no feature behind those commands is
implemented. Unknown commands still get the stock firmware's "Not supported" reply.

## Supported hardware

**Cable Matters 201031-BLK** USB-C multiport adapter with HDMI, DisplayPort and VGA
(VIA VL817 hub + VL103 PD controller, Realtek RTD2142, XTX XT25F16B flash). Other
models, even from Cable Matters, may use different chips or firmware. The patcher only accepts
these exact stock images and refuses anything else:

| Image | Size | Stock SHA-256 | Patched SHA-256 |
|---|---|---|---|
| VL103 PD firmware 10.48.3.22 | 32 KiB | `3763c9f3ed64316dc2faeb94dfe14dfb18da4fb1589298740a27979f3737cff3` | `c58387b0747997e470f99ab7a232f6b1fe02d052d55c3b663655b4aebbf46b93` |
| RTD2142 flash | 2 MiB | `17eea7286255892698066e0b46085dcb5a42855f9797f067041c2ee45104d802` | `b63076d3dde8e10653d29be1c7eefb2068a5b80d989c546843e41103c038f8b9` |

If your dump has a different hash, your hub has different firmware and these
patches don't apply. Please don't force them.

## Requirements

- Linux, Python ≥ 3.9
- [SDCC](https://sdcc.sourceforge.net/) (`sdas8051`, `sdld`) to assemble the patches
- [fwupd](https://github.com/fwupd/fwupd) with the `vli` plugin, plus the quirk in
  `contrib/via-vl817-vl103.quirk` (binds this hub's generic VIA USB IDs)
- For the RTD2142: an AMD/Intel GPU whose DisplayPort AUX shows up as `/dev/i2c-*`
  (connect the hub to the PC like a monitor hub) and read/write access to that
  device (`i2c` group or the desktop's seat ACL). `contrib/rtkisp.py` does the
  flashing, no flashrom needed (see the note below)

```sh
pip install .            # or run in place: python3 -m switch2_hub_patcher ...
```

## Usage

Keep every dump: they are your way back.

### 1. VL103 (TV mode)

```sh
sudo cp contrib/via-vl817-vl103.quirk /var/lib/fwupd/quirks.d/
sudo systemctl restart fwupd
fwupdtool get-devices --plugins vli          # note the VL103 device ID

sudo fwupdtool --plugins vli firmware-dump vl103-stock.bin <VL103-device-id>
switch2-hub-patcher vl103 vl103-stock.bin vl103-patched.bin
sudo fwupdtool --plugins vli --allow-reinstall --prepare --cleanup \
     install-blob vl103-patched.bin <VL103-device-id>
sudo fwupdtool --plugins vli firmware-dump vl103-readback.bin <VL103-device-id>
cmp vl103-patched.bin vl103-readback.bin
```

Unplug and replug the hub (power cycle) afterwards.

### 2. RTD2142 (HDR colours, 1440p60, DP output)

Connect the hub's USB-C cable to the PC, with a monitor on one of the hub's outputs.
Find the AUX I²C bus of the connector that shows the monitor, and make sure it's
the Realtek branch device:

```sh
for c in /sys/class/drm/card*-DP-*; do echo "$c $(cat $c/status) $(ls $c | grep -E '^(i2c|drm_dp_aux)' | tr '\n' ' ')"; done
sudo dd if=/dev/drm_dp_aux3 bs=1 skip=$((0x500)) count=3 status=none | xxd -p   # 00e04c (use that connector's aux)
```

Then, with that connector's I²C bus (here 17):

```sh
contrib/rtkisp.py 17 read rtd2142-stock.bin
contrib/rtkisp.py 17 read rtd2142-stock-2.bin && cmp rtd2142-stock.bin rtd2142-stock-2.bin
switch2-hub-patcher rtd2142 rtd2142-stock.bin rtd2142-patched.bin
contrib/rtkisp.py 17 write rtd2142-patched.bin
```

`rtkisp.py` puts the chip in its ISP (flashing) mode, which halts its firmware: the
monitor stays dark until you unplug and replug the hub. Do that after the reads and
after the write. The write rewrites only the 4 KiB sectors that differ and reads
each one back; it ends with "all sectors verified". If it reports failed sectors,
don't unplug the hub: the chip stays in ISP mode while it has power, so just run the
same command again.

**Why not flashrom.** flashrom's `realtek_mst_i2c_spi` programmer sends each 128-byte
page as one I²C write over DP AUX. On this hub some of those writes fail with
`EPROTO` depending on their data, flashrom aborts in the middle of a block, and the
chip's page buffer is left with a misaligned write pointer, so every later attempt
fails at the same place and the converter no longer boots. `rtkisp.py` uses the same
ISP protocol (and the same write-protect handling) but fills the buffer in 8-byte
writes, realigns the pointer before each sector and verifies everything. If you
still use flashrom (it needs `contrib/flashrom-xt25f16b.patch` for this flash chip),
pass `reset_mcu=0` so a failed write leaves the chip reachable.

**If the converter stops answering** after an interrupted write (the DP connector
stays disconnected): keep a monitor on the hub, start

```sh
until contrib/rtkisp.py 17 probe 2>/dev/null; do sleep 0.02; done
```

and replug the hub a few times. The chip usually answers briefly at power-up before
the broken firmware hangs, and `probe` then holds it in ISP mode. Then
write a known-good image (your stock dump or a patched one) with `rtkisp.py`. A
SOIC-8 clip and an SPI programmer are the last resort.

**Looking at the live state.** `contrib/rtkpeek.py 17` reads the converter's working
state through its firmware debug interface (I²C 0x35) without stopping it, by
default the DP output's colour and HDR registers. It only reads.

### Restoring

Write your own stock dumps back the same way (`install-blob vl103-stock.bin …`,
`contrib/rtkisp.py <bus> write rtd2142-stock.bin`).

### Checking files

```sh
switch2-hub-patcher identify *.bin
```

## How it is built

Each patch is 8051 assembly (`switch2_hub_patcher/asm/`) plus a Python builder that
checks the exact input hash, the original bytes at every hook and that the patch
space is erased, then fixes the VL103 CRC-16. The VL103 patch is applied as six
consecutive steps, the same ones tested on hardware; every intermediate and final
image must match the recorded hash, so a different SDCC output is caught.

```sh
python3 -m unittest discover -s tests
S2HUB_VL103_DUMP=vl103-stock.bin S2HUB_RTD2142_DUMP=rtd2142-stock.bin \
    python3 -m unittest discover -s tests
```

## License

MIT, see `LICENSE`. This covers the scripts and assembly in this repository only.
Firmware images remain the property of their vendors and are not included.
