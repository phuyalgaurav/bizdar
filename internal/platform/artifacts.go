package platform

import (
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"syscall"
)

var ErrArtifactIntegrity = errors.New("artifact checksum or file type mismatch")
var ErrArtifactLimit = errors.New("artifact exceeds byte limit")

type Artifact struct {
	SHA256    string `json:"sha256"`
	ByteCount int64  `json:"byte_count"`
}

func (a Artifact) Path() string { return "sha256/" + a.SHA256[:2] + "/" + a.SHA256 }
func (a Artifact) Ref() string  { return "urn:sha256:" + a.SHA256 }

// ArtifactStore requires a private, service-owned local directory on POSIX.
// os.Root confines paths; only this API should mutate the store's contents.
type ArtifactStore struct {
	root          *os.Root
	storagePolicy StoragePolicy
}

func NewArtifactStore(path string) (*ArtifactStore, error) {
	policy, err := StoragePolicyFromEnvironment()
	if err != nil {
		return nil, err
	}
	return NewArtifactStoreWithPolicy(path, policy)
}

func NewArtifactStoreWithPolicy(path string, policy StoragePolicy) (*ArtifactStore, error) {
	if err := policy.validate(); err != nil {
		return nil, err
	}
	if err := os.MkdirAll(path, 0700); err != nil {
		return nil, err
	}
	info, err := os.Lstat(path)
	if err != nil {
		return nil, err
	}
	if !info.IsDir() {
		return nil, errors.New("artifact root must be a directory, not a symlink")
	}
	root, err := os.OpenRoot(path)
	if err != nil {
		return nil, err
	}
	return &ArtifactStore{root: root, storagePolicy: policy}, nil
}

func (s *ArtifactStore) Close() error { return s.root.Close() }

func (s *ArtifactStore) syncDir(path string) error {
	dir, err := s.root.Open(path)
	if err != nil {
		return err
	}
	defer dir.Close()
	return dir.Sync()
}

func validLimit(limit int64) error {
	if limit < 0 || limit == math.MaxInt64 {
		return errors.New("invalid artifact byte limit")
	}
	return nil
}

func (s *ArtifactStore) shard(digest string, create bool) (string, error) {
	if !digestPattern.MatchString(digest) {
		return "", errors.New("invalid artifact digest")
	}
	path := "sha256/" + digest[:2]
	for _, part := range []string{"sha256", path} {
		if create {
			err := s.root.Mkdir(part, 0700)
			if err != nil && !errors.Is(err, os.ErrExist) {
				return "", err
			}
			parent := "."
			if part != "sha256" {
				parent = "sha256"
			}
			if err := s.syncDir(parent); err != nil {
				return "", err
			}
		}
		info, err := s.root.Lstat(part)
		if err != nil {
			return "", err
		}
		if !info.IsDir() {
			return "", errors.New("artifact shard must be a directory, not a symlink")
		}
	}
	return path, nil
}

func (s *ArtifactStore) Read(digest string, maxBytes int64) ([]byte, error) {
	if err := validLimit(maxBytes); err != nil {
		return nil, err
	}
	shard, err := s.shard(digest, false)
	if err != nil {
		return nil, err
	}
	file, err := s.root.OpenFile(shard+"/"+digest, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() {
		return nil, ErrArtifactIntegrity
	}
	if info.Size() > maxBytes {
		return nil, ErrArtifactLimit
	}
	content, err := io.ReadAll(io.LimitReader(file, maxBytes+1))
	if err != nil {
		return nil, err
	}
	if int64(len(content)) > maxBytes {
		return nil, ErrArtifactLimit
	}
	hash := sha256.Sum256(content)
	if hex.EncodeToString(hash[:]) != digest {
		return nil, ErrArtifactIntegrity
	}
	return content, nil
}

// CheckCapacity lets producers pause before network/model work. It is not a disk reservation.
func (s *ArtifactStore) CheckCapacity(maxBytes int64) error {
	if err := validLimit(maxBytes); err != nil {
		return err
	}
	return requireStorage(s.root, maxBytes, s.storagePolicy)
}

func (s *ArtifactStore) Put(source io.Reader, maxBytes int64) (artifact Artifact, err error) {
	if err = s.CheckCapacity(maxBytes); err != nil {
		return
	}
	var random [16]byte
	if _, err = rand.Read(random[:]); err != nil {
		return
	}
	name := ".incoming-" + hex.EncodeToString(random[:])
	file, err := s.root.OpenFile(name, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return artifact, err
	}
	defer func() {
		file.Close()
		removeErr := s.root.Remove(name)
		syncErr := s.syncDir(".")
		err = errors.Join(err, removeErr, syncErr)
	}()
	hash := sha256.New()
	count, err := io.Copy(io.MultiWriter(file, hash), io.LimitReader(source, maxBytes+1))
	if err != nil {
		return artifact, err
	}
	if count > maxBytes {
		return artifact, ErrArtifactLimit
	}
	if err := file.Chmod(0400); err != nil {
		return artifact, err
	}
	if err := file.Sync(); err != nil {
		return artifact, err
	}
	if err := file.Close(); err != nil {
		return artifact, err
	}
	artifact = Artifact{SHA256: hex.EncodeToString(hash.Sum(nil)), ByteCount: count}
	shard, err := s.shard(artifact.SHA256, true)
	if err != nil {
		return artifact, err
	}
	err = s.root.Link(name, artifact.Path())
	if errors.Is(err, os.ErrExist) {
		_, err = s.Read(artifact.SHA256, count)
	}
	if err != nil {
		return artifact, fmt.Errorf("publish artifact: %w", err)
	}
	if err = s.syncDir(shard); err != nil {
		return artifact, err
	}
	return artifact, nil
}
