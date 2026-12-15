# Third-Party Notices and Provenance

## Bundled Python Dependencies

The packaged binaries bundle the following Python runtime packages from `uv.lock`:

| Package | Version | License | Source URL |
| :--- | :--- | :--- | :--- |
| `av` (PyAV) | 19.0.2 | BSD-3-Clause (native FFmpeg wheels below) | https://github.com/PyAV-Org/PyAV |
| `bottle` | 0.13.5 | MIT | https://bottlepy.org/ |
| `cffi` | 2.1.1 | MIT-0 | https://cffi.readthedocs.io/ |
| `click` | 8.5.1 | BSD-3-Clause | https://github.com/pallets/click |
| `clr_loader` | 0.3.1 | MIT | https://github.com/pythonnet/clr-loader |
| `colorama` | 0.4.6 | BSD-3-Clause | https://github.com/tartley/colorama |
| `ctranslate2` | 4.9.1 | MIT | https://github.com/OpenNMT/CTranslate2 |
| `faster-whisper` | 1.2.1 | MIT | https://github.com/SYSTRAN/faster-whisper |
| `filelock` | 4.3.2 | MIT | https://github.com/tox-dev/filelock |
| `flatbuffers` | 25.12.19 | Apache-2.0 | https://github.com/google/flatbuffers |
| `fsspec` | 2026.9.0 | BSD-3-Clause | https://github.com/fsspec/filesystem_spec |
| `hf-xet` | 1.8.0 | Apache-2.0 | https://github.com/huggingface/xet-core |
| `huggingface_hub` | 2.5.0 | Apache-2.0 | https://github.com/huggingface/huggingface_hub |
| `idna` | 3.20 | BSD-3-Clause | https://github.com/kjd/idna |
| `ImageHash` | 4.3.2 | BSD-2-Clause | https://github.com/JohannesBuchner/imagehash |
| `numpy` | 2.5.5 | BSD-3-Clause / 0BSD / MIT / Zlib | https://numpy.org/ |
| `onnxruntime` | 1.32.0 | MIT | https://github.com/microsoft/onnxruntime |
| `packaging` | 26.4 | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| `Pillow` | 13.0.0 | MIT-CMU | https://python-pillow.org/ |
| `pillow-heif` | 1.9.0 | BSD-3-Clause (native binary wheels: GPLv2) | https://github.com/bigcat88/pillow_heif |
| `protobuf` | 7.36.2 | BSD-3-Clause | https://github.com/protocolbuffers/protobuf |
| `proxy_tools` | 0.1.0 | MIT | https://github.com/r0x0r/proxy_tools |
| `pycparser` | 3.12 | BSD-3-Clause | https://github.com/eliben/pycparser |
| `pythonnet` | 3.2.1 | MIT | https://github.com/pythonnet/pythonnet |
| `PyWavelets` | 1.10.0 | MIT AND BSD-3-Clause | https://github.com/PyWavelets/pywt |
| `pywebview` | 6.2.1 | BSD-3-Clause | https://pywebview.flowrl.com/ |
| `PyYAML` | 6.0.4 | MIT | https://pyyaml.org/ |
| `scipy` | 1.18.1 | BSD-3-Clause | https://scipy.org/ |
| `tokenizers` | 0.23.3 | Apache-2.0 | https://github.com/huggingface/tokenizers |
| `tqdm` | 4.70.1 | MPL-2.0 AND MIT | https://github.com/tqdm/tqdm |
| `typing_extensions` | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions |

## Bundled Native Libraries in Binary Wheels

Inspecting the installed Windows wheels for `pillow-heif` (`1.9.0`) and `av` (`19.0.2`) showed the following native shared libraries:

| Native Library | Bundled By | Files | License |
| :--- | :--- | :--- | :--- |
| `libheif` | `pillow-heif` | `libheif.[dll\|so\|dylib]` | LGPLv3 |
| `libde265` | `pillow-heif` | `libde265.[dll\|so\|dylib]` | LGPLv3 |
| `x265` / `libx265` | `pillow-heif`, `av` | `libx265-*.dll` | GPLv2 |
| `libx264` | `av` | `libx264-165-*.dll` | GPLv2 |
| FFmpeg (`avcodec`, `avdevice`, `avfilter`, `avformat`, `avutil`, `swresample`, `swscale`) | `av` | `av*-*.dll`, `sw*-*.dll` | GPLv2 (due to x264/x265) / LGPL |
| `MinGW-w64` runtime (`libgcc`, `libstdc++`, `libwinpthread`) | `pillow-heif`, `av` | `libgcc_s_seh-1*.dll`, `libstdc++-6*.dll`, `libwinpthread-1*.dll` | GPL-3.0-with-GCC-exception, MIT, BSD |
| `libdav1d` | `av` | `libdav1d-*.dll` | BSD-2-Clause |
| `libopus`, `libvpx`, `libwebp`, `libwebpmux`, `libsharpyuv` | `av` | `libopus-0*.dll`, `libvpx-1*.dll`, `libwebp*.dll` | BSD-3-Clause |
| `SVT-AV1` (`libSvtAv1Enc`) | `av` | `libSvtAv1Enc-*.dll` | BSD-3-Clause-Clear |
| `libvmaf`, `libvpl`, `libiconv`, `zlib` | `av` | `libvmaf*.dll`, `libvpl*.dll`, `libiconv*.dll`, `zlib1*.dll` | BSD-2-Clause-Patent / MIT / LGPL / Zlib |

Note: Because `pillow-heif` binary wheels and `av` binary wheels bundle GPLv2 components (`x265`, `libx264`), binary redistribution is subject to GPLv2 terms unless rebuilt without GPL codecs (VaultPilot's own Python/JS source code remains MIT).

## Used when installed, not distributed

VaultPilot does not bundle external CLI tools. When authorized by the user in Setup, it locates or invokes upstream tools via OS package managers (`winget`, `Homebrew`, `apt`):

| Tool | Role | License |
| :--- | :--- | :--- |
| `Immich` | Optional photo server via Docker Compose | AGPL-3.0 / MIT |
| `Ollama` | Local vision model server | MIT |
| `FFmpeg` / `FFprobe` | Video probe and keyframe extraction | LGPL / GPL |
| `ExifTool` | Optional EXIF metadata reader/writer | Artistic / GPL |
| `rclone` | Optional remote cloud pull | MIT |
| `Tailscale` | Optional private HTTPS mesh | BSD-3-Clause (client) / Proprietary (service) |
| `Docker` | Container runtime for Immich | Apache-2.0 / Docker Desktop terms |

Each external tool remains governed by its respective upstream license.

## Related Documentation

- [Project Overview](README.md)
- [User Guide](docs/USER_GUIDE.md)
- [Installation Guide](docs/INSTALLATION.md)
- [Security Policy](SECURITY.md)
- [MIT License](LICENSE)
