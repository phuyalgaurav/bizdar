package catalogs

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"strings"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
)

const StrathconaFamily = "strathcona-business-v1"
const StrathconaItem = "https://www.arcgis.com/sharing/rest/content/items/1cccda52dbfc4e3080a17bc9b374746c?f=json"
const StrathconaService = "https://utility.arcgis.com/usrsvcs/servers/1cccda52dbfc4e3080a17bc9b374746c/rest/services/Hosted/Business_Directory/FeatureServer/0/query"
const StrathconaPublisher = "Strathcona County"
const StrathconaLicense = "Open Government Licence – Strathcona County"
const StrathconaLicenseURL = "https://opendata-strathconacounty.hub.arcgis.com/pages/licence"
const StrathconaTitle = "Business Directory"

// Partition by persistent GUID, never mutable row number or page offset.
func StrathconaPartitionURL(partition int) string {
	if partition < 0 || partition >= 16 {
		return ""
	}
	q := url.Values{
		"where":          {fmt.Sprintf("UPPER(globalid) LIKE '{%X%%'", partition)},
		"outFields":      {"globalid,name,address,phone,website,lat,long"},
		"returnGeometry": {"false"}, "f": {"geojson"},
		"resultRecordCount": {"2000"}, "orderByFields": {"globalid ASC"},
	}
	return StrathconaService + "?" + q.Encode()
}

func strathconaDataset(partition int) string {
	return fmt.Sprintf("strathcona-business-guid16-%d", partition)
}

func IsStrathconaPartition(c Candidate) bool {
	if c.Extensions["acquisition.family"] != StrathconaFamily || c.CatalogURL != StrathconaItem || c.Publisher != StrathconaPublisher || c.DistributionURL == nil {
		return false
	}
	for i := 0; i < 16; i++ {
		if *c.DistributionURL == StrathconaPartitionURL(i) && c.Extensions["acquisition.dataset_id"] == strathconaDataset(i) {
			return true
		}
	}
	return false
}

func parseStrathcona(page Page, root Root, capture fetch.Capture, data []byte, mission string) (Page, error) {
	var item struct{ ID, Title, Type, Access, Owner, OrgID, URL, LicenseInfo string }
	if err := json.Unmarshal(data, &item); err != nil {
		return page, err
	}
	if root.parserVersion != ParserVersion || root.URL != StrathconaItem || capture.SourceURL != StrathconaItem ||
		len(root.Countries) != 1 || root.Countries[0] != "CA" || root.Publisher != StrathconaPublisher ||
		item.ID != "1cccda52dbfc4e3080a17bc9b374746c" || item.Title != StrathconaTitle ||
		item.Type != "Feature Service" || item.Access != "public" || item.Owner != "OpenData_Publisher" ||
		item.OrgID != "B7ZrK1Hv4P1dsm9R" || item.URL != strings.TrimSuffix(StrathconaService, "/0/query") ||
		item.LicenseInfo != StrathconaLicenseURL {
		return page, errors.New("unreviewed or changed Strathcona business directory metadata")
	}
	for i := 0; i < 16; i++ {
		add(&page, root, capture, mission, strathconaDataset(i), StrathconaTitle, root.URL, StrathconaPartitionURL(i), StrathconaLicense)
		c := &page.Candidates[len(page.Candidates)-1]
		c.Granularity = "business_entities"
		c.Extensions["acquisition.distribution_format"] = "geojson"
	}
	return page, nil
}
