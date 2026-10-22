package catalogs

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"strings"
	"testing"

	"github.com/phuyalgaurav/bizdar/internal/platform"
)

const rdfHeader = `<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:dcat="http://www.w3.org/ns/dcat#" xmlns:dct="http://purl.org/dc/terms/" xmlns:foaf="http://xmlns.com/foaf/0.1/" xmlns:hydra="http://www.w3.org/ns/hydra/core#">`

func rdfDocument(body string) string { return rdfHeader + body + `</rdf:RDF>` }
func rdfDataset(body string) string {
	return `<dcat:Dataset rdf:about="/datasets/one"><dct:identifier>source-one</dct:identifier><dct:title>Business directory</dct:title>` + body + `</dcat:Dataset>`
}

func TestDCATRDFReferencedAndEmbeddedResources(t *testing.T) {
	root, capture := fixture("dcat-rdf")
	data := []byte(rdfDocument(`<dcat:Catalog rdf:about="/catalog"><dcat:dataset rdf:resource="/datasets/one"/><dcat:catalog rdf:resource="https://linked.example.com/catalog.rdf"/><dcat:dataset rdf:resource="/datasets/two.rdf"/><hydra:view rdf:nodeID="view"/></dcat:Catalog>` +
		rdfDataset(`<dct:title xml:lang="fr">Annuaire</dct:title><dct:publisher rdf:nodeID="publisher"/><dct:license rdf:resource="/licenses/open"/><dcat:distribution rdf:resource="/distributions/csv"/><dcat:distribution><dcat:Distribution><dcat:accessURL rdf:resource="/landing"/></dcat:Distribution></dcat:distribution>`) +
		`<rdf:Description rdf:about="/distributions/csv"><rdf:type rdf:resource="http://www.w3.org/ns/dcat#Distribution"/><dcat:downloadURL rdf:resource="/data.csv"/><dct:license rdf:resource="/licenses/distribution"/><dct:format>CSV</dct:format></rdf:Description><foaf:Agent rdf:nodeID="publisher"><foaf:name>Dataset operator</foaf:name></foaf:Agent><rdf:Description rdf:nodeID="view"><hydra:next rdf:resource="?page=2"/></rdf:Description>`))
	page, err := parseFixture(root, capture, data, "mission")
	if err != nil {
		t.Fatal(err)
	}
	if len(page.Candidates) != 2 || len(page.Links) != 3 {
		t.Fatalf("unexpected page: %+v", page)
	}
	c := page.Candidates[0]
	if c.Title != "Business directory" || c.Publisher != "Dataset operator" || c.DistributionURL == nil || *c.DistributionURL != "https://example.com/data.csv" || c.Extensions["acquisition.declared_license"] != "https://example.com/licenses/distribution" || c.PolicyStatus != "unknown" || c.Granularity != "unknown" {
		t.Fatalf("bad dataset semantics: %+v", c)
	}
	if page.Candidates[1].DistributionURL != nil || page.Candidates[1].LandingURL != "https://example.com/landing" {
		t.Fatal("accessURL promoted to download")
	}
	if page.Links[0].Relation != "catalog" || page.Links[1].Relation != "dataset" || page.Links[2].Relation != "next" {
		t.Fatalf("bad links: %+v", page.Links)
	}
	again, err := parseFixture(root, capture, data, "mission")
	a, _ := json.Marshal(page)
	b, _ := json.Marshal(again)
	if err != nil || string(a) != string(b) {
		t.Fatal("RDF replay differs")
	}
}

func TestDCATRDFBaseBlankNodesAndTypedDescriptions(t *testing.T) {
	root, capture := fixture("dcat-rdf")
	body := `<rdf:Description rdf:about="dataset" xml:base="https://data.example.com/feed/" dct:identifier="id-one"><rdf:type rdf:resource="http://www.w3.org/ns/dcat#Dataset"/><dct:title xml:lang="en-GB">Business branches</dct:title><dcat:distribution rdf:parseType="Resource"><dcat:downloadURL xml:base="../files/" rdf:resource="rows.csv"/></dcat:distribution></rdf:Description>`
	page, err := parseFixture(root, capture, []byte(rdfDocument(body)), "mission")
	if err != nil || len(page.Candidates) != 1 {
		t.Fatalf("parse: %+v %v", page, err)
	}
	c := page.Candidates[0]
	if *c.DistributionURL != "https://data.example.com/files/rows.csv" || c.Extensions["acquisition.dataset_id"] != "id-one" {
		t.Fatalf("xml:base: %+v", c)
	}
	// Stable subject IRIs are source IDs when no literal identifier is supplied.
	body = `<dcat:Dataset rdf:ID="dataset"><dct:title>Businesses</dct:title></dcat:Dataset>`
	page, err = parseFixture(root, capture, []byte(rdfDocument(body)), "mission")
	if err != nil || page.Candidates[0].Extensions["acquisition.dataset_id"] != "https://example.com/catalog.json#dataset" {
		t.Fatalf("rdf:ID lost: %+v %v", page, err)
	}
	// An anonymous source without any stable identifier cannot be admitted.
	page, err = parseFixture(root, capture, []byte(rdfDocument(`<dcat:Dataset><dct:title>Businesses</dct:title></dcat:Dataset>`)), "mission")
	if err != nil || len(page.Candidates) != 0 {
		t.Fatalf("invented blank-node dataset ID: %+v %v", page, err)
	}
}

func TestDCATRDFConflictingRightsRemainUnknown(t *testing.T) {
	root, capture := fixture("dcat-rdf")
	page, err := parseFixture(root, capture, []byte(rdfDocument(rdfDataset(`<dct:license rdf:resource="/open"/><dct:license rdf:resource="/restricted"/><dcat:distribution rdf:parseType="Resource"><dcat:downloadURL rdf:resource="/rows.csv"/></dcat:distribution>`))), "mission")
	if err != nil || len(page.Candidates) != 1 || page.Candidates[0].Extensions["acquisition.declared_license"] != "" {
		t.Fatalf("conflicting license promoted: %+v %v", page, err)
	}
}

func TestDCATRDFUnsafeLinksAndNamespaceSpoofing(t *testing.T) {
	root, capture := fixture("dcat-rdf")
	data := []byte(rdfDocument(`<dcat:Catalog rdf:about="/catalog"><dcat:catalog rdf:resource="http://127.0.0.1/private"/><dcat:catalog rdf:resource="http://169.254.169.254/latest"/></dcat:Catalog>` + rdfDataset(`<dcat:distribution rdf:parseType="Resource"><dcat:downloadURL rdf:resource="file:///etc/passwd"/><dcat:downloadURL rdf:resource="http://localhost/private"/></dcat:distribution>`)))
	page, err := parseFixture(root, capture, data, "mission")
	if err != nil || len(page.Candidates) != 0 || len(page.Links) != 0 {
		t.Fatalf("unsafe URLs promoted: %+v %v", page, err)
	}
	for _, body := range []string{`<Dataset><title>Businesses</title></Dataset>`, `<dcat:Dataset xmlns:dcat="https://evil.example/dcat#"><dct:title>Businesses</dct:title></dcat:Dataset>`} {
		if _, err := parseFixture(root, capture, []byte(rdfDocument(body)), "mission"); err == nil {
			t.Fatal("spoofed vocabulary accepted")
		}
	}
}

func TestDCATRDFMalformedUnsupportedAndBounded(t *testing.T) {
	root, capture := fixture("dcat-rdf")
	cases := []string{
		`<!DOCTYPE rdf:RDF SYSTEM "http://127.0.0.1/private">` + rdfDocument(rdfDataset("")),
		`<!DOCTYPE rdf:RDF [<!ENTITY x "private">]>` + rdfDocument(rdfDataset(`<dct:title>&x;</dct:title>`)),
		rdfDocument(rdfDataset(`<dct:title>&unknown;</dct:title>`)),
		rdfDocument(rdfDataset(`<dcat:distribution rdf:parseType="Collection"/>`)),
		rdfDocument(rdfDataset(`<dct:title rdf:parseType="Literal"><b>title</b></dct:title>`)),
		rdfDocument(rdfDataset(`<dcat:distribution rdf:resource="/dist" rdf:nodeID="dist"/>`)),
		rdfDocument(rdfDataset(`<dcat:distribution rdf:resource="/dist">text</dcat:distribution>`)),
		rdfDocument(rdfDataset(`<dcat:distribution><dcat:Distribution/><dcat:Distribution/></dcat:distribution>`)),
		rdfDocument(rdfDataset(`<dcat:distribution rdf:parseType="Resource"><dcat:downloadURL>/rows.csv</dcat:downloadURL></dcat:distribution>`)),
		rdfDocument(rdfDataset(`<dcat:distribution>literal</dcat:distribution>`)),
		rdfDocument(rdfDataset(`<dcat:distribution rdf:parseType="Resource"><dcat:downloadURL rdf:resource="/same.csv"/><dct:license rdf:resource="/open"/></dcat:distribution><dcat:distribution rdf:parseType="Resource"><dcat:downloadURL rdf:resource="/same.csv"/><dct:license rdf:resource="/denied"/></dcat:distribution>`)),
		rdfDocument(`<dcat:Dataset rdf:about="/one" rdf:nodeID="two"/>`),
		rdfDocument(`<dcat:Dataset rdf:about="/one" rdf:about="/two"/>`),
		rdfDocument(`<dcat:Dataset rdf:nodeID="invalid blank id"/>`),
		rdfDocument(rdfDataset(`<dct:title extra="ambiguous">title</dct:title>`)),
		rdfDocument(rdfDataset(`<dct:title>` + strings.Repeat("a", 65537) + `</dct:title>`)),
		rdfDocument(strings.Repeat(`<rdf:Description>`, 33) + strings.Repeat(`</rdf:Description>`, 33)),
		rdfDocument(rdfDataset("")) + rdfDocument(rdfDataset("")),
		rdfDocument(rdfDataset("")) + `trailing`,
		rdfDocument(rdfDataset(`<?injected instruction?>`)),
		strings.Repeat(" ", (8<<20)+1),
		rdfDocument(strings.Repeat(`<rdf:Description/>`, 10001)),
		rdfDocument(`<rdf:Description>` + strings.Repeat(`<dct:title>t</dct:title>`, 30001) + `</rdf:Description>`),
	}
	for i, body := range cases {
		if page, err := parseFixture(root, capture, []byte(body), "mission"); err == nil {
			t.Errorf("case %d accepted malformed/unsupported RDF: %d candidates", i, len(page.Candidates))
		}
	}
}

func TestCatalogV2ReplayUnchangedAndCannotReadNewRDF(t *testing.T) {
	for _, family := range []string{"dcat-us", "ckan", "stac"} {
		root, capture := fixture(family)
		bodies := map[string]string{"dcat-us": `{"dataset":[{"identifier":"one","title":"Business directory","distribution":[{"downloadURL":"/data.csv"}]}]}`, "ckan": `{"success":true,"result":{"count":1,"results":[{"id":"one","title":"Business directory","resources":[{"url":"/data.csv"}]}]}}`, "stac": `{"stac_version":"1.0.0","type":"Collection","id":"one","assets":{"rows":{"href":"/data.csv"}}}`}
		data := []byte(bodies[family])
		hash := sha256.Sum256(data)
		capture.Artifact = platform.Artifact{SHA256: hex.EncodeToString(hash[:]), ByteCount: int64(len(data))}
		old, err := ParseVersion("catalog-parser-v2", root, capture, data, "mission")
		if err != nil {
			t.Fatal(err)
		}
		current, err := Parse(root, capture, data, "mission")
		a, _ := json.Marshal(old)
		b, _ := json.Marshal(current)
		if err != nil || string(a) != string(b) {
			t.Fatalf("legacy v2 output changed for %s", family)
		}
	}
	root, capture := fixture("dcat-rdf")
	data := []byte(rdfDocument(rdfDataset("")))
	hash := sha256.Sum256(data)
	capture.Artifact = platform.Artifact{SHA256: hex.EncodeToString(hash[:]), ByteCount: int64(len(data))}
	if _, err := ParseVersion("catalog-parser-v2", root, capture, data, "mission"); err == nil {
		t.Fatal("old parser can read new connector")
	}
}

func FuzzDCATRDF(f *testing.F) {
	for _, body := range []string{rdfDocument(rdfDataset(`<dcat:distribution rdf:parseType="Resource"><dcat:downloadURL rdf:resource="/rows.csv"/></dcat:distribution>`)), rdfDocument(`<rdf:Description/>`), `<!DOCTYPE rdf:RDF SYSTEM "http://127.0.0.1/">` + rdfDocument(rdfDataset("")), rdfHeader} {
		f.Add([]byte(body))
	}
	f.Fuzz(func(t *testing.T, data []byte) {
		root, capture := fixture("dcat-rdf")
		page, err := parseFixture(root, capture, data, "mission")
		if err != nil {
			return
		}
		if len(page.Candidates) > 1000 || len(page.Links) > 1000 {
			t.Fatal("unbounded RDF page")
		}
		for _, c := range page.Candidates {
			if c.PolicyStatus != "unknown" || c.Granularity != "unknown" || c.PolicyRule != nil {
				t.Fatal("metadata granted permission or identity")
			}
		}
		again, err := parseFixture(root, capture, data, "mission")
		a, _ := json.Marshal(page)
		b, _ := json.Marshal(again)
		if err != nil || string(a) != string(b) {
			t.Fatal("RDF parse/replay differs")
		}
	})
}
