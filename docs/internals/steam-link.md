# Steam Link

**TL;DR.** PC VR streams to the headset through SteamVR's own Steam Link client, `vrlink`, as on the Frame. The
headset's Venus decoder decodes the PC's HEVC stream, and a compatibility library preloaded into `vrlink` makes the
PC see PICO 4 controllers. Picture, sound, tracking and controllers work, verified worn.

PC VR streams through SteamVR's Steam Link client, `vrlink` (`/opt/steamvr/tools/vrlink`), as on the
Frame: the PC's SteamVR renders and encodes HEVC (NVENC); `vrlink` decodes it on the headset's video
decoder and shows it through the local SteamVR. The PC's `driver_vrlink` knows the client as "PICO 4".

## How it works

- **Finding the codec.** `vrlink` asks `vrdevice_path video_decode`; the image's
  [`vrdevice_path`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-base/vrdevice_path) answers with the node of
  `aa00000.video-codec` whose card is `Qualcomm Venus video decoder` (or `encoder`). It opens only those
  nodes: the Frame's `v4l2-ctl --list-devices` opens every video node, which stops head tracking.
  `steam-video-codec-setup.service` links `/dev/video-dec0` and `/dev/video-enc0`.
- **The decoder** is mainline's Venus (`qcom-venus-decoder`). `vrlink` picks `QC10C` for `P010` (the PC
  sends Main10), `QC08C` otherwise, builds a `DRM_FORMAT_MOD_QCOM_COMPRESSED` image from the reported
  pitch and its own second-plane offset, and queues its dma-buf with the reported size, so both must be
  as iris reports them: the kernel commit “media: venus: compressed capture formats as iris reports them”. Otherwise videobuf2 refuses the dma-buf (`EFAULT`) and nothing
  is decoded.
- **The stream's start.** `vrlink` restarts the decoder after 800 ms without progress, also on the PC's
  first frame, so the stream resumes mid group of pictures. The firmware starts only on a stream's
  headers and otherwise holds every buffer; the kernel commit “media: venus: a decoder without pictures skips what comes before the headers” returns data before the headers to the client
  while no capture queue streams.
- **Buffers.** `vrlink` asks for 16 capture buffers; Venus would raise that to the firmware's 18. The
  kernel commit “media: venus: a decoder client's 16 capture buffers stand” keeps a client's 16.
- **Controllers.** The PC sees PICO 4 controllers, as from Valve's own Steam Link client on PICO OS.
  `vrlink` is the Frame's client: it packs input only for `Prop_ControllerType_String` `frame_controller`,
  reads inputs by the Frame's paths and haptics through legacy actions
  ([pico4-vrlink-bindings.json](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4-vrlink-bindings.json)).
  [`libpico4-vrlink-compat.so`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-vrlink/pico4-vrlink-compat.c),
  preloaded into `vrlink`'s process only, changes what it reads:
  - its input packing gets `frame_controller`, its static properties Valve's PICO 4 ones (type
    `pico_controller`, model `PICO 4 (Left Controller)`, Valve's render model and input profile), so the PC
    sets up its PICO 4 controller with Valve's bindings;
  - each Frame path that fills an input slot of the PC's `pico_controller` reads our input with that slot's
    meaning (A/X, B/Y, the left menu button as system, the joystick, trigger and grip);
  - the pose: `vrlink` sends each device's driver pose (SteamVR's internal `IVRClientInternal`) with its
    driver-from-head transform, for our controllers the aim pose. The layer composes PICO OS's aim-to-grip
    and Valve's PICO 4 offset onto that transform, so the PC gets the grip pose times Valve's offset, as
    Valve's client sends it (PICO OS's OpenXR grip pose is that same aim-to-grip).

  SteamVR on the headset keeps `pico_controller` and its bindings.
- **The codec's address fault.** About 2.5 s after the last client closes the codec, and at boot, the
  IOMMU logs `Unhandled context fault` at address 0 for stream `0x2100` as the codec powers down.
  Decoding after it works (a 22-minute stream, repeated decoder starts), so it is harmless; what the
  codec reads there is unknown.
- **Timing.** The PC's SteamVR writes each frame's times to `vrlink_aftm_*.csv` in Steam's logs.

## Verified results

| Check | Result |
| --- | --- |
| `vrlink`'s path without the PC (Venus decodes into images built as `vrlink` builds them, a compute shader samples them through a YCbCr sampler) | 8-bit and Main10 at 1280×5120: image and reported size match (9,891,840 and 13,885,440 bytes), the picture is identical to FFmpeg's decode; 8-bit 1536×6144: sizes match (14,229,504 bytes) |
| Frames before the first key frame (4, 12 and 40, Main10 at 1280×5120) | first picture 160, 261 and 438 ms after the decoder's start, no errors; without the kernel commit “media: venus: a decoder without pictures skips what comes before the headers” none within 5 s |
| Steam Link from a PC (POOLS on an NVIDIA GPU, 1280×5120 Main10 over Wi-Fi), worn | picture, audio, head tracking and controllers work; about 22 minutes at 90 frames/s in one run |
| Steam Link controllers, worn | the PC shows PICO 4 controllers and every control registers in SteamVR's Test Controller; the PC's models sit on the real controllers within about 6° and 2 cm, where Valve's offset puts them; the PC's pointer starts 1.7 cm to the side, at the tip of Valve's PICO 4 model |
| The picture's start | about 12 s after `vrlink`'s start, with a decoder reset at the first video |
| Frame times, POOLS | game frame start to illumination 73 ms median (67–78 ms, 5th–95th percentile): encode 11–22 ms, network 4 ms, decode 6 ms, decode end to illumination 30 ms. At 22 ms encode the stream runs at about 67 frames/s, at 11 ms at 90 |
