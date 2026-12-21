#!/usr/bin/env python3
"""
Patch OpenWrt hostapd / wpad-basic-mbedtls for ALL 237 Superchannels (4920-6100 MHz)
with ZERO channel collisions and FULL VHT20 / VHT40 / VHT80 support:
  - 4920..5000 MHz -> CH 224..240  (224 + (freq - 4920) / 5)
  - 5005..6100 MHz -> CH 1..220    ((freq - 5000) / 5)
  - is_6ghz_freq(freq <= 6100) -> false (treat 5935-6100 MHz as 5 GHz 802.11ac Superchannel!)
  - hostapd_set_freq_params() -> exact center_freq1 for CH 224..240 (4920-5000 MHz)!
"""
import os, re, sys, glob

def patch_hw_features_common(path):
    txt = open(path, 'r', encoding='utf-8').read()
    if 'KANO_SUPERCHANNEL_49_61_V2' in txt:
        print(f'[SKIP] Already patched: {path}')
        return

    # 1. Unlock allowed_ht40_channel_pair() for ANY +/-20 MHz 5 GHz pair
    m = re.search(
        r'(int\s+allowed_ht40_channel_pair\s*\([^)]*\)\s*\{)',
        txt
    )
    assert m, f'allowed_ht40_channel_pair not found in {path}'
    inject1 = (
        m.group(1) + '\n'
        '\t/* KANO_SUPERCHANNEL_49_61_V2: allow any 5 GHz HT40/VHT80 +/-20 MHz pair across 4920-6100 MHz */\n'
        '\tif (mode == HOSTAPD_MODE_IEEE80211A && p_chan && s_chan &&\n'
        '\t    (s_chan->freq == p_chan->freq + 20 || s_chan->freq == p_chan->freq - 20)) {\n'
        '\t\twpa_printf(MSG_WARNING, "KANO_SUPERCHANNEL_49_61_V2: allow HT40 pair %d/%d MHz", p_chan->freq, s_chan->freq);\n'
        '\t\treturn 1;\n'
        '\t}\n'
    )
    txt = txt[:m.start()] + inject1 + txt[m.end():]
    print(f'[OK] Patched allowed_ht40_channel_pair in {path}')

    # 2. Fix hostapd_set_freq_params() center_freq1 for 4920-5000 MHz (CH 224..240)
    # Upstream uses: data->center_freq1 = 5000 + center_segment0 * 5;
    # or:            data->center_freq1 = 4000 + center_segment0 * 5;
    # For our unified 224..240 map, 4920..5000 MHz needs: 4920 + (center_segment0 - 224) * 5!
    old_expr = '5000 + center_segment0 * 5'
    new_expr = '((freq >= 4920 && freq <= 5000 && center_segment0 >= 224) ? (4920 + (center_segment0 - 224) * 5) : (5000 + center_segment0 * 5))'
    if old_expr in txt:
        txt = txt.replace(old_expr, new_expr)
        print(f'[OK] Patched 5000 + center_segment0 * 5 in {path}')
    else:
        # Fallback: patch right after data->center_freq1 = ... inside hostapd_set_freq_params
        m_cf = re.search(r'(data->center_freq1\s*=\s*[^;]+;)', txt)
        assert m_cf, f'data->center_freq1 assignment not found in {path}'
        fix_cf = (
            m_cf.group(1) + '\n'
            '\tif (freq >= 4920 && freq <= 5000 && center_segment0 >= 224 && center_segment0 <= 240)\n'
            '\t\tdata->center_freq1 = 4920 + (center_segment0 - 224) * 5;\n'
        )
        txt = txt[:m_cf.start()] + fix_cf + txt[m_cf.end():]
        print(f'[OK] Patched data->center_freq1 fallback in {path}')

    # Also catch any `freq < 4000 + ...` or `center_freq1 = 4000 + center_segment0 * 5` for 4920..5000 MHz!
    old_4000 = '4000 + center_segment0 * 5'
    if old_4000 in txt:
        txt = txt.replace(old_4000, '((center_segment0 >= 224 && center_segment0 <= 240) ? (4920 + (center_segment0 - 224) * 5) : (4000 + center_segment0 * 5))')
        print(f'[OK] Patched 4000 + center_segment0 * 5 in {path}')

    open(path, 'w', encoding='utf-8').write(txt)

def patch_ieee802_11_common(path):
    txt = open(path, 'r', encoding='utf-8').read()
    if 'KANO_SUPERCHANNEL_49_61_V2' in txt:
        print(f'[SKIP] Already patched: {path}')
        return

    # 1. Patch is_6ghz_freq(int freq) so 5935..6100 MHz stays in 5 GHz 802.11ac Superchannel!
    m0 = re.search(
        r'(bool\s+is_6ghz_freq\s*\(\s*int\s+freq\s*\)\s*\{)',
        txt
    )
    assert m0, f'is_6ghz_freq not found in {path}'
    inject_6g = (
        m0.group(1) + '\n'
        '\t/* KANO_SUPERCHANNEL_49_61_V2: treat 5935-6100 MHz as 5 GHz 802.11ac Superchannel */\n'
        '\tif (freq <= 6100)\n'
        '\t\treturn false;\n'
    )
    txt = txt[:m0.start()] + inject_6g + txt[m0.end():]
    print(f'[OK] Patched is_6ghz_freq in {path}')

    # 2. Patch ieee80211_freq_to_chan(int freq, u8 *channel)
    m1 = re.search(
        r'(enum\s+hostapd_hw_mode\s+ieee80211_freq_to_chan\s*\(\s*int\s+freq\s*,\s*u8\s*\*\s*channel\s*\)\s*\{)',
        txt
    )
    assert m1, f'ieee80211_freq_to_chan not found in {path}'
    inject_f2c = (
        m1.group(1) + '\n'
        '\t/* KANO_SUPERCHANNEL_49_61_V2: collision-free 4920-6100 MHz 5 GHz Superchannel map */\n'
        '\tif (freq >= 4920 && freq <= 5000 && ((freq - 4920) % 5) == 0) {\n'
        '\t\t*channel = (u8) (224 + (freq - 4920) / 5);\n'
        '\t\treturn HOSTAPD_MODE_IEEE80211A;\n'
        '\t}\n'
        '\tif (freq >= 5005 && freq <= 6100 && ((freq - 5000) % 5) == 0) {\n'
        '\t\t*channel = (u8) ((freq - 5000) / 5);\n'
        '\t\treturn HOSTAPD_MODE_IEEE80211A;\n'
        '\t}\n'
    )
    txt = txt[:m1.start()] + inject_f2c + txt[m1.end():]
    print(f'[OK] Patched ieee80211_freq_to_chan in {path}')

    # 3. Patch ieee80211_freq_to_channel_ext(...)
    m2 = re.search(
        r'(enum\s+hostapd_hw_mode\s+ieee80211_freq_to_channel_ext\s*\(([^)]*)\)\s*\{)',
        txt, re.S
    )
    assert m2, f'ieee80211_freq_to_channel_ext not found in {path}'
    params = [p.strip().split()[-1].lstrip('*') for p in m2.group(2).split(',')]
    p_freq, p_sec, p_cw, p_op, p_ch = params[0], params[1], params[2], params[3], params[4]
    inject_ext = (
        m2.group(1) + '\n'
        '\t/* KANO_SUPERCHANNEL_49_61_V2: handle 4920-5000 MHz (CH 224-240) and 5900-6100 MHz (CH 180-220) */\n'
        f'\tif ({p_freq} >= 4920 && {p_freq} <= 5000 && (({p_freq} - 4920) % 5) == 0) {{\n'
        f'\t\t*{p_ch} = (u8) (224 + ({p_freq} - 4920) / 5);\n'
        f'\t\t*{p_op} = ({p_cw} == CONF_OPER_CHWIDTH_80MHZ) ? 128 : ({p_sec} ? 116 : 115);\n'
        '\t\treturn HOSTAPD_MODE_IEEE80211A;\n'
        '\t}\n'
        f'\tif ({p_freq} >= 5900 && {p_freq} <= 6100 && (({p_freq} - 5000) % 5) == 0) {{\n'
        f'\t\t*{p_ch} = (u8) (({p_freq} - 5000) / 5);\n'
        f'\t\t*{p_op} = ({p_cw} == CONF_OPER_CHWIDTH_80MHZ) ? 128 : ({p_sec} ? 126 : 125);\n'
        '\t\treturn HOSTAPD_MODE_IEEE80211A;\n'
        '\t}\n'
    )
    txt = txt[:m2.start()] + inject_ext + txt[m2.end():]
    print(f'[OK] Patched ieee80211_freq_to_channel_ext in {path}')

    # 4. Patch ieee80211_chan_to_freq(...) if present
    m3 = re.search(
        r'(int\s+ieee80211_chan_to_freq\s*\([^)]*u8\s+chan\s*\)\s*\{)',
        txt
    )
    if m3:
        inject_c2f = (
            m3.group(1) + '\n'
            '\t/* KANO_SUPERCHANNEL_49_61_V2 */\n'
            '\tif (op_class >= 115 && op_class <= 130) {\n'
            '\t\tif (chan >= 224 && chan <= 240)\n'
            '\t\t\treturn 4920 + (chan - 224) * 5;\n'
            '\t\tif (chan >= 1 && chan <= 220)\n'
            '\t\t\treturn 5000 + chan * 5;\n'
            '\t}\n'
        )
        txt = txt[:m3.start()] + inject_c2f + txt[m3.end():]
        print(f'[OK] Patched ieee80211_chan_to_freq in {path}')

    open(path, 'w', encoding='utf-8').write(txt)

def main():
    if len(sys.argv) < 2:
        print('Usage: patch_wpad_superchannel.py <hostapd_src_dir>')
        sys.exit(1)
    root = sys.argv[1]
    hw_files = glob.glob(os.path.join(root, '**', 'src', 'common', 'hw_features_common.c'), recursive=True)
    i11_files = glob.glob(os.path.join(root, '**', 'src', 'common', 'ieee802_11_common.c'), recursive=True)
    assert hw_files, f'No hw_features_common.c found under {root}'
    assert i11_files, f'No ieee802_11_common.c found under {root}'
    for f in hw_files:
        patch_hw_features_common(f)
    for f in i11_files:
        patch_ieee802_11_common(f)
    print('[DONE] wpad-basic-mbedtls unified 4920-6100 MHz V2 patches applied!')

if __name__ == '__main__':
    main()
