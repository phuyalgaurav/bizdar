"""Reviewed public employer census. Imports are unresolved discovery records."""

from urllib.parse import urlencode

FAMILY = "brampton-business-v1"
ITEM = "https://www.arcgis.com/sharing/rest/content/items/3cd59a895f404612b57e4c84fc8931be?f=json"
SERVICE = "https://services3.arcgis.com/rl7ACuZkiFsmDA2g/arcgis/rest/services/Economic_Development/FeatureServer/0/query"
PUBLISHER = "Brampton Economic Development"
LICENSE = "CC BY"
TITLE = "Brampton Business Directory"


def partition_url(partition):
    if type(partition) is not int or not 0 <= partition < 16:
        raise ValueError("invalid_brampton_partition")
    return (
        SERVICE
        + "?"
        + urlencode(
            sorted(
                {
                    "where": f"UPPER(GLOBALID) LIKE '{{{partition:X}%' AND OPERATIONAL='YES'",
                    "outFields": (
                        "GLOBALID,COMPANY_NAME,WEBURL,BUSINESS_FULL_ADDRESS,"
                        "CITY,PROVINCE,POSTAL_CODE,PHONE,OPERATIONAL"
                    ),
                    "returnGeometry": "false",
                    "f": "geojson",
                    "resultRecordCount": "2000",
                    "orderByFields": "GLOBALID ASC",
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
        or raw.get("id") != "3cd59a895f404612b57e4c84fc8931be"
        or raw.get("orgId") != "rl7ACuZkiFsmDA2g"
        or raw.get("owner") != "BramptonMaps"
        or raw.get("access") != "public"
        or raw.get("title") != TITLE
        or raw.get("type") != "Feature Service"
        or raw.get("url") != SERVICE.removesuffix("/query")
        or raw.get("licenseInfo") != LICENSE
        or ext.get("acquisition.declared_license") != LICENSE
        or not any(
            str(candidate.distribution_url) == partition_url(i)
            and ext.get("acquisition.dataset_id") == f"brampton-business-guid16-{i}"
            for i in range(16)
        )
    ):
        raise ValueError("unreviewed_brampton_metadata_or_partition")
    return LICENSE
