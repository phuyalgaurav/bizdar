package catalogs

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"strings"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
)

const YorkFamily = "york-business-v1"
const YorkItem = "https://www.arcgis.com/sharing/rest/content/items/af0ce4be5afc4864b0c3c1f601ec8fe8?f=json"
const YorkService = "https://services1.arcgis.com/GzvOwaQBbX7KLiuG/ArcGIS/rest/services/Business_Directory_2024/FeatureServer/1/query"
const YorkPublisher = "York Region"
const YorkLicense = "York Region Open Data Licence"

// Stable business keys, not row positions, define complete bounded partitions.
// Only the reviewed public business fields are requested. This does not assert
// current trading, domain ownership, a missing website or permission to contact.
func YorkPartitionURL(partition int) string {
	if partition < 0 || partition >= 64 {
		return ""
	}
	q := url.Values{
		"where":          {fmt.Sprintf("MOD(BUSINESSID,64)=%d", partition)},
		"outFields":      {"BUSINESSID,NAME,COUNTRY,PHONE_NO,WEBSITE,PROVINCE,MUNICIPALITY,POST_CODE"},
		"returnGeometry": {"false"}, "f": {"geojson"},
		"resultRecordCount": {"2000"}, "orderByFields": {"BUSINESSID ASC"},
	}
	return YorkService + "?" + q.Encode()
}

func yorkDataset(partition int) string { return fmt.Sprintf("york-business-2024-mod64-%d", partition) }

func IsYorkPartition(c Candidate) bool {
	if c.Extensions["acquisition.family"] != YorkFamily || c.CatalogURL != YorkItem || c.Publisher != YorkPublisher || c.DistributionURL == nil {
		return false
	}
	for i := 0; i < 64; i++ {
		if *c.DistributionURL == YorkPartitionURL(i) && c.Extensions["acquisition.dataset_id"] == yorkDataset(i) {
			return true
		}
	}
	return false
}

func parseYork(page Page, root Root, capture fetch.Capture, data []byte, mission string) (Page, error) {
	var item struct {
		ID, Title, Type, Access, Owner, OrgID, URL, LicenseInfo string
	}
	if err := json.Unmarshal(data, &item); err != nil {
		return page, err
	}
	if root.parserVersion != ParserVersion || root.URL != YorkItem || capture.SourceURL != YorkItem ||
		len(root.Countries) != 1 || root.Countries[0] != "CA" ||
		root.Publisher != YorkPublisher || item.ID != "af0ce4be5afc4864b0c3c1f601ec8fe8" ||
		item.Title != "Business Directory 2024" || item.Type != "Feature Service" || item.Access != "public" ||
		item.Owner != "YorkMunicipalGovt" || item.OrgID != "GzvOwaQBbX7KLiuG" ||
		!strings.EqualFold(item.URL, strings.TrimSuffix(YorkService, "/1/query")) ||
		!strings.Contains(item.LicenseInfo, `"York Region Open Data Licence"`) {
		return page, errors.New("unreviewed or changed York business directory metadata")
	}
	for i := 0; i < 64; i++ {
		add(&page, root, capture, mission, yorkDataset(i), "York Region Business Directory 2024", root.URL, YorkPartitionURL(i), YorkLicense)
		c := &page.Candidates[len(page.Candidates)-1]
		c.Granularity = "business_entities"
		c.Extensions["acquisition.distribution_format"] = "geojson"
		c.Extensions["acquisition.source_year"] = 2024
	}
	return page, nil
}
