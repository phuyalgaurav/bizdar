package catalogs

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"strings"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
)

const BramptonFamily = "brampton-business-v1"
const BramptonItem = "https://www.arcgis.com/sharing/rest/content/items/3cd59a895f404612b57e4c84fc8931be?f=json"
const BramptonService = "https://services3.arcgis.com/rl7ACuZkiFsmDA2g/arcgis/rest/services/Economic_Development/FeatureServer/0/query"
const BramptonPublisher = "Brampton Economic Development"
const BramptonLicense = "CC BY"
const BramptonTitle = "Brampton Business Directory"

// Partition by persistent GUID, never mutable row number or page offset.
func BramptonPartitionURL(partition int) string {
	if partition < 0 || partition >= 16 {
		return ""
	}
	q := url.Values{
		"where":          {fmt.Sprintf("UPPER(GLOBALID) LIKE '{%X%%' AND OPERATIONAL='YES'", partition)},
		"outFields":      {"GLOBALID,COMPANY_NAME,WEBURL,BUSINESS_FULL_ADDRESS,CITY,PROVINCE,POSTAL_CODE,PHONE,OPERATIONAL"},
		"returnGeometry": {"false"}, "f": {"geojson"},
		"resultRecordCount": {"2000"}, "orderByFields": {"GLOBALID ASC"},
	}
	return BramptonService + "?" + q.Encode()
}

func bramptonDataset(partition int) string {
	return fmt.Sprintf("brampton-business-guid16-%d", partition)
}

func IsBramptonPartition(c Candidate) bool {
	if c.Extensions["acquisition.family"] != BramptonFamily || c.CatalogURL != BramptonItem || c.Publisher != BramptonPublisher || c.DistributionURL == nil {
		return false
	}
	for i := 0; i < 16; i++ {
		if *c.DistributionURL == BramptonPartitionURL(i) && c.Extensions["acquisition.dataset_id"] == bramptonDataset(i) {
			return true
		}
	}
	return false
}

func parseBrampton(page Page, root Root, capture fetch.Capture, data []byte, mission string) (Page, error) {
	var item struct{ ID, Title, Type, Access, Owner, OrgID, URL, LicenseInfo string }
	if err := json.Unmarshal(data, &item); err != nil {
		return page, err
	}
	if root.parserVersion != ParserVersion || root.URL != BramptonItem || capture.SourceURL != BramptonItem ||
		len(root.Countries) != 1 || root.Countries[0] != "CA" || root.Publisher != BramptonPublisher ||
		item.ID != "3cd59a895f404612b57e4c84fc8931be" || item.Title != BramptonTitle ||
		item.Type != "Feature Service" || item.Access != "public" || item.Owner != "BramptonMaps" ||
		item.OrgID != "rl7ACuZkiFsmDA2g" || item.URL != strings.TrimSuffix(BramptonService, "/query") ||
		item.LicenseInfo != BramptonLicense {
		return page, errors.New("unreviewed or changed Brampton business directory metadata")
	}
	for i := 0; i < 16; i++ {
		add(&page, root, capture, mission, bramptonDataset(i), BramptonTitle, root.URL, BramptonPartitionURL(i), BramptonLicense)
		c := &page.Candidates[len(page.Candidates)-1]
		c.Granularity = "business_entities"
		c.Extensions["acquisition.distribution_format"] = "geojson"
	}
	return page, nil
}
