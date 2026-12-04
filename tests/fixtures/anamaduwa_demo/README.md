# Anamaduwa report map

The included WGS84 vector crop contains roads, named settlements and mapped water features selected from the Geofabrik Sri Lanka extract (sequence 4688, 2026-11-18T21:21:02Z). The bounding box is 79.983, 7.852, 80.043, 7.904 in west, south, east, north order. The parent PBF SHA-256 is `0f6ab1091fda9ab87eb41917e090ae9386b2fd1423c8d34dc3f79043738e79db`.

© OpenStreetMap contributors. The data are distributed under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). See [OpenStreetMap copyright and attribution](https://www.openstreetmap.org/copyright) and the [Geofabrik Sri Lanka extract](https://download.geofabrik.de/asia/sri-lanka.html).

GDAL's OSM driver supplied roads from the lines layer, named places from the points layer and natural water from the multipolygons layer. Line and polygon geometries were cropped to the bounding box and exported to GeoJSON at six decimal places. The demo runner imports the crop only into its isolated databases. The report renderer reads versioned local geometry and sends no tile requests.
