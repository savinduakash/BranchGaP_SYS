# Third-party notices

## Leaflet 1.9.4

Vendored files: `app/vendor/leaflet.js` and `app/vendor/leaflet.css`.

Source distribution: https://unpkg.com/leaflet@1.9.4/dist/
Project: https://leafletjs.com/

Copyright (c) 2010–2023, Vladimir Agafonkin
Copyright (c) 2010–2011, CloudMade
All rights reserved.

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the following disclaimer in the documentation and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

## OpenStreetMap

The optional online basemap displays © OpenStreetMap contributors with a link to https://www.openstreetmap.org/copyright. No map tiles are bundled. Use the standard tile service only for this small interactive pilot; configure an appropriate provider before production-scale use. Any OSM-derived uploaded dataset needs its own source/license metadata and applicable attribution/ODbL handling.

## Python dependencies

Exact installed dependencies are listed in `requirements.lock`; their license metadata remains in the installed distributions. Do not include `.dependencies/` as application source when distributing this repository; install from the lock file.
