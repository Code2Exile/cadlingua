# Third-party notices

## ezdxf example drawings

The files in `public_corpus/ezdxf_mit/` are example drawings from the
[ezdxf](https://github.com/mozman/ezdxf) project, redistributed under its MIT License.
Upstream paths are listed in `public_corpus/SOURCES.md`.

```
MIT License

Copyright (c) 2020 Manfred Moitzi

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Runtime dependencies

Installed from PyPI via `requirements.txt`, each under its own license: ezdxf (MIT),
deepl (MIT), FastAPI (MIT), Uvicorn (BSD-3-Clause), python-multipart (Apache-2.0),
httpx (BSD-3-Clause), langdetect (package metadata says both MIT and Apache-2.0).

Pulled in by `uvicorn[standard]` and FastAPI: httptools (MIT), websockets (BSD-3-Clause),
watchfiles (MIT), python-dotenv (BSD-3-Clause), PyYAML (MIT), uvloop (MIT or Apache-2.0, not on
Windows), colorama (BSD-3-Clause, Windows only), Starlette (BSD-3-Clause), Pydantic (MIT), AnyIO (MIT).

Optional, only for the LLM second-opinion reviewer: anthropic (MIT), not in `requirements.txt`.

Translation is performed by the [DeepL API](https://www.deepl.com/pro-api) under your own
DeepL account and its terms.
