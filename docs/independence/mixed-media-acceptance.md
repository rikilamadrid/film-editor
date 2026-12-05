# Mixed camera media acceptance

The intake smoke check uses existing generators and a nine-second edit at 30 fps. It exercises independently
ordered landscape (960×540) and portrait (540×960) editions. Each has three camera sources, two stills, a
crossfade with a nonzero source trim, a keyframed still and an animated editable title. Location audio comes
from the camera files. All media and native project artifacts stay in scratch.

| Material | Licence and source |
|---|---|
| 3840×2160 VP9/Vorbis camera pan | Farai Gandiya, [Victoria Falls](https://commons.wikimedia.org/wiki/File:Victoria-falls.webm), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The wide still was extracted and resized. |
| 608×1080 VP9/Opus portrait camera clip | Eden, Janine and Jim, [Bronx River Waterfall](https://commons.wikimedia.org/wiki/File:Bronx_River_Waterfall.webm), [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/). The portrait still was extracted. A separate H.264/AAC copy retains source timing and omits alternating frames after two seconds. |
| 640×360 VP9/Opus camera clip at 30000/1001 | Kbmotswagole, [Mma Legage Waterfall](https://commons.wikimedia.org/wiki/File:Mma_Legage_Waterfall_video.webm), [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). |

Originals match the Commons file checksums. The VFR derivative has measured packet intervals of approximately 33
and 67 ms. The VFR pattern is controlled test data derived from camera footage. Original and derived files have
separate hashes.

## Verified on the prototype paths

- Both edit lists validate against `splice87.production/1` in the #73 remediation.
- Both FableCut projects imported into isolated local servers. A title edit through the native API survived a
  server restart and reopened at revision 2 with all six clips. This checks persisted project fields.
- Both MLT files parse to 270 frames. Each base track has the expected six native placements, including the split
  at the crossfade. Timeline frame, source frame, and frame count all match. One regression fix allows the
  original generator to build a simple camera edit without a title or music bed.

## Acceptance still required in the installed production workflow

Render and check frame count, source-trim and cue placement, dimensions, colour tags, loudness and audio
channels. Verify native playback and an editable round trip with media online. Kdenlive GUI reopening has its own
test. Extend the same source mix to a 3–5-minute fixture with location audio, distinct music and SFX stems, an
alpha overlay with retained source, a gain envelope, and a known sync event. Repeat after a one-title revision,
a failed export and interrupted-build recovery. Relink after moving the project and verify content hashes.
Capture resource use and outcomes with the shared build receipt, and keep each earlier native project version.
