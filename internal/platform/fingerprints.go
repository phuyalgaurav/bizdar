package platform

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"regexp"
	"strings"
)

var digestPattern = regexp.MustCompile(`^[a-f0-9]{64}$`)
var uuidPattern = regexp.MustCompile(`(?i)^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$`)
var jobTypePattern = regexp.MustCompile(`^[a-z][a-z_]{1,63}$`)
var payloadPattern = regexp.MustCompile(`^(urn:sha256:[a-f0-9]{64}|record:[a-f0-9-]{36})$`)

// JobFingerprint hashes exact snapshot/recipe bytes by reference, never reserialized JSON.
// Empty entity/mission strings denote absent UUIDs. A job's random ID/schedule are excluded.
func JobFingerprint(jobType, payload, snapshot, recipe, entity, mission string) (string, error) {
	if !jobTypePattern.MatchString(jobType) || !payloadPattern.MatchString(payload) ||
		!digestPattern.MatchString(snapshot) || !digestPattern.MatchString(recipe) {
		return "", errors.New("invalid fingerprint inputs")
	}
	for _, id := range []string{entity, mission} {
		if id != "" && !uuidPattern.MatchString(id) {
			return "", errors.New("invalid UUID")
		}
	}
	hash := sha256.New()
	hash.Write([]byte("bizdar-job-fingerprint-v1\x00"))
	for _, field := range []string{jobType, payload, snapshot, recipe, strings.ToLower(entity), strings.ToLower(mission)} {
		var length [4]byte
		binary.BigEndian.PutUint32(length[:], uint32(len(field)))
		hash.Write(length[:])
		hash.Write([]byte(field))
	}
	return hex.EncodeToString(hash.Sum(nil)), nil
}
