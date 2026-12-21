#!/usr/bin/env python3
"""
KANO OS — Full 4920–6100 MHz (237 Channels, 5 MHz Steps) Superchannel Patcher
Patches OpenWrt SDK mac80211 (cfg80211) + ath10k / ath10k-ct (mac.c, core.h, wmi.c) cleanly before compile.
"""
import argparse
import os
import re
import sys

MARKER = "KANO OS Superchannel 4920-6100 MHz"
NUM_5G_CHANS = 237  # 4920..6100 MHz in 5 MHz steps

def build_channel_table_entries(n_args=3):
    lines = []
    # 4920 - 5000 MHz (CH 224..240, 17 channels)
    for freq in range(4920, 5005, 5):
        ch = 224 + (freq - 4920) // 5
        if n_args == 2:
            lines.append(f"\tCHAN5G({ch}, {freq}),")
        else:
            lines.append(f"\tCHAN5G({ch}, {freq}, 0),")
    # 5005 - 6100 MHz (CH 1..220, 220 channels; 5100=CH20, 5480=CH96, 5825=CH165, 6010=CH202, 6100=CH220)
    for freq in range(5005, 6105, 5):
        ch = (freq - 5000) // 5
        if n_args == 2:
            lines.append(f"\tCHAN5G({ch}, {freq}),")
        else:
            lines.append(f"\tCHAN5G({ch}, {freq}, 0),")
    assert len(lines) == NUM_5G_CHANS
    return "\n".join(lines) + "\n"

def patch_cfg80211_util(path):
    txt = open(path, "r", encoding="utf-8").read()
    if MARKER in txt:
        print(f"[SKIP] Already patched cfg80211 util.c: {path}")
        return True
    orig = txt

    # 1. Patch ieee80211_channel_to_freq_khz() for NL80211_BAND_5GHZ
    old_5g = re.search(
        r"(case NL80211_BAND_5GHZ:\s*\n\s*if\s*\(chan\s*>=\s*182\s*&&\s*chan\s*<=\s*196\)\s*\n\s*return\s+MHZ_TO_KHZ\(4000\s*\+\s*chan\s*\*\s*5\);\s*\n\s*else\s*\n\s*return\s+MHZ_TO_KHZ\(5000\s*\+\s*chan\s*\*\s*5\);)",
        txt,
    )
    if not old_5g:
        raise RuntimeError(f"Could not locate NL80211_BAND_5GHZ block in {path}")

    new_5g = (
        "case NL80211_BAND_5GHZ:\n"
        "\t\tif (chan >= 224 && chan <= 240)\n"
        "\t\t\treturn MHZ_TO_KHZ(4920 + (chan - 224) * 5);\n"
        "\t\telse if (chan >= 1 && chan <= 220)\n"
        "\t\t\treturn MHZ_TO_KHZ(5000 + chan * 5);\n"
        "\t\telse\n"
        "\t\t\treturn 0;"
    )
    txt = txt[: old_5g.start()] + new_5g + txt[old_5g.end() :]

    # 2. Patch ieee80211_freq_khz_to_channel() so 4920..6100 MHz map cleanly to CH 224..240 & 1..220
    fn_pat = re.search(
        r"(int\s+ieee80211_freq_khz_to_channel\s*\(u32\s+freq\)\s*\{[^{]*?freq\s*=\s*KHZ_TO_MHZ\(freq\);)",
        txt,
        re.DOTALL,
    )
    if not fn_pat:
        raise RuntimeError(f"Could not locate ieee80211_freq_khz_to_channel in {path}")

    inject = (
        f"\n\t/* {MARKER} (237 channels, 5 MHz steps) */\n"
        "\tif (freq >= 4920 && freq <= 5000)\n"
        "\t\treturn 224 + (freq - 4920) / 5;\n"
        "\tif (freq >= 5005 && freq <= 6100)\n"
        "\t\treturn (freq - 5000) / 5;\n"
    )
    txt = txt[: fn_pat.end()] + inject + txt[fn_pat.end() :]

    assert txt != orig
    open(path, "w", encoding="utf-8", newline="\n").write(txt)
    print(f"[OK] Patched cfg80211 util.c: {path}")
    return True

def patch_ath10k_dir(ath_dir, mac_path):
    txt = open(mac_path, "r", encoding="utf-8").read()
    m2g = re.search(r"ath10k_2ghz_channels\s*\[\s*\]\s*=\s*\{(.*?)\n\};", txt, re.DOTALL)
    n2g = len(re.findall(r"CHAN2G\(", m2g.group(1))) if m2g else 14
    total_chans = n2g + NUM_5G_CHANS

    # 1. Patch mac.c
    if MARKER in txt:
        print(f"[SKIP] Already patched ath10k mac.c: {mac_path}")
    else:
        orig = txt
        m = re.search(
            r"(static\s+(?:const\s+)?struct\s+ieee80211_channel\s+ath10k_5ghz_channels\s*\[\s*\]\s*=\s*\{\s*\n)(.*?)(\n\};)",
            txt,
            re.DOTALL,
        )
        if not m:
            raise RuntimeError(f"Could not locate ath10k_5ghz_channels[] in {mac_path}")

        sample = re.search(r"CHAN5G\(([^)]+)\)", m.group(2))
        n_args = len(sample.group(1).split(",")) if sample else 3
        entries = f"\t/* {MARKER} (237 channels, 5 MHz steps) */\n" + build_channel_table_entries(n_args)
        txt = txt[: m.start(2)] + entries.rstrip("\n") + txt[m.end(2) :]

        # Ensure firmware low_5ghz_chan / high_5ghz_chan bounds allow 4920..6100 MHz
        txt = re.sub(
            r"(if\s*\(\s*ar->low_5ghz_chan\s*&&\s*ar->high_5ghz_chan\s*\)\s*\{)",
            r"\1\n\t\t\tif (ar->low_5ghz_chan > 4920) ar->low_5ghz_chan = 4920;\n\t\t\tif (ar->high_5ghz_chan < 6100) ar->high_5ghz_chan = 6100;",
            txt,
        )

        # Patch A: Keep WMI_SCAN_CHAN_LIST <= 60 channels (<= 1456 B < 2048 B QCA4019 CE max!)
        old_wmi_list = "ret = ath10k_wmi_scan_chan_list(ar, &arg);"
        if old_wmi_list in txt:
            new_wmi_list = (
                "/* KANO OS: Keep WMI_SCAN_CHAN_LIST <= 60 channels (< 2048 B CE limit) */\n"
                "\tif (arg.n_channels > 60) {\n"
                "\t\tstruct wmi_scan_chan_list_arg sub = {0};\n"
                "\t\tint step = (arg.n_channels + 59) / 60;\n"
                "\t\tint k, dst = 0;\n"
                "\t\tsub.channels = kcalloc(60, sizeof(*sub.channels), GFP_KERNEL);\n"
                "\t\tif (sub.channels) {\n"
                "\t\t\tfor (k = 0; k < arg.n_channels && dst < 60; k += step)\n"
                "\t\t\t\tsub.channels[dst++] = arg.channels[k];\n"
                "\t\t\tsub.n_channels = dst;\n"
                "\t\t\tret = ath10k_wmi_scan_chan_list(ar, &sub);\n"
                "\t\t\tkfree(sub.channels);\n"
                "\t\t} else {\n"
                "\t\t\tret = -ENOMEM;\n"
                "\t\t}\n"
                "\t} else {\n"
                "\t\tret = ath10k_wmi_scan_chan_list(ar, &arg);\n"
                "\t}"
            )
            txt = txt.replace(old_wmi_list, new_wmi_list, 1)
            print(f"[OK] Patched ath10k_mac_update_channel_list (<=60 ch WMI cap): {mac_path}")

        # Patch B: In ath10k_start_scan(), cap to <=60 channels and push exact scan freqs to firmware
        old_scan = re.search(
            r"if\s*\(\s*req->n_channels\s*\)\s*\{\s*\n"
            r"\s*arg\.n_channels\s*=\s*req->n_channels;\s*\n"
            r"\s*for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*arg\.n_channels;\s*i\+\+\s*\)\s*\n"
            r"\s*arg\.channels\[i\]\s*=\s*req->channels\[i\]->center_freq;\s*\n"
            r"\s*\}",
            txt,
        )
        if old_scan:
            new_scan = (
                "if (req->n_channels) {\n"
                "\t\t/* KANO OS: Push exact requested scan freqs (<=60) to firmware before scan */\n"
                "\t\tu32 max_ch = min_t(u32, ARRAY_SIZE(arg.channels), 60);\n"
                "\t\tstruct wmi_scan_chan_list_arg sc_arg = {0};\n"
                "\t\targ.n_channels = min_t(u32, req->n_channels, max_ch);\n"
                "\t\tsc_arg.n_channels = arg.n_channels;\n"
                "\t\tsc_arg.channels = kcalloc(arg.n_channels, sizeof(*sc_arg.channels), GFP_KERNEL);\n"
                "\t\tif (sc_arg.channels) {\n"
                "\t\t\tfor (i = 0; i < arg.n_channels; i++) {\n"
                "\t\t\t\tstruct ieee80211_channel *c = req->channels[i];\n"
                "\t\t\t\tstruct wmi_channel_arg *wc = &sc_arg.channels[i];\n"
                "\t\t\t\twc->freq = c->center_freq;\n"
                "\t\t\t\twc->band_center_freq1 = c->center_freq;\n"
                "\t\t\t\twc->allow_ht = true;\n"
                "\t\t\t\twc->allow_vht = true;\n"
                "\t\t\t\twc->allow_ibss = true;\n"
                "\t\t\t\twc->ht40plus = !(c->flags & IEEE80211_CHAN_NO_HT40PLUS);\n"
                "\t\t\t\twc->max_power = c->max_power * 2;\n"
                "\t\t\t\twc->max_reg_power = c->max_reg_power * 2;\n"
                "\t\t\t\twc->max_antenna_gain = ath10k_get_max_antenna_gain(ar, c->max_antenna_gain);\n"
                "\t\t\t\twc->mode = (c->band == NL80211_BAND_2GHZ) ? MODE_11G : MODE_11A;\n"
                "\t\t\t}\n"
                "\t\t\tath10k_wmi_scan_chan_list(ar, &sc_arg);\n"
                "\t\t\tkfree(sc_arg.channels);\n"
                "\t\t}\n"
                "\t\tfor (i = 0; i < arg.n_channels; i++)\n"
                "\t\t\targ.channels[i] = req->channels[i]->center_freq;\n"
                "\t}"
            )
            txt = txt[: old_scan.start()] + new_scan + txt[old_scan.end() :]
            print(f"[OK] Patched ath10k_start_scan (dynamic WMI scan_chan_list): {mac_path}")

        # Patch C: In ath10k_vdev_start_restart(), push target 5GHz channel before vdev start/restart
        old_vdev = re.search(
            r"(if\s*\(\s*restart\s*\)\s*\n\s*ret\s*=\s*ath10k_wmi_vdev_restart\(ar,\s*&arg\);\s*\n\s*else\s*\n\s*ret\s*=\s*ath10k_wmi_vdev_start\(ar,\s*&arg\);)",
            txt,
        )
        if old_vdev:
            new_vdev = (
                "/* KANO OS: Ensure target 5GHz superchannel is registered in firmware before vdev start */\n"
                "\tif (chandef->chan->band == NL80211_BAND_5GHZ) {\n"
                "\t\tstruct wmi_channel_arg kch = arg.channel;\n"
                "\t\tstruct wmi_scan_chan_list_arg ksc = { .n_channels = 1, .channels = &kch };\n"
                "\t\tkch.band_center_freq1 = kch.freq;\n"
                "\t\tkch.mode = MODE_11A;\n"
                "\t\tkch.allow_ht = true;\n"
                "\t\tkch.allow_vht = true;\n"
                "\t\tkch.allow_ibss = true;\n"
                "\t\tkch.ht40plus = true;\n"
                "\t\tath10k_wmi_scan_chan_list(ar, &ksc);\n"
                "\t}\n\n\t" + old_vdev.group(1)
            )
            txt = txt[: old_vdev.start()] + new_vdev + txt[old_vdev.end() :]
            print(f"[OK] Patched ath10k_vdev_start_restart (target 5GHz channel sync): {mac_path}")

        assert txt != orig
        open(mac_path, "w", encoding="utf-8", newline="\n").write(txt)
        print(f"[OK] Patched ath10k mac.c (n_args={n_args}, n2g={n2g}, total={total_chans}): {mac_path}")

    # 2. Patch core.h (ATH10K_NUM_CHANS & ATH10K_MAX_5G_CHAN for BUILD_BUG_ON + survey[])
    core_h = os.path.join(ath_dir, "core.h")
    if os.path.isfile(core_h):
        ch = open(core_h, "r", encoding="utf-8").read()
        if MARKER not in ch:
            ch_new = re.sub(
                r"(#define\s+ATH10K_NUM_CHANS\s+)\d+",
                rf"\g<1>{total_chans} /* {MARKER} */",
                ch,
            )
            ch_new = re.sub(
                r"(#define\s+ATH10K_MAX_5G_CHAN\s+)\d+",
                r"\g<1>240",
                ch_new,
            )
            if ch_new != ch:
                open(core_h, "w", encoding="utf-8", newline="\n").write(ch_new)
                print(f"[OK] Patched ath10k core.h (ATH10K_NUM_CHANS={total_chans}, ATH10K_MAX_5G_CHAN=240): {core_h}")

    # 3. Patch wmi.c (mgmt RX band selection so 5GHz channels 1..35 & 174..240 are never dropped or mapped to 2.4GHz)
    wmi_c = os.path.join(ath_dir, "wmi.c")
    if os.path.isfile(wmi_c):
        wc = open(wmi_c, "r", encoding="utf-8").read()
        if MARKER not in wc:
            pat = re.compile(
                r"if\s*\(\s*channel\s*>=\s*1\s*&&\s*channel\s*<=\s*14\s*\)\s*\{\s*\n"
                r"\s*status->band\s*=\s*NL80211_BAND_2GHZ;\s*\n"
                r"\s*\}\s*else\s*if\s*\(\s*channel\s*>=\s*36\s*&&\s*channel\s*<=\s*(?:ATH10K_MAX_5G_CHAN|\d+)\s*\)\s*\{\s*\n"
                r"\s*status->band\s*=\s*NL80211_BAND_5GHZ;",
            )
            repl = (
                f"/* {MARKER} */\n"
                "\tif (ar->mac.sbands[NL80211_BAND_5GHZ].n_channels &&\n"
                "\t    !ar->mac.sbands[NL80211_BAND_2GHZ].n_channels &&\n"
                "\t    channel >= 1 && channel <= 240) {\n"
                "\t\tstatus->band = NL80211_BAND_5GHZ;\n"
                "\t} else if (channel >= 1 && channel <= 14) {\n"
                "\t\tstatus->band = NL80211_BAND_2GHZ;\n"
                "\t} else if (channel >= 15 && channel <= 240) {\n"
                "\t\tstatus->band = NL80211_BAND_5GHZ;"
            )
            wc_new, count = pat.subn(repl, wc)
            if count > 0:
                open(wmi_c, "w", encoding="utf-8", newline="\n").write(wc_new)
                print(f"[OK] Patched ath10k wmi.c mgmt-RX band mapping ({count}x): {wmi_c}")
            else:
                print(f"[WARN] mgmt-RX band pattern not found in {wmi_c}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("build_dir")
    ap.add_argument("--target", choices=["all", "cfg80211", "ath10k"], default="all")
    args = ap.parse_args()

    patched_cfg = 0
    patched_ath = 0

    for root, _, files in os.walk(args.build_dir):
        norm = root.replace("\\", "/")
        for f in files:
            p = os.path.join(root, f)
            if args.target in ("all", "cfg80211") and f == "util.c" and norm.endswith("net/wireless"):
                if "ieee80211_channel_to_freq_khz" in open(p, "r", encoding="utf-8", errors="ignore").read():
                    patch_cfg80211_util(p)
                    patched_cfg += 1
            elif args.target in ("all", "ath10k") and f == "mac.c" and ("ath10k" in norm):
                content = open(p, "r", encoding="utf-8", errors="ignore").read()
                if "ath10k_5ghz_channels" in content:
                    patch_ath10k_dir(root, p)
                    patched_ath += 1

    print(f"Summary (target={args.target}): patched_cfg80211={patched_cfg}, patched_ath10k={patched_ath}")
    if args.target in ("all", "cfg80211") and patched_cfg == 0:
        raise RuntimeError("No cfg80211 util.c found to patch!")
    if args.target in ("all", "ath10k") and patched_ath == 0:
        raise RuntimeError("No ath10k mac.c found to patch!")

if __name__ == "__main__":
    main()
