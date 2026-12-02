#!/bin/sh
# Generates the two small images the examples use (no media is stored in the repository). Needs ffmpeg.
set -e
cd "$(dirname "$0")/assets"
ffmpeg -v error -y -f lavfi -i "gradients=s=480x360:c0=0x2b4a5a:c1=0xd9b27c:x0=0:y0=0:x1=480:y1=360:seed=4" -frames:v 1 plate.png
ffmpeg -v error -y -f lavfi -i "gradients=s=640x320:c0=0x1d3b2a:c1=0xc8b27a:c2=0x6b8f71:nb_colors=3:x0=0:y0=0:x1=640:y1=320:seed=7" -frames:v 1 relief.png
