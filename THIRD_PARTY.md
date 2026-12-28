# Software and models of others

Written by `scripts/list_third_party.py`. Each stays under its own licence; the project's own
code is under the AGPL-3.0 (`LICENSE`, [ADR 0036](docs/adr/0036-licence.md)).

## Models

| Model | Licence | Source and authors |
| --- | --- | --- |
| XLM-RoBERTa large, trained on KazNERD (Kazakh and Russian names); exported to ONNX and quantized to int8 here | CC-BY-4.0 | [yeshpanovrustem/xlm-roberta-large-kaznerd](https://huggingface.co/yeshpanovrustem/xlm-roberta-large-kaznerd). Yeshpanov, Khassanov, Varol: KazNERD: Kazakh Named Entity Recognition Dataset, LREC 2022 |
| `tessdata_best` for English, Russian and Kazakh (OCR) | Apache-2.0 | [tesseract-ocr/tessdata_best](https://github.com/tesseract-ocr/tessdata_best) |

The spaCy pipelines `en_core_web_md` and `ru_core_news_md` are among the Python packages.
The models are not in this repository. Tesseract itself is installed separately.

## Python packages of the engine

| Name | Version | Licence | Authors |
| --- | --- | --- | --- |
| annotated-doc | 0.0.7 | MIT | Sebastián Ramírez |
| annotated-types | 0.8.0 | MIT | Adrian Garcia Badaracco, Samuel Colvin, Zac Hatfield-Dodds |
| anyio | 4.16.0 | MIT | Alex Grönholm |
| blis | 1.3.4 | BSD License | Matthew Honnibal |
| catalogue | 2.0.10 | MIT License | Explosion |
| certifi | 2026.11.20 | Mozilla Public License 2.0 (MPL 2.0) | Kenneth Reitz |
| cffi | 2.1.1 | MIT-0 | Armin Rigo, Maciej Fijalkowski |
| charset-normalizer | 3.5.3 | MIT | Ahmed R. TAHRI |
| click | 8.5.1 | BSD-3-Clause |  |
| cloudpathlib | 0.26.0 | MIT License | DrivenData |
| confection | 1.3.4 | MIT License | Explosion |
| cryptography | 46.0.7 | Apache-2.0 OR BSD-3-Clause | The Python Cryptographic Authority and individual contributors |
| cymem | 2.0.16 | MIT License | Matthew Honnibal |
| DAWG2-Python | 0.9.0 | MIT License | Mikhail Korobov |
| defusedxml | 0.7.1 | Python Software Foundation License | Christian Heimes |
| en_core_web_md | 3.8.0 | MIT | Explosion |
| et_xmlfile | 2.0.0 | MIT License | See AUTHORS.txt |
| fastapi | 0.168.4 | MIT | Sebastián Ramírez |
| filelock | 4.7.0 | MIT |  |
| flatbuffers | 26.12.11 | Apache 2.0 | Derek Bailey |
| fsspec | 2026.9.0 | BSD-3-Clause |  |
| h11 | 0.16.0 | MIT License | Nathaniel J. Smith |
| hf-xet | 1.8.2 | Apache-2.0 |  |
| httpcore | 1.0.9 | BSD-3-Clause | Tom Christie |
| httpcore2 | 2.18.1 | BSD-3-Clause | Tom Christie |
| httpx | 0.29.0 | BSD-3-Clause | Tom Christie |
| httpx2 | 2.18.1 | BSD-3-Clause | Tom Christie |
| huggingface_hub | 1.33.0 | Apache Software License | Hugging Face, Inc. |
| idna | 3.22 | BSD-3-Clause | Kim Davies |
| jaraco.classes | 3.4.0 | MIT License | Jason R. Coombs |
| jaraco.context | 6.1.2 | MIT | Jason R. Coombs |
| jaraco.functools | 4.6.0 | MIT | Jason R. Coombs |
| Jinja2 | 3.1.6 | BSD License |  |
| keyring | 25.7.0 | MIT | Kang Zhang |
| lxml | 6.2.1 | BSD-3-Clause | lxml dev team |
| markdown-it-py | 4.4.0 | MIT License | Chris Sewell |
| MarkupSafe | 3.0.4 | BSD-3-Clause |  |
| mdurl | 0.1.2 | MIT License | Taneli Hukkinen |
| more-itertools | 11.2.1 | MIT | Erik Rose |
| murmurhash | 1.0.16 | MIT License | Explosion |
| numpy | 2.4.6 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | Travis E. Oliphant et al. |
| onnxruntime | 1.32.0 | MIT License | Microsoft Corporation |
| openpyxl | 3.1.5 | MIT License | See AUTHORS |
| opentelemetry-api | 1.46.2 | Apache-2.0 | OpenTelemetry Authors |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | Donald Stufft |
| phonenumbers | 9.0.46 | Apache-2.0 | David Drysdale |
| preshed | 3.0.13 | MIT License | Explosion |
| presidio_analyzer | 2.2.366 | MIT | Presidio |
| protobuf | 7.37.1 | BSD-3-Clause |  |
| pycparser | 3.12 | BSD-3-Clause | Eli Bendersky |
| pydantic | 2.14.4 | MIT | Samuel Colvin, Eric Jolibois, Hasan Ramezani, Adrian Garcia Badaracco, and others |
| pydantic_core | 2.50.5 | MIT | Samuel Colvin, Adrian Garcia Badaracco, David Montague, David Hewitt, and others |
| Pygments | 2.21.0 | BSD-2-Clause | Georg Brandl |
| pymorphy3 | 2.0.6 | MIT License | Danylo Halaiko |
| pymorphy3-dicts-ru | 2.4.417150.4580142 | MIT License | Danylo Halaiko |
| pymupdf | 1.28.2 | Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License | Artifex |
| python-docx | 1.2.0 | MIT License | Steve Canny |
| PyYAML | 6.0.5 | MIT License | Kirill Simonov |
| regex | 2026.12.19 | Apache-2.0 AND CNRI-Python | Matthew Barnett |
| requests | 2.34.2 | Apache Software License | Kenneth Reitz |
| requests-file | 3.0.1 | Apache Software License | David Shea |
| rich | 15.0.0 | MIT License | Will McGugan |
| ru_core_news_md | 3.8.0 | MIT | Explosion |
| setuptools | 84.2.1 | MIT | Python Packaging Authority |
| shellingham | 1.5.4 | ISC License (ISCL) | Tzu-ping Chung |
| smart_open | 10.0.5 | MIT | Radim Rehurek |
| spacy | 3.8.21 | MIT License | Explosion |
| spacy-legacy | 3.0.12 | MIT License | Explosion |
| spacy-loggers | 1.0.5 | MIT | Explosion |
| srsly | 2.5.6 | MIT License | Explosion |
| starlette | 1.11.2 | BSD-3-Clause | Tom Christie |
| thinc | 10.0.0 | MIT License | Explosion |
| tldextract | 5.4.0 | BSD-3-Clause | John Kurkowski |
| tokenizers | 0.23.3 | Apache Software License | Nicolas Patry, Anthony Moi |
| tqdm | 4.70.2 | MPL-2.0 AND MIT |  |
| truststore | 0.10.5 | MIT | Seth Michael Larson, David Glick |
| typer | 0.29.5 | MIT | Sebastián Ramírez |
| typing-inspection | 0.4.5 | MIT | Victorien Plot |
| typing_extensions | 4.16.0 | PSF-2.0 | Guido van Rossum, Jukka Lehtosalo, Łukasz Langa, Michael Lee |
| urllib3 | 2.8.1 | MIT | Andrey Petrov |
| uvicorn | 0.58.0 | BSD-3-Clause | Tom Christie |
| wasabi | 1.1.3 | MIT | Explosion |
| weasel | 1.1.0 | MIT License | Explosion |
| wrapt | 2.5.2 | BSD-2-Clause | Graham Dumpleton |
| zxing-cpp | 3.2.2 | Apache-2.0 | zxing-cpp community |

## npm packages of the window

| Name | Version | Licence | Authors |
| --- | --- | --- | --- |
| @babel/code-frame | 7.29.20 | MIT | The Babel Team |
| @babel/generator | 7.29.21 | MIT | The Babel Team |
| @babel/helper-globals | 7.29.17 | MIT | The Babel Team |
| @babel/helper-module-imports | 7.29.17 | MIT | The Babel Team |
| @babel/helper-string-parser | 7.29.20 | MIT | The Babel Team |
| @babel/helper-validator-identifier | 7.29.20 | MIT | The Babel Team |
| @babel/parser | 7.29.21 | MIT | The Babel Team |
| @babel/runtime | 7.29.20 | MIT | The Babel Team |
| @babel/template | 7.29.17 | MIT | The Babel Team |
| @babel/traverse | 7.29.20 | MIT | The Babel Team |
| @babel/types | 7.29.20 | MIT | The Babel Team |
| @emotion/babel-plugin | 11.13.5 | MIT | Kye Hohenberger |
| @emotion/cache | 11.14.0 | MIT |  |
| @emotion/hash | 0.9.2 | MIT |  |
| @emotion/is-prop-valid | 1.4.0 | MIT |  |
| @emotion/memoize | 0.9.0 | MIT |  |
| @emotion/react | 11.14.0 | MIT | Emotion Contributors |
| @emotion/serialize | 1.3.3 | MIT |  |
| @emotion/sheet | 1.4.0 | MIT |  |
| @emotion/styled | 11.14.1 | MIT |  |
| @emotion/unitless | 0.10.0 | MIT |  |
| @emotion/use-insertion-effect-with-fallbacks | 1.2.0 | MIT |  |
| @emotion/utils | 1.4.2 | MIT |  |
| @emotion/weak-memoize | 0.4.0 | MIT |  |
| @floating-ui/core | 1.8.1 | MIT | atomiks |
| @floating-ui/dom | 1.8.1 | MIT | atomiks |
| @floating-ui/react-dom | 2.1.10 | MIT | atomiks |
| @floating-ui/utils | 0.2.13 | MIT | atomiks |
| @jridgewell/gen-mapping | 0.3.13 | MIT | Justin Ridgewell |
| @jridgewell/resolve-uri | 3.1.3 | MIT | Justin Ridgewell |
| @jridgewell/sourcemap-codec | 1.6.0 | MIT | Justin Ridgewell |
| @jridgewell/trace-mapping | 0.3.31 | MIT | Justin Ridgewell |
| @mui/base | 5.0.0-beta.40-1 | MIT | MUI Team |
| @mui/core-downloads-tracker | 5.18.0 | MIT | MUI Team |
| @mui/joy | 5.0.0-beta.52 | MIT | MUI Team |
| @mui/private-theming | 5.17.1 | MIT | MUI Team |
| @mui/styled-engine | 5.18.0 | MIT | MUI Team |
| @mui/system | 5.18.0 | MIT | MUI Team |
| @mui/types | 7.2.24 | MIT | MUI Team |
| @mui/utils | 5.17.1 | MIT | MUI Team |
| @popperjs/core | 2.11.8 | MIT | Federico Zivolo |
| @tanstack/query-core | 5.108.9 | MIT | tannerlinsley |
| @tanstack/react-query | 5.108.9 | MIT | tannerlinsley |
| @tauri-apps/api | 2.13.0 | Apache-2.0 OR MIT |  |
| @tauri-apps/plugin-dialog | 2.9.0 | MIT OR Apache-2.0 |  |
| @types/parse-json | 4.0.2 | MIT |  |
| @types/prop-types | 15.7.15 | MIT |  |
| @types/react | 19.3.4 | MIT |  |
| babel-plugin-macros | 3.1.0 | MIT | Kent C. Dodds |
| callsites | 3.1.0 | MIT | Sindre Sorhus |
| clsx | 2.1.1 | MIT | Luke Edwards |
| convert-source-map | 1.9.0 | MIT | Thorsten Lorenz |
| cosmiconfig | 7.1.0 | MIT | David Clark |
| csstype | 3.2.4 | MIT | Fredrik Nicol |
| debug | 4.4.3 | MIT | Josh Junon |
| error-ex | 1.3.4 | MIT |  |
| es-errors | 1.3.0 | MIT | Jordan Harband |
| escape-string-regexp | 4.0.0 | MIT | Sindre Sorhus |
| find-root | 1.1.0 | MIT | jsdnxx |
| function-bind | 1.1.2 | MIT | Raynos |
| hasown | 2.0.4 | MIT | Jordan Harband |
| hoist-non-react-statics | 3.3.2 | BSD-3-Clause | Michael Ridgway |
| import-fresh | 3.3.1 | MIT | Sindre Sorhus |
| is-arrayish | 0.2.1 | MIT | Qix |
| is-core-module | 2.19.0 | MIT | Jordan Harband |
| js-tokens | 4.0.0 | MIT | Simon Lydell |
| jsesc | 3.1.0 | MIT | Mathias Bynens |
| json-parse-even-better-errors | 2.3.1 | MIT | Kat Marchán |
| lines-and-columns | 1.2.4 | MIT | Brian Donovan |
| loose-envify | 1.4.0 | MIT | Andres Suarez |
| ms | 2.1.3 | MIT |  |
| object-assign | 4.1.1 | MIT | Sindre Sorhus |
| parent-module | 1.0.1 | MIT | Sindre Sorhus |
| parse-json | 5.2.0 | MIT | Sindre Sorhus |
| path-parse | 1.0.7 | MIT | Javier Blanco < |
| path-type | 4.0.0 | MIT | Sindre Sorhus |
| picocolors | 1.1.1 | ISC | Alexey Raspopov |
| prop-types | 15.8.1 | MIT |  |
| react | 19.3.1 | MIT |  |
| react-dom | 19.3.1 | MIT |  |
| react-is | 16.13.1 | MIT |  |
| react-is | 19.3.1 | MIT |  |
| resolve | 1.22.14 | MIT | James Halliday |
| resolve-from | 4.0.0 | MIT | Sindre Sorhus |
| scheduler | 0.28.0 | MIT |  |
| source-map | 0.5.7 | BSD-3-Clause | Nick Fitzgerald |
| stylis | 4.2.0 | MIT | Sultan Tarimo |
| supports-preserve-symlinks-flag | 1.0.0 | MIT | Jordan Harband |
| yaml | 1.10.3 | ISC | Eemeli Aro |

## Rust crates of the macOS application

| Name | Version | Licence | Authors |
| --- | --- | --- | --- |
| adler2 | 2.0.1 | 0BSD OR MIT OR Apache-2.0 | Jonas Schievink, oyvindln |
| aho-corasick | 1.1.5 | Unlicense OR MIT | Andrew Gallant |
| alloc-no-stdlib | 3.0.0 | BSD-3-Clause | Daniel Reiter Horn |
| alloc-stdlib | 0.3.0 | BSD-3-Clause | Daniel Reiter Horn |
| anyhow | 1.0.105 | MIT OR Apache-2.0 | David Tolnay |
| autocfg | 1.5.2 | Apache-2.0 OR MIT | Josh Stone |
| base64 | 0.21.7 | MIT OR Apache-2.0 | Alice Maz, Marshall Pierce |
| base64 | 0.23.1 | MIT OR Apache-2.0 | Marshall Pierce |
| bit-set | 0.11.1 | Apache-2.0 OR MIT | Alexis Beingessner |
| bit-vec | 0.10.2 | Apache-2.0 OR MIT | Alexis Beingessner |
| bitflags | 2.13.2 | MIT OR Apache-2.0 | The Rust Project Developers |
| block-buffer | 0.12.3 | MIT OR Apache-2.0 | RustCrypto Developers |
| block2 | 0.6.2 | MIT | Mads Marquart |
| brotli | 9.1.6 | BSD-3-Clause AND MIT | Daniel Reiter Horn, The Brotli Authors |
| brotli-decompressor | 6.4.2 | BSD-3-Clause/MIT | Daniel Reiter Horn, The Brotli Authors |
| byteorder | 1.5.1 | Unlicense OR MIT | Andrew Gallant |
| bytes | 1.12.2 | MIT | Carl Lerche, Sean McArthur |
| camino | 1.2.6 | MIT OR Apache-2.0 | Without Boats, Ashley Williams, Steve Klabnik, Rain |
| cargo-platform | 0.3.3 | MIT OR Apache-2.0 |  |
| cargo_metadata | 0.23.1 | MIT | Oliver Schneider |
| cargo_toml | 1.0.1 | Apache-2.0 OR MIT | Kornel |
| cc | 1.15.0 | MIT OR Apache-2.0 |  |
| cfb | 0.14.0 | MIT | Matthew D. Steele |
| cfg-if | 1.0.5 | MIT OR Apache-2.0 | Alex Crichton |
| const-oid | 0.10.3 | Apache-2.0 OR MIT | RustCrypto Developers |
| cookie | 0.18.4 | MIT OR Apache-2.0 | Sergio Benitez, Alex Crichton |
| core-foundation | 0.10.1 | MIT OR Apache-2.0 | The Servo Project Developers |
| core-foundation-sys | 0.8.7 | MIT OR Apache-2.0 | The Servo Project Developers |
| core-graphics | 0.25.0 | MIT OR Apache-2.0 | The Servo Project Developers |
| core-graphics-types | 0.2.0 | MIT OR Apache-2.0 | The Servo Project Developers |
| cpufeatures | 0.3.2 | MIT OR Apache-2.0 | RustCrypto Developers |
| crc32fast | 1.5.6 | MIT OR Apache-2.0 | Sam Rijs, Alex Crichton |
| crossbeam-channel | 0.5.17 | MIT OR Apache-2.0 |  |
| crossbeam-utils | 0.8.23 | MIT OR Apache-2.0 |  |
| crypto-common | 0.2.2 | MIT OR Apache-2.0 | RustCrypto Developers |
| cssparser | 0.38.0 | MPL-2.0 | Simon Sapin |
| cssparser-macros | 0.7.1 | MPL-2.0 | Simon Sapin |
| ctor | 1.0.15 | Apache-2.0 OR MIT | Matt Mastracci |
| darling | 0.24.1 | MIT | Ted Driggs |
| darling_core | 0.24.1 | MIT | Ted Driggs |
| darling_macro | 0.24.1 | MIT | Ted Driggs |
| deranged | 0.5.9 | MIT OR Apache-2.0 | Jacob Pratt |
| derive_more | 2.1.1 | MIT | Jelte Fennema |
| derive_more-impl | 2.1.1 | MIT | Jelte Fennema |
| digest | 0.11.3 | MIT OR Apache-2.0 | RustCrypto Developers |
| dirs | 7.0.0 | MIT OR Apache-2.0 | Simon Ochsenreither |
| dirs-sys | 0.5.0 | MIT OR Apache-2.0 | Simon Ochsenreither |
| dispatch2 | 0.3.1 | Zlib OR Apache-2.0 OR MIT | Mads Marquart, Mary |
| displaydoc | 0.2.7 | MIT OR Apache-2.0 | Jane Lusby |
| dom_query | 0.30.1 | MIT | niklak, importcjj |
| dpi | 0.1.2 | Apache-2.0 AND MIT |  |
| dtoa | 1.0.11 | MIT OR Apache-2.0 | David Tolnay |
| dtoa-short | 0.3.5 | MPL-2.0 | Xidorn Quan |
| dunce | 1.0.5 | CC0-1.0 OR MIT-0 OR Apache-2.0 | Kornel |
| dyn-clone | 1.0.20 | MIT OR Apache-2.0 | David Tolnay |
| embed-resource | 3.0.12 | MIT | наб, Cat Plus Plus, Liigo, azyobuzin, and others |
| embed_plist | 1.2.2 | MIT OR Apache-2.0 | Nikolai Vazquez |
| equivalent | 1.0.3 | Apache-2.0 OR MIT |  |
| erased-serde | 0.4.12 | MIT OR Apache-2.0 | David Tolnay |
| fastrand | 2.5.0 | Apache-2.0 OR MIT | Stjepan Glavina |
| fdeflate | 0.3.7 | MIT OR Apache-2.0 | The image-rs Developers |
| find-msvc-tools | 0.1.18 | MIT OR Apache-2.0 |  |
| flate2 | 1.1.11 | MIT OR Apache-2.0 | Alex Crichton, Josh Triplett |
| fnv | 1.0.7 | Apache-2.0 / MIT | Alex Crichton |
| foldhash | 0.2.0 | Zlib | Orson Peters |
| foreign-types | 0.5.0 | MIT/Apache-2.0 | Steven Fackler |
| foreign-types-macros | 0.2.4 | MIT/Apache-2.0 | Steven Fackler |
| foreign-types-shared | 0.3.1 | MIT/Apache-2.0 | Steven Fackler |
| form_urlencoded | 1.2.3 | MIT OR Apache-2.0 | The rust-url developers |
| getrandom | 0.3.4 | MIT OR Apache-2.0 | The Rand Project Developers |
| getrandom | 0.4.4 | MIT OR Apache-2.0 | The Rand Project Developers |
| glob | 0.3.4 | MIT OR Apache-2.0 | The Rust Project Developers |
| hashbrown | 0.12.3 | MIT OR Apache-2.0 | Amanieu d'Antras |
| hashbrown | 0.17.2 | MIT OR Apache-2.0 |  |
| heck | 0.5.0 | MIT OR Apache-2.0 |  |
| html5ever | 0.40.1 | MIT OR Apache-2.0 | The html5ever Project Developers |
| http | 1.6.0 | MIT OR Apache-2.0 | Alex Crichton, Carl Lerche, Sean McArthur |
| hybrid-array | 0.4.16 | MIT OR Apache-2.0 | RustCrypto Developers |
| ico | 0.6.0 | MIT | Matthew D. Steele |
| icu_collections | 2.4.0 | Unicode-3.0 | The ICU4X Project Developers |
| icu_locale_core | 2.4.0 | Unicode-3.0 | The ICU4X Project Developers |
| icu_normalizer | 2.4.0 | Unicode-3.0 | The ICU4X Project Developers |
| icu_normalizer_data | 2.4.0 | Unicode-3.0 | The ICU4X Project Developers |
| icu_properties | 2.4.0 | Unicode-3.0 | The ICU4X Project Developers |
| icu_properties_data | 2.4.0 | Unicode-3.0 | The ICU4X Project Developers |
| icu_provider | 2.4.0 | Unicode-3.0 | The ICU4X Project Developers |
| ident_case | 1.0.1 | MIT/Apache-2.0 | Ted Driggs |
| idna | 1.1.0 | MIT OR Apache-2.0 | The rust-url developers |
| idna_adapter | 1.2.2 | Apache-2.0 OR MIT | The rust-url developers |
| indexmap | 1.9.3 | Apache-2.0 OR MIT |  |
| indexmap | 2.15.0 | Apache-2.0 OR MIT |  |
| infer | 0.22.0 | MIT | Bojan |
| itoa | 1.0.19 | MIT OR Apache-2.0 | David Tolnay |
| json-patch | 5.0.0 | MIT/Apache-2.0 | Ivan Dubrov |
| jsonptr | 0.8.2 | MIT OR Apache-2.0 | chance dinkins, André Sá de Mello, Oliver Wangler |
| keyboard-types | 0.8.3 | MIT OR Apache-2.0 | Pyfisch |
| libc | 0.2.192 | MIT OR Apache-2.0 |  |
| litemap | 0.8.3 | Unicode-3.0 | The ICU4X Project Developers |
| lock_api | 0.4.14 | MIT OR Apache-2.0 | Amanieu d'Antras |
| log | 0.4.35 | MIT OR Apache-2.0 | The Rust Project Developers |
| markup5ever | 0.40.0 | MIT OR Apache-2.0 | The html5ever Project Developers |
| memchr | 2.8.4 | Unlicense OR MIT | Andrew Gallant, bluss |
| mime | 0.3.18 | MIT OR Apache-2.0 | Sean McArthur |
| miniz_oxide | 0.8.9 | MIT OR Zlib OR Apache-2.0 | Frommi, oyvindln, Rich Geldreich |
| miniz_oxide | 0.9.1 | MIT OR Zlib OR Apache-2.0 | Frommi, oyvindln, Rich Geldreich |
| mio | 1.2.6 | MIT | Carl Lerche, Thomas de Zeeuw, Tokio Contributors |
| muda | 0.22.3 | Apache-2.0 OR MIT |  |
| new_debug_unreachable | 1.0.6 | MIT | Matt Brubeck, Jonathan Reem |
| num-conv | 0.2.2 | MIT OR Apache-2.0 | Jacob Pratt |
| objc2 | 0.6.5 | MIT | Mads Marquart |
| objc2-app-kit | 0.3.2 | Zlib OR Apache-2.0 OR MIT |  |
| objc2-core-foundation | 0.3.2 | Zlib OR Apache-2.0 OR MIT |  |
| objc2-core-graphics | 0.3.2 | Zlib OR Apache-2.0 OR MIT |  |
| objc2-encode | 4.1.0 | MIT | Mads Marquart |
| objc2-exception-helper | 0.1.1 | Zlib OR Apache-2.0 OR MIT | Mads Marquart |
| objc2-foundation | 0.3.2 | MIT |  |
| objc2-io-surface | 0.3.2 | Zlib OR Apache-2.0 OR MIT |  |
| objc2-quartz-core | 0.3.2 | Zlib OR Apache-2.0 OR MIT |  |
| objc2-uniform-type-identifiers | 0.3.2 | Zlib OR Apache-2.0 OR MIT |  |
| objc2-web-kit | 0.3.2 | Zlib OR Apache-2.0 OR MIT |  |
| option-ext | 0.2.0 | MPL-2.0 | Simon Ochsenreither |
| parking_lot | 0.12.5 | MIT OR Apache-2.0 | Amanieu d'Antras |
| parking_lot_core | 0.9.12 | MIT OR Apache-2.0 | Amanieu d'Antras |
| percent-encoding | 2.3.2 | MIT OR Apache-2.0 | The rust-url developers |
| phf | 0.14.0 | MIT | Steven Fackler |
| phf_codegen | 0.14.0 | MIT | Steven Fackler |
| phf_generator | 0.14.0 | MIT | Steven Fackler |
| phf_macros | 0.14.0 | MIT | Steven Fackler |
| phf_shared | 0.14.0 | MIT | Steven Fackler |
| pin-project-lite | 0.2.19 | Apache-2.0 OR MIT |  |
| plist | 1.11.0 | MIT | Ed Barnard |
| png | 0.18.1 | MIT OR Apache-2.0 | The image-rs Developers |
| potential_utf | 0.1.6 | Unicode-3.0 | The ICU4X Project Developers |
| powerfmt | 0.2.1 | MIT OR Apache-2.0 | Jacob Pratt |
| precomputed-hash | 0.1.1 | MIT | Emilio Cobos Álvarez |
| proc-macro2 | 1.0.107 | MIT OR Apache-2.0 | David Tolnay, Alex Crichton |
| quick-xml | 0.42.0 | MIT |  |
| quote | 1.0.47 | MIT OR Apache-2.0 | David Tolnay |
| raw-window-handle | 0.6.2 | MIT OR Apache-2.0 OR Zlib | Osspial |
| regex | 1.13.2 | MIT OR Apache-2.0 | The Rust Project Developers, Andrew Gallant |
| regex-automata | 0.4.19 | MIT OR Apache-2.0 | The Rust Project Developers, Andrew Gallant |
| regex-syntax | 0.8.12 | MIT OR Apache-2.0 | The Rust Project Developers, Andrew Gallant |
| rfd | 0.18.0 | MIT | Poly |
| rustc-hash | 2.1.5 | Apache-2.0 OR MIT | The Rust Project Developers |
| rustc_version | 0.4.1 | MIT OR Apache-2.0 |  |
| same-file | 1.0.6 | Unlicense/MIT | Andrew Gallant |
| schemars | 0.8.22 | MIT | Graham Esau |
| schemars_derive | 0.8.22 | MIT | Graham Esau |
| scopeguard | 1.2.0 | MIT OR Apache-2.0 | bluss |
| selectors | 0.41.0 | MPL-2.0 | The Servo Project Developers |
| semver | 1.0.28 | MIT OR Apache-2.0 | David Tolnay |
| serde | 1.0.230 | MIT OR Apache-2.0 | Erick Tryzelaar, David Tolnay |
| serde-untagged | 0.1.9 | MIT OR Apache-2.0 | David Tolnay |
| serde_core | 1.0.230 | MIT OR Apache-2.0 | Erick Tryzelaar, David Tolnay |
| serde_derive | 1.0.230 | MIT OR Apache-2.0 | Erick Tryzelaar, David Tolnay |
| serde_derive_internals | 0.29.1 | MIT OR Apache-2.0 | Erick Tryzelaar, David Tolnay |
| serde_json | 1.0.157 | MIT OR Apache-2.0 |  |
| serde_repr | 0.1.21 | MIT OR Apache-2.0 | David Tolnay |
| serde_spanned | 1.1.3 | MIT OR Apache-2.0 |  |
| serde_with | 3.25.0 | MIT OR Apache-2.0 | Jonas Bushart, Marcin Kaźmierczak |
| serde_with_macros | 3.25.0 | MIT OR Apache-2.0 | Jonas Bushart |
| serialize-to-javascript | 0.1.2 | MIT OR Apache-2.0 | Chip Reed |
| serialize-to-javascript-impl | 0.1.2 | MIT OR Apache-2.0 | Chip Reed |
| servo_arc | 0.5.0 | MIT OR Apache-2.0 | The Servo Project Developers |
| sha2 | 0.11.3 | MIT OR Apache-2.0 | RustCrypto Developers |
| shlex | 2.0.1 | MIT OR Apache-2.0 | comex, Fenhl, Adrian Taylor, Alex Touchet, and others |
| simd-adler32 | 0.3.10 | MIT | Marvin Countryman |
| siphasher | 1.0.5 | MIT OR Apache-2.0 | Frank Denis |
| smallvec | 1.16.7 | MIT OR Apache-2.0 | The Servo Project Developers |
| socket2 | 0.6.7 | MIT OR Apache-2.0 | Alex Crichton, Thomas de Zeeuw |
| stable_deref_trait | 1.2.1 | MIT OR Apache-2.0 | Robert Grosse |
| static_vcruntime | 3.0.0 | MIT OR Apache-2.0 OR Zlib |  |
| string_cache | 0.11.0 | MIT OR Apache-2.0 | The Servo Project Developers |
| string_cache_codegen | 0.11.2 | MIT OR Apache-2.0 | The Servo Project Developers |
| strsim | 0.11.1 | MIT | Danny Guo, maxbachmann |
| swift-rs | 1.0.9 | MIT OR Apache-2.0 | The swift-rs contributors |
| syn | 2.0.119 | MIT OR Apache-2.0 | David Tolnay |
| syn | 3.0.10 | MIT OR Apache-2.0 | David Tolnay |
| synstructure | 0.14.0 | MIT | Nika Layzell |
| tao | 0.38.0 | Apache-2.0 | Tauri Programme within The Commons Conservancy, The winit contributors |
| tauri | 2.13.1 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| tauri-build | 2.8.1 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| tauri-codegen | 2.8.1 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| tauri-macros | 2.8.1 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| tauri-plugin | 2.8.1 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| tauri-plugin-dialog | 2.9.0 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| tauri-plugin-fs | 2.8.0 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| tauri-runtime | 2.13.1 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| tauri-runtime-wry | 2.14.0 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| tauri-utils | 2.11.1 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| tauri-winres | 0.3.7 | MIT | Tauri Programme within The Commons Conservancy, Max Resch |
| tendril | 0.5.1 | MIT OR Apache-2.0 | Keegan McAllister, Simon Sapin, Chris Morgan |
| thiserror | 2.0.23 | MIT OR Apache-2.0 | David Tolnay |
| thiserror-impl | 2.0.23 | MIT OR Apache-2.0 | David Tolnay |
| time | 0.3.55 | MIT OR Apache-2.0 | Jacob Pratt, Time contributors |
| time-core | 0.1.9 | MIT OR Apache-2.0 | Jacob Pratt, Time contributors |
| time-macros | 0.2.32 | MIT OR Apache-2.0 | Jacob Pratt, Time contributors |
| tinystr | 0.8.5 | Unicode-3.0 | The ICU4X Project Developers |
| tokio | 1.55.0 | MIT | Tokio Contributors |
| toml | 1.2.3+spec-1.1.0 | MIT OR Apache-2.0 |  |
| toml_datetime | 1.1.3+spec-1.1.0 | MIT OR Apache-2.0 |  |
| toml_parser | 1.1.7+spec-1.1.0 | MIT OR Apache-2.0 |  |
| toml_writer | 1.2.0+spec-1.1.0 | MIT OR Apache-2.0 |  |
| tray-icon | 0.27.0 | MIT OR Apache-2.0 |  |
| typeid | 1.0.3 | MIT OR Apache-2.0 | David Tolnay |
| typenum | 1.20.1 | MIT OR Apache-2.0 |  |
| unicode-ident | 1.0.27 | (MIT OR Apache-2.0) AND Unicode-3.0 | David Tolnay |
| url | 2.5.9 | MIT OR Apache-2.0 | The rust-url developers |
| urlpattern | 0.6.0 | MIT | the Deno authors, crowlKats |
| utf8_iter | 1.1.0 | Apache-2.0 OR MIT | Henri Sivonen |
| utf_types | 1.0.0 | Apache-2.0 OR MIT | Henri Sivonen |
| uuid | 1.30.0 | Apache-2.0 OR MIT |  |
| version_check | 0.9.5 | MIT/Apache-2.0 | Sergio Benitez |
| walkdir | 2.5.1 | Unlicense/MIT | Andrew Gallant |
| web-time | 1.1.0 | MIT OR Apache-2.0 |  |
| web_atoms | 0.3.0 | MIT OR Apache-2.0 | The html5ever Project Developers |
| window-vibrancy | 0.8.1 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| winnow | 1.0.5 | MIT |  |
| writeable | 0.6.4 | Unicode-3.0 | The ICU4X Project Developers |
| wry | 0.58.2 | Apache-2.0 OR MIT | Tauri Programme within The Commons Conservancy |
| yoke | 0.8.4 | Unicode-3.0 | Manish Goregaokar |
| yoke-derive | 0.8.4 | Unicode-3.0 | Manish Goregaokar |
| zerofrom | 0.1.8 | Unicode-3.0 | The ICU4X Project Developers |
| zerofrom-derive | 0.1.8 | Unicode-3.0 | Manish Goregaokar |
| zerotrie | 0.2.5 | Unicode-3.0 | The ICU4X Project Developers |
| zerovec | 0.11.9 | Unicode-3.0 | The ICU4X Project Developers |
| zerovec-derive | 0.11.7 | Unicode-3.0 | Manish Goregaokar |
| zlib-rs | 0.6.10 | Zlib |  |
| zmij | 1.0.23 | MIT | David Tolnay |
