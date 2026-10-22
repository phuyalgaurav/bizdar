package platform

import (
	"errors"
	"math"
	"os"
	"strconv"
	"syscall"
)

var ErrStoragePressure = errors.New("new artifact work paused: storage headroom below required floor")

type StoragePolicy struct {
	MinFreeBytes uint64
	MinFreeRatio float64
}

func DefaultStoragePolicy() StoragePolicy {
	return StoragePolicy{MinFreeBytes: 10 * 1024 * 1024 * 1024, MinFreeRatio: 0.20}
}

// StoragePolicyFromEnvironment is an explicit process override, shared with Python.
// Require both thresholds so a partial or malformed setting cannot disable admission.
func StoragePolicyFromEnvironment() (StoragePolicy, error) {
	policy := DefaultStoragePolicy()
	minimum, hasMinimum := os.LookupEnv("BIZDAR_STORAGE_MIN_FREE_BYTES")
	ratio, hasRatio := os.LookupEnv("BIZDAR_STORAGE_MIN_FREE_RATIO")
	if !hasMinimum && !hasRatio {
		return policy, nil
	}
	if !hasMinimum || !hasRatio || minimum == "" {
		return policy, errors.New("set both storage thresholds to valid nonnegative numbers")
	}
	for _, r := range minimum {
		if r < '0' || r > '9' {
			return policy, errors.New("invalid storage byte threshold")
		}
	}
	var err error
	policy.MinFreeBytes, err = strconv.ParseUint(minimum, 10, 64)
	if err != nil {
		return policy, errors.New("invalid storage byte threshold")
	}
	policy.MinFreeRatio, err = strconv.ParseFloat(ratio, 64)
	if err != nil {
		return policy, errors.New("invalid storage ratio threshold")
	}
	return policy, policy.validate()
}

func (p StoragePolicy) validate() error {
	if math.IsNaN(p.MinFreeRatio) || p.MinFreeRatio < 0 || p.MinFreeRatio >= 1 {
		return errors.New("invalid storage pressure thresholds")
	}
	return nil
}

func (p StoragePolicy) admits(total, available uint64, expected int64) error {
	if err := p.validate(); err != nil {
		return err
	}
	if total == 0 || expected < 0 {
		return errors.New("invalid storage availability or expected bytes")
	}
	floor := max(p.MinFreeBytes, uint64(float64(total)*p.MinFreeRatio))
	if available < uint64(expected) || available-uint64(expected) < floor {
		return ErrStoragePressure
	}
	return nil
}

func requireStorage(root *os.Root, expected int64, policy StoragePolicy) error {
	directory, err := root.Open(".")
	if err != nil {
		return err
	}
	defer directory.Close()
	var state syscall.Statfs_t
	if err := syscall.Fstatfs(int(directory.Fd()), &state); err != nil {
		return err
	}
	if state.Bsize <= 0 || uint64(state.Blocks) > math.MaxUint64/uint64(state.Bsize) ||
		uint64(state.Bavail) > math.MaxUint64/uint64(state.Bsize) {
		return errors.New("invalid storage filesystem counters")
	}
	return policy.admits(uint64(state.Blocks)*uint64(state.Bsize),
		uint64(state.Bavail)*uint64(state.Bsize), expected)
}
