# Third-party software

Agent Studio's original work uses [Apache-2.0](LICENSE). Dependencies retain their own licenses. The project does not grant rights to hosted services, models, voice data or provider content. Check each provider's terms for your use case.

## What the application wheel contains

The web build writes the installed versions and license texts to `static/third-party.txt`, served at `/third-party.txt`. Keep that file with the assets. The build includes React, React DOM and Scheduler (MIT), Lucide icons (ISC and accompanying attribution), generated Tailwind CSS and daisyUI styles (MIT) and IBM Plex web fonts (SIL OFL 1.1). Fonts are distributed unmodified. Update `web/notices.mjs` for any changes to the bundle.

## What the installer resolves separately

Python dependencies are installed separately by the package manager. The optional Pipecat 1.19.0 package carries the [BSD 2-Clause license](https://github.com/pipecat-ai/pipecat/blob/main/LICENSE). Preserve its copyright, conditions and disclaimer when redistributing it. The optional [LiveKit RTC 1.4.0 client](https://pypi.org/project/livekit/1.4.0/) uses Apache-2.0. Retain its license and applicable notices when distributing the native client. The [Wyoming 1.12.0 client](https://pypi.org/project/wyoming/1.12.0/) uses the MIT license. Retain its copyright and permission notice when redistributing it. FastAPI, PyYAML, HTTPX, Pydantic and MCP use permissive terms. Check the exact wheel license files for the full list, including bundled native libraries.

The optional Retell voice integration installs [aiortc 1.18.0](https://pypi.org/project/aiortc/1.18.0/) and [PyAV 19.1.0](https://pypi.org/project/av/19.1.0/) (BSD-3-Clause). Python 3.11 uses [PyAV 18.1.1](https://pypi.org/project/av/18.1.1/). These packages are separate from the Studio wheel. Review the bundled FFmpeg and SRTP libraries and their notices before redistributing binary installations.

The Studio wheel includes the [pinned package list](src/agent_studio/wyoming-requirements.txt) for optional local transcription. After approval, Studio downloads [Wyoming Faster Whisper 3.13.0](https://pypi.org/project/wyoming-faster-whisper/3.13.0/), [Faster Whisper 1.2.1](https://pypi.org/project/faster-whisper/1.2.1/) and their dependencies separately from [Systran’s base model](https://huggingface.co/Systran/faster-whisper-base/tree/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66). Both projects and the model list the MIT license. Check the separate licenses of the binary dependencies before redistributing a prepared installation.

Evidence storage uses [cryptography](https://pypi.org/project/cryptography/51.0.1/) (Apache-2.0 or BSD-3-Clause), [keyring](https://pypi.org/project/keyring/25.7.0/) (MIT) and [sqlcipher3](https://pypi.org/project/sqlcipher3/0.6.5/) (zlib-style Python binding). Preserve the [SQLCipher Community license and attribution](https://github.com/sqlcipher/sqlcipher/blob/master/LICENSE.md) and the applicable OpenSSL notices when redistributing native wheels or images.

The optional team extra resolves [webauthn 3.1.0](https://pypi.org/project/webauthn/3.1.0/) (BSD-3-Clause) and [Psycopg 3.3.10](https://pypi.org/project/psycopg/3.3.10/) with its [binary package](https://pypi.org/project/psycopg-binary/3.3.10/) (LGPL-3.0-only). The Studio wheel includes none of their code. Review the LGPL obligations and bundled library notices before redistributing a combined install.

The development environment also resolves packages with separate obligations, including num2words (LGPL) and certifi (MPL-2.0). They are not included in the application wheel. Before distributing an image, standalone binary, modified library or offline bundle, inventory every included artifact for each platform. Review applicable source availability, replacement, modification, attribution and redistribution obligations. Retain the license files and any required notices. Review third-party plugins separately. This inventory is scoped to this preview and is not legal clearance for future distribution formats.
