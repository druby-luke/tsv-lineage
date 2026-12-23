# ThinkSmart Fluence audio

The ADSP listener serves two signed Lenovo modules from the read-only vendor
partition. It does not process audio samples. See the [build guide](../../docs/building.md#add-the-private-fluence-firmware)
for the firmware inputs and extraction command.

TinyHAL selects DSP processing for compatible `VOICE_RECOGNITION` capture
on the built-in mic. Ordinary mic capture uses the raw path, as does
recognition capture if the listener is not ready or DSP setup fails.

Compatible built-in mono `VOICE_COMMUNICATION` capture in
`MODE_IN_COMMUNICATION` uses a separate DSP session that pairs the mic with
speaker playback while keeping Android's mix and volume. Unsupported streams
or failed session setup use the normal audio path. The
[VoIP patch header](../../patches/kernel/mainline/msm8953-mainline/0072-asoc-qcom-thinksmart-voip.patch)
documents the topology choice.

## Disable Fluence

Fluence is enabled by default. From a root shell, run
`setprop persist.vendor.thinksmart.fluence.enabled false` and reboot.
The listener stays stopped, so TinyHAL uses the normal mic and speaker
paths. The ALSA endpoints remain registered. To re-enable Fluence, set the
same property to `true` and reboot again.

## Check that Fluence is active

`getprop vendor.thinksmart.fluence.ready` confirms listener registration,
not active processing. Check the kernel log while recording:

- Recognition: `ThinkSmart Fluence enabled on COPP` confirms DSP readback.
- Speakerphone: `ThinkSmart VoIP Fluence status unreadable on stock RX topology`
  means duplex setup succeeded but the DSP rejected the status query. It does
  not mean Fluence is disabled. A positive readback, when available, logs
  `ThinkSmart VoIP CVP ... reports Fluence enabled`.

Verify speakerphone with audio in both directions and check for echo in
the captured uplink. Readback alone does not measure speech quality,
simultaneous speech, or wake-word accuracy.

The experimental WebRTC fallback runs only for single-client mono
`VOICE_COMMUNICATION` with the built-in mic and a speaker reference when the
DSP call path is inactive. It does not change ordinary stereo recording,
noise suppression, or gain control, or expose an app-controlled
`AcousticEchoCanceler` effect.
