package platform

import (
	"bytes"
	"errors"
	"math"
	"os"
	"testing"
)

func TestStorageAdmissionBounds(t *testing.T) {
	policy := StoragePolicy{MinFreeBytes: 100, MinFreeRatio: 0.20}
	for _, row := range []struct {
		available uint64
		expected  int64
		allowed   bool
	}{{201, 1, true}, {200, 1, false}, {199, 0, false}, {200, 0, true}} {
		err := policy.admits(1000, row.available, row.expected)
		if (err == nil) != row.allowed {
			t.Fatalf("admission %v: %v", row, err)
		}
	}
	for _, ratio := range []float64{-1, 1, math.Inf(1), math.NaN()} {
		if (StoragePolicy{MinFreeRatio: ratio}).validate() == nil {
			t.Fatal("invalid policy admitted")
		}
	}
}

func TestStoragePressureRetainsReadsAndPublishesNoPartialFile(t *testing.T) {
	root := t.TempDir()
	writer, err := NewArtifactStoreWithPolicy(root, StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	artifact, err := writer.Put(bytes.NewReader([]byte("retained evidence")), 100)
	writer.Close()
	if err != nil {
		t.Fatal(err)
	}
	held, err := NewArtifactStoreWithPolicy(root, StoragePolicy{MinFreeBytes: math.MaxUint64})
	if err != nil {
		t.Fatal(err)
	}
	defer held.Close()
	if _, err := held.Put(bytes.NewReader([]byte("must not publish")), 100); !errors.Is(err, ErrStoragePressure) {
		t.Fatalf("expected pressure, got %v", err)
	}
	content, err := held.Read(artifact.SHA256, 100)
	if err != nil || string(content) != "retained evidence" {
		t.Fatalf("existing evidence unavailable: %v", err)
	}
	entries, err := os.ReadDir(root)
	if err != nil || len(entries) != 1 || entries[0].Name() != "sha256" {
		t.Fatalf("partial file left after pressure: %v", err)
	}
}

func TestExplicitStoragePolicyEnvironment(t *testing.T) {
	for _, row := range []struct {
		minimum, ratio string
		valid          bool
	}{
		{"100", "0.1", true}, {"0", "0", true}, {"-1", "0.1", false},
		{"100", "NaN", false}, {"100", "1", false}, {"100", "-0.1", false},
		{"18446744073709551616", "0.1", false},
	} {
		t.Run(row.minimum+"_"+row.ratio, func(t *testing.T) {
			t.Setenv("BIZDAR_STORAGE_MIN_FREE_BYTES", row.minimum)
			t.Setenv("BIZDAR_STORAGE_MIN_FREE_RATIO", row.ratio)
			policy, err := StoragePolicyFromEnvironment()
			if (err == nil) != row.valid {
				t.Fatalf("policy %v: %v", policy, err)
			}
		})
	}
	t.Run("partial override", func(t *testing.T) {
		t.Setenv("BIZDAR_STORAGE_MIN_FREE_BYTES", "100")
		t.Setenv("BIZDAR_STORAGE_MIN_FREE_RATIO", "0.1")
		os.Unsetenv("BIZDAR_STORAGE_MIN_FREE_RATIO")
		if _, err := StoragePolicyFromEnvironment(); err == nil {
			t.Fatal("partial policy accepted")
		}
	})
}
