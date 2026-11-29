#!/bin/bash
set -euo pipefail

usage() {
    echo "Usage: $0 [--allow-unknown] --stock MODEM.img VENDOR.img SPEAKER.bin OUTPUT_DIR" >&2
    echo "       $0 [--allow-unknown] --android-vendor VENDOR.img OUTPUT_DIR" >&2
    exit 2
}
allow_unknown=false
if [[ ${1:-} == --allow-unknown ]]; then
    allow_unknown=true
    shift
fi
[[ $# -gt 0 ]] || usage
mode=$1
case "$mode" in
    --stock)
        [[ $# == 5 ]] || usage
        modem=$(realpath "$2")
        vendor=$(realpath "$3")
        speaker=$(realpath "$4")
        output=$5
        command -v mcopy >/dev/null
        ;;
    --android-vendor)
        [[ $# == 3 ]] || usage
        vendor=$(realpath "$2")
        output=$3
        ;;
    *) usage ;;
esac
command -v debugfs >/dev/null
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
manifests=("$root"/config/firmware-*.sha256)
[[ -f "${manifests[0]}" ]] || {
    echo "No firmware checksum manifests found." >&2
    exit 1
}
# All manifests describe the same required paths.
inventory=${manifests[0]}
speaker_rca=qcom/msm8953/lenovo/cd-18781y/tas5782mRCA1.bin
speaker_regpairs=tas5728m_dsp_lenovo_cd-18781y.bin
speaker_sha=$(awk -v name="$speaker_rca" '$2 == name { print $1; exit }' "$inventory")
if [[ ! $speaker_sha =~ ^[0-9a-f]{64}$ ]]; then
    echo "Missing or invalid calibrated speaker RCA checksum: $inventory" >&2
    exit 1
fi
[[ ! -e "$output" && ! -L "$output" ]] || {
    echo "Output exists; refusing to replace firmware: $output" >&2
    exit 1
}
mkdir -p "$(dirname -- "$output")"
parent=$(CDPATH='' cd -- "$(dirname -- "$output")" && pwd)
output="$parent/$(basename -- "$output")"
work=$(mktemp -d "$parent/.tsv-firmware.XXXXXX")
trap 'if [[ -d "$work" ]]; then rm -r -- "$work"; fi' EXIT

read_vendor() {
    local source=$1 destination=$2
    mkdir -p "$(dirname -- "$destination")" &&
        debugfs -R "cat $source" "$vendor" > "$destination" &&
        [[ -s "$destination" ]]
}

dump_vendor() {
    local source=$1 destination=$2
    if ! read_vendor "$source" "$destination"; then
        echo "Missing vendor firmware: $source" >&2
        exit 1
    fi
}

build_speaker_rca() {
    mkdir -p "$(dirname -- "$work/$speaker_rca")"
    python3 "$root/tools/tas5782m-rca.py" build "$1" "$work/$speaker_rca"
}

if [[ "$mode" == --android-vendor ]]; then
    while read -r _checksum name; do
        if [[ $name != "$speaker_rca" ]]; then
            dump_vendor "/firmware/$name" "$work/$name"
        elif ! read_vendor "/firmware/$name" "$work/$name"; then
            echo "Converting speaker DSP tuning from an older vendor image."
            dump_vendor "/firmware/$speaker_regpairs" "$work/.speaker-regpairs"
            build_speaker_rca "$work/.speaker-regpairs"
            rm -- "$work/.speaker-regpairs"
        fi
    done < "$inventory"
else
    while read -r source name; do
        mkdir -p "$(dirname -- "$work/$name")"
        mcopy -i "$modem" "::/image/$source" "$work/$name"
    done < "$root/tools/stock-firmware.map"
    for name in a506_zap.mdt a506_zap.b02; do
        dump_vendor "/firmware/$name" "$work/qcom/msm8953/lenovo/cd-18781y/$name"
    done
    wifi="$work/ath10k/QCA9379/hw1.0"
    mkdir -p "$wifi" "$work/.wifi-raw"
    mcopy -i "$modem" ::/image/bdwlan30.bin "$wifi/board.bin"
    mcopy -i "$modem" ::/image/otp30.bin "$work/.wifi-raw/otp30.bin"
    mcopy -i "$modem" ::/image/qwlan30.bin "$work/.wifi-raw/qwlan30.bin"
    # Fixed metadata reproduces the qualified ath10k container byte-for-byte.
    python3 "$root/tools/ath10k-fwencoder" --create \
        --firmware-version=WLAN.NPL.1.6-00163-QCANPLSWPZ-1 --timestamp=1790577118 \
        --features=ignore-otp-result --set-wmi-op-version=tlv --set-htt-op-version=tlv \
        --otp="$work/.wifi-raw/otp30.bin" --firmware="$work/.wifi-raw/qwlan30.bin" \
        --output="$wifi/firmware-sdio-5.bin"
    rm -- "$work/.wifi-raw/otp30.bin" "$work/.wifi-raw/qwlan30.bin"
    rmdir "$work/.wifi-raw"
    build_speaker_rca "$speaker"
fi
while read -r _checksum name; do
    [[ -s "$work/$name" ]] || {
        echo "Missing or empty firmware: $name" >&2
        exit 1
    }
done < "$inventory"

if ! (cd "$work" && printf '%s  %s\n' "$speaker_sha" "$speaker_rca" |
        sha256sum --status --check); then
    echo "Speaker RCA does not match the calibrated ThinkSmart firmware: $speaker_rca" >&2
    exit 1
fi

matched_manifest=
for manifest in "${manifests[@]}"; do
    if (cd "$work" && sha256sum --status --check "$manifest"); then
        matched_manifest=$(basename -- "$manifest")
        break
    fi
done
if [[ -n "$matched_manifest" ]]; then
    echo "Firmware checksums match $matched_manifest."
elif "$allow_unknown"; then
    echo "WARNING: Accepting an unknown firmware set because --allow-unknown was specified." >&2
    echo "Required files are present and nonempty; their integrity and compatibility are not verified." >&2
else
    echo "Firmware does not match a known complete set." >&2
    echo "Use --allow-unknown only to accept unqualified firmware deliberately." >&2
    exit 1
fi
mv -T --no-clobber "$work" "$output"
if [[ -d "$work" ]]; then
    echo "Output appeared during extraction; refusing to replace it: $output" >&2
    exit 1
fi
echo "Extracted firmware to $output; input images were not modified."
