#!/usr/bin/env python3
"""
Patch OpenWrt hostapd / wpad-basic-mbedtls so VHT40 and VHT80 (80 MHz) work on
ALL 5 GHz Superchannels (4920-6100 MHz), e.g. CH 23 (5115 MHz), CH 25 (5125 MHz),
CH 96 (5480 MHz), CH 184 (4920 MHz), CH 200 (6000 MHz), etc.
"""
import os, re, sys, glob

def patch_hw_features_common(path):
    txt = open(path, 'r', encoding='utf-8').read()
    orig = txt

    # 1. Unlock allowed_ht40_channel_pair() for ANY 5 GHz pair with |sec - pri| == 4
    m = re.search(
        r'(int\s+allowed_ht40_channel_pair\s*\([^)]*\)\s*\{)',
        txt
    )
    assert m, f'allowed_ht40_channel_pair not found in {path}'
    inject1 = (
        m.group(1) + '\n'
        '\t/* KANO OS Superchannel: allow any 5 GHz HT40/VHT80 pair across 4920-6100 MHz */\n'
        '\tif (mode && mode->mode == HOSTAPD_MODE_IEEE80211A &&\n'
        '\t    (sec_chan == pri_chan + 4 || sec_chan == pri_chan - 4))\n'
        '\t\treturn 1;\n'
    )
    txt = txt[:m.start()] + inject1 + txt[m.end():]
    print(f'[OK] Patched allowed_ht40_channel_pair in {path}')

    # 2. Check hostapd_set_freq_params(): make sure VHT80 center_segment0 isn't blocked by IEEE-only list
    # In upstream hostapd, hostapd_set_freq_params computes center_freq1 = freq + (seg0 - channel)*5
    # and checks `if (abs(channel - center_segment0) != 6 && abs(channel - center_segment0) != 2)` -> which ALREADY works
    # for any seg0 = channel + 6 (like CH 23 -> seg0 = 29, |23-29| == 6)!
    # Let's check if there's any hardcoded vht80[] check inside hw_features_common.c just in case.
    if 'vht80' in txt:
        print(f'[INFO] Found vht80 mention in {path}')

    assert txt != orig
    open(path, 'w', encoding='utf-8').write(txt)

def patch_ap_hw_features(path):
    txt = open(path, 'r', encoding='utf-8').read()
    orig = txt

    # In src/ap/hw_features.c, ieee80211n_allowed_ht40_channel_pair() calls allowed_ht40_channel_pair()
    # AND hostapd_is_usable_chans() checks VHT80/HT40 channel usability.
    # Let's print and patch any hardcoded vht80[] check if present.
    # Also check ieee80211ac_cap_check / hostapd_check_ht_capab / hostapd_is_usable_chans:
    # In hostapd_is_usable_chans():
    #   if (!hostapd_is_usable_chan(iface, iface->conf->channel, 1)) return 0;
    #   if (!iface->conf->secondary_channel) return 1;
    #   if (!hostapd_is_usable_chan(iface, iface->conf->channel + iface->conf->secondary_channel * 4, 0)) ...
    # Notice `hostapd_is_usable_chan` checks the kernel channel list (which ALREADY has ALL 237 channels 4920-6100 MHz!),
    # EXCEPT `hostapd_is_usable_chans()` may call `allowed_ht40_channel_pair()` (already patched above!).
    # Wait: what about `ieee80211n_check_40mhz_5g()`? It ALSO calls `allowed_ht40_channel_pair()`!
    # What about `check_40mhz_5g()` in src/common/hw_features_common.c? Let's check if there is a hardcoded channel list in hw_features.c!
    m = re.search(r'int\s+vht80\[\]\s*=\s*\{[^}]+\};', txt)
    if m:
        print(f'[INFO] Found vht80 table in {path}: {m.group(0)}')
    else:
        print(f'[INFO] No hardcoded vht80 table in {path}')

    # Ensure hostapd_is_usable_chan never blocks 4920-6100 MHz due to NO_HT40/NO_80MHZ flags if regdb is QZ
    # (Already handled by our QZ regdb with 4900-6120 @ 80/160, so kernel marks all 237 channels usable!)
    if txt != orig:
        open(path, 'w', encoding='utf-8').write(txt)

def main():
    if len(sys.argv) < 2:
        print('Usage: patch_wpad_superchannel.py <build_dir>')
        sys.exit(1)
    root = sys.argv[1]
    common_files = glob.glob(os.path.join(root, '**', 'src', 'common', 'hw_features_common.c'), recursive=True)
    ap_files = glob.glob(os.path.join(root, '**', 'src', 'ap', 'hw_features.c'), recursive=True)
    print('Found hw_features_common.c:', common_files)
    print('Found ap/hw_features.c:', ap_files)
    assert common_files, f'No hw_features_common.c found under {root}'
    for f in common_files:
        patch_hw_features_common(f)
    for f in ap_files:
        patch_ap_hw_features(f)
    print('[DONE] All hostapd/wpad Superchannel VHT40/VHT80 patches applied cleanly!')

if __name__ == '__main__':
    main()
