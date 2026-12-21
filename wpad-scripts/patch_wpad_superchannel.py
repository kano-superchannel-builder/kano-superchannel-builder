#!/usr/bin/env python3
"""
Patch OpenWrt hostapd / wpad-basic-mbedtls so VHT40 and VHT80 (80 MHz) work on
ALL 5 GHz Superchannels (4920-6100 MHz), e.g. CH 23 (5115 MHz), CH 25 (5125 MHz),
CH 96 (5480 MHz), CH 184 (4920 MHz), CH 200 (6000 MHz), etc.
"""
import os, re, sys, glob

def patch_hw_features_common(path):
    txt = open(path, 'r', encoding='utf-8').read()
    if 'KANO_SUPERCHANNEL_VHT80' in txt:
        print(f'[SKIP] Already patched: {path}')
        return True

    m = re.search(
        r'(int\s+allowed_ht40_channel_pair\s*\([^)]*\)\s*\{)',
        txt
    )
    assert m, f'allowed_ht40_channel_pair not found in {path}'
    inject1 = (
        m.group(1) + '\n'
        '\t/* KANO_SUPERCHANNEL_VHT80: allow any 5 GHz HT40/VHT80 pair across 4920-6100 MHz */\n'
        '\tif (mode && mode->mode == HOSTAPD_MODE_IEEE80211A &&\n'
        '\t    (sec_chan == pri_chan + 4 || sec_chan == pri_chan - 4)) {\n'
        '\t\twpa_printf(MSG_WARNING, "KANO_SUPERCHANNEL_VHT80: allow HT40 pair (%d, %d)", pri_chan, sec_chan);\n'
        '\t\treturn 1;\n'
        '\t}\n'
    )
    txt = txt[:m.start()] + inject1 + txt[m.end():]
    open(path, 'w', encoding='utf-8').write(txt)
    print(f'[OK] Patched allowed_ht40_channel_pair in {path}')
    return True

def main():
    if len(sys.argv) < 2:
        print('Usage: patch_wpad_superchannel.py <hostapd_src_dir>')
        sys.exit(1)
    root = sys.argv[1]
    common_files = glob.glob(os.path.join(root, '**', 'src', 'common', 'hw_features_common.c'), recursive=True)
    print('Found hw_features_common.c:', common_files)
    assert common_files, f'No hw_features_common.c found under {root}'
    for f in common_files:
        patch_hw_features_common(f)
    print('[DONE] wpad-basic-mbedtls Superchannel VHT40/VHT80 patch applied!')

if __name__ == '__main__':
    main()
