"""Reviewed public county directory. Imports remain unresolved discovery records."""

from urllib.parse import urlencode

FAMILY = "strathcona-business-v1"
ITEM = "https://www.arcgis.com/sharing/rest/content/items/1cccda52dbfc4e3080a17bc9b374746c?f=json"
SERVICE = "https://utility.arcgis.com/usrsvcs/servers/1cccda52dbfc4e3080a17bc9b374746c/rest/services/Hosted/Business_Directory/FeatureServer/0/query"
PUBLISHER = "Strathcona County"
LICENSE = "Open Government Licence – Strathcona County"
LICENSE_URL = "https://opendata-strathconacounty.hub.arcgis.com/pages/licence"
TITLE = "Business Directory"


def partition_url(partition):
    if type(partition) is not int or not 0 <= partition < 16:
        raise ValueError("invalid_strathcona_partition")
    return (
        SERVICE
        + "?"
        + urlencode(
            sorted(
                {
                    "where": f"UPPER(globalid) LIKE '{{{partition:X}%'",
                    "outFields": ("globalid,name,address,phone,website,lat,long"),
                    "returnGeometry": "false",
                    "f": "geojson",
                    "resultRecordCount": "2000",
                    "orderByFields": "globalid ASC",
                }.items()
            )
        )
    )


def metadata_license(candidate, raw, metadata_url):
    ext = candidate.extensions
    if (
        str(candidate.catalog_url) != ITEM
        or metadata_url != ITEM
        or candidate.publisher != PUBLISHER
        or candidate.countries != ["CA"]
        or candidate.title != TITLE
        or raw.get("id") != "1cccda52dbfc4e3080a17bc9b374746c"
        or raw.get("orgId") != "B7ZrK1Hv4P1dsm9R"
        or raw.get("owner") != "OpenData_Publisher"
        or raw.get("access") != "public"
        or raw.get("title") != TITLE
        or raw.get("type") != "Feature Service"
        or raw.get("url") != SERVICE.removesuffix("/0/query")
        or raw.get("licenseInfo") != LICENSE_URL
        or ext.get("acquisition.declared_license") != LICENSE
        or not any(
            str(candidate.distribution_url) == partition_url(i)
            and ext.get("acquisition.dataset_id") == f"strathcona-business-guid16-{i}"
            for i in range(16)
        )
    ):
        raise ValueError("unreviewed_strathcona_metadata_or_partition")
    return LICENSE
