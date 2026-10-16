package main

import (
	"path/filepath"
	"testing"
)

func TestSharedFixtures(t *testing.T) {
	root := filepath.Join("..", "..")
	if err := run(root); err != nil {
		t.Fatal(err)
	}
}
