package platform

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"sync"
	"syscall"
	"testing"
)

func TestFingerprintVectors(t *testing.T) {
	content, err := os.ReadFile("../../contracts/runtime/fingerprint-vectors.json")
	if err != nil {
		t.Fatal(err)
	}
	var vectors []struct {
		Type     string  `json:"job_type"`
		Payload  string  `json:"payload_ref"`
		Snapshot string  `json:"snapshot_sha256"`
		Recipe   string  `json:"recipe_sha256"`
		Entity   *string `json:"entity_id"`
		Mission  *string `json:"mission_id"`
		Expected string  `json:"expected"`
	}
	if err := json.Unmarshal(content, &vectors); err != nil {
		t.Fatal(err)
	}
	if len(vectors) != 4 {
		t.Fatal("missing fingerprint vectors")
	}
	for _, v := range vectors {
		entity, mission := "", ""
		if v.Entity != nil {
			entity = *v.Entity
		}
		if v.Mission != nil {
			mission = *v.Mission
		}
		got, err := JobFingerprint(v.Type, v.Payload, v.Snapshot, v.Recipe, entity, mission)
		if err != nil || got != v.Expected {
			t.Fatalf("fingerprint mismatch: %s %v", got, err)
		}
	}
}

func TestConcurrentArtifactsAndLimits(t *testing.T) {
	root := t.TempDir()
	store, err := NewArtifactStoreWithPolicy(root, StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	content := bytes.Repeat([]byte("synthetic evidence"), 8192)
	hash := sha256.Sum256(content)
	expected := hex.EncodeToString(hash[:])
	var workers sync.WaitGroup
	for range 24 {
		workers.Add(1)
		go func() {
			defer workers.Done()
			artifact, err := store.Put(bytes.NewReader(content), int64(len(content)))
			if err != nil || artifact.SHA256 != expected {
				t.Errorf("publish: %v", err)
			}
		}()
	}
	workers.Wait()
	got, err := store.Read(expected, int64(len(content)))
	if err != nil || !bytes.Equal(content, got) {
		t.Fatalf("read: %v", err)
	}
	if _, err := store.Put(bytes.NewReader(content), 1); !errors.Is(err, ErrArtifactLimit) {
		t.Fatalf("limit: %v", err)
	}
	if _, err := store.Read(expected, 1); !errors.Is(err, ErrArtifactLimit) {
		t.Fatalf("read limit: %v", err)
	}
	empty, err := store.Put(bytes.NewReader(nil), 0)
	if err != nil {
		t.Fatal(err)
	}
	if got, err := store.Read(empty.SHA256, 0); err != nil || len(got) != 0 {
		t.Fatal("empty content")
	}
	leftovers, err := filepath.Glob(filepath.Join(root, ".incoming-*"))
	if err != nil || len(leftovers) != 0 {
		t.Fatal("temporary files leaked")
	}
	file := filepath.Join(root, "sha256", expected[:2], expected)
	if err := os.Chmod(file, 0600); err != nil {
		t.Fatal(err)
	}
	damaged := bytes.Repeat([]byte("x"), len(content))
	if err := os.WriteFile(file, damaged, 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := store.Read(expected, int64(len(content))); !errors.Is(err, ErrArtifactIntegrity) {
		t.Fatalf("corruption: %v", err)
	}
	if _, err := store.Put(bytes.NewReader(content), int64(len(content))); !errors.Is(err, ErrArtifactIntegrity) {
		t.Fatalf("overwrite: %v", err)
	}
	got, err = os.ReadFile(file)
	if err != nil || !bytes.Equal(got, damaged) {
		t.Fatal("damaged evidence silently overwritten")
	}
}

type brokenReader struct{}

func (brokenReader) Read([]byte) (int, error) { return 0, io.ErrUnexpectedEOF }

func TestInterruptedArtifactDoesNotPublish(t *testing.T) {
	root := t.TempDir()
	store, err := NewArtifactStoreWithPolicy(root, StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	if _, err := store.Put(brokenReader{}, 100); !errors.Is(err, io.ErrUnexpectedEOF) {
		t.Fatal(err)
	}
	entries, err := os.ReadDir(root)
	if err != nil || len(entries) != 0 {
		t.Fatal("interrupted stream published content")
	}
}

func TestArtifactsRejectSpecialFiles(t *testing.T) {
	for _, component := range []string{"root", "sha256", "shard", "file", "fifo"} {
		t.Run(component, func(t *testing.T) {
			parent := t.TempDir()
			root, outside := filepath.Join(parent, "store"), filepath.Join(parent, "outside")
			if err := os.Mkdir(outside, 0700); err != nil {
				t.Fatal(err)
			}
			content := []byte("test")
			hash := sha256.Sum256(content)
			digest := hex.EncodeToString(hash[:])
			if err := os.WriteFile(filepath.Join(outside, "content"), content, 0600); err != nil {
				t.Fatal(err)
			}
			if component == "root" {
				if err := os.Symlink(outside, root); err != nil {
					t.Fatal(err)
				}
				if _, err := NewArtifactStoreWithPolicy(root, StoragePolicy{}); err == nil {
					t.Fatal("symlink root accepted")
				}
				return
			}
			if err := os.Mkdir(root, 0700); err != nil {
				t.Fatal(err)
			}
			if component == "sha256" {
				if err := os.Symlink(outside, filepath.Join(root, "sha256")); err != nil {
					t.Fatal(err)
				}
			} else {
				if err := os.Mkdir(filepath.Join(root, "sha256"), 0700); err != nil {
					t.Fatal(err)
				}
				shard := filepath.Join(root, "sha256", digest[:2])
				if component == "shard" {
					if err := os.Symlink(outside, shard); err != nil {
						t.Fatal(err)
					}
				} else {
					if err := os.Mkdir(shard, 0700); err != nil {
						t.Fatal(err)
					}
					path := filepath.Join(shard, digest)
					if component == "fifo" {
						if err := syscall.Mkfifo(path, 0600); err != nil {
							t.Fatal(err)
						}
					} else if err := os.Symlink(filepath.Join(outside, "content"), path); err != nil {
						t.Fatal(err)
					}
				}
			}
			store, err := NewArtifactStoreWithPolicy(root, StoragePolicy{})
			if err != nil {
				t.Fatal(err)
			}
			defer store.Close()
			if _, err := store.Read(digest, 100); err == nil {
				t.Fatal("special file accepted")
			}
		})
	}
}
