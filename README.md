# KANO OS — 4920–6100 MHz (237-Channel) Driver Builder

Automatically compiles patched `cfg80211.ko`, `mac80211.ko`, `ath.ko`, `ath10k_core.ko`, and `ath10k_pci.ko` with **237 Superchannels (4920–6100 MHz, 5 MHz steps, 4.9 GHz + 5 GHz + 6 GHz)** using official OpenWrt SDKs on GitHub Actions:

1. **DAVOLINK GAPD-7200** — OpenWrt `23.05.3` (Kernel `5.15.150`, `ath10k-ct` Full Buffers)
2. **KT TI04-708H** — OpenWrt `24.10.8` (Kernel `6.6.144`, `ath10k`)

## How to Run (3 Steps)
1. Create a new repository on GitHub (e.g. `kano-superchannel-builder`).
2. Push this folder to GitHub (`git push -u origin main`).
3. Open the **Actions** tab on GitHub, wait ~8 minutes, and download the 2 built `.tar.gz` artifacts!
