"""Reviewed public survey metadata and complete, stable business partitions.

This is a discovery source, not proof of trading, website ownership or need.
"""

from urllib.parse import urlencode

FAMILY = "york-business-v1"
ITEM = "https://www.arcgis.com/sharing/rest/content/items/af0ce4be5afc4864b0c3c1f601ec8fe8?f=json"
SERVICE = "https://services1.arcgis.com/GzvOwaQBbX7KLiuG/ArcGIS/rest/services/Business_Directory_2024/FeatureServer/1/query"
PUBLISHER = "York Region"
LICENSE = "York Region Open Data Licence"


def partition_url(partition):
    if type(partition) is not int or not 0 <= partition < 64:
        raise ValueError("invalid_york_partition")
    return (
        SERVICE
        + "?"
        + urlencode(
            sorted(
                {
                    "where": f"MOD(BUSINESSID,64)={partition}",
                    "outFields": (
                        "BUSINESSID,NAME,COUNTRY,PHONE_NO,WEBSITE,PROVINCE,MUNICIPALITY,POST_CODE"
                    ),
                    "returnGeometry": "false",
                    "f": "geojson",
                    "resultRecordCount": "2000",
                    "orderByFields": "BUSINESSID ASC",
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
        or candidate.title != "York Region Business Directory 2024"
        or raw.get("id") != "af0ce4be5afc4864b0c3c1f601ec8fe8"
        or raw.get("orgId") != "GzvOwaQBbX7KLiuG"
        or raw.get("owner") != "YorkMunicipalGovt"
        or raw.get("access") != "public"
        or raw.get("title") != "Business Directory 2024"
        or raw.get("type") != "Feature Service"
        or not isinstance(raw.get("url"), str)
        or raw["url"].casefold() != SERVICE.removesuffix("/1/query").casefold()
        or not isinstance(raw.get("licenseInfo"), str)
        or '"York Region Open Data Licence"' not in raw["licenseInfo"]
        or ext.get("acquisition.declared_license") != LICENSE
        or not any(
            str(candidate.distribution_url) == partition_url(i)
            and ext.get("acquisition.dataset_id") == f"york-business-2024-mod64-{i}"
            for i in range(64)
        )
    ):
        raise ValueError("unreviewed_york_metadata_or_partition")
    return LICENSE
