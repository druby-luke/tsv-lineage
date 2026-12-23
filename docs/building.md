# Building ThinkSmart View images

## 1. Set up the build host

Use x86-64 Linux, Bash and a case-sensitive filesystem with at least **350 GiB
free**. Dependencies are listed in the [Dockerfile](../Dockerfile).

From this checkout, start the Docker builder:

```sh
docker compose build
docker compose run --rm builder
```

Docker starts in `/android`, a persistent source volume. This checkout is
mounted at `/integration`. Set `HOST_UID` / `HOST_GID` before building the
container if needed. On Apple Silicon, enable Docker's amd64/Rosetta emulation.

On native Linux, install the Dockerfile dependencies and create an empty
Android source directory instead:

```sh
mkdir android-tsv
cd android-tsv
```

Run the remaining build commands from a new Android source root in the same
Bash session. In Docker, that is `/android`.

## 2. Fetch sources and apply patches

```sh
DEVICE=device/lenovo/thinksmart
mkdir -p device/lenovo
git clone --recurse-submodules https://github.com/salaman/tsv-lineage.git "$DEVICE"
```

To build from this checkout instead, replace the `git clone` command with:

```sh
cp -a /integration "$DEVICE"
git -C "$DEVICE" submodule update --init --recursive
```

Outside Docker, replace `/integration` with this checkout's absolute path.
Use a real device directory, not a symlink.

`repo init` reads the manifest from the device-tree commit in `SOURCE_REV`.
Commit any manifest edits before syncing:

```sh
SOURCE_REV=$(git -C "$DEVICE" rev-parse HEAD)
repo init -u "file://$PWD/$DEVICE" \
  -b "$SOURCE_REV" -m manifests/locked.xml --git-lfs
repo sync -c --no-tags --no-clone-bundle --fail-fast -j4
bash "$DEVICE/tools/apply-patches.sh" "$PWD"
```

Apply queues **once to clean projects**. Patches run in numbered filename order
within each project; there are no `series` files. The helper
leaves uncommitted changes and stops on errors without resetting sources.

Scripts and patches require LF line endings; `.gitattributes` enforces this
for new checkouts.

### Update an existing source tree

Before syncing a new manifest revision, return the patched projects to a clean
state so you can reapply the queues. The commands below discard uncommitted
changes and remove untracked files in those projects. Save any local work first.

```sh
find "$DEVICE/patches" -name '*.patch' -exec dirname {} \; | sort -u \
  | sed "s#^$DEVICE/patches/##" | while read -r project; do
    git -C "$project" reset -q --hard && git -C "$project" clean -fdq
  done
```

Then set `SOURCE_REV` to the new device-tree commit, repeat `repo init` and
`repo sync`, and apply the patch queues again. If a changed manifest remote
causes `repo sync` to report a project mismatch, rerun with `--force-sync`
only after confirming the affected project has no local changes.

## 3. Extract firmware

For release builds, use the [mixed 211116.114 profile](../config/firmware-CD_18781Y.211116.114-v111-adsp-wifi.sha256).
Assemble it from two stock releases or extract it from a vendor image that
already contains the mixed profile. Keep firmware inputs and built vendor images private.

With Docker, keep inputs in this checkout's `private/` directory. In the build
shell, set:

```sh
PRIVATE=/integration/private
```

On native Linux, set `PRIVATE` to the absolute path of the input directory.

### Assemble from stock releases

| Input | Origin |
|---|---|
| ADSP, Venus, Bluetooth | Stock `modem` partition |
| GPU zap | Stock `vendor` partition; not `modem/image/gfx.mdt` |
| Wi-Fi | Stock modem board/firmware/OTP; the helper creates the ath10k container |
| Speaker DSP tuning | [Community board firmware](https://gitlab.com/kaechele/postmarketos-vendor-lenovo-cd-18781y), `sound/tas5728m_dsp_lenovo_cd-18781y.bin` |

Keep each release's modem and vendor images together. Use the community speaker
tuning file for both releases; the extractor converts and verifies it.

For [211116.114](../config/firmware-CD_18781Y.211116.114.sha256), the source is
`ota.211116.1637047970.V114-user.zip` (SHA-256:
`c41625b1ce3ee125841a524f8f7d80c166bff2937da328b5badf54ca38b1bf29`).
Save `firmware-update/NON-HLOS.bin` as `modem-v114.img` and reconstruct
`vendor-v114.img` from `vendor.transfer.list` and `vendor.new.dat.br`. The
OTA does not include the separate DSP image used for Fluence.

Alternatively, read `modem` and `vendor` from a device running stock Android.
On the host, from this checkout, use EDL (example for 211116.114):

```sh
mkdir -p private
edl r modem private/modem-v114.img
edl r vendor private/vendor-v114.img
```

If you have root ADB and a read-only `/vendor` mount, you can read the same
stock partitions instead:

```sh
mkdir -p private
adb exec-out cat /dev/block/by-name/modem > private/modem-v114.img
adb exec-out cat /dev/block/by-name/vendor > private/vendor-v114.img
```

Place the stock 210507.111 inputs alongside those files as `modem-v111.img` and
`vendor-v111.img`. In the build shell, extract each pair to a separate directory.
Repeat this command with `v111` in place of `v114` for the older release:

```sh
bash "$DEVICE/tools/extract-firmware.sh" --stock \
  "$PRIVATE/modem-v114.img" "$PRIVATE/vendor-v114.img" \
  "$PRIVATE/tas5728m_dsp_lenovo_cd-18781y.bin" "$PRIVATE/firmware-v114"
```

Once both extractions succeed, use V114 as the base and take the ADSP files and
Wi-Fi firmware from V111. Leave `$DEVICE/firmware` absent until this step:

```sh
test ! -e "$DEVICE/firmware" &&
  cp -a "$PRIVATE/firmware-v114" "$DEVICE/firmware" &&
  cp "$PRIVATE/firmware-v111"/adsp.* "$DEVICE/firmware/" &&
  cp "$PRIVATE/firmware-v111/ath10k/QCA9379/hw1.0/firmware-sdio-5.bin" \
    "$DEVICE/firmware/ath10k/QCA9379/hw1.0/"
```

### Reuse a mixed-profile vendor image

Instead of assembling from stock, use a raw vendor image from a build known to
contain the mixed profile. To read it from a running device, use root ADB
with `/vendor` mounted read-only. On the host, from this checkout:

```sh
mkdir -p private
adb exec-out cat /dev/block/by-name/vendor > private/vendor.img
```

In the build shell, extract the firmware:

```sh
bash "$DEVICE/tools/extract-firmware.sh" --android-vendor \
  "$PRIVATE/vendor.img" "$DEVICE/firmware"
```

### Verify the release profile

Check the firmware tree before adding Fluence:

```sh
(cd "$DEVICE" && cd firmware && sha256sum --check \
  ../config/firmware-CD_18781Y.211116.114-v111-adsp-wifi.sha256)
```

For a comparison build, you can extract a single stock release directly to
`$DEVICE/firmware`. The [stock checksum sets](../config/) list the known
profiles. To try an unlisted version, put `--allow-unknown` before `--stock`
or `--android-vendor`. This accepts an unknown set with a warning; required
files and the calibrated speaker checksum still have to pass. It does not
establish compatibility.

### Add the private Fluence firmware

Fluence is included in the standard build. Use a raw stock Android vendor
image and Lenovo's `adspso.bin` (or read `dsp` with `edl r dsp private/dsp.img`)
as the inputs below. Move any existing
`$DEVICE/firmware/thinksmart/fluence` directory aside first; the extractor
will not overwrite it.

```sh
python3 "$DEVICE/tools/extract-fluence.py" --stock-dsp "$PRIVATE/dsp.img" \
  "$PRIVATE/stock-vendor.img" "$DEVICE/firmware"
```

To reuse the packaged files from a private vendor image with both Fluence
routes, pass that image and omit `--stock-dsp`. For older or recognition-only
vendor images, use the stock inputs. The extractor requires matching hashes.
See [Fluence audio](../audio/fluence/README.md) for runtime behavior and diagnostics.

## 4. Build Android images

```sh
source build/envsetup.sh
lunch lineage_thinksmart cp2a userdebug
m bootimage recoveryimage systemimage vendorimage
```

Use `vendorimage`, not `vendorimage-nodeps`, to include required build
dependencies such as kernel modules.

Boots are quiet by default; ADB `logcat` and `dmesg` remain available. For
on-screen diagnostics, export `THINKSMART_BOOT_CONSOLE=true` before `lunch`.

For the experimental software echo cancellation build, export
`THINKSMART_VOICE_AEC=true` before `lunch` and build `vendorimage`.
Unset the variable for the standard build.

Set the output paths and add Android's host tools to `PATH`. Use an output
directory that does not already exist so the image set cannot pick up files
from an earlier build:

```sh
PRODUCT="$PWD/out/target/product/thinksmart"
FLASH="$PWD/flash-images"
export PATH="$PWD/out/host/linux-x86/bin:$PATH"
mkdir "$FLASH"
```

## 5. Build lk2nd (optional)

Skip this step if you will preserve the installed lk2nd. To build a new loader,
install the ARM32 toolchain and Python signing dependencies listed in the
[upstream build guide](https://github.com/msm8916-mainline/lk2nd/blob/main/Documentation/building.md).
Clone lk2nd, or set `LK2ND` to an existing checkout:

```sh
LK2ND="$HOME/lk2nd"
git clone https://github.com/msm8916-mainline/lk2nd.git "$LK2ND"
make -C "$LK2ND" SIGN_BOOTIMG=1 LK2ND_QCDTBS= DEBUG=0 lk2nd-msm8953
```

Signing and empty QCDT are required for this model. `DEBUG` defaults to `1`;
display logging is off unless `DEBUG_FBCON=1`, so `DEBUG_FBCON=0` is unnecessary.
The loader is `build-lk2nd-msm8953/lk2nd.img` inside the lk2nd checkout.
Upstream uses public test signing credentials, not a private secure-boot key.

## 6. Prepare boot, system and vendor images

Pair the Android boot payload with the DTB from the same build:

```sh
DTB="$PRODUCT/obj/KERNEL_OBJ/arch/arm64/boot/dts/qcom/apq8053-lenovo-cd-18781y.dtb"
```

Choose one of the following boot-image recipes.

### Preserve the installed lk2nd

Use this device's full physical 32 MiB boot backup containing lk2nd, never
another unit's. Reuse an existing backup while the installed lk2nd is unchanged.

If you need a new backup, read it on the host from this checkout with root ADB,
or use the EDL backup command in the [flashing guide](flashing.md):

```sh
mkdir -p private
adb exec-out cat /dev/block/by-name/boot > private/original-physical-boot.img
```

Then, in the build shell:

```sh
python3 "$DEVICE/tools/prepare-boot.py" \
  --existing-boot "$PRIVATE/original-physical-boot.img" \
  --payload "$PRODUCT/boot.img" --dtb "$DTB" --output "$FLASH/boot.img"
```

### Include a new lk2nd

Use the signed loader from step 5. The helper checks layout, not signature
authenticity.

```sh
python3 "$DEVICE/tools/prepare-boot.py" \
  --lk2nd "$LK2ND/build-lk2nd-msm8953/lk2nd.img" \
  --payload "$PRODUCT/boot.img" --dtb "$DTB" --output "$FLASH/boot.img"
```

### Convert system and vendor to raw images

```sh
simg2img "$PRODUCT/system.img" "$FLASH/system.img"
simg2img "$PRODUCT/vendor.img" "$FLASH/vendor.img"
```

## 7. Generate clean-install wipe images

Skip this step for data-preserving updates. Generate fresh filesystems, never
use device userdata or metadata snapshots.

```sh
m userdataimage cacheimage
```

### Userdata

Enable ext4 encryption and per-file verity before first boot:

```sh
simg2img "$PRODUCT/userdata.img" "$PRODUCT/userdata-fbe.raw.img"
tune2fs -O encrypt,verity "$PRODUCT/userdata-fbe.raw.img"
e2fsck -f -n "$PRODUCT/userdata-fbe.raw.img"
img2simg "$PRODUCT/userdata-fbe.raw.img" "$FLASH/userdata-wipe.img"
rm -- "$PRODUCT/userdata-fbe.raw.img"
```

### Cache

```sh
cp "$PRODUCT/cache.img" "$FLASH/cache-wipe.img"
```

### Metadata (OEM)

Create a journaled ext4 filesystem for the OEM partition using the compiled
SELinux contexts from this Android build.

```sh
mkdir "$PRODUCT/empty-metadata"
mkuserimg_mke2fs -s -T 0 -I 256 -L metadata \
  "$PRODUCT/empty-metadata" "$FLASH/metadata-wipe.img" ext4 /metadata 104857600 \
  "$PRODUCT/obj/ETC/file_contexts.bin_intermediates/file_contexts.bin"
rmdir "$PRODUCT/empty-metadata"
```

## 8. Prepare recovery (optional)

Recovery does not contain lk2nd. Sign it separately for `/recovery` using the
lk2nd checkout and signing dependencies from step 5:

```sh
python3 "$LK2ND/lk2nd/scripts/bootsignature.py" -s -t /recovery \
  -k "$LK2ND/lk2nd/certs/verity.pk8" -c "$LK2ND/lk2nd/certs/verity.x509.pem" \
  -i "$PRODUCT/recovery.img" -o "$FLASH/recovery.img"
printf %s SEANDROIDENFORCE >> "$FLASH/recovery.img"
test "$(stat -c %s "$FLASH/recovery.img")" -le 33554432 \
  && truncate -s 33554432 "$FLASH/recovery.img"
```

This uses upstream public test credentials. Confirm recovery boots on this
device before distributing it; signing alone does not make it boot-compatible.

## 9. Add flashing instructions and checksums

Copy the flashing guide:

```sh
cp "$DEVICE/docs/flashing.md" "$FLASH/FLASHING.md"
```

If you generated wipe images, append their expanded sizes and hashes for
readback verification:

```sh
(
  set -e
  printf '\n## Expanded wipe-image checksums\n\n'
  printf '| Image | Expanded bytes | SHA-256 |\n|---|---:|---|\n'
  for image in userdata cache metadata; do
    raw="$PRODUCT/$image-readback.raw.img"
    simg2img "$FLASH/$image-wipe.img" "$raw"
    bytes=$(stat -c %s "$raw")
    digest=$(sha256sum "$raw")
    printf '| `%s-wipe.img` | %s | `%s` |\n' "$image" \
      "$bytes" "${digest%% *}"
    rm -- "$raw"
  done
) >> "$FLASH/FLASHING.md"
```

Finally, checksum the prepared images and guide:

```sh
(cd "$FLASH" && sha256sum *.img FLASHING.md > SHA256SUMS)
```

The prepared files are in `flash-images/`. Follow the [flashing guide](flashing.md)
for installation or updates.
