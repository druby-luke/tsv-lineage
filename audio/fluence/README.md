# ThinkSmart Fluence audio

The ADSP listener serves two signed Lenovo modules from the read-only vendor
partition. It does not process audio samples. See [BUILDING.md](../../BUILDING.md#add-the-private-fluence-firmware)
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

## Check that Fluence is active

`getprop vendor.thinksmart.fluence.ready` confirms listener registration,
not active processing. Check the kernel log while recording:

- Recognition: `ThinkSmart Fluence enabled on COPP`
- Speakerphone: `ThinkSmart VoIP CVP ... reports Fluence enabled`

These messages confirm the DSP reported Fluence enabled. Verify speakerphone
with audio in both directions; readback alone does not measure speech
quality, simultaneous speech, or wake-word accuracy.

The experimental WebRTC fallback runs only for single-client mono
`VOICE_COMMUNICATION` with the built-in mic and a speaker reference when the
DSP call path is inactive. It does not change ordinary stereo recording,
noise suppression, or gain control, or expose an app-controlled
`AcousticEchoCanceler` effect.
