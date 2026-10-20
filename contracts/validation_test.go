package contracts

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestEmbeddedJobSchemasMatchWireFixtures(t *testing.T) {
	content, err := os.ReadFile("fixtures/manifest.json")
	if err != nil {
		t.Fatal(err)
	}
	var manifest []struct {
		Contract string `json:"contract"`
		File     string `json:"file"`
		Valid    bool   `json:"valid"`
	}
	if err := json.Unmarshal(content, &manifest); err != nil {
		t.Fatal(err)
	}
	checked := 0
	for _, item := range manifest {
		if !strings.HasPrefix(item.Contract, "jobs/") && item.Contract != "intelligence/score-job-input" {
			continue
		}
		checked++
		raw, err := os.ReadFile(filepath.Join("fixtures", item.File))
		if err != nil {
			t.Fatal(err)
		}
		if err := Validate(item.Contract, raw); (err == nil) != item.Valid {
			t.Fatalf("%s expected valid=%v: %v", item.File, item.Valid, err)
		}
	}
	if checked == 0 {
		t.Fatal("no runtime fixtures checked")
	}
	if err := Validate("jobs/unknown", []byte(`{}`)); err == nil {
		t.Fatal("unknown schema accepted")
	}
}
