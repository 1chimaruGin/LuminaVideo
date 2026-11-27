#!/usr/bin/env bash
# Fetch Paraformer-zh, the punctuation model it needs and Silero VAD, as ONNX for sherpa-onnx
# (`vendors.local.Paraformer`), and Spleeter for a dub's background (`vendors.local.Spleeter`):
# about 360 MB, checked against the sums below.
#
# Usage: scripts/fetch_paraformer.sh [models dir, default var/models]
# Then:  PARAFORMER_MODEL_DIR=<dir>/paraformer-zh  PUNCTUATION_MODEL_DIR=<dir>/punct-zh
#        SILERO_VAD_MODEL=<dir>/silero-vad/silero_vad.onnx
#        SPLEETER_MODEL_DIR=<dir>/spleeter-2stems
#
# The 2023-09-14 Paraformer, not a newer one: it is the build that times each character, and
# a transcript without times cannot be subtitles. Only its int8 file is fetched, from Hugging
# Face, rather than the release archive that also carries the 800 MB float model.
set -euo pipefail

dir=${1:-var/models}
para="$dir/paraformer-zh"
punct="$dir/punct-zh"
vad="$dir/silero-vad"
mkdir -p "$para" "$punct" "$vad"

hf=https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-2023-09-14/resolve/main
curl -fSL --retry 3 -o "$para/model.int8.onnx" "$hf/model.int8.onnx"
curl -fSL --retry 3 -o "$para/tokens.txt" "$hf/tokens.txt"

release=https://github.com/k2-fsa/sherpa-onnx/releases/download/punctuation-models
name=sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12-int8
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fSL --retry 3 "$release/$name.tar.bz2" | tar xj -C "$tmp"
mv "$tmp/$name/model.int8.onnx" "$punct/model.int8.onnx"

curl -fSL --retry 3 -o "$vad/silero_vad.onnx" \
  https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx

# Spleeter, 2 stems, int8 (`vendors.local.Spleeter`): a dubbed upload's voices taken out of its
# sound, so the dub keeps the music and effects under it. About 40 MB.
spleeter="$dir/spleeter-2stems"
mkdir -p "$spleeter"
name=sherpa-onnx-spleeter-2stems-int8
curl -fSL --retry 3 \
  "https://github.com/k2-fsa/sherpa-onnx/releases/download/source-separation-models/$name.tar.bz2" \
  | tar xj -C "$tmp"
mv "$tmp/$name/vocals.int8.onnx" "$tmp/$name/accompaniment.int8.onnx" "$spleeter/"

sha256sum -c - <<EOF
f36a0433bcf096bd6d6f11b80a3ac8bed110bdca632fe0d731df8d1a84475945  $para/model.int8.onnx
59aba8873a2ed1e122c25fee421e25f283b63290efbde85c1f01a853d83cb6e6  $para/tokens.txt
65a3fb9f5ad7bfb96bf69e0dc4481df97f6ee60513c1d94ce981ba6effd524b1  $punct/model.int8.onnx
9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6  $vad/silero_vad.onnx
6e9721864c0c1a6d86eaae92de71637b2daeb3df769c9c536053b46be8dd10aa  $spleeter/vocals.int8.onnx
53a96a0d1520b45b8f3cc53262e3725defb686fc3a17490932f050721f4583f1  $spleeter/accompaniment.int8.onnx
EOF
